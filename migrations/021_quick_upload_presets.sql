-- YT Batch Studio - Migration 021: Reusable Batch Presets & Reuse Details metadata
-- Additive, non-destructive migration preserving all existing quick_upload_drafts rows.

PRAGMA foreign_keys = ON;

ALTER TABLE quick_upload_drafts ADD COLUMN kind TEXT NOT NULL DEFAULT 'draft' CHECK (kind IN ('preset', 'draft'));
ALTER TABLE quick_upload_drafts ADD COLUMN category TEXT NOT NULL DEFAULT '';
ALTER TABLE quick_upload_drafts ADD COLUMN notes TEXT NOT NULL DEFAULT '';
ALTER TABLE quick_upload_drafts ADD COLUMN is_pinned INTEGER NOT NULL DEFAULT 0 CHECK (is_pinned IN (0, 1));
ALTER TABLE quick_upload_drafts ADD COLUMN use_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE quick_upload_drafts ADD COLUMN last_used_at TEXT NULL;

CREATE INDEX IF NOT EXISTS idx_quick_upload_drafts_kind_pinned
    ON quick_upload_drafts(kind, is_pinned DESC, updated_at DESC);
