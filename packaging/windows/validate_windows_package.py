"""Automated validation of the packaged Windows release & installer (Milestone 12).

Tests:
1. Fresh silent install of YTBatchStudio-1.1.1-win64-setup-UNSIGNED.exe
2. Installed Rust Core binary (`bin/ytbs-core.exe`) startup, IPC, channel persistence & DB integrity
3. Packaged frozen desktop (`YTBatchStudio.exe`) headless startup smoke launch without import/crash errors
4. In-place upgrade preserving existing SQLite user data
5. Silent uninstallation via `Uninstall.exe` removing app binaries while preserving user data
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "apps" / "desktop"))
sys.path.insert(0, str(REPO_ROOT / "workers" / "python" / "src"))

_AUDIT_SPEC = importlib.util.spec_from_file_location("privacy_audit", REPO_ROOT / "packaging" / "privacy_audit.py")
assert _AUDIT_SPEC and _AUDIT_SPEC.loader
_privacy_audit = importlib.util.module_from_spec(_AUDIT_SPEC)
_AUDIT_SPEC.loader.exec_module(_privacy_audit)
audit_directory_for_personal_data = _privacy_audit.audit_directory_for_personal_data
from services import CoreClient  # noqa: E402


def main() -> int:
    dist_dir = REPO_ROOT / "dist" / "windows"
    setup_exe = dist_dir / "YTBatchStudio-1.1.1-win64-setup-UNSIGNED.exe"
    if not setup_exe.is_file():
        raise FileNotFoundError(f"Packaged setup executable not found: {setup_exe}")

    results: dict[str, object] = {
        "executed_at_utc": datetime.now(timezone.utc).isoformat(),
        "setup_exe": setup_exe.name,
        "setup_size_mb": round(setup_exe.stat().st_size / (1024 * 1024), 2),
        "signed": False,
        "steps": {},
    }
    steps: dict[str, str] = {}

    tmp_root = Path(tempfile.mkdtemp(prefix="ytbs_pkg_val_"))
    install_dir = tmp_root / "InstallTarget" / "YTBatchStudio"
    data_dir = tmp_root / "UserAppData"
    try:
        # 1. Silent Install
        res_install = subprocess.run(
            [str(setup_exe), "--silent", "--no-shortcuts", "--install-dir", str(install_dir)],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        assert res_install.returncode == 0, f"Install failed: {res_install.stderr}\n{res_install.stdout}"

        app_exe = install_dir / "YTBatchStudio.exe"
        core_exe = install_dir / "_internal" / "bin" / "ytbs-core.exe"
        uninstall_exe = install_dir / "Uninstall.exe"
        manifest_path = install_dir / "install_manifest.json"
        assert app_exe.is_file(), f"Missing {app_exe}"
        assert core_exe.is_file(), f"Missing {core_exe}"
        assert uninstall_exe.is_file(), f"Missing {uninstall_exe}"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert manifest["version"] == "1.1.1"
        assert manifest["upgraded"] is False
        steps["fresh_silent_install"] = "PASS"

        privacy_violations = audit_directory_for_personal_data(install_dir)
        assert not privacy_violations, f"Personal data leaked into installed package: {privacy_violations}"
        steps["privacy_no_personal_data_bundled"] = "PASS"

        # 2. Installed Core IPC & DB persistence
        core = CoreClient(core_binary=core_exe, data_dir=data_dir)
        core.start()
        try:
            assert core.call("PING", {})["pong"] is True
            info = core.call("GET_SYSTEM_INFO", {})
            assert info["app_version"] == "1.1.1"
            assert info["db_migration_version"] >= 14
            ch = core.call("CREATE_CHANNEL", {"name": "Packaged Smoke Channel"})
            assert core.call("CHECK_DATABASE_INTEGRITY", {})["integrity_ok"] is True
        finally:
            core.stop()
        steps["installed_core_ipc_and_db"] = "PASS"

        # 3. Require a completed UI build and a native multimedia probe, not just
        # a live process (PyInstaller's traceback dialog also keeps it alive).
        env = os.environ.copy()
        env["YTBS_DATA_DIR"] = str(data_dir)
        env.pop("YTBS_CORE_BIN", None)
        smoke_result = tmp_root / "startup_smoke.json"
        gui_result = subprocess.run(
            [str(app_exe), "--startup-smoke-test", str(smoke_result)],
            cwd=str(install_dir),
            env=env,
            capture_output=True,
            timeout=60,
            check=False,
        )
        assert gui_result.returncode == 0, f"Frozen startup failed: {gui_result.stderr!r}"
        assert smoke_result.is_file(), "Frozen app never completed UI initialization"
        smoke = json.loads(smoke_result.read_text(encoding="utf-8"))
        assert smoke["status"] == "PASS", smoke
        assert smoke["preview_count"] > 0 and smoke["preview_backends_available"], smoke
        assert smoke["core_connected"], smoke
        assert (data_dir / "logs" / "desktop.log").is_file()
        steps["frozen_desktop_exe_startup"] = "PASS"
        steps["native_video_preview_initialization"] = "PASS"

        # 4. In-place upgrade preserving user DB
        res_upgrade = subprocess.run(
            [str(setup_exe), "--silent", "--no-shortcuts", "--install-dir", str(install_dir)],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        assert res_upgrade.returncode == 0, f"Upgrade failed: {res_upgrade.stderr}"
        up_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert up_manifest["upgraded"] is True

        core_after_up = CoreClient(core_binary=core_exe, data_dir=data_dir)
        core_after_up.start()
        try:
            channels = core_after_up.call("LIST_CHANNELS", {})["channels"]
            assert any(c["id"] == ch["id"] and c["name"] == "Packaged Smoke Channel" for c in channels)
        finally:
            core_after_up.stop()
        steps["upgrade_preserves_user_data"] = "PASS"

        # 5. Clean silent uninstall via Uninstall.exe while preserving user data
        res_uninst = subprocess.run(
            [str(uninstall_exe), "--uninstall", "--silent", "--install-dir", str(install_dir)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert res_uninst.returncode == 0, f"Uninstall failed: {res_uninst.stderr}"

        # Wait up to 6s for detached self-cleanup cmd to finish removing Uninstall.exe & install_dir
        deadline = time.time() + 6.0
        while install_dir.exists() and time.time() < deadline:
            time.sleep(0.25)

        assert not app_exe.exists(), "YTBatchStudio.exe must be removed on uninstall"
        assert not core_exe.exists(), "ytbs-core.exe must be removed on uninstall"
        assert (data_dir / "database" / "batchpilot.db").is_file(), (
            "User database must be preserved when uninstalling without --purge-data"
        )
        steps["clean_silent_uninstall"] = "PASS"

        results["steps"] = steps
        results["overall_status"] = "PASS"
        out_path = REPO_ROOT / "docs" / "evidence" / "windows_packaging_validation.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
        print(json.dumps(results, indent=2))
        return 0
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
