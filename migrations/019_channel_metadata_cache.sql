-- BatchPilot - Migration 019: Channel Metadata & Avatar Cache (Phase 2)
-- Non-destructively extends browser_profiles with cached YouTube channel display metadata
-- synced best-effort during live YouTube Studio channel identity verification.

PRAGMA foreign_keys = ON;

ALTER TABLE browser_profiles ADD COLUMN avatar_cache_path TEXT NULL;
ALTER TABLE browser_profiles ADD COLUMN subscriber_count INTEGER NULL;
ALTER TABLE browser_profiles ADD COLUMN video_count INTEGER NULL;
ALTER TABLE browser_profiles ADD COLUMN total_views INTEGER NULL;
ALTER TABLE browser_profiles ADD COLUMN channel_description TEXT NULL;
ALTER TABLE browser_profiles ADD COLUMN metadata_synced_at TEXT NULL;
