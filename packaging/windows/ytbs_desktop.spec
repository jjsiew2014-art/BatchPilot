# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller production onedir specification for YT Batch Studio (Windows x86_64)."""

import importlib.util
import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

REPO_ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))
DESKTOP_DIR = os.path.join(REPO_ROOT, "apps", "desktop")
WORKERS_SRC = os.path.join(REPO_ROOT, "workers", "python", "src")
# Do not inject a different interpreter's site-packages into Analysis. Qt hooks
# run in isolated subprocesses; mixing their global DLLs with venv .pyd files
# can bundle two copies of QtMultimedia and break QVideoWidget construction.
CORE_BIN = os.path.join(REPO_ROOT, "core", "rust", "target", "release", "ytbs-core.exe")

if not os.path.isfile(CORE_BIN):
    raise FileNotFoundError(
        f"Release Rust Core binary not found at {CORE_BIN}. Run 'cargo build --release --manifest-path core/rust/Cargo.toml' first."
    )

# Pre-build privacy check: ensure ui/assets strictly contains static UI image/icon files.
_PRIVACY_AUDIT_PATH = os.path.join(REPO_ROOT, "packaging", "privacy_audit.py")
_audit_spec = importlib.util.spec_from_file_location("privacy_audit", _PRIVACY_AUDIT_PATH)
assert _audit_spec and _audit_spec.loader
_privacy_audit = importlib.util.module_from_spec(_audit_spec)
_audit_spec.loader.exec_module(_privacy_audit)
_asset_violations = _privacy_audit.audit_static_assets_dir(Path(DESKTOP_DIR) / "ui" / "assets")
if _asset_violations:
    raise RuntimeError(f"Static UI assets privacy audit failed: {_asset_violations}")

hiddenimports = (
    collect_submodules("ytbs_workers")
    + collect_submodules("ui")
    + collect_submodules("services")
    + collect_submodules("playwright")
    + [
        "bootstrap",
        "app",
        "PySide6.QtSvg",
        "PySide6.QtNetwork",
        "PySide6.QtMultimedia",
        "PySide6.QtMultimediaWidgets",
        "jinja2",
        "httpx",
        "keyring",
        "keyring.backends.Windows",
        "pydantic",
        "tzdata",
    ]
)

datas = [
    (os.path.join(DESKTOP_DIR, "ui", "styles", "theme.qss"), os.path.join("ui", "styles")),
    (os.path.join(DESKTOP_DIR, "ui", "assets"), os.path.join("ui", "assets")),
    (os.path.join(REPO_ROOT, "shared", "version.json"), "shared"),
    (os.path.join(REPO_ROOT, "shared", "contracts", "ipc_commands.json"), os.path.join("shared", "contracts")),
] + collect_data_files("playwright")

binaries = [
    (CORE_BIN, "bin"),
]

a = Analysis(
    [os.path.join(DESKTOP_DIR, "main.py")],
    pathex=[DESKTOP_DIR, WORKERS_SRC],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "pytestqt", "pytest_asyncio"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="YTBatchStudio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=os.path.join(DESKTOP_DIR, "ui", "assets", "batchpilot_icon.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="YTBatchStudio",
)
