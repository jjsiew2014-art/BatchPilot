-- YT Batch Studio - Migration 009: Phase 5 Reporting, Recovery, Multi-Channel, Folder Monitoring & Notifications
-- Additive, non-destructive migration preserving all Phase 1-4 user data and tables.
-- NEVER stores Google passwords, raw auth cookies, or session tokens.

PRAGMA foreign_keys = ON;

-- 1. Non-destructive extensions to existing Phase 1/4 tables
ALTER TABLE channel_upload_settings ADD COLUMN upload_concurrency INTEGER NOT NULL DEFAULT 1;

ALTER TABLE upload_tasks ADD COLUMN recovery_status TEXT NOT NULL DEFAULT 'none';
ALTER TABLE upload_tasks ADD COLUMN next_retry_at TEXT NULL;
ALTER TABLE upload_tasks ADD COLUMN last_recovery_decision TEXT NULL;

ALTER TABLE reports ADD COLUMN channel_id TEXT NULL;
ALTER TABLE reports ADD COLUMN filters_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE reports ADD COLUMN job_id TEXT NULL;
ALTER TABLE reports ADD COLUMN row_count INTEGER NOT NULL DEFAULT 0;

-- 2. watch_folders (per-channel automatic folder monitoring configuration)
CREATE TABLE IF NOT EXISTS watch_folders (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    folder_path TEXT NOT NULL UNIQUE,
    channel_id TEXT NOT NULL,
    is_enabled INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1)),
    is_paused INTEGER NOT NULL DEFAULT 0 CHECK (is_paused IN (0, 1)),
    recursive INTEGER NOT NULL DEFAULT 0 CHECK (recursive IN (0, 1)),
    video_extensions_json TEXT NOT NULL DEFAULT '["mp4","mov","mkv","avi","webm"]',
    thumbnail_extensions_json TEXT NOT NULL DEFAULT '["jpg","jpeg","png","webp"]',
    auto_match_txt INTEGER NOT NULL DEFAULT 1 CHECK (auto_match_txt IN (0, 1)),
    auto_match_thumbnail INTEGER NOT NULL DEFAULT 1 CHECK (auto_match_thumbnail IN (0, 1)),
    stability_seconds REAL NOT NULL DEFAULT 2.0 CHECK (stability_seconds >= 0.2),
    automation_policy TEXT NOT NULL DEFAULT 'watch_import_review' CHECK (
        automation_policy IN ('watch_import_review', 'auto_queue')
    ),
    default_visibility TEXT NOT NULL DEFAULT 'private' CHECK (
        default_visibility IN ('public', 'unlisted', 'private', 'scheduled')
    ),
    status TEXT NOT NULL DEFAULT 'watching' CHECK (
        status IN ('watching', 'paused', 'disabled', 'disconnected', 'permission_error', 'error')
    ),
    last_error TEXT NULL,
    last_scan_at TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE
);

-- 3. watched_file_events (audit trail of detected, stabilized, skipped, matched, deleted, or errored watched files)
CREATE TABLE IF NOT EXISTS watched_file_events (
    id TEXT PRIMARY KEY,
    watch_folder_id TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    file_path TEXT NOT NULL,
    filename TEXT NOT NULL,
    file_size INTEGER NOT NULL DEFAULT 0,
    sha256 TEXT NULL,
    event_type TEXT NOT NULL CHECK (
        event_type IN ('detected', 'imported', 'duplicate_skipped', 'review_required', 'queued', 'deleted', 'renamed', 'error')
    ),
    video_id TEXT NULL,
    task_id TEXT NULL,
    status TEXT NOT NULL DEFAULT 'ok',
    message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (watch_folder_id) REFERENCES watch_folders(id) ON DELETE CASCADE,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE,
    FOREIGN KEY (video_id) REFERENCES videos(id) ON DELETE SET NULL,
    FOREIGN KEY (task_id) REFERENCES upload_tasks(id) ON DELETE SET NULL
);

-- 4. recovery_events (persisted diagnostic & recovery decisions for interrupted/failed uploads)
CREATE TABLE IF NOT EXISTS recovery_events (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    session_id TEXT NULL,
    action TEXT NOT NULL CHECK (
        action IN (
            'startup_scan',
            'diagnose',
            'retry',
            'resume',
            'verify_again',
            'resolve_manual',
            'cancel_recovery'
        )
    ),
    previous_stage TEXT NOT NULL DEFAULT '',
    new_stage TEXT NOT NULL DEFAULT '',
    recommendation TEXT NOT NULL DEFAULT '',
    file_exists INTEGER NOT NULL DEFAULT 0 CHECK (file_exists IN (0, 1)),
    sha256_verified INTEGER NOT NULL DEFAULT 0 CHECK (sha256_verified IN (0, 1)),
    channel_verified INTEGER NOT NULL DEFAULT 0 CHECK (channel_verified IN (0, 1)),
    profile_verified INTEGER NOT NULL DEFAULT 0 CHECK (profile_verified IN (0, 1)),
    remote_video_id TEXT NULL,
    decision_reason TEXT NOT NULL DEFAULT '',
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY (task_id) REFERENCES upload_tasks(id) ON DELETE CASCADE,
    FOREIGN KEY (session_id) REFERENCES upload_sessions(id) ON DELETE SET NULL
);

-- 5. report_jobs (scheduled automatic report definitions)
CREATE TABLE IF NOT EXISTS report_jobs (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    report_type TEXT NOT NULL CHECK (
        report_type IN (
            'daily_upload',
            'weekly_upload',
            'monthly_upload',
            'channel_activity',
            'failed_uploads',
            'recovery'
        )
    ),
    format TEXT NOT NULL CHECK (format IN ('csv', 'json', 'html')),
    schedule_cadence TEXT NOT NULL DEFAULT 'manual' CHECK (
        schedule_cadence IN ('manual', 'daily', 'weekly', 'monthly')
    ),
    channel_id TEXT NULL,
    output_dir TEXT NOT NULL DEFAULT '',
    filters_json TEXT NOT NULL DEFAULT '{}',
    is_enabled INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1)),
    last_run_at TEXT NULL,
    next_run_at TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE SET NULL
);

-- 6. notification_preferences (singleton user preferences for native desktop notifications)
CREATE TABLE IF NOT EXISTS notification_preferences (
    id TEXT PRIMARY KEY DEFAULT 'default',
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    desktop_enabled INTEGER NOT NULL DEFAULT 1 CHECK (desktop_enabled IN (0, 1)),
    sound_enabled INTEGER NOT NULL DEFAULT 1 CHECK (sound_enabled IN (0, 1)),
    new_video_imported INTEGER NOT NULL DEFAULT 1 CHECK (new_video_imported IN (0, 1)),
    description_matched INTEGER NOT NULL DEFAULT 1 CHECK (description_matched IN (0, 1)),
    upload_started INTEGER NOT NULL DEFAULT 1 CHECK (upload_started IN (0, 1)),
    upload_completed INTEGER NOT NULL DEFAULT 1 CHECK (upload_completed IN (0, 1)),
    video_published INTEGER NOT NULL DEFAULT 1 CHECK (video_published IN (0, 1)),
    upload_failed INTEGER NOT NULL DEFAULT 1 CHECK (upload_failed IN (0, 1)),
    authentication_required INTEGER NOT NULL DEFAULT 1 CHECK (authentication_required IN (0, 1)),
    manual_attention_required INTEGER NOT NULL DEFAULT 1 CHECK (manual_attention_required IN (0, 1)),
    recovery_completed INTEGER NOT NULL DEFAULT 1 CHECK (recovery_completed IN (0, 1)),
    report_generated INTEGER NOT NULL DEFAULT 1 CHECK (report_generated IN (0, 1)),
    updated_at TEXT NOT NULL
);

-- 7. notification_history (audit trail of delivered/suppressed notification events)
CREATE TABLE IF NOT EXISTS notification_history (
    id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'info' CHECK (severity IN ('info', 'success', 'warning', 'error')),
    delivered INTEGER NOT NULL DEFAULT 0 CHECK (delivered IN (0, 1)),
    channel_id TEXT NULL,
    task_id TEXT NULL,
    created_at TEXT NOT NULL
);

-- 8. application_backups (metadata for VACUUM INTO database backups & integrity verification)
CREATE TABLE IF NOT EXISTS application_backups (
    id TEXT PRIMARY KEY,
    label TEXT NOT NULL DEFAULT '',
    file_path TEXT NOT NULL,
    file_size INTEGER NOT NULL DEFAULT 0,
    sha256 TEXT NOT NULL DEFAULT '',
    schema_version INTEGER NOT NULL DEFAULT 0,
    integrity_ok INTEGER NOT NULL DEFAULT 1 CHECK (integrity_ok IN (0, 1)),
    created_at TEXT NOT NULL
);
