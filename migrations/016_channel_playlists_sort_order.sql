-- BatchPilot - Migration 016: Preserve exact YouTube Studio ordering for channel_playlists
-- Additive, non-destructive migration.

PRAGMA foreign_keys = ON;

ALTER TABLE channel_playlists ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS idx_channel_playlists_channel_sort
    ON channel_playlists(channel_id, sort_order, updated_at DESC);
