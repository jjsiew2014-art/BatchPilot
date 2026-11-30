# YT Batch Studio — Milestone 1 Repository Audit Report (Phases 1–4)

**Audit Date:** 2026-11-20  
**Environment:** Windows x86_64 (`rustc 1.100.0`, `cargo 1.100.0`, Python `3.14.6`, `PySide6 6.11.2`, `playwright 1.65.2`)  
**Target Version:** `1.0.0` (Build `100`, DB Schema Target `v10`)

---

## 1. Existing System Architecture Verified

- **Frontend (`apps/desktop`):** PySide6 desktop GUI (`MainWindow`, 12 sidebar pages, dark QSS theme, non-blocking `QThreadPool` IPC & worker execution via `CoreClient` and `WorkerManager`, `EventListener` Qt signal translation).
- **Core Engine (`core/rust`):** Rust binary (`ytbs-core`) acting as single authoritative SQLite state owner (`sqlx` + WAL mode + foreign keys + pre-migration `VACUUM INTO` backups), file scanner, streaming SHA-256 hasher, task/description/schedule/upload state machines, and JSON Lines IPC server over `stdin`/`stdout` (logs isolated to `stderr`).
- **Background Workers (`workers/python/src/ytbs_workers`):** Jinja2 template engine, AI provider implementations (`mock`, `ollama`, `lm_studio`, `openai_compatible`), OS keychain credential backend (`keyring`), Playwright `BrowserProfileManager` / `BrowserManager` / `BrowserResourceManager`, modular YouTube Studio Page Objects (`pages/`, `components/`, `services/`), and CSV/JSON/HTML `ReportExporter`.
- **Database (`migrations/001`–`008`):** 39 SQLite tables across Phases 1–4 with `PRAGMA foreign_keys = ON` and `WAL` journal mode.
- **IPC Protocol (`shared/contracts/ipc_commands.json`, `shared/schemas/ipc_v1.schema.json`):** Version `1.0` NDJSON request/response/event protocol.

---

## 2. Phase 1–4 Implementation Audit Matrix

| Phase | Module / Feature | Status | Verified Implementation Notes |
| :---: | :--- | :---: | :--- |
| 1 | SQLite Engine, Migrations 001–008 & Backups | **Fully Implemented** | WAL, FK ON, streaming `VACUUM INTO` pre-migration backups (`database/mod.rs`). |
| 1 | Multi-channel & Browser Profile Isolation | **Fully Implemented** | Unlimited channels in SQLite, `UNIQUE(profile_dir)`, POSIX `0o700` hardening. |
| 1 | Video Import, Streaming SHA-256 & TXT Matching | **Fully Implemented** | 256 KiB streaming SHA-256 (`hashing/mod.rs`), NFC Unicode stem matching (`file_scanner/mod.rs`). |
| 1 | JSON Lines IPC (`CoreClient` / `ytbs-core`) | **Fully Implemented** | UUID request correlation, malformed-JSON rejection, async QThreadPool dispatch. |
| 2 | Templates v2, Prompt Studio & AI Providers | **Fully Implemented** | Jinja2 StrictUndefined validation, version snapshots, OS keychain refs, mock/Ollama/LM Studio/OpenAI-compat. |
| 2 | Per-Channel Descriptions & Batch Jobs | **Fully Implemented** | Strict `(video_id, channel_id)` isolation, approval overwrite guard, startup recovery for `running` jobs. |
| 3 | Advanced Scheduler, Timezones, DST & Conflicts | **Fully Implemented** | `chrono-tz`, DST ambiguous/nonexistent policies, 11-state machine, bulk planner, 15s local tick. |
| 4 | Playwright Browser Manager & Native Login | **Implemented w/ Debt** | Works with Chrome/Edge/Chromium; **Debt:** Windows PowerShell process close interpolated path string. |
| 4 | Channel Identity Verification & Upload POM | **Implemented w/ Debt** | Live UC ID/handle/name check, 15-stage upload, 5-axis verification; **Debt:** `ContentPage.open_draft_for_video` only handled `ytcp-video-row`, not mock `[data-testid='content-video-row']`. |
| 4 | Upload History Page (`apps/desktop/ui/pages/history.py`) | **Partial (Phase 4 Foundation)** | Filters by channel/stage/visibility/verification + logs/5-axis/artifacts; **Missing:** search by title/filename/ID, date range filter, SHA-256/duration/session/description-version/recovery details, CSV/JSON/HTML export from History, upload attempts tab, distinct 7-milestone indicators. |
| 4 | Upload Recovery | **Partial (Backend Foundation)** | `recover_interrupted_uploads_on_startup()` & `inspect_interrupted_upload()` exist; **Missing:** dedicated Recovery Center UI, SHA-256 re-verification on recovery, bounded exponential backoff, persisted `recovery_events` audit table, manual-attention gate for title-only matches in `UploadRecoveryService`. |
| 4 | Automated Reporting | **Partial (Manual Export Only)** | Task/Schedule/Upload summary CSV/JSON/HTML exports exist; **Missing:** 6 Phase 5 report types, user-configurable output directory, scheduled `report_jobs`, filters (channel, date range, status). |
| 4 | Multi-channel Management Center | **Partial** | Channels table shows basic profile/auth status; **Missing:** per-channel task counts (scheduled/pending/completed/failed/attention), last successful upload, watch folder assignment, configurable per-channel `upload_concurrency` enforcement. |
| 5 | Automatic Folder Monitoring | **Not Implemented** | Rust `notify` crate is in `Cargo.toml` with a helper stub (`create_folder_watcher`), but no `watch_folders`/`watched_file_events` tables, no stability detection, no thumbnail matching pipeline, no worker, and no UI page. |
| 5 | System Notifications | **Not Implemented** | No `notification_preferences`, no Windows/macOS native adapters, no non-blocking notification dispatch, no test sink. |
| 6 | Installers, Code Signing & Production Packaging | **Not Implemented** | Only dev launch scripts (`launch_yt_batch_studio.bat`/`.command`) exist; no Windows/macOS build scripts, installers, or version manifest. |

---

## 3. Baseline Automated Test Verification (Pre-Changes)

- `cargo test --manifest-path core/rust/Cargo.toml`: **29 passed, 0 failed** (12 unit + 17 integration tests).
- `.\.venv\Scripts\python.exe -m pytest -c workers\python\pyproject.toml -q`: **32 passed, 0 failed, 1 skipped** (`tests/smoke/test_real_youtube_smoke.py` opt-in live test).
- Total verified baseline: **61 passed, 0 failed, 1 skipped**.

---

## 4. Technical Debt, Broken Connections & Security Findings

1. **Event Name Mismatch (IPC Bug):**
   - `core/rust/src/scheduler/local_service.rs` emits `"SCHEDULER_TASK_DUE"` (line 149) and `"SCHEDULER_REQUIRES_ATTENTION"` (line 160), while `apps/desktop/services/event_listener.py` and `shared/contracts/ipc_commands.json` listen for `"SCHEDULE_TASK_DUE"` and `"SCHEDULE_REQUIRES_ATTENTION"`.
   - Also `local_service::get_local_scheduler_status` hardcodes `"phase": 3, "real_youtube_uploads_enabled": false`.
2. **PowerShell String Interpolation in Browser Cleanup (Security Hardening):**
   - `workers/python/src/ytbs_workers/browser/browser_manager.py` (`close_profile_browser_processes`, lines 316–331) interpolates `profile_dir` into a PowerShell `-Command` string. Must be replaced with environment variable parameter passing (`YTBS_TARGET_PROFILE_DIR`) and literal `.IndexOf(...)` comparison.
3. **Recovery Identification & Draft Resume Gaps:**
   - `workers/python/src/ytbs_workers/youtube_studio/services/recovery_service.py` treats title matches as `found_existing_video=True` without distinguishing reliable Video ID matches from uncertain non-ID matches, and `ContentPage.open_draft_for_video` only queries `ytcp-video-row`, preventing mock draft-resume testing against `[data-testid='content-video-row']`.
4. **Database Restoration & Integrity API Missing:**
   - `Database::create_backup` creates `VACUUM INTO` backups, but there is no `application_backups` metadata table, no exposed integrity check command, and no safe restore-to-temporary-DB verification API.
5. **Outdated UI & Report Notices:**
   - `MainWindow` title, `Sidebar` subtitle, and `ReportExporter` HTML templates reference Phase 1 / Phase 3 / Phase 4 wording instead of integrated v1.0.0 production wording.

---

## 5. Phase 5 & Phase 6 Execution Plan

1. **Milestone 1:** Fix identified technical debt & security hardening; introduce `shared/version.json` (`1.0.0`, build `100`); add non-destructive migrations `009_phase5_automation_and_ops.sql` and `010_phase5_indexes.sql` + `core/rust/src/phase5/` + `ipc/phase5_router.rs`.
2. **Milestone 2:** Complete Upload History Center (search, date range, SHA-256, duration, sessions, attempts, recovery history, 7 distinct lifecycle milestones, CSV/JSON/HTML export).
3. **Milestone 3:** Complete Upload Recovery Center (12-step diagnostic, SHA-256 & profile verification, remote Studio inspection, bounded exponential backoff, persisted `recovery_events`, screenshot viewer, manual resolution).
4. **Milestone 4:** Complete Automated Reporting Engine (6 report types, CSV/JSON/HTML, custom output directory, scheduled `report_jobs`, persisted report history).
5. **Milestone 5:** Complete Multi-Channel Management Center (unified status metrics, per-channel concurrency enforcement, watch folder assignments, default template selector).
6. **Milestone 6:** Complete Automatic Folder Monitoring (cross-platform `FolderWatcherService`, copy stabilization, temp-file filtering, SHA-256 dedup, TXT & thumbnail matching, `WATCH -> IMPORT -> REVIEW -> QUEUE`, `FolderMonitoringPage`).
7. **Milestone 7:** Complete System Notifications (Windows & macOS non-blocking native adapters, `InMemoryNotificationSink`, 10 event preferences, Settings UI integration).
8. **Milestones 8–11:** Comprehensive Rust, Python, Qt UI, Full 16-Step E2E Acceptance Test, Large-File (100 MB–10 GB), Network/Crash Recovery, SQLite Recovery, and Security test suites.
9. **Milestones 12–13:** Windows x86_64 release build & installer/uninstaller pipeline (and macOS ARM64 pipeline scripts, clearly marked `BLOCKED / NOT RUN` on Windows), full documentation suite, and Final Delivery Report.
