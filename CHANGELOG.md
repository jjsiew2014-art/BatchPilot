# Changelog

## [1.1.1] — Build 111 (Unified Redesign Across All Pages, Smart Thumbnails, Queue Cleanup & Stability Fixes)

### Added
- **Channel Management Redesign (`channels.py`, `channel_widgets.py`, `channel_dialog.py`, migration `019_channel_metadata_cache.sql`):**
  - 4 top summary KPI cards (`Total Channels`, `Connected`, `Disconnected`, `Total Subscribers`), card-based channel list with avatars/handles/status, search/filter/sort, and 3-tab right Inspector (`Basic Info`, `Settings`, `Analytics`).
  - Redesigned `Add Channel` dialog, real YouTube video count & total views extraction, synced circular avatars across all pages, and unified `DangerConfirmDialog` for destructive actions.
- **Redesigned Upload Queue, Upload History, Description Template, Settings & Dashboard:**
  - **Upload Queue:** 4 clickable KPI cards, `60×34` video thumbnails, circular channel avatars, collapsible `Recovery & Diagnostics`, and unified `DangerConfirmDialog` / diagnostic dialogs.
  - **Upload History:** 4 clickable KPI cards, avatar channel dropdown, date presets, 7-stage milestone overview, Attempts/Recovery/Logs/Verification/Artifacts tabs, and shared `ScreenshotViewerDialog`.
  - **Description Template:** Unified segmented tab switching and `DangerConfirmDialog`.
  - **Settings:** Clean `General & Engine` and `Diagnostics & Logs` tabs, compact header banner, 2-column Bento layout, custom browser `Browse...` picker, 4 diagnostic KPI cards, and filterable log viewer.
  - **Dashboard:** Enlarged 2×3 KPI cards with crisp anti-aliased icons, removed extra sections, and reused unified `ChannelListCard` overview (without extra three-dot menu).

### Changed
- **Batch Upload Previews (`prepare_view.py`, `schedule_view.py`, `publish_view.py`, `quick_upload_controls.py`):** Automatic video-frame thumbnails when no custom thumbnail is set (with clear uploaded vs. `Snapshot from Video` label in list & grid views), final YouTube titles, larger thumbnails, channel avatars, wider date/timezone controls, and removed duplicate top channel selector.
- **Streamlined Navigation & Upload Queue Actions:** Removed redundant `Video Library` and `Watch Folders` UI (keeping underlying tables/IPC safe), removed legacy `Simulated Task` / `Create Upload Task` header buttons and dead dialogs (`CreateTaskDialog`, `CreateUploadTaskV4Dialog`), promoted `Upload Selected` as primary action, and showed `Run Simulated` only for simulated tasks.
- **Global Version Alignment:** Bumped app version to `1.1.1` (Build `111`, `db_migration_version: 19`). Updated `README.md` and added bilingual `release/RELEASE_NOTES_v1.1.1.md`.

### Fixed
- **Flashing Popup Windows:** Prevented brief top-level window flashes during startup and page switching.
- **Theme & Style Consistency:** Mapped all missing Light mode hex tokens in `theme_manager.py`, unified `Publishing Calendar` active button styling, replaced unscoped transparent parent stylesheets with `TransparentHost`, and fixed circular avatar anti-aliasing and narrow layout clipping.
- **Simplified Chinese Translations (`zh_cn.py`):** Removed all 64 duplicate keys (resolving 26 conflicts) and added 23 missing translations.
- **Build & Test Hygiene:** Removed UTF-8 BOM from `shared/version.json`, added teardown guards on background thumbnail signals, and bound `self` on `QTimer.singleShot` callbacks.

## [1.1.0] — Build 110 (Batch Upload Redesign, State-Driven Studio Wizard, Tutorial, Theme Fixes & Packaging Fix)

### Added
- **Batch Upload Redesign (formerly Quick Upload) (`apps/desktop/ui/pages/quick_upload.py`, `quick_upload_views/`):**
  - Rebuilt the workflow into three YouTube Studio-aligned steps: **1 Prepare**, **2 Visibility**, and **3 Publish**.
  - **Prepare:** Side-by-side Video Source & Channel cards, Media Queue with List/Grid views, search/filter/sort, dedicated Size and Duration columns, 6-tile Batch Settings accordion (Description, Playlist, Tags, Audience, Subtitles, More Settings including Inter-Video Cooldown & Altered Content AI disclosure), redesigned Batch Rename dialog, and Video Inspector with embedded manual-play video preview.
  - **Visibility:** Segmented **Private / Unlisted / Public / Schedule** controls; instant upload checklist for immediate modes, consolidated Schedule Timing options (including timezone & auto-fit date), read-only Monthly Calendar preview, and Schedule Preview table.
  - **Publish:** 70/30 Studio Bento 2×2 layout featuring **Batch Upload Progress** (118px radial donut, elapsed timer, gradient progress bar, 5-column KPI strip), **Current Upload**, 7-column **Upload Queue** (rounded thumbnails, pill progress bars, status badges, independent Pause/Resume/Stop Upload buttons, clickable blue YouTube URLs opening in the system default browser + right-click Copy/Open menu), **Live Activity** timeline with `View All →`, and harmonized bottom Upload Summary bar.
- **7-Step Spotlight Tutorial (`tutorial_overlay.py`, `tutorial_steps.py`):** First-run guided tour with window-resize-safe spotlight positioning, concise copy, SQLite completion persistence, and replay via the top-right **Tutorial** button.
- **Altered Content (AI Disclosure) Setting (migration `018_upload_task_altered_content.sql`, Rust Core, Desktop UI, Playwright worker):** Optional `Leave Unset` / `No` / `Yes` setting persisted per batch, draft, and channel, and applied during YouTube Studio's Details step when available.
- **Packaged Startup Smoke Test (`packaging/windows/build_windows.ps1`):** Added `[3.6/5]` frozen EXE startup verification (`--startup-smoke-test`) ensuring UI, Rust Core IPC, and native `QtMultimedia` preview backend initialize cleanly before generating the installer.

### Changed
- **State-Driven YouTube Studio Upload Wizard (`video_details_page.py`, `upload_service.py`, `selectors.py`):** Replaced fixed-step wizard clicking with state-driven progression that reads the active YouTube Studio step after each transition to support 4-, 5-, and 6-step dialogs (including optional Monetization / Ad Suitability screens).
- **Global Version Alignment (`shared/version.json`, `Cargo.toml`, `Cargo.lock`, `pyproject.toml`, `packaging/`, UI labels):** Bumped app version to `1.1.0` (Build `110`, `db_migration_version: 18`).
- **README & Release Notes:** Rewrote `README.md` in plain user-friendly language and added bilingual `release/RELEASE_NOTES_v1.1.0.md`.

### Fixed
- **Windows EXE Startup Crash (`QVideoWidget returned NULL without setting an exception`) (`video_preview_player.py`, `ytbs_desktop.spec`, `build_windows.ps1`):**
  - Deferred `QVideoWidget` / `QMediaPlayer` / `QAudioOutput` creation to `_ensure_backend()` with safe fallback to external player when native multimedia initialization fails.
  - Removed foreign `.venv\Lib\site-packages` injection from `ytbs_desktop.spec` `pathex` and enforced building strictly with the project `.venv` interpreter so PyInstaller no longer mixes global and venv `Qt6Multimedia.dll` copies.
  - Replaced `Compress-Archive` with Python `zipfile` in `build_windows.ps1` to avoid Windows file-lock races immediately after smoke testing.
- **Theme Switching Lag & Light Mode Consistency (`theme_manager.py`, `theme.qss`, `sidebar.py`):** Eliminated lag when toggling Light/Dark/System themes, fixed leftover dark elements/low-contrast buttons/black icons in Light mode (including Publishing Calendar & Batch Upload), and fixed initial sidebar styling on startup.
- **Empty-State Media Icon Alignment (`quick_upload_widgets.py`):** Fixed `EmptyStateWidget` horizontal centering so the circular media icon aligns with its title and description in Media Queue and Video Inspector.
- **Live Activity Timeline Crash (`quick_upload_widgets.py`):** Fixed `ActivityTimelineWidget.clear_events()` deleting `_empty_lbl` instead of skipping it (`is not self._empty_lbl`), and removed unsupported `font-variant-numeric` CSS property warnings.

## [1.0.2] — Build 102 (Schedule Sync, Post-Schedule "Got it" Modal, Direct Publish Calendar Tracking & Taskbar Icon Fixes)

### Fixed
- **Schedule Date/Time & Browser Timezone Sync (`video_details_page.py`, `selectors.py`, `browser_manager.py`, `upload_service.py`, `quick_upload.py`):**
  - Removed `#datepicker-trigger` from `STUDIO_SELECTORS["schedule_date_input"]` and waited for `ytcp-date-picker input` to become visible before filling, preventing premature target mismatch.
  - Added multi-locale date/time parsing & formatting (English, CJK `YYYY年M月D日`, `上午/下午`, `YYYY/M/D`, `DD.MM.YYYY`, `DD/MM/YYYY` vs `MM/DD/YYYY`), direct 15-minute time dropdown item selection, and strict readback verification.
  - Reopened reused browser contexts when `timezone_id` changes and probed live page `Intl.DateTimeFormat().resolvedOptions().timeZone` before scheduling so YouTube Studio receives the exact intended wall-clock time. Added `Asia/Shanghai` to Quick Upload's common timezone list.
- **Post-Schedule `"We're still checking your content"` (`Got it`) Blocking Modal (`video_details_page.py`, `base_page.py`, `studio_home_page.py`):**
  - Automatically detects and clicks **`Got it`** (`知道了` / `我知道了` / `了解`) when YouTube Studio displays `"We're still checking your content"` over `ytcp-uploads-dialog` during HD processing/checks, without ever pressing `Escape` or short-circuiting prematurely, allowing batch uploads to proceed uninterrupted.
- **Direct Publish (`public` / `unlisted` / `private`) Recording in Publishing Calendar (`scheduler/service.rs`, `quick_upload/service.rs`, `upload/service.rs`):**
  - Recorded non-scheduled direct-publish uploads in `scheduled_publications` (`publishing_mode = 'immediate_handoff'`) so `public`, `unlisted`, and `private` uploads appear in Publishing Calendar and transition cleanly to `handed_off` upon completion.
- **Windows 64-bit Taskbar Icon Display (`app_icon.py`, `app.py`, `main_window.py`):**
  - Declared explicit 64-bit `ctypes.wintypes` (`HWND`, `HANDLE`, `WPARAM`, `LPARAM`) signatures for `LoadImageW`, `SendMessageW`, and `SetClassLongPtrW`, bound both `WM_SETICON` and `GCLP_HICON`/`GCLP_HICONSM` class icons, added `QIcon.availableSizes()` PNG fallback, and registered `.ico` in Windows `AppUserModelId`.
- **Batch Launcher Path Resolution (`apps/desktop/main.py`):**
  - Added `workers/python/src` directly to `sys.path` on source launches so `launch_BatchPilot.bat` works reliably even if the workspace directory is moved or renamed.

## [1.0.1] — Build 101 (Quick Upload Scan Optimization & Publishing Calendar Fixes)

### Improved
- **Quick Upload Folder Scanning (`core/rust/src/quick_upload/scanner.rs`, `file_scanner/mod.rs`, `video_repo.rs`):**
  - Added size-grouped lazy SHA-256 hashing and 128 KiB head/tail quick fingerprinting so unique-sized videos skip full-file hashing during folder scan.
  - Added a pure-Rust MP4/MOV header parser (`extract_mp4_mov_metadata_fast`) that skips `mdat` and extracts duration, resolution, and rotation matrix in `< 1 ms` without spawning `ffprobe.exe` per video.
  - Added bounded in-memory scan caching, single-root canonicalization, and low-CPU/HDD-friendly worker concurrency (`clamp(cpus / 2, 1, 3)`).
- **Low-Spec PC UI Responsiveness (`apps/desktop/ui/pages/quick_upload.py`, `quick_upload_helpers.py`):**
  - Moved table thumbnail decoding to a background `_ThumbBatchDecodeRunnable` (8 thumbnails per batch) with generation cancellation and scaled `QImageReader` decoding in the Inspector.
  - Cached parsed SRT text per item to eliminate redundant disk reads during UI refreshes.

### Fixed
- **Publishing Calendar Completed Status & Warning Display (`apps/desktop/ui/pages/publishing_calendar.py`, `core/rust/src/scheduler/`, `upload/service.rs`):**
  - Prioritized `handed_off` (completed upload) status to render green (`#38C998`) in calendar cards and list badges instead of being overridden by pre-upload `warning` status.
  - Fixed case-sensitive severity filtering (`"WARNING"` / `"BLOCKED"`) in `_render_selected_issues` so validation messages display properly in the details pane.
  - Eliminated false `CAPTION_MISSING` warnings when an approved per-channel description already exists, and synced `validation_status = 'pass'` upon upload completion (`handed_off`).

## [1.0.0] — Build 100 (Phases 5 & 6: Reporting, Recovery, Automation, Testing & Release Packaging)

### Added
- **Version Manifest & Release Alignment (`shared/version.json`, `Cargo.toml`, `pyproject.toml`):** Standardized app version `1.0.0` (Build `100`, DB schema `v10`).
- **Additive SQLite Migrations (`009`, `010`):** Extended `channel_upload_settings` (`upload_concurrency`), `upload_tasks` (`recovery_status`, `next_retry_at`, `last_recovery_decision`), and `reports`; added 7 operational tables (`watch_folders`, `watched_file_events`, `recovery_events`, `report_jobs`, `notification_preferences`, `notification_history`, `application_backups`) plus performance indexes (`47` tables total) and non-destructive `VACUUM INTO` pre-migration backups.
- **Upload History Center (`apps/desktop/ui/pages/history.py`, Rust `GET_UPLOAD_HISTORY` & `GET_UPLOAD_STATUS`):** Search by video title, filename, or YouTube Video ID; filter by channel, date range, upload stage, visibility, and verification status; inspect 22+ fields, complete upload attempt history, persisted recovery history, and 7 distinct lifecycle milestones (`file_uploaded`, `video_processing_completed`, `metadata_saved`, `visibility_configured`, `video_published`, `scheduled_publication_confirmed`, `final_verification_completed`); export CSV, JSON, and HTML.
- **Upload Recovery Center (`core/rust/src/phase5/recovery_service.rs`, `services/recovery_service.py`, `ui/pages/recovery_center.py`):** 12-step recovery diagnostic verifying local file existence, streaming SHA-256, channel status, browser profile isolation, prior attempts + stage logs (`may_have_remote_upload`), remote Studio inspection (never matching by filename alone), bounded exponential backoff (`min(30 * 2^retry_count, 3600)`), duplicate-upload conflict guards, and persisted actions (`retry`, `resume`, `verify_again`, `resolve_manual`, `cancel_recovery`).
- **Automated Reporting Engine (`reporting_service.rs`, `reporting/exporter.py`, `reports.py`):** Added 6 report types (`daily_upload`, `weekly_upload`, `monthly_upload`, `channel_activity`, `failed_uploads`, `recovery`) across CSV, JSON, and HTML with custom output directory, scheduled `report_jobs`, report history, and strictly zero fabricated analytics.
- **Multi-Channel Management Center (`channels.py`, `GET_CHANNEL_MANAGEMENT_OVERVIEW`):** Unified multi-channel status table, unlimited channels, per-channel default template selector, watch folder count, and strict per-channel `upload_concurrency` enforcement.
- **Automatic Folder Monitoring (`watcher/folder_watcher.py`, `watch_service.rs`, `folder_monitoring.py`):** Channel-assigned watch folders with temporary-file filtering (`.part`, `.tmp`, `.crdownload`, etc.), copy stabilization checks, open-lock verification, SHA-256 deduplication, same-basename `.txt` and `JPG/JPEG/PNG/WEBP` matching, `WATCH -> IMPORT -> REVIEW -> QUEUE` workflow, rename/delete/disconnect/permission handling, and pause/resume controls.
- **Native System Notifications (`notifications/service.py`, `notification_service.rs`, `settings.py`):** Non-blocking queue-backed dispatcher with native Windows WinRT Toast and macOS `osascript` adapters, `InMemoryNotificationSink`, persistent notification preferences for 10 event types, and history logging.
- **Frozen Packaging & Multi-Suite Verification:** Added PyInstaller frozen bundle path resolution (`bootstrap.py`, `app.py`), Windows production packaging & silent install/upgrade/uninstall (`packaging/windows/`), macOS ARM64 build/signing scripts (`packaging/macos/`), full 16-step Playwright + Qt + Core E2E acceptance test, 100 MB–10 GB large-file stress suite, 10-scenario network/crash recovery suite, database WAL/v8-upgrade/restore suite, and 10-control security suite.

### Fixed / Hardened
- Fixed Phase 3 scheduler event names (`SCHEDULE_TASK_DUE`, `SCHEDULE_REQUIRES_ATTENTION`) in `core/rust/src/scheduler/local_service.rs`.
- Hardened Windows browser process termination in `browser_manager.py` to pass target paths exclusively via `YTBS_TARGET_PROFILE_DIR`.
- Fixed Bearer/raw API-key log redaction in `profile_manager.py` (`_SENSITIVE_PATTERN` + `_RAW_SECRET_PATTERN`) and extended page-body CAPTCHA keyword detection in `browser_manager.py`.
- Fixed `Database::restore_backup_to()` to validate source backup integrity before writing target restore paths.
- Fixed `run_recovery_diagnostic()` and `recover_interrupted_upload()` to inspect `upload_logs` stage transitions alongside `upload_attempts.ended_stage`, preventing blind retries after mid-upload failures, and emitted `UPLOAD_REQUIRES_ATTENTION` when diagnostics require manual attention.

## [0.4.0] — Phase 4: YouTube Upload Automation Engine

### Added
- **Incremental SQLite Migrations (`007`, `008`):** Non-destructively extended `browser_profiles`, `upload_tasks`, and `upload_sessions`, added 5 Phase 4 tables (`channel_upload_settings`, `thumbnail_assets`, `upload_attempts`, `upload_verifications`, `upload_artifacts`), added idempotent unique index `uq_upload_tasks_scheduled_pub`, and added startup recovery `recover_interrupted_uploads_on_startup()`.
- **Rust Core Phase 4 Upload Orchestration (`core/rust/src/upload/`, `phase4_router.rs`):** 15-stage `UploadStage` state machine, 5-state `VerificationStatus` gate (real uploads cannot be marked `completed` without `verified`), 7-state `BrowserAuthStatus`, atomic upload locks, thumbnail validation/matching, channel upload settings with explicit unattended opt-in enforcement, pre-retry duplicate upload guard (`inspect_interrupted_upload`), Phase 3->4 `dispatch_due_scheduled_publications` bridge, and real SQLite upload history & reports.
- **Browser Profile, Playwright & Resource Management (`ytbs_workers/browser/`):** Upgraded `BrowserProfileManager` (7 auth states, storage metrics, POSIX `0o700` permissions, security warning), upgraded `BrowserManager` (standard Playwright Chromium persistent contexts, version tracking, crash listener, login-safe diagnostic screenshots), and added `BrowserResourceManager` (default concurrency `1`, configurable max browsers, per-channel exclusive `asyncio.Lock`).
- **Modular YouTube Studio POM & Services (`ytbs_workers/youtube_studio/`):** Centralized semantic `SelectorCompatibilityLayer`, modular `pages/` (`StudioHomePage`, `UploadPage`, `VideoDetailsPage`, `VideoElementsPage`, `ChecksPage`, `VisibilityPage`, `ContentPage`), `components/` (honest progress reader, thumbnail uploader, confirmation dialog reader), `ChannelIdentityVerifier`, pure-Python `ThumbnailValidator` (PNG/JPEG/WEBP headers, dimensions, 2 MiB limit), `YouTubeStudioUploadService` (single IANA timezone conversion, `MANUAL_CONFIRMATION` vs opt-in), 5-axis `UploadVerificationService`, and `UploadRecoveryService`.
- **Phase 4 Desktop UI & Reports (`apps/desktop/`):** Upgraded Channels (`Upload Settings`, `Open Browser (Login)`, `Verify Channel Identity`), Upload Queue (15 stages, Browser Resource Monitor, Dispatch Due Scheduled, Playwright Start, Confirm Publication, Inspect & Recover, Resolve Attention), Upload History (filters, YouTube Video ID/URL + Open URL, 5-axis Verification & Artifact viewer), and Reports (Upload Reports tab + CSV/JSON/HTML export).
- **Testing & Opt-In Real Smoke Procedure:** Installed Playwright Chromium, created local Mock YouTube Studio HTML fixtures (`index.html`, `challenge.html`, `broken_layout.html`), added real Chromium E2E tests, PySide6 UI tests, and opt-in real YouTube smoke test (`tests/smoke/test_real_youtube_smoke.py` + `docs/REAL_YOUTUBE_SMOKE_TEST.md`).

## [0.3.0] — Phase 3: Advanced Scheduler & Publishing Planner

### Added
- **Incremental SQLite Migrations (`005`, `006`):** Added 9 Phase 3 scheduling tables (`channel_schedule_profiles`, `publishing_plans`, `schedule_rules`, `schedule_rule_exceptions`, `schedule_templates`, `scheduled_publications`, `schedule_conflicts`, `schedule_validation_results`, `schedule_execution_logs`), partial unique duplicate guard `uq_sched_pub_active_video_channel`, 3 seeded default schedule templates, and startup recovery for interrupted `executing` publications and stale locks.
- **Rust Core Scheduling Engine (`core/rust/src/scheduler/`):**
  - 11-state `ScheduleStatus` lifecycle (`draft`, `validating`, `ready`, `scheduled`, `paused`, `requires_attention`, `cancelled`, `execution_pending`, `executing`, `execution_failed`, `handed_off`).
  - `chrono-tz` IANA Timezone & deterministic DST resolver (`earlier | later | reject` for fall-back ambiguous times; `shift_forward | reject` for spring-forward nonexistent times) with transparent `dst_resolution_note`.
  - Bulk Scheduling Planner supporting `sequential`, `round_robin`, and `custom_rules` strategies with non-destructive preview and atomic transactional confirmation (all-or-nothing rollback or explicit `allow_partial`).
  - 14-point Channel-Scoped Conflict Detector & Range-Bounded Auto-Resolver (strictly respects `[start_date, end_date]`, never silently shifts outside range; two different channels may publish simultaneously).
  - Repeatable Pre-Publishing Validator (`VIDEO`, `CAPTION`, `DESCRIPTION`, `CHANNEL`, `SCHEDULE`), including per-(video, channel) description re-binding on channel move.
  - Bounded Recurring Rules Engine (`daily`, `weekly`, `weekdays`, `weekends`, `monthly_first_day`, `custom_weekdays`) with 30/60/90-day horizons, DST wall-clock preservation, manual-edit protection, and rule deletion preserving confirmed schedules.
  - Local Background Scheduler (`spawn_background_scheduler`, 15s tick) with atomic SQLite locking transitioning valid due publications to `execution_pending` (Phase 4 handoff; never fake `completed`) or `requires_attention`.
- **Phase 3 IPC & Python Workers:** Added 34 backward-compatible Phase 3 IPC commands & 13 events, `ytbs_workers.scheduling` helpers (`tzdata==2026.6`, media file validation, IANA formatting, template bundle JSON import/export), and Schedule Reports CSV/JSON/HTML export.
- **Phase 3 Desktop UI (`apps/desktop/`):** Added **Publishing Calendar** (Month, Week, Day, List views + filters + inspector + real backend drag-and-drop rescheduling), 7-step **Bulk Scheduling Wizard**, 8-section **Publishing Queue** + Local Scheduler status monitor, **Schedule Templates & Recurring Rules**, **Channel Scheduling Profile** dialog, **Conflict Resolution** dialog, and **Schedule Reports** tab.
- **Performance Optimization:** Cached `ffprobe` availability check in `file_scanner` and precomputed O(1) day/week capacity buckets in `find_next_available_slot`, verifying 1,000 scheduled publications in under 5 seconds.

## [0.2.0] — Phase 2: Advanced Description Studio & AI Generation Engine

### Added
- **Incremental SQLite Migrations (`003`, `004`):** Extended `description_templates` (`category`, `description`, `current_version`) and added 10 new tables (`description_template_versions`, `ai_providers`, `ai_models`, `ai_prompt_presets`, `ai_prompt_preset_versions`, `channel_writing_profiles`, `video_descriptions`, `description_versions`, `description_jobs`, `description_job_items`, `ai_usage_logs`), plus automatic pre-migration `VACUUM INTO` backups and startup interrupted-job recovery.
- **Advanced Template Engine & Template Manager:** Added `album`, `year`, and `custom_text` variables, Jinja2 AST undefined-variable and empty-value inspection warnings, categories, template duplication, version history, and validated JSON import/export.
- **Unified Async AI Provider Layer:** Implemented async `AIProvider` (`test_connection`, `list_models`, `generate_async`) with duration, token usage, finish reason, cancellation, and exponential backoff retries across:
  - `MockAIProvider` (offline deterministic + streaming/cancellation/failure injection)
  - `OllamaProvider` (`/api/tags` discovery + `/api/chat` streaming + model-not-found handling)
  - `LMStudioProvider` (local OpenAI-compatible `/v1/models` + `/v1/chat/completions`)
  - `OpenAICompatibleProvider` (configurable base URL, custom headers, rate-limit backoff, permanent error fast-fail)
- **OS Secure Credential Storage:** Added `ytbs_workers.security.CredentialStore` using `keyring==25.7.0` (Windows Credential Manager & macOS Keychain) with secret sanitization across all logs and exceptions, plus Rust Core `SECURITY_VIOLATION` guards rejecting raw API keys in SQLite.
- **AI Prompt Studio:** Persistent system/user prompt presets, version history, channel assignment, secret-free resolved prompt preview, and live test generation.
- **Per-Channel Description State Machine, Review & Version Diff/Restore:** Enforced `NOT_GENERATED | GENERATING | DRAFT | APPROVED | EDITED | FAILED` transitions with explicit confirmation before overwriting `APPROVED`, manual editing, single & confirmed batch approval, `TEMPLATE_GENERATED | AI_GENERATED | MANUAL_EDIT | RESTORED_VERSION` history, line-level visual diff comparison, and non-destructive version restore.
- **Batch Generation Engine & Recovery:** Concurrent `BatchGenerationOrchestrator` (default concurrency `1`), pause/resume/cancel, failure isolation, retry failed/interrupted items, elapsed & honest ETA reporting, duplicate-job guard, and startup crash recovery — verified on a 100-video batch test.
- **Multi-Channel Writing Profiles:** Per-channel writing style, language, hashtag rules, fixed intro, user copyright notice, custom instructions, and default template/provider/model/preset wired into Channels & Description Studio.
- **3-Panel Advanced Description Studio UI:** 7 integrated tabs (Studio, Template Manager, Prompt Studio, AI Providers, Batch Queue, Review & Approval, Version History) plus SQL-paginated `LIST_VIDEOS`.

## [0.1.0] — Phase 1: Foundation & Video Management
- Initial Rust Core + SQLite + JSON Lines IPC + PySide6 Desktop UI + Python Workers monorepo foundation.
