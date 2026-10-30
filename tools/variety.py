"""variety_check: read a shot list (shots.json) and say whether it repeats itself.

Counts devices, flags a device used in two consecutive beats, flags more than two text blocks on screen in one beat,
and flags a footage beat that asks for more seconds than its clip has. Advisory, from the plan's data, before any render.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path


def variety_check(path: Path) -> dict:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    beats = d.get("beats", [])
    devices = [b.get("device", "?") for b in beats]
    repeats = [{"beat": beats[i]["id"], "device": devices[i]} for i in range(1, len(devices)) if devices[i] == devices[i - 1]]
    cluttered = [{"beat": b["id"], "text_blocks": b.get("text_blocks", 0)} for b in beats if (b.get("text_blocks") or 0) > 2]
    too_long = [{"beat": b["id"], "asked": b.get("use_from", 0) + b.get("use_seconds", 0), "clip": b.get("asset_seconds")} for b in beats
                if b.get("asset_seconds") and (b.get("use_from", 0) + b.get("use_seconds", 0)) > b["asset_seconds"] + 1e-6]
    counts = Counter(devices)
    return {"beats": len(beats), "distinct_devices": len(counts), "device_counts": dict(counts), "consecutive_repeats": repeats,
            "cluttered_beats": cluttered, "footage_over_length": too_long,
            "ok": not repeats and not cluttered and not too_long}
