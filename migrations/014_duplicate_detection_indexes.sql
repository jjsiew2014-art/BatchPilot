-- YT Batch Studio - Migration 014: Duplicate Detection Indexes & Nonce Release
-- 1. Adds index on videos(file_size) so Quick Upload lazy-hash candidate queries avoid full table scans.
-- 2. Adds composite index on upload_tasks(channel_id, upload_stage, is_simulated) for fast per-channel duplicate checks.
-- 3. Releases reupload_nonce on terminal failed/cancelled tasks so re-uploading a previously failed or cancelled
--    video on the same channel never triggers UNIQUE(video_id, channel_id, reupload_nonce) conflicts.

CREATE INDEX IF NOT EXISTS idx_videos_file_size
    ON videos(file_size);

CREATE INDEX IF NOT EXISTS idx_upload_tasks_channel_stage_sim
    ON upload_tasks(channel_id, upload_stage, is_simulated);

UPDATE upload_tasks
SET reupload_nonce = 'released:' || id
WHERE reupload_nonce = ''
  AND (
      upload_stage IN ('failed', 'cancelled')
      OR state IN ('failed', 'cancelled')
  );
