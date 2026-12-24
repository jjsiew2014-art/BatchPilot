-- Migration 020: Local Auto-Upload Start Time support on upload_tasks
-- Allows scheduling when BatchPilot starts Playwright locally (independent from YouTube scheduled_publish_utc).

ALTER TABLE upload_tasks ADD COLUMN auto_upload_enabled INTEGER NOT NULL DEFAULT 0;
ALTER TABLE upload_tasks ADD COLUMN auto_upload_at_utc TEXT NULL;
ALTER TABLE upload_tasks ADD COLUMN auto_upload_timezone TEXT NOT NULL DEFAULT '';
ALTER TABLE upload_tasks ADD COLUMN auto_upload_triggered_at_utc TEXT NULL;
ALTER TABLE upload_tasks ADD COLUMN auto_upload_misfired_at_utc TEXT NULL;
ALTER TABLE upload_tasks ADD COLUMN auto_upload_cooldown_min_sec REAL NULL;
ALTER TABLE upload_tasks ADD COLUMN auto_upload_cooldown_max_sec REAL NULL;

CREATE INDEX IF NOT EXISTS idx_upload_tasks_auto_upload_due
    ON upload_tasks(auto_upload_enabled, upload_stage, auto_upload_at_utc)
    WHERE auto_upload_enabled = 1;
