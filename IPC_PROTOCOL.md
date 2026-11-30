# IPC Protocol Specification — v1.0 (Phases 1–6)

YT Batch Studio communicates between the **Rust Core Engine** (`ytbs-core`) and Python clients over **UTF-8 JSON Lines (NDJSON)** on `stdin` / `stdout`. All Phase 2–6 additions are 100% backward-compatible with Phase 1.

- Schema: [shared/schemas/ipc_v1.schema.json](shared/schemas/ipc_v1.schema.json)
- Command & Event Catalog: [shared/contracts/ipc_commands.json](shared/contracts/ipc_commands.json)

---

## 1. Envelopes

- **Request:** `{"id":"req-001","version":"1.0","type":"<COMMAND>","payload":{...}}`
- **Success Response:** `{"kind":"response","id":"req-001","version":"1.0","status":"success","result":{...}}`
- **Error Response:** `{"kind":"response","id":"req-001","version":"1.0","status":"error","error":{"code":"...","message":"..."}}`
- **Async Event:** `{"kind":"event","version":"1.0","event":"<EVENT>","timestamp":"...","payload":{...}}`

---

## 2. Phase 1 Command Groups (Preserved Unchanged)

- **System & Settings:** `PING`, `GET_SYSTEM_INFO`, `GET_DASHBOARD_STATS`, `GET_SETTINGS`, `SET_SETTING`, `BACKUP_DATABASE`
- **Channels:** `LIST_CHANNELS`, `GET_CHANNEL`, `CREATE_CHANNEL`, `UPDATE_CHANNEL`, `DELETE_CHANNEL`, `REFRESH_CHANNEL_PROFILE_STATUS`, `CLEAR_CHANNEL_PROFILE`
- **Videos & Captions:** `LIST_VIDEOS` *(supports optional `channel_id`, `limit`, `offset` + `total_count`)*, `GET_VIDEO`, `IMPORT_VIDEOS`, `IMPORT_FOLDER`, `DELETE_VIDEO`, `VERIFY_VIDEO_FILES`, `LIST_CAPTIONS`, `MATCH_CAPTIONS`, `ASSIGN_CAPTION`
- **Legacy Descriptions:** `LIST_DESCRIPTION_TEMPLATES`, `CREATE_DESCRIPTION_TEMPLATE`, `UPDATE_DESCRIPTION_TEMPLATE`, `DELETE_DESCRIPTION_TEMPLATE`, `SAVE_DESCRIPTION_HISTORY`, `LIST_DESCRIPTION_HISTORY`
- **Upload Queue, Legacy Scheduler & Reports:** `LIST_TASKS`, `GET_TASK`, `CREATE_TASK`, `TRANSITION_TASK_STATE`, `UPDATE_TASK_PROGRESS`, `DELETE_TASK`, `LIST_TASK_LOGS`, `CREATE_UPLOAD_SESSION`, `COMPLETE_UPLOAD_SESSION`, `LIST_UPLOAD_SESSIONS`, `LIST_SCHEDULES`, `CREATE_SCHEDULE`, `UPDATE_SCHEDULE`, `DELETE_SCHEDULE`, `LIST_SCHEDULER_RULES`, `CREATE_SCHEDULER_RULE`, `DELETE_SCHEDULER_RULE`, `GET_REPORT_SUMMARY`, `RECORD_REPORT`, `LIST_REPORTS`

---

## 3. Phase 2 Additive Commands & Events

- **Template Manager v2:** `DUPLICATE_DESCRIPTION_TEMPLATE`, `LIST_TEMPLATE_VERSIONS`, `EXPORT_DESCRIPTION_TEMPLATES`, `IMPORT_DESCRIPTION_TEMPLATES` (`TEMPLATE_UPDATED`)
- **AI Providers, Models & Usage:** `LIST_AI_PROVIDERS`, `GET_AI_PROVIDER`, `CREATE_AI_PROVIDER`, `UPDATE_AI_PROVIDER`, `DELETE_AI_PROVIDER`, `UPDATE_AI_PROVIDER_TEST_STATUS`, `UPSERT_AI_MODELS`, `LIST_AI_MODELS`, `RECORD_AI_USAGE`, `LIST_AI_USAGE_LOGS` (`AI_PROVIDER_UPDATED`)
- **Prompt Studio:** `LIST_PROMPT_PRESETS`, `GET_PROMPT_PRESET`, `CREATE_PROMPT_PRESET`, `UPDATE_PROMPT_PRESET`, `DUPLICATE_PROMPT_PRESET`, `DELETE_PROMPT_PRESET`, `LIST_PROMPT_PRESET_VERSIONS` (`PROMPT_PRESET_UPDATED`)
- **Channel Writing Profiles:** `GET_CHANNEL_WRITING_PROFILE`, `LIST_CHANNEL_WRITING_PROFILES`, `UPSERT_CHANNEL_WRITING_PROFILE` (`CHANNEL_UPDATED`)
- **Per-Channel Descriptions, Approval & Version History:** `LIST_VIDEO_DESCRIPTIONS`, `GET_VIDEO_DESCRIPTION`, `SET_DESCRIPTION_STATUS`, `SAVE_DESCRIPTION_VERSION`, `APPROVE_DESCRIPTION`, `BATCH_APPROVE_DESCRIPTIONS`, `REJECT_DESCRIPTION_DRAFT`, `LIST_DESCRIPTION_VERSIONS`, `RESTORE_DESCRIPTION_VERSION` (`DESCRIPTION_STATUS_CHANGED`, `DESCRIPTION_VERSION_SAVED`, `DESCRIPTION_APPROVED`)
- **Batch Generation & Recovery:** `CREATE_DESCRIPTION_JOB`, `LIST_DESCRIPTION_JOBS`, `GET_DESCRIPTION_JOB`, `UPDATE_DESCRIPTION_JOB_STATUS`, `UPDATE_DESCRIPTION_JOB_ITEM`, `RETRY_FAILED_JOB_ITEMS`, `RECOVER_INTERRUPTED_JOBS` (`BATCH_JOB_CREATED`, `BATCH_JOB_PROGRESS`, `BATCH_JOB_UPDATED`, `BATCH_JOB_COMPLETED`, `BATCH_JOB_INTERRUPTED`)

---

## 4. Phase 3 Additive Commands & Events (Advanced Scheduler & Publishing Planner)

- **Channel Scheduling Profiles:** `GET_CHANNEL_SCHEDULE_PROFILE`, `LIST_CHANNEL_SCHEDULE_PROFILES`, `UPSERT_CHANNEL_SCHEDULE_PROFILE`
  - Event: `CHANNEL_SCHEDULE_PROFILE_UPDATED`
- **Publishing Calendar & Scheduled Publications:** `GET_CALENDAR_EVENTS`, `GET_PUBLISHING_QUEUE`, `CREATE_SCHEDULED_PUBLICATION`, `UPDATE_SCHEDULED_PUBLICATION`, `MOVE_SCHEDULED_PUBLICATION`, `DELETE_SCHEDULED_PUBLICATION`, `DUPLICATE_SCHEDULED_PUBLICATION`, `PAUSE_SCHEDULED_PUBLICATION`, `RESUME_SCHEDULED_PUBLICATION`, `CANCEL_SCHEDULED_PUBLICATION`, `BULK_RESCHEDULE_PUBLICATIONS`
  - Events: `SCHEDULE_CREATED`, `SCHEDULE_UPDATED`, `SCHEDULE_DELETED`, `SCHEDULE_STATUS_CHANGED`
- **Bulk Scheduling Engine:** `PREVIEW_BULK_SCHEDULE`, `CONFIRM_BULK_SCHEDULE`, `LIST_PUBLISHING_PLANS`
  - Event: `BULK_SCHEDULE_CONFIRMED`
- **Validation & Conflict Detection / Auto-Resolve:** `VALIDATE_SCHEDULED_PUBLICATION`, `DETECT_SCHEDULE_CONFLICTS`, `RESOLVE_SCHEDULE_CONFLICTS`
  - Events: `SCHEDULE_CONFLICT_DETECTED`, `SCHEDULE_CONFLICT_RESOLVED`, `SCHEDULE_VALIDATION_UPDATED`
- **Recurring Rules:** `LIST_RECURRING_RULES`, `CREATE_RECURRING_RULE`, `UPDATE_RECURRING_RULE`, `DELETE_RECURRING_RULE`, `GENERATE_FUTURE_RULE_TASKS`
  - Event: `RECURRING_RULE_UPDATED`
- **Schedule Templates:** `LIST_SCHEDULE_TEMPLATES`, `CREATE_SCHEDULE_TEMPLATE`, `UPDATE_SCHEDULE_TEMPLATE`, `DUPLICATE_SCHEDULE_TEMPLATE`, `DELETE_SCHEDULE_TEMPLATE`
  - Event: `SCHEDULE_TEMPLATE_UPDATED`
- **Local Scheduler & Schedule Reporting:** `RUN_LOCAL_SCHEDULER_TICK`, `GET_LOCAL_SCHEDULER_STATUS`, `GET_SCHEDULE_REPORT_SUMMARY`, `LIST_SCHEDULE_EXECUTION_LOGS`
  - Events: `SCHEDULE_TASK_DUE`, `SCHEDULE_EXECUTION_PENDING`, `SCHEDULE_REQUIRES_ATTENTION`

---

## 5. Phase 4 Additive Commands & Events (YouTube Upload Automation Engine)

- **Browser Profiles & Channel Upload Settings:** `GET_BROWSER_PROFILE_INFO`, `LIST_BROWSER_PROFILES`, `ASSIGN_BROWSER_PROFILE`, `UPDATE_BROWSER_PROFILE_AUTH`, `GET_CHANNEL_UPLOAD_SETTINGS`, `UPSERT_CHANNEL_UPLOAD_SETTINGS`
  - Events: `CHANNEL_VERIFIED`, `AUTHENTICATION_REQUIRED`
- **Thumbnails:** `ASSIGN_THUMBNAIL`, `LIST_THUMBNAILS`, `GET_VIDEO_THUMBNAIL`, `MATCH_THUMBNAILS`
- **Upload Orchestration, Locking, Recovery & Confirmation:** `CREATE_UPLOAD_TASK_V4`, `GET_UPLOAD_STATUS`, `GET_UPLOAD_QUEUE`, `START_UPLOAD_TASK`, `UPDATE_UPLOAD_STAGE`, `PAUSE_UPLOAD_TASK`, `RESUME_UPLOAD_TASK`, `CANCEL_UPLOAD_TASK`, `RELEASE_UPLOAD_LOCK`, `RECOVER_INTERRUPTED_UPLOAD`, `RETRY_UPLOAD_TASK`, `RESOLVE_UPLOAD_ATTENTION_ITEM`, `CONFIRM_UPLOAD_PUBLICATION`
  - Events: `UPLOAD_TASK_CREATED`, `UPLOAD_STARTED`, `BROWSER_STARTED`, `UPLOAD_PROGRESS`, `METADATA_SAVED`, `THUMBNAIL_SAVED`, `VISIBILITY_CONFIGURED`, `UPLOAD_COMPLETED`, `UPLOAD_FAILED`, `UPLOAD_REQUIRES_ATTENTION`, `BROWSER_CRASHED`, `UPLOAD_RECOVERY_STARTED`, `UPLOAD_RECOVERY_COMPLETED`
- **Verification, Artifacts, Phase 3 Bridge, History & Reports:** `RECORD_UPLOAD_VERIFICATION`, `LIST_UPLOAD_VERIFICATIONS`, `RECORD_UPLOAD_ARTIFACT`, `LIST_UPLOAD_ARTIFACTS`, `DISPATCH_DUE_SCHEDULED_PUBLICATIONS`, `GET_UPLOAD_HISTORY`, `GET_UPLOAD_REPORT_SUMMARY`
  - Events: `UPLOAD_VERIFICATION_STARTED`, `UPLOAD_VERIFIED`

---

## 6. Phase 5 & Phase 6 Additive Commands & Events (Reporting, Recovery, Folder Monitoring, Notifications & Integrity)

- **Upload History Enhancements:**
  - `GET_UPLOAD_HISTORY` supports text `search` (title / filename / YouTube Video ID), `channel_id`, `upload_stage`, `verification_status`, `visibility`, `start_date_utc`, `end_date_utc`, `include_simulated`.
  - `GET_UPLOAD_STATUS` includes full `sessions`, `recovery_events`, `upload_duration_seconds`, and 7 distinct `lifecycle_milestones`.
- **Upload Recovery Center:** `LIST_RECOVERY_TASKS` *(supports `category`: `interrupted`, `failed`, `uncertain_remote`, `recoverable`, `requires_manual_attention`, `recovered`)*, `RUN_RECOVERY_DIAGNOSTIC` *(supports optional Playwright `remote_check` payload)*, `EXECUTE_RECOVERY_ACTION` *(`retry`, `resume`, `verify_again`, `resolve_manual`, `cancel_recovery`)*, `LIST_RECOVERY_EVENTS`.
  - Events: `UPLOAD_RECOVERY_STARTED`, `UPLOAD_REQUIRES_ATTENTION`, `UPLOAD_RECOVERY_COMPLETED`
- **Automated Reporting Engine:** `GENERATE_REPORT_DATA` *(`daily_upload`, `weekly_upload`, `monthly_upload`, `channel_activity`, `failed_uploads`, `recovery`)*, `LIST_REPORT_JOBS`, `CREATE_REPORT_JOB`, `UPDATE_REPORT_JOB`, `DELETE_REPORT_JOB`, `LIST_DUE_REPORT_JOBS`, `MARK_REPORT_JOB_EXECUTED`. `RECORD_REPORT` supports `channel_id`, `filters_json`, `job_id`, `row_count`.
  - Event: `REPORT_GENERATED`
- **Multi-Channel Management Center:** `GET_CHANNEL_MANAGEMENT_OVERVIEW` (aggregates per-channel auth status, profile status, scheduled/pending/completed/failed/attention counts, last upload timestamp, concurrency, watch folder count).
- **Automatic Folder Monitoring:** `LIST_WATCH_FOLDERS`, `CREATE_WATCH_FOLDER`, `UPDATE_WATCH_FOLDER`, `DELETE_WATCH_FOLDER`, `PAUSE_WATCH_FOLDER`, `RESUME_WATCH_FOLDER`, `PAUSE_ALL_WATCHERS`, `RESUME_ALL_WATCHERS`, `UPDATE_WATCH_FOLDER_STATUS`, `LIST_WATCH_EVENTS`, `RECORD_WATCH_EVENT`, `INGEST_WATCHED_FILE`.
  - Events: `WATCH_FOLDER_UPDATED`, `WATCH_EVENT_RECORDED`, `VIDEO_IMPORTED`, `WATCH_FILE_IMPORTED`
- **System Notifications:** `GET_NOTIFICATION_PREFERENCES`, `UPDATE_NOTIFICATION_PREFERENCES`, `RECORD_NOTIFICATION_EVENT`, `LIST_NOTIFICATION_HISTORY`.
  - Event: `NOTIFICATION_RECORDED`
- **Database Integrity & Recovery Verification:** `CHECK_DATABASE_INTEGRITY`, `LIST_BACKUPS`, `RESTORE_BACKUP_TO_TEMP`.

---

## 7. Quick Upload Workspace Additive Commands & Events

- **Folder Scanning & Channel Context:**
  - `SCAN_QUICK_UPLOAD_FOLDER` — Non-destructive batch folder scan grouping `.mp4`/`.mov`/`.mkv` with thumbnails (`.jpg`/`.jpeg`/`.png`/`.webp`), `.txt` descriptions, and `.srt` subtitles by case-insensitive normalized basename; performs copy-stability wait, streaming SHA-256 duplicate checks, SRT cue inspection, and ambiguity flagging without creating upload tasks or mutating files.
  - `GET_CHANNEL_QUICK_CONTEXT` — Loads channel metadata, isolated `browser_profile` status, `upload_settings`, `schedule_profile`, `writing_profile`, scoped `description_templates`, `tag_templates`, and `channel_playlists` (`not_made_for_kids` default audience for new channels).
- **Reusable Tag Templates:** `LIST_TAG_TEMPLATES`, `CREATE_TAG_TEMPLATE`, `UPDATE_TAG_TEMPLATE`, `DELETE_TAG_TEMPLATE`.
- **Synced & Created Channel Playlists:** `LIST_CHANNEL_PLAYLISTS`, `UPSERT_CHANNEL_PLAYLISTS` *(persists real playlists observed/created via Playwright in YouTube Studio)*.
- **Draft Workspace Persistence:** `LIST_QUICK_UPLOAD_DRAFTS`, `GET_QUICK_UPLOAD_DRAFT`, `SAVE_QUICK_UPLOAD_DRAFT`, `DELETE_QUICK_UPLOAD_DRAFT`.
- **Scheduling Preview & Idempotent Batch Launch:**
  - `PREVIEW_QUICK_BATCH_SCHEDULE` — Deterministic multi-day / same-day / specific-date slot calculation via Phase 3 timezone/DST engine, respecting `max_per_day`, `interval_minutes`, `[window_start, window_end]`, channel slot collisions, and preserved manual overrides.
  - `SUBMIT_QUICK_UPLOAD_BATCH` — Idempotent (`quick_batch_id`) batch commit creating/resolving Videos, Thumbnails, approved Description Versions, Phase 3 ScheduledPublications (`scheduled` visibility), and Phase 4 UploadTasks (including `subtitle_file_path`, `subtitle_language`, `subtitle_enabled`).
  - Event: `QUICK_UPLOAD_BATCH_SUBMITTED`
