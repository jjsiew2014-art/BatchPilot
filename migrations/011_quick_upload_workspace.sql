-- YT Batch Studio - Migration 011: Quick Upload Unified Batch Publishing Workspace
-- Additive, non-destructive migration preserving all Phase 1-6 tables and user data.

PRAGMA foreign_keys = ON;

-- 1. Extend upload_tasks with optional SRT subtitle metadata, verification flag, and idempotent quick_batch_id
ALTER TABLE upload_tasks ADD COLUMN subtitle_file_path TEXT NULL;
ALTER TABLE upload_tasks ADD COLUMN subtitle_language TEXT NOT NULL DEFAULT '';
ALTER TABLE upload_tasks ADD COLUMN subtitle_enabled INTEGER NOT NULL DEFAULT 0 CHECK (subtitle_enabled IN (0, 1));
ALTER TABLE upload_tasks ADD COLUMN subtitle_verified INTEGER NOT NULL DEFAULT 0 CHECK (subtitle_verified IN (0, 1));
ALTER TABLE upload_tasks ADD COLUMN quick_batch_id TEXT NULL;

-- 2. Reusable Tag Templates (optional channel scope)
CREATE TABLE IF NOT EXISTS tag_templates (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    channel_id TEXT NULL,
    tags_json TEXT NOT NULL DEFAULT '[]',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE SET NULL
);

-- 3. Persistent Channel Playlists synced from or created in authorized YouTube Studio sessions
CREATE TABLE IF NOT EXISTS channel_playlists (
    id TEXT PRIMARY KEY,
    channel_id TEXT NOT NULL,
    youtube_playlist_id TEXT NULL,
    title TEXT NOT NULL,
    visibility TEXT NOT NULL DEFAULT 'public',
    source TEXT NOT NULL DEFAULT 'studio_synced' CHECK (source IN ('studio_synced', 'studio_created')),
    last_synced_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(channel_id, title),
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE
);

-- 4. Persistent Quick Upload Batch Drafts (restorable across restarts)
CREATE TABLE IF NOT EXISTS quick_upload_drafts (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    folder_path TEXT NOT NULL DEFAULT '',
    channel_id TEXT NULL,
    config_json TEXT NOT NULL DEFAULT '{}',
    items_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'submitted', 'archived')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE SET NULL
);
