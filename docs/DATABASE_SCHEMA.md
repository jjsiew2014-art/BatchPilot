# Database Schema — YT Batch Studio (Migrations 001–012)

## 1. Engine, Migrations & Safety Backups

- **Engine:** SQLite 3 managed exclusively by Rust Core via `sqlx` (`core/rust/src/database/mod.rs`).
- **Database Path:** `<AppData>/database/yt_batch_studio.db`
- **Pragmas:** `PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = WAL`, `PRAGMA synchronous = NORMAL`, `busy_timeout = 5000ms`.
- **Identifiers & Timestamps:** UUID v4 strings (`TEXT PRIMARY KEY`) and UTC RFC 3339 / ISO-8601 strings (`TEXT`).
- **Incremental Additive Migrations (50 tables total across `001`–`012`):**
  - `001_initial.sql` & `002_indexes.sql` — 15 Phase 1 foundation tables (including `schema_migrations`) + indexes
  - `003_phase2_ai_and_descriptions.sql` & `004_phase2_indexes.sql` — 11 Phase 2 AI & Description Studio tables + indexes
  - `005_phase3_scheduler.sql` & `006_phase3_indexes.sql` — 9 Phase 3 Advanced Scheduler tables + partial unique duplicate guard + indexes
  - `007_phase4_upload_engine.sql` & `008_phase4_indexes.sql` — Non-destructive `ALTER TABLE` extensions to `browser_profiles`, `upload_tasks`, `upload_sessions` + 5 Phase 4 tables (`channel_upload_settings`, `thumbnail_assets`, `upload_attempts`, `upload_verifications`, `upload_artifacts`) + `uq_upload_tasks_scheduled_pub` idempotency index
  - `009_phase5_automation_and_ops.sql` & `010_phase5_indexes.sql` — Non-destructive extensions to `channel_upload_settings` (`upload_concurrency`), `upload_tasks` (`recovery_status`, `next_retry_at`, `last_recovery_decision`), and `reports` (`channel_id`, `filters_json`, `job_id`, `row_count`) + 7 Phase 5 operational tables (`watch_folders`, `watched_file_events`, `recovery_events`, `report_jobs`, `notification_preferences`, `notification_history`, `application_backups`) + performance indexes
  - `011_quick_upload_workspace.sql` & `012_quick_upload_indexes.sql` — Non-destructive `ALTER TABLE` extensions to `upload_tasks` (`subtitle_file_path`, `subtitle_language`, `subtitle_enabled`, `subtitle_verified`, `quick_batch_id`) + 3 Quick Upload tables (`tag_templates`, `channel_playlists`, `quick_upload_drafts`) + indexes (`idx_upload_tasks_quick_batch`, `idx_tag_templates_channel`, `idx_channel_playlists_channel`, `idx_quick_upload_drafts_updated`). New channel profiles default `channel_upload_settings.default_audience` to `'not_made_for_kids'`.
- **Pre-Migration Safety Backup:** Before applying new migrations to an existing database, Rust Core automatically snapshots a `VACUUM INTO` backup (`pre_migration_v<N>`) inside `<AppData>/backups/`.
- **Startup Recovery:** On every startup:
  - `recover_interrupted_jobs_on_startup()` recovers Phase 2 `running` batch jobs to `interrupted`.
  - `recover_interrupted_schedules_on_startup()` recovers Phase 3 `executing`/locked publications to `requires_attention`.
  - `recover_interrupted_uploads_on_startup()` clears stale locks, marks active/locked `upload_tasks` as `requires_attention` (`recovery_status = 'interrupted'`), and persists `startup_scan` rows in `recovery_events`.
- **Integrity & Isolated Restore:** `CHECK_DATABASE_INTEGRITY` runs `PRAGMA integrity_check` and `PRAGMA foreign_key_check`. `Database::restore_backup_to()` verifies source backup integrity **before** creating/writing the isolated target path and rejects corrupt SQLite files without modifying the live DB.

---

## 2. Phase 1 Foundation Tables (`001_initial.sql`, 15 tables)

1. `schema_migrations` — Applied migration version history (`1`–`10`)
2. `channels` — Unlimited YouTube channel profiles (`default_template_id` added later)
3. `browser_profiles` — 1:1 isolated local browser profile paths (never stores cookies/passwords)
4. `videos` — Channel-independent media library (streaming SHA-256, metadata, `is_missing`)
5. `captions` — Matched, missing, empty, invalid, orphan, and manually assigned `.txt` captions
6. `description_templates` — Extended in Migration `003` with `category`, `description`, `current_version`
7. `description_history` — Legacy Phase 1 history (preserved intact)
8. `batches` — Video import batches
9. `upload_tasks` — Per-(video, channel) upload queue with `UNIQUE(video_id, channel_id, reupload_nonce)`
10. `upload_sessions` — Adapter execution sessions
11. `upload_logs` — State transition audit trail
12. `schedules` & 13. `scheduler_rules` — Legacy Phase 1 scheduling tables (preserved intact)
14. `reports` — Exported report registry (extended in Migration `009`)
15. `settings` — Non-secret JSON settings (secret keys rejected by Rust Core)

---

## 3. Phase 2 AI & Description Studio Tables (`003_phase2_ai_and_descriptions.sql`, 11 tables)

| # | Table | Purpose | Key Constraints |
| :-: | :--- | :--- | :--- |
| 16 | `description_template_versions` | Immutable template version snapshots | `UNIQUE(template_id, version_number)`, FK CASCADE |
| 17 | `ai_providers` | Non-secret AI provider configs (`mock`, `ollama`, `lm_studio`, `openai_compatible`) | Stores `credential_ref` ONLY; `provider_type` CHECK |
| 18 | `ai_models` | Discovered/cached models per provider | `UNIQUE(provider_id, model_id)`, FK CASCADE |
| 19 | `ai_prompt_presets` | Reusable & channel-assigned system/user prompt presets | `name` UNIQUE, optional `channel_id` FK |
| 20 | `ai_prompt_preset_versions` | Immutable prompt version history | `UNIQUE(preset_id, version_number)`, FK CASCADE |
| 21 | `channel_writing_profiles` | Per-channel writing style, language, hashtag rules, fixed intro, user copyright notice, defaults | `channel_id` UNIQUE FK CASCADE |
| 22 | `video_descriptions` | Per-`(video_id, channel_id)` description aggregate & status machine | `UNIQUE(video_id, channel_id)`, status CHECK |
| 23 | `description_versions` | Immutable version history (`v1`, `v2`, ...) with generation metrics | `UNIQUE(description_id, version_number)`, `source_type` CHECK |
| 24 | `description_jobs` | Persistent batch generation jobs with concurrency & counters | status CHECK |
| 25 | `description_job_items` | Per-(video, channel) batch items with attempts & error details | `UNIQUE(job_id, video_id, channel_id)`, FK CASCADE |
| 26 | `ai_usage_logs` | Non-secret telemetry (provider, model, duration, tokens, finish reason, error code) | Zero secrets |

---

## 4. Phase 3 Advanced Scheduler & Publishing Planner Tables (`005_phase3_scheduler.sql`, 9 tables)

| # | Table | Purpose | Key Constraints |
| :-: | :--- | :--- | :--- |
| 27 | `channel_schedule_profiles` | Per-channel IANA timezone, allowed weekdays, preferred times, daily/weekly limits, min interval, blackout/priority dates, DST policies, validation policies | `channel_id` UNIQUE FK CASCADE |
| 28 | `publishing_plans` | Bulk scheduling plan metadata & summary counts (`sequential`, `round_robin`, `custom_rules`) | Strategy & status CHECK |
| 29 | `schedule_rules` | Bounded recurring publishing rules (`daily`, `weekly`, `weekdays`, `weekends`, `monthly_first_day`, `custom_weekdays`) | FK `channel_id` CASCADE |
| 30 | `schedule_rule_exceptions` | Per-rule date exclusions & overrides | `UNIQUE(rule_id, exception_date)`, FK CASCADE |
| 31 | `schedule_templates` | Reusable schedule configuration JSON templates | `name` UNIQUE |
| 32 | `scheduled_publications` | Core scheduled publication entities (UTC + IANA + `intended_local_datetime`, DST note, 11-state lifecycle, locks) | Partial unique index `uq_sched_pub_active_video_channel` |
| 33 | `schedule_conflicts` | Persisted conflict diagnostics & resolution hints | FK `publication_id` CASCADE |
| 34 | `schedule_validation_results` | Repeatable pre-publishing check results (`VIDEO`, `CAPTION`, `DESCRIPTION`, `CHANNEL`, `SCHEDULE`) | FK `publication_id` CASCADE |
| 35 | `schedule_execution_logs` | Immutable scheduling lifecycle & local tick audit log | FK `publication_id` CASCADE |

---

## 5. Phase 4 YouTube Upload Automation Tables (`007_phase4_upload_engine.sql`, 5 tables)

Non-destructively extends `browser_profiles`, `upload_tasks`, and `upload_sessions`, plus adds:

| # | Table | Purpose | Key Constraints |
| :-: | :--- | :--- | :--- |
| 36 | `channel_upload_settings` | Per-channel default visibility, audience, tags, playlist, thumbnail policy, confirmation mode, unattended opt-in timestamp, expected YouTube Channel ID/handle, `upload_concurrency` | `channel_id` UNIQUE FK CASCADE |
| 37 | `thumbnail_assets` | Validated custom thumbnails (SHA-256, MIME, dimensions, size <= 2 MiB, validity status) | FK `video_id` CASCADE |
| 38 | `upload_attempts` | Per-attempt stage & outcome trail | FK `task_id` CASCADE |
| 39 | `upload_verifications` | 5-axis observable YouTube Studio verification evidence (`file_upload`, `video_record`, `metadata`, `thumbnail`, `visibility`, `schedule`, observed Video ID/URL, limitations) | FK `task_id` CASCADE |
| 40 | `upload_artifacts` | Diagnostic screenshots & selector snapshots (never taken on Google login/challenge pages) | FK `task_id` CASCADE |

---

## 6. Phase 5 Reporting, Recovery, Folder Monitoring & Ops Tables (`009_phase5_automation_and_ops.sql`, 7 tables)

| # | Table | Purpose | Key Constraints |
| :-: | :--- | :--- | :--- |
| 41 | `watch_folders` | Per-channel monitored folder paths, allowed video/thumbnail extensions, `stability_seconds`, `automation_policy` (`watch_import_review \| auto_queue`), pause/status state | `folder_path` UNIQUE, FK `channel_id` CASCADE |
| 42 | `watched_file_events` | Audit trail of watched file events (`detected`, `imported`, `duplicate_skipped`, `review_required`, `queued`, `deleted`, `renamed`, `error`) | FKs `watch_folder_id`, `channel_id` CASCADE |
| 43 | `recovery_events` | Persisted 12-step diagnostic & operator recovery decisions (`startup_scan`, `diagnose`, `retry`, `resume`, `verify_again`, `resolve_manual`, `cancel_recovery`) | FK `task_id` CASCADE |
| 44 | `report_jobs` | Scheduled automated reporting jobs (`daily_upload`, `weekly_upload`, `monthly_upload`, `channel_activity`, `failed_uploads`, `recovery`) across `csv`/`json`/`html` | Cadence & format CHECK |
| 45 | `notification_preferences` | Singleton (`id='default'`) preferences for master, desktop, sound, and all 10 notification event toggles | CHECK (`0 \| 1`) flags |
| 46 | `notification_history` | Persistent log of emitted notification events and delivery status | `severity` CHECK |
| 47 | `application_backups` | Registry of `VACUUM INTO` backups (label, path, byte size, SHA-256, schema version, integrity status) | Timestamped audit trail |

---

## 7. Quick Upload Workspace Tables (`011_quick_upload_workspace.sql`, 3 tables)

Non-destructively extends `upload_tasks` with `subtitle_file_path`, `subtitle_language`, `subtitle_enabled`, `subtitle_verified`, and `quick_batch_id`, plus adds:

| # | Table | Purpose | Key Constraints |
| :-: | :--- | :--- | :--- |
| 48 | `tag_templates` | Reusable tag sets (optional `channel_id` scope) | `name` UNIQUE, FK `channel_id` SET NULL |
| 49 | `channel_playlists` | Playlists synced from or created inside YouTube Studio per channel | `UNIQUE(channel_id, title)`, `source` CHECK (`studio_synced \| studio_created`), FK `channel_id` CASCADE |
| 50 | `quick_upload_drafts` | Saved Quick Upload configurations, overrides, and item lists restorable across restarts | `status` CHECK (`draft \| submitted \| archived`), FK `channel_id` SET NULL |
