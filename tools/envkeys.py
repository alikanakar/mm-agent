"""Secrets, resolved per call in three layers: the shell first, then the project's .env, then the repo root's.
First hit wins, so a brand can own its keys (posting tokens, separate provider billing) in projects/<name>/.env
while the root .env carries the engine's shared provider keys. A project's keys never reach another project's
calls, because nothing is written into the process environment. Nothing outside the repo is read. Values are
never printed, logged or written anywhere.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
_shell: dict[str, str] = dict(os.environ)  # the real shell, captured at import


def load() -> list[str]:
    """Kept for the server's start-up call: re-snapshots the shell. The old behaviour (dumping the root .env
    into os.environ) is gone — it made the root file masquerade as the shell and shadow the project layer."""
    global _shell
    _shell = dict(os.environ)
    return []


def _file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip():
                out[k.strip()] = v.strip().strip("'\"")
    return out


def secret(name: str, project_dir: str | Path | None = None) -> str:
    """The shell, then <project_dir>/.env, then the root .env; a plain error when no layer has it."""
    val = _shell.get(name)
    if val:
        return val
    if project_dir:
        val = _file(Path(project_dir) / ".env").get(name)
        if val:
            return val
    val = _file(ENV_FILE).get(name)
    if val:
        return val
    raise KeyError(f"{name} is not set: export it in the shell, put it in projects/<name>/.env for one brand's own key, or in {ENV_FILE.name} at the repo root (see .env.example)")
