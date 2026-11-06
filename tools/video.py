"""Local video tools (free): frames out of a clip. The first and last frames feed video models that continue a shot;
frames at given seconds are for looking. ffmpeg only.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path


class VideoError(Exception):
    pass


def info(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate,nb_frames:format=duration", "-of", "json", str(path)], capture_output=True, text=True)
    if out.returncode != 0:
        raise VideoError(f"ffprobe failed on {path.name}")
    d = json.loads(out.stdout)
    st = (d.get("streams") or [{}])[0]
    num, den = (str(st.get("r_frame_rate", "0/1")).split("/") + ["1"])[:2]
    fps = float(num) / float(den or 1) if float(den or 1) else 0
    return {"seconds": round(float((d.get("format") or {}).get("duration") or 0), 3), "width": st.get("width"), "height": st.get("height"), "fps": round(fps, 3), "frames": int(st["nb_frames"]) if st.get("nb_frames") else None}


def _grab(src: Path, out: Path, seek: float | None, last: bool = False) -> None:
    if last:
        # start one second before the end and keep overwriting one output: the last decoded frame remains. Exact, unlike seeking to a guessed time
        cmd = ["ffmpeg", "-y", "-v", "error", "-sseof", "-1", "-i", str(src), "-update", "1", "-q:v", "1", str(out)]
    else:
        cmd = ["ffmpeg", "-y", "-v", "error"] + (["-ss", f"{seek:.3f}"] if seek else []) + ["-i", str(src), "-frames:v", "1", "-q:v", "1", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not out.is_file():
        raise VideoError(f"ffmpeg could not grab a frame: {r.stderr[-300:]}")


def frames(item: Path, video: str, name: str = "", which: str = "first,last", at: str = "", fmt: str = "png") -> dict:
    """Write frames under work/frames/: <name>-first, <name>-last, and <name>-<seconds>s for each value in `at`."""
    src = (item / video) if (item / video).is_file() else Path(video)
    if not src.is_file():
        raise VideoError(f"no such video: {video}")
    stem = re.sub(r"[^a-z0-9]+", "-", (name or src.stem).lower()).strip("-")
    outdir = item / "work" / "frames"
    outdir.mkdir(parents=True, exist_ok=True)
    meta = info(src)
    files = {}
    wants = [w.strip() for w in which.split(",") if w.strip()]
    if "first" in wants:
        f = outdir / f"{stem}-first.{fmt}"
        _grab(src, f, None)
        files["first"] = str(f.relative_to(item))
    if "last" in wants:
        f = outdir / f"{stem}-last.{fmt}"
        _grab(src, f, None, last=True)
        files["last"] = str(f.relative_to(item))
    for t in [x.strip() for x in at.split(",") if x.strip()]:
        sec = float(t)
        if sec < 0 or sec > meta["seconds"]:
            raise VideoError(f"{sec} s is outside the clip ({meta['seconds']} s)")
        f = outdir / f"{stem}-{t.replace('.', 'p')}s.{fmt}"
        _grab(src, f, sec)
        files[f"{t}s"] = str(f.relative_to(item))
    return {"video": str(src.relative_to(item)) if src.is_relative_to(item) else str(src), **meta, "frames": files}


def working_copy(path: Path, height: int = 480, crf: int = 23) -> dict:
    """A small H.264 copy beside the original, <stem>.<height>p.mp4, index in front, audio kept: for uploads and for
    watching. The original stays untouched and is what the shot table names. Skipped when the copy exists and is newer."""
    if not path.is_file():
        raise VideoError(f"no such video: {path}")
    out = path.with_name(f"{path.stem}.{height}p.mp4")
    meta = info(path)
    if out.is_file() and out.stat().st_mtime >= path.stat().st_mtime:
        return {"file": str(out), "copied": False, "seconds": meta["seconds"]}
    if (meta.get("height") or 0) <= height and path.suffix.lower() == ".mp4":
        vf = []
    else:
        vf = ["-vf", f"scale=-2:'min({height},ih)'"]
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(path)] + vf + ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise VideoError(f"ffmpeg could not make the copy: {r.stderr[-300:]}")
    return {"file": str(out), "copied": True, "seconds": meta["seconds"], "bytes": out.stat().st_size}


def cut(path: Path, out: Path, start: float, length: float) -> Path:
    """A part of a clip, re-encoded so it starts exactly at `start`."""
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-i", str(path), "-t", f"{length:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(out)], capture_output=True, text=True)
    if r.returncode != 0 or not out.is_file():
        raise VideoError(f"ffmpeg could not cut the part: {r.stderr[-300:]}")
    return out
