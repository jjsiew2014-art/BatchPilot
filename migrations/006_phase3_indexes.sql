-- YT Batch Studio - Migration 006: Phase 3 Scheduler Indexes & Active Uniqueness

-- Prevent duplicate active video-channel schedules unless explicitly given a non-empty nonce
CREATE UNIQUE INDEX IF NOT EXISTS uq_sched_pub_active_video_channel
    ON scheduled_publications(video_id, channel_id, allow_duplicate_nonce)
    WHERE status NOT IN ('cancelled');

CREATE INDEX IF NOT EXISTS idx_sched_pub_utc ON scheduled_publications(scheduled_at_utc);
CREATE INDEX IF NOT EXISTS idx_sched_pub_channel_utc ON scheduled_publications(channel_id, scheduled_at_utc);
CREATE INDEX IF NOT EXISTS idx_sched_pub_status_utc ON scheduled_publications(status, scheduled_at_utc);
CREATE INDEX IF NOT EXISTS idx_sched_pub_plan ON scheduled_publications(plan_id);
CREATE INDEX IF NOT EXISTS idx_sched_pub_rule ON scheduled_publications(rule_id);
CREATE INDEX IF NOT EXISTS idx_sched_pub_video ON scheduled_publications(video_id);

CREATE INDEX IF NOT EXISTS idx_sched_conflicts_pub ON schedule_conflicts(publication_id, is_resolved);
CREATE INDEX IF NOT EXISTS idx_sched_val_pub ON schedule_validation_results(publication_id);
CREATE INDEX IF NOT EXISTS idx_sched_logs_pub ON schedule_execution_logs(publication_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_sched_rules_channel ON schedule_rules(channel_id, is_enabled);
