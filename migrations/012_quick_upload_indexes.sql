-- YT Batch Studio - Migration 012: Quick Upload Indexes

PRAGMA foreign_keys = ON;

CREATE INDEX IF NOT EXISTS idx_tag_templates_channel_id
    ON tag_templates(channel_id);

CREATE INDEX IF NOT EXISTS idx_channel_playlists_channel_title
    ON channel_playlists(channel_id, title);

CREATE INDEX IF NOT EXISTS idx_quick_upload_drafts_updated_status
    ON quick_upload_drafts(updated_at DESC, status);

CREATE INDEX IF NOT EXISTS idx_upload_tasks_quick_batch
    ON upload_tasks(quick_batch_id, video_id, channel_id);
