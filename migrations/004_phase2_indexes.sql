-- YT Batch Studio - Migration 004: Phase 2 Performance Indexes

CREATE INDEX IF NOT EXISTS idx_tpl_versions_tpl ON description_template_versions(template_id, version_number DESC);
CREATE INDEX IF NOT EXISTS idx_ai_providers_type ON ai_providers(provider_type);
CREATE INDEX IF NOT EXISTS idx_ai_models_provider ON ai_models(provider_id);
CREATE INDEX IF NOT EXISTS idx_prompt_presets_channel ON ai_prompt_presets(channel_id);
CREATE INDEX IF NOT EXISTS idx_prompt_versions_preset ON ai_prompt_preset_versions(preset_id, version_number DESC);
CREATE INDEX IF NOT EXISTS idx_writing_profiles_channel ON channel_writing_profiles(channel_id);

CREATE INDEX IF NOT EXISTS idx_video_descriptions_video ON video_descriptions(video_id);
CREATE INDEX IF NOT EXISTS idx_video_descriptions_channel ON video_descriptions(channel_id);
CREATE INDEX IF NOT EXISTS idx_video_descriptions_status ON video_descriptions(status);

CREATE INDEX IF NOT EXISTS idx_desc_versions_desc ON description_versions(description_id, version_number DESC);
CREATE INDEX IF NOT EXISTS idx_desc_versions_video_channel ON description_versions(video_id, channel_id, version_number DESC);

CREATE INDEX IF NOT EXISTS idx_desc_jobs_status ON description_jobs(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_desc_job_items_job_status ON description_job_items(job_id, status);
CREATE INDEX IF NOT EXISTS idx_desc_job_items_video_channel ON description_job_items(video_id, channel_id);

CREATE INDEX IF NOT EXISTS idx_ai_usage_logs_created ON ai_usage_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_ai_usage_logs_provider ON ai_usage_logs(provider_id);
