#!/usr/bin/env bash
# macOS Code Signing & Apple Notarization Script for YT Batch Studio 1.0.2 (ARM64)
# Requires valid Apple Developer ID Application certificate and notarytool keychain profile or credentials.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
VERSION="1.0.2"
DIST_DIR="${REPO_ROOT}/dist/macos-arm64"
APP_BUNDLE="${DIST_DIR}/YTBatchStudio.app"
OUT_DMG="${DIST_DIR}/YTBatchStudio-${VERSION}-arm64.dmg"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "ERROR: Signing & notarization require macOS." >&2
  exit 1
fi
if [[ -z "${APPLE_DEVELOPER_IDENTITY:-}" ]]; then
  echo "ERROR: APPLE_DEVELOPER_IDENTITY environment variable is required (e.g. 'Developer ID Application: ...')." >&2
  exit 1
fi
if [[ -z "${APPLE_NOTARY_PROFILE:-}" ]]; then
  echo "ERROR: APPLE_NOTARY_PROFILE environment variable is required (configured via xcrun notarytool store-credentials)." >&2
  exit 1
fi

echo "[1/5] Signing embedded Rust Core binary..."
codesign --force --options runtime --timestamp \
  --entitlements "${SCRIPT_DIR}/entitlements.plist" \
  --sign "${APPLE_DEVELOPER_IDENTITY}" \
  "${APP_BUNDLE}/Contents/MacOS/bin/ytbs-core"

echo "[2/5] Deep signing YTBatchStudio.app..."
codesign --force --deep --options runtime --timestamp \
  --entitlements "${SCRIPT_DIR}/entitlements.plist" \
  --sign "${APPLE_DEVELOPER_IDENTITY}" \
  "${APP_BUNDLE}"

codesign --verify --deep --strict --verbose=2 "${APP_BUNDLE}"

echo "[3/5] Packaging signed DMG..."
DMG_STAGING="${REPO_ROOT}/build/macos-arm64/dmg_signed"
rm -rf "${DMG_STAGING}"
mkdir -p "${DMG_STAGING}"
cp -R "${APP_BUNDLE}" "${DMG_STAGING}/"
ln -s /Applications "${DMG_STAGING}/Applications"
rm -f "${OUT_DMG}"
hdiutil create -volname "YT Batch Studio ${VERSION}" -srcfolder "${DMG_STAGING}" -ov -format UDZO "${OUT_DMG}"

codesign --force --timestamp --sign "${APPLE_DEVELOPER_IDENTITY}" "${OUT_DMG}"

echo "[4/5] Submitting DMG to Apple Notary Service..."
xcrun notarytool submit "${OUT_DMG}" --keychain-profile "${APPLE_NOTARY_PROFILE}" --wait

echo "[5/5] Stapling notarization ticket & verifying Gatekeeper..."
xcrun stapler staple "${OUT_DMG}"
spctl -a -t open --context context:primary-signature -v "${OUT_DMG}"
shasum -a 256 "${OUT_DMG}" > "${OUT_DMG}.sha256"
echo "Signed & notarized DMG ready: ${OUT_DMG}"
