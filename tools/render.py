"""Render tool: versions, frame ranges, proxies, stems, stitching.

render(): runs Remotion on the item's scene and writes the next renders/<name>.vN.mp4. It refuses to overwrite a version.
  frames="a-b"  writes a segment under work/segments/<name>.vN/ instead (same composition, same frames, so it is pixel-identical
                to those frames of a full render); stitch() joins segments into the version.
  scale=0.5     writes a half-size proxy under work/proxy/ for a quick look; never into renders/.
  stems=True    renders the audio stems (voice, music, sfx, ambience) as wav files under work/stems/<name>.vN/, by passing
                {"stem": "<name>"} as input props; the composition must render only that layer's audio when the prop is set.
  Browser console lines containing "[cue-miss]" (from the shared timeline helper) are collected into the result.
stitch(): concatenates the segments of a version in frame order with stream copy, renders the audio once as wav, muxes, and
  writes renders/<name>.vN.mp4 plus a manifest naming the ranges the version came from.
No money is spent here. ffmpeg, ffprobe and npx must be on PATH.
"""
from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path


class RenderError(Exception):
    pass


ROOT = Path(__file__).resolve().parent.parent


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _entry(item: Path) -> Path:
    e = item / "work" / "scene" / "index.tsx"
    if not e.is_file():
        raise RenderError(f"no scene entry at {e.relative_to(ROOT)}")
    return e


def versions(item: Path, name: str) -> list[int]:
    return sorted(int(m.group(1)) for p in (item / "renders").glob(f"{name}.v*.*") if (m := re.search(r"\.v(\d+)\.", p.name)))


def next_version(item: Path, name: str) -> int:
    return (max(versions(item, name)) + 1) if versions(item, name) else 1


def _run(cmd: list[str], log: Path, cwd: Path = ROOT) -> str:
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w", encoding="utf-8") as f:
        proc = subprocess.run(cmd, cwd=cwd, stdout=f, stderr=subprocess.STDOUT, text=True)
    text = log.read_text(encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        tail = "\n".join(text.strip().splitlines()[-12:])
        raise RenderError(f"{cmd[1] if len(cmd) > 1 else cmd[0]} failed ({proc.returncode}); log {log.relative_to(ROOT)}\n{tail}")
    return text


def _cue_misses(log_text: str) -> list[str]:
    return sorted({m.group(1).strip() for m in re.finditer(r"\[cue-miss\]([^\n\r]*)", log_text)})


def probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate",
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
            "video_codec": v.get("codec_name"), "audio_codec": a.get("codec_name")}


def render(item: Path, cfg: dict, composition: str, name: str = "", version: int = 0, frames: str = "", scale: float = 1.0, stems: bool = False, props: dict | None = None, gl: str = "", entry: str = "") -> dict:
    entry_path = (item / entry) if entry else _entry(item)
    if not entry_path.is_file():
        raise RenderError(f"no scene entry at {entry_path}")
    name = re.sub(r"[^a-z0-9-]+", "-", (name or composition).lower()).strip("-")
    public = item / "work" / "public"
    base = ["npx", "remotion", "render", str(entry_path), composition] + (["--gl", gl] if gl else [])
    common = ["--public-dir", str(public), "--codec", cfg.get("codec", "h264"), "--image-format", cfg.get("image_format", "jpeg")]
    logs = item / "work" / "render-logs"
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if frames:
        if not re.fullmatch(r"\d+-\d+", frames):
            raise RenderError('frames must look like "120-480"')
        v = version or next_version(item, name)
        a, b = frames.split("-")
        out = item / "work" / "segments" / f"{name}.v{v}" / f"{int(a):06d}-{int(b):06d}.mp4"
        if out.is_file():
            raise RenderError(f"segment exists: {out.relative_to(item)}; stitch or delete it before re-rendering the same range")
        out.parent.mkdir(parents=True, exist_ok=True)
        text = _run(base + common + ["--frames", frames, str(out)] + (["--props", json.dumps(props)] if props else []), logs / f"{name}.v{v}.{a}-{b}.{ts}.log")
        return {"segment": str(out.relative_to(item)), "version": v, "frames": frames, **probe(out), "cue_misses": _cue_misses(text), "log": str((logs / f"{name}.v{v}.{a}-{b}.{ts}.log").relative_to(item))}
    if stems:
        v = version or (max(versions(item, name)) if versions(item, name) else 1)
        outdir = item / "work" / "stems" / f"{name}.v{v}"
        outdir.mkdir(parents=True, exist_ok=True)
        files = {}
        for stem in cfg.get("stems", ["voice", "music", "sfx", "ambience"]):
            out = outdir / f"{stem}.wav"
            p = dict(props or {}); p["stem"] = stem
            _run(base + ["--public-dir", str(public), "--codec", "wav", "--props", json.dumps(p), str(out)], logs / f"{name}.v{v}.stem-{stem}.{ts}.log")
            files[stem] = str(out.relative_to(item))
        return {"stems": files, "version": v}
    if scale and scale != 1.0:
        v = version or next_version(item, name)
        out = item / "work" / "proxy" / f"{name}.v{v}.x{scale}.mp4"
        out.parent.mkdir(parents=True, exist_ok=True)
        text = _run(base + common + ["--scale", str(scale), str(out)] + (["--props", json.dumps(props)] if props else []), logs / f"{name}.v{v}.proxy.{ts}.log")
        return {"proxy": str(out.relative_to(item)), "version_it_previews": v, **probe(out), "cue_misses": _cue_misses(text)}
    v = version or next_version(item, name)
    out = item / "renders" / f"{name}.v{v}.mp4"
    if out.exists():
        raise RenderError(f"{out.relative_to(item)} exists; versions are never overwritten. Next free version is v{next_version(item, name)}")
    out.parent.mkdir(parents=True, exist_ok=True)
    text = _run(base + common + [str(out)] + (["--props", json.dumps(props)] if props else []), logs / f"{name}.v{v}.{ts}.log")
    return {"render": str(out.relative_to(item)), "version": v, **probe(out), "cue_misses": _cue_misses(text), "log": str((logs / f"{name}.v{v}.{ts}.log").relative_to(item))}


def stitch(item: Path, cfg: dict, composition: str, name: str = "", version: int = 0, props: dict | None = None) -> dict:
    """Join the segments of work/segments/<name>.vN/ into renders/<name>.vN.mp4 with one audio pass."""
    entry = _entry(item)
    name = re.sub(r"[^a-z0-9-]+", "-", (name or composition).lower()).strip("-")
    v = version or next_version(item, name)
    segdir = item / "work" / "segments" / f"{name}.v{v}"
    segs = sorted(segdir.glob("*.mp4"))
    if not segs:
        raise RenderError(f"no segments in {segdir.relative_to(item)}")
    ranges = []
    for s in segs:
        a, b = s.stem.split("-")
        ranges.append((int(a), int(b)))
    for (a1, b1), (a2, b2) in zip(ranges, ranges[1:]):
        if a2 != b1 + 1:
            raise RenderError(f"segments are not contiguous: {a1}-{b1} then {a2}-{b2}; render the missing range first")
    out = item / "renders" / f"{name}.v{v}.mp4"
    if out.exists():
        raise RenderError(f"{out.relative_to(item)} exists; versions are never overwritten")
    out.parent.mkdir(parents=True, exist_ok=True)
    logs = item / "work" / "render-logs"
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lst = segdir / "concat.txt"
    lst.write_text("".join(f"file '{s.resolve()}'\n" for s in segs), encoding="utf-8")
    video = segdir / "video.mp4"
    _run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-an", "-c", "copy", str(video)], logs / f"{name}.v{v}.concat.{ts}.log")
    audio = segdir / "audio.wav"
    _run(["npx", "remotion", "render", str(entry), composition, "--public-dir", str(item / "work" / "public"), "--codec", "wav", str(audio)] + (["--props", json.dumps(props)] if props else []), logs / f"{name}.v{v}.audio.{ts}.log")
    _run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-i", str(audio), "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(out)], logs / f"{name}.v{v}.mux.{ts}.log")
    manifest = {"version": v, "composition": composition, "segments": [{"file": s.name, "frames": f"{a}-{b}"} for s, (a, b) in zip(segs, ranges)], "stitched_at": _now(), "render": str(out.relative_to(item))}
    (segdir / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return {"render": str(out.relative_to(item)), "version": v, **probe(out), "segments": len(segs)}
