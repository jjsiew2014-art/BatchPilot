-- YT Batch Studio - Migration 010: Phase 5 Performance & Audit Indexes

PRAGMA foreign_keys = ON;

CREATE INDEX IF NOT EXISTS idx_watch_folders_channel_id
    ON watch_folders(channel_id);

CREATE INDEX IF NOT EXISTS idx_watch_folders_active
    ON watch_folders(is_enabled, is_paused, status);

CREATE INDEX IF NOT EXISTS idx_watched_file_events_folder_created
    ON watched_file_events(watch_folder_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_watched_file_events_file_path
    ON watched_file_events(file_path, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_recovery_events_task_created
    ON recovery_events(task_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_upload_tasks_recovery_status
    ON upload_tasks(recovery_status, upload_stage);

CREATE INDEX IF NOT EXISTS idx_report_jobs_enabled_next
    ON report_jobs(is_enabled, next_run_at);

CREATE INDEX IF NOT EXISTS idx_reports_created_type
    ON reports(created_at DESC, report_type);

CREATE INDEX IF NOT EXISTS idx_notification_history_created
    ON notification_history(created_at DESC);

CREATE INDEX IF NOT EXISTS idx_application_backups_created
    ON application_backups(created_at DESC);
