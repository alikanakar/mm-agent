"""Two-layer configuration.

tools/models.json is the core: providers, model ids, prices, limits, a verified date per model.
projects/<brand>/brand/models.json is the brand's: voices by role, defaults, licence policy, paths. Secrets are not config: they live in the root .env (tools/envkeys.py).
load(project_dir) returns core with the brand merged over it (dicts merge key by key, anything else is replaced).
Adding a voice or a model is a config edit, never a code edit.
"""
from __future__ import annotations

import json
from pathlib import Path

CORE = Path(__file__).resolve().parent / "models.json"


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load(project_dir: Path) -> dict:
    core = json.loads(CORE.read_text(encoding="utf-8")) if CORE.is_file() else {}
    brand_file = project_dir / "brand" / "models.json"
    brand = json.loads(brand_file.read_text(encoding="utf-8")) if brand_file.is_file() else {}
    cfg = _merge(core, brand)
    cfg["_project_dir"] = str(project_dir)
    return cfg


def section(project_dir: Path, name: str) -> dict:
    cfg = load(project_dir)
    if name not in cfg:
        raise KeyError(f'no "{name}" section in tools/models.json or {project_dir / "brand" / "models.json"}')
    s = dict(cfg[name])
    s["_project_dir"] = cfg["_project_dir"]
    return s
