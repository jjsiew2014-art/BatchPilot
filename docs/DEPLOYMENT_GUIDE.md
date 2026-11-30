# Deployment & Release Packaging Guide — YT Batch Studio (v1.0.0, Build 100)

## 1. Release Artifacts Overview

| Platform | Target Architecture | Output Artifacts | Status on Release Build Host |
| :--- | :--- | :--- | :--- |
| **Windows** | `x86_64` (Win 10/11) | `dist/windows/YTBatchStudio/YTBatchStudio.exe` (`_internal/bin/ytbs-core.exe`)<br>`dist/windows/YTBatchStudio-1.0.0-win64-setup-UNSIGNED.exe`<br>`dist/windows/SHA256SUMS-UNSIGNED.txt` | Packaged & Validated (**UNSIGNED** — no `.pfx` cert present on host) |
| **macOS** | `arm64` (Apple Silicon) | Packaging scripts in [packaging/macos/](../packaging/macos/) (`build_macos_arm64.sh`, `sign_and_notarize_macos.sh`, `Info.plist`, `entitlements.plist`, `uninstall_macos.sh`) | **BLOCKED / NOT RUN** (built from Windows x86_64 host; execute on native Apple Silicon Mac before release) |

---

## 2. Windows Production Build Procedure

1. Run cleanly from repository root:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\packaging\windows\build_windows.ps1
   ```
   Steps performed automatically:
   - Compiles `core/rust/target/release/ytbs-core.exe` (`--release`)
   - Packages `apps/desktop/main.py` + `ytbs_workers` + `PySide6` + `playwright` + `bin/ytbs-core.exe` via [ytbs_desktop.spec](../packaging/windows/ytbs_desktop.spec)
   - Packages `dist/windows/YTBatchStudio-1.0.0-win64-setup-UNSIGNED.exe` (self-contained install/upgrade/uninstall via [installer_entry.py](../packaging/windows/installer_entry.py))
   - Computes SHA-256 digests in `dist/windows/SHA256SUMS-UNSIGNED.txt`
   - Also provides [installer.iss](../packaging/windows/installer.iss) for Inno Setup 6 (`iscc.exe`) CI pipelines
2. **Optional Authenticode Code Signing** (before public distribution):
   ```powershell
   $env:YTBS_SIGN_CERT_PFX = "C:\path\to\release_cert.pfx"
   $env:YTBS_SIGN_CERT_PASSWORD = "<certificate-password>"
   powershell -ExecutionPolicy Bypass -File .\packaging\windows\sign_windows.ps1
   ```
   Recompute SHA-256 checksums after signing.

---

## 3. macOS Apple Silicon (ARM64) Production Build & Notarization Procedure

Execute on a native Apple Silicon Mac (`arm64`, macOS 13+):
1. Build bundle & unsigned DMG:
   ```bash
   ./packaging/macos/build_macos_arm64.sh
   ```
2. Sign with Developer ID, notarize with `xcrun notarytool`, and staple Gatekeeper ticket:
   ```bash
   export APPLE_DEVELOPER_IDENTITY="Developer ID Application: <Org> (<TeamID>)"
   export APPLE_NOTARY_PROFILE="<notary-keychain-profile>"
   ./packaging/macos/sign_and_notarize_macos.sh
   ```

---

## 4. Playwright Chromium Distribution Requirement

Because Playwright browser binaries (`~150–300 MB` Chromium) are platform-specific and frequently updated separately from Python wheels, ensure Playwright Chromium is installed on target operator machines (or documented in enterprise onboarding):
```powershell
# Or using standard Chromium / Google Chrome installed via browser_channel config
.\.venv\Scripts\python.exe -m playwright install chromium
```

---

## 5. Pre-Release Go / No-Go Checklist

- [ ] All Rust unit & integration tests pass (`cargo test`)
- [ ] All Python, UI, Full E2E, Stress (100 MB–10 GB), Recovery, and Security tests pass
- [ ] Clean SQLite migration verified from Phase 1–4 (`v8`) -> Phase 5–6 (`v10`) without data loss
- [ ] Zero credentials/tokens in SQLite, logs, or exported reports
- [ ] Windows installer/upgrade/uninstall smoke test passes (`validate_windows_package.py`)
- [ ] Windows Authenticode signing applied on signing host (`sign_windows.ps1`) before public rollout
- [ ] Native macOS ARM64 build, notarization, and ARM64 UI verification completed on Apple Silicon hardware before macOS release
