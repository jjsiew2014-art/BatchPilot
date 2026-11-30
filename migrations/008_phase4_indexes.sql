-- YT Batch Studio - Migration 008: Phase 4 Upload Engine Indexes & Idempotency Guards

PRAGMA foreign_keys = ON;

-- Guarantees Phase 3 Scheduler can never dispatch duplicate upload tasks for the same scheduled_publication_id
CREATE UNIQUE INDEX IF NOT EXISTS uq_upload_tasks_scheduled_pub
    ON upload_tasks(scheduled_publication_id)
    WHERE scheduled_publication_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_upload_tasks_channel_stage
    ON upload_tasks(channel_id, upload_stage);

CREATE INDEX IF NOT EXISTS idx_upload_tasks_youtube_id
    ON upload_tasks(youtube_video_id)
    WHERE youtube_video_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_upload_tasks_verification_status
    ON upload_tasks(verification_status);

CREATE INDEX IF NOT EXISTS idx_upload_tasks_lock_owner
    ON upload_tasks(lock_owner)
    WHERE lock_owner IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_browser_profiles_auth_status
    ON browser_profiles(auth_status);

CREATE INDEX IF NOT EXISTS idx_thumbnail_assets_video_id
    ON thumbnail_assets(video_id);

CREATE INDEX IF NOT EXISTS idx_upload_attempts_task_id
    ON upload_attempts(task_id, attempt_number DESC);

CREATE INDEX IF NOT EXISTS idx_upload_verifications_task_id
    ON upload_verifications(task_id, verified_at DESC);

CREATE INDEX IF NOT EXISTS idx_upload_artifacts_task_id
    ON upload_artifacts(task_id, created_at DESC);
