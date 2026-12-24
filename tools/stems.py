"""Stems the fast way: no video render. The scene's pure audio plan (a TypeScript module exporting audioPlan()) is bundled
with esbuild, run with node, and written as work/audio-plan.json. Then ffmpeg places every sound at its frame with its gain,
constant or one value per frame (ducking, fades), and writes one wav per stem under work/stems/<name>.vN/, plus mix.wav
(the four stems summed) so the mix can be compared with the render's own audio. Seconds, not minutes.
"""
from __future__ import annotations

import json
import math
import shutil
import struct
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RATE = 48000


class StemsError(Exception):
    pass


def _expected_bytes(total: int, fps: int) -> int:
    """A stem is pcm_s16le, 48 kHz stereo, exactly total/fps seconds long: its size is arithmetic, not an estimate."""
    return int(total / fps * RATE * 2 * 2) + 44


def _size_guard(path: Path, expected: int) -> None:
    """A written file over expected +10% (+1 MiB floor) is deleted on the spot and the build stops: a runaway
    write (the 295 GB music.wav of 0033, a disk-full ffmpeg loop) can never sit on disk unnoticed."""
    limit = int(expected * 1.10) + 1_048_576
    size = path.stat().st_size if path.exists() else 0
    if size > limit:
        path.unlink(missing_ok=True)
        raise StemsError(f"{path.name} came out at {size:,} bytes where ~{expected:,} was expected (limit {limit:,}); the file is deleted — check the free disk and the plan, then rebuild")


def _disk_guard(outdir: Path, expected: int, files: int) -> None:
    """Refuse to start a build the disk cannot hold: the expected bytes for every file, doubled for headroom."""
    need = expected * files * 2
    free = shutil.disk_usage(outdir).free
    if free < need:
        raise StemsError(f"not enough free disk for the stems: {free:,} bytes free, {need:,} needed ({files} files x {expected:,} bytes, doubled for headroom)")


def export_plan(item: Path, module: str) -> dict:
    """Bundle the plan module and run it; returns the plan (sounds, and beat windows when the module exports beats()) and writes work/audio-plan.json."""
    mod = (item / module).resolve()
    if not mod.is_file():
        raise StemsError(f"no plan module at {module}")
    tmp = item / "work" / "audio-plan"
    tmp.mkdir(parents=True, exist_ok=True)
    entry = tmp / "entry.ts"
    entry.write_text(f'import * as m from "{mod.as_posix()}";\nconst plan = m.audioPlan();\nplan.beats = typeof m.beats === "function" ? m.beats() : null;\nprocess.stdout.write(JSON.stringify(plan));\n', encoding="utf-8")
    out = tmp / "plan.cjs"
    r = subprocess.run(["npx", "esbuild", str(entry), "--bundle", "--platform=node", "--format=cjs", f"--tsconfig={ROOT / 'tsconfig.json'}", f"--outfile={out}", "--log-level=error"], cwd=ROOT, capture_output=True, text=True)
    if r.returncode != 0:
        raise StemsError(f"esbuild failed: {r.stderr[-800:]}")
    r = subprocess.run(["node", str(out)], cwd=ROOT, capture_output=True, text=True)
    if r.returncode != 0:
        raise StemsError(f"plan module failed: {r.stderr[-800:]}")
    plan = json.loads(r.stdout)
    (item / "work" / "audio-plan.json").write_text(json.dumps(plan), encoding="utf-8")
    return plan


def _gain_wav(path: Path, gains: list[float], fps: int) -> None:
    """A mono float wav of the gain curve, linear between frames, at the mix rate."""
    n = int(math.ceil(len(gains) / fps * RATE))
    per = RATE / fps
    buf = bytearray()
    for s in range(n):
        f = s / per
        i = int(f)
        a = gains[min(i, len(gains) - 1)]
        b = gains[min(i + 1, len(gains) - 1)]
        buf += struct.pack("<f", a + (b - a) * (f - i))
    data = bytes(buf)
    hdr = b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE" + b"fmt " + struct.pack("<IHHIIHH", 16, 3, 1, RATE, RATE * 4, 4, 32) + b"data" + struct.pack("<I", len(data))
    path.write_bytes(hdr + data)


def _stem(item: Path, audio_dir: Path, outdir: Path, stem: str, entries: list[dict], fps: int, total: int) -> Path:
    out = outdir / f"{stem}.wav"
    if not entries:
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"anullsrc=r={RATE}:cl=stereo", "-t", f"{total / fps:.3f}", str(out)], check=True)
        return out
    cmd = ["ffmpeg", "-y", "-v", "error"]
    chains = []
    labels = []
    n_in = 0
    for i, e in enumerate(entries):
        src = audio_dir / e["file"]
        if not src.is_file():
            raise StemsError(f"missing audio file {e['file']}")
        if e.get("loop"):
            cmd += ["-stream_loop", "-1"]
        cmd += ["-i", str(src)]
        clip = n_in
        n_in += 1
        start_s = e["startFrom"] / fps
        dur = e["duration"]
        trim = f"atrim=start={start_s:.4f}" + (f":end={(start_s + dur / fps):.4f}" if dur is not None else "")
        chain = f"[{clip}:a]aformat=sample_fmts=fltp:sample_rates={RATE}:channel_layouts=stereo,{trim},asetpts=PTS-STARTPTS"
        g = e["gain"]
        if isinstance(g, list):
            gw = outdir / f"gain-{stem}-{i}.wav"
            _gain_wav(gw, g, fps)
            cmd += ["-i", str(gw)]
            gi = n_in
            n_in += 1
            chains.append(f"[{gi}:a]aformat=sample_fmts=fltp:sample_rates={RATE}:channel_layouts=stereo[g{i}]")
            chain += f"[c{i}];[c{i}][g{i}]amultiply"
        else:
            chain += f",volume={float(g):.4f}"
        delay = int(round(e["at"] / fps * 1000))
        chain += f",adelay={delay}|{delay}[e{i}]"
        chains.append(chain)
        labels.append(f"[e{i}]")
    graph = ";".join(chains) + ";" + "".join(labels) + f"amix=inputs={len(labels)}:normalize=0:duration=longest,apad,atrim=end={total / fps:.3f}[out]"
    cmd += ["-filter_complex", graph, "-map", "[out]", "-ar", str(RATE), "-c:a", "pcm_s16le", str(out)]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if r.returncode != 0:
        raise StemsError(f"ffmpeg failed on {stem}: {r.stderr[-800:]}")
    for gw in outdir.glob(f"gain-{stem}-*.wav"):
        gw.unlink()
    return out


def stems(item: Path, cfg: dict, module: str = "work/scene/cues.ts", name: str = "scene", version: int = 0, audio_dir: str = "work/audio", compare: str = "") -> dict:
    """Export the plan and mix the stems. Returns the files and how long each step took."""
    t0 = time.time()
    plan = export_plan(item, module)
    t1 = time.time()
    fps, total = plan["fps"], plan["total"]
    v = version or 1
    outdir = item / "work" / "stems" / f"{name}.v{v}"
    outdir.mkdir(parents=True, exist_ok=True)
    stems_list = cfg.get("stems", ["voice", "music", "sfx", "ambience"])
    expected = _expected_bytes(total, fps)
    _disk_guard(outdir, expected, len(stems_list) + 1)
    files = {}
    times = {"plan_s": round(t1 - t0, 1)}
    for stem in stems_list:
        ts = time.time()
        p = _stem(item, item / audio_dir, outdir, stem, [e for e in plan["entries"] if e["stem"] == stem], fps, total)
        _size_guard(p, expected)
        files[stem] = str(p.relative_to(item))
        times[f"{stem}_s"] = round(time.time() - ts, 1)
    ts = time.time()
    mix = outdir / "mix.wav"
    cmd = ["ffmpeg", "-y", "-v", "error"]
    for s in files.values():
        cmd += ["-i", str(item / s)]
    cmd += ["-filter_complex", f"amix=inputs={len(files)}:normalize=0[out]", "-map", "[out]", "-c:a", "pcm_s16le", str(mix)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise StemsError(f"mix failed: {r.stderr[-400:]}")
    _size_guard(mix, expected)
    times["mix_s"] = round(time.time() - ts, 1)
    res = {"stems": files, "mix": str(mix.relative_to(item)), "entries": len(plan["entries"]), "seconds": round(total / fps, 1), "times": times, "plan": "work/audio-plan.json", "flags": []}
    if compare:
        target = item / compare
        if not target.is_file():
            raise StemsError(f"no file to compare: {compare}")
        a, b = loudness(target), loudness(mix)
        res["compare"] = {"render": compare, "render_lufs": a["lufs"], "mix_lufs": b["lufs"], "gap_lu": round(abs((a["lufs"] or 0) - (b["lufs"] or 0)), 1)}
        if res["compare"]["gap_lu"] > 1.0:
            res["flags"].append(f"stems sum and render differ by {res['compare']['gap_lu']} LU: the audio plan and the composition disagree")
    times["total_s"] = round(time.time() - t0, 1)
    return res


def loudness(path: Path) -> dict:
    """Integrated loudness and true peak of one file, for comparing the stems' mix with a render's audio."""
    r = subprocess.run(["ffmpeg", "-v", "info", "-nostats", "-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True)
    txt = r.stderr
    import re
    i = txt.rfind("Integrated loudness")
    m = re.search(r"I:\s+(-?[\d.]+) LUFS", txt[i:]) if i >= 0 else None
    p = re.search(r"Peak:\s+(-?[\d.]+) dBFS", txt[i:]) if i >= 0 else None
    return {"lufs": float(m.group(1)) if m else None, "true_peak_dbtp": float(p.group(1)) if p else None}
