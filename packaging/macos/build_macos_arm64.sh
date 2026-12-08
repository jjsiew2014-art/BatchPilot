#!/usr/bin/env bash
# macOS Apple Silicon (ARM64) Production Build Script for YT Batch Studio 1.0.4
# Must be executed natively on macOS (arm64) with Xcode Command Line Tools, Rustup target aarch64-apple-darwin,
# and the project Python virtual environment containing PySide6, Playwright, and PyInstaller.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
VERSION="1.0.4"
DIST_DIR="${REPO_ROOT}/dist/macos-arm64"
BUILD_DIR="${REPO_ROOT}/build/macos-arm64"
PYTHON_BIN="${YTBS_PYTHON_BIN:-python3}"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "ERROR: build_macos_arm64.sh must be executed on macOS." >&2
  exit 1
fi
if [[ "$(uname -m)" != "arm64" ]]; then
  echo "WARNING: Host architecture is $(uname -m); building explicitly for aarch64-apple-darwin / arm64." >&2
fi

mkdir -p "${DIST_DIR}" "${BUILD_DIR}"

echo "[1/4] Building Rust Core Engine (aarch64-apple-darwin release)..."
rustup target add aarch64-apple-darwin >/dev/null 2>&1 || true
cargo build --release --target aarch64-apple-darwin --manifest-path "${REPO_ROOT}/core/rust/Cargo.toml"
CORE_BIN="${REPO_ROOT}/core/rust/target/aarch64-apple-darwin/release/ytbs-core"
if [[ ! -f "${CORE_BIN}" ]]; then
  echo "ERROR: Compiled ARM64 binary missing at ${CORE_BIN}" >&2
  exit 1
fi
chmod +x "${CORE_BIN}"
lipo -info "${CORE_BIN}" || file "${CORE_BIN}"

echo "[2/4] Bundling PySide6 Desktop & Workers via PyInstaller (arm64)..."
"${PYTHON_BIN}" -m PyInstaller \
  --noconfirm \
  --clean \
  --windowed \
  --target-architecture arm64 \
  --name "YTBatchStudio" \
  --osx-bundle-identifier "com.ytbatchstudio.desktop" \
  --distpath "${DIST_DIR}" \
  --workpath "${BUILD_DIR}/pyinstaller" \
  --specpath "${BUILD_DIR}" \
  --paths "${REPO_ROOT}/apps/desktop" \
  --paths "${REPO_ROOT}/workers/python/src" \
  --add-data "${REPO_ROOT}/apps/desktop/ui/styles/theme.qss:ui/styles" \
  --add-data "${REPO_ROOT}/apps/desktop/ui/assets:ui/assets" \
  --add-data "${REPO_ROOT}/shared/version.json:shared" \
  --add-data "${REPO_ROOT}/shared/contracts/ipc_commands.json:shared/contracts" \
  --add-binary "${CORE_BIN}:bin" \
  --collect-submodules ytbs_workers \
  --collect-submodules ui \
  --collect-submodules services \
  --hidden-import PySide6.QtSvg \
  --hidden-import PySide6.QtNetwork \
  --hidden-import PySide6.QtMultimedia \
  --hidden-import PySide6.QtMultimediaWidgets \
  --hidden-import playwright \
  --hidden-import jinja2 \
  --hidden-import httpx \
  --hidden-import keyring \
  --hidden-import pydantic \
  "${REPO_ROOT}/apps/desktop/main.py"

APP_BUNDLE="${DIST_DIR}/YTBatchStudio.app"
cp "${SCRIPT_DIR}/Info.plist" "${APP_BUNDLE}/Contents/Info.plist"
mkdir -p "${APP_BUNDLE}/Contents/MacOS/bin"
cp "${CORE_BIN}" "${APP_BUNDLE}/Contents/MacOS/bin/ytbs-core"
chmod +x "${APP_BUNDLE}/Contents/MacOS/bin/ytbs-core"

echo "[2.5/4] Running Release Privacy Audit on macOS app bundle..."
"${PYTHON_BIN}" "${REPO_ROOT}/packaging/privacy_audit.py" "${APP_BUNDLE}"

echo "[3/4] Creating unsigned Apple Silicon DMG..."
DMG_STAGING="${BUILD_DIR}/dmg_staging"
rm -rf "${DMG_STAGING}"
mkdir -p "${DMG_STAGING}"
cp -R "${APP_BUNDLE}" "${DMG_STAGING}/"
ln -s /Applications "${DMG_STAGING}/Applications"

OUT_DMG="${DIST_DIR}/YTBatchStudio-${VERSION}-arm64-UNSIGNED.dmg"
rm -f "${OUT_DMG}"
hdiutil create -volname "YT Batch Studio ${VERSION}" \
  -srcfolder "${DMG_STAGING}" \
  -ov -format UDZO \
  "${OUT_DMG}"

echo "[4/4] Generating SHA-256 checksums..."
shasum -a 256 "${OUT_DMG}" > "${OUT_DMG}.sha256"

echo "Build complete (UNSIGNED): ${OUT_DMG}"
echo "Next step on macOS with Developer ID certificate: run sign_and_notarize_macos.sh"
