# BatchPilot v1.0.0 Release Notes

**Release Date:** 2026-11-30  
**Target Platform:** Windows 10 / 11 (x64)  
**Installer:** `BatchPilot_v1.0.0_setup.exe`

---

## Highlights

**BatchPilot v1.0.0** is the inaugural public release of the local-first, multi-channel YouTube batch publishing studio—combining a high-speed **Rust** core engine with a **PySide6** desktop UI and isolated **Playwright** YouTube Studio automation.

### Core Capabilities
- **Quick Upload Workspace**: Batch scan folders, auto-match `.txt` captions, `.srt` subtitles, and thumbnails, batch-rename titles with live preview, and configure per-video metadata or template-driven descriptions.
- **Multi-Channel Isolation**: Dedicated browser profile directories per YouTube channel with native Chrome/Edge sign-in support and pre-upload channel identity verification.
- **Description Studio (Jinja2)**: Reusable template manager with live syntax validation, sample preview, and one-click variable chips (`{{ title }}`, `{{ clean_title }}`, `{{ fixed_prefix_01 }}`, `{{ fixed_prefix_02 }}`, `{{ fixed_suffix }}`, `{{ srt }}`, `{{ filename }}`, `{{ channel_name }}`, `{{ upload_date }}`, `{{ year }}`).
- **Smart Scheduler & Publishing Calendar**: Timezone- and DST-aware scheduling across channels with conflict detection and Month / Week / Day / List calendar views.
- **Upload Queue & Safe Recovery**:
  - `Shift` range selection and `Ctrl` / `Cmd` multi-selection across **Video Queue**, **Video Library**, **Upload Queue**, and **Upload History**.
  - **Upload Selected** (same-channel batch upload) and **Remove Selected** (batch task removal), with automatic protection against re-uploading already completed/verified videos.
  - 5-axis post-upload verification, diagnostic screenshots on failures, and resilient playlist selection in YouTube Studio.
- **Video Library & Watch Folders**: Streaming SHA-256 deduplication, built-in video/caption preview, and automated folder monitoring.
- **Appearance & Native Notifications**: Instant **System / Light / Dark** theme switching under **Settings → General**, plus native desktop toast notifications displaying the BatchPilot icon and name.

---

## Privacy & Portability
- **Zero Bundled Personal Data**: Automated build-time privacy checks (`packaging/privacy_audit.py`) verify that the release package contains zero databases, logs, credentials, or browser profiles.
- **Self-Contained Runtime**: Bundles the compiled Rust Core (`ytbs-core.exe`), Python runtime, PySide6 (including `QtMultimedia` for video preview), and Playwright drivers—no Python, Rust, or Node installation required on target machines.
- **User Data Separation**: All local data is stored in `%LOCALAPPDATA%\YTBatchStudio\` and preserved across upgrades and standard uninstalls.

---

## Installation (Windows 10 / 11 x64)
1. Ensure **Google Chrome** or **Microsoft Edge** is installed.
2. Download and run **`BatchPilot_v1.0.0_setup.exe`**.
3. Follow the installer prompts (installs to `%LOCALAPPDATA%\Programs\YTBatchStudio` and adds a Start Menu shortcut).
4. Launch **BatchPilot** from the Start Menu.
