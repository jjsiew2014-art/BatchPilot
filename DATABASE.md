# Database Design — YT Batch Studio (Migrations 001–012)

> Canonical detailed schema reference: [docs/DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md)

## 1. Engine, Migrations & Safety Backups

- **Engine:** SQLite 3 managed exclusively by Rust Core via `sqlx` (`core/rust/src/database/mod.rs`).
- **Database Path:** `<AppData>/database/yt_batch_studio.db`
- **Pragmas:** `PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = WAL`, `PRAGMA synchronous = NORMAL`, `busy_timeout = 5000ms`.
- **Identifiers & Timestamps:** UUID v4 strings (`TEXT PRIMARY KEY`) and UTC RFC 3339 / ISO-8601 strings (`TEXT`).
- **Incremental Additive Migrations (50 tables total across `001`–`012`):**
  - `001_initial.sql` & `002_indexes.sql` — 15 Phase 1 foundation tables (`schema_migrations`, `channels`, `browser_profiles`, `videos`, `captions`, `description_templates`, `description_history`, `batches`, `upload_tasks`, `upload_sessions`, `upload_logs`, `schedules`, `scheduler_rules`, `reports`, `settings`) + indexes
  - `003_phase2_ai_and_descriptions.sql` & `004_phase2_indexes.sql` — 11 Phase 2 AI & Description Studio tables + indexes
  - `005_phase3_scheduler.sql` & `006_phase3_indexes.sql` — 9 Phase 3 Advanced Scheduler tables + partial unique duplicate guard + indexes
  - `007_phase4_upload_engine.sql` & `008_phase4_indexes.sql` — Non-destructive extensions to `browser_profiles`, `upload_tasks`, `upload_sessions` + 5 Phase 4 tables (`channel_upload_settings`, `thumbnail_assets`, `upload_attempts`, `upload_verifications`, `upload_artifacts`) + `uq_upload_tasks_scheduled_pub` idempotency index
  - `009_phase5_automation_and_ops.sql` & `010_phase5_indexes.sql` — Non-destructive extensions to `channel_upload_settings`, `upload_tasks`, `reports` + 7 Phase 5 tables (`watch_folders`, `watched_file_events`, `recovery_events`, `report_jobs`, `notification_preferences`, `notification_history`, `application_backups`) + indexes
  - `011_quick_upload_workspace.sql` & `012_quick_upload_indexes.sql` — Non-destructive extensions to `upload_tasks` (`subtitle_file_path`, `subtitle_language`, `subtitle_enabled`, `subtitle_verified`, `quick_batch_id`) + 3 Quick Upload tables (`tag_templates`, `channel_playlists`, `quick_upload_drafts`) + idempotency & lookup indexes; new channels default `channel_upload_settings.default_audience` to `'not_made_for_kids'`.
- **Pre-Migration Safety Backup:** Before applying new migrations to an existing database, Rust Core automatically snapshots a `VACUUM INTO` backup (`pre_migration_v<N>`) inside `<AppData>/backups/`.
- **Startup Recovery:** On every startup:
  - `recover_interrupted_jobs_on_startup()` recovers Phase 2 `running` batch jobs to `interrupted`.
  - `recover_interrupted_schedules_on_startup()` recovers Phase 3 `executing`/locked publications to `requires_attention`.
  - `recover_interrupted_uploads_on_startup()` clears stale locks, marks active/locked `upload_tasks` as `requires_attention` (`recovery_status = 'interrupted'`), and records `startup_scan` entries in `recovery_events`.
- **Integrity & Isolated Restore:** `CHECK_DATABASE_INTEGRITY` runs `PRAGMA integrity_check` and `PRAGMA foreign_key_check`. `Database::restore_backup_to()` verifies source backup SQLite integrity before writing the target path and never overwrites the active database.

See [docs/DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md) for the complete table-by-table column and constraint reference.
