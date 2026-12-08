-- Add scheduled Premiere flag to upload_tasks
ALTER TABLE upload_tasks ADD COLUMN set_as_premiere INTEGER NOT NULL DEFAULT 0;
