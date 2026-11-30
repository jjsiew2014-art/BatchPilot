# Release Notes — YT Batch Studio v1.0.0 (Build 100)

## Release Overview

**YT Batch Studio `1.0.0` (Build `100`, Database Schema `v10`)** completes Phases 1 through 6, delivering a local-first cross-platform desktop application for multi-channel YouTube batch management, AI-assisted description generation, timezone/DST-aware scheduling, persistent browser-isolated Playwright YouTube Studio upload automation, complete Upload History & Recovery Centers, automated reporting, channel-assigned folder monitoring, native system notifications, and production Windows packaging.

---

## What's Included Across Phases 1–6

### Phase 1 — Foundation & Video Library
- Two-process architecture (`Rust Core` over JSON Lines IPC + `PySide6 Desktop UI` + `Python Workers`)
- Persistent WAL/FK-enabled SQLite storage with automatic pre-migration backups
- Streaming 256 KiB SHA-256 video import & duplicate detection
- Same-basename `.txt` caption matching & unlimited channel profiles

### Phase 2 — Description Studio & AI Engine
- Sandboxed Jinja2 template engine v2 + version history + JSON import/export
- Prompt Studio with channel-isolated presets & secret-free preview
- Async AI provider layer (`MockAIProvider`, `OllamaProvider`, `LMStudioProvider`, `OpenAI-Compatible`) with API keys stored exclusively in the OS Credential Manager / Keychain (`keyring`)
- Per-`(video_id, channel_id)` immutable description version history, line diff viewer, batch job orchestration, and crash recovery

### Phase 3 — Advanced Scheduler & Publishing Planner
- 11-state scheduling lifecycle with `chrono-tz` IANA timezone & deterministic DST handling
- Publishing Calendar (Month/Week/Day/List with drag-and-drop), 7-step Bulk Planner (`sequential`, `round_robin`, `custom_rules`), 14-point conflict detector/auto-resolver, bounded recurring rules, and local 15-second scheduler service

### Phase 4 — YouTube Upload Automation Engine
- 15-stage upload state machine with per-channel browser profile isolation (`profiles/channel_<id>/`)
- Live Channel Identity Verification (`UC...` Channel ID, handle, name) before file selection; automatic halt on login/2FA/CAPTCHA or channel mismatch (zero stealth/bypass logic)
- Modular Playwright YouTube Studio Page Object Model, honest indeterminate/determinate progress monitoring, `PNG/JPEG/WEBP` thumbnail validator, single timezone conversion, `MANUAL_CONFIRMATION` default + explicit unattended opt-in, and 5-axis observable verification gate

### Phase 5 — Reporting, Recovery, Folder Monitoring & Notifications
- **Upload History Center:** Searchable (`title`, `filename`, `youtube_video_id`), filterable (`channel`, `date range`, `upload status`, `visibility`, `verification status`), 22+ detail fields, full attempt + recovery histories, 7 distinct lifecycle milestones (`file_uploaded`, `video_processing_completed`, `metadata_saved`, `visibility_configured`, `video_published`, `scheduled_publication_confirmed`, `final_verification_completed`), and CSV/JSON/HTML exports.
- **Upload Recovery Center:** 12-step diagnostic (`RUN_RECOVERY_DIAGNOSTIC`) verifying local file + streaming SHA-256 + channel + profile + remote YouTube Studio state (never matching by filename alone), bounded exponential backoff (`min(30 * 2^retry_count, 3600)`), duplicate-upload guard, and persisted actions (`retry`, `resume`, `verify_again`, `resolve_manual`, `cancel_recovery`).
- **Automated Reporting Engine:** 6 report types (`daily_upload`, `weekly_upload`, `monthly_upload`, `channel_activity`, `failed_uploads`, `recovery`) exported to CSV, JSON, and HTML with configurable output dir, scheduled `report_jobs`, and strictly zero fabricated analytics.
- **Multi-Channel Management Center:** 14-column live overview across unlimited channels, per-channel concurrency enforcement (`upload_concurrency`), default template isolation, and watch folder assignments.
- **Automatic Folder Monitoring:** Per-channel `FolderWatcherService` with temporary-file filtering, copy stabilization, open-lock checking, SHA-256 dedup, TXT/thumbnail matching, `WATCH -> IMPORT -> REVIEW -> QUEUE` default workflow, rename/delete/disconnect/permission handling, and UI controls.
- **System Notifications:** Non-blocking dispatcher with Windows WinRT Toast and macOS `osascript` native adapters, configurable toggles across all 10 notification event types, and history log.

### Phase 6 — Stress Testing, Security Hardening & Release Packaging
- Verified 16-step end-to-end Playwright + PySide6 + Rust Core workflow (`test_phase5_6_full_e2e.py`)
- Validated streaming SHA-256 memory stability across large files up to **10 GB** with bounded Rust Core RSS
- Verified 10-scenario network/browser/worker/core-kill recovery, database WAL recovery, isolated backup/restore, genuine `v8 -> v10` upgrade preservation, and 10 security controls (including Bearer/API-key log redaction, CAPTCHA body detection, SQLi immunity, and HTML XSS escaping)
- Packaged Windows x86_64 application bundle and self-contained silent install/upgrade/uninstall setup executable (`packaging/windows/`) + Apple Silicon macOS ARM64 build/signing/notarization scripts (`packaging/macos/`)

---

## Known Limitations & Signing Status

1. **Windows Packaging Signed Status:** Packaged Windows binaries and setup EXE (`YTBatchStudio-1.0.0-win64-setup-UNSIGNED.exe`) are **UNSIGNED** (`signtool.exe` / Authenticode `.pfx` certificate not present on build host). Sign via `packaging/windows/sign_windows.ps1` before public distribution.
2. **macOS Apple Silicon (ARM64) Build Status:** macOS packaging scripts (`packaging/macos/`) could **not** be executed or verified natively on this Windows x86_64 machine (`BLOCKED / NOT RUN`). Build, sign, notarize, and test natively on Apple Silicon hardware before macOS release.
3. **Live Real YouTube Upload Verification:** Automated verification uses the controlled local `MultiChannelMockStudioServer` fixture. Real live YouTube uploads remain behind the manual opt-in smoke procedure ([REAL_YOUTUBE_SMOKE_TEST.md](REAL_YOUTUBE_SMOKE_TEST.md), skipped by default).
4. **Local Background Execution Scope:** Local folder monitoring, scheduled publication dispatch ticks, and upload queues operate only while YT Batch Studio and the host computer remain running.
