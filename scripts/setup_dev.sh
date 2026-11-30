#!/usr/bin/env bash
# BatchPilot — macOS / Linux Development Setup Script
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

echo "1. Creating Python virtual environment (.venv)..."
if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi

echo "2. Installing pinned Python dependencies (workers, PySide6, pytest)..."
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e "./workers/python[desktop,dev]"

echo "2b. Installing Playwright Chromium browser binary..."
.venv/bin/python -m playwright install chromium

echo "3. Building Rust Core Engine..."
(cd core/rust && cargo build)

echo "Setup complete. Run ./scripts/run_desktop.sh to launch BatchPilot."
