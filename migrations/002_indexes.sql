-- YT Batch Studio - Migration 002: Performance & Integrity Indexes

CREATE INDEX IF NOT EXISTS idx_channels_enabled ON channels(is_enabled);
CREATE INDEX IF NOT EXISTS idx_browser_profiles_status ON browser_profiles(status);

CREATE INDEX IF NOT EXISTS idx_videos_sha256 ON videos(sha256);
CREATE INDEX IF NOT EXISTS idx_videos_stem ON videos(normalized_stem);
CREATE INDEX IF NOT EXISTS idx_videos_status ON videos(status);
CREATE INDEX IF NOT EXISTS idx_videos_imported_at ON videos(imported_at DESC);

CREATE INDEX IF NOT EXISTS idx_captions_video_id ON captions(video_id);
CREATE INDEX IF NOT EXISTS idx_captions_stem ON captions(normalized_stem);
CREATE INDEX IF NOT EXISTS idx_captions_status ON captions(status);

CREATE INDEX IF NOT EXISTS idx_desc_templates_channel ON description_templates(channel_id);
CREATE INDEX IF NOT EXISTS idx_desc_templates_default ON description_templates(is_default);

CREATE INDEX IF NOT EXISTS idx_desc_history_video ON description_history(video_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_desc_history_channel ON description_history(channel_id);

CREATE INDEX IF NOT EXISTS idx_upload_tasks_state ON upload_tasks(state);
CREATE INDEX IF NOT EXISTS idx_upload_tasks_channel ON upload_tasks(channel_id);
CREATE INDEX IF NOT EXISTS idx_upload_tasks_video ON upload_tasks(video_id);
CREATE INDEX IF NOT EXISTS idx_upload_tasks_scheduled ON upload_tasks(scheduled_at);
CREATE INDEX IF NOT EXISTS idx_upload_tasks_created ON upload_tasks(created_at DESC);

CREATE INDEX IF NOT EXISTS idx_upload_sessions_task ON upload_sessions(task_id);
CREATE INDEX IF NOT EXISTS idx_upload_logs_task ON upload_logs(task_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_schedules_channel ON schedules(channel_id);
CREATE INDEX IF NOT EXISTS idx_schedules_time ON schedules(scheduled_at);
CREATE INDEX IF NOT EXISTS idx_scheduler_rules_channel ON scheduler_rules(channel_id);

CREATE INDEX IF NOT EXISTS idx_reports_created ON reports(created_at DESC);
