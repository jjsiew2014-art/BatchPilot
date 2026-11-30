"""BatchPilot Desktop Application entry point."""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure apps/desktop is on sys.path when launched directly via `python apps/desktop/main.py`
_DESKTOP_DIR = Path(__file__).resolve().parent
if str(_DESKTOP_DIR) not in sys.path:
    sys.path.insert(0, str(_DESKTOP_DIR))

from app import run  # noqa: E402

if __name__ == "__main__":
    sys.exit(run())
