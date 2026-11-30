# Development Guide — YT Batch Studio

## 1. Prerequisites

### Windows 10 / 11
- **Python:** 3.12, 3.13, or 3.14 (verified on Python 3.14.6 with PySide6 6.11.2, Playwright 1.65.2, Pydantic 2.14.3)
- **Rust:** Stable toolchain via `rustup` (`x86_64-pc-windows-gnu` with WinLibs MinGW-w64 UCRT GCC, or `x86_64-pc-windows-msvc` with Visual Studio C++ Build Tools)
- **Optional:** `ffprobe` (FFmpeg) on `PATH` for video duration/resolution/format metadata extraction (importing works cleanly without it)

### macOS (Apple Silicon & Intel)
- **Xcode Command Line Tools:** `xcode-select --install`
- **Rust:** `curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh`
- **Python:** 3.12 or 3.13 (or 3.14 where PySide6 wheels exist)
- **Optional:** `brew install ffmpeg` for `ffprobe` metadata extraction

---

## 2. Setup & Build

### Automated Setup
- **Windows:** `.\scripts\setup_dev.ps1`
- **macOS:** `./scripts/setup_dev.sh`

### Manual Steps
```bash
# 1. Create and populate Python virtual environment
python -m venv .venv
# Windows: .\.venv\Scripts\python.exe -m pip install -e ".\workers\python[desktop,dev]"
# macOS:   .venv/bin/python -m pip install -e "./workers/python[desktop,dev]"

# 2. Install Playwright Chromium browser binary (Phase 4 YouTube Studio automation)
# Windows: .\.venv\Scripts\python.exe -m playwright install chromium
# macOS:   .venv/bin/python -m playwright install chromium

# 3. Build Rust Core Engine
cd core/rust
cargo build
```

---

## 3. Running the Desktop Application

- **Windows:** `.\scripts\run_desktop.ps1`
- **macOS:** `./scripts/run_desktop.sh`

Override data directory during development/testing:
```powershell
$env:YTBS_DATA_DIR = "$PWD\.dev_data"
.\scripts\run_desktop.ps1
```

---

## 4. Running Tests

Run the entire suite (Rust unit + integration, Python worker unit, IPC integration, and `pytest-qt` UI tests):
- **Windows:** `.\scripts\run_tests.ps1`
- **macOS:** `./scripts/run_tests.sh`

Individual test suites:
```bash
# Rust tests
cd core/rust && cargo test

# Python + Integration + PySide6 UI tests
.venv/Scripts/python.exe -m pytest -c workers/python/pyproject.toml -v
```

---

## 5. Pinned Dependencies

### Python (`workers/python/pyproject.toml`)
- `PySide6==6.11.2`
- `playwright==1.65.2`
- `pydantic==2.14.3`
- `Jinja2==3.1.6`
- `httpx==0.28.1`
- `keyring==25.7.0`
- `tzdata==2026.6` (IANA timezone database for Windows & cross-platform `zoneinfo`)
- `pytest==8.3.5`
- `pytest-qt==4.4.0`
- `pytest-asyncio==0.25.3`

### Rust (`core/rust/Cargo.toml`)
- `tokio`, `serde`, `serde_json`, `sqlx` (SQLite), `uuid`, `chrono`, `chrono-tz` (`0.10`), `sha2`, `thiserror`, `anyhow`, `tracing`, `notify`, `dirs`
