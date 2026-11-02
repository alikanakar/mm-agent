"""What this machine can carry. Read, never assumed: cores and memory decide how many render processes run at once.
The rule is deliberately plain: one process per four cores, at least one, at most max_processes; one fewer when memory is
under 16 GB. A small machine gets one process, which is the old behaviour, so nothing breaks, it only takes longer.
"""
from __future__ import annotations

import os
import platform
import subprocess


def memory_gb() -> float:
    try:
        if platform.system() == "Darwin":
            out = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout.strip()
            return round(int(out) / 1024**3, 1)
        pages = os.sysconf("SC_PHYS_PAGES")
        return round(pages * os.sysconf("SC_PAGE_SIZE") / 1024**3, 1)
    except Exception:
        return 0.0


def probe(max_processes: int = 4) -> dict:
    cores = os.cpu_count() or 1
    mem = memory_gb()
    n = max(1, min(max_processes, cores // 4))
    if mem and mem < 16:
        n = max(1, n - 1)
    return {"platform": f"{platform.system()} {platform.machine()}", "cpu_cores": cores, "memory_gb": mem, "render_processes": n}
