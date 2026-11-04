"""variety_check: read a shot list (shots.json) and say whether it repeats itself and whether its footage fits its windows.

Notes: devices repeated in two consecutive beats, more than two text blocks in one beat, a footage beat that asks for
more than its clip has (plan time, from the row's own numbers).
Flag: a footage beat whose window is longer than the clip has left after its start offset. Known only once the clock
exists: the plan module (cues.ts beside the shot list) exports the beat windows from the words; the check reads them.
A drawn device has no length and never fails the fit. Advisory, from the plan's data, before any render.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import stems as stems_mod


def _windows(path: Path) -> tuple[dict[str, float], str]:
    """Beat id -> window seconds, from the plan module next to the shot list; empty when there is none yet."""
    module = path.parent / "cues.ts"
    if not module.is_file():
        return {}, "no plan module beside the shot list: windows unknown, footage checked against the rows' own numbers only"
    item = path.parents[2] if len(path.parents) > 2 else path.parent
    try:
        plan = stems_mod.export_plan(item, str(module.relative_to(item)))
    except (stems_mod.StemsError, ValueError) as e:
        return {}, f"plan module did not export windows: {str(e)[:160]}"
    fps = plan.get("fps") or 30
    return {b["id"]: round((b["to"] - b["from"] + 1) / fps, 2) for b in plan.get("beats") or []}, ""


def variety_check(path: Path) -> dict:
    path = Path(path).resolve()
    d = json.loads(path.read_text(encoding="utf-8"))
    beats = d.get("beats", [])
    devices = [b.get("device", "?") for b in beats]
    repeats = [{"beat": beats[i]["id"], "device": devices[i]} for i in range(1, len(devices)) if devices[i] == devices[i - 1]]
    cluttered = [{"beat": b["id"], "text_blocks": b.get("text_blocks", 0)} for b in beats if (b.get("text_blocks") or 0) > 2]
    too_long = [{"beat": b["id"], "asked": b.get("use_from", 0) + b.get("use_seconds", 0), "clip": b.get("asset_seconds")} for b in beats
                if b.get("asset_seconds") and b.get("use_seconds") and (b.get("use_from", 0) + b.get("use_seconds", 0)) > b["asset_seconds"] + 1e-6]
    windows, why = _windows(path)
    fit = []
    for b in beats:
        if not b.get("asset_seconds") or b["id"] not in windows:
            continue
        left = round(b["asset_seconds"] - (b.get("use_from") or 0), 2)
        if windows[b["id"]] > left + 1e-6:
            fit.append({"beat": b["id"], "window_s": windows[b["id"]], "clip_left_s": left, "short_by_s": round(windows[b["id"]] - left, 2)})
    counts = Counter(devices)
    res = {"beats": len(beats), "distinct_devices": len(counts), "device_counts": dict(counts),
           "flags": [f"footage runs out before its beat ends: {f['beat']} needs {f['window_s']} s, the clip has {f['clip_left_s']} s left from its start offset" for f in fit],
           "notes": {"consecutive_repeats": repeats, "cluttered_beats": cluttered, "footage_over_claimed_length": too_long},
           "fit": {"windows_known": bool(windows), "beats_with_windows": len(windows), "footage_over_window": fit}}
    if why:
        res["fit"]["why"] = why
    return res
