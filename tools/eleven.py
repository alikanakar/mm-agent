"""ElevenLabs calls for the mm-agent server: speech, transcription, music, sound effects.

Config: projects/<project>/brand/models.json, key "elevenlabs". The API key is read from the
environment, which the server fills from the repo's own .env at start (tools/envkeys.py); it is never printed or written anywhere.
Every paid call appends one line to the item's work/receipts.jsonl and writes its file under
work/audio/. A call whose text and settings match an earlier receipt with the file still on
disk returns that file without calling the API.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

import envkeys
import plan as plan_mod

API = "https://api.elevenlabs.io/v1"


class ElevenError(Exception):
    pass


# ---------- config, key, receipts ----------

def load_config(project_dir: Path) -> dict:
    """The "elevenlabs" section of the two-layer config (tools/models.json with the brand's models.json over it)."""
    import config
    try:
        return config.section(project_dir, "elevenlabs")
    except KeyError as e:
        raise ElevenError(str(e))


def api_key(cfg: dict) -> str:
    name = cfg.get("api_key_env", "ELEVENLABS_API_KEY")
    try:
        return envkeys.secret(name, cfg.get("_project_dir"))
    except KeyError as e:
        raise ElevenError(str(e))


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _safe(name: str) -> str:
    name = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not name:
        raise ElevenError("name must contain letters or digits")
    return name


def receipts(item: Path) -> list[dict]:
    f = item / "work" / "receipts.jsonl"
    if not f.is_file():
        return []
    return [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]


def spent_usd(item: Path) -> float:
    return round(sum(float(r.get("usd", 0)) for r in receipts(item)), 4)


def _receipt(item: Path, row: dict) -> None:
    (item / "work").mkdir(exist_ok=True)
    with (item / "work" / "receipts.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _cached(item: Path, h: str) -> Path | None:
    for r in receipts(item):
        if r.get("hash") == h and r.get("file"):
            p = item / r["file"]
            if p.is_file():
                return p
    return None


def _guard(item: Path, cfg: dict, budget_usd: float, estimate: float, tool: str) -> None:
    """Two checks before money moves: the task's sanity cap (config default, plan header override), then the item's budget."""
    cap = plan_mod.cap(item, cfg, tool)
    if estimate > cap:
        raise ElevenError(f"{tool}: estimated ${estimate:.4f} is over the cap ${cap:.2f} for this task; split the call, or raise it for this item in the plan header (cap_{tool}: ...) and get the plan approved")
    left = budget_usd - spent_usd(item)
    if estimate > left:
        raise ElevenError(f"{tool}: estimated ${estimate:.4f} but the plan's budget_usd leaves ${left:.4f}; raise budget_usd in the plan (plan.v2.md after Gate 1)")


# ---------- http ----------

def _post(key: str, path: str, *, json_body: dict | None = None, multipart: list[tuple] | None = None, query: dict | None = None) -> tuple[bytes, dict]:
    url = API + path
    if query:
        url += "?" + "&".join(f"{k}={v}" for k, v in query.items() if v is not None)
    headers = {"xi-api-key": key}
    if multipart is not None:
        boundary = "----mm" + uuid.uuid4().hex
        body = b""
        for name, value, filename, ctype in multipart:
            body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"".encode()
            if filename:
                body += f'; filename="{filename}"\r\nContent-Type: {ctype}\r\n\r\n'.encode() + value + b"\r\n"
            else:
                body += b"\r\n\r\n" + str(value).encode() + b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    else:
        body = json.dumps(json_body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            return resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:600]
        raise ElevenError(f"HTTP {e.code} from {path}: {detail}") from None


def media_seconds(path: Path, bitrate_kbps: int = 128) -> float:
    """Duration via ffprobe when available, else an estimate from file size and bitrate."""
    if shutil.which("ffprobe"):
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], capture_output=True, text=True)
        try:
            return round(float(out.stdout.strip()), 3)
        except ValueError:
            pass
    return round(path.stat().st_size * 8 / (bitrate_kbps * 1000), 3)


# ---------- tools ----------

def tts(item: Path, cfg: dict, budget_usd: float, name: str, text: str, previous_text: str = "", next_text: str = "", voice: str = "", speed: float = 0, estimate_only: bool = False) -> dict:
    c = dict(cfg["tts"])
    if voice:  # a key of tts.voices in models.json, or a raw voice id
        c["voice_id"] = c.get("voices", {}).get(voice, {}).get("voice_id", voice)
    if speed:  # honored only when the configured model supports it; 0 keeps the configured default
        if not c.get("speed_effective", True):
            raise ElevenError(f"tts: {c['model_id']} ignores the speed setting; cut words, steer pace with bracketed tags, or time-fit the take (audio fit how=stretch)")
        if not (0.7 <= speed <= 1.2):
            raise ElevenError("tts: speed must be 0.7..1.2")
        c["voice_settings"] = {**(c.get("voice_settings") or {}), "speed": speed}
    text = text.strip()
    if not text:
        raise ElevenError("tts: empty text")
    if len(text) > int(c.get("max_chars_per_call", 1500)):
        raise ElevenError(f"tts: {len(text)} chars is over max_chars_per_call {c['max_chars_per_call']}; one scene per call")
    usd = round(len(text) / 1000 * float(c["usd_per_1k_chars"]), 4)
    name = _safe(name)
    out = item / "work" / "audio" / f"{name}.mp3"
    words_file = out.with_suffix(".words.json")
    h = hashlib.sha256(json.dumps([c["model_id"], c["voice_id"], c.get("voice_settings"), c.get("language_code"), text], sort_keys=True).encode()).hexdigest()
    if estimate_only:
        return {"estimate_usd": usd, "chars": len(text), "cached": _cached(item, h) is not None}
    cached = _cached(item, h)
    if cached:
        if cached != out:  # same text asked for under a new name: copy, so the new name exists on disk
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(cached, out)
            if cached.with_suffix(".words.json").is_file():
                shutil.copy(cached.with_suffix(".words.json"), words_file)
        words = json.loads(words_file.read_text()) if words_file.is_file() else []
        return {"file": str(out.relative_to(item)), "words": str(words_file.relative_to(item)), "seconds": words[-1]["end"] if words else media_seconds(out), "usd": 0, "cached": True}
    _guard(item, cfg, budget_usd, usd, "tts")
    body = {"text": text, "model_id": c["model_id"], "voice_settings": c.get("voice_settings")}
    if c.get("language_code"):
        body["language_code"] = c["language_code"]
    if previous_text:
        body["previous_text"] = previous_text
    if next_text:
        body["next_text"] = next_text
    raw, headers = _post(api_key(cfg), f"/text-to-speech/{c['voice_id']}/with-timestamps", json_body=body, query={"output_format": c.get("output_format", "mp3_44100_128")})
    data = json.loads(raw)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(base64.b64decode(data["audio_base64"]))
    words = _words(data.get("alignment") or data.get("normalized_alignment") or {})
    words_file.write_text(json.dumps(words, ensure_ascii=False, indent=0), encoding="utf-8")
    seconds = words[-1]["end"] if words else media_seconds(out)
    _receipt(item, {"ts": _now(), "tool": "tts", "file": str(out.relative_to(item)), "model": c["model_id"], "voice": c["voice_id"],
                    "chars": len(text), "seconds": seconds, "usd": usd, "hash": h, "request_id": headers.get("request-id", "")})
    return {"file": str(out.relative_to(item)), "words": str(words_file.relative_to(item)), "seconds": seconds, "usd": usd, "cached": False}


def _words(al: dict) -> list[dict]:
    """Character alignment -> [{text, start, end}] per whitespace-separated word."""
    chars, starts, ends = al.get("characters", []), al.get("character_start_times_seconds", []), al.get("character_end_times_seconds", [])
    words, cur, s = [], "", None
    for ch, st, en in zip(chars, starts, ends):
        if ch.isspace():
            if cur:
                words.append({"text": cur, "start": round(s, 3), "end": round(prev_end, 3)})
                cur, s = "", None
            continue
        if not cur:
            s = st
        cur += ch
        prev_end = en
    if cur:
        words.append({"text": cur, "start": round(s, 3), "end": round(prev_end, 3)})
    return words


def stt(item: Path, cfg: dict, budget_usd: float, file: str, estimate_only: bool = False, diarize: bool = False) -> dict:
    c = cfg["stt"]
    src = (item / file) if (item / file).is_file() else Path(file)
    if not src.is_file():
        raise ElevenError(f"stt: no such file: {file}")
    seconds = media_seconds(src)
    usd = round(seconds / 3600 * float(c["usd_per_hour"]), 4)
    out = item / "work" / "audio" / (src.stem + ".transcript.json")
    h = hashlib.sha256(c["model_id"].encode() + (b"diarize" if diarize else b"") + src.read_bytes()).hexdigest()
    if estimate_only:
        return {"estimate_usd": usd, "seconds": seconds, "cached": _cached(item, h) is not None}
    cached = _cached(item, h)
    if cached:
        return {"file": str(cached.relative_to(item)), "usd": 0, "cached": True}
    _guard(item, cfg, budget_usd, usd, "stt")
    raw, headers = _post(api_key(cfg), "/speech-to-text", multipart=[
        ("model_id", c["model_id"], None, None),
        ("timestamps_granularity", "word", None, None),
    ] + ([("diarize", "true", None, None)] if diarize else []) + [
        ("file", src.read_bytes(), src.name, "application/octet-stream"),
    ])
    data = json.loads(raw)
    words = [{"text": w["text"], "start": w.get("start"), "end": w.get("end"), **({"speaker": w.get("speaker_id")} if diarize else {})} for w in data.get("words", []) if w.get("type") == "word"]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"text": data.get("text", ""), "language": data.get("language_code"), "words": words}, ensure_ascii=False, indent=0), encoding="utf-8")
    _receipt(item, {"ts": _now(), "tool": "stt", "file": str(out.relative_to(item)), "model": c["model_id"], "source": str(src),
                    "seconds": seconds, "usd": usd, "hash": h, "request_id": headers.get("request-id", "")})
    return {"file": str(out.relative_to(item)), "text": data.get("text", ""), "seconds": seconds, "usd": usd, "cached": False}


def music(item: Path, cfg: dict, budget_usd: float, name: str, prompt: str, length_ms: int, instrumental: bool = True, estimate_only: bool = False, library: bool = True, tags: str = "", plan: str = "") -> dict:
    c = cfg["music"]
    plan_obj = None
    if plan:
        plan_path = item / plan
        plan_obj = json.loads(plan_path.read_text(encoding="utf-8"))
        sections = plan_obj.get("sections") or plan_obj.get("chunks") or []
        plan_ms = sum(int(s.get("duration_ms") or s.get("durationMs") or 0) for s in sections)
        if plan_ms:
            length_ms = plan_ms
    if not (3000 <= length_ms <= int(c.get("max_length_ms", 120000))):
        raise ElevenError(f"music: length_ms must be 3000..{c.get('max_length_ms', 120000)}")
    usd = round(length_ms / 60000 * float(c["usd_per_minute"]), 4)
    name = _safe(name)
    out = item / "work" / "audio" / f"{name}.mp3"
    h = hashlib.sha256(json.dumps([c["model_id"], prompt, length_ms, instrumental, plan_obj], sort_keys=True).encode()).hexdigest()
    if estimate_only:
        return {"estimate_usd": usd, "cached": _cached(item, h) is not None}
    cached = _cached(item, h)
    if cached:
        return {"file": str(cached.relative_to(item)), "seconds": media_seconds(cached), "usd": 0, "cached": True}
    _guard(item, cfg, budget_usd, usd, "music")
    body = ({"composition_plan": plan_obj, "model_id": c["model_id"]} if plan_obj is not None
            else {"prompt": prompt, "music_length_ms": length_ms, "model_id": c["model_id"], "force_instrumental": instrumental})
    raw, headers = _post(api_key(cfg), "/music", json_body=body,
                         query={"output_format": c.get("output_format", "mp3_44100_128")})
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(raw)
    _receipt(item, {"ts": _now(), "tool": "music", "file": str(out.relative_to(item)), "model": c["model_id"], "prompt": prompt,
                    "seconds": length_ms / 1000, "usd": usd, "hash": h, "request_id": headers.get("request-id", "")})
    res = {"file": str(out.relative_to(item)), "seconds": media_seconds(out), "usd": usd, "cached": False}
    if library:
        res["library"] = _to_library(item, cfg, out, "music", {"name": name, "prompt": prompt, "seconds": length_ms / 1000, "loop": False, "tags": tags, "model": c["model_id"]})
    return res


def music_upload(item: Path, cfg: dict, budget_usd: float, audio: str, name: str) -> dict:
    """Upload a local file to ElevenLabs for inpainting/reference; free. Returns song_id and the extracted plan."""
    c = cfg["music"]
    src = item / audio
    if not src.exists():
        raise ElevenError(f"music_upload: {audio} not found")
    name = _safe(name)
    raw, headers = _post(api_key(cfg), "/music/upload", multipart=[
        ("extract_composition_plan", c["model_id"], None, None),
        ("file", src.read_bytes(), src.name, "audio/mpeg"),
    ])
    data = json.loads(raw)
    out = item / "work" / "audio" / f"{name}.plan.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    _receipt(item, {"ts": _now(), "tool": "music_upload", "file": str(out.relative_to(item)), "model": c["model_id"], "source": audio,
                    "usd": 0, "request_id": headers.get("request-id", "")})
    return {"song_id": data.get("song_id", ""), "plan": str(out.relative_to(item)), "usd": 0}


def sfx(item: Path, cfg: dict, budget_usd: float, name: str, text: str, duration_seconds: float, loop: bool = False, estimate_only: bool = False, library: bool = True, tags: str = "") -> dict:
    c = cfg["sfx"]
    if not (0.5 <= duration_seconds <= float(c.get("max_seconds", 10))):
        raise ElevenError(f"sfx: duration_seconds must be 0.5..{c.get('max_seconds', 10)}")
    usd = round(duration_seconds / 60 * float(c["usd_per_minute"]), 4)
    name = _safe(name)
    out = item / "work" / "audio" / f"{name}.mp3"
    h = hashlib.sha256(json.dumps([c["model_id"], text, duration_seconds, loop], sort_keys=True).encode()).hexdigest()
    if estimate_only:
        return {"estimate_usd": usd, "cached": _cached(item, h) is not None}
    cached = _cached(item, h)
    if cached:
        return {"file": str(cached.relative_to(item)), "seconds": media_seconds(cached), "usd": 0, "cached": True}
    _guard(item, cfg, budget_usd, usd, "sfx")
    raw, headers = _post(api_key(cfg), "/sound-generation", json_body={"text": text, "duration_seconds": duration_seconds, "loop": loop, "model_id": c["model_id"]},
                         query={"output_format": c.get("output_format", "mp3_44100_128")})
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(raw)
    _receipt(item, {"ts": _now(), "tool": "sfx", "file": str(out.relative_to(item)), "model": c["model_id"], "prompt": text,
                    "seconds": duration_seconds, "usd": usd, "hash": h, "request_id": headers.get("request-id", "")})
    res = {"file": str(out.relative_to(item)), "seconds": media_seconds(out), "usd": usd, "cached": False}
    if library:
        res["library"] = _to_library(item, cfg, out, "foley", {"name": name, "prompt": text, "seconds": duration_seconds, "loop": loop, "tags": tags, "model": c["model_id"]})
    return res


def _to_library(item: Path, cfg: dict, src: Path, shelf: str, meta: dict) -> str:
    """Save a generated sound into the brand's audio library with a sidecar and an index line. Saving changes nothing by
    itself; reuse is a choice listed in a plan. The index is what the agent reads first."""
    project = Path(cfg.get("_project_dir", item.parents[1]))
    lib = project / "brand" / "assets" / "audio" / shelf
    lib.mkdir(parents=True, exist_ok=True)
    dest = lib / src.name
    if dest.exists() and dest.read_bytes() != src.read_bytes():
        dest = lib / f"{src.stem}-{item.name[:4]}{src.suffix}"
    if not dest.exists():
        dest.write_bytes(src.read_bytes())
        side = {**meta, "file": dest.name, "shelf": shelf, "from_item": item.name, "saved_at": _now()}
        dest.with_suffix(".json").write_text(json.dumps(side, ensure_ascii=False, indent=1), encoding="utf-8")
        with (lib.parent / "index.md").open("a", encoding="utf-8") as f:
            f.write(f"- {shelf}/{dest.name} · {meta.get('seconds')} s{' · loop' if meta.get('loop') else ''} · {meta.get('tags') or ''} · {str(meta.get('prompt', ''))[:90]} · from {item.name}\n")
    return str(dest.relative_to(project))
