# Automatic Folder Monitoring Guide — YT Batch Studio

## 1. Overview & Safety Workflow

YT Batch Studio includes a cross-platform `FolderWatcherService` integrated with Rust Core (`watch_folders`, `watched_file_events`) via JSON Lines IPC. Each monitored directory is explicitly assigned to a single target YouTube channel so imported media, matched TXT captions, and matched thumbnails never leak across channels.

**Default Automation Workflow:**

```
WATCH  ──▶  IMPORT  ──▶  REVIEW  ──▶  QUEUE
```

- By default (`automation_policy = watch_import_review`), newly detected videos are imported with SHA-256 deduplication, matched TXT descriptions, and matched thumbnails, then marked for operator review (`review_required`) before entering the upload queue.
- Automatic queue insertion (`automation_policy = auto_queue`) must be explicitly enabled per watch folder and still enforces channel upload policies (including approved description & thumbnail requirements and channel concurrency limits).

> [!IMPORTANT]
> Local folder monitoring and background upload execution run **only while the YT Batch Studio desktop application and computer are running**. No persistent OS background daemon (Windows Service or macOS `launchd` agent) is silently installed.

---

## 2. Supported Formats & Temporary File Filtering

- **Default Allowed Video Extensions:** `mp4`, `mov`, `mkv`, `avi`, `webm` (configurable per folder)
- **Supported Thumbnail Extensions:** `jpg`, `jpeg`, `png`, `webp` (max 2 MiB, verified magic bytes & PNG/JPEG/WEBP dimensions)
- **Automatic Ignored / Temporary Files:**
  - Partial/download extensions: `.part`, `.tmp`, `.crdownload`, `.download`, `.partial`, `.swp`, `.bak`
  - System metadata & hidden files: `.DS_Store`, `Thumbs.db`, `desktop.ini`, dotfiles (`.`), AppleDouble (`._`), Office locks (`~$`)

---

## 3. 15-Step File Detection & Ingestion Pipeline

1. Detect candidate video file in enabled, unpaused watch folder (`GET_WATCH_FOLDERS` / polling scan).
2. Ignore temporary/hidden/unsupported extensions immediately.
3. Track file byte size and `mtime_ns` across scans until size remains unchanged for `stability_seconds` (default `2.0s`, minimum `0.2s`).
4. Confirm file open/read access (rejects partial file copies still locked by encoders/OS transfers without failing the watcher).
5. Submit `INGEST_WATCHED_FILE` to Rust Core (`watch_service`).
6. Rust Core validates the target channel and supported video extension.
7. Rust Core computes **streaming SHA-256** (256 KiB buffer) and checks `videos` for duplicate hashes or paths (`duplicate_skipped` logged on match).
8. Match same-basename `.txt` caption file (when `auto_match_txt` is enabled).
9. Match same-basename thumbnail file (when `auto_match_thumbnail` is enabled) and register validated `thumbnail_assets`.
10. Create persistent Video Library entry (`videos`), associate description/thumbnail metadata, emit `VIDEO_IMPORTED` notification, and record `watched_file_events`.
11. If `automation_policy = auto_queue`, enqueue a `queued` upload task (or log `review_required` if prerequisites such as approved description/thumbnail are pending).

---

## 4. Operational Edge Cases Handled

| Edge Case | Handling Behavior |
| :--- | :--- |
| **Partial file copy / encoder writing** | Held in stabilization tracker until file size + `mtime_ns` stabilize and file read-open succeeds |
| **Temp files (`.tmp`, `.crdownload`, `.part`)** | Filtered out cleanly before stabilization or hashing |
| **Duplicate filesystem events / re-drop** | Deduplicated per scan cycle + Rust Core SHA-256 database deduplication |
| **File deletion** | Detected by comparing active tracked paths; recorded in `watched_file_events` (`deleted`) |
| **File rename** | Old path removed from active tracker (`deleted`/`renamed`), stabilized under new name, SHA-256 dedup prevents duplicate video record |
| **Folder disconnected / unmounted** | Transitions folder status to `disconnected` with `last_error` without crashing UI or other folders |
| **Permission error** | Transitions folder status to `permission_error` and surfaces error message in UI |
| **Pause / Resume & App Restart** | Watch folder configuration, pause flags, and event logs persist in SQLite (`watch_folders`, `watched_file_events`) |

---

## 5. Multi-Channel Configuration Example

| Folder Path | Target Channel | Policy | Stability |
| :--- | :--- | :--- | :--- |
| `D:\YouTube\Channel_A` | Channel Alpha | `watch_import_review` | `2.0s` |
| `D:\YouTube\Channel_B` | Channel Beta | `auto_queue` | `5.0s` |
| `D:\YouTube\Channel_C` | Channel Gamma | `watch_import_review` | `3.0s` |

Manage folders visually under **Folder Monitoring** in the left navigation sidebar (`Add Folder`, `Edit`, `Pause`/`Resume`, `Pause All`/`Resume All`, `Delete`, and live event log).
