-- BatchPilot - Migration 017: Support selecting multiple playlists per upload task
-- Additive, non-destructive migration preserving legacy playlist_name column.

PRAGMA foreign_keys = ON;

ALTER TABLE upload_tasks ADD COLUMN playlist_names_json TEXT NOT NULL DEFAULT '[]';
