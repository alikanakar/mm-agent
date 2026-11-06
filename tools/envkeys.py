"""Secrets. Loaded once when the server starts: every NAME=value line of the repo's own .env goes into the process
environment, unless the shell already set that name. From then on a tool reads os.environ like any program would.
Nothing outside the repo is read. Values are never printed, logged or written anywhere.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"


def load() -> list[str]:
    """Put the .env lines into os.environ (the shell wins); returns the names that were loaded, never the values."""
    names: list[str] = []
    if ENV_FILE.is_file():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            if k and not os.environ.get(k):
                os.environ[k] = v.strip().strip("'\"")
                names.append(k)
    return names


def secret(name: str) -> str:
    """os.environ[name], with a plain error naming the variable and the file when it is missing."""
    val = os.environ.get(name)
    if not val:
        raise KeyError(f"{name} is not set: export it in the shell or put it in {ENV_FILE.name} at the repo root (see .env.example)")
    return val
