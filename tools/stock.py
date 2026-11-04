"""Stock video from Wikimedia Commons for the mm-agent server: search and fetch.

Free, no key. Config: projects/<project>/brand/models.json, key "commons". Rules kept here, per the
Wikimedia User-Agent policy and API etiquette: a descriptive client name (never a generic agent), requests
in series with a pause between them, maxlag on every call, exponential backoff on ratelimited/maxlag errors,
cached searches, downloads only from the transcoded derivative URLs with a size cap.
Licence policy "unrestricted": CC0 and public domain only, attribution never required, and no Commons restriction notice
(trademark, personality rights, insignia). Policy "credited": also CC BY and CC BY-SA, and files that carry a restriction
notice are returned with the notice in `restrictions` so the agent can judge them against the brand's people-and-marks rule.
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
    """The "commons" section of the two-layer config (tools/models.json with the brand's models.json over it)."""
    import config
    try:
        return config.section(project_dir, "commons")
    except KeyError as e:
        raise StockError(str(e))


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
_CREDITED = ("cc by", "cc-by")


def _free(em: dict) -> bool:
    short = (em.get("LicenseShortName", {}).get("value") or "").lower()
    attr = str(em.get("AttributionRequired", {}).get("value", "")).lower()
    restr = (em.get("Restrictions", {}).get("value") or "").strip()
    return any(k in short for k in _FREE) and attr != "true" and not restr


def _needs_credit(em: dict) -> bool:
    short = (em.get("LicenseShortName", {}).get("value") or "").lower()
    attr = str(em.get("AttributionRequired", {}).get("value", "")).lower()
    return attr == "true" or short.startswith(_CREDITED)


def _restrictions(em: dict) -> str:
    """Commons' notice that something in the picture is restricted beyond copyright: a trademark, a person, an insignia."""
    return (em.get("Restrictions", {}).get("value") or "").strip()


def _allowed(em: dict, policy: str) -> bool:
    """unrestricted: CC0 and public domain only, no restriction notice. credited: also CC BY and CC BY-SA (any version),
    never NC or ND; a restriction notice does not exclude the file, it is reported."""
    if _free(em):
        return True
    if policy != "credited":
        return False
    short = (em.get("LicenseShortName", {}).get("value") or "").lower()
    free_lic = any(k in short for k in _FREE)
    credited_lic = short.startswith(_CREDITED) and "nc" not in short and "nd" not in short
    return free_lic or credited_lic


def _pages(data: dict) -> list[dict]:
    pages = (data.get("query") or {}).get("pages") or []
    return list(pages.values()) if isinstance(pages, dict) else list(pages)


def _year(em: dict) -> str:
    for k in ("DateTimeOriginal", "DateTime"):
        v = (em.get(k, {}).get("value") or "")
        m = re.search(r"(1[89]\d\d|20\d\d)", v)
        if m:
            return m.group(1)
    return ""


def _policy(cfg: dict, policy: str) -> str:
    pol = policy or cfg.get("policy", "unrestricted")
    if pol not in ("unrestricted", "credited"):
        raise StockError("policy must be unrestricted or credited")
    return pol


def search(item: Path, cfg: dict, query: str, max_seconds: float = 60, min_height: int = 720, limit: int = 10, kind: str = "video", policy: str = "") -> dict:
    """Search Commons for video or still images under the licence policy; results cached per item.
    Commons search needs every word to match, so a query that finds nothing is retried with fewer words (the last word dropped), down to two."""
    if kind not in ("video", "image"):
        raise StockError("kind must be video or image")
    pol = _policy(cfg, policy)
    limit = max(1, min(int(limit), 20))
    key = hashlib.sha256(json.dumps([kind, query, max_seconds, min_height, limit, pol]).encode()).hexdigest()[:12]
    cache = item / "work" / "stock" / f"search-{key}.json"
    if cache.is_file():
        return {**json.loads(cache.read_text(encoding="utf-8")), "cached": True}
    words = query.split()
    tried = []
    pages: list[dict] = []
    while words:
        q = " ".join(words)
        tried.append(q)
        data = _api(cfg, {
            "action": "query", "generator": "search", "gsrnamespace": "6", "gsrlimit": str(limit * 2),
            "gsrsearch": f"filetype:{'video' if kind == 'video' else 'bitmap'} " + ("haslicense:unrestricted " if pol == "unrestricted" else "") + q,
            "prop": "imageinfo|videoinfo", "iiprop": "url|size|mime|extmetadata",
            "iiextmetadatafilter": "LicenseShortName|LicenseUrl|AttributionRequired|Attribution|Artist|Credit|Restrictions|ImageDescription|DateTimeOriginal|DateTime",
            "viprop": "derivatives|size",
        })
        pages = _pages(data)
        if pages or len(words) <= 2:
            break
        words = words[:-1]
    out = []
    for p in pages:
        ii = (p.get("imageinfo") or [{}])[0]
        em = ii.get("extmetadata", {})
        dur = float(ii.get("duration") or 0)
        if not _allowed(em, pol):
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
            "attribution_required": _needs_credit(em),
            "restrictions": _restrictions(em),
            "year": _year(em),
            "seconds": round(dur, 1),
            "source_width": ii.get("width"), "source_height": ii.get("height"),
            "page": ii.get("descriptionurl"),
            "derivatives": sorted(ders, key=lambda d: d["height"] or 0),
        })
        if len(out) >= limit:
            break
    res = {"kind": kind, "query": query, "queries_tried": tried, "policy": pol, "results": out, "searched_at": _now()}
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return {**res, "cached": False}


def fetch(item: Path, cfg: dict, title: str, max_height: int = 1080, policy: str = "") -> dict:
    """Download the best derivative up to max_height into work/stock/, with a provenance sidecar. Images wider than the
    composition also get a working copy beside the original (the scene uses the copy)."""
    pol = _policy(cfg, policy)
    if not title.startswith("File:"):
        title = "File:" + title
    data = _api(cfg, {
        "action": "query", "titles": title, "prop": "imageinfo|videoinfo", "iiprop": "url|size|mime|extmetadata",
        "iiextmetadatafilter": "LicenseShortName|LicenseUrl|AttributionRequired|Attribution|Artist|Credit|Restrictions",
        "iiurlwidth": str(THUMB_WIDTH), "viprop": "derivatives|size",
    })
    pages = _pages(data)
    if not pages or pages[0].get("missing"):
        raise StockError(f"no such file on Commons: {title}")
    p = pages[0]
    ii = (p.get("imageinfo") or [{}])[0]
    em = ii.get("extmetadata", {})
    if not _allowed(em, pol):
        raise StockError(f"{title} is {em.get('LicenseShortName', {}).get('value')}; not allowed under policy {pol}")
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
        "attribution_required": _needs_credit(em), "restrictions": _restrictions(em), "policy": pol, "derivative": best.get("key"), "width": best.get("width"), "height": best.get("height"),
        "seconds": round(float(ii.get("duration") or 0), 1), "fetched_at": _now(), "file": str(dest.relative_to(item)),
    }
    if side["attribution_required"]:
        side["credit_line"] = f"{title[5:]} by {side['author'] or 'unknown author'}, {side['license']}, via Wikimedia Commons"
    result = {"file": side["file"], "license": side["license"], "attribution_required": side["attribution_required"], "restrictions": side["restrictions"], "seconds": side["seconds"], "width": side["width"], "height": side["height"], "bytes": dest.stat().st_size}
    if side["restrictions"]:
        result["note_restrictions"] = "Commons marks something in this picture as restricted beyond copyright; judge it against the people-and-marks rule and say so in the plan"
    if dest.suffix.lower() in (".jpg", ".jpeg", ".png"):
        import images
        wc = images.working_copy(dest, int(cfg.get("working_copy_max_width", 1920)))
        if wc.get("copied"):
            side["working_copy"] = str(Path(wc["file"]).relative_to(item))
            result["working_copy"] = side["working_copy"]
            result["note"] = "working_copy is for looking; the composition uses the original"
    dest.with_suffix(".json").write_text(json.dumps(side, ensure_ascii=False, indent=1), encoding="utf-8")
    result["sidecar"] = str(dest.with_suffix(".json").relative_to(item))
    with (item / "work" / "stock" / "sources.md").open("a", encoding="utf-8") as f:
        f.write(f"- {dest.name}: {title}, {side['license']}, {side['author'] or 'unknown author'}, {side['page']}" + (f" · CREDIT REQUIRED: {side['credit_line']}" if side["attribution_required"] else "") + (f" · RESTRICTION: {side['restrictions']}" if side["restrictions"] else "") + "\n")
    return result
