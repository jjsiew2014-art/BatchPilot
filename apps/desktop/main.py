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

from app import run, run_startup_smoke  # noqa: E402

if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--startup-smoke-test":
        sys.exit(run_startup_smoke(Path(sys.argv[2])))
    sys.exit(run())
