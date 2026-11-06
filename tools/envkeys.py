"""Secrets. One place: the process environment first, then the repo's own .env at the root (one NAME=value per line).
Nothing outside the repo is read. The value is returned to the caller and never printed, logged or written anywhere.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"


def secret(name: str) -> str:
    """The value of NAME from the environment or the root .env; raises KeyError with the name only when missing."""
    val = os.environ.get(name)
    if not val and ENV_FILE.is_file():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            if line.startswith(name + "="):
                val = line.split("=", 1)[1].strip().strip("'\"")
                break
    if not val:
        raise KeyError(f"{name} is not set in the environment or in {ENV_FILE.name} at the repo root (see .env.example)")
    return val
