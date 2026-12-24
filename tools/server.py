"""mm-agent tools, exposed as one MCP server (stdio). This file is the only place tools are defined; modules implement them.

Structure: create_project, create_item, move_item, record_gate, ledger_rebuild, ledger_query.
Money: tts, stt, music, sfx (ElevenLabs, eleven.py); replicate, face_crop, generate_video and the other task tools (Replicate, replicate_api.py).
Archive: stock_search, stock_fetch (Wikimedia Commons, stock.py; policy unrestricted or credited).
Local and free: render, stitch (render.py); check, audio_profile (checks.py); working_copy, trim (images.py); audio_* (audio.py); source_check (research.py).
Config is two layers: tools/models.json (core) with the brand's models.json over it (config.py).
Each paid call writes a receipt to the item's work/receipts.jsonl; the ledger sums them. Before Gate 1 only samples_budget_usd may be spent.
Run: .venv/bin/python tools/server.py   (registered in .mcp.json)
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from mcp.server.mcpserver import MCPServer

import audio as audio_mod
import checks
import config
import eleven
import envkeys
import plan as plan_mod
import images
import render as render_mod
import replicate_api
import research
import stems as stems_mod
import stock
import variety
import video as video_mod

ROOT = Path(__file__).resolve().parent.parent
envkeys.load()  # the repo's .env into the environment, once; tools then read os.environ
PROJECTS = ROOT / "projects"
SUBDIRS = ["copy", "work", "checks", "results", "renders", "work/scene", "work/public", "work/audio", "work/images", "work/stock", "work/video", "work/frames"]
PUBLIC_LINKS = {"audio": "../audio", "images": "../images", "stock": "../stock", "frames": "../frames", "video": "../video"}
PLAN_HEADINGS = ["Brief", "Goal", "Audience", "Concept", "Research", "Script", "Shot list", "Assets", "Characters", "Choices for you", "Acceptance criteria", "Budget", "Open questions"]
GATES = {"gate1", "gate2", "posted"}
DECISIONS = {"approved", "rejected"}
LOG_RE = re.compile(r'^(\S+) (\S+) (\S+)(?: (sha256:[0-9a-f]{64}))?(?: "(.*)")?$')

mcp = MCPServer("mm")


def _project(name: str) -> Path:
    if not name:
        dirs = sorted(d.name for d in PROJECTS.iterdir() if d.is_dir() and not d.name.startswith(".")) if PROJECTS.is_dir() else []
        if len(dirs) == 1:
            return PROJECTS / dirs[0]
        if not dirs:
            raise ValueError("no project named and none exist; create projects/<name>/ first")
        raise ValueError(f"no project named and several exist, name one: {', '.join(dirs)}")
    p = PROJECTS / name
    if not p.is_dir():
        raise ValueError(f"no project folder: projects/{name}")
    return p


def _items(project: Path) -> list[Path]:
    out = project / "output"
    return sorted(d for d in out.iterdir() if d.is_dir() and re.match(r"^\d{4}-", d.name)) if out.is_dir() else []


_frontmatter = plan_mod.frontmatter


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
def create_project(name: str) -> str:
    """Scaffold a new brand: projects/<name>/ with brand/ (stub BRAND.md, claims.md, taste.md, tokens.json, models.json; examples/; assets/ with logos, fonts, images, video, audio/foley, audio/music and the sound-library index), characters/, series/, ideas/, planning/, inbox/, output/, a project CLAUDE.md importing the brand files, a .env.example naming the keys a brand may own (they override the root .env for this project's calls), and an empty ledger. The stubs carry headings, not content — fill brand/BRAND.md first. Refuses when the folder exists. Returns the path, or a line starting with 'error:'."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not slug:
        return "error: name must contain letters or digits"
    p = PROJECTS / slug
    if p.exists():
        return f"error: projects/{slug} already exists"
    for d in ["brand/examples", "brand/assets/logos", "brand/assets/fonts", "brand/assets/images", "brand/assets/video",
              "brand/assets/audio/foley", "brand/assets/audio/music", "characters", "series", "ideas", "planning", "inbox", "output"]:
        (p / d).mkdir(parents=True)
    (p / "CLAUDE.md").write_text(f"# Project: {slug}\n\n@brand/BRAND.md\n@brand/claims.md\n@brand/taste.md\n", encoding="utf-8")
    (p / "brand" / "BRAND.md").write_text(f"# {slug} — brand\n\n## Voice\n\n## Audience\n\n## Pillars\n", encoding="utf-8")
    (p / "brand" / "claims.md").write_text("# Claims\n\nWhat we may say, and what we may not. One line per claim.\n", encoding="utf-8")
    (p / "brand" / "taste.md").write_text("# Taste\n\nRules learned from corrections. Capped; on a conflict the latest wins.\n", encoding="utf-8")
    (p / "brand" / "tokens.json").write_text(json.dumps({"_about": "the brand's visual tokens: colours, type, spacing, motion"}, indent=1) + "\n", encoding="utf-8")
    (p / "brand" / "models.json").write_text(json.dumps({"_about": "brand overrides of tools/models.json: voices by role, defaults, licence policy, library paths",
                                                         "elevenlabs": {"tts": {"voice_id": "", "voice_name": ""}}}, indent=1) + "\n", encoding="utf-8")
    (p / "brand" / "assets" / "audio" / "index.md").write_text("# Sound library\n\nOne line per file: shelf/name · seconds · tags · prompt · from item.\n", encoding="utf-8")
    (p / ".env.example").write_text("# keys this brand owns; they override the root .env for this project's calls\n# e.g. posting tokens, or provider keys for separate billing\nELEVENLABS_API_KEY=\nREPLICATE_API_TOKEN=\n", encoding="utf-8")
    ledger_rebuild(project=slug)
    return f"{str(p.relative_to(ROOT))} — fill brand/BRAND.md first"


@mcp.tool()
def create_item(slug: str, project: str = "", format: str = "", register: str = "", platform: str = "") -> str:
    """Create the next item folder: output/<4-digit id>-<slug>/ with copy/, work/ (scene, public with links to brand assets, audio, images, stock, frames), checks/, renders/, results/, a plan.md with the front matter and the required headings, and an empty log.md. Returns the folder path. Call once per item, before writing the plan."""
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
    pub = item / "work" / "public"
    links = {"assets": "../../../../brand/assets", **PUBLIC_LINKS}
    for name, target in links.items():
        link = pub / name
        if not link.exists() and not link.is_symlink():
            link.symlink_to(target)
    fm = [f"id: {item.name[:4]}", f"slug: {slug}", f"format: {format}", f"register: {register}", f"platform: {platform}", "archetype:", "thread:", "idea:", "series:", "budget_usd: 0", "samples_budget_usd: 0.15"]
    body = "\n\n".join(f"## {h}\n" for h in PLAN_HEADINGS)
    (item / "plan.md").write_text("---\n" + "\n".join(fm) + "\n---\n\n" + body, encoding="utf-8")
    (item / "log.md").touch()
    return str(item.relative_to(ROOT))


def _item_folder(item: str, project: str) -> Path:
    """Accept the path create_item returned, or just the folder name (e.g. 0001-slug) under the project's output/."""
    p = _project(project)
    candidates = [ROOT / item, p / "output" / item, p / "output" / Path(item).name]
    for c in candidates:
        if (c / "plan.md").is_file():
            return c
    raise ValueError(f"not an item folder: {item}. Pass the path create_item returned, e.g. {p.relative_to(ROOT)}/output/0001-slug")


@mcp.tool()
def record_gate(item: str, gate: str, decision: str, note: str = "", project: str = "") -> str:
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
def move_item(item: str, to_project: str, project: str = "") -> str:
    """Move an item folder into another project, before Gate 1 only. Renumbers it to the target's next free id (the folder prefix and the id: line in plan.md and every plan.vN.md), moves the folder, and rebuilds both projects' ledgers. Refuses once the item has gate lines: Gate 1 stores a hash of plan.md, so renumbering would break the record; a post-gate move is a deliberate manual job (move the folder, renumber by hand, ledger_rebuild both projects). Returns 'old -> new', or a line starting with 'error:'."""
    try:
        folder = _item_folder(item, project)
        dst = _project(to_project)
    except ValueError as e:
        return f"error: {e}"
    src = folder.parents[1]
    if src == dst:
        return "error: the item is already in that project"
    if _gate_lines(folder / "log.md"):
        return "error: the item has gate lines; Gate 1 froze plan.md by hash, so renumbering would break the record. A post-gate move is a deliberate manual job: move the folder, renumber by hand, ledger_rebuild both projects."
    new_id = f"{max([int(d.name[:4]) for d in _items(dst)], default=0) + 1:04d}"
    dest = dst / "output" / (new_id + folder.name[4:])
    if dest.exists():
        return f"error: {dest.relative_to(ROOT)} already exists"
    for pf in sorted(folder.glob("plan*.md")):
        pf.write_text(re.sub(r"(?m)^id: .*$", f"id: {new_id}", pf.read_text(encoding="utf-8"), count=1), encoding="utf-8")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(folder), str(dest))
    ledger_rebuild(project=src.name)
    ledger_rebuild(project=dst.name)
    return f"{str(Path('projects') / src.name / 'output' / folder.name)} -> {str(dest.relative_to(ROOT))}"


@mcp.tool()
def ledger_rebuild(project: str = "") -> str:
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
def ledger_query(sql: str, project: str = "") -> str:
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
    """What may be spent in total on this item right now. Before Gate 1 is approved: samples_budget_usd (default 0.15), for
    samples only. After: budget_usd from the latest plan.vN.md that carries one, else plan.md."""
    gates = _gate_lines(folder / "log.md")
    approved = any(g["gate"] == "gate1" and g["decision"] == "approved" for g in gates)
    fm0 = _frontmatter(folder / "plan.md")
    if not approved:
        return float(fm0.get("samples_budget_usd") or 0.15)
    plans = sorted(folder.glob("plan.v*.md"), key=lambda p: int(re.search(r"v(\d+)", p.name).group(1)))
    for p in reversed(plans):
        b = _frontmatter(p).get("budget_usd")
        if b:
            return float(b)
    return float(fm0.get("budget_usd") or 0)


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
def tts(item: str, name: str, text: str, previous_text: str = "", next_text: str = "", voice: str = "", speed: float = 0, estimate_only: bool = False, project: str = "") -> str:
    """Voice one scene with ElevenLabs (model from brand/models.json; voice: a key of tts.voices there or a voice id; empty takes the item's plan header `voice:` when it has one, else the brand narrator; speed: works only when the configured model honors it (speed_effective in config), otherwise the call refuses instead of charging and length is controlled by cutting words or time-fitting the take; when honored 0.7..1.2, 0 keeps the configured default). Writes work/audio/<name>.mp3 and <name>.words.json (word start/end seconds) and a receipt. One call per scene, text under max_chars_per_call; pass the neighbouring scenes' text as previous_text/next_text for continuity. Expression: put an audio tag in square brackets, lowercase English, before a sentence, e.g. "[excited] Here we go." Tags are not spoken and not billed as speech. Same text again returns the cached file for free; for a deliberately fresh take of the same line, respell it harmlessly (a double space is enough). A non-English voice reads bare digits in English — spell numbers out in the speech text ("on altı", not "16"); an on-screen plate can keep the digit. estimate_only=true returns the cost without calling. Refuses when the estimate is over the per-call limit or the plan's remaining budget_usd."""
    voice = voice or plan_mod.setting(_item_folder(item, project), "voice")
    return _paid(project, item, eleven.tts, name=name, text=text, previous_text=previous_text, next_text=next_text, voice=voice, speed=speed, estimate_only=estimate_only)


@mcp.tool()
def stt(item: str, file: str, estimate_only: bool = False, diarize: bool = False, project: str = "") -> str:
    """Transcribe an audio or video file with ElevenLabs Scribe. file: path relative to the item folder or absolute. Writes work/audio/<stem>.transcript.json with text and word timings, plus a receipt. diarize=true adds a speaker label to every word (for audio_level by=speaker); same price. Billed per audio hour; estimate_only=true returns the cost first."""
    return _paid(project, item, eleven.stt, file=file, estimate_only=estimate_only, diarize=diarize)


@mcp.tool()
def music(item: str, name: str, prompt: str, length_ms: int, instrumental: bool = True, estimate_only: bool = False, library: bool = True, tags: str = "", plan: str = "", project: str = "") -> str:
    """Generate a music cue with ElevenLabs Music from a text prompt, or from a composition plan (plan=path to a JSON plan under the item; sections with durations are enforced, and sections may carry conditioning_ref from music_upload). With a plan, length and price come from the plan and prompt/length_ms are ignored. length_ms 3000 up to max_length_ms in models.json. Writes work/audio/<name>.mp3 and a receipt, and saves a copy with a sidecar into the brand's audio library (brand/assets/audio/music, index.md) unless library=false; tags is a short mood list for the index. Look in the library index before generating. Billed per minute; estimate_only=true returns the cost first."""
    return _paid(project, item, eleven.music, name=name, prompt=prompt, length_ms=length_ms, instrumental=instrumental, estimate_only=estimate_only, library=library, tags=tags, plan=plan)


@mcp.tool()
def music_upload(item: str, audio: str, name: str, project: str = "") -> str:
    """Upload a work/audio file to ElevenLabs as reference material for music generation (free). Returns a song_id and writes the extracted composition plan to work/audio/<name>.plan.json. Use the song_id in a plan's sections as conditioning_ref {song_id, range {start_ms, end_ms} up to 30000 ms, condition_strength low|medium|high|xhigh} to generate new sections in the uploaded piece's sound, or as a verbatim slice chunk {song_id, range}. Pass the edited plan to the music tool as plan=<path>."""
    return _paid(project, item, eleven.music_upload, audio=audio, name=name)


@mcp.tool()
def sfx(item: str, name: str, text: str, duration_seconds: float, loop: bool = False, estimate_only: bool = False, library: bool = True, tags: str = "", project: str = "") -> str:
    """Generate one sound effect with ElevenLabs from a text description. duration_seconds 0.5 up to max_seconds in models.json; loop=true for a seamless loop. Writes work/audio/<name>.mp3 and a receipt, and saves a copy with a sidecar into the brand's audio library (brand/assets/audio/foley, index.md) unless library=false. Look in the library index before generating. estimate_only=true returns the cost first."""
    return _paid(project, item, eleven.sfx, name=name, text=text, duration_seconds=duration_seconds, loop=loop, estimate_only=estimate_only, library=library, tags=tags)


def _replicate(project: str, item: str, fn, **kw) -> str:
    try:
        folder = _item_folder(item, project)
        cfg = replicate_api.load_config(_project(project))
        budget = _budget(folder)
        return json.dumps(fn(folder, cfg, budget, **kw), ensure_ascii=False)
    except (ValueError, replicate_api.ReplicateError, KeyError, OSError) as e:
        return f"error: {e}"


@mcp.tool()
def replicate(item: str, name: str, model: str, input: dict, kind: str = "images", estimate_only: bool = False, project: str = "") -> str:
    """Run any Replicate model listed in models.json (replicate.models, with its price). Prefer a task tool (face_crop, remove_background, ...) when one exists; this is the generic runner for the rest, under the 'default' cap. Read replicate_model_info first for the input names. input: the model's input object; local file paths in it (relative to the item folder) are uploaded for you. Every output file is downloaded to work/<kind>/<name>[-n].<ext> and a receipt is written; the same model+input again returns the cached files for free. estimate_only=true returns the cost first. Refuses over the per-call cap or the plan's remaining budget_usd."""
    return _replicate(project, item, replicate_api.run, name=name, model=model, input=input, kind=kind, estimate_only=estimate_only)


@mcp.tool()
def face_crop(item: str, image: str, name: str, pad: float = 0.35, model: str = "", project: str = "") -> str:
    """Detect the faces in a generated still and save a padded square crop of each as work/images/<name>-face-<n>.png, left to right (a fraction of a cent). Use the crops as image_input references in later generations to keep a character's face consistent. The model is the face-mask task's in models.json; model= tries another listed one. Returns the mask path, each crop with its box, and the cost."""
    return _replicate(project, item, replicate_api.face_crop, image=image, name=name, pad=pad, model=model)


@mcp.tool()
def generate_background(item: str, image: str, name: str, prompt: str = "", reference: str = "", negative: str = "", seed: int = -1, keep_size: bool = True, model: str = "", estimate_only: bool = False, project: str = "") -> str:
    """Put a new background behind the subject of a still, from a prompt or a reference picture (one of the two), writing work/images/<name>-bg.<ext>. Paid per output image, cached. keep_size=true keeps the input size, else the output is about 1 MP. image and reference: a file under the item or a public https URL. The subject is cut out by the model; give it a picture with a clear subject. The model is the generate-bg task's in models.json; model= tries another listed one. estimate_only=true shows the cost."""
    return _replicate(project, item, replicate_api.generate_background, image=image, name=name, prompt=prompt, reference=reference, negative=negative, seed=(None if seed < 0 else seed), keep_size=keep_size, model=model, estimate_only=estimate_only)


@mcp.tool()
def generate_video(item: str, name: str, prompt: str, seconds: int = 5, resolution: str = "480p", aspect: str = "16:9", image: str = "", negative: str = "", seed: int = -1, expand: bool = False, model: str = "", estimate_only: bool = False, project: str = "") -> str:
    """A generated clip under work/video/ from a prompt (paid per second of output by resolution: 480p 0.035, 720p 0.07, 1080p 0.14; 5 s at 480p is 0.175). seconds 2 to 30. aspect 16:9 (default), 9:16, 1:1, 4:3, 3:4 or adaptive. image: a first frame under the item or a URL; the clip starts on it and keeps its aspect. negative: what to leave out. seed: -1 random, a number repeats a result. expand=true lets the model rewrite the prompt (off by default; write the shot yourself). Output is H.264 30 fps with the model's own sound; it plays in the composition as is. Slow: about a minute per second of output at 1080p; the call waits. Generated people are invented and never resemble a real person; a realistic clip is marked and disclosed per the people-and-marks rule. estimate_only=true shows the cost first; look at the result with video_frames."""
    return _replicate(project, item, replicate_api.generate_video, name=name, prompt=prompt, seconds=seconds, resolution=resolution, aspect=aspect, image=image, negative=negative, seed=(None if seed < 0 else seed), expand=expand, model=model, estimate_only=estimate_only)


@mcp.tool()
def upscale_image(item: str, image: str, name: str, factor: str = "2x", kind_of_picture: str = "photo", output_format: str = "png", model: str = "", estimate_only: bool = False, project: str = "") -> str:
    """Upscale a still by 2x, 4x or 6x, writing work/images/<name>-<factor>.<ext>. kind_of_picture picks the enhancer: photo (general), small (a low-resolution input), drawn (digital art), detail (keeps fine detail), text. Priced per started 24 output megapixels; the result reports the expected size and megapixels. Upscale last, after trim and cutout. The model is the upscale-image task's in models.json; model= tries another listed one. estimate_only=true shows the cost."""
    return _replicate(project, item, replicate_api.upscale_image, image=image, name=name, factor=factor, kind_of_picture=kind_of_picture, output_format=output_format, model=model, estimate_only=estimate_only)


@mcp.tool()
def upscale_video(item: str, video: str, name: str, target: str = "1080p", fps: int = 30, model: str = "", estimate_only: bool = False, project: str = "") -> str:
    """Upscale a clip to 720p, 1080p or 4k at 15 to 60 fps, writing work/video/<name>-<target>.h264.mp4 for the composition (the model's own 10-bit HEVC file is kept beside it as `original`). Priced per started 5 seconds of output by target and fps, so cut the clip to what the beat needs first and estimate_only=true before a long one. The model is the upscale-video task's in models.json; model= tries another listed one."""
    return _replicate(project, item, replicate_api.upscale_video, video=video, name=name, target=target, fps=fps, model=model, estimate_only=estimate_only)


@mcp.tool()
def remove_background_video(item: str, video: str, name: str, background: str = "Transparent", container: str = "webm_vp9", keep_audio: bool = False, model: str = "", estimate_only: bool = False, project: str = "") -> str:
    """Cut the subject out of a clip. Not production quality (soft hair edges, halos, motion fringes): a last resort, not for a hero shot. Writes work/video/<name>-cut.<ext> (`file`, VP9 with alpha for the composition) and, for webm output, the matte beside it as <name>-cut.matte.mp4 (`matte`: the alpha alone, white where the subject is; for checking the edge, as a mask, or as a filler). video: a clip under the item (an mp4 is remuxed with its index in front, then uploaded to Replicate's file store for the call) or a public https URL. background: Transparent (needs container webm_vp9, mov_proresks, mkv_vp9 or gif) or a colour name. Clips up to 60 s; priced per second of output, so cut to the beat first and estimate_only=true before a long one. The model is the remove-bg-video task's in models.json; model= tries another listed one."""
    return _replicate(project, item, replicate_api.remove_background_video, video=video, name=name, background=background, container=container, keep_audio=keep_audio, model=model, estimate_only=estimate_only)


@mcp.tool()
def video_frames(item: str, video: str, name: str = "", which: str = "first,last", at: str = "", project: str = "") -> str:
    """Frames out of a clip under work/frames/ (free, local): which="first,last" writes <name>-first.png and <name>-last.png, the exact first and last frames, for video models that continue a shot from a frame; at="1.5,4" adds frames at those seconds for looking. Returns the clip's seconds, size, fps and the frame paths."""
    return _local(project, item, lambda folder, **kw: video_mod.frames(folder, **kw), video=video, name=name, which=which, at=at)


@mcp.tool()
def video_describe(item: str, media: str, question: str = "", shape: str = "", fps: float = 1.0, model: str = "", name: str = "", estimate_only: bool = False, project: str = "") -> str:
    """Words about a reference clip or stills, as JSON, from a video-understanding model (paid per token, cached): for reading a reference when planning a piece, not for checking our own renders (it cannot read small text or see a frozen backdrop; the measurement tools and your own eyes on stills do that). media: one clip under the item (up to 10 minutes; a 480p copy is uploaded, never the original) or a comma-separated list of up to ten stills. question: what you want to know; shape: the JSON you want back, as a JSON string; empty gives the default shape (summary, structure, visual_style, editing, components, sound, works), in words, never numbers. fps: sampled frames a second, 1 to 5; 1 reads the piece, 5 adds picture detail at four times the cost. Before Gate 1 this spends the samples budget. estimate_only=true shows the cost first; the receipt carries the real token counts."""
    try:
        folder = _item_folder(item, project)
        cfg = replicate_api.load_config(_project(project))
        m = [x.strip() for x in media.split(",") if x.strip()] if "," in media else media
        res = replicate_api.describe(folder, cfg, _budget(folder), m, question=question, shape=(shape or None), fps=fps, model=model, estimate_only=estimate_only, name=name)
        return json.dumps(res, ensure_ascii=False)
    except (ValueError, replicate_api.ReplicateError, video_mod.VideoError, KeyError, OSError) as e:
        return f"error: {e}"


@mcp.tool()
def video_working_copy(item: str, video: str, height: int = 480, project: str = "") -> str:
    """A small H.264 copy of a clip beside the original, <stem>.<height>p.mp4, index in front, audio kept (free, local). For uploads to models, for sending the human a clip to watch, for cutting parts. The original stays untouched; the shot table keeps naming it."""
    return _local(project, item, lambda folder, **kw: video_mod.working_copy((folder / kw["video"]) if (folder / kw["video"]).is_file() else Path(kw["video"]), kw["height"]), video=video, height=height)


@mcp.tool()
def replicate_model_info(model: str, refresh: bool = False, project: str = "") -> str:
    """What a Replicate model takes and gives, read from its own schema: every input with type, default, choices, range and description, the required ones, the output shape, plus whether it is listed in models.json and which tasks point at it. Cached; refresh=true fetches again. Read this before writing a call or a task mapping for a model. Free."""
    try:
        return json.dumps(replicate_api.model_info(replicate_api.load_config(_project(project)), model, refresh=refresh), ensure_ascii=False)
    except (ValueError, replicate_api.ReplicateError, KeyError, OSError) as e:
        return f"error: {e}"


@mcp.tool()
def remove_background(item: str, image: str, name: str = "", engine: str = "local", model: str = "", estimate_only: bool = False, project: str = "") -> str:
    """Cut the subject out of a still, writing work/images/<name>-fg.png with transparency (name defaults to the image's stem). engine="local": rembg on this machine, free, the default; the first run downloads its weights. engine="replicate": the remove-bg-image task's model in models.json (model= tries another listed one), paid per image, cached, with 256-level edges, output at the input's size; estimate_only=true shows the cost. image: a file under the item or a public https URL. Returns the file and the share of the frame the subject covers; near 0 or near 100 means the cut failed, look at the file either way. Works best on a subject with a clean edge against a plain background."""
    try:
        folder = _item_folder(item, project)
        src = (folder / image) if (folder / image).is_file() else Path(image)
        if not src.is_file():
            return f"error: no such image: {image}"
        stem = re.sub(r"[^a-z0-9]+", "-", (name or src.stem).lower()).strip("-")
        out = folder / "work" / "images" / f"{stem}-fg.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        if engine == "local":
            icfg = config.section(_project(project), "images") if "images" in config.load(_project(project)) else {}
            res = images.remove_background(src, out, model=icfg.get("rembg_model", "u2net"))
            res["file"] = str(out.relative_to(folder)); res["usd"] = 0; res["engine"] = "local"
            return json.dumps(res, ensure_ascii=False)
        cfg = replicate_api.load_config(_project(project))
        res = replicate_api.remove_background_paid(folder, cfg, _budget(folder), str(src), stem, model=model, estimate_only=estimate_only)
        res["engine"] = res.get("model")
        return json.dumps(res, ensure_ascii=False)
    except (ValueError, replicate_api.ReplicateError, images.ImageError, KeyError, OSError, ImportError) as e:
        return f"error: {e}"


def _stock(project: str, item: str, fn, **kw) -> str:
    try:
        folder = _item_folder(item, project)
        return json.dumps(fn(folder, stock.load_config(_project(project)), **kw), ensure_ascii=False)
    except (ValueError, stock.StockError, KeyError, OSError) as e:
        return f"error: {e}"


@mcp.tool()
def stock_search(item: str, query: str, max_seconds: float = 60, min_height: int = 720, limit: int = 10, kind: str = "video", policy: str = "", project: str = "") -> str:
    """Search Wikimedia Commons for video (kind=video) or still photographs (kind=image). policy: empty for the brand default (unrestricted: CC0 and public domain only) or "credited" (also CC BY and CC BY-SA; only when the plan allows it, and then every such file needs a credits card; under this policy files that carry a Commons restriction notice, a trademark or a person, are returned with the notice in `restrictions` instead of being left out, for the agent to judge against the people-and-marks rule). Use two or three words: Commons needs every word to match, and a query that finds nothing is retried with fewer words. Returns title, description, year, licence, author, attribution_required, seconds, source size and the derivatives available. Read the descriptions and check the year. Results are cached in the item's work/stock/."""
    return _stock(project, item, stock.search, query=query, max_seconds=max_seconds, min_height=min_height, limit=limit, kind=kind, policy=policy)


@mcp.tool()
def stock_fetch(item: str, title: str, max_height: int = 1080, policy: str = "", project: str = "") -> str:
    """Download one Commons file (a title from stock_search): videos as the best transcode up to max_height, images as the largest standard width, into work/stock/, with a provenance sidecar JSON and a line in work/stock/sources.md. An image wider than the frame also gets a working copy beside it; the scene uses the copy. policy as in stock_search; a credited file records its credit_line in the sidecar and in sources.md. No cost."""
    return _stock(project, item, stock.fetch, title=title, max_height=max_height, policy=policy)


def _local(project: str, item: str, fn, **kw) -> str:
    try:
        folder = _item_folder(item, project)
        return json.dumps(fn(folder, **kw), ensure_ascii=False)
    except (ValueError, KeyError, OSError, render_mod.RenderError, checks.CheckError, images.ImageError, stems_mod.StemsError, video_mod.VideoError, audio_mod.AudioError) as e:
        return f"error: {e}"


@mcp.tool()
def render(item: str, composition: str, name: str = "", version: int = 0, beats: str = "", reuse_from: int = 0, parallel: int = 0, props: dict | None = None, gl: str = "", entry: str = "", project: str = "") -> str:
    """Render the scene at full size as the next renders/<name>.vN.mp4; a version is never overwritten. The piece is split at the beat windows the scene's plan module (cues.ts) exports and rendered by several processes at once, as many as the machine can carry (reported in the result); one segment per beat under work/segments/<name>.vN/, the soundtrack built once from the plan by ffmpeg meanwhile, then joined and muxed. beats="a,b" renders only those beats (and the beat after each, which carries the fade) and takes every other segment from reuse_from=<version>; a segment is reused only when its beat's frame window is unchanged since that version, a moved or new beat is drawn, and other changed scene files are noted, not refused. parallel=N overrides the process count. gl="angle" for Three.js. entry: the scene entry under the item; when empty the plan header's `scene:` key, else work/scene/index.tsx. The result carries timings, cue misses, warnings and the manifest path. No proxy: a smaller file is not faster to render; make one with ffmpeg if someone needs it. No cost."""
    cfg = config.section(_project(project), "render") if "render" in config.load(_project(project)) else {}
    return _local(project, item, lambda folder, **kw: render_mod.render(folder, cfg, **kw), composition=composition, name=name, version=version, beats=beats, reuse_from=reuse_from, parallel=parallel, props=props, gl=gl, entry=entry)


@mcp.tool()
def stitch(item: str, composition: str, name: str = "", version: int = 0, props: dict | None = None, project: str = "") -> str:
    """Recovery: join the segments already in work/segments/<name>.vN/ by their manifest, with the sound mix from work/stems if present, into renders/<name>.vN.mp4. render does this itself; use stitch when a render was interrupted after its segments were written."""
    cfg = config.section(_project(project), "render") if "render" in config.load(_project(project)) else {}
    return _local(project, item, lambda folder, **kw: render_mod.stitch(folder, cfg, **kw), composition=composition, name=name, version=version, props=props)


@mcp.tool()
def prune_stems(item: str, name: str = "", keep: int = 2, project: str = "") -> str:
    """Delete old stem folders under work/stems/ — they are cache, rebuilt from the plan by the stems tool for free. Keeps the newest `keep` versions per composition name (default 2); name narrows to one composition, empty prunes all. Touches nothing else: segments, renders and audio stay. Returns what was deleted, what was kept and the bytes freed, or a line starting with 'error:'."""
    try:
        folder = _item_folder(item, project)
    except ValueError as e:
        return f"error: {e}"
    if keep < 1:
        return "error: keep must be at least 1"
    base = folder / "work" / "stems"
    if not base.is_dir():
        return json.dumps({"deleted": [], "kept": [], "freed_bytes": 0})
    groups: dict[str, list[tuple[int, Path]]] = {}
    for d in base.iterdir():
        m = re.match(r"^(.+)\.v(\d+)$", d.name)
        if d.is_dir() and m and (not name or m.group(1) == name):
            groups.setdefault(m.group(1), []).append((int(m.group(2)), d))
    freed = 0
    deleted: list[str] = []
    kept: list[str] = []
    for _, versions_ in sorted(groups.items()):
        ordered = sorted(versions_)
        for _, d in ordered[:-keep]:
            freed += sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
            shutil.rmtree(d)
            deleted.append(d.name)
        kept += [d.name for _, d in ordered[-keep:]]
    return json.dumps({"deleted": deleted, "kept": kept, "freed_bytes": freed})


@mcp.tool()
def check(item: str, file: str, write: bool = False, version_label: str = "", project: str = "") -> str:
    """Measure a render, an image or an audio file: length and format, dark frames and dark runs away from the fades, frozen runs, loudness, true peak, silences. One ffmpeg pass, about 0.2 s per second of 1080p video; say so before a long file (progress in work/check-progress.txt). Numbers only; read them with the check skill. The one flag here is a true peak above 0 dBTP. write=true appends a block under version_label in checks/report.md."""
    return _local(project, item, checks.check, file=file, write=write, version_label=version_label)


@mcp.tool()
def motion(item: str, file: str, static_threshold: float = 1.2, max_static_seconds: float = 3.0, write: bool = False, version_label: str = "", project: str = "") -> str:
    """Measure how much the picture changes, second by second (one ffmpeg pass, about 0.2 s per second of video): the per-second change (0 frozen, 255 total), the mean, and the stretches below static_threshold for longer than max_static_seconds. Both are parameters, not verdicts. Numbers only; read them with the check skill. write=true appends a block to checks/report.md."""
    return _local(project, item, checks.motion, file=file, static_threshold=static_threshold, max_static_seconds=max_static_seconds, write=write, version_label=version_label)


@mcp.tool()
def audio_profile(item: str, stems_dir: str, music_over_voice_lu: float = -6.0, write: bool = False, version_label: str = "", project: str = "") -> str:
    """Profile the audio stems in work/stems/<name>.vN/ (from the stems tool): per-second loudness of each stem, the music's quiet points, the speaking seconds where music comes within music_over_voice_lu of the voice, sudden music rises, and a PNG chart in checks/. Numbers only, no flags; read them against the plan with the check skill. write=true appends a block to checks/report.md."""
    return _local(project, item, checks.audio_profile, stems_dir=stems_dir, music_over_voice_lu=music_over_voice_lu, write=write, version_label=version_label)


@mcp.tool()
def stems(item: str, module: str = "", name: str = "", version: int = 0, audio_dir: str = "work/audio", compare: str = "", project: str = "") -> str:
    """Build the audio stems (voice, music, sfx, ambience) and their sum, mix.wav, under work/stems/<name>.vN/ in seconds, without rendering video. module defaults to cues.ts beside the scene entry the plan header names (`scene:`), else work/scene/cues.ts. The scene's audio plan must live in a pure TypeScript module (no React, no remotion imports) exporting audioPlan(): every sound with its start frame, the part of the file that plays, and its gain, constant or one value per frame. Bundled with esbuild, run with node, mixed by ffmpeg; the plan is also written to work/audio-plan.json. compare="renders/<file>": measures the sum against that render; a gap over 1 LU is the one flag here, it means the plan and the composition disagree. Then run audio_profile on the folder."""
    cfg = config.section(_project(project), "render") if "render" in config.load(_project(project)) else {}
    def run(folder, **kw):
        kw["module"] = kw["module"] or str(Path(plan_mod.setting(folder, "scene") or "work/scene/index.tsx").parent / "cues.ts")
        return stems_mod.stems(folder, cfg, **kw)
    return _local(project, item, run, module=module, name=name or "scene", version=version, audio_dir=audio_dir, compare=compare)


@mcp.tool()
def loudness(item: str, file: str, project: str = "") -> str:
    """Integrated loudness (LUFS) and true peak (dBTP) of one audio or video file under the item. For comparing a stems mix with a render."""
    return _local(project, item, lambda folder, **kw: stems_mod.loudness(folder / kw["file"]), file=file)


def _audio(project: str, item: str, fn, **kw) -> str:
    cfg = config.load(_project(project))
    return _local(project, item, lambda folder, **k: fn(folder, cfg, **k), **kw)


@mcp.tool()
def audio_measure(item: str, audio: str, start: float = 0, length: float = 0, picture: bool = True, project: str = "") -> str:
    """Numbers about one sound file (free, local; a video's sound track is accepted): loudness (LUFS, range, true peak), noise floor, clipped samples, silences, band balance (sub, low, mid, presence, air in dB of the total), and the sharp spots: the harsh band (2 to 8 kHz) and sibilance band (5 to 10 kHz) as dB below each moment's total, typical and 95th percentile, with the times of spikes; and the edges: dead air before the first sound and after the last, and a blip, an isolated event under 80 ms with a gap between it and the body, as generators sometimes leave (its time, length, level and how much brighter than the body it is; a short real event at an edge looks the same, so decide, do not assume); and how the file starts and ends: the level of its very first and last sample and the ramp in ms, click=true when the file stops mid-wave, which plays as a click (a 5 to 10 ms fade in audio_cut removes it). picture=true writes work/audio/<stem>.spectrogram.png. Measure first; a problem is a number before it is a fix."""
    return _local(project, item, lambda folder, **kw: audio_mod.measure(folder, **kw), audio=audio, start=start, length=length, picture=picture)


@mcp.tool()
def audio_clean(item: str, audio: str, name: str, noise: str = "auto", noise_from: str = "", hum: str = "off", rumble: float = -1, clicks: bool = False, declip: bool = False, project: str = "") -> str:
    """Source cleanup, written as work/audio/<name>.wav (free, local). noise: "auto" (12 dB of reduction, floor measured), a dB amount, or "off"; the noise profile is taken from noise_from="start-end" seconds of pure noise, else from the quietest second found. hum: "off", 50 or 60 (notches the mains tone and three harmonics). rumble: high-pass in Hz, -1 = the config default (80, right for speech; 40 for music and effects; 0 skips). clicks=true repairs clicks and pops; declip=true rebuilds clipped peaks. Returns the numbers before and after and what it did. The original stays; name the new file in the plan's sound table."""
    return _audio(project, item, audio_mod.clean, audio=audio, name=name, noise=noise, noise_from=noise_from, hum=hum, rumble=rumble, clicks=clicks, declip=declip)


@mcp.tool()
def audio_tame(item: str, audio: str, name: str, what: str = "harsh", amount: float = 6.0, threshold: str = "auto", static: bool = False, eq: str = "", project: str = "") -> str:
    """Tone: cut a band only when it spikes (free, local). what: "harsh" (2 to 8 kHz, sharp effects), "sibilance" (5 to 10 kHz, S sounds in speech), "boom" (80 to 250 Hz) or a band like "3000-6000". amount: the most the band is cut, in dB. threshold: "auto" (the band's typical level plus 4 dB; only the peaks above it are cut) or a dB value from audio_measure's numbers. static=true cuts the band by `amount` all the time instead: the tool for a sound that is harsh throughout (the dynamic cut then reports cut_seconds 0, correctly). eq: fixed cuts or boosts on top, "Hz:dB:octaves" separated by ;, for example "4000:-3:1;120:2:1". Writes work/audio/<name>.wav; returns the numbers before and after and the busiest spot."""
    return _audio(project, item, audio_mod.tame, audio=audio, name=name, what=what, amount=amount, threshold=threshold, static=static, eq=eq)


@mcp.tool()
def audio_level(item: str, audio: str, name: str, target: float = 0, by: str = "file", speakers: str = "", gate: str = "off", squeeze: str = "off", max_lift: float = 12, dry: bool = False, project: str = "") -> str:
    """Loudness to a target with a true-peak ceiling (free, local). target: LUFS, 0 = the config default for speech (-16). by: "file" (one gain), "phrase" (quiet phrases lifted, loud ones left, then the file gain), "speaker" (one gain per speaker from a transcript with speakers: speakers=work/audio/<x>.transcript.json from stt with diarize=true). gate: "off", "auto" (drops the background between phrases when it is 6 dB over the noise floor) or a dBFS threshold. squeeze: "off", "light", "medium", "heavy" (compression before the gain). max_lift: the most any gain goes up, so a near-silent source does not become noise (a very quiet recording needs it raised, say 30). By speaker, the pauses between speakers are not lifted, so room noise stays where it was. dry=true returns the table and planned gains without writing. Writes work/audio/<name>.wav; returns before and after and where the most lifted speaker first speaks."""
    return _audio(project, item, audio_mod.level, audio=audio, name=name, target=target, by=by, speakers=speakers, gate=gate, squeeze=squeeze, max_lift=max_lift, dry=dry)


@mcp.tool()
def audio_marks(item: str, audio: str, kind: str = "all", min_gap: float = 1.0, project: str = "") -> str:
    """Times in a sound (free, local, no file written): quiet points (dips 10 dB under the file's median, at least min_gap apart; where a cut or a fade hides), hits (onsets with strength 0 to 1, at least 40 ms apart; where a visual can land), and tempo (bpm, confidence, and a beat grid snapped to onsets). kind: "all" or a comma list of quiet, hits, beats. Downbeats are not detected; count from the first hit."""
    return _local(project, item, lambda folder, **kw: audio_mod.marks(folder, **kw), audio=audio, kind=kind, min_gap=min_gap)


@mcp.tool()
def audio_fit(item: str, audio: str, name: str, length: float, how: str = "trim", at: str = "quiet", fade: float = 0.5, project: str = "") -> str:
    """Make a sound fit a window of `length` seconds (free, local). how="trim": cut; at="quiet" cuts at the last quiet point in the final quarter before the length (else exactly at it), at="end" cuts exactly at the length, at="start" keeps the last `length` seconds. how="stretch": speed change with the pitch kept (returns the percent; over 10 is audible). how="loop": repeats the file from a loop point (at="quiet", "beat" or "end") until the length. fade: seconds of fade at the join or the end. Writes work/audio/<name>.wav."""
    return _audio(project, item, audio_mod.fit, audio=audio, name=name, length=length, how=how, at=at, fade=fade)


@mcp.tool()
def audio_cut(item: str, audio: str, name: str, start: float = 0, length: float = 0, fade_in: float = 0, fade_out: float = 0, project: str = "") -> str:
    """A part of a sound from `start` for `length` seconds (0 = to the end) with fades, written as work/audio/<name>.wav (free, local)."""
    return _local(project, item, lambda folder, **kw: audio_mod.cut(folder, **kw), audio=audio, name=name, start=start, length=length, fade_in=fade_in, fade_out=fade_out)


@mcp.tool()
def audio_tighten(item: str, audio: str, name: str, timings: str = "", max_gap: float = 0.4, keep: float = 0.2, min_silence: float = 0.3, floor_db: float = -45, project: str = "") -> str:
    """Shorten the pauses in speech (free, local): every gap longer than max_gap seconds is cut down to `keep` seconds, joined with a 10 ms crossfade. timings: a words file or transcript (gaps are between words; a new <name>.words.json with shifted times is written beside the output); without it, gaps come from silence detection below floor_db lasting min_silence. Returns the seconds removed. Writes work/audio/<name>.wav."""
    return _audio(project, item, audio_mod.tighten, audio=audio, name=name, timings=timings, max_gap=max_gap, keep=keep, min_silence=min_silence, floor_db=floor_db)


@mcp.tool()
def audio_extract(item: str, video: str, name: str, start: float = 0, length: float = 0, clean: bool = False, project: str = "") -> str:
    """The sound track of a clip as work/audio/<name>.wav, 48 kHz 24-bit (free, local), with its measurement. clean=true also runs audio_clean with defaults and writes <name>.clean.wav."""
    return _audio(project, item, audio_mod.extract, video=video, name=name, start=start, length=length, clean_it=clean)


@mcp.tool()
def audio_master(item: str, audio: str, name: str, target: float = 0, ceiling: float = 0, platform: str = "", format: str = "wav", project: str = "") -> str:
    """Final loudness for delivery (free, local): two-pass measurement, then the whole file moved to `target` LUFS with a true-peak `ceiling`, no pumping. platform picks both from config (youtube -14 / -1; podcast -16 / -1); target and ceiling override. A mix wav writes work/audio/<name>.wav (format="aac" gives .m4a); a render writes renders/<name>.mp4 with the picture copied untouched and the new sound. Returns the loudness measured before and after."""
    return _audio(project, item, audio_mod.master, audio=audio, name=name, target=target, ceiling=ceiling, platform=platform, fmt=format)


@mcp.tool()
def audio_place(item: str, audio: str, name: str, room: str = "none", distance: float = 0, side: float = 0, through: str = "none", echo: str = "", wet: float = 0.3, project: str = "") -> str:
    """Put a sound in the scene (free, local): for sounds that belong to the picture, a character line, a phone call, a hit that needs a tail; the narration is never placed. room: none, small, medium, large, hall, or an impulse-response wav under the item; wet: how much room, 0 to 1. distance: 0 close to 1 far (quieter, duller, more room). side: -1 left to 1 right. through: none, phone, radio, tv, wall, underwater. echo: "delay_ms,decay,repeats" for distinct repeats, for example "300,0.5,3". Writes work/audio/<name>.wav (stereo)."""
    return _audio(project, item, audio_mod.place, audio=audio, name=name, room=room, distance=distance, side=side, through=through, echo=echo, wet=wet)


@mcp.tool()
def working_copy(item: str, image: str, max_width: int = 1920, project: str = "") -> str:
    """Make a copy of an image no wider than max_width beside the original (<stem>.<width>.jpg) and return its path. Any image wider than the frame can make Chrome drop black frames in a parallel render; scenes use the copy, the original stays for provenance. stock_fetch does this automatically; use it for generated or user-supplied images."""
    return _local(project, item, lambda folder, **kw: images.working_copy(folder / kw["image"], kw["max_width"]), image=image, max_width=max_width)


@mcp.tool()
def trim(item: str, image: str, tolerance: int = 18, pad: int = 0, project: str = "") -> str:
    """Crop a uniform border (paper margins, panel frames) off a generated still, writing <stem>.trim.<ext> beside it. Look at the image first; run this only when it has a border."""
    return _local(project, item, lambda folder, **kw: images.trim(folder / kw["image"], tolerance=kw["tolerance"], pad=kw["pad"]), image=image, tolerance=tolerance, pad=pad)


@mcp.tool()
def variety_check(item: str, shots: str = "", project: str = "") -> str:
    """Read a shot list as data (shots.json: beats with cue, device, asset, asset_seconds, use_from, text_blocks) and report device counts, consecutive repeats, cluttered beats, and the fit: once the clock exists and the plan module beside the shot list (cues.ts) exports the beat windows, a footage beat whose window is longer than its clip has left is a flag. Run after the clock is made and before the first render, and again after any re-record. shots defaults to shots.json beside the scene entry the plan header names. Numbers only; read them with the check skill."""
    def run(folder, **kw):
        shots_path = kw["shots"] or str(Path(plan_mod.setting(folder, "scene") or "work/scene/index.tsx").parent / "shots.json")
        return variety.variety_check(folder / shots_path)
    return _local(project, item, run, shots=shots)


@mcp.tool()
def source_check(urls: list[str]) -> str:
    """Check that each source address is live: status, final address, title, date. A dead or refused address is looked up in the Wayback Machine and the archived copy is returned for the fact sheet. Serial and polite; no page content is stored. Free."""
    try:
        return json.dumps(research.source_check(urls), ensure_ascii=False)
    except Exception as e:
        return f"error: {e}"


if __name__ == "__main__":
    mcp.run()
