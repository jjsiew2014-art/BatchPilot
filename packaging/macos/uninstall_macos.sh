#!/usr/bin/env bash
# macOS Clean Uninstaller for YT Batch Studio
# Removes /Applications/YTBatchStudio.app while preserving user data by default.
# Pass --purge-data to also delete ~/Library/Application Support/YTBatchStudio.
set -euo pipefail

PURGE_DATA="false"
for arg in "$@"; do
  if [[ "$arg" == "--purge-data" ]]; then
    PURGE_DATA="true"
  fi
done

APP_PATH="/Applications/YTBatchStudio.app"
DATA_DIR="${HOME}/Library/Application Support/YTBatchStudio"

if [[ -d "${APP_PATH}" ]]; then
  rm -rf "${APP_PATH}"
  echo "Removed application bundle: ${APP_PATH}"
else
  echo "Application bundle not found at ${APP_PATH}"
fi

if [[ "${PURGE_DATA}" == "true" ]]; then
  if [[ -d "${DATA_DIR}" ]]; then
    rm -rf "${DATA_DIR}"
    echo "Purged application data directory: ${DATA_DIR}"
  fi
else
  echo "Preserved user database, browser profiles, and reports at: ${DATA_DIR}"
fi
