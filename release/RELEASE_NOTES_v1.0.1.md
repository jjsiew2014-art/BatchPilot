# BatchPilot v1.0.1 Release Notes

**Release Date:** 2026-12-02  
**Target Platform:** Windows 10 / 11 (x64)  
**Installer:** `BatchPilot_v1.0.1_setup.exe`

---

## What's Fixed & Improved

**BatchPilot v1.0.1** is a maintenance and performance release focused on **high-speed folder scanning on low-spec PCs** and **accurate status and validation reporting in Publishing Calendar**.

### 1. Quick Upload Folder Scanning Optimization (Faster & Low-Spec Friendly)
- **Size-Grouped Lazy SHA-256 Hashing**: During folder scans, file sizes are checked against the database and other files in the batch first. Videos with unique sizes and no library collisions skip full-file SHA-256 disk reads completely; only size-colliding large files perform a lightweight 128 KiB (head + tail) quick fingerprint check before escalating to a full SHA-256 hash.
- **Pure-Rust MP4/MOV Header Parser**: Added `extract_mp4_mov_metadata_fast`, which skips `mdat` payloads and parses `moov/mvhd` and `tkhd` (including 90°/270° vertical rotation matrices for Shorts detection) in `< 1 ms` per file without spawning `ffprobe.exe` subprocesses. `ffprobe` is only used as a fallback for other containers (`.mkv`, `.webm`, `.avi`).
- **Adaptive Concurrency & In-Memory Scan Cache**: Bounded per-video inspection concurrency to `1..3` workers (`clamp(cpus / 2, 1, 3)`) to prevent CPU and HDD thrashing on low-end machines, and added an in-memory scan cache for near-instant rescans.
- **Non-Blocking Async Thumbnail Decoding**: Moved batch table thumbnail decoding to a background thread pool (`_ThumbBatchDecodeRunnable`, 8 thumbnails per batch) with generation cancellation and scaled `QImageReader` decoding in the Inspector, eliminating UI stutters on large folders.

### 2. Publishing Calendar Status & Validation Fixes
- **Completed Uploads (`handed_off`) Prioritize Green State**: Fixed an issue where successfully uploaded videos (`handed_off`) were still highlighted in yellow (`#F0AD55`) due to pre-upload `Val: WARNING` priority. Completed uploads now render in green (`#38C998`) across calendar cards and list badges.
- **Fixed Case-Sensitive Issue Filtering in Details Pane**: Fixed a bug in `_render_selected_issues` where lowercase `"warning"` / `"blocked"` checks hid Rust's uppercase `"WARNING"` / `"BLOCKED"` validation messages.
- **Eliminated False `CAPTION_MISSING` Warnings & Synced Completion State**: Videos with an approved per-channel description (including Quick Upload TXT, Template, and Approved modes) no longer trigger false `CAPTION_MISSING` warnings. Upon upload completion (`handed_off`), `validation_status` is automatically updated to `pass` and stale pre-upload validation/conflict records are cleared.

---

## Installation / Upgrade (Windows 10 / 11 x64)
1. Ensure **Google Chrome** or **Microsoft Edge** is installed.
2. Download and run **`BatchPilot_v1.0.1_setup.exe`**.
3. Follow the installer prompts to install or upgrade in-place (existing settings, channels, and database under `%LOCALAPPDATA%\YTBatchStudio\` are preserved).
