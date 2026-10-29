"""Stock video from Wikimedia Commons for the mm-agent server: search and fetch.

Free, no key. Config: projects/<project>/brand/models.json, key "commons". Rules kept here, per the
Wikimedia User-Agent policy and API etiquette: a descriptive client name (never a generic agent), requests
in series with a pause between them, maxlag on every call, exponential backoff on ratelimited/maxlag errors,
cached searches, downloads only from the transcoded derivative URLs with a size cap.
Licence policy "unrestricted": CC0 and public domain only; attribution never required, no restrictions.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html import unescape
from pathlib import Path

API = "https://commons.wikimedia.org/w/api.php"
STANDARD_WIDTHS = [500, 960, 1280, 1920, 3840]  # Wikimedia standard thumbnail widths; other widths and originals get HTTP 429
THUMB_WIDTH = 1920
_last_request = 0.0


class StockError(Exception):
    pass


def load_config(project_dir: Path) -> dict:
    cfg = json.loads((project_dir / "brand" / "models.json").read_text(encoding="utf-8")).get("commons")
    if not cfg:
        raise StockError('no "commons" section in brand/models.json')
    return cfg


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _get(cfg: dict, url: str, timeout: int = 60, stream_to: Path | None = None, max_bytes: int | None = None) -> bytes | Path:
    """One GET, serialised with a pause, with backoff on 429/503 or API lag errors."""
    global _last_request
    gap = float(cfg.get("min_seconds_between_requests", 1.0))
    delay = 5
    for attempt in range(4):
        wait = gap - (time.time() - _last_request)
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(url, headers={"User-Agent": cfg["user_agent"], "Accept-Encoding": "identity"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                _last_request = time.time()
                if stream_to is None:
                    return resp.read()
                total = 0
                with stream_to.open("wb") as f:
                    while True:
                        chunk = resp.read(1 << 20)
                        if not chunk:
                            break
                        total += len(chunk)
                        if max_bytes and total > max_bytes:
                            f.close()
                            stream_to.unlink(missing_ok=True)
                            raise StockError(f"download over the {max_bytes >> 20} MB cap; pick a smaller derivative")
                        f.write(chunk)
                return stream_to
        except urllib.error.HTTPError as e:
            _last_request = time.time()
            if e.code in (429, 503) and attempt < 3:
                try:
                    wait_s = min(30, int(e.headers.get("Retry-After", delay)))
                except ValueError:
                    wait_s = delay
                time.sleep(wait_s)
                delay *= 2
                continue
            raise StockError(f"HTTP {e.code} from Commons: {e.read().decode(errors='replace')[:200]}") from None
    raise StockError("Commons kept rate-limiting; try later")


def _api(cfg: dict, params: dict) -> dict:
    params = {"format": "json", "formatversion": "2", "maxlag": "5", **params}
    delay = 5
    for attempt in range(4):
        raw = _get(cfg, API + "?" + urllib.parse.urlencode(params))
        data = json.loads(raw)
        err = data.get("error", {})
        if err.get("code") in ("maxlag", "ratelimited") and attempt < 3:
            time.sleep(delay)
            delay *= 2
            continue
        if err:
            raise StockError(f"Commons API error {err.get('code')}: {err.get('info', '')[:200]}")
        return data
    raise StockError("Commons API stayed lagged; try later")


def _strip(html: str) -> str:
    return unescape(re.sub(r"<[^>]+>", "", html or "")).strip()


PLAYABLE = {"video/webm": ".webm", "application/ogg": ".ogv", "video/ogg": ".ogv"}


def _playable(p: dict, ii: dict) -> list[dict]:
    """WebM transcodes plus the original when Chrome can play it (WebM or Ogg); each as key, width, height, url, ext."""
    out = [{"key": d.get("transcodekey"), "width": d.get("width"), "height": d.get("height"), "url": d.get("src"), "ext": ".webm"}
           for d in (p.get("videoinfo") or [{}])[0].get("derivatives", []) if "webm" in str(d.get("type", ""))]
    ext = PLAYABLE.get(ii.get("mime", ""))
    if ext and ii.get("url"):
        out.append({"key": "original", "width": ii.get("width"), "height": ii.get("height"), "url": ii["url"], "ext": ext})
    return sorted(out, key=lambda d: d["height"] or 0)


_FREE = {"cc0", "public domain", "pd"}


def _free(em: dict) -> bool:
    short = (em.get("LicenseShortName", {}).get("value") or "").lower()
    attr = str(em.get("AttributionRequired", {}).get("value", "")).lower()
    restr = (em.get("Restrictions", {}).get("value") or "").strip()
    return any(k in short for k in _FREE) and attr != "true" and not restr


def search(item: Path, cfg: dict, query: str, max_seconds: float = 60, min_height: int = 720, limit: int = 10, kind: str = "video") -> dict:
    """Search Commons for free-to-use video or still images; results cached per item."""
    if kind not in ("video", "image"):
        raise StockError("kind must be video or image")
    limit = max(1, min(int(limit), 20))
    key = hashlib.sha256(json.dumps([kind, query, max_seconds, min_height, limit]).encode()).hexdigest()[:12]
    cache = item / "work" / "stock" / f"search-{key}.json"
    if cache.is_file():
        return {**json.loads(cache.read_text(encoding="utf-8")), "cached": True}
    data = _api(cfg, {
        "action": "query", "generator": "search", "gsrnamespace": "6", "gsrlimit": str(limit * 2),
        "gsrsearch": f"filetype:{'video' if kind == 'video' else 'bitmap'} haslicense:unrestricted {query}",
        "prop": "imageinfo|videoinfo", "iiprop": "url|size|mime|extmetadata",
        "iiextmetadatafilter": "LicenseShortName|LicenseUrl|AttributionRequired|Attribution|Artist|Credit|Restrictions|ImageDescription",
        "viprop": "derivatives|size",
    })
    out = []
    for p in data.get("query", {}).get("pages", []):
        ii = (p.get("imageinfo") or [{}])[0]
        em = ii.get("extmetadata", {})
        dur = float(ii.get("duration") or 0)
        if not _free(em):
            continue
        if kind == "video":
            if dur > max_seconds or dur <= 0:
                continue
            ders = _playable(p, ii)
            if not ders or max(d["height"] or 0 for d in ders) < min_height:
                continue
        else:
            if (ii.get("height") or 0) < min_height or ii.get("mime") not in ("image/jpeg", "image/png"):
                continue
            ders = [{"key": "original", "width": ii.get("width"), "height": ii.get("height"), "url": ii.get("url"), "ext": ".jpg" if ii.get("mime") == "image/jpeg" else ".png"}]
        out.append({
            "title": p["title"],
            "description": _strip(em.get("ImageDescription", {}).get("value", ""))[:240],
            "license": em.get("LicenseShortName", {}).get("value"),
            "license_url": em.get("LicenseUrl", {}).get("value"),
            "author": _strip(em.get("Attribution", {}).get("value") or em.get("Artist", {}).get("value", "")),
            "seconds": round(dur, 1),
            "source_width": ii.get("width"), "source_height": ii.get("height"),
            "page": ii.get("descriptionurl"),
            "derivatives": sorted(ders, key=lambda d: d["height"] or 0),
        })
        if len(out) >= limit:
            break
    res = {"kind": kind, "query": query, "policy": "unrestricted (CC0 and public domain only)", "results": out, "searched_at": _now()}
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return {**res, "cached": False}


def fetch(item: Path, cfg: dict, title: str, max_height: int = 1080) -> dict:
    """Download the best WebM derivative up to max_height into work/stock/, with a provenance sidecar."""
    if not title.startswith("File:"):
        title = "File:" + title
    data = _api(cfg, {
        "action": "query", "titles": title, "prop": "imageinfo|videoinfo", "iiprop": "url|size|mime|extmetadata",
        "iiextmetadatafilter": "LicenseShortName|LicenseUrl|AttributionRequired|Attribution|Artist|Credit|Restrictions",
        "iiurlwidth": str(THUMB_WIDTH), "viprop": "derivatives|size",
    })
    pages = data.get("query", {}).get("pages", [])
    if not pages or pages[0].get("missing"):
        raise StockError(f"no such file on Commons: {title}")
    p = pages[0]
    ii = (p.get("imageinfo") or [{}])[0]
    em = ii.get("extmetadata", {})
    if not _free(em):
        raise StockError(f"{title} is not CC0/public domain without conditions ({em.get('LicenseShortName', {}).get('value')}); policy is unrestricted only")
    if ii.get("mime") in ("image/jpeg", "image/png"):
        # the standard-width thumbnail, or the original when the image is smaller than that width
        # always a standard-width thumbnail, the largest one smaller than the image; originals get HTTP 429
        width = ii.get("width") or 0
        std = max([s for s in STANDARD_WIDTHS if s < width] or [STANDARD_WIDTHS[0]])
        if std != THUMB_WIDTH:
            ii2 = _api(cfg, {"action": "query", "titles": title, "prop": "imageinfo", "iiprop": "url|size", "iiurlwidth": str(std)})["query"]["pages"][0]["imageinfo"][0]
            ii["thumburl"], ii["thumbwidth"], ii["thumbheight"] = ii2.get("thumburl"), ii2.get("thumbwidth"), ii2.get("thumbheight")
        ders = [{"key": f"thumb{std}", "width": ii.get("thumbwidth"), "height": ii.get("thumbheight"), "url": ii["thumburl"], "ext": ".jpg"}]
    else:
        # prefer a transcode; the original only when no transcode fits (originals are rate-limited)
        ders = [d for d in _playable(p, ii) if (d.get("height") or 0) <= max_height]
        if any(d["key"] != "original" for d in ders):
            ders = [d for d in ders if d["key"] != "original"]
    if not ders:
        raise StockError(f"{title}: no playable file at or under {max_height}p")
    best = max(ders, key=lambda d: d.get("height") or 0)
    stem = re.sub(r"[^a-z0-9]+", "-", title[5:].rsplit(".", 1)[0].lower()).strip("-")[:60]
    dest = item / "work" / "stock" / f"{stem}-{best.get('height')}p{best['ext']}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.is_file():
        _get(cfg, best["url"], timeout=120, stream_to=dest, max_bytes=int(cfg.get("max_download_mb", 200)) << 20)
    side = {
        "title": title, "page": ii.get("descriptionurl"), "license": em.get("LicenseShortName", {}).get("value"), "license_url": em.get("LicenseUrl", {}).get("value"),
        "author": _strip(em.get("Attribution", {}).get("value") or em.get("Artist", {}).get("value", "")), "credit": _strip(em.get("Credit", {}).get("value", "")),
        "attribution_required": False, "derivative": best.get("key"), "width": best.get("width"), "height": best.get("height"),
        "seconds": round(float(ii.get("duration") or 0), 1), "fetched_at": _now(), "file": str(dest.relative_to(item)),
    }
    dest.with_suffix(".json").write_text(json.dumps(side, ensure_ascii=False, indent=1), encoding="utf-8")
    with (item / "work" / "stock" / "sources.md").open("a", encoding="utf-8") as f:
        f.write(f"- {dest.name}: {title}, {side['license']}, {side['author'] or 'unknown author'}, {side['page']}\n")
    return {"file": side["file"], "sidecar": str(dest.with_suffix('.json').relative_to(item)), "license": side["license"], "seconds": side["seconds"], "width": side["width"], "height": side["height"], "bytes": dest.stat().st_size}
