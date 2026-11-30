-- YT Batch Studio - Migration 001: Initial Schema
-- All primary IDs are UUID strings; all timestamps are UTC ISO-8601 strings.
-- Secrets, Google passwords, and browser cookies are NEVER stored in this database.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL
);

-- 1. channels
CREATE TABLE IF NOT EXISTS channels (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    url TEXT NOT NULL DEFAULT '',
    is_enabled INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1)),
    notes TEXT NOT NULL DEFAULT '',
    default_template_id TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 2. browser_profiles (one independent local profile directory per channel)
CREATE TABLE IF NOT EXISTS browser_profiles (
    id TEXT PRIMARY KEY,
    channel_id TEXT NOT NULL UNIQUE,
    profile_dir TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'not_configured' CHECK (
        status IN (
            'not_configured',
            'profile_available',
            'profile_missing',
            'login_unknown',
            'requires_user_attention'
        )
    ),
    last_checked_at TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE
);

-- 3. videos (independent of channels)
CREATE TABLE IF NOT EXISTS videos (
    id TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    normalized_stem TEXT NOT NULL,
    file_path TEXT NOT NULL UNIQUE,
    file_size INTEGER NOT NULL CHECK (file_size >= 0),
    sha256 TEXT NOT NULL,
    extension TEXT NOT NULL,
    duration_seconds REAL NULL,
    width INTEGER NULL,
    height INTEGER NULL,
    format_name TEXT NULL,
    status TEXT NOT NULL DEFAULT 'imported',
    is_missing INTEGER NOT NULL DEFAULT 0 CHECK (is_missing IN (0, 1)),
    approved_description TEXT NULL,
    approved_title TEXT NULL,
    imported_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 4. captions (linked to video_id when matched, NULL when orphan)
CREATE TABLE IF NOT EXISTS captions (
    id TEXT PRIMARY KEY,
    video_id TEXT NULL,
    filename TEXT NOT NULL,
    normalized_stem TEXT NOT NULL,
    file_path TEXT NULL UNIQUE,
    encoding TEXT NOT NULL DEFAULT 'utf-8',
    line_ending TEXT NOT NULL DEFAULT 'lf',
    content_preview TEXT NOT NULL DEFAULT '',
    full_content TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK (
        status IN (
            'matched',
            'missing_caption',
            'empty_caption',
            'invalid_caption',
            'orphan_caption',
            'manually_assigned'
        )
    ),
    is_manual INTEGER NOT NULL DEFAULT 0 CHECK (is_manual IN (0, 1)),
    error_message TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (video_id) REFERENCES videos(id) ON DELETE SET NULL
);

-- 5. description_templates
CREATE TABLE IF NOT EXISTS description_templates (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    content TEXT NOT NULL,
    is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
    channel_id TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE SET NULL
);

-- 6. description_history
CREATE TABLE IF NOT EXISTS description_history (
    id TEXT PRIMARY KEY,
    video_id TEXT NOT NULL,
    channel_id TEXT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('template', 'ai', 'manual')),
    template_id TEXT NULL,
    provider_name TEXT NULL,
    model_name TEXT NULL,
    prompt_used TEXT NULL,
    title_input TEXT NOT NULL DEFAULT '',
    generated_text TEXT NOT NULL,
    final_text TEXT NOT NULL,
    is_approved INTEGER NOT NULL DEFAULT 0 CHECK (is_approved IN (0, 1)),
    created_at TEXT NOT NULL,
    FOREIGN KEY (video_id) REFERENCES videos(id) ON DELETE CASCADE,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE SET NULL,
    FOREIGN KEY (template_id) REFERENCES description_templates(id) ON DELETE SET NULL
);

-- 7. batches
CREATE TABLE IF NOT EXISTS batches (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    source_path TEXT NOT NULL DEFAULT '',
    total_items INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

-- 8. upload_tasks
-- Prevents accidental duplicates via UNIQUE(video_id, channel_id, reupload_nonce).
-- Default reupload_nonce is '' so only one standard task per (video, channel) can exist.
-- Explicit user-controlled re-uploads assign a distinct UUID to reupload_nonce and set allow_reupload=1.
CREATE TABLE IF NOT EXISTS upload_tasks (
    id TEXT PRIMARY KEY,
    video_id TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    batch_id TEXT NULL,
    state TEXT NOT NULL CHECK (
        state IN (
            'imported',
            'validating',
            'ready',
            'scheduled',
            'pending',
            'uploading',
            'paused',
            'processing',
            'completed',
            'failed',
            'cancelled',
            'requires_attention'
        )
    ),
    title TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    description_history_id TEXT NULL,
    is_simulated INTEGER NOT NULL DEFAULT 1 CHECK (is_simulated IN (0, 1)),
    allow_reupload INTEGER NOT NULL DEFAULT 0 CHECK (allow_reupload IN (0, 1)),
    reupload_nonce TEXT NOT NULL DEFAULT '',
    progress_percent INTEGER NOT NULL DEFAULT 0 CHECK (progress_percent >= 0 AND progress_percent <= 100),
    scheduled_at TEXT NULL,
    started_at TEXT NULL,
    completed_at TEXT NULL,
    error_code TEXT NULL,
    error_message TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (video_id, channel_id, reupload_nonce),
    FOREIGN KEY (video_id) REFERENCES videos(id) ON DELETE CASCADE,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE,
    FOREIGN KEY (batch_id) REFERENCES batches(id) ON DELETE SET NULL,
    FOREIGN KEY (description_history_id) REFERENCES description_history(id) ON DELETE SET NULL
);

-- 9. upload_sessions
CREATE TABLE IF NOT EXISTS upload_sessions (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    adapter_name TEXT NOT NULL,
    is_simulated INTEGER NOT NULL DEFAULT 1 CHECK (is_simulated IN (0, 1)),
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT NULL,
    summary TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (task_id) REFERENCES upload_tasks(id) ON DELETE CASCADE,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE
);

-- 10. upload_logs
CREATE TABLE IF NOT EXISTS upload_logs (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    session_id TEXT NULL,
    level TEXT NOT NULL DEFAULT 'info',
    message TEXT NOT NULL,
    from_state TEXT NULL,
    to_state TEXT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (task_id) REFERENCES upload_tasks(id) ON DELETE CASCADE,
    FOREIGN KEY (session_id) REFERENCES upload_sessions(id) ON DELETE SET NULL
);

-- 11. schedules
CREATE TABLE IF NOT EXISTS schedules (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    task_id TEXT NULL,
    scheduled_at TEXT NOT NULL,
    timezone TEXT NOT NULL DEFAULT 'UTC',
    status TEXT NOT NULL DEFAULT 'active' CHECK (
        status IN ('draft', 'active', 'paused', 'completed', 'cancelled')
    ),
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE,
    FOREIGN KEY (task_id) REFERENCES upload_tasks(id) ON DELETE SET NULL
);

-- 12. scheduler_rules
CREATE TABLE IF NOT EXISTS scheduler_rules (
    id TEXT PRIMARY KEY,
    channel_id TEXT NOT NULL,
    rule_name TEXT NOT NULL,
    max_per_day INTEGER NOT NULL DEFAULT 5 CHECK (max_per_day > 0),
    min_interval_minutes INTEGER NOT NULL DEFAULT 60 CHECK (min_interval_minutes >= 0),
    window_start_utc TEXT NOT NULL DEFAULT '00:00',
    window_end_utc TEXT NOT NULL DEFAULT '23:59',
    is_enabled INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE
);

-- 13. reports
CREATE TABLE IF NOT EXISTS reports (
    id TEXT PRIMARY KEY,
    report_type TEXT NOT NULL,
    format TEXT NOT NULL CHECK (format IN ('csv', 'json', 'html', 'pdf')),
    file_path TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- 14. settings (non-secret application settings only)
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
