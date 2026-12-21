<p align="center">
  <img src="apps/desktop/ui/assets/batchpilot_icon.png" alt="BatchPilot Icon" width="96" height="96" />
</p>

<h1 align="center">BatchPilot</h1>

<p align="center">
  <strong>Take control of your every upload.</strong><br />
  Upload many videos to YouTube in one go, across one or more channels. Everything runs on your own computer.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-v1.1.0-6366F1?style=flat-square" alt="Version v1.1.0" />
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

## What's new in v1.1.0

- **A brand-new Batch Upload page** (formerly "Quick Upload"). It now follows three clear steps, just like uploading in YouTube Studio: **Prepare → Visibility → Publish**.
- **A guided tutorial.** The first time you open BatchPilot, a short step-by-step tour shows you where everything is. You can replay it any time with the **Tutorial** button at the top right.
- **Works with YouTube Studio's newer upload screens.** BatchPilot now notices which step YouTube is showing and follows it, instead of assuming the steps never change. If YouTube adds or skips a step, your upload still goes through.
- **New "Altered content" option.** Tell YouTube whether your videos contain AI-made or edited content, right from Batch Upload.
- **A clearer Publish page.** See overall progress, the video being uploaded now, a full queue and a live activity log at a glance. Click a YouTube link to open it, or right-click to copy it.
- **Light and Dark mode are faster and cleaner.** Switching is now instant, and the leftover dark parts in Light mode are fixed.

See the full list in the [release notes](release/RELEASE_NOTES_v1.1.0.md).

---

## What you can do

### ⚡ Batch Upload
1. **Prepare** – Scan a folder. BatchPilot finds your videos and automatically matches their thumbnails, description files (`.txt`) and subtitles (`.srt`). Review everything in the Media Queue, preview any video, rename titles in bulk, and set descriptions, playlists, tags, audience and subtitles for all videos at once. You can still change any single video.
2. **Visibility** – Choose **Private**, **Unlisted**, **Public**, or **Schedule**. When you schedule, pick dates, times, gaps between videos and a daily limit. A small monthly calendar shows what you already have planned.
3. **Publish** – Start the upload and watch it happen. You can pause, resume or stop at any time.

### 🗂️ Several channels, kept apart
- Every channel has its own browser profile, settings and playlists.
- BatchPilot checks that you are signed in to the right channel before uploading.
- Signing in happens in a normal Chrome or Edge window, so Google sign-in, 2-step verification and passkeys all work as usual.

### 📝 Description Template
- Save reusable description templates with placeholders such as the video title, channel name, subtitles and date.
- Preview the result before you use it.

### 🚀 Upload Queue and recovery
- Select many tasks at once with `Shift` or `Ctrl` (`Cmd` on Mac).
- Before a video is marked **Completed**, BatchPilot checks the file, details, visibility, schedule and video ID.
- If something is interrupted, you get screenshots and simple recovery options.

### 📚 Video Library, Watch Folders and Calendar
- **Video Library** – Keep track of your videos, avoid duplicates, and preview videos and subtitles.
- **Watch Folders** – Let BatchPilot keep an eye on a folder and bring in new videos for your review.
- **Publishing Calendar** – See everything planned by month, week, day or list.
- **Upload History** – Search past uploads and export reports as CSV, JSON or HTML.

### 🎨 Comfortable to use
- Switch between **System**, **Light** and **Dark** in **Settings → General**.
- English and Simplified Chinese are both supported.
- Desktop notifications tell you when uploads finish or need your attention.

---

## Install (for most people)

### Windows 10 / 11 (64-bit)
1. Download **`BatchPilot_v1.1.0_windows_x64_setup.exe`** from the [Releases](../../releases) page. You do not need to install Python or anything else.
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
This builds the core engine, runs the privacy check, and creates `release/BatchPilot_v1.1.0_windows_x64_setup.exe`.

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
- [docs/FOLDER_MONITORING.md](docs/FOLDER_MONITORING.md) – Watch Folders
- [release/RELEASE_NOTES_v1.1.0.md](release/RELEASE_NOTES_v1.1.0.md) and [CHANGELOG.md](CHANGELOG.md) – What changed in each version
