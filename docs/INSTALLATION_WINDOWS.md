# Windows Installation Guide — YT Batch Studio (v1.0.0)

## 1. System Requirements

- **OS:** Windows 10 (64-bit) or Windows 11 (x86_64)
- **Disk Space:** ~500 MB for application binaries + Playwright Chromium cache + space for your video library and SQLite backups
- **Browser Engine:** Playwright Chromium (`playwright install chromium`)

---

## 2. Installation Options

### Option A — End-User Installer (`YTBatchStudio-1.0.0-win64-setup-UNSIGNED.exe`)

> [!WARNING]
> **Code-Signing Status:** On builds packaged without an enterprise Authenticode `.pfx` certificate, the setup executable is **UNSIGNED**. Windows SmartScreen may show *"Windows protected your PC"*. Click **More info → Run anyway** when verifying local release builds, or sign first with `packaging\windows\sign_windows.ps1` using a valid certificate before distribution.

**Interactive or Default Per-User Installation:**
- Double-click `YTBatchStudio-1.0.0-win64-setup-UNSIGNED.exe` (or run from PowerShell).
- Default installation path: `%LOCALAPPDATA%\Programs\YTBatchStudio`
- Start Menu shortcut created: `YT Batch Studio`

**Silent Enterprise / Automated Install:**
```powershell
.\dist\windows\YTBatchStudio-1.0.0-win64-setup-UNSIGNED.exe --silent
# Custom install directory (without Start Menu shortcuts):
.\dist\windows\YTBatchStudio-1.0.0-win64-setup-UNSIGNED.exe --silent --install-dir "D:\Apps\YTBatchStudio" --no-shortcuts
```

### Option B — Building From Source

See [DEVELOPMENT.md](../DEVELOPMENT.md) or run the automated Windows release bundler:
```powershell
powershell -ExecutionPolicy Bypass -File .\packaging\windows\build_windows.ps1
```
Output artifacts are placed under `dist\windows\`:
- `YTBatchStudio\YTBatchStudio.exe` (desktop application bundle)
- `YTBatchStudio\_internal\bin\ytbs-core.exe` (Rust Core engine)
- `YTBatchStudio-1.0.0-win64-setup-UNSIGNED.exe` (self-contained installer/upgrader)
- `SHA256SUMS-UNSIGNED.txt`

---

## 3. Data Locations & Upgrades

- **User Data Root (preserved across upgrades & default uninstall):** `%LOCALAPPDATA%\YTBatchStudio\`
  - SQLite database: `%LOCALAPPDATA%\YTBatchStudio\database\yt_batch_studio.db`
  - Pre-migration & manual backups: `%LOCALAPPDATA%\YTBatchStudio\backups\`
  - Isolated per-channel browser profiles: `%LOCALAPPDATA%\YTBatchStudio\profiles\`
  - Exported CSV/JSON/HTML reports: `%LOCALAPPDATA%\YTBatchStudio\reports\`
  - Redacted desktop logs: `%LOCALAPPDATA%\YTBatchStudio\logs\`
- **Upgrading:** Run the new installer into the same installation directory. Binaries (`_internal/`, `bin/`, `YTBatchStudio.exe`) are replaced cleanly while `%LOCALAPPDATA%\YTBatchStudio\` is untouched. Rust Core automatically snapshots a `VACUUM INTO` backup before applying any new SQL migrations.

---

## 4. First-Run Channel Login Setup

1. Launch **YT Batch Studio**.
2. Go to **Channels** → create or edit a channel.
3. Click **Open Browser (Login)** to open that channel's dedicated Chrome/Chromium profile (`profiles/channel_<id>/`) and sign in manually (including 2FA/security verification if prompted).
4. Set the **Expected YouTube Channel ID** (`UC...`) or handle and click **Verify Channel Identity**.

---

## 5. Clean Uninstall

Run **`Uninstall.exe`** in your installation folder (or run via CLI):
```powershell
# Removes binaries & Start Menu shortcut while preserving %LOCALAPPDATA%\YTBatchStudio
"%LOCALAPPDATA%\Programs\YTBatchStudio\Uninstall.exe" --uninstall --silent

# Full purge (also deletes SQLite DB, browser profiles, logs, and reports)
"%LOCALAPPDATA%\Programs\YTBatchStudio\Uninstall.exe" --uninstall --silent --purge-data
```

---

## 6. Runtime Note on Background Monitoring

Local folder monitoring, scheduled publication dispatch ticks, and queued uploads execute **only while YT Batch Studio and Windows are running** (no hidden Windows Service is registered).
