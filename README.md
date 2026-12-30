<p align="center">
  <img src="apps/desktop/ui/assets/batchpilot_icon.png" alt="BatchPilot Icon" width="96" height="96" />
</p>

<h1 align="center">BatchPilot</h1>

<p align="center">
  <strong>Take control of your every upload.</strong><br />
  Upload many videos to YouTube in one go, across one or more channels. Everything runs on your own computer.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-v1.1.3-6366F1?style=flat-square" alt="Version v1.1.3" />
  <img src="https://img.shields.io/badge/platform-Windows%2010%2F11%20x64%20%7C%20macOS%20ARM64-0EA5E9?style=flat-square" alt="Platforms" />
  <img src="https://img.shields.io/badge/theme-Light%20%2F%20Dark%20%2F%20System-10B981?style=flat-square" alt="Themes" />
</p>

---

## What is BatchPilot?

**BatchPilot** is a desktop app for creators and teams who publish a lot of videos on YouTube. Pick a folder, check your titles, descriptions, thumbnails and subtitles, choose when each video goes live, and let BatchPilot do the uploading for you.

Your videos, settings and sign-in sessions stay on your computer. There is no BatchPilot cloud account.

> **Privacy and safety**
> - BatchPilot opens your normal **Google Chrome** or **Microsoft Edge**. It does not hide itself, fake your identity, or get around CAPTCHA or 2-step verification. You sign in yourself.
> - Each channel has its own separate browser profile, so channels never mix.
> - Passwords and cookies are never saved in BatchPilot's database or log files.
> - Every release is automatically checked to make sure no personal data is included.

<p align="center">
  <img src="Screenshot_app_v1.0.0.png" alt="BatchPilot Desktop Interface" width="100%" />
</p>

---

## What's new in v1.1.3

- **Edit videos right inside Upload Queue.** You no longer have to delete a task and start over when you spot a typo or want to change a thumbnail, playlist, or publish time. Double-click any queued video (or use **Edit…**, **Edit Details**, or right-click) to update its title, description, tags, playlists, audience, AI disclosure, thumbnail, subtitles, visibility, or schedule before uploading.
- **Batch Edit multiple queued videos at once.** Select two or more queued tasks and click **Batch Edit…** to change only the items you tick—such as visibility, schedule, playlists, tags, description, audience, or AI disclosure—without touching each video's own title or thumbnail.
- **Automatic Calendar sync.** If a queued video is already on your Publishing Calendar, updating its title, channel, visibility, or publish time keeps the calendar in sync automatically.
- **Clearer details in the side panel.** The Upload Queue side panel now shows each video's **Playlists**, **Tags**, and **Thumbnail / Subtitle** status at a glance.
- **Safe editing and easy retries.** Videos that are already uploading or finished are protected from accidental edits, and failed or cancelled tasks can be fixed and reset back to **Queued** in one step.

See the full list in the [release notes](release/RELEASE_NOTES_v1.1.3.md).

---

## What you can do

### ⚡ Batch Upload
1. **Prepare** – Scan a folder. BatchPilot finds your videos and automatically matches their thumbnails, description files (`.txt`) and subtitles (`.srt`). Review everything in the Media Queue with automatic video-frame thumbnails, preview any video, rename titles in bulk, and set descriptions, playlists, tags, audience, AI disclosure and subtitles for all videos at once. You can still change any single video.
2. **Visibility** – Choose **Private**, **Unlisted**, **Public**, or **Schedule**. When you schedule, pick dates, times, time zones, gaps between videos and a daily limit. A small monthly calendar shows what you already have planned.
3. **Publish** – Start the upload and watch it happen with real-time progress, live activity logs and clickable YouTube links. You can pause, resume or stop at any time.

### 🗂️ Several channels, kept apart
- Manage all your channels from a clean overview with search, filter, sort and summary cards.
- Every channel has its own browser profile, avatar, settings and playlists.
- Signing in happens in a normal Chrome or Edge window, so Google sign-in, 2-step verification and passkeys all work as usual.

### 📝 Description Template
- Save reusable description templates with placeholders such as the video title, channel name, subtitles and date.
- Preview the result before you use it.

### 🚀 Upload Queue, History & Calendar
- **Upload Queue** – Review, edit, and batch-edit pending videos with thumbnails, channel avatars, quick summaries, and collapsible recovery options. Select multiple tasks with `Shift` or `Ctrl` (`Cmd` on Mac).
- **Publishing Calendar** – See everything planned by month, week, day or list.
- **Upload History** – Search past uploads by title, channel, date or video ID, inspect the 7-step timeline and screenshots, and export reports as CSV, JSON or HTML.

### 🎨 Comfortable to use
- Switch between **System**, **Light** and **Dark** in **Settings → General & Engine**.
- English and Simplified Chinese are both supported.
- Desktop notifications tell you when uploads finish or need your attention.

---

## Install (for most people)

### Windows 10 / 11 (64-bit)
1. Download **`BatchPilot_v1.1.3_windows_x64_setup.exe`** from the [Releases](../../releases) page. You do not need to install Python or anything else.
2. Run the installer. BatchPilot is added to your Start Menu.
3. Your data (channels, settings, history) is kept in `%LOCALAPPDATA%\YTBatchStudio` and is kept when you update.
4. Make sure **Google Chrome** or **Microsoft Edge** is installed.

> More help: [docs/INSTALLATION_WINDOWS.md](docs/INSTALLATION_WINDOWS.md) and [docs/INSTALLATION_MACOS.md](docs/INSTALLATION_MACOS.md).

---

## For developers

### How it is built

| Part | Folder | Made with | What it does |
| :--- | :--- | :--- | :--- |
| **Core engine** | `core/rust/` | Rust, SQLite | Stores your data, checks for duplicates, plans schedules and tracks each upload's progress |
| **Desktop app** | `apps/desktop/` | Python, PySide6 | The windows, pages and themes you see |
| **Workers** | `workers/python/` | Python, Playwright | Drives YouTube Studio, verifies channels, syncs playlists, sends notifications |
| **Packaging** | `packaging/` | PyInstaller | Builds the installer and runs the privacy check |

### Run from source
You need **Python 3.12+**, the **Rust toolchain**, and **Chrome** or **Edge**.

**Windows**
```powershell
.\scripts\setup_dev.ps1      # first-time setup
.\scripts\run_desktop.ps1    # start BatchPilot (or double-click launch_BatchPilot.bat)
```

**macOS**
```bash
./scripts/setup_dev.sh
./scripts/run_desktop.sh
```

### Build the Windows installer
```powershell
powershell -ExecutionPolicy Bypass -File packaging\windows\build_windows.ps1
```
This builds the core engine, runs the privacy check, and creates `release/BatchPilot_v1.1.3_windows_x64_setup.exe`.

### Run the tests
```powershell
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -c workers\python\pyproject.toml tests\integration\test_quick_upload_redesign.py
.\.venv\Scripts\python.exe -m pytest -c workers\python\pyproject.toml tests\integration\test_quick_upload_e2e.py
```
Run test files one at a time. See [docs/TESTING_GUIDE.md](docs/TESTING_GUIDE.md) for the full list.

---

## More reading

- [ARCHITECTURE.md](ARCHITECTURE.md) – How the parts fit together
- [DATABASE.md](DATABASE.md) and [docs/DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md) – Data storage and backups
- [IPC_PROTOCOL.md](IPC_PROTOCOL.md) – How the app and core engine talk
- [DEVELOPMENT.md](DEVELOPMENT.md) – Setting up for development
- [docs/UPLOAD_WORKFLOW.md](docs/UPLOAD_WORKFLOW.md) – How an upload works step by step
- [docs/RECOVERY_GUIDE.md](docs/RECOVERY_GUIDE.md) – Fixing interrupted uploads
- [release/RELEASE_NOTES_v1.1.1.md](release/RELEASE_NOTES_v1.1.1.md) and [CHANGELOG.md](CHANGELOG.md) – What changed in each version
