#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
  echo "[YT Batch Studio] Python virtual environment not found."
  echo "Running first-time setup..."
  ./scripts/setup_dev.sh
fi

if [ ! -f "core/rust/target/debug/ytbs-core" ] && [ ! -f "core/rust/target/release/ytbs-core" ]; then
  echo "[YT Batch Studio] Rust Core binary not found. Building..."
  (cd core/rust && cargo build)
fi

".venv/bin/python" "apps/desktop/main.py" "$@"
