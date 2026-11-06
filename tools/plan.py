"""The item's plan as settings. The plan header (the YAML-like block between --- lines at the top of plan.md and plan.vN.md)
is the item's contract; tools read it for what the human approved. A key in the latest plan.vN.md wins over plan.md.
Keys tools read today: budget_usd, samples_budget_usd, voice (a key of tts.voices in the brand's models.json, or a voice id),
scene (the composition's entry file under the item, for the render, stems and variety tools when a call names none),
clock (what sets the piece's length: voice, music, length, footage or screen-text; read by the agent, not by a tool yet),
cap_<task> (raises the sanity cap for one task on this item, approved with the budget at Gate 1; read by the guards).
"""
from __future__ import annotations

import re
from pathlib import Path


def frontmatter(plan: Path) -> dict:
    text = plan.read_text(encoding="utf-8") if plan.is_file() else ""
    m = re.match(r"^---\n(.*?)\n---", text, re.S)
    fm: dict[str, str] = {}
    if m:
        for line in m.group(1).splitlines():
            if ":" in line and not line.startswith(" "):
                k, v = line.split(":", 1)
                fm[k.strip()] = v.split("#", 1)[0].strip()
    return fm


def setting(item: Path, key: str, default: str = "") -> str:
    """The value of a plan header key: the latest plan.vN.md that carries it, else plan.md, else the default."""
    plans = sorted(item.glob("plan.v*.md"), key=lambda p: int(re.search(r"v(\d+)", p.name).group(1)))
    for p in reversed(plans):
        v = frontmatter(p).get(key)
        if v:
            return v
    return frontmatter(item / "plan.md").get(key) or default


def cap(item: Path, cfg: dict, task: str) -> float:
    """The per-call sanity cap for a task: the plan header's cap_<task> wins, then the provider's caps[task], then caps.default."""
    v = setting(item, f"cap_{task.replace('-', '_')}") or setting(item, f"cap_{task}")
    if v:
        return float(v)
    caps = cfg.get("caps", {})
    return float(caps.get(task, caps.get("default", 0.25)))
