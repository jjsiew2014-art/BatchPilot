# BatchPilot v1.0.3 Release Notes

**Release Date:** 2026-12-07  
**Target Platform:** Windows 10 / 11 (x64)  
**Installer:** `BatchPilot_v1.0.3_setup.exe`

---

## What's Fixed

**BatchPilot v1.0.3** overhauls the global duplicate video detection mechanism to eliminate false-positive duplicate warnings—especially when reusing the same video folder after importing, cancelling, or uploading videos to other channels—and fixes Batch Rename template variable propagation (`{{ fixed_prefix_01 }}` and `#{{ fixed_prefix_02 }}`) in rendered descriptions.

### 1. Channel-Scoped Duplicate Detection (Separating Library Presence from Uploaded State)
- **No More False "Duplicate" on Unuploaded Videos**: Previously, Quick Upload marked any video found in the local `videos` library table as `DUPLICATE`—even if it had only been imported into Video Library, scanned by a Watch Folder, cancelled, failed, or tested in simulated mode.
- **Per-Channel Upload & Queue Tracking**: `SCAN_QUICK_UPLOAD_FOLDER` now accepts the active `channel_id` and joins against `upload_tasks` and `scheduled_publications` (strictly excluding `is_simulated = 1`, `failed`, and `cancelled` entries).
  - Videos **already uploaded** or **currently queued/scheduled** on the selected channel are clearly marked as **`Uploaded`** or **`In Queue`**.
  - Videos that only exist in the local Video Library, were uploaded only to **other channels**, or previously **failed/cancelled** remain **`READY`** and selected by default.
- **Instant Channel-Switch Re-evaluation**: Switching the target channel in Quick Upload now invokes `CHECK_QUICK_UPLOAD_CHANNEL_DUPLICATES` to refresh per-channel duplicate badges and selection states immediately without re-scanning disk files.

### 2. Dynamic In-Batch Duplicate Handling & Stable Item Keys
- **Dynamic Selection Deduplication**: Within-folder duplicate detection (`compute_selected_duplicate_keys`) now evaluates only the currently **selected** items. Deselecting one copy in Quick Upload immediately clears the duplicate block on the remaining copy so it can be uploaded without enabling `Allow Re-upload`.
- **Stable `item_key` Across Rescans**: Changed Quick Upload `item_key` from index-based (`<stem>#<idx>`) to the canonical `video_path`, preventing user selections and overrides from shifting when files are added or removed between folder rescans.

### 3. Database, Task, Scheduler & Watch Folder Duplicate Fixes
- **SHA-256 + Nonce Release for Re-uploads & Retries (Migration 014)**:
  - Added `idx_videos_file_size` and `idx_upload_tasks_channel_stage_sim` indexes for faster candidate lookups.
  - Updated `task_repo::find_active_duplicate` and `scheduler::repo::has_active_duplicate` to match both `video_id` and `videos.sha256` (preventing duplicate uploads via copied/renamed paths) while ignoring `failed`, `cancelled`, and simulated tasks.
  - Automatically releases `reupload_nonce` when tasks transition to `failed` or `cancelled`, eliminating `UNIQUE(video_id, channel_id, reupload_nonce)` constraint errors on retry.
- **In-Place Refresh for Overwritten Video Files**: When a video file at an existing `file_path` is re-exported or overwritten on disk, `video_service`, `quick_upload/service`, and `watch_service` now detect the changed size/SHA-256 and update the existing record in place instead of reusing stale hashes.
- **Pre-Validation Before Library Import & Cross-Channel Watch Folders**:
  - Quick Upload batch submission now validates thumbnails and non-empty descriptions before inserting rows into `videos`.
  - Folder Watcher (`ingest_watched_file`) now checks per-channel active status when encountering an existing `sha256`, allowing `auto_queue` watch folders on distinct channels to reuse the existing library video instead of skipping it.

### 4. Fixed Batch Rename `{{ fixed_prefix_01 }}` & `#{{ fixed_prefix_02 }}` Rendering Empty in Descriptions
- **Preserve Affixes Across Subsequent Batch Renames**: Running Batch Rename a second time (e.g., to remove text, strip leading numbers, or set `Fixed Prefix 02` without re-entering `Fixed Prefix 01`) no longer overwrites previously set `fixed_prefix_01`, `fixed_prefix_02`, or `fixed_suffix` values with empty strings.
- **Auto-Focus Updated Item for Preview & Inspector**: When Batch Rename (`Selected videos only`) runs while the currently focused row is unselected, Quick Upload automatically focuses the first updated video so the Description Template preview and Inspector immediately display the rendered `{{ fixed_prefix_01 }}` and `#{{ fixed_prefix_02 }}` values.
- **Re-Render Auto-Filled Template Descriptions**: Items previously populated via **"Fill Missing with Template"** now automatically re-render their `description_override` when Batch Rename updates `fixed_prefix_01`, `fixed_prefix_02`, or `fixed_suffix`.

---

## Installation / Upgrade (Windows 10 / 11 x64)
1. Ensure **Google Chrome** or **Microsoft Edge** is installed.
2. Download and run **`BatchPilot_v1.0.3_setup.exe`**.
3. Follow the installer prompts to install or upgrade in-place (existing settings, channels, and database under `%LOCALAPPDATA%\YTBatchStudio\` are preserved).
