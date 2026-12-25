"""Render tool: full size, in parallel, by beats, always the next version.

render(): bundles the scene once, reads the beat windows from the scene's plan module (cues.ts, the same module the stems
  tool reads), splits the piece at beat boundaries into as many processes as the machine can carry (tools/machine.py),
  renders one segment file per beat, builds the soundtrack once from the plan with ffmpeg (stems.py) while the picture
  renders, joins the segments with a stream copy, lays the mix under, and writes renders/<name>.vN.mp4. Never overwrites.
  beats="a,b"       render only those beats (plus the beat after each, which carries its fade), and take every other
                    segment from reuse_from's folder. A segment is reused only when its beat's frame window is the same as
                    in that version; a beat whose window moved or is new is drawn. Other changed scene files are noted,
                    not refused.
  The scene entry is the call's `entry`, else the plan header's `scene:` key, else work/scene/index.tsx.
  parallel=N        processes; 0 means what the machine probe says.
  A manifest per version records the machine, the segments and where each came from, the file hashes, timings, warnings.
stitch(): joins whatever segments are in a version's folder, with the mix if one exists. For recovery.
Audio stems are not rendered through Remotion; that took as long as the picture. No money is spent here.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import machine
import plan as plan_mod
import stems as stems_mod


class RenderError(Exception):
    pass


ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "remotion" / "render-ranges.mjs"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", s.lower()).strip("-")


def _entry(item: Path, entry: str) -> Path:
    """The scene entry: the call's, else the plan header's `scene:` key, else work/scene/index.tsx."""
    entry = entry or plan_mod.setting(item, "scene") or "work/scene/index.tsx"
    e = item / entry
    if not e.is_file():
        raise RenderError(f"no scene entry at {e}")
    return e


def versions(item: Path, name: str) -> list[int]:
    return sorted(int(m.group(1)) for p in (item / "renders").glob(f"{name}.v*.*") if (m := re.search(r"\.v(\d+)\.", p.name)))


def next_version(item: Path, name: str) -> int:
    vs = versions(item, name)
    return (max(vs) + 1) if vs else 1


def _run(cmd: list[str], log: Path, cwd: Path = ROOT) -> str:
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w", encoding="utf-8") as f:
        proc = subprocess.run(cmd, cwd=cwd, stdout=f, stderr=subprocess.STDOUT, text=True)
    text = log.read_text(encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        tail = "\n".join(text.strip().splitlines()[-12:])
        raise RenderError(f"{' '.join(cmd[:3])} failed ({proc.returncode}); log {log}\n{tail}")
    return text


def probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate,nb_frames",
                          "-of", "json", str(path)], capture_output=True, text=True)
    if out.returncode != 0:
        raise RenderError(f"ffprobe failed on {path}")
    d = json.loads(out.stdout)
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in d.get("streams", []) if s.get("codec_type") == "audio"), {})
    fps = v.get("r_frame_rate", "0/1")
    num, den = (fps.split("/") + ["1"])[:2]
    return {"seconds": round(float(d.get("format", {}).get("duration") or 0), 3), "bytes": int(d.get("format", {}).get("size") or 0),
            "width": v.get("width"), "height": v.get("height"), "fps": round(float(num) / float(den or 1), 3) if v else None,
            "frames": int(v["nb_frames"]) if v.get("nb_frames") else None, "video_codec": v.get("codec_name"), "audio_codec": a.get("codec_name")}


def _hashes(item: Path, scene_dir: Path) -> dict:
    """sha256 (short) of every source file the picture depends on: the scene folder and the word timings."""
    files = sorted(list(scene_dir.rglob("*.ts")) + list(scene_dir.rglob("*.tsx")) + list(scene_dir.rglob("*.json")) + list(scene_dir.rglob("*.css")) + list((item / "work" / "audio").glob("*.words.json")))
    return {str(p.relative_to(item)): hashlib.sha256(p.read_bytes()).hexdigest()[:12] for p in files if p.is_file()}


def _timing_file(rel: str) -> bool:
    n = rel.rsplit("/", 1)[-1]
    return n.startswith("timeline") or n.startswith("cues") or n.endswith(".words.json")


def _balance(ranges: list[tuple[int, int, str]], n: int) -> list[list[tuple[int, int, str]]]:
    """Contiguous groups with about the same number of frames each."""
    total = sum(b - a + 1 for a, b, _ in ranges)
    n = max(1, min(n, len(ranges)))
    target = total / n
    groups: list[list] = [[]]
    acc = 0
    for r in ranges:
        if groups[-1] and acc >= target * len(groups) and len(groups) < n:
            groups.append([])
        groups[-1].append(r)
        acc += r[1] - r[0] + 1
    return groups


def _node_probe(bundle: Path, composition: str, gl: str, props: dict | None) -> dict:
    r = subprocess.run(["node", str(SCRIPT), json.dumps({"serveUrl": str(bundle), "composition": composition, "gl": gl, "props": props or {}, "probe": True})], cwd=ROOT, capture_output=True, text=True)
    for line in r.stdout.splitlines():
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if "probe" in o:
            return o["probe"]
        if "error" in o:
            raise RenderError(o["error"])
    raise RenderError(f"could not read the composition: {r.stderr[-600:]}")


def _windows(item: Path, scene_dir: Path, bundle: Path, composition: str, gl: str, props: dict | None, n: int, min_beat_s: float = 1.0) -> tuple[list[tuple[int, int, str]], int, int, dict | None, str, dict[str, str]]:
    """Beat windows from the plan module when it has them; otherwise even parts. Returns (windows, total, fps, plan, module_rel)."""
    module = scene_dir / "cues.ts"
    plan = None
    module_rel = ""
    if module.is_file():
        module_rel = str(module.relative_to(item))
        plan = stems_mod.export_plan(item, module_rel)
    if plan and plan.get("beats"):
        total, fps = plan["total"], plan["fps"]
        wins = [(b["from"], b["to"], b["id"]) for b in plan["beats"]]
    else:
        p = _node_probe(bundle, composition, gl, props)
        total, fps = p["durationInFrames"], p["fps"]
        parts = max(1, n * 2)
        step = total / parts
        wins = [(round(i * step), round((i + 1) * step) - 1, f"part-{i + 1:02d}") for i in range(parts)]
    fixed = []
    for i, (a, b, wid) in enumerate(wins):
        a2 = 0 if i == 0 else fixed[-1][1] + 1
        b2 = (total - 1) if i == len(wins) - 1 else max(a2, wins[i + 1][0] - 1)
        fixed.append((a2, b2, wid))
    fixed = [w for w in fixed if w[1] >= w[0]]
    # a window shorter than min_beat_s joins the window before it: a segment of a few frames costs a cold page and is
    # where a half-loaded picture shows; the beat keeps its name in the shot table, it only shares a segment
    min_frames = int(round(float(min_beat_s) * fps))
    merged: list[tuple[int, int, str]] = []
    aliases: dict[str, str] = {}  # a merged beat's name still works when the human names it
    for a, b, wid in fixed:
        if merged and b - a + 1 < min_frames:
            pa, pb, pid = merged[-1]
            merged[-1] = (pa, b, pid)
            aliases[wid] = pid
        else:
            merged.append((a, b, wid))
    return merged, total, fps, plan, module_rel, aliases


def _seg_name(a: int, b: int) -> str:
    return f"{a:06d}-{b:06d}.mp4"


CACHE_KINDS = ("stems", "segments", "bundle")


def prune_caches(item: Path, name: str = "", keep: int = 1) -> dict:
    """Delete old cache folders under work/{stems,segments,bundle} — all rebuildable: stems from the plan in
    seconds, segments and bundles by the next render (reuse_from only ever reads the newest). Keeps the newest
    `keep` versions per kind and composition name; name narrows to one composition. Renders, stock and audio
    are never touched."""
    deleted: list[str] = []
    kept: list[str] = []
    freed = 0
    for kind in CACHE_KINDS:
        base = item / "work" / kind
        if not base.is_dir():
            continue
        groups: dict[str, list[tuple[int, Path]]] = {}
        for d in base.iterdir():
            m = re.match(r"^(.+)\.v(\d+)$", d.name)
            if d.is_dir() and m and (not name or m.group(1) == name):
                groups.setdefault(m.group(1), []).append((int(m.group(2)), d))
        for _, versions_ in sorted(groups.items()):
            ordered = sorted(versions_)
            for _, d in ordered[:-keep]:
                freed += sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
                shutil.rmtree(d)
                deleted.append(f"{kind}/{d.name}")
            kept += [f"{kind}/{d.name}" for _, d in ordered[-keep:]]
    return {"deleted": deleted, "kept": kept, "freed_bytes": freed}


def render(item: Path, cfg: dict, composition: str, name: str = "", version: int = 0, beats: str = "", reuse_from: int = 0, parallel: int = 0, props: dict | None = None, gl: str = "", entry: str = "") -> dict:
    t_start = time.time()
    entry_path = _entry(item, entry)
    scene_dir = entry_path.parent
    name = _slug(name or composition)
    v = version or next_version(item, name)
    out = item / "renders" / f"{name}.v{v}.mp4"
    if out.exists():
        raise RenderError(f"{out.relative_to(item)} exists; versions are never overwritten. Next free version is v{next_version(item, name)}")
    mach = machine.probe(int(cfg.get("max_processes", 4)))
    n = parallel or mach["render_processes"]
    logs = item / "work" / "render-logs"
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    timings: dict = {}
    warnings: list[str] = []

    # 1. bundle once
    t = time.time()
    bundle = item / "work" / "bundle" / f"{name}.v{v}"
    if bundle.exists():
        shutil.rmtree(bundle)
    _run(["npx", "remotion", "bundle", str(entry_path), "--public-dir", str(item / "work" / "public"), "--out-dir", str(bundle), "--log", "error"], logs / f"{name}.v{v}.bundle.{ts}.log")
    timings["bundle_s"] = round(time.time() - t, 1)

    # 2. windows
    t = time.time()
    wins, total, fps, plan, module_rel, aliases = _windows(item, scene_dir, bundle, composition, gl, props, n, float(cfg.get("min_beat_s", 1.0)))
    timings["plan_s"] = round(time.time() - t, 1)
    by_id = {wid: (a, b) for a, b, wid in wins}

    # 3. which windows to render, which to reuse
    segdir = item / "work" / "segments" / f"{name}.v{v}"
    segdir.mkdir(parents=True, exist_ok=True)
    hashes = _hashes(item, scene_dir)
    origin: dict[str, str] = {}
    to_render = set(range(len(wins)))
    if beats:
        names = [aliases.get(s.strip(), s.strip()) for s in beats.split(",") if s.strip()]
        unknown = [x for x in names if x not in by_id]
        if unknown:
            raise RenderError(f"unknown beats {unknown}; known: {[w[2] for w in wins]}")
        if not reuse_from:
            raise RenderError("beats= needs reuse_from=<version> to take the other segments from")
        margin = int(cfg.get("margin_beats", 1))
        idxs = set()
        for x in names:
            i = next(k for k, w in enumerate(wins) if w[2] == x)
            for d in range(0, margin + 1):
                if i + d < len(wins):
                    idxs.add(i + d)
        to_render = idxs
    if reuse_from:
        old_dir = item / "work" / "segments" / f"{name}.v{reuse_from}"
        old_manifest = old_dir / "manifest.json"
        if not old_dir.is_dir():
            raise RenderError(f"no segments for v{reuse_from} to reuse")
        old_wins: dict[str, str] = {}
        if old_manifest.is_file():
            old = json.loads(old_manifest.read_text(encoding="utf-8"))
            old_wins = {s["beat"]: s["frames"] for s in old.get("segments", [])}
            # reuse is decided per beat by its frame window, not by which files changed: a renamed key or a paragraph
            # added after the change point leaves the earlier windows as they were, and those beats are safe to reuse
            moved = [f"{wid} ({old_wins[wid]} -> {a}-{b})" for a, b, wid in wins if wid in old_wins and old_wins[wid] != f"{a}-{b}"]
            if moved:
                warnings.append(f"beats whose window moved since v{reuse_from} are drawn anew: {', '.join(moved)}")
            changed = sorted(k for k in set(hashes) | set(old.get("hashes", {})) if hashes.get(k) != old.get("hashes", {}).get(k))
            shared = [k for k in changed if not _timing_file(k)]
            if shared:
                warnings.append(f"files changed since v{reuse_from} beyond the named beats ({', '.join(shared)}): check that the reused beats do not depend on them")
        for i, (a, b, wid) in enumerate(wins):
            if i in to_render:
                continue
            src = old_dir / _seg_name(a, b)
            if src.is_file():
                dst = segdir / src.name
                if dst.exists():
                    dst.unlink()
                try:
                    os.link(src, dst)
                except OSError:
                    shutil.copy2(src, dst)
                origin[wid] = f"reused from v{reuse_from}"
            else:
                to_render.add(i)
                if wid not in old_wins:
                    warnings.append(f"beat {wid} is new since v{reuse_from}; drawn anew")

    # 4. render the picture in parallel, the sound meanwhile
    ranges = [wins[i] for i in sorted(to_render)]
    groups = _balance(ranges, n)
    t = time.time()
    procs = []
    for k, g in enumerate(groups):
        arg = {"serveUrl": str(bundle), "composition": composition, "out": str(segdir), "gl": gl, "props": props or {}, "ranges": [[a, b] for a, b, _ in g], "crf": cfg.get("crf", 18), "timeoutMs": int(cfg.get("root_timeout_s", 180)) * 1000}
        if k:
            time.sleep(3)  # stagger the browser starts so they do not all load the bundle in the same second
        procs.append((g, subprocess.Popen(["node", str(SCRIPT), json.dumps(arg)], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)))
    sound: dict = {}

    def _sound():
        if plan is not None:
            try:
                sound.update(stems_mod.stems(item, cfg, module=module_rel, name=name, version=v))
            except stems_mod.StemsError as e:
                sound["error"] = str(e)
    th = threading.Thread(target=_sound)
    th.start()
    misses: set[str] = set()
    per_segment: dict[str, float] = {}
    errors = []
    for g, p in procs:
        outp, err = p.communicate()
        for line in outp.splitlines():
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if "done" in o:
                a, b = o["done"]
                per_segment[_seg_name(a, b)] = o["seconds"]
            if "misses" in o:
                misses.update(o["misses"])
            if "error" in o:
                errors.append(o["error"])
        if p.returncode != 0:
            errors.append(err[-600:])
    th.join()
    timings["picture_s"] = round(time.time() - t, 1)
    (logs / f"{name}.v{v}.render.{ts}.log").write_text(json.dumps({"groups": [[list(r) for r in g] for g in groups], "per_segment": per_segment, "errors": errors}, indent=1), encoding="utf-8")
    if errors:
        raise RenderError("render failed: " + " || ".join(e[:400] for e in errors[:3]))
    for i in to_render:
        a, b, wid = wins[i]
        origin[wid] = "rendered"
    if "error" in sound:
        warnings.append(f"sound could not be built from the plan: {sound['error'][:200]}; audio rendered through Remotion instead")

    # 5. assemble
    t = time.time()
    mix = (item / sound["mix"]) if sound.get("mix") else None
    res = _assemble(item, cfg, bundle, composition, name, v, wins, total, fps, mix, props, logs, ts, warnings)
    timings["assemble_s"] = round(time.time() - t, 1)
    timings["total_s"] = round(time.time() - t_start, 1)

    manifest = {"version": v, "composition": composition, "entry": str(entry_path.relative_to(item)), "rendered_at": _now(), "machine": mach, "processes": len(groups),
                "segments": [{"file": _seg_name(a, b), "frames": f"{a}-{b}", "beat": wid, "origin": origin.get(wid, "rendered"), "seconds": per_segment.get(_seg_name(a, b))} for a, b, wid in wins],
                "hashes": hashes, "sound": {k: sound[k] for k in ("stems", "mix", "times") if k in sound}, "timings": timings, "warnings": warnings, "cue_misses": sorted(misses), "render": str(out.relative_to(item))}
    (segdir / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    shutil.rmtree(bundle, ignore_errors=True)
    pruned = prune_caches(item, name=name, keep=2)  # a render that succeeded leaves at most {vN, vN-1} of every cache
    return {"render": str(out.relative_to(item)), "version": v, **res, "beats": len(wins), "rendered": len(to_render), "reused": len(wins) - len(to_render), "processes": len(groups), "machine": mach,
            "timings": timings, "sound": "from the plan" if mix else "through Remotion", "cue_misses": sorted(misses), "pruned": pruned, "warnings": warnings, "manifest": str((segdir / "manifest.json").relative_to(item))}


def _assemble(item: Path, cfg: dict, bundle: Path | None, composition: str, name: str, v: int, wins, total: int, fps: int, mix: Path | None, props, logs: Path, ts: str, warnings: list[str]) -> dict:
    segdir = item / "work" / "segments" / f"{name}.v{v}"
    out = item / "renders" / f"{name}.v{v}.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    files = []
    for a, b, wid in wins:
        f = segdir / _seg_name(a, b)
        if not f.is_file():
            raise RenderError(f"missing segment {f.name} for beat {wid}")
        info = probe(f)
        if info.get("frames") is not None and info["frames"] != b - a + 1:
            warnings.append(f"segment {f.name} has {info['frames']} frames, expected {b - a + 1}; the picture would drift against the sound from there")
        files.append(f)
    lst = segdir / "concat.txt"
    lst.write_text("".join(f"file '{f.resolve()}'\n" for f in files), encoding="utf-8")
    video = segdir / "video.mp4"
    _run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-an", "-c", "copy", str(video)], logs / f"{name}.v{v}.concat.{ts}.log")
    if mix is None or not mix.is_file():
        audio = segdir / "audio.wav"
        src = str(bundle) if bundle and bundle.exists() else None
        if not src:
            raise RenderError("no sound mix and no bundle to render audio from")
        _run(["npx", "remotion", "render", src, composition, "--codec", "wav", str(audio)] + (["--props", json.dumps(props)] if props else []), logs / f"{name}.v{v}.audio.{ts}.log")
        mix = audio
    # no -shortest: it dropped the last frames when the audio packet ended a hair early; the mix is cut to the exact length upstream
    _run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-i", str(mix), "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", str(out)], logs / f"{name}.v{v}.mux.{ts}.log")
    video.unlink(missing_ok=True)
    info = probe(out)
    if info.get("frames") is not None and info["frames"] != total:
        warnings.append(f"the render has {info['frames']} frames, the plan says {total}")
    return info


def stitch(item: Path, cfg: dict, composition: str, name: str = "", version: int = 0, props: dict | None = None) -> dict:
    """Join the segments already in work/segments/<name>.vN/ using its manifest; the mix from work/stems if present."""
    name = _slug(name or composition)
    v = version or (max(versions(item, name)) + 1 if versions(item, name) else 1)
    segdir = item / "work" / "segments" / f"{name}.v{v}"
    man = segdir / "manifest.json"
    if not man.is_file():
        raise RenderError(f"no manifest in {segdir}; stitch needs the segments of a render")
    m = json.loads(man.read_text(encoding="utf-8"))
    wins = [(int(s["frames"].split("-")[0]), int(s["frames"].split("-")[1]), s["beat"]) for s in m["segments"]]
    total = wins[-1][1] + 1
    mix = item / m["sound"]["mix"] if m.get("sound", {}).get("mix") else None
    warnings: list[str] = []
    logs = item / "work" / "render-logs"
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    res = _assemble(item, cfg, None, composition, name, v, wins, total, 0, mix, props, logs, ts, warnings)
    pruned = prune_caches(item, name=name, keep=2)
    return {"render": str((item / "renders" / f"{name}.v{v}.mp4").relative_to(item)), "version": v, **res, "pruned": pruned, "warnings": warnings}
