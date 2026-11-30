#!/usr/bin/env bash
# BatchPilot — Full Automated Test Suite Runner (macOS / Linux)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

echo "=== Running Rust Core Unit & Integration Tests ==="
(cd core/rust && cargo build && cargo test)

echo "=== Running Python Workers, IPC Integration & PySide6 UI Tests ==="
.venv/bin/python -m pytest -c workers/python/pyproject.toml -v
