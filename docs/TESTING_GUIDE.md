# Testing & Verification Guide — YT Batch Studio (v1.0.0)

## 1. Prerequisites

- Rust Core built cleanly (`cargo build --manifest-path core/rust/Cargo.toml` and/or `--release`)
- Python `.venv` configured via `.\scripts\setup_dev.ps1` (or `./scripts/setup_dev.sh`)
- Playwright Chromium installed (`.\.venv\Scripts\python.exe -m playwright install chromium`)

---

## 2. Standard Automated Test Suites

### Full Automated Run (Rust + Python + UI + Integration + Stress + Security)
```powershell
# Windows (runs Rust cargo build/test + full pytest suite)
powershell -ExecutionPolicy Bypass -File .\scripts\run_tests.ps1
```
Or invoke components directly:
```powershell
cargo test --manifest-path core/rust/Cargo.toml
.\.venv\Scripts\python.exe -m pytest -c workers\python\pyproject.toml -v
```

```bash
# macOS / Linux
./scripts/run_tests.sh
```

Configured `pytest` test roots (`workers/python/pyproject.toml`):
- `tests/python` — Worker unit tests (Phase 2 AI/templates/credentials, Phase 3 TZ/DST/validation/exporters, Phase 4 thumbnail/verification/selectors/resources, Phase 5 watcher/recovery/reporting/notifications)
- `tests/integration` — IPC/SQLite persistence, Playwright multi-channel Studio E2E, PySide6 Qt UI tests (`test_ui_qt.py` .. `test_phase5_ui_qt.py`), and 16-step Final End-to-End Acceptance test (`test_phase5_6_full_e2e.py`)
- `tests/stress` — Large-file handling (`test_large_file_handling.py`), 10-scenario network/browser/worker/core-crash recovery (`test_network_and_crash_recovery.py`), WAL/rollback/backup-restore/`v8 -> v10` upgrade recovery (`test_database_recovery.py`)
- `tests/security` — 10 security & safety controls (`test_security_controls.py`)

---

## 3. Full 4-Tier Large-File Stress Benchmark (100 MB, 1 GB, 5 GB, 10 GB)

During regular `pytest` runs, `test_large_file_handling.py` defaults to `100` MB (`YTBS_LARGE_FILE_SIZES_MB="100"`) so CI completes rapidly. Execute the full benchmark across `100 MB`, `1 GB`, `5 GB`, and `10 GB` against the release `ytbs-core` binary:

```powershell
cargo build --release --manifest-path core/rust/Cargo.toml
$env:YTBS_LARGE_FILE_SIZES_MB = "100,1024,5120,10240"
.\.venv\Scripts\python.exe -m pytest -c workers\python\pyproject.toml tests/stress/test_large_file_handling.py -v
```
Output telemetry (throughput MB/s, Rust Core Peak RSS, Python Peak RSS, streaming SHA-256 verification, duplicate check, Qt UI event-loop latency) is recorded in [docs/evidence/large_file_stress_results.json](evidence/large_file_stress_results.json).

---

## 4. Windows Packaged Installer & Upgrade Validation

After running `.\packaging\windows\build_windows.ps1`, execute the end-to-end installer validation script (installs silently into a temp folder, verifies `YTBatchStudio.exe` headless startup + installed `bin/ytbs-core.exe` IPC/SQLite, performs an in-place upgrade asserting channel data survival, and runs `Uninstall.exe`):
```powershell
.\.venv\Scripts\python.exe packaging\windows\validate_windows_package.py
```
Validation evidence is saved to [docs/evidence/windows_packaging_validation.json](evidence/windows_packaging_validation.json).

---

## 5. Controlled Opt-In Real YouTube Studio Smoke Test

Live YouTube upload automation is **never** executed automatically in CI or unauthenticated environments (`YTBS_RUN_REAL_YOUTUBE_SMOKE` unset -> skipped cleanly):
```powershell
$env:YTBS_RUN_REAL_YOUTUBE_SMOKE = "1"
.\.venv\Scripts\python.exe -m pytest -c workers\python\pyproject.toml tests/smoke/test_real_youtube_smoke.py -v
```
See [REAL_YOUTUBE_SMOKE_TEST.md](REAL_YOUTUBE_SMOKE_TEST.md) for prerequisite private test channel setup and safety constraints.
