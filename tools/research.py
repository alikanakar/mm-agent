"""source_check: are the sources in a fact sheet still live?

For each address: one GET with the agent's user agent, the HTTP status, the date, the final address after redirects, and a
short title. For a dead or refused address (404, 410, 403, timeouts) the Wayback Machine availability API is asked for an
archived copy, and that address is returned so the fact sheet can cite it. No page content is stored. Serial, polite, free.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

UA = "mm-agent/0.1 python-urllib/3.11"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _title(html: bytes) -> str:
    m = re.search(rb"<title[^>]*>(.*?)</title>", html[:200000], re.S | re.I)
    return re.sub(r"\s+", " ", m.group(1).decode("utf-8", "replace")).strip()[:140] if m else ""


def _wayback(url: str) -> str:
    try:
        q = "https://archive.org/wayback/available?url=" + urllib.parse.quote(url, safe="")
        req = urllib.request.Request(q, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
        snap = (d.get("archived_snapshots") or {}).get("closest") or {}
        return snap.get("url", "") if snap.get("available") else ""
    except Exception:
        return ""


def source_check(urls: list[str], timeout: int = 25, gap: float = 1.0) -> list[dict]:
    out = []
    for i, u in enumerate(urls):
        if i:
            time.sleep(gap)
        row = {"url": u, "checked_at": _now()}
        try:
            req = urllib.request.Request(u, headers={"User-Agent": UA, "Accept": "text/html,*/*"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read(300000)
                row.update({"status": r.status, "final_url": r.geturl(), "title": _title(body), "live": True})
        except urllib.error.HTTPError as e:
            row.update({"status": e.code, "live": False, "error": str(e.reason)})
        except Exception as e:
            row.update({"status": None, "live": False, "error": type(e).__name__})
        if not row.get("live"):
            arch = _wayback(u)
            row["archived_url"] = arch
            row["advice"] = "cite the archived copy" if arch else "no archived copy; keep the citation and mark it as unreachable on this date"
        out.append(row)
    return out
