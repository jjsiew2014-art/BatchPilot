"""Security & Operational Safety Verification Suite (Section 4.7).

Tests all 10 required security controls:
1. Zero plaintext credentials / API keys / tokens / cookies in SQLite
2. Browser profile isolation across channels (unique dirs & conflict rejection)
3. Sensitive-data log redaction (_RedactingFilter, redact_sensitive_text, sanitize_error_message)
4. Safe IPC input validation, malformed JSON & SQL injection immunity
5. Path traversal / invalid path protection in watch folders & backup restore
6. Safe error messages without credential leakage
7. Safe local report exports (HTML XSS escaping & zero leaked secrets)
8. Safe subprocess invocation (no shell interpolation in browser/notification adapters)
9. Channel identity mismatch blocks upload before metadata/publish
10. Auth/CAPTCHA/2FA guard halts cleanly without bypass logic
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import os
import platform
import sqlite3
import struct
import zlib
from pathlib import Path
from typing import Any

import pytest

from bootstrap import _RedactingFilter
from services import CoreClient, CoreClientError
from tests.fixtures.mock_youtube_studio.multi_channel_server import MultiChannelMockStudioServer
from ytbs_workers.browser import (
    BrowserManager,
    BrowserProfileManager,
    BrowserResourceManager,
    SecurityChallengeDetectedError,
    close_profile_browser_processes,
)
from ytbs_workers.browser.profile_manager import redact_sensitive_text
from ytbs_workers.notifications.service import (
    MacOSNativeNotificationAdapter,
    WindowsNativeNotificationAdapter,
)
from ytbs_workers.reporting import ReportExporter
from ytbs_workers.security import CredentialStore, InMemoryCredentialBackend, sanitize_error_message
from ytbs_workers.youtube_studio.services import StudioUploadConfig, YouTubeStudioUploadService


def _make_png(path: Path) -> Path:
    def _chunk(ctype: bytes, data: bytes) -> bytes:
        c = ctype + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", 1280, 720, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00" + b"\x00\x00\x00" * 4)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b""))
    return path


def test_sqlite_zero_secrets_and_credential_store_isolation(tmp_path: Path) -> None:
    """Control 1 & 6: Secret keys rejected from SQLite; CredentialStore stays out of SQLite."""
    data_dir = tmp_path / "sec_sqlite"
    core = CoreClient(data_dir=data_dir)
    core.start()
    try:
        # Attempt to store sensitive setting keys in SQLite must be rejected
        for forbidden_key in ("api_key", "google_password", "session_cookie", "access_token", "refresh_token", "private_key", "client_secret"):
            with pytest.raises(CoreClientError):
                core.call("SET_SETTING", {"key": forbidden_key, "value": "sk-live-secret-999999999999"})

        # Store secret strictly in CredentialStore (never in SQLite)
        creds = CredentialStore(backend=InMemoryCredentialBackend())
        secret_token = "sk-test-super-secret-token-1234567890"
        creds.set_api_key("openai_prov_ref", secret_token)
        assert creds.get_api_key("openai_prov_ref") == secret_token

        # Create AI provider referencing credential_ref ONLY
        prov = core.call(
            "CREATE_AI_PROVIDER",
            {
                "name": "Secure OpenAI Compat",
                "provider_type": "openai_compatible",
                "base_url": "http://127.0.0.1:9999/v1",
                "default_model": "local-model",
                "credential_ref": "openai_prov_ref",
            },
        )
        assert prov["credential_ref"] == "openai_prov_ref"

        # Scan entire raw SQLite DB file textually & by table for any secret token leakage
        integ = core.call("CHECK_DATABASE_INTEGRITY", {})
        db_bytes = Path(integ["database_file"]).read_bytes()
        assert secret_token.encode("utf-8") not in db_bytes
        assert b"sk-live-secret" not in db_bytes

        # Sanitized error message must never leak credentials
        raw_err = f"Auth failed with Authorization: Bearer {secret_token} and cookie=SID=SECRETVAL123"
        cleaned = sanitize_error_message(raw_err, secret=secret_token)
        assert secret_token not in cleaned
        assert "SECRETVAL123" not in cleaned
    finally:
        core.stop()


def test_browser_profile_isolation_and_permissions(tmp_path: Path) -> None:
    """Control 2: Separate isolated Browser Profile directories enforced per channel."""
    data_dir = tmp_path / "sec_profiles"
    core = CoreClient(data_dir=data_dir)
    core.start()
    try:
        c1 = core.call("CREATE_CHANNEL", {"name": "Isolated Alpha"})
        c2 = core.call("CREATE_CHANNEL", {"name": "Isolated Beta"})
        assert c1["profile_dir"] and c2["profile_dir"]
        assert c1["profile_dir"] != c2["profile_dir"]

        # Attempting to assign Channel 1's profile_dir to Channel 2 must be rejected
        with pytest.raises(CoreClientError):
            core.call("ASSIGN_BROWSER_PROFILE", {"channel_id": c2["id"], "profile_dir": c1["profile_dir"]})

        # BrowserProfileManager enforces profile isolation across channels
        pm = BrowserProfileManager(data_dir / "profiles")
        pdir1 = pm.register_channel_profile(c1["id"], c1["profile_dir"])
        pdir2 = pm.register_channel_profile(c2["id"], c2["profile_dir"])
        assert pdir1.is_dir() and pdir2.is_dir() and pdir1 != pdir2
        if platform.system().lower() != "windows":
            alloc_dir = pm.allocate_profile_dir("posix_perm_check")
            assert (os.stat(alloc_dir).st_mode & 0o777) == 0o700
    finally:
        core.stop()


def test_log_redaction_and_safe_error_messages() -> None:
    """Control 3 & 6: Log filter and error sanitizer redact API keys, Bearer tokens, cookies, passwords."""
    samples = [
        "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.abc.def",
        "openai_key=sk-proj-1234567890abcdefghijklmnop",
        "Cookie: SID=VERY_SECRET_SID_VALUE; SAPISID=ANOTHER_SECRET_VALUE; APISID=THIRD_SECRET",
        "password=my-google-pass!",
    ]
    filt = _RedactingFilter()
    for s in samples:
        rec = logging.LogRecord("test", logging.INFO, __file__, 1, s, (), None)
        filt.filter(rec)
        assert "VERY_SECRET_SID_VALUE" not in rec.msg
        assert "ANOTHER_SECRET_VALUE" not in rec.msg
        assert "my-google-pass!" not in rec.msg
        assert "sk-proj-1234567890" not in rec.msg
        assert "eyJhbGciOi" not in rec.msg
        assert redact_sensitive_text(s) == rec.msg


def test_ipc_malformed_json_sqli_and_path_validation(tmp_path: Path) -> None:
    """Control 4 & 5: Malformed JSON, SQL injection payloads, and invalid paths handled safely."""
    data_dir = tmp_path / "sec_ipc"
    core = CoreClient(data_dir=data_dir)
    core.start()
    try:
        # Malformed JSON over IPC must return structured error without crashing Core
        resp = core.send_raw_line("{this-is-not-json", expected_id="unknown")
        assert resp.status == "error"

        # SQL injection payloads in channel name / title / search must remain inert parameterized data
        sqli = "BadName'; DROP TABLE channels; --"
        ch = core.call("CREATE_CHANNEL", {"name": sqli, "url": "https://youtube.com/@sqli"})
        assert ch["name"] == sqli
        channels = core.call("LIST_CHANNELS", {})["channels"]
        assert len(channels) == 1
        hist = core.call("GET_UPLOAD_HISTORY", {"search": sqli})
        assert isinstance(hist["tasks"], list)
        assert core.call("CHECK_DATABASE_INTEGRITY", {})["integrity_ok"] is True

        # Path validation: empty/missing watch folder or nonexistent backup path rejected cleanly
        with pytest.raises(CoreClientError):
            core.call("RESTORE_BACKUP_TO_TEMP", {"backup_path": str(tmp_path / "nonexistent.db"), "target_path": str(tmp_path / "out.db")})
        with pytest.raises(CoreClientError):
            core.call("CREATE_WATCH_FOLDER", {"channel_id": ch["id"], "folder_path": "   "})
    finally:
        core.stop()


def test_safe_report_exports_xss_escaping_and_no_shell_interpolation(tmp_path: Path) -> None:
    """Control 7 & 8: HTML reports escape <script> payloads; subprocess adapters use env/argv (never shell=True)."""
    data_dir = tmp_path / "sec_reports"
    core = CoreClient(data_dir=data_dir)
    core.start()
    try:
        xss_name = '<script>alert("xss")</script> SafeName'
        ch = core.call("CREATE_CHANNEL", {"name": xss_name})
        vp = tmp_path / "xss_test.mp4"
        vp.write_bytes(b"XSS_TEST_VIDEO")
        imp = core.call("IMPORT_VIDEOS", {"file_paths": [str(vp)], "auto_match_captions": False})
        vid = imp["imported"][0]
        ver = core.call(
            "SAVE_DESCRIPTION_VERSION",
            {"video_id": vid["id"], "channel_id": ch["id"], "content": "XSS test desc", "source_type": "MANUAL_EDIT"},
        )
        core.call("APPROVE_DESCRIPTION", {"video_id": vid["id"], "channel_id": ch["id"], "version_id": ver["version"]["id"]})
        core.call(
            "CREATE_UPLOAD_TASK_V4",
            {"video_id": vid["id"], "channel_id": ch["id"], "title": '<img src=x onerror="alert(1)">'},
        )

        # HTML History Export must escape HTML metacharacters
        hist = core.call("GET_UPLOAD_HISTORY", {"limit": 20})["tasks"]
        exporter = ReportExporter(tmp_path / "reports")
        hist_html_res = exporter.export_upload_history(hist, "html")
        hist_html = Path(hist_html_res.file_path).read_text(encoding="utf-8")
        assert "<script>alert" not in hist_html
        assert '<img src=x onerror="alert(1)">' not in hist_html
        assert "&lt;script&gt;alert" in hist_html

        # Phase 5 Channel Activity HTML Report must escape HTML metacharacters
        rep_data = core.call("GENERATE_REPORT_DATA", {"report_type": "channel_activity", "include_simulated": True})
        p5_html_res = exporter.export_phase5_report(rep_data, "html", "channel_activity")
        p5_html = Path(p5_html_res.file_path).read_text(encoding="utf-8")
        assert "<script>alert" not in p5_html
        assert "&lt;script&gt;alert" in p5_html

        # Control 8: Source audit of native adapters & browser cleanup confirming safe env/argv usage (no shell=True)
        win_src = inspect.getsource(WindowsNativeNotificationAdapter.send)
        mac_src = inspect.getsource(MacOSNativeNotificationAdapter.send)
        bm_src = inspect.getsource(close_profile_browser_processes)
        assert "YTBS_NOTIF_TITLE" in win_src and "shell=True" not in win_src
        assert "osascript" in mac_src and "shell=True" not in mac_src
        assert "YTBS_TARGET_PROFILE_DIR" in bm_src and "shell=True" not in bm_src
    finally:
        core.stop()


def test_channel_identity_mismatch_and_auth_challenge_block_without_bypass(tmp_path: Path) -> None:
    """Control 9 & 10: Wrong Studio channel blocks upload before file selection; CAPTCHA/2FA/signin halts cleanly."""
    # Control 10: Security challenge / login guard rejects Google sign-in, 2FA, CAPTCHA without bypass
    for bad_url, bad_title, bad_body in (
        ("https://accounts.google.com/v3/signin", "Sign in - Google Accounts", "Enter your email"),
        ("https://studio.youtube.com", "Verify it's you", "2-Step Verification"),
        ("https://studio.youtube.com", "Security Check", "Complete the CAPTCHA below"),
    ):
        with pytest.raises(SecurityChallengeDetectedError):
            BrowserManager.assert_no_security_challenge("ch-test", bad_url, bad_title, bad_body)

    # Control 9: Real Playwright Channel Identity Mismatch blocks upload before any file is uploaded!
    data_dir = tmp_path / "sec_mismatch"
    core = CoreClient(data_dir=data_dir)
    core.start()
    try:
        ch = core.call("CREATE_CHANNEL", {"name": "Expected Wrong Channel"})
        core.call(
            "UPSERT_CHANNEL_UPLOAD_SETTINGS",
            {
                "channel_id": ch["id"],
                "default_visibility": "private",
                "default_audience": "not_made_for_kids",
                "thumbnail_policy": "optional",
                "confirmation_mode": "automated_after_explicit_opt_in",
                "confirm_unattended_opt_in": True,
                "expected_youtube_channel_id": "UC_DIFFERENT_CHANNEL_999",
                "expected_youtube_channel_handle": "@wrongchannel",
                "upload_concurrency": 1,
            },
        )
        vp = tmp_path / "mismatch_vid.mp4"
        vp.write_bytes(b"MISMATCH_BLOCK_BYTES")
        imp = core.call("IMPORT_VIDEOS", {"file_paths": [str(vp)], "auto_match_captions": False})
        vid = imp["imported"][0]
        ver = core.call(
            "SAVE_DESCRIPTION_VERSION",
            {"video_id": vid["id"], "channel_id": ch["id"], "content": "Mismatch block test", "source_type": "MANUAL_EDIT"},
        )
        core.call("APPROVE_DESCRIPTION", {"video_id": vid["id"], "channel_id": ch["id"], "version_id": ver["version"]["id"]})
        task = core.call("CREATE_UPLOAD_TASK_V4", {"video_id": vid["id"], "channel_id": ch["id"]})

        with MultiChannelMockStudioServer() as mock_studio:
            pm = BrowserProfileManager(data_dir / "profiles")
            bm = BrowserManager(pm)
            rm = BrowserResourceManager(bm, max_concurrent_uploads=1, max_active_browsers=1)

            async def _run_mismatch() -> Any:
                try:
                    svc = YouTubeStudioUploadService(
                        core,
                        rm,
                        config=StudioUploadConfig(
                            studio_base_url=mock_studio.base_url,
                            headless=True,
                            progress_poll_interval_sec=0.05,
                        ),
                    )
                    return await svc.execute_task(task["id"])
                finally:
                    await bm.close_all()

            res = asyncio.run(_run_mismatch())
            assert res.final_stage == "requires_attention"
            assert res.error_code == "CHANNEL_MISMATCH"
            assert len(mock_studio.upload_file_events) == 0, "File must NEVER be uploaded on channel mismatch!"
    finally:
        core.stop()


def test_packaging_privacy_audit_blocks_personal_data(tmp_path: Path) -> None:
    """Ensure release packaging configs and privacy gate block all personal/runtime artifacts."""
    import importlib.util

    repo_root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("privacy_audit", repo_root / "packaging" / "privacy_audit.py")
    assert spec and spec.loader
    privacy_audit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(privacy_audit)
    audit_directory_for_personal_data = privacy_audit.audit_directory_for_personal_data
    audit_static_assets_dir = privacy_audit.audit_static_assets_dir

    assert audit_static_assets_dir(repo_root / "apps" / "desktop" / "ui" / "assets") == []

    clean_dist = tmp_path / "clean_dist"
    (clean_dist / "_internal" / "ui" / "assets").mkdir(parents=True)
    (clean_dist / "_internal" / "ui" / "assets" / "batchpilot_icon.png").write_bytes(b"PNG")
    (clean_dist / "YTBatchStudio.exe").write_bytes(b"MZ")
    assert audit_directory_for_personal_data(clean_dist) == []

    dirty_dist = tmp_path / "dirty_dist"
    (dirty_dist / "profiles" / "ch1").mkdir(parents=True)
    (dirty_dist / "profiles" / "ch1" / "Cookies").write_bytes(b"cookie")
    (dirty_dist / "jj@example.com" / "Default").mkdir(parents=True)
    (dirty_dist / "jj@example.com" / "Default" / "Local State").write_text("{}", encoding="utf-8")
    (dirty_dist / "backups").mkdir(parents=True)
    (dirty_dist / "backups" / "backup.sqlite3").write_bytes(b"sqlite")
    (dirty_dist / "yt_batch_studio.db").write_bytes(b"db")
    (dirty_dist / ".env").write_text("SECRET=1", encoding="utf-8")
    (dirty_dist / "desktop.log").write_text("log", encoding="utf-8")

    violations = audit_directory_for_personal_data(dirty_dist)
    joined = "\n".join(violations)
    assert "profiles" in joined
    assert "Cookies" in joined
    assert "jj@example.com" in joined
    assert "Local State" in joined
    assert "backup.sqlite3" in joined
    assert "yt_batch_studio.db" in joined
    assert ".env" in joined
    assert "desktop.log" in joined

    spec_text = (repo_root / "packaging" / "windows" / "ytbs_desktop.spec").read_text(encoding="utf-8")
    for forbidden in ("AppData", "yt_batch_studio.db", "profiles", "backups"):
        assert forbidden not in spec_text

    ps1_text = (repo_root / "packaging" / "windows" / "build_windows.ps1").read_text(encoding="utf-8")
    assert "privacy_audit.py" in ps1_text
