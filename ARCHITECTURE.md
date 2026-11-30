# Architecture — YT Batch Studio (Phases 1–6, v1.0.0)

## 1. System Overview

YT Batch Studio uses a strict local-first multi-process architecture separated by a versioned JSON Lines IPC boundary:

```
┌────────────────────────────────────────────────────────────────────────────┐
│                   PySide6 Desktop UI (apps/desktop, v1.0.0)                │
│  14 Sidebar Pages · Dark QSS Theme · Non-Blocking QThreadPool Dispatch     │
│  • Dashboard · Channels Center (14-col Status Overview + Upload/Schedule/  │
│    Writing Settings + Per-Channel Concurrency + Login/Identity Verify)     │
│  • Video Library · 7-tab Description Studio · Publishing Calendar          │
│  • 7-step Bulk Scheduler · 8-section Publishing Queue · Templates & Rules  │
│  • Phase 4 Upload Queue (15 stages, Resource Monitor, Confirm)             │
│  • Upload History Center (22+ fields, Search/Filters, 7 Milestones, Export)│
│  • Upload Recovery Center (12-Step Diagnostic, Backoff, Duplicate Guard)   │
│  • Automated Folder Monitoring (Per-Channel Watchers, Policy & Events)     │
│  • Reports (Task, Schedule, Upload & Automated Scheduled Reports)          │
│  • Settings (Notifications, Reports Dir, DB Integrity/Backups, Version)    │
└───────────────────┬────────────────────────────────────┬───────────────────┘
                    │ JSON Lines over stdin/stdout       │ Async Workers
                    │ (CoreClient + EventListener)       │ (WorkerManager)
                    ▼                                    ▼
┌────────────────────────────────────────┐ ┌─────────────────────────────────┐
│     Rust Core Engine (core/rust/)      │ │  Python Workers (ytbs_workers)  │
│  • Authoritative SQLite + SQLx (WAL)   │ │  • FolderWatcherService         │
│  • Migrations 001–010 (47 tables)      │ │    (Temp filter, copy stability │
│  • Auto Pre-Migration VACUUM Backups   │ │     lock/rename/delete/perm)    │
│  • Streaming 256 KiB SHA-256 Hashing   │ │  • Template v2 & AI Providers   │
│  • Channels, Descriptions & Versions   │ │  • OS Keychain (keyring)        │
│  • Phase 3 Scheduler (11-state, DST,   │ │  • BrowserProfileManager +      │
│    Bulk Planner, Conflicts, 15s Tick)  │ │    BrowserManager + ResourceMgr │
│  • Phase 4 Upload Engine Core:         │ │  • YouTube Studio POM:          │
│    15 Stages, Verification Gate, Locks │ │    pages/ · components/ ·       │
│  • Phase 5 Operations (src/phase5/):   │ │    services/ (Upload, Verify,   │
│    RecoveryService, ReportingService,  │ │    Identity, UploadRecoverySvc) │
│    WatchService, NotificationService,  │ │  • ReportExporter (CSV/JSON/HTML│
│    BackupService & History Milestones  │ │    Zero Invented Analytics)     │
│                                        │ │  • NotificationService          │
│                                        │ │    (Win WinRT / macOS osascript)│
└────────────────────────────────────────┘ └─────────────────────────────────┘
```

---

## 2. Core Architectural Invariants

1. **Single State Authority:** Only Rust Core (`ytbs-core`) reads and writes SQLite. Python UI and Python Workers persist all state, queue locks, recovery actions, watch events, reports metadata, and notifications through typed JSON Lines IPC commands.
2. **Strict Browser Profile Isolation:** Every channel owns a unique persistent Chromium profile directory (`<AppData>/profiles/channel_<id>/`) enforced in SQLite (`UNIQUE`), Rust (`channel_service`), and Python (`BrowserProfileManager` + per-channel `asyncio.Lock`). Cookies/passwords are never copied or stored in SQLite/logs.
3. **Live Channel Identity Verification:** `ChannelIdentityVerifier` inspects live YouTube Studio channel identity (`UC...` ID, handle, name) before selecting any video file. Mismatches, sign-in walls, 2FA, and CAPTCHAs halt execution cleanly to `requires_attention`.
4. **Honest Progress & 7 Distinct History Milestones:** Upload progress never synthesizes fake percentages (`progress_indeterminate=true` when Studio exposes no `%`). Upload History distinguishes `file_uploaded`, `video_processing_completed`, `metadata_saved`, `visibility_configured`, `video_published`, `scheduled_publication_confirmed`, and `final_verification_completed`.
5. **Duplicate-Upload Prevention & 12-Step Recovery:** Startup recovery scans active/locked tasks cleanly. Both `upload_attempts` and `upload_logs` are inspected (`may_have_remote_upload`); blind retries without confirmed Video ID are rejected (`CONFLICT`), filename-only remote matches are rejected (`UploadRecoveryService`), and transient retries use bounded exponential backoff (`min(30 * 2^retry_count, 3600)` up to `max_retries`).
6. **Per-Channel Concurrency & Confirmation Safety:** Rust Core enforces per-channel `upload_concurrency` (default `1`) before queueing/starting uploads. Publishing defaults to `MANUAL_CONFIRMATION` unless explicit opt-in (`unattended_opt_in_at`) is saved.
7. **Non-Blocking Workers & Safe Subprocesses:** `FolderWatcherService`, `NotificationService` (dedicated daemon queue thread), and PyInstaller frozen bundle path resolution (`bootstrap.py`, `app.py`) keep the PySide6 UI responsive. Subprocess invocations pass arguments via environment variables or explicit argv lists without shell string interpolation.
8. **Streaming Memory Efficiency:** File hashing uses 256 KiB streaming reads in Rust Core (`core/rust/src/hashing/mod.rs`), maintaining flat memory footprints (< 50 MB Rust Core RSS) even for 10 GB video files.
9. **Local-Only Runtime:** Folder monitoring, scheduled publication checks, and uploads operate strictly while YT Batch Studio and the host computer are running.
