-- Add Altered Content (AI disclosure) setting to upload_tasks ('unset' | 'no' | 'yes')
ALTER TABLE upload_tasks ADD COLUMN altered_content TEXT NOT NULL DEFAULT 'unset';
