-- YT Batch Studio - Migration 013: Shared Google Account Groups
-- Allows multiple YouTube channels managed by the same Google account to share
-- a single local browser profile directory while keeping strict isolation between
-- different Google accounts.

ALTER TABLE channels ADD COLUMN account_group TEXT NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS shared_account_profiles (
    account_group TEXT PRIMARY KEY,
    profile_dir TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_channels_account_group ON channels(account_group);
