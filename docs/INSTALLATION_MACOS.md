# macOS Installation Guide — YT Batch Studio (Apple Silicon ARM64, v1.0.0)

> [!WARNING]
> **Build Verification Status on Current Release Host:** The macOS Apple Silicon (`arm64` / `aarch64-apple-darwin`) build and code-signing scripts in [packaging/macos/](../packaging/macos/) were authored for Apple Silicon hosts and **could NOT be executed or verified on this Windows x86_64 release machine** (`BLOCKED / NOT RUN`). Execute the steps below natively on an Apple Silicon Mac (macOS 13+) with Xcode Command Line Tools before distributing a macOS `.dmg`.

---

## 1. System Requirements (Target Platform)

- **Hardware:** Apple Silicon Mac (`M1` / `M2` / `M3` / `M4` `arm64`)
- **OS:** macOS 13.0 (Ventura) or newer
- **Toolchain (for building/packaging from source):**
  - Xcode Command Line Tools (`xcode-select --install`)
  - Rust stable toolchain with `aarch64-apple-darwin` target (`rustup target add aarch64-apple-darwin`)
  - Python 3.12–3.14 (ARM64) with PySide6, Playwright (`playwright install chromium`), PyInstaller

---

## 2. Building the Native ARM64 App Bundle & DMG (On macOS)

From the repository root on Apple Silicon:
```bash
chmod +x packaging/macos/*.sh
./packaging/macos/build_macos_arm64.sh
```
This script:
1. Compiles `ytbs-core` natively for `aarch64-apple-darwin` (`--release`) and checks `lipo -info`.
2. Packages `YTBatchStudio.app` via PyInstaller (`--target-architecture arm64`, bundle ID `com.ytbatchstudio.desktop`, [Info.plist](../packaging/macos/Info.plist)) embedding `Contents/MacOS/bin/ytbs-core`.
3. Builds `dist/macos-arm64/YTBatchStudio-1.0.0-arm64-UNSIGNED.dmg` and `.sha256` checksum.

### Code Signing & Apple Notarization (Requires Apple Developer ID)

```bash
export APPLE_DEVELOPER_IDENTITY="Developer ID Application: Your Org (TEAMID)"
export APPLE_NOTARY_PROFILE="your-notarytool-profile"
./packaging/macos/sign_and_notarize_macos.sh
```
Applies hardened runtime with [entitlements.plist](../packaging/macos/entitlements.plist), deep-signs `YTBatchStudio.app`, creates & signs the DMG, submits via `xcrun notarytool submit --wait`, staples with `xcrun stapler staple`, and verifies Gatekeeper via `spctl`.

---

## 3. Installing & Running

1. Open the `.dmg` and drag **`YTBatchStudio.app`** into **`/Applications`**.
2. Install Playwright Chromium if not already present on the machine:
   ```bash
   python3 -m playwright install chromium
   ```
3. If testing an **UNSIGNED** local build, macOS Gatekeeper will block double-click launch by default; Control-click **`YTBatchStudio.app` → Open** to authorize local execution.

---

## 4. User Data Locations & Privacy Permissions

- **Application Data Directory:** `~/Library/Application Support/YTBatchStudio/`
  - `database/yt_batch_studio.db` (SQLite 3 database)
  - `backups/` (automated pre-migration & manual `VACUUM INTO` backups)
  - `profiles/` (isolated per-channel Chromium profiles, POSIX `0o700`)
  - `reports/` (CSV, JSON, HTML reports)
  - `logs/` (`desktop.log`, secret-redacted)
- **macOS Permissions:** Grant **Files and Folders** access when prompted for custom Watch Folders under `Documents`, `Desktop`, `Downloads`, or external volumes, plus **Notifications** permission in System Settings if native macOS banners (`osascript`) are desired.

---

## 5. Clean Uninstall

Run [uninstall_macos.sh](../packaging/macos/uninstall_macos.sh):
```bash
# Remove /Applications/YTBatchStudio.app while preserving user DB & profiles
./packaging/macos/uninstall_macos.sh

# Full removal including ~/Library/Application Support/YTBatchStudio
./packaging/macos/uninstall_macos.sh --purge-data
```

---

## 6. Runtime Limitation Notice

Local folder monitoring, scheduled publication ticks, and active uploads operate **only while YT Batch Studio and macOS are running and awake** (no `launchd` background daemon is installed).
