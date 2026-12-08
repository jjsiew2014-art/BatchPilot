<p align="center">
  <img src="apps/desktop/ui/assets/batchpilot_icon.png" alt="BatchPilot Icon" width="96" height="96" />
</p>

<h1 align="center">BatchPilot</h1>

<p align="center">
  <strong>Take control of your every upload.</strong><br />
  A local-first, multi-channel YouTube batch publishing studio powered by Rust + PySide6 + Playwright.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-v1.0.4-6366F1?style=flat-square" alt="Version v1.0.4" />
  <img src="https://img.shields.io/badge/platform-Windows%2010%2F11%20x64%20%7C%20macOS%20ARM64-0EA5E9?style=flat-square" alt="Platforms" />
  <img src="https://img.shields.io/badge/core-Rust%20%2B%20SQLite%20(WAL)-F97316?style=flat-square" alt="Rust Core" />
  <img src="https://img.shields.io/badge/UI-PySide6%20(Light%20%2F%20Dark%20%2F%20System)-10B981?style=flat-square" alt="PySide6 UI" />
</p>

---

## Overview

**BatchPilot** is a local-first desktop application designed for creators and teams managing multiple YouTube channels at scale. It combines a high-speed **Rust** core engine (SQLite persistence, streaming SHA-256 deduplication, timezone-aware scheduling, and recovery state machines) with a modern **PySide6** desktop interface and **Playwright** browser automation—running 100% locally on your machine with zero cloud lock-in.

> **Compliance & Privacy Posture**
> - Uses isolated per-channel browser profiles with standard **Google Chrome / Microsoft Edge** (or Playwright Chromium) — **no** stealth plugins, fingerprint spoofing, proxy rotation, or CAPTCHA/2FA bypasses.
> - Passwords, cookies, and API keys are **never** stored in SQLite or log files (API keys use the OS Keyring; browser sessions remain strictly inside per-channel OS app-data folders).
> - Automated pre-release privacy gates (`packaging/privacy_audit.py`) block personal or runtime artifacts from ever entering release builds.

<p align="center">
  <img src="Screenshot_app_v1.0.0.png" alt="BatchPilot v1.0.0 Desktop Interface" width="100%" />
</p>

---

## Key Features

### ⚡ Quick Upload (Batch Publishing Workspace)
- **Folder Scan & Smart Matching**: Scan local folders for videos (`.mp4`, `.mov`, `.mkv`, `.avi`, `.webm`) with automatic sidecar `.txt` caption, `.srt` subtitle, and thumbnail matching.
- **Batch Title Renaming**: Built-in **Batch Rename** dialog supporting Fixed Prefix 01/02, Fixed Suffix, Find/Replace (with regex), and leading track-number stripping with live preview (without modifying filenames on disk).
- **Flexible Descriptions**: Choose between a **Description Template**, **TXT Caption**, or **Manual** per-video overrides—all visible and editable in the Video Inspector.
- **Channel Playlists & Metadata**: Sync playlists directly from YouTube Studio, assign playlists per batch, configure Audience (`Made for Kids` / `Not Made for Kids`), Tags, and Subtitles.
- **Smart Scheduling**: Publish immediately (`Private`, `Unlisted`, `Public`) or schedule across date ranges, daily quotas, intervals, and timezones with automatic DST handling—all synchronized to the **Publishing Calendar**.

### 🗂️ Multi-Channel Isolation & Management
- **Strict Channel Isolation**: Each YouTube channel gets its own isolated browser profile directory, upload settings, verification identity (`UC...` channel ID & handle check before upload), and playlist cache.
- **One-Click Native Sign-In**: Launch a clean, non-automated system Chrome/Edge window for seamless Google Sign-In, 2FA, and Passkey login.

### 📝 Description Studio (Jinja2 Templates)
- Create, validate, and version reusable **Jinja2** description templates with live sample preview and one-click variable chips (`{{ title }}`, `{{ clean_title }}`, `{{ fixed_prefix_01 }}`, `{{ fixed_prefix_02 }}`, `{{ fixed_suffix }}`, `{{ srt }}`, `{{ filename }}`, `{{ channel_name }}`, `{{ upload_date }}`, `{{ year }}`).

### 🚀 Upload Queue & Recovery
- **Multi-Select Batch Operations**: Supports `Shift` range selection and `Ctrl` / `Cmd` multi-selection across **Video Queue**, **Video Library**, **Upload Queue**, and **Upload History**.
- **Upload Selected & Remove Selected**: Batch upload multiple queued tasks belonging to the same channel in a single Studio session, or remove multiple tasks at once. Already-uploaded tasks automatically guard against accidental re-upload.
- **5-Axis Upload Verification & Safe Recovery**: Verifies file upload, metadata, visibility, schedule, and video ID before marking an upload `Completed`; includes diagnostic screenshots and recovery actions for interrupted runs.

### 📚 Video Library, Watch Folders & Calendar
- **Video Library**: Streaming 256 KiB SHA-256 deduplication, built-in video & caption preview, and **Watch Folders** (`WATCH -> IMPORT -> REVIEW -> QUEUE`).
- **Publishing Calendar**: Month, Week, Day, and List views synchronized with scheduled uploads.
- **Upload History**: Searchable audit log with full-width responsive layout and CSV / JSON / HTML report exports.

### 🎨 Modern Desktop Experience
- **Appearance Modes**: Instant switching between **System**, **Light**, and **Dark** themes in **Settings → General**.
- **Native Desktop Notifications**: Non-blocking Windows Toast & macOS native notifications with the **BatchPilot** app icon and configurable event triggers.

---

## Architecture

| Layer | Directory | Tech Stack | Responsibilities |
| :--- | :--- | :--- | :--- |
| **Core Engine** | `core/rust/` | Rust, Tokio, SQLx, SQLite (WAL), `chrono-tz`, SHA-2 | Authoritative SQLite state, schema migrations + automatic backups, streaming SHA-256, scheduling conflict engine, 15-stage upload state machine, JSON Lines IPC |
| **Desktop UI** | `apps/desktop/` | Python, PySide6 (Qt 6), QSS Theme Manager | 9-page desktop workspace (Dashboard, Quick Upload, Channels, Description Template, Video Library, Upload Queue, Publishing Calendar, Upload History, Settings) |
| **Workers** | `workers/python/` | Python 3.12–3.14, Playwright, Jinja2, Pydantic, Keyring | YouTube Studio Playwright automation, channel identity verification, playlist sync, folder watcher, native notifications, report exporter |
| **Packaging** | `packaging/` | PyInstaller, PowerShell / Bash, `privacy_audit.py` | Standalone Windows `.exe` installer & macOS `.dmg` builder with strict pre-archive privacy gates |

---

## Installation (End Users)

### Windows 10 / 11 (x64)
1. Download **`BatchPilot_v1.0.4_setup.exe`** from the [GitHub Releases](../../releases) page (no Python, Rust, or Node installation required).
2. Run the installer — BatchPilot installs to `%LOCALAPPDATA%\Programs\YTBatchStudio` and creates a Start Menu shortcut.
3. All your local database, channel profiles, and logs are stored safely in `%LOCALAPPDATA%\YTBatchStudio` and preserved across upgrades.
4. Make sure **Google Chrome** or **Microsoft Edge** is installed on your machine for YouTube Studio automation.

> See [docs/INSTALLATION_WINDOWS.md](docs/INSTALLATION_WINDOWS.md) and [docs/INSTALLATION_MACOS.md](docs/INSTALLATION_MACOS.md) for detailed installation, upgrade, and uninstall instructions.

---

## Development Setup

### Prerequisites
- **Python 3.12+** (tested on 3.12–3.14)
- **Rust Toolchain** (`cargo`, `rustc` stable)
- **Google Chrome** or **Microsoft Edge** (plus Playwright Chromium for headless tests)

### Windows Quick Start
```powershell
# 1. Setup virtual environment, Python deps, and Rust Core
.\scripts\setup_dev.ps1

# 2. Launch BatchPilot from source
.\scripts\run_desktop.ps1
# Or double-click launch_yt_batch_studio.bat
```

### macOS (Apple Silicon / Intel) Quick Start
```bash
./scripts/setup_dev.sh
./scripts/run_desktop.sh
```

### Build Windows Standalone Installer
```powershell
powershell -ExecutionPolicy Bypass -File packaging\windows\build_windows.ps1
```
This compiles `ytbs-core.exe` in release mode, runs `packaging/privacy_audit.py` to guarantee zero personal data is bundled, and outputs `release/BatchPilot_v1.0.4_setup.exe`.

### Running Tests
```powershell
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -c workers\python\pyproject.toml tests\security\test_security_controls.py
.\.venv\Scripts\python.exe -m pytest -c workers\python\pyproject.toml tests\integration\test_phase5_ui_qt.py
```
See [docs/TESTING_GUIDE.md](docs/TESTING_GUIDE.md) for the complete test matrix.

---

## Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md) — Multi-process architecture & security boundaries
- [DATABASE.md](DATABASE.md) & [docs/DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md) — SQLite schema, migrations, and backups
- [IPC_PROTOCOL.md](IPC_PROTOCOL.md) — JSON Lines IPC specification
- [DEVELOPMENT.md](DEVELOPMENT.md) — Developer toolchain setup
- [docs/UPLOAD_WORKFLOW.md](docs/UPLOAD_WORKFLOW.md) — Upload lifecycle & 5-axis verification gate
- [docs/RECOVERY_GUIDE.md](docs/RECOVERY_GUIDE.md) — Diagnostics & safe recovery actions
- [docs/FOLDER_MONITORING.md](docs/FOLDER_MONITORING.md) — Automated Watch Folders
- [release/RELEASE_NOTES_v1.0.4.md](release/RELEASE_NOTES_v1.0.4.md) & [CHANGELOG.md](CHANGELOG.md) — Release notes & changelog
