"""Replicate calls for the mm-agent server: run any model, and a face-crop helper for character consistency.

Config: projects/<project>/brand/models.json, key "replicate" (token from the environment, filled from the root .env at server start by tools/envkeys.py; per-model prices, limits).
Every run appends a receipt to the item's work/receipts.jsonl and saves every output file under work/<kind>/.
Outputs on replicate.delivery vanish after an hour, so they are downloaded immediately; local image inputs are
sent as data URIs (under 1 MB) or uploaded through /v1/files.
"""
from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

import envkeys
import plan as plan_mod

ROOT = Path(__file__).resolve().parent.parent
API = "https://api.replicate.com/v1"
DELIVERY_EXT = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "video/mp4": ".mp4", "audio/mpeg": ".mp3", "audio/wav": ".wav", "application/zip": ".zip"}


class ReplicateError(Exception):
    pass


def load_config(project_dir: Path) -> dict:
    """The "replicate" section of the two-layer config (tools/models.json with the brand's models.json over it)."""
    import config
    try:
        return config.section(project_dir, "replicate")
    except KeyError as e:
        raise ReplicateError(str(e))


def token(cfg: dict) -> str:
    name = cfg.get("api_key_env", "REPLICATE_API_TOKEN")
    try:
        return envkeys.secret(name, cfg.get("_project_dir"))
    except KeyError as e:
        raise ReplicateError(str(e))


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _safe(name: str) -> str:
    name = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not name:
        raise ReplicateError("name must contain letters or digits")
    return name


def receipts(item: Path) -> list[dict]:
    f = item / "work" / "receipts.jsonl"
    return [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()] if f.is_file() else []


def spent_usd(item: Path) -> float:
    return round(sum(float(r.get("usd", 0)) for r in receipts(item)), 4)


def _receipt(item: Path, row: dict) -> None:
    (item / "work").mkdir(exist_ok=True)
    with (item / "work" / "receipts.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _cached(item: Path, h: str) -> list[Path] | None:
    for r in receipts(item):
        if r.get("hash") == h and r.get("files"):
            paths = [item / p for p in r["files"]]
            if all(p.is_file() for p in paths):
                return paths
    return None


def _guard(item: Path, cfg: dict, budget_usd: float, estimate: float, what: str, task: str = "default") -> None:
    """Two checks before money moves: the task's sanity cap (config default, plan header override), then the item's budget."""
    cap = plan_mod.cap(item, cfg, task)
    if estimate > cap:
        raise ReplicateError(f"{what}: estimated ${estimate:.4f} is over the cap ${cap:.2f} for task {task}; raise it for this item in the plan header (cap_{task}: ...) and get the plan approved")
    left = budget_usd - spent_usd(item)
    if estimate > left:
        raise ReplicateError(f"{what}: estimated ${estimate:.4f} but the plan's budget_usd leaves ${left:.4f}")


# ---------- http ----------

def _req(key: str, method: str, url: str, body: bytes | None = None, headers: dict | None = None, timeout=300) -> tuple[bytes, dict]:
    h = {"Authorization": f"Bearer {key}", "User-Agent": "mm-agent/0.1", **(headers or {})}  # Cloudflare blocks the default urllib agent (error 1010)
    req = urllib.request.Request(url, data=body, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as e:
        raise ReplicateError(f"HTTP {e.code} {url}: {e.read().decode(errors='replace')[:400]}") from None


def _file_input(key: str, path: Path, force_upload: bool = False) -> str:
    """Local file -> data URI (<1 MB) or an uploaded file URL. The data URI carries the mime type, which video models need
    to know the container. force_upload always goes through the file store: *_url inputs want a URL, and Replicate's own
    wrappers can read that store."""
    data = path.read_bytes()
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    if len(data) < 1_000_000 and not force_upload:
        return f"data:{mime};base64," + base64.b64encode(data).decode()
    boundary = "----mm" + uuid.uuid4().hex
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"content\"; filename=\"{path.name}\"\r\nContent-Type: {mime}\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
    raw, _ = _req(key, "POST", f"{API}/files", body, {"Content-Type": f"multipart/form-data; boundary={boundary}"})
    return json.loads(raw)["urls"]["get"]


def _resolve_inputs(key: str, item: Path, inp: dict) -> dict:
    """Replace local paths (relative to the item, or absolute) in string and list-of-string inputs."""
    def fix(v):
        if isinstance(v, str) and len(v) < 300 and "\n" not in v and not v.startswith(("http://", "https://", "data:")):
            for p in (item / v, Path(v)):
                try:
                    if p.is_file():
                        return _file_input(key, p)
                except OSError:
                    pass
        if isinstance(v, list):
            return [fix(x) for x in v]
        return v
    return {k: fix(v) for k, v in inp.items()}


def _version(key: str, model: str) -> str:
    raw, _ = _req(key, "GET", f"{API}/models/{model}")
    v = (json.loads(raw).get("latest_version") or {}).get("id")
    if not v:
        raise ReplicateError(f"{model}: no latest version")
    return v


def _predict(key: str, model: str, inp: dict, official: bool, wait_s: int = 300) -> dict:
    headers = {"Content-Type": "application/json", "Prefer": "wait=60"}
    if official:
        url, body = f"{API}/models/{model}/predictions", {"input": inp}
    else:
        url, body = f"{API}/predictions", {"version": _version(key, model), "input": inp}
    for attempt in range(8):
        try:
            raw, _ = _req(key, "POST", url, json.dumps(body).encode(), headers)
            break
        except ReplicateError as e:
            if "HTTP 429" in str(e) and attempt < 7:
                time.sleep(12)  # low-credit accounts are throttled to 6 predictions a minute
                continue
            raise
    pred = json.loads(raw)
    t0 = time.time()
    while time.time() - t0 < wait_s:  # a model's `wait_s` in models.json raises this: video generation takes minutes
        if pred.get("status") in ("succeeded", "failed", "canceled"):
            break
        time.sleep(2 if time.time() - t0 < 60 else 10)
        raw, _ = _req(key, "GET", pred["urls"]["get"])
        pred = json.loads(raw)
    if pred.get("status") != "succeeded":
        raise ReplicateError(f"{model}: {pred.get('status')}: {str(pred.get('error'))[:300]}")
    return pred


def _download(key: str, url: str, dest_stem: Path) -> Path:
    raw, headers = _req(key, "GET", url)
    ext = DELIVERY_EXT.get((headers.get("Content-Type") or "").split(";")[0].strip()) or Path(url.split("?")[0]).suffix or ".bin"
    dest = dest_stem.with_suffix(ext)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(raw)
    return dest


def _urls(output) -> list[str]:
    if isinstance(output, str):
        return [output] if output.startswith("http") else []
    if isinstance(output, list):
        return [u for u in output if isinstance(u, str) and u.startswith("http")]
    if isinstance(output, dict):
        return [v for v in output.values() if isinstance(v, str) and v.startswith("http")]
    return []


# ---------- tools ----------

def task_model(cfg: dict, task: str, override: str = "") -> str:
    """The model behind a task: the call's override when it names a listed model, else replicate.tasks[task]."""
    models = cfg.get("models", {})
    if override:
        if override not in models:
            raise ReplicateError(f"{override} is not in models.json replicate.models; add it with its price before use")
        return override
    m = cfg.get("tasks", {}).get(task)
    if not m:
        raise ReplicateError(f"no model for task {task} in models.json replicate.tasks")
    return m


def media_info(path: Path) -> dict:
    """Seconds, width, height and fps of a clip or a still, from ffprobe."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate:format=duration", "-of", "json", str(path)], capture_output=True, text=True)
    if out.returncode != 0:
        raise ReplicateError(f"ffprobe failed on {path.name}")
    d = json.loads(out.stdout)
    st = (d.get("streams") or [{}])[0]
    num, den = (str(st.get("r_frame_rate", "0/1")).split("/") + ["1"])[:2]
    return {"seconds": round(float((d.get("format") or {}).get("duration") or 0), 3), "width": st.get("width"), "height": st.get("height"), "fps": round(float(num) / float(den or 1), 3) if float(den or 1) else 0}


def _index_in_front(path: Path) -> bool:
    """True when the mp4's index (moov) comes before its media data (mdat): the file can be streamed."""
    import struct
    with path.open("rb") as f:
        pos, size = 0, path.stat().st_size
        while pos + 8 <= size:
            f.seek(pos)
            head = f.read(16)
            if len(head) < 8:
                return False
            n, kind = struct.unpack(">I4s", head[:8])
            if n == 1 and len(head) >= 16:
                n = struct.unpack(">Q", head[8:16])[0]
            if kind == b"moov":
                return True
            if kind == b"mdat":
                return False
            if n < 8:
                return False
            pos += n
    return False


def _probe_url(url: str) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate:format=duration", "-of", "json", "-user_agent", "mm-agent/0.1 python-urllib/3.11", url], capture_output=True, text=True)
    if out.returncode != 0:
        raise ReplicateError(f"ffprobe could not read {url[:80]}")
    d = json.loads(out.stdout); st = (d.get("streams") or [{}])[0]
    num, den = (str(st.get("r_frame_rate", "0/1")).split("/") + ["1"])[:2]
    return {"seconds": round(float((d.get("format") or {}).get("duration") or 0), 3), "width": st.get("width"), "height": st.get("height"), "fps": round(float(num) / float(den or 1), 3) if float(den or 1) else 0}


def run(item: Path, cfg: dict, budget_usd: float, name: str, model: str, input: dict, kind: str = "images", estimate_only: bool = False, task: str = "default", units: float = 1.0, usd_override: float | None = None, cache_key: list | None = None, cost_from=None) -> dict:
    """cache_key: what identifies this call for the cache when the input carries a throwaway upload URL (file hashes, prompt).
    cost_from(pred) -> usd or None: the real cost read from the prediction's metrics (token-priced models); the estimate otherwise."""
    mc = cfg.get("models", {}).get(model)
    if not mc:
        raise ReplicateError(f"{model} is not in models.json replicate.models; add it with its price before use")
    usd = round(float(mc.get("usd_per_unit", mc.get("usd_per_run", 0))) * float(units), 4) if usd_override is None else round(float(usd_override), 4)
    name = _safe(name)
    h = hashlib.sha256(json.dumps([model, cache_key if cache_key is not None else input], sort_keys=True).encode()).hexdigest()
    if estimate_only:
        return {"estimate_usd": usd, "model": model, "cached": _cached(item, h) is not None}
    cached = _cached(item, h)
    if cached:
        return {"files": [str(p.relative_to(item)) for p in cached], "usd": 0, "cached": True}
    for r in receipts(item):  # text answers are cached by their receipt, no file to check
        if r.get("hash") == h and r.get("text") is not None:
            return {"files": [], "text": r["text"], "usd": 0, "cached": True, "metrics": r.get("metrics")}
    _guard(item, cfg, budget_usd, usd, model, task)
    key = token(cfg)
    pred = _predict(key, model, _resolve_inputs(key, item, input), official=bool(mc.get("official", False)), wait_s=int(mc.get("wait_s", 300)))
    urls = _urls(pred.get("output"))
    files = []
    for i, u in enumerate(urls):
        stem = item / "work" / kind / (name if len(urls) == 1 else f"{name}-{i + 1}")
        files.append(_download(key, u, stem))
    rel = [str(p.relative_to(item)) for p in files]
    metrics = pred.get("metrics") or {}
    real = cost_from(pred) if cost_from else None
    if real is not None:
        usd = round(float(real), 4)
    row = {"ts": _now(), "tool": "replicate", "model": model, "files": rel, "usd": usd, "hash": h, "predict_time": metrics.get("predict_time"), "request_id": pred.get("id", ""), "metrics": {k: v for k, v in metrics.items() if k != "predict_time"} or None}
    text = None
    if not urls:
        o = pred.get("output")
        text = "".join(o) if isinstance(o, list) and all(isinstance(x, str) for x in o) else (o if isinstance(o, str) else json.dumps(o))
        row["text"] = text
    _receipt(item, row)
    out = {"files": rel, "usd": usd, "cached": False, "predict_time": metrics.get("predict_time"), "metrics": row["metrics"]}
    if text is not None:
        out["text"] = text
    return out


def _components(mask_path: Path, threshold: int = 128, scale: int = 4) -> list[tuple[int, int, int, int]]:
    """Bounding boxes of white regions in a mask, found on a downscaled copy. Returns (x0, y0, x1, y1) in full-size pixels."""
    from PIL import Image

    im = Image.open(mask_path)
    if im.mode == "RGBA":
        im = im.getchannel("A")
    else:
        im = im.convert("L")
    w, h = im.size
    small = im.resize((max(1, w // scale), max(1, h // scale)))
    sw, sh = small.size
    px = small.load()
    seen = bytearray(sw * sh)
    boxes = []
    for y in range(sh):
        for x in range(sw):
            if seen[y * sw + x] or px[x, y] < threshold:
                continue
            x0 = x1 = x
            y0 = y1 = y
            stack = [(x, y)]
            seen[y * sw + x] = 1
            n = 0
            while stack:
                cx, cy = stack.pop()
                n += 1
                x0, x1, y0, y1 = min(x0, cx), max(x1, cx), min(y0, cy), max(y1, cy)
                for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if 0 <= nx < sw and 0 <= ny < sh and not seen[ny * sw + nx] and px[nx, ny] >= threshold:
                        seen[ny * sw + nx] = 1
                        stack.append((nx, ny))
            if n * scale * scale >= 0.0005 * w * h:  # ignore specks
                boxes.append((x0 * scale, y0 * scale, min(w, (x1 + 1) * scale), min(h, (y1 + 1) * scale)))
    boxes.sort(key=lambda b: b[0])
    return boxes


def face_crop(item: Path, cfg: dict, budget_usd: float, image: str, name: str, pad: float = 0.35, model: str = "") -> dict:
    """Detect faces with the face-mask task's model, then crop each face (with padding) from the source image."""
    from PIL import Image

    src = (item / image) if (item / image).is_file() else Path(image)
    if not src.is_file():
        raise ReplicateError(f"no such image: {image}")
    model = task_model(cfg, "face-mask", model)
    res = run(item, cfg, budget_usd, f"{name}-mask", model, {"images": str(src), "blur_amount": 0, "bias": 0}, kind="images", task="face-mask")
    mask = item / res["files"][0]
    boxes = _components(mask)
    im = Image.open(src).convert("RGB")
    if boxes and all((b[2] - b[0]) * (b[3] - b[1]) > 0.8 * im.size[0] * im.size[1] for b in boxes):
        # MediaPipe returns an all-white mask when it finds no face (common on stylised cartoon faces)
        return {"mask": res["files"][0], "faces": [], "usd": res["usd"], "cached": res["cached"], "note": "no face detected; for cartoon styles use a character sheet as the reference instead"}
    w, h = im.size
    crops = []
    for i, (x0, y0, x1, y1) in enumerate(boxes):
        bw, bh = x1 - x0, y1 - y0
        side = int(max(bw, bh) * (1 + 2 * pad))
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        box = (max(0, cx - side // 2), max(0, cy - side // 2), min(w, cx + side // 2), min(h, cy + side // 2))
        out = item / "work" / "images" / f"{_safe(name)}-face-{i + 1}.png"
        im.crop(box).save(out)
        crops.append({"file": str(out.relative_to(item)), "box": list(box), "face_box": [x0, y0, x1, y1]})
    return {"mask": res["files"][0], "faces": crops, "usd": res["usd"], "cached": res["cached"]}


# ---------- model info: the input schema from the source, cached, free ----------

CACHE = ROOT / ".cache" / "replicate"


def model_info(cfg: dict, model: str, refresh: bool = False) -> dict:
    """What a model takes: its inputs (type, default, choices, range, description), required ones, and what it outputs,
    read from the model's own schema on Replicate. Cached under .cache/replicate/. No cost."""
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", model):
        raise ReplicateError("model must be owner/name")
    CACHE.mkdir(parents=True, exist_ok=True)
    cache = CACHE / (model.replace("/", "__") + ".json")
    from_cache = cache.is_file() and not refresh
    if from_cache:
        data = json.loads(cache.read_text(encoding="utf-8"))
    else:
        raw, _ = _req(token(cfg), "GET", f"{API}/models/{model}")
        data = json.loads(raw)
        cache.write_text(json.dumps(data), encoding="utf-8")
    ver = data.get("latest_version") or {}
    schema = (ver.get("openapi_schema") or {}).get("components", {}).get("schemas", {})
    inp = schema.get("Input", {})
    props = inp.get("properties", {})
    inputs = {}
    for k, v in sorted(props.items(), key=lambda kv: kv[1].get("x-order", 999)):
        row = {kk: v[kk] for kk in ("type", "default", "description", "minimum", "maximum", "format") if kk in v}
        ref = (v.get("allOf") or [{}])[0].get("$ref", "")
        if ref:
            enum = schema.get(ref.rsplit("/", 1)[-1], {})
            if "enum" in enum:
                row["choices"] = enum["enum"]
                row.setdefault("type", enum.get("type"))
        inputs[k] = row
    listed = model in cfg.get("models", {})
    tasks = [t for t, m in cfg.get("tasks", {}).items() if m == model]
    return {"model": model, "description": (data.get("description") or "")[:300], "latest_version": ver.get("id"), "run_count": data.get("run_count"),
            "inputs": inputs, "required": inp.get("required", []), "output": schema.get("Output", {}), "in_config": listed,
            "config": cfg.get("models", {}).get(model) if listed else None, "tasks": tasks, "cached": from_cache}


# ---------- task tools: the agent says what it wants, the mapping holds the model's names ----------

def _src(item: Path, rel: str, what: str) -> Path:
    p = (item / rel) if (item / rel).is_file() else Path(rel)
    if not p.is_file():
        raise ReplicateError(f"no such {what}: {rel}")
    return p


def _url_input(item: Path, ref: str, what: str) -> str:
    """A public https URL as is; a local file uploaded to Replicate's file store, as a URL its wrappers can read."""
    if ref.startswith(("http://", "https://")):
        return ref
    return _file_input(token_cached(), _src(item, ref, what), force_upload=True)


_TOKEN: dict = {}


def token_cached() -> str:
    if "key" not in _TOKEN:
        _TOKEN["key"] = envkeys.secret("REPLICATE_API_TOKEN")
    return _TOKEN["key"]


def remove_background_paid(item: Path, cfg: dict, budget_usd: float, image: str, name: str, model: str = "", estimate_only: bool = False) -> dict:
    m = task_model(cfg, "remove-bg-image", model)
    if m.startswith("bria/"):
        # Bria's `image` (file) input returns at most 1024 px wide; its `image_url` input keeps the input's size, and
        # Replicate's wrapper can read Replicate's own file store, so a local file is uploaded there and passed as a URL
        inp = {"image_url": _url_input(item, image, "image"), "preserve_alpha": True}
    else:
        inp = {"image": image if image.startswith(("http://", "https://")) else str(_src(item, image, "image"))}
    res = run(item, cfg, budget_usd, f"{name}-fg", m, inp, kind="images", task="remove-bg-image", estimate_only=estimate_only)
    res["model"] = m
    return res


def generate_background(item: Path, cfg: dict, budget_usd: float, image: str, name: str, prompt: str = "", reference: str = "", negative: str = "", seed: int | None = None, keep_size: bool = True, model: str = "", estimate_only: bool = False) -> dict:
    """A new background behind the subject of `image`, from a prompt or a reference picture."""
    if not prompt and not reference:
        raise ReplicateError("generate_background needs a prompt or a reference image")
    m = task_model(cfg, "generate-bg", model)
    # same as the cutout: `image_url` keeps the input's size, the `image` file field comes back 1024 px wide
    inp: dict = {"image_url": _url_input(item, image, "image"), "original_quality": bool(keep_size), "refine_prompt": True}
    if prompt:
        inp["bg_prompt"] = prompt
    if reference:
        inp["ref_image_url"] = _url_input(item, reference, "reference image")
    if negative:
        inp["negative_prompt"] = negative
    if seed is not None:
        inp["seed"] = int(seed)
    res = run(item, cfg, budget_usd, f"{name}-bg", m, inp, kind="images", task="generate-bg", estimate_only=estimate_only)
    res["model"] = m
    return res


def generate_video(item: Path, cfg: dict, budget_usd: float, name: str, prompt: str, seconds: int = 5, resolution: str = "480p", aspect: str = "16:9", image: str = "", negative: str = "", seed: int | None = None, expand: bool = False, model: str = "", estimate_only: bool = False) -> dict:
    """A clip from a prompt, or from a first-frame image guided by the prompt. Priced per second of output by resolution."""
    m = task_model(cfg, "video-gen", model)
    mc = cfg.get("models", {}).get(m, {})
    resolution = resolution.lower()
    rates = mc.get("usd_per_second", {})
    if resolution not in rates:
        raise ReplicateError(f"resolution must be one of {', '.join(rates)}")
    seconds = int(seconds)
    lo, hi = mc.get("seconds_range", [2, 30])
    if not lo <= seconds <= hi:
        raise ReplicateError(f"seconds must be {lo} to {hi}")
    if aspect not in ("adaptive", "16:9", "9:16", "1:1", "4:3", "3:4"):
        raise ReplicateError("aspect must be adaptive, 16:9, 9:16, 1:1, 4:3 or 3:4")
    if not prompt.strip():
        raise ReplicateError("generate_video needs a prompt")
    inp: dict = {"prompt": prompt, "duration": seconds, "resolution": resolution, "aspect_ratio": aspect, "enable_prompt_expansion": bool(expand)}
    if image:
        inp["image"] = _url_input(item, image, "first frame")  # the image's aspect then wins over `aspect`
    if negative:
        inp["negative_prompt"] = negative
    if seed is not None and int(seed) >= 0:
        inp["seed"] = int(seed)
    usd = round(float(rates[resolution]) * seconds, 4)
    res = run(item, cfg, budget_usd, f"{name}-{resolution}", m, inp, kind="video", task="video-gen", estimate_only=estimate_only, usd_override=usd)
    res.update({"model": m, "seconds": seconds, "resolution": resolution, "aspect": "from the image" if image else aspect})
    if not estimate_only and res.get("files"):
        res["file"] = res["files"][0]
        res["note"] = "H.264 30 fps 8-bit with the model's own soundtrack; plays in the composition as is (the render mutes clips; audio_extract pulls the sound when wanted). Look at it with video_frames before relying on it"
    return res


def upscale_image(item: Path, cfg: dict, budget_usd: float, image: str, name: str, factor: str = "2x", kind_of_picture: str = "photo", output_format: str = "png", model: str = "", estimate_only: bool = False) -> dict:
    """Upscale a still. factor 2x, 4x or 6x. kind_of_picture: photo, small (low-resolution input), drawn (CGI), detail (high fidelity), text."""
    src = _src(item, image, "image")
    m = task_model(cfg, "upscale-image", model)
    info = media_info(src)
    f = {"2x": 2, "4x": 4, "6x": 6}.get(factor)
    if not f:
        raise ReplicateError("factor must be 2x, 4x or 6x")
    out_mp = (info["width"] or 0) * (info["height"] or 0) * f * f / 1e6
    units = max(1, -(-out_mp // 24))  # started 24 MP blocks
    enhance = {"photo": "Standard V2", "small": "Low Resolution V2", "drawn": "CGI", "detail": "High Fidelity V2", "text": "Text Refine"}.get(kind_of_picture)
    if not enhance:
        raise ReplicateError("kind_of_picture must be photo, small, drawn, detail or text")
    inp = {"image": str(src), "enhance_model": enhance, "upscale_factor": factor, "output_format": output_format, "face_enhancement": False}
    res = run(item, cfg, budget_usd, f"{name}-{factor}", m, inp, kind="images", task="upscale-image", estimate_only=estimate_only, units=units)
    res.update({"model": m, "output_megapixels": round(out_mp, 1), "expected_size": [int((info["width"] or 0) * f), int((info["height"] or 0) * f)]})
    return res


def upscale_video(item: Path, cfg: dict, budget_usd: float, video: str, name: str, target: str = "1080p", fps: int = 30, model: str = "", estimate_only: bool = False) -> dict:
    """Upscale a clip to 720p, 1080p or 4k at 15-60 fps. Priced per started 5 seconds by target and fps."""
    src = _src(item, video, "video")
    m = task_model(cfg, "upscale-video", model)
    mc = cfg.get("models", {}).get(m, {})
    info = media_info(src)
    target = target.lower()
    if target not in ("720p", "1080p", "4k"):
        raise ReplicateError("target must be 720p, 1080p or 4k")
    if not 15 <= int(fps) <= 60:
        raise ReplicateError("fps must be 15 to 60")
    table = mc.get("usd_per_5s", {})
    rate = table.get(f"{target}/{60 if int(fps) > 30 else 30}")
    if rate is None:
        raise ReplicateError(f"no price for {target}/{fps} in models.json {m} usd_per_5s")
    blocks = max(1, -(-info["seconds"] // 5))
    usd = round(rate * blocks, 4)
    # Topaz reads the container from the input's mime/extension; the file-store URL has neither (a 4 MB upload failed
    # "source.container is required" on 12 Nov), so a clip that fits goes as a data URI, which carries the mime.
    data = src.read_bytes()
    if len(data) <= 8_000_000:
        video_in = f"data:{mimetypes.guess_type(src.name)[0] or 'video/mp4'};base64," + base64.b64encode(data).decode()
    else:
        video_in = str(src)
    inp = {"video": video_in, "target_resolution": target, "target_fps": int(fps)}
    res = run(item, cfg, budget_usd, f"{name}-{target}", m, inp, kind="video", task="upscale-video", estimate_only=estimate_only, usd_override=usd)
    res.update({"model": m, "input": info, "blocks_of_5s": int(blocks)})
    if not estimate_only and res.get("files"):
        # the model returns 10-bit HEVC, which the composition's browser does not play: an 8-bit H.264 copy is the file to use
        src_out = item / res["files"][0]
        h264 = src_out.with_name(src_out.stem + ".h264.mp4")
        if not h264.is_file():
            r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src_out), "-an", "-c:v", "libx264", "-crf", str(int(cfg.get("transcode_crf", 18))), "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(h264)], capture_output=True, text=True)
            if r.returncode != 0:
                raise ReplicateError(f"upscaled, but the H.264 copy failed: {r.stderr[-300:]}")
        res.update({"file": str(h264.relative_to(item)), "original": res["files"][0], "note": "use `file` (8-bit H.264) in the composition; `original` is the model's 10-bit HEVC, kept for provenance"})
    return res


def remove_background_video(item: Path, cfg: dict, budget_usd: float, video: str, name: str, background: str = "Transparent", container: str = "webm_vp9", keep_audio: bool = False, model: str = "", estimate_only: bool = False) -> dict:
    """Cut the subject out of a clip. Transparent needs webm_vp9, mov_proresks, mkv_vp9 or gif. Priced per second of output."""
    # video_url wants a URL: a data URI is refused. A local clip is uploaded to Replicate's file store and passed as that
    # URL. The model's host streams the file, so an mp4/mov whose index sits at the end is refused as "format not
    # supported"; a stream-copy remux with the index in front fixes it (tested 6 Nov), so that is done first.
    if video.startswith(("http://", "https://")):
        src = video
        info = _probe_url(video)
    else:
        local = _src(item, video, "video")
        info = media_info(local)
        if local.suffix.lower() in (".mp4", ".mov", ".m4v") and not _index_in_front(local):
            fast = local.with_name(local.stem + ".faststart" + local.suffix)
            if not fast.is_file() or fast.stat().st_mtime < local.stat().st_mtime:
                r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(local), "-c", "copy", "-movflags", "+faststart", str(fast)], capture_output=True, text=True)
                if r.returncode != 0:
                    raise ReplicateError(f"could not remux {local.name} with the index in front: {r.stderr[-200:]}")
            local = fast
        src = _file_input(token_cached(), local, force_upload=True)
    m = task_model(cfg, "remove-bg-video", model)
    if info["seconds"] > 60:
        raise ReplicateError("the model takes clips up to 60 s; cut first")
    if background == "Transparent" and container not in ("webm_vp9", "mov_proresks", "mkv_vp9", "gif"):
        raise ReplicateError("a transparent background needs webm_vp9, mov_proresks, mkv_vp9 or gif")
    units = max(1, -(-info["seconds"] // 1))
    inp = {"video_url": str(src), "background_color": background, "output_container_and_codec": container, "preserve_audio": bool(keep_audio)}
    res = run(item, cfg, budget_usd, f"{name}-cut", m, inp, kind="video", task="remove-bg-video", estimate_only=estimate_only, units=units)
    res.update({"model": m, "input": info})
    if not estimate_only and res.get("files"):
        cut = item / res["files"][0]
        res["file"] = res["files"][0]
        if cut.suffix.lower() == ".webm":
            # the matte: the alpha alone, white where the subject is. For checking the edge, and as a mask or a filler
            # in the composition. ffmpeg's default VP9 decoder drops alpha, so the clip is decoded with libvpx-vp9
            matte = cut.with_name(cut.stem + ".matte.mp4")
            if not matte.is_file():
                r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-c:v", "libvpx-vp9", "-i", str(cut), "-vf", "alphaextract", "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(matte)], capture_output=True, text=True)
                if r.returncode != 0:
                    res["matte_error"] = r.stderr[-200:]
            if matte.is_file():
                res["matte"] = str(matte.relative_to(item))
    return res


# ---------- video understanding: words about a clip or stills, as JSON ----------

DEFAULT_SHAPE = {
    "summary": "one sentence: what it is and for whom",
    "structure": ["how it opens", "where it turns", "how it ends"],
    "visual_style": ["look, colour mood, framing, how text sits on screen; short phrases"],
    "editing": ["cut rhythm, transitions, how long things hold; in words, no numbers"],
    "components": ["the recurring devices and elements"],
    "sound": ["music's role, effects, how the voice is delivered"],
    "works": ["three things that make it work"],
}
SYSTEM = ("You describe video for a content producer. Answer in plain words, short phrases, no numbers unless asked. "
          "Answer ONLY with JSON matching the shape you are given, nothing before or after it.")
MAX_SECONDS = 600


def _token_cost(mc: dict, pred: dict) -> float | None:
    m = pred.get("metrics") or {}
    i = m.get("token_input_count") or m.get("input_token_count") or m.get("prompt_token_count")
    o = m.get("token_output_count") or m.get("output_token_count") or m.get("candidates_token_count")
    if i is None or o is None:
        return None
    return float(i) * float(mc.get("usd_per_m_input", 0)) / 1e6 + float(o) * float(mc.get("usd_per_m_output", 0)) / 1e6


def _parse_json(text: str):
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.S)
    i, j = t.find("{"), t.rfind("}")
    if i >= 0 and j > i:
        t = t[i:j + 1]
    return json.loads(t)


def describe(item: Path, cfg: dict, budget_usd: float, media, question: str = "", shape=None, fps: float = 1.0, model: str = "", estimate_only: bool = False, name: str = "") -> dict:
    """Words about one clip (up to MAX_SECONDS) or up to ten stills, returned as parsed JSON in the caller's shape.
    For reading a reference. Not a checker: the measurement tools and the agent's own eyes on stills do that."""
    import video as video_mod

    m = task_model(cfg, "video-describe", model)
    mc = cfg.get("models", {}).get(m, {})
    fps = float(fps)
    if not question:
        question = "Describe this for a content producer who will plan a piece in a similar spirit."
    shape = shape or DEFAULT_SHAPE
    if isinstance(shape, str):
        shape = json.loads(shape)
    if not 1.0 <= fps <= 5.0:
        raise ReplicateError("fps must be between 1 and 5 sampled frames a second")
    stills = [media] if isinstance(media, str) and media.lower().endswith((".png", ".jpg", ".jpeg", ".webp")) else (media if isinstance(media, list) else None)
    prompt = f"{question}\n\nAnswer only with JSON of exactly this shape (fill the values, keep the keys):\n{json.dumps(shape, ensure_ascii=False)}"
    inp: dict = {"prompt": prompt, "system_instruction": SYSTEM, "temperature": 0.2, "max_output_tokens": int(mc.get("max_output_tokens", 4000)), "thinking_level": "none"}
    in_price, out_price = float(mc.get("usd_per_m_input", 0)), float(mc.get("usd_per_m_output", 0))
    assumed_out = int(mc.get("assumed_output_tokens", 1500))
    if stills is not None:
        if len(stills) > 10:
            raise ReplicateError("up to ten stills")
        paths = [str(_src(item, s, "still")) for s in stills]
        est_in = len(paths) * int(mc.get("tokens_per_still", 1120)) + len(prompt) // 4
        key = [hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16] for p in paths]
        inp["images"] = paths
        upload = None
    else:
        if isinstance(media, str) and media.startswith(("http://", "https://")):
            raise ReplicateError("give the clip as a file under the item; fetch it first")
        src = _src(item, media, "video")
        meta = video_mod.info(src)
        if meta["seconds"] > MAX_SECONDS:
            raise ReplicateError(f"the clip is {meta['seconds']:.0f} s; up to {MAX_SECONDS} s, cut it first")
        upload = Path(video_mod.working_copy(src, 480)["file"])
        key = [hashlib.sha256(src.read_bytes()).hexdigest()[:16], fps]
        est_in = int(meta["seconds"] * fps) * int(mc.get("tokens_per_frame", 66)) + int(meta["seconds"]) * int(mc.get("tokens_per_audio_second", 25)) + len(prompt) // 4
        inp["video_fps"] = fps
    est = est_in * in_price / 1e6 + assumed_out * out_price / 1e6
    if estimate_only:
        return {"estimate_usd": round(est, 4), "model": m, "fps": fps, "note": f"assumes {mc.get('tokens_per_frame', 66)} tokens a frame and {assumed_out} output tokens; the receipt shows the real counts"}
    if upload is not None:
        inp["videos"] = [_file_input(token_cached(), upload, force_upload=True)]
    res = run(item, cfg, budget_usd, name or "describe", m, inp, kind="text", task="video-describe", usd_override=est, cache_key=[m, key, prompt], cost_from=lambda pred, mc=mc: _token_cost(mc, pred))
    try:
        data = _parse_json(res.get("text") or "")
    except (ValueError, TypeError):
        data = {"_unparsed": (res.get("text") or "")[:2000]}
    return {"answer": data, "model": m, "fps": fps, "usd": res.get("usd"), "cached": res.get("cached"), "metrics": res.get("metrics")}
