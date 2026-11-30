-- YT Batch Studio - Migration 005: Phase 3 Advanced Scheduler & Publishing Planner
-- Preserves all Phase 1 and Phase 2 tables and existing user data.
-- All timestamps stored in UTC RFC 3339 alongside IANA timezone identifiers and local intent.

PRAGMA foreign_keys = ON;

-- 1. Channel Scheduling Profiles (1:1 per channel)
CREATE TABLE IF NOT EXISTS channel_schedule_profiles (
    id TEXT PRIMARY KEY,
    channel_id TEXT NOT NULL UNIQUE,
    timezone TEXT NOT NULL DEFAULT 'UTC',
    allowed_days_json TEXT NOT NULL DEFAULT '[1,2,3,4,5,6,7]',
    preferred_times_json TEXT NOT NULL DEFAULT '["12:00"]',
    max_per_day INTEGER NOT NULL DEFAULT 1 CHECK (max_per_day >= 1),
    max_per_week INTEGER NOT NULL DEFAULT 7 CHECK (max_per_week >= 1),
    min_interval_minutes INTEGER NOT NULL DEFAULT 1440 CHECK (min_interval_minutes >= 0),
    blackout_dates_json TEXT NOT NULL DEFAULT '[]',
    priority_dates_json TEXT NOT NULL DEFAULT '[]',
    default_visibility TEXT NOT NULL DEFAULT 'public' CHECK (
        default_visibility IN ('public', 'unlisted', 'private')
    ),
    default_publishing_mode TEXT NOT NULL DEFAULT 'scheduled' CHECK (
        default_publishing_mode IN ('scheduled', 'immediate_handoff', 'draft')
    ),
    dst_ambiguous_policy TEXT NOT NULL DEFAULT 'earlier' CHECK (
        dst_ambiguous_policy IN ('earlier', 'later', 'reject')
    ),
    dst_nonexistent_policy TEXT NOT NULL DEFAULT 'shift_forward' CHECK (
        dst_nonexistent_policy IN ('shift_forward', 'reject')
    ),
    require_approved_description INTEGER NOT NULL DEFAULT 1 CHECK (require_approved_description IN (0, 1)),
    missing_caption_policy TEXT NOT NULL DEFAULT 'warning' CHECK (
        missing_caption_policy IN ('ignore', 'warning', 'blocked')
    ),
    empty_caption_policy TEXT NOT NULL DEFAULT 'warning' CHECK (
        empty_caption_policy IN ('ignore', 'warning', 'blocked')
    ),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE
);

-- 2. Publishing Plans (Bulk Scheduling Batches)
CREATE TABLE IF NOT EXISTS publishing_plans (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    strategy TEXT NOT NULL CHECK (
        strategy IN ('sequential', 'round_robin', 'custom_rules')
    ),
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    timezone TEXT NOT NULL DEFAULT 'UTC',
    total_items INTEGER NOT NULL DEFAULT 0 CHECK (total_items >= 0),
    created_items INTEGER NOT NULL DEFAULT 0 CHECK (created_items >= 0),
    rejected_items INTEGER NOT NULL DEFAULT 0 CHECK (rejected_items >= 0),
    status TEXT NOT NULL DEFAULT 'confirmed' CHECK (
        status IN ('draft', 'confirmed', 'partial', 'cancelled')
    ),
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 3. Recurring Schedule Rules (bounded by planning_horizon_days)
CREATE TABLE IF NOT EXISTS schedule_rules (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    pattern_type TEXT NOT NULL CHECK (
        pattern_type IN ('daily', 'weekly', 'weekdays', 'weekends', 'monthly_first_day', 'custom_weekdays')
    ),
    weekdays_json TEXT NOT NULL DEFAULT '[1,3,5]',
    times_json TEXT NOT NULL DEFAULT '["12:00"]',
    day_time_map_json TEXT NOT NULL DEFAULT '{}',
    start_date TEXT NOT NULL,
    end_date TEXT NULL,
    timezone TEXT NOT NULL DEFAULT 'UTC',
    max_per_day INTEGER NOT NULL DEFAULT 1 CHECK (max_per_day >= 1),
    max_per_week INTEGER NOT NULL DEFAULT 7 CHECK (max_per_week >= 1),
    min_interval_minutes INTEGER NOT NULL DEFAULT 60 CHECK (min_interval_minutes >= 0),
    planning_horizon_days INTEGER NOT NULL DEFAULT 30 CHECK (planning_horizon_days >= 1 AND planning_horizon_days <= 365),
    blackout_dates_json TEXT NOT NULL DEFAULT '[]',
    is_enabled INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1)),
    last_generated_at TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE
);

-- 4. Recurring Rule Exceptions (skip/override specific local dates)
CREATE TABLE IF NOT EXISTS schedule_rule_exceptions (
    id TEXT PRIMARY KEY,
    rule_id TEXT NOT NULL,
    exception_date TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (rule_id, exception_date),
    FOREIGN KEY (rule_id) REFERENCES schedule_rules(id) ON DELETE CASCADE
);

-- 5. Reusable Schedule Templates
CREATE TABLE IF NOT EXISTS schedule_templates (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    config_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 6. Scheduled Publications (Authoritative Phase 3 Schedule Entity)
CREATE TABLE IF NOT EXISTS scheduled_publications (
    id TEXT PRIMARY KEY,
    video_id TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    plan_id TEXT NULL,
    rule_id TEXT NULL,
    description_id TEXT NULL,
    description_version_id TEXT NULL,
    title TEXT NOT NULL DEFAULT '',
    visibility TEXT NOT NULL DEFAULT 'public' CHECK (
        visibility IN ('public', 'unlisted', 'private')
    ),
    publishing_mode TEXT NOT NULL DEFAULT 'scheduled' CHECK (
        publishing_mode IN ('scheduled', 'immediate_handoff', 'draft')
    ),
    scheduled_at_utc TEXT NOT NULL,
    timezone TEXT NOT NULL DEFAULT 'UTC',
    intended_local_datetime TEXT NOT NULL,
    dst_resolution_note TEXT NULL,
    status TEXT NOT NULL DEFAULT 'scheduled' CHECK (
        status IN (
            'draft',
            'validating',
            'ready',
            'scheduled',
            'paused',
            'requires_attention',
            'cancelled',
            'execution_pending',
            'executing',
            'execution_failed',
            'handed_off'
        )
    ),
    validation_status TEXT NOT NULL DEFAULT 'pending' CHECK (
        validation_status IN ('pending', 'pass', 'warning', 'blocked')
    ),
    is_manually_modified INTEGER NOT NULL DEFAULT 0 CHECK (is_manually_modified IN (0, 1)),
    allow_duplicate_nonce TEXT NOT NULL DEFAULT '',
    lock_owner TEXT NULL,
    locked_at TEXT NULL,
    last_validated_at TEXT NULL,
    due_detected_at TEXT NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (video_id) REFERENCES videos(id) ON DELETE CASCADE,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE,
    FOREIGN KEY (plan_id) REFERENCES publishing_plans(id) ON DELETE SET NULL,
    FOREIGN KEY (rule_id) REFERENCES schedule_rules(id) ON DELETE SET NULL,
    FOREIGN KEY (description_id) REFERENCES video_descriptions(id) ON DELETE SET NULL,
    FOREIGN KEY (description_version_id) REFERENCES description_versions(id) ON DELETE SET NULL
);

-- 7. Schedule Conflicts
CREATE TABLE IF NOT EXISTS schedule_conflicts (
    id TEXT PRIMARY KEY,
    publication_id TEXT NOT NULL,
    conflict_code TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('INFO', 'WARNING', 'BLOCKED')),
    message TEXT NOT NULL,
    suggested_resolution TEXT NULL,
    is_resolved INTEGER NOT NULL DEFAULT 0 CHECK (is_resolved IN (0, 1)),
    resolved_at TEXT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (publication_id) REFERENCES scheduled_publications(id) ON DELETE CASCADE
);

-- 8. Pre-Publishing Validation Results
CREATE TABLE IF NOT EXISTS schedule_validation_results (
    id TEXT PRIMARY KEY,
    publication_id TEXT NOT NULL,
    check_group TEXT NOT NULL,
    validation_code TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('PASS', 'WARNING', 'BLOCKED')),
    message TEXT NOT NULL,
    video_id TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    suggested_resolution TEXT NULL,
    checked_at TEXT NOT NULL,
    FOREIGN KEY (publication_id) REFERENCES scheduled_publications(id) ON DELETE CASCADE
);

-- 9. Schedule Execution & Lifecycle Audit Logs
CREATE TABLE IF NOT EXISTS schedule_execution_logs (
    id TEXT PRIMARY KEY,
    publication_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    from_status TEXT NULL,
    to_status TEXT NULL,
    message TEXT NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY (publication_id) REFERENCES scheduled_publications(id) ON DELETE CASCADE
);
