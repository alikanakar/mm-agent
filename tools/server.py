"""mm-agent structural tools, exposed as one MCP server (stdio).

Four tools: create_item, record_gate, ledger_rebuild, ledger_query.
The ledger is an index rebuilt from the item folders; nothing writes rows directly.
Run: .venv/bin/python tools/server.py   (registered in .mcp.json)
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from mcp.server.mcpserver import MCPServer

ROOT = Path(__file__).resolve().parent.parent
PROJECTS = ROOT / "projects"
SUBDIRS = ["copy", "work", "checks", "results"]
GATES = {"gate1", "gate2", "posted"}
DECISIONS = {"approved", "rejected"}
LOG_RE = re.compile(r'^(\S+) (\S+) (\S+)(?: (sha256:[0-9a-f]{64}))?(?: "(.*)")?$')

mcp = MCPServer("mm")


def _project(name: str) -> Path:
    p = PROJECTS / name
    if not p.is_dir():
        raise ValueError(f"no project folder: projects/{name}")
    return p


def _items(project: Path) -> list[Path]:
    out = project / "output"
    return sorted(d for d in out.iterdir() if d.is_dir() and re.match(r"^\d{4}-", d.name)) if out.is_dir() else []


def _frontmatter(plan: Path) -> dict:
    text = plan.read_text(encoding="utf-8") if plan.is_file() else ""
    m = re.match(r"^---\n(.*?)\n---", text, re.S)
    fm: dict[str, str] = {}
    if m:
        for line in m.group(1).splitlines():
            if ":" in line and not line.startswith(" "):
                k, v = line.split(":", 1)
                fm[k.strip()] = v.split("#", 1)[0].strip()
    return fm


def _gate_lines(log: Path) -> list[dict]:
    rows = []
    if not log.is_file():
        return rows
    for line in log.read_text(encoding="utf-8").splitlines():
        m = LOG_RE.match(line.strip())
        if m:
            rows.append({"ts": m.group(1), "gate": m.group(2), "decision": m.group(3), "hash": m.group(4) or "", "note": m.group(5) or ""})
    return rows


@mcp.tool()
def create_item(slug: str, project: str = "closemind") -> str:
    """Create the next item folder: output/<4-digit id>-<slug>/ with copy/, work/, checks/, results/ and an empty plan.md and log.md. Returns the folder path. Call once per item, before writing the plan."""
    try:
        p = _project(project)
    except ValueError as e:
        return f"error: {e}"
    slug = re.sub(r"[^a-z0-9]+", "-", slug.lower()).strip("-")
    if not slug:
        return "error: slug must contain letters or digits"
    ids = [int(d.name[:4]) for d in _items(p)]
    item = p / "output" / f"{max(ids, default=0) + 1:04d}-{slug}"
    for sub in SUBDIRS:
        (item / sub).mkdir(parents=True, exist_ok=True)
    (item / "plan.md").touch()
    (item / "log.md").touch()
    return str(item.relative_to(ROOT))


def _item_folder(item: str, project: str) -> Path:
    """Accept the path create_item returned, or just the folder name (e.g. 0001-slug) under the project's output/."""
    candidates = [ROOT / item, _project(project) / "output" / item, _project(project) / "output" / Path(item).name]
    for c in candidates:
        if (c / "plan.md").is_file():
            return c
    raise ValueError(f"not an item folder: {item}. Pass the path create_item returned, e.g. projects/{project}/output/0001-slug")


@mcp.tool()
def record_gate(item: str, gate: str, decision: str, note: str = "", project: str = "closemind") -> str:
    """Append one gate line to the item's log.md. item: the path create_item returned (projects/<p>/output/NNNN-slug) or just NNNN-slug. gate: gate1 | gate2 | posted. decision: approved | rejected, or the post URL when gate is 'posted'. gate1 approval also records the sha256 of plan.md, which freezes it. Returns the line written, or a line starting with 'error:'."""
    try:
        folder = _item_folder(item, project)
    except ValueError as e:
        return f"error: {e}"
    if gate not in GATES:
        return f"error: gate must be one of {sorted(GATES)}"
    if gate != "posted" and decision not in DECISIONS:
        return f"error: decision must be one of {sorted(DECISIONS)}"
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    parts = [ts, gate, decision]
    if gate == "gate1" and decision == "approved":
        parts.append("sha256:" + hashlib.sha256((folder / "plan.md").read_bytes()).hexdigest())
    note = note.replace('"', "'").replace("\n", " ").strip()
    line = " ".join(parts) + (f' "{note}"' if note else "")
    with (folder / "log.md").open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    return line


@mcp.tool()
def ledger_rebuild(project: str = "closemind") -> str:
    """Rebuild projects/<project>/ledger.sqlite from the item folders. Tables: items(id, slug, path, format, register, platform, archetype, thread, idea, series, budget_usd, status) and gates(item_id, ts, gate, decision, hash, note). Safe to run any time."""
    p = _project(project)
    db = p / "ledger.sqlite"
    if db.exists():
        db.unlink()
    con = sqlite3.connect(db)
    con.executescript(
        "CREATE TABLE items(id INTEGER PRIMARY KEY, slug TEXT, path TEXT, format TEXT, register TEXT, platform TEXT, archetype TEXT, thread TEXT, idea TEXT, series TEXT, budget_usd REAL, status TEXT);"
        "CREATE TABLE gates(item_id INTEGER, ts TEXT, gate TEXT, decision TEXT, hash TEXT, note TEXT);"
    )
    n = 0
    for d in _items(p):
        fm = _frontmatter(d / "plan.md")
        gates = _gate_lines(d / "log.md")
        status = f"{gates[-1]['gate']} {gates[-1]['decision']}" if gates else "planned"
        item_id = int(d.name[:4])
        con.execute(
            "INSERT INTO items VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (item_id, d.name[5:], str(d.relative_to(ROOT)), fm.get("format", ""), fm.get("register", ""), fm.get("platform", ""),
             fm.get("archetype", ""), fm.get("thread", ""), fm.get("idea", ""), fm.get("series", ""), float(fm.get("budget_usd") or 0), status),
        )
        con.executemany("INSERT INTO gates VALUES (?,?,?,?,?,?)", [(item_id, g["ts"], g["gate"], g["decision"], g["hash"], g["note"]) for g in gates])
        n += 1
    con.commit()
    con.close()
    return f"rebuilt {db.relative_to(ROOT)}: {n} items"


@mcp.tool()
def ledger_query(sql: str, project: str = "closemind") -> str:
    """Run a read-only SQL query against projects/<project>/ledger.sqlite and return rows as JSON. Example: SELECT id, slug, archetype FROM items WHERE format='tweet' ORDER BY id DESC LIMIT 5"""
    db = _project(project) / "ledger.sqlite"
    if not db.exists():
        ledger_rebuild(project)
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in con.execute(sql).fetchall()]
    finally:
        con.close()
    return json.dumps(rows, ensure_ascii=False)


if __name__ == "__main__":
    mcp.run()
