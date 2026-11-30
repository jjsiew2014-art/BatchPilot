# Configuration Reference — YT Batch Studio (v1.0.0)

## 1. Environment Variables

| Variable | Purpose | Default |
| :--- | :--- | :--- |
| `YTBS_DATA_DIR` | Override the root application data directory (SQLite DB, backups, profiles, logs, reports) | Windows: `%LOCALAPPDATA%\YTBatchStudio`<br>macOS: `~/Library/Application Support/YTBatchStudio` |
| `YTBS_CORE_BIN` | Override path to `ytbs-core` / `ytbs-core.exe` binary | Auto-resolved (`bin/` in packaged app, `target/release/` or `target/debug/` in dev) |
| `YTBS_RUN_REAL_YOUTUBE_SMOKE` | Set `1` to enable the opt-in private YouTube Studio smoke test | Unset (`skipped` by default) |
| `YTBS_LARGE_FILE_SIZES_MB` | Comma-separated MB sizes for large-file stress test (`test_large_file_handling.py`) | `"100"` (`"100,1024,5120,10240"` for full benchmark) |
| `QT_QPA_PLATFORM` | Qt platform plugin override (set `offscreen` in headless CI/testing) | Native (`windows` / `cocoa`) |

---

## 2. Per-Channel Settings (`Channels` UI & `channel_upload_settings`)

- **Default Visibility:** `private` | `unlisted` | `public` | `scheduled`
- **Default Audience:** `unset` | `not_made_for_kids` | `made_for_kids`
- **Default Playlist & Tags:** Per-channel defaults applied to new tasks
- **Default Description Template:** Links a channel's default template ID (strictly isolated per channel)
- **Thumbnail Policy:** `optional` | `required`
- **Upload Concurrency (`upload_concurrency`):** Safe per-channel upload limit (`1`–`8`, default `1`, enforced by Rust Core in `CREATE_UPLOAD_TASK_V4` & `START_UPLOAD_TASK`)
- **Confirmation Mode:**
  - `manual_confirmation` *(default)* — Pauses every upload at `awaiting_confirmation` until operator approves Publish/Schedule
  - `automated_after_explicit_opt_in` — Requires explicit opt-in acknowledgment persisted with UTC timestamp `unattended_opt_in_at`
- **Expected YouTube Identity:** Target `UC...` Channel ID and `@handle` verified live before file selection on every upload

---

## 3. Application Settings (`Settings` UI & `settings` table)

> [!NOTE]
> Rust Core rejects storing sensitive keys (`password`, `cookie`, `secret`, `api_key`, `access_token`, `refresh_token`, `private_key`, etc.) in SQLite (`SECURITY_VIOLATION`). AI API keys live exclusively in the OS Credential Manager / macOS Keychain via `CredentialStore`.

- **Reports Output Directory:** User-configurable directory where CSV, JSON, and HTML manual and scheduled reports are exported.
- **Browser Concurrency & Active Browsers:** Configured in Settings / `BrowserResourceManager` (default `max_concurrent_uploads = 1`, `max_active_browsers = 2`).
- **System Notifications (`notification_preferences`):**
  - Master toggle (`enabled`), OS banner toggle (`desktop_enabled`), sound flag (`sound_enabled`)
  - Per-event toggles for all 10 events: `new_video_imported`, `description_matched`, `upload_started`, `upload_completed`, `video_published`, `upload_failed`, `authentication_required`, `manual_attention_required`, `recovery_completed`, `report_generated`

---

## 4. Folder Monitoring Configuration (`watch_folders`)

- **Channel Assignment:** Strictly 1:1 per watch folder row (`channel_id`)
- **Video Extensions:** Default `["mp4", "mov", "mkv", "avi", "webm"]`
- **Thumbnail Extensions:** Default `["jpg", "jpeg", "png", "webp"]`
- **File Copy Stabilization (`stability_seconds`):** Default `2.0s` (minimum `0.2s`)
- **Auto-Match Toggles:** `auto_match_txt`, `auto_match_thumbnail`
- **Automation Policy:** `watch_import_review` *(default safe manual review)* or `auto_queue` *(explicit opt-in)*
- **Pause/Enable Controls:** Global (`PAUSE_ALL_WATCHERS` / `RESUME_ALL_WATCHERS`) and per-folder pause/enable

---

## 5. Automated Reporting Jobs (`report_jobs`)

Supported report types (100% backed by SQLite records, zero invented analytics):
- `daily_upload`
- `weekly_upload`
- `monthly_upload`
- `channel_activity`
- `failed_uploads`
- `recovery`

Cadences: `manual`, `daily`, `weekly`, `monthly`. Formats: `csv`, `json`, `html`.
