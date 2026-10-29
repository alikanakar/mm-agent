"""mm-agent structural tools, exposed as one MCP server (stdio).

Structure: create_item, record_gate, ledger_rebuild, ledger_query.
Money: tts, stt, music, sfx (ElevenLabs, tools/eleven.py); replicate, face_crop (Replicate, tools/replicate_api.py).
Free stock video: stock_search, stock_fetch (Wikimedia Commons, tools/stock.py).
Each paid call writes a receipt to the item's work/receipts.jsonl; the ledger sums them.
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

import eleven
import replicate_api
import stock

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
    """Rebuild projects/<project>/ledger.sqlite from the item folders. Tables: items(id, slug, path, format, register, platform, archetype, thread, idea, series, budget_usd, spent_usd, status), gates(item_id, ts, gate, decision, hash, note) and receipts(item_id, ts, tool, model, seconds, usd, file) from each item's work/receipts.jsonl. Safe to run any time."""
    p = _project(project)
    db = p / "ledger.sqlite"
    if db.exists():
        db.unlink()
    con = sqlite3.connect(db)
    con.executescript(
        "CREATE TABLE items(id INTEGER PRIMARY KEY, slug TEXT, path TEXT, format TEXT, register TEXT, platform TEXT, archetype TEXT, thread TEXT, idea TEXT, series TEXT, budget_usd REAL, spent_usd REAL, status TEXT);"
        "CREATE TABLE gates(item_id INTEGER, ts TEXT, gate TEXT, decision TEXT, hash TEXT, note TEXT);"
        "CREATE TABLE receipts(item_id INTEGER, ts TEXT, tool TEXT, model TEXT, seconds REAL, usd REAL, file TEXT);"
    )
    n = 0
    for d in _items(p):
        fm = _frontmatter(d / "plan.md")
        gates = _gate_lines(d / "log.md")
        rec = eleven.receipts(d)  # one receipts file per item, shared by every paid tool
        status = f"{gates[-1]['gate']} {gates[-1]['decision']}" if gates else "planned"
        item_id = int(d.name[:4])
        con.execute(
            "INSERT INTO items VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (item_id, d.name[5:], str(d.relative_to(ROOT)), fm.get("format", ""), fm.get("register", ""), fm.get("platform", ""),
             fm.get("archetype", ""), fm.get("thread", ""), fm.get("idea", ""), fm.get("series", ""), float(fm.get("budget_usd") or 0),
             round(sum(float(r.get("usd", 0)) for r in rec), 4), status),
        )
        con.executemany("INSERT INTO gates VALUES (?,?,?,?,?,?)", [(item_id, g["ts"], g["gate"], g["decision"], g["hash"], g["note"]) for g in gates])
        con.executemany("INSERT INTO receipts VALUES (?,?,?,?,?,?,?)", [(item_id, r.get("ts"), r.get("tool"), r.get("model"), r.get("seconds"), r.get("usd"), r.get("file")) for r in rec])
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


def _budget(folder: Path) -> float:
    """budget_usd from the latest plan.vN.md that carries one, else plan.md."""
    plans = sorted(folder.glob("plan.v*.md"), key=lambda p: int(re.search(r"v(\d+)", p.name).group(1)))
    for p in reversed(plans):
        b = _frontmatter(p).get("budget_usd")
        if b:
            return float(b)
    return float(_frontmatter(folder / "plan.md").get("budget_usd") or 0)


def _paid(project: str, item: str, fn, **kw) -> str:
    """Resolve item + config, run an ElevenLabs call, return JSON or an 'error:' line."""
    try:
        folder = _item_folder(item, project)
        cfg = eleven.load_config(_project(project))
        budget = _budget(folder)
        return json.dumps(fn(folder, cfg, budget, **kw), ensure_ascii=False)
    except (ValueError, eleven.ElevenError, KeyError, OSError) as e:
        return f"error: {e}"


@mcp.tool()
def tts(item: str, name: str, text: str, previous_text: str = "", next_text: str = "", voice: str = "", speed: float = 0, estimate_only: bool = False, project: str = "closemind") -> str:
    """Voice one scene with ElevenLabs (model and voice from brand/models.json; voice: a key of tts.voices there, e.g. a counterpart, or empty for the narrator; speed 0.7..1.2, 0 for the brand default). Writes work/audio/<name>.mp3 and <name>.words.json (word start/end seconds) and a receipt. One call per scene, text under max_chars_per_call; pass the neighbouring scenes' text as previous_text/next_text for continuity. Expression: put an audio tag in square brackets, lowercase English, before a sentence, e.g. "[excited] Meet closemind." Tags are not spoken and not billed as speech. Same text again returns the cached file for free. estimate_only=true returns the cost without calling. Refuses when the estimate is over the per-call limit or the plan's remaining budget_usd."""
    return _paid(project, item, eleven.tts, name=name, text=text, previous_text=previous_text, next_text=next_text, voice=voice, speed=speed, estimate_only=estimate_only)


@mcp.tool()
def stt(item: str, file: str, estimate_only: bool = False, project: str = "closemind") -> str:
    """Transcribe an audio or video file with ElevenLabs Scribe. file: path relative to the item folder or absolute. Writes work/audio/<stem>.transcript.json with text and word timings, plus a receipt. Billed per audio hour; estimate_only=true returns the cost first."""
    return _paid(project, item, eleven.stt, file=file, estimate_only=estimate_only)


@mcp.tool()
def music(item: str, name: str, prompt: str, length_ms: int, instrumental: bool = True, estimate_only: bool = False, project: str = "closemind") -> str:
    """Generate a music bed with ElevenLabs Music from a text prompt. length_ms 3000 up to max_length_ms in models.json. Writes work/audio/<name>.mp3 and a receipt. Billed per minute; estimate_only=true returns the cost first."""
    return _paid(project, item, eleven.music, name=name, prompt=prompt, length_ms=length_ms, instrumental=instrumental, estimate_only=estimate_only)


@mcp.tool()
def sfx(item: str, name: str, text: str, duration_seconds: float, loop: bool = False, estimate_only: bool = False, project: str = "closemind") -> str:
    """Generate one sound effect with ElevenLabs from a text description. duration_seconds 0.5 up to max_seconds in models.json; loop=true for a seamless loop. Writes work/audio/<name>.mp3 and a receipt. estimate_only=true returns the cost first."""
    return _paid(project, item, eleven.sfx, name=name, text=text, duration_seconds=duration_seconds, loop=loop, estimate_only=estimate_only)


def _replicate(project: str, item: str, fn, **kw) -> str:
    try:
        folder = _item_folder(item, project)
        cfg = replicate_api.load_config(_project(project))
        budget = _budget(folder)
        return json.dumps(fn(folder, cfg, budget, **kw), ensure_ascii=False)
    except (ValueError, replicate_api.ReplicateError, KeyError, OSError) as e:
        return f"error: {e}"


@mcp.tool()
def replicate(item: str, name: str, model: str, input: dict, kind: str = "images", estimate_only: bool = False, project: str = "closemind") -> str:
    """Run any Replicate model listed in brand/models.json (replicate.models, with its usd_per_run). input: the model's input object; local file paths in it (relative to the item folder) are uploaded for you. Every output file is downloaded to work/<kind>/<name>[-n].<ext> and a receipt is written; the same model+input again returns the cached files for free. estimate_only=true returns the cost first. Refuses over the per-call cap or the plan's remaining budget_usd."""
    return _replicate(project, item, replicate_api.run, name=name, model=model, input=input, kind=kind, estimate_only=estimate_only)


@mcp.tool()
def face_crop(item: str, image: str, name: str, pad: float = 0.35, project: str = "closemind") -> str:
    """Detect the faces in a generated still (chigozienri/mediapipe-face, about $0.0002) and save a padded square crop of each as work/images/<name>-face-<n>.png, left to right. Use the crops as image_input references in later generations to keep a character's face consistent. Returns the mask path, each crop with its box, and the cost."""
    return _replicate(project, item, replicate_api.face_crop, image=image, name=name, pad=pad)


def _stock(project: str, item: str, fn, **kw) -> str:
    try:
        folder = _item_folder(item, project)
        return json.dumps(fn(folder, stock.load_config(_project(project)), **kw), ensure_ascii=False)
    except (ValueError, stock.StockError, KeyError, OSError) as e:
        return f"error: {e}"


@mcp.tool()
def stock_search(item: str, query: str, max_seconds: float = 60, min_height: int = 720, limit: int = 10, kind: str = "video", project: str = "closemind") -> str:
    """Search Wikimedia Commons for stock video (kind=video) or still photographs (kind=image) that are free to use with no conditions (CC0 or public domain only; anything needing attribution is excluded). Returns title, description, licence, author, seconds, source size and the WebM derivatives available. Keyword search is loose: read the descriptions. Results are cached in the item's work/stock/."""
    return _stock(project, item, stock.search, query=query, max_seconds=max_seconds, min_height=min_height, limit=limit, kind=kind)


@mcp.tool()
def stock_fetch(item: str, title: str, max_height: int = 1080, project: str = "closemind") -> str:
    """Download one Commons video (a title from stock_search) as its best WebM derivative up to max_height into work/stock/, with a provenance sidecar JSON and a line in work/stock/sources.md. Refuses anything that is not CC0 or public domain without conditions. No cost."""
    return _stock(project, item, stock.fetch, title=title, max_height=max_height)


if __name__ == "__main__":
    mcp.run()
