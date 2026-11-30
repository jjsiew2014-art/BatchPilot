#!/usr/bin/env bash
# BatchPilot — macOS / Linux Launch Script
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if [ ! -f "core/rust/target/debug/ytbs-core" ] && [ ! -f "core/rust/target/release/ytbs-core" ]; then
  echo "Rust Core binary not found — building..."
  (cd core/rust && cargo build)
fi

.venv/bin/python apps/desktop/main.py "$@"
