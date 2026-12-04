"""BatchPilot Desktop Application entry point."""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure apps/desktop and workers/python/src are on sys.path when launched directly via `python apps/desktop/main.py`
_DESKTOP_DIR = Path(__file__).resolve().parent
_WORKERS_SRC = _DESKTOP_DIR.parents[1] / "workers" / "python" / "src"
for _p in (_WORKERS_SRC, _DESKTOP_DIR):
    if _p.is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from app import run  # noqa: E402

if __name__ == "__main__":
    sys.exit(run())
