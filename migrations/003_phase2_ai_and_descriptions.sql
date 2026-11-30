-- YT Batch Studio - Migration 003: Phase 2 Advanced Description Studio & AI Generation Engine
-- Preserves all Phase 1 tables and existing user data.
-- Secrets and API keys are NEVER stored in SQLite; only non-sensitive credential_ref identifiers are stored.

PRAGMA foreign_keys = ON;

-- 1. Extend existing description_templates with category, description, and current_version
ALTER TABLE description_templates ADD COLUMN category TEXT NOT NULL DEFAULT 'General';
ALTER TABLE description_templates ADD COLUMN description TEXT NOT NULL DEFAULT '';
ALTER TABLE description_templates ADD COLUMN current_version INTEGER NOT NULL DEFAULT 1;

-- 2. Template Version History
CREATE TABLE IF NOT EXISTS description_template_versions (
    id TEXT PRIMARY KEY,
    template_id TEXT NOT NULL,
    version_number INTEGER NOT NULL CHECK (version_number >= 1),
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'General',
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (template_id, version_number),
    FOREIGN KEY (template_id) REFERENCES description_templates(id) ON DELETE CASCADE
);

-- Backfill initial version 1 records for any pre-existing Phase 1 templates
INSERT OR IGNORE INTO description_template_versions (id, template_id, version_number, name, category, content, created_at)
SELECT id || '-v1', id, 1, name, category, content, created_at
FROM description_templates;

-- 3. AI Providers (non-sensitive configuration + OS keychain credential_ref only)
CREATE TABLE IF NOT EXISTS ai_providers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    provider_type TEXT NOT NULL CHECK (
        provider_type IN ('mock', 'ollama', 'lm_studio', 'openai_compatible')
    ),
    base_url TEXT NOT NULL DEFAULT '',
    default_model TEXT NOT NULL DEFAULT '',
    credential_ref TEXT NULL,
    timeout_seconds REAL NOT NULL DEFAULT 60.0 CHECK (timeout_seconds > 0),
    max_retries INTEGER NOT NULL DEFAULT 2 CHECK (max_retries >= 0 AND max_retries <= 10),
    default_concurrency INTEGER NOT NULL DEFAULT 1 CHECK (default_concurrency >= 1 AND default_concurrency <= 16),
    custom_headers_json TEXT NOT NULL DEFAULT '{}',
    is_enabled INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1)),
    is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
    last_tested_at TEXT NULL,
    last_test_status TEXT NULL,
    last_test_message TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 4. Discovered / Cached AI Models per Provider
CREATE TABLE IF NOT EXISTS ai_models (
    id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL,
    model_id TEXT NOT NULL,
    display_name TEXT NOT NULL,
    context_length INTEGER NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    discovered_at TEXT NOT NULL,
    UNIQUE (provider_id, model_id),
    FOREIGN KEY (provider_id) REFERENCES ai_providers(id) ON DELETE CASCADE
);

-- 5. AI Prompt Presets & Version History
CREATE TABLE IF NOT EXISTS ai_prompt_presets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL DEFAULT 'Music',
    system_prompt TEXT NOT NULL,
    user_prompt TEXT NOT NULL,
    channel_id TEXT NULL,
    is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
    current_version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS ai_prompt_preset_versions (
    id TEXT PRIMARY KEY,
    preset_id TEXT NOT NULL,
    version_number INTEGER NOT NULL CHECK (version_number >= 1),
    system_prompt TEXT NOT NULL,
    user_prompt TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (preset_id, version_number),
    FOREIGN KEY (preset_id) REFERENCES ai_prompt_presets(id) ON DELETE CASCADE
);

-- 6. Multi-Channel Writing Profiles (1:1 per channel)
CREATE TABLE IF NOT EXISTS channel_writing_profiles (
    id TEXT PRIMARY KEY,
    channel_id TEXT NOT NULL UNIQUE,
    default_template_id TEXT NULL,
    default_provider_id TEXT NULL,
    default_model TEXT NOT NULL DEFAULT '',
    default_prompt_preset_id TEXT NULL,
    writing_style TEXT NOT NULL DEFAULT 'Professional',
    language_preference TEXT NOT NULL DEFAULT 'Auto',
    hashtag_rules TEXT NOT NULL DEFAULT 'Include 2-5 relevant music hashtags only when appropriate.',
    fixed_intro TEXT NOT NULL DEFAULT '',
    copyright_notice TEXT NOT NULL DEFAULT '',
    custom_instructions TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE,
    FOREIGN KEY (default_template_id) REFERENCES description_templates(id) ON DELETE SET NULL,
    FOREIGN KEY (default_provider_id) REFERENCES ai_providers(id) ON DELETE SET NULL,
    FOREIGN KEY (default_prompt_preset_id) REFERENCES ai_prompt_presets(id) ON DELETE SET NULL
);

-- 7. Per-(Video, Channel) Description Aggregate with Validated Status Machine
CREATE TABLE IF NOT EXISTS video_descriptions (
    id TEXT PRIMARY KEY,
    video_id TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'not_generated' CHECK (
        status IN ('not_generated', 'generating', 'draft', 'approved', 'edited', 'failed')
    ),
    current_version_id TEXT NULL,
    approved_version_id TEXT NULL,
    title_input TEXT NOT NULL DEFAULT '',
    artist_input TEXT NOT NULL DEFAULT '',
    album_input TEXT NOT NULL DEFAULT '',
    year_input TEXT NOT NULL DEFAULT '',
    custom_text TEXT NOT NULL DEFAULT '',
    last_error TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (video_id, channel_id),
    FOREIGN KEY (video_id) REFERENCES videos(id) ON DELETE CASCADE,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE
);

-- 8. Complete Immutable Description Version History
CREATE TABLE IF NOT EXISTS description_versions (
    id TEXT PRIMARY KEY,
    description_id TEXT NOT NULL,
    video_id TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    version_number INTEGER NOT NULL CHECK (version_number >= 1),
    content TEXT NOT NULL,
    source_type TEXT NOT NULL CHECK (
        source_type IN ('TEMPLATE_GENERATED', 'AI_GENERATED', 'MANUAL_EDIT', 'RESTORED_VERSION')
    ),
    provider_id TEXT NULL,
    provider_name TEXT NULL,
    model_name TEXT NULL,
    prompt_preset_id TEXT NULL,
    template_id TEXT NULL,
    prompt_resolved TEXT NULL,
    is_approved INTEGER NOT NULL DEFAULT 0 CHECK (is_approved IN (0, 1)),
    duration_ms INTEGER NULL,
    prompt_tokens INTEGER NULL,
    completion_tokens INTEGER NULL,
    total_tokens INTEGER NULL,
    finish_reason TEXT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (description_id, version_number),
    FOREIGN KEY (description_id) REFERENCES video_descriptions(id) ON DELETE CASCADE,
    FOREIGN KEY (video_id) REFERENCES videos(id) ON DELETE CASCADE,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE,
    FOREIGN KEY (provider_id) REFERENCES ai_providers(id) ON DELETE SET NULL,
    FOREIGN KEY (prompt_preset_id) REFERENCES ai_prompt_presets(id) ON DELETE SET NULL,
    FOREIGN KEY (template_id) REFERENCES description_templates(id) ON DELETE SET NULL
);

-- 9. Batch Description Generation Jobs & Items (Crash-Recoverable)
CREATE TABLE IF NOT EXISTS description_jobs (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'running', 'paused', 'completed', 'cancelled', 'failed', 'interrupted')
    ),
    provider_id TEXT NULL,
    model_name TEXT NOT NULL DEFAULT '',
    template_id TEXT NULL,
    prompt_preset_id TEXT NULL,
    concurrency INTEGER NOT NULL DEFAULT 1 CHECK (concurrency >= 1 AND concurrency <= 16),
    total_items INTEGER NOT NULL DEFAULT 0 CHECK (total_items >= 0),
    completed_items INTEGER NOT NULL DEFAULT 0 CHECK (completed_items >= 0),
    failed_items INTEGER NOT NULL DEFAULT 0 CHECK (failed_items >= 0),
    cancelled_items INTEGER NOT NULL DEFAULT 0 CHECK (cancelled_items >= 0),
    overwrite_approved INTEGER NOT NULL DEFAULT 0 CHECK (overwrite_approved IN (0, 1)),
    started_at TEXT NULL,
    completed_at TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (provider_id) REFERENCES ai_providers(id) ON DELETE SET NULL,
    FOREIGN KEY (template_id) REFERENCES description_templates(id) ON DELETE SET NULL,
    FOREIGN KEY (prompt_preset_id) REFERENCES ai_prompt_presets(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS description_job_items (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    video_id TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'running', 'completed', 'failed', 'cancelled', 'interrupted')
    ),
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    max_attempts INTEGER NOT NULL DEFAULT 3 CHECK (max_attempts >= 1),
    result_version_id TEXT NULL,
    error_code TEXT NULL,
    error_message TEXT NULL,
    started_at TEXT NULL,
    completed_at TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (job_id, video_id, channel_id),
    FOREIGN KEY (job_id) REFERENCES description_jobs(id) ON DELETE CASCADE,
    FOREIGN KEY (video_id) REFERENCES videos(id) ON DELETE CASCADE,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE,
    FOREIGN KEY (result_version_id) REFERENCES description_versions(id) ON DELETE SET NULL
);

-- 10. AI Usage & Diagnostics Logs (Zero Secrets)
CREATE TABLE IF NOT EXISTS ai_usage_logs (
    id TEXT PRIMARY KEY,
    provider_id TEXT NULL,
    provider_name TEXT NOT NULL,
    model_name TEXT NOT NULL DEFAULT '',
    video_id TEXT NULL,
    channel_id TEXT NULL,
    job_id TEXT NULL,
    status TEXT NOT NULL,
    duration_ms INTEGER NULL,
    prompt_tokens INTEGER NULL,
    completion_tokens INTEGER NULL,
    total_tokens INTEGER NULL,
    finish_reason TEXT NULL,
    error_code TEXT NULL,
    error_message TEXT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (provider_id) REFERENCES ai_providers(id) ON DELETE SET NULL,
    FOREIGN KEY (video_id) REFERENCES videos(id) ON DELETE SET NULL,
    FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE SET NULL,
    FOREIGN KEY (job_id) REFERENCES description_jobs(id) ON DELETE SET NULL
);
