"""Checks: measurements of a render, a still or the audio stems. They report numbers; they never block. The only flag a
measurement raises on its own is physics (a true peak above 0 dBTP); everything else is read against the plan (skills/check).

check(file): one ffmpeg pass over the file (about 0.2 s per second of 1080p video; progress in work/check-progress.txt, out_time line):
  what the file is (length, size, dimensions, fps, codecs); for video a luma scan of every frame (dark dips,
  dark runs, frozen runs), loudness (integrated LUFS, true peak, mean volume), silence stretches; for an image its
  dimensions and format. Returns JSON and, with write=True, appends a "numbers" block under a version heading in checks/report.md.
audio_profile(stems_dir): per-second loudness of each stem, the quiet points of the music stem (where to cut or fade),
  the moments where music is loud against the voice, a PNG chart next to the report.
Thresholds are defaults, not rules: a long black hold or a loud hit the plan calls deliberate is listed, not failed.
"""
from __future__ import annotations

import json
import math
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path


class CheckError(Exception):
    pass


ROOT = Path(__file__).resolve().parent.parent


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ff(args: list[str]) -> str:
    out = subprocess.run(["ffmpeg", "-hide_banner", "-nostats"] + args, capture_output=True, text=True)
    return out.stdout + out.stderr


def _probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration,size,format_name:stream=codec_type,codec_name,width,height,r_frame_rate,nb_frames",
                          "-of", "json", str(path)], capture_output=True, text=True)
    if out.returncode != 0:
        raise CheckError(f"ffprobe failed on {path}")
    d = json.loads(out.stdout)
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in d.get("streams", []) if s.get("codec_type") == "audio"), {})
    num, den = (v.get("r_frame_rate", "0/1").split("/") + ["1"])[:2]
    return {"seconds": round(float(d.get("format", {}).get("duration") or 0), 3), "bytes": int(d.get("format", {}).get("size") or 0),
            "format": d.get("format", {}).get("format_name"), "width": v.get("width"), "height": v.get("height"),
            "fps": round(float(num) / float(den or 1), 3) if v and float(den or 1) else None, "video_codec": v.get("codec_name"), "audio_codec": a.get("codec_name"), "has_audio": bool(a)}


def _luma(path: Path) -> list[float]:
    text = _ff(["-i", str(path), "-vf", "signalstats,metadata=print:key=lavfi.signalstats.YAVG", "-an", "-f", "null", "-"])
    return [float(m.group(1)) for m in re.finditer(r"YAVG=([\d.]+)", text)]


def _one_pass(path: Path, has_video: bool, has_audio: bool, progress_file: Path | None, noise_db: float = -50, min_s: float = 1.5) -> dict:
    """Everything in one decode: luma per frame, loudness, volume, silences. Progress (out_time) is written to progress_file."""
    args = ["-i", str(path)]
    if has_video:
        args += ["-vf", "signalstats,metadata=print:key=lavfi.signalstats.YAVG"]
    else:
        args += ["-vn"]
    if has_audio:
        args += ["-af", f"ebur128=peak=true,volumedetect,silencedetect=noise={noise_db}dB:d={min_s}"]
    else:
        args += ["-an"]
    if progress_file:
        progress_file.parent.mkdir(parents=True, exist_ok=True)
        args += ["-progress", str(progress_file)]
    text = _ff(args + ["-f", "null", "-"])
    luma = [float(m.group(1)) for m in re.finditer(r"YAVG=([\d.]+)", text)]
    tail = text[text.rfind("Summary:"):] if "Summary:" in text else ""
    def grab(label):
        m = re.search(label + r":\s*(-?[\d.]+)", tail)
        return float(m.group(1)) if m else None
    mean = re.search(r"mean_volume:\s*(-?[\d.]+)", text); peak = re.search(r"max_volume:\s*(-?[\d.]+)", text)
    starts = [float(m.group(1)) for m in re.finditer(r"silence_start:\s*(-?[\d.]+)", text)]
    ends = [float(m.group(1)) for m in re.finditer(r"silence_end:\s*(-?[\d.]+)", text)]
    return {
        "luma": luma,
        "loudness": {"integrated_lufs": grab("I"), "range_lu": grab("LRA"), "true_peak_dbtp": grab("Peak"), "mean_volume_db": float(mean.group(1)) if mean else None, "max_volume_db": float(peak.group(1)) if peak else None} if has_audio else None,
        "silences": [{"start": round(s, 2), "end": round(e, 2)} for s, e in zip(starts, ends)] if has_audio else [],
    }


def _runs(flags: list[bool]) -> list[tuple[int, int]]:
    runs, start = [], None
    for i, f in enumerate(flags + [False]):
        if f and start is None:
            start = i
        elif not f and start is not None:
            runs.append((start, i - 1)); start = None
    return runs


def _loudness(path: Path) -> dict:
    text = _ff(["-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"])
    tail = text[text.rfind("Summary:"):] if "Summary:" in text else ""
    def grab(label):
        m = re.search(label + r":\s*(-?[\d.]+)", tail)
        return float(m.group(1)) if m else None
    vol = _ff(["-i", str(path), "-af", "volumedetect", "-f", "null", "-"])
    mean = re.search(r"mean_volume:\s*(-?[\d.]+)", vol); peak = re.search(r"max_volume:\s*(-?[\d.]+)", vol)
    return {"integrated_lufs": grab("I"), "range_lu": grab("LRA"), "true_peak_dbtp": grab("Peak"), "mean_volume_db": float(mean.group(1)) if mean else None, "max_volume_db": float(peak.group(1)) if peak else None}


def _silences(path: Path, noise_db: float = -50, min_s: float = 1.5) -> list[dict]:
    text = _ff(["-i", str(path), "-af", f"silencedetect=noise={noise_db}dB:d={min_s}", "-f", "null", "-"])
    starts = [float(m.group(1)) for m in re.finditer(r"silence_start:\s*(-?[\d.]+)", text)]
    ends = [float(m.group(1)) for m in re.finditer(r"silence_end:\s*(-?[\d.]+)", text)]
    return [{"start": round(s, 2), "end": round(e, 2)} for s, e in zip(starts, ends)]


def check(item: Path, file: str, write: bool = False, version_label: str = "", dark_luma: float = 12.0, edge_seconds: float = 2.5) -> dict:
    path = (item / file) if not Path(file).is_absolute() else Path(file)
    if not path.is_file():
        raise CheckError(f"no such file: {file}")
    info = _probe(path)
    res: dict = {"file": str(path.relative_to(item)) if path.is_relative_to(item) else str(path), "checked_at": _now(), **info}
    if info.get("width") and not info.get("has_audio") and (info.get("format") or "").split(",")[0] in ("image2", "png_pipe", "jpeg_pipe", "mjpeg"):
        res["kind"] = "image"
        return res
    if not info.get("width"):
        res["kind"] = "audio"
        one = _one_pass(path, False, True, item / "work" / "check-progress.txt")
        res["loudness"] = one["loudness"]; res["silences"] = one["silences"]
        return res
    res["kind"] = "video"
    import time as _time
    t0 = _time.time()
    est = round(max(5.0, info["seconds"] * 0.2), 0)  # about 0.2 s of work per second of 1080p video on this machine
    res["estimated_seconds"] = est
    one = _one_pass(path, True, bool(info.get("has_audio")), item / "work" / "check-progress.txt")
    tp = (one.get("loudness") or {}).get("true_peak_dbtp")
    res["flags"] = [f"true peak {tp} dBTP, above 0: clipping"] if tp is not None and tp > 0 else []
    luma = one["luma"]
    fps = info.get("fps") or 30
    edge = int(edge_seconds * fps)
    n = len(luma)
    res["frames"] = n
    # dark frames away from the fades at both ends
    dark = [v < dark_luma for v in luma]
    inner = [(i, v) for i, v in enumerate(luma) if edge <= i < n - edge]
    runs = [(a, b) for a, b in _runs(dark) if b >= edge and a < n - edge]
    isolated = [i for i, v in inner if v < dark_luma and (luma[max(0, i - 1)] >= dark_luma * 2 or luma[min(n - 1, i + 1)] >= dark_luma * 2)]
    res["dark"] = {"threshold_luma": dark_luma, "isolated_dark_frames": isolated[:50], "isolated_count": len(isolated),
                   "dark_runs": [{"from": a, "to": b, "seconds": round((b - a + 1) / fps, 2)} for a, b in runs if b - a + 1 >= 3][:30]}
    # frozen runs: consecutive identical luma for more than 1.5 s is a hint, not proof
    same = [i > 0 and abs(luma[i] - luma[i - 1]) < 0.001 for i in range(n)]
    res["frozen_runs"] = [{"from": a, "to": b, "seconds": round((b - a + 1) / fps, 2)} for a, b in _runs(same) if (b - a + 1) / fps >= 1.5][:30]
    if info.get("has_audio"):
        res["loudness"] = one["loudness"]
        res["silences"] = one["silences"]
    res["took_seconds"] = round(_time.time() - t0, 1)
    if write:
        rep = item / "checks" / "report.md"
        rep.parent.mkdir(parents=True, exist_ok=True)
        label = version_label or Path(file).name
        lines = [f"\n### Numbers for {label} ({res['checked_at']})", f"- file: {res['file']}, {info['seconds']} s, {info['width']}x{info['height']} at {info['fps']} fps, {info['video_codec']}+{info['audio_codec']}, {round(info['bytes']/1e6,1)} MB"]
        if res["kind"] == "video":
            d = res["dark"]
            lines.append(f"- dark frames (luma under {dark_luma}) away from the ends: {d['isolated_count']} isolated" + (f" at {d['isolated_dark_frames'][:12]}" if d['isolated_dark_frames'] else "") + (f"; dark runs: {d['dark_runs']}" if d['dark_runs'] else "; no dark runs"))
            lines.append(f"- frozen runs over 1.5 s: {res['frozen_runs'] or 'none'}")
        if res.get("loudness"):
            L = res["loudness"]
            lines.append(f"- loudness: integrated {L['integrated_lufs']} LUFS, range {L['range_lu']} LU, true peak {L['true_peak_dbtp']} dBTP, mean {L['mean_volume_db']} dB, max {L['max_volume_db']} dB")
            lines.append(f"- silences over 1.5 s: {res['silences'] or 'none'}")
        lines.append(f"- flags: {res.get('flags') or 'none'}; the rest are notes, read against the plan")
        with rep.open("a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        res["report"] = str(rep.relative_to(item))
    return res


def motion(item: Path, file: str, static_threshold: float = 1.2, max_static_seconds: float = 3.0, write: bool = False, version_label: str = "") -> dict:
    """How much the picture changes, second by second. One ffmpeg pass: each frame is differenced with the previous one and
    the mean brightness of that difference is read per frame, then averaged per second (0 = frozen, 255 = everything changed).
    Stretches below static_threshold for longer than max_static_seconds are listed. Advisory: a deliberate hold is fine."""
    path = (item / file) if not Path(file).is_absolute() else Path(file)
    if not path.is_file():
        raise CheckError(f"no such file: {file}")
    info = _probe(path)
    fps = info.get("fps") or 24
    text = _ff(["-i", str(path), "-vf", "tblend=all_mode=difference,signalstats,metadata=print:key=lavfi.signalstats.YAVG", "-an", "-f", "null", "-"])
    vals = [float(m.group(1)) for m in re.finditer(r"YAVG=([\d.]+)", text)]
    n = int(math.ceil(len(vals) / fps))
    per_sec = [round(sum(vals[int(i * fps):int((i + 1) * fps)]) / max(1, len(vals[int(i * fps):int((i + 1) * fps)])), 2) for i in range(n)]
    flags = [v < static_threshold for v in per_sec]
    stretches = [{"from_s": a, "to_s": b, "seconds": b - a + 1, "mean_change": round(sum(per_sec[a:b + 1]) / (b - a + 1), 2)} for a, b in _runs(flags) if b - a + 1 > max_static_seconds]
    res = {"file": str(path.relative_to(item)) if path.is_relative_to(item) else str(path), "seconds": n, "per_second_change": per_sec,
           "mean_change": round(sum(per_sec) / max(1, n), 2), "static_threshold": static_threshold, "static_stretches": stretches, "checked_at": _now()}
    if write:
        rep = item / "checks" / "report.md"
        rep.parent.mkdir(parents=True, exist_ok=True)
        with rep.open("a", encoding="utf-8") as f:
            f.write(f"\n### Motion for {version_label or Path(file).name} ({res['checked_at']})\n- mean visual change per second {res['mean_change']} (0 frozen, 255 total); static stretches over {max_static_seconds} s: {stretches or 'none'}\n- advisory: a deliberate hold is on purpose\n")
        res["report"] = str(rep.relative_to(item))
    return res


def _per_second_lufs(path: Path) -> list[float]:
    """Momentary loudness sampled by ebur128 every 100 ms, averaged per second (in LUFS; -inf for digital silence)."""
    text = _ff(["-i", str(path), "-af", "ebur128", "-f", "null", "-"])
    vals = [(float(m.group(1)), float(m.group(2))) for m in re.finditer(r"t:\s*([\d.]+)\s+TARGET:[^M]*M:\s*(-?[\d.]+|-inf)", text.replace("-inf", "-120"))]
    if not vals:
        return []
    secs = int(math.ceil(vals[-1][0])) + 1
    buckets = [[] for _ in range(secs)]
    for t, m in vals:
        buckets[min(secs - 1, int(t))].append(m)
    return [round(sum(b) / len(b), 1) if b else -120.0 for b in buckets]


def audio_profile(item: Path, stems_dir: str, music_quiet_drop_lu: float = 8.0, music_over_voice_lu: float = -6.0, write: bool = False, version_label: str = "") -> dict:
    d = item / stems_dir
    if not d.is_dir():
        raise CheckError(f"no stems folder: {stems_dir}")
    stems = {p.stem: _per_second_lufs(p) for p in sorted(d.glob("*.wav"))}
    if not stems:
        raise CheckError(f"no wav stems in {stems_dir}")
    n = max(len(v) for v in stems.values())
    for k in stems:
        stems[k] = stems[k] + [-120.0] * (n - len(stems[k]))
    res: dict = {"stems_dir": stems_dir, "seconds": n, "per_second_lufs": stems, "profiled_at": _now()}
    music = stems.get("music"); voice = stems.get("voice")
    if music:
        audible = [v for v in music if v > -60]
        med = sorted(audible)[len(audible) // 2] if audible else -120
        quiet = [i for i, v in enumerate(music) if -60 < v < med - music_quiet_drop_lu] + [i for i, v in enumerate(music) if v <= -60 and i > 0 and music[i - 1] > -60]
        res["music_median_lufs"] = med
        res["music_quiet_seconds"] = sorted(set(quiet))[:200]
        if voice:
            # a speaking second: within 8 LU of the voice's own median, so pauses between sentences do not count as clashes
            vaud = sorted(v for v in voice if v > -60)
            vmed = vaud[len(vaud) // 2] if vaud else -120
            res["voice_median_lufs"] = vmed
            clashes = [{"second": i, "music": music[i], "voice": voice[i], "music_minus_voice_lu": round(music[i] - voice[i], 1)} for i in range(n) if voice[i] > vmed - 8 and music[i] - voice[i] > music_over_voice_lu]
            res["music_loud_under_voice"] = clashes[:100]
            res["music_loud_under_voice_count"] = len(clashes)
        jumps = [{"second": i, "rise_lu": round(music[i] - music[i - 1], 1)} for i in range(1, n) if music[i] > -60 and music[i - 1] > -60 and music[i] - music[i - 1] >= 6]
        res["music_sudden_rises"] = jumps[:50]
    # chart
    try:
        from PIL import Image, ImageDraw
        w, h = max(600, min(2400, n * 6)), 320
        img = Image.new("RGB", (w, h), (18, 18, 22)); dr = ImageDraw.Draw(img)
        colors = {"voice": (240, 230, 210), "music": (255, 170, 80), "sfx": (120, 200, 255), "ambience": (140, 220, 170)}
        lo, hi = -60.0, -6.0
        for y_l in range(-60, 0, 12):
            y = h - 20 - (y_l - lo) / (hi - lo) * (h - 40)
            dr.line([(40, y), (w - 10, y)], fill=(40, 40, 48)); dr.text((2, y - 6), f"{y_l}", fill=(120, 120, 130))
        for k, vals in stems.items():
            c = colors.get(k, (200, 200, 200)); pts = []
            for i, v in enumerate(vals):
                x = 40 + i / max(1, n - 1) * (w - 50); y = h - 20 - (max(lo, min(hi, v)) - lo) / (hi - lo) * (h - 40)
                pts.append((x, y))
            if len(pts) > 1:
                dr.line(pts, fill=c, width=2)
        for i, s in enumerate(res.get("music_quiet_seconds", [])):
            x = 40 + s / max(1, n - 1) * (w - 50); dr.line([(x, h - 20), (x, h - 12)], fill=(255, 170, 80))
        for i, (k, c) in enumerate(colors.items()):
            if k in stems:
                dr.rectangle([50 + i * 120, 4, 62 + i * 120, 16], fill=c); dr.text((66 + i * 120, 4), k, fill=(200, 200, 210))
        out = item / "checks" / f"loudness-{Path(stems_dir).name}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        img.save(out)
        res["chart"] = str(out.relative_to(item))
    except Exception as e:  # the numbers matter more than the picture
        res["chart_error"] = str(e)
    if write:
        rep = item / "checks" / "report.md"
        lines = [f"\n### Mix numbers for {version_label or Path(stems_dir).name} ({res['profiled_at']})",
                 f"- stems: {', '.join(stems)}; {n} s; chart: {res.get('chart', 'none')}"]
        if music:
            lines.append(f"- music median {res['music_median_lufs']} LUFS; quiet points (cut or fade here): {res['music_quiet_seconds'][:40]}")
            if voice:
                lines.append(f"- music louder than {music_over_voice_lu} LU under speech at {res['music_loud_under_voice_count']} seconds" + (f": {[c['second'] for c in res['music_loud_under_voice'][:30]]}" if res['music_loud_under_voice_count'] else ""))
            lines.append(f"- sudden music rises (6 LU or more in one second): {[j['second'] for j in res['music_sudden_rises']] or 'none'}")
        lines.append("- notes, not flags: read against the plan")
        with rep.open("a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        res["report"] = str(rep.relative_to(item))
    return res
