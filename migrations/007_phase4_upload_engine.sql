-- YT Batch Studio - Migration 007: Phase 4 YouTube Upload Automation Engine
-- Non-destructively extends Phase 1 browser_profiles, upload_tasks, and upload_sessions,
-- and adds channel_upload_settings, thumbnail_assets, upload_attempts, upload_verifications, and upload_artifacts.
-- NEVER stores Google passwords, raw auth cookies, or session tokens.

PRAGMA foreign_keys = ON;

-- 1. Extend browser_profiles with Phase 4 7-state auth tracking & channel identity verification
ALTER TABLE browser_profiles ADD COLUMN auth_status TEXT NOT NULL DEFAULT 'not_configured';
ALTER TABLE browser_profiles ADD COLUMN expected_youtube_channel_id TEXT NULL;
ALTER TABLE browser_profiles ADD COLUMN verified_channel_id TEXT NULL;
ALTER TABLE browser_profiles ADD COLUMN verified_channel_name TEXT NULL;
ALTER TABLE browser_profiles ADD COLUMN verified_channel_handle TEXT NULL;
ALTER TABLE browser_profiles ADD COLUMN verified_at TEXT NULL;
ALTER TABLE browser_profiles ADD COLUMN auth_message TEXT NOT NULL DEFAULT '';
ALTER TABLE browser_profiles ADD COLUMN storage_bytes INTEGER NOT NULL DEFAULT 0;
ALTER TABLE browser_profiles ADD COLUMN browser_version TEXT NULL;
ALTER TABLE browser_profiles ADD COLUMN playwright_version TEXT NULL;

-- Backfill auth_status from existing status
UPDATE browser_profiles SET auth_status = status WHERE auth_status = 'not_configured';

-- 2. Extend upload_tasks with Phase 4 linkage, 15-stage lifecycle, verification, YouTube ID/URL, and locking
ALTER TABLE upload_tasks ADD COLUMN scheduled_publication_id TEXT NULL;
ALTER TABLE upload_tasks ADD COLUMN description_version_id TEXT NULL;
ALTER TABLE upload_tasks ADD COLUMN browser_profile_id TEXT NULL;
ALTER TABLE upload_tasks ADD COLUMN thumbnail_asset_id TEXT NULL;
ALTER TABLE upload_tasks ADD COLUMN upload_stage TEXT NOT NULL DEFAULT 'queued';
ALTER TABLE upload_tasks ADD COLUMN verification_status TEXT NOT NULL DEFAULT 'not_verified';
ALTER TABLE upload_tasks ADD COLUMN visibility TEXT NOT NULL DEFAULT 'private';
ALTER TABLE upload_tasks ADD COLUMN scheduled_publish_utc TEXT NULL;
ALTER TABLE upload_tasks ADD COLUMN scheduled_timezone TEXT NOT NULL DEFAULT 'UTC';
ALTER TABLE upload_tasks ADD COLUMN audience_setting TEXT NOT NULL DEFAULT 'unset';
ALTER TABLE upload_tasks ADD COLUMN tags_json TEXT NOT NULL DEFAULT '[]';
ALTER TABLE upload_tasks ADD COLUMN playlist_name TEXT NOT NULL DEFAULT '';
ALTER TABLE upload_tasks ADD COLUMN confirmation_mode TEXT NOT NULL DEFAULT 'manual_confirmation';
ALTER TABLE upload_tasks ADD COLUMN youtube_video_id TEXT NULL;
ALTER TABLE upload_tasks ADD COLUMN youtube_video_url TEXT NULL;
ALTER TABLE upload_tasks ADD COLUMN retry_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE upload_tasks ADD COLUMN max_retries INTEGER NOT NULL DEFAULT 3;
ALTER TABLE upload_tasks ADD COLUMN lock_owner TEXT NULL;
ALTER TABLE upload_tasks ADD COLUMN locked_at TEXT NULL;
ALTER TABLE upload_tasks ADD COLUMN verified_at TEXT NULL;
ALTER TABLE upload_tasks ADD COLUMN last_session_id TEXT NULL;
ALTER TABLE upload_tasks ADD COLUMN progress_indeterminate INTEGER NOT NULL DEFAULT 0;

-- Backfill upload_stage for any pre-existing Phase 1 upload_tasks
UPDATE upload_tasks SET upload_stage = CASE
    WHEN state = 'completed' THEN 'completed'
    WHEN state = 'failed' THEN 'failed'
    WHEN state = 'cancelled' THEN 'cancelled'
    WHEN state = 'requires_attention' THEN 'requires_attention'
    WHEN state = 'uploading' THEN 'uploading'
    WHEN state = 'processing' THEN 'processing'
    ELSE 'queued'
END;

-- 3. Extend upload_sessions with Phase 4 attempt & remote checkpoint tracking
ALTER TABLE upload_sessions ADD COLUMN attempt_number INTEGER NOT NULL DEFAULT 1;
ALTER TABLE upload_sessions ADD COLUMN browser_version TEXT NULL;
ALTER TABLE upload_sessions ADD COLUMN playwright_version TEXT NULL;
ALTER TABLE upload_sessions ADD COLUMN youtube_video_id TEXT NULL;
ALTER TABLE upload_sessions ADD COLUMN youtube_video_url TEXT NULL;
ALTER TABLE upload_sessions ADD COLUMN remote_stage_checkpoint TEXT NULL;
ALTER TABLE upload_sessions ADD COLUMN diagnostic_artifact_path TEXT NULL;

-- 4. channel_upload_settings (per-channel upload defaults & explicit unattended opt-in)
CREATE TABLE IF NOT EXISTS channel_upload_settings (
    id TEXT PRIMARY KEY,
    channel_id TEXT NOT NULL UNIQUE,
    default_visibility TEXT NOT NULL DEFAULT 'private' CHECK (
        default_visibility IN ('public', 'unlisted', 'private', 'scheduled')
    ),
    default_audience TEXT NOT NULL DEFAULT 'unset' CHECK (
        default_audience IN ('unset', 'not_made_for_kids', 'made_for_kids')
    ),
    default_tags_json TEXT NOT NULL DEFAULT '[]',
    default_playlist TEXT NOT NULL DEFAULT '',
    thumbnail_policy TEXT NOT NULL DEFAULT 'optional' CHECK (
        thumbnail_policy IN ('optional', 'required')
    ),
    confirmation_mode TEXT NOT NULL DEFAULT 'manual_confirmation' CHECK (
        confirmation_mode IN ('manual_confirmation', 'automated_after_explicit_opt_in')
    ),
    unattended_opt_in_at TEXT NULL,
    expected_youtube_channel_id TEXT NULL,
    expected_youtube_channel_handle TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE
);

-- 5. thumbnail_assets (validated custom thumbnails linked to videos)
CREATE TABLE IF NOT EXISTS thumbnail_assets (
    id TEXT PRIMARY KEY,
    video_id TEXT NOT NULL,
    file_path TEXT NOT NULL,
    filename TEXT NOT NULL,
    sha256 TEXT NOT NULL DEFAULT '',
    mime_type TEXT NOT NULL DEFAULT '',
    width INTEGER NULL,
    height INTEGER NULL,
    file_size INTEGER NOT NULL DEFAULT 0,
    is_valid INTEGER NOT NULL DEFAULT 1 CHECK (is_valid IN (0, 1)),
    validation_message TEXT NOT NULL DEFAULT '',
    is_manual INTEGER NOT NULL DEFAULT 0 CHECK (is_manual IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (video_id) REFERENCES videos(id) ON DELETE CASCADE
);

-- 6. upload_attempts (per-attempt audit trail for recovery & retry intelligence)
CREATE TABLE IF NOT EXISTS upload_attempts (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    session_id TEXT NULL,
    attempt_number INTEGER NOT NULL DEFAULT 1,
    started_stage TEXT NOT NULL DEFAULT 'queued',
    ended_stage TEXT NOT NULL DEFAULT 'queued',
    outcome TEXT NOT NULL DEFAULT 'running' CHECK (
        outcome IN ('running', 'completed', 'failed', 'requires_attention', 'cancelled', 'interrupted')
    ),
    error_code TEXT NULL,
    error_message TEXT NULL,
    youtube_video_id TEXT NULL,
    remote_checked INTEGER NOT NULL DEFAULT 0 CHECK (remote_checked IN (0, 1)),
    started_at TEXT NOT NULL,
    ended_at TEXT NULL,
    FOREIGN KEY (task_id) REFERENCES upload_tasks(id) ON DELETE CASCADE,
    FOREIGN KEY (session_id) REFERENCES upload_sessions(id) ON DELETE SET NULL
);

-- 7. upload_verifications (5-axis observable YouTube Studio verification evidence)
CREATE TABLE IF NOT EXISTS upload_verifications (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    session_id TEXT NULL,
    overall_status TEXT NOT NULL CHECK (
        overall_status IN (
            'not_verified',
            'partially_verified',
            'verified',
            'verification_failed',
            'requires_manual_confirmation'
        )
    ),
    file_upload_verified INTEGER NOT NULL DEFAULT 0 CHECK (file_upload_verified IN (0, 1)),
    video_record_verified INTEGER NOT NULL DEFAULT 0 CHECK (video_record_verified IN (0, 1)),
    metadata_verified INTEGER NOT NULL DEFAULT 0 CHECK (metadata_verified IN (0, 1)),
    thumbnail_verified INTEGER NOT NULL DEFAULT 0 CHECK (thumbnail_verified IN (0, 1)),
    visibility_verified INTEGER NOT NULL DEFAULT 0 CHECK (visibility_verified IN (0, 1)),
    schedule_verified INTEGER NOT NULL DEFAULT 0 CHECK (schedule_verified IN (0, 1)),
    observed_video_id TEXT NULL,
    observed_video_url TEXT NULL,
    observed_title TEXT NULL,
    observed_visibility TEXT NULL,
    observed_schedule_text TEXT NULL,
    limitations_json TEXT NOT NULL DEFAULT '[]',
    details_json TEXT NOT NULL DEFAULT '{}',
    verified_at TEXT NOT NULL,
    FOREIGN KEY (task_id) REFERENCES upload_tasks(id) ON DELETE CASCADE,
    FOREIGN KEY (session_id) REFERENCES upload_sessions(id) ON DELETE SET NULL
);

-- 8. upload_artifacts (diagnostic screenshots & selector snapshots, never on login pages)
CREATE TABLE IF NOT EXISTS upload_artifacts (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    session_id TEXT NULL,
    artifact_type TEXT NOT NULL CHECK (
        artifact_type IN ('screenshot', 'page_snapshot', 'selector_diagnostic')
    ),
    file_path TEXT NOT NULL,
    stage TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (task_id) REFERENCES upload_tasks(id) ON DELETE CASCADE,
    FOREIGN KEY (session_id) REFERENCES upload_sessions(id) ON DELETE SET NULL
);
