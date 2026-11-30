"""Network, Browser Crash, Worker Crash & App Restart Recovery Stress Tests (Section 4.5).

Covers all 10 failure & recovery scenarios end-to-end against real Rust Core & SQLite:
1. Network failure before upload
2. Network failure during upload (uncertain remote -> blind retry blocked)
3. DNS resolution error
4. High latency / slow Studio response
5. Browser crash during upload
6. Worker crash during upload
7. Forced application / Rust Core kill during upload
8. Application restart during active upload with Video ID preservation
9. Processing delay timeout + bounded exponential backoff
10. Shutdown after upload completion before final verification (Verify Again)
"""

from __future__ import annotations

import asyncio
import http.server
import struct
import threading
import time
import urllib.parse
import zlib
from pathlib import Path
from typing import Any

import pytest

from services import CoreClient, CoreClientError
from tests.fixtures.mock_youtube_studio.multi_channel_server import MultiChannelMockStudioServer
from ytbs_workers.browser import BrowserManager, BrowserProfileManager, BrowserResourceManager
from ytbs_workers.youtube_studio.services import StudioUploadConfig, YouTubeStudioUploadService


def _make_png(path: Path) -> Path:
    def _chunk(ctype: bytes, data: bytes) -> bytes:
        c = ctype + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", 1280, 720, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00" + b"\x00\x00\x00" * 4)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b""))
    return path


def _setup_channel_and_video(core: CoreClient, tmp_path: Path, tag: str) -> tuple[dict[str, Any], dict[str, Any]]:
    ch = core.call("CREATE_CHANNEL", {"name": f"Recovery Channel {tag}", "url": f"https://youtube.com/@rec{tag}"})
    core.call(
        "UPSERT_CHANNEL_UPLOAD_SETTINGS",
        {
            "channel_id": ch["id"],
            "default_visibility": "private",
            "default_audience": "not_made_for_kids",
            "thumbnail_policy": "optional",
            "confirmation_mode": "automated_after_explicit_opt_in",
            "confirm_unattended_opt_in": True,
            "expected_youtube_channel_id": "UC_MOCK_CH_A_001",
            "expected_youtube_channel_handle": "@mockchannela",
            "upload_concurrency": 1,
        },
    )
    vp = tmp_path / f"rec_{tag}.mp4"
    vp.write_bytes(f"RECOVERY_TEST_VIDEO_{tag}".encode("utf-8"))
    imp = core.call("IMPORT_VIDEOS", {"file_paths": [str(vp)], "auto_match_captions": False})
    vid = imp["imported"][0]
    tp = _make_png(tmp_path / f"rec_{tag}.png")
    core.call("ASSIGN_THUMBNAIL", {"video_id": vid["id"], "channel_id": ch["id"], "file_path": str(tp)})
    ver = core.call(
        "SAVE_DESCRIPTION_VERSION",
        {"video_id": vid["id"], "channel_id": ch["id"], "content": f"Description for {tag}", "source_type": "MANUAL_EDIT"},
    )
    core.call("APPROVE_DESCRIPTION", {"video_id": vid["id"], "channel_id": ch["id"], "version_id": ver["version"]["id"]})
    return ch, vid


def _advance_task(
    core: CoreClient,
    task_id: str,
    stages: list[str],
    *,
    youtube_video_id: str | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
) -> str:
    st = core.call("START_UPLOAD_TASK", {"task_id": task_id, "worker_owner": "stress-worker"})
    sid = st["session"]["id"]
    for idx, stage in enumerate(stages):
        is_last = idx == len(stages) - 1
        core.call(
            "UPDATE_UPLOAD_STAGE",
            {
                "task_id": task_id,
                "stage": stage,
                "session_id": sid,
                "youtube_video_id": youtube_video_id if youtube_video_id and idx >= len(stages) - 2 else None,
                "youtube_video_url": f"https://youtu.be/{youtube_video_id}" if youtube_video_id and idx >= len(stages) - 2 else None,
                "error_code": error_code if is_last else None,
                "error_message": error_message if is_last else None,
            },
        )
    return sid


def test_network_dns_browser_worker_failure_and_duplicate_guard(tmp_path: Path) -> None:
    """Scenarios 1, 2, 3, 5, 6, 9: transient failures, backoff, uncertain duplicate guard, retry exhaustion."""
    data_dir = tmp_path / "net_appdata"
    core = CoreClient(data_dir=data_dir)
    core.start()
    try:
        ch, vid = _setup_channel_and_video(core, tmp_path, "net")

        # Scenario 1: Network failure BEFORE file selection (authenticating -> failed)
        t1 = core.call("CREATE_UPLOAD_TASK_V4", {"video_id": vid["id"], "channel_id": ch["id"], "allow_reupload": True})
        _advance_task(core, t1["id"], ["browser_starting", "authenticating", "failed"], error_code="NETWORK_ERROR", error_message="Connection reset before upload")
        d1 = core.call("RUN_RECOVERY_DIAGNOSTIC", {"task_id": t1["id"]})
        assert d1["recommendation"] == "safe_fresh_retry"
        assert d1["safe_to_fresh_retry"] is True
        assert d1["transient_backoff_seconds"] == 30
        r1 = core.call("EXECUTE_RECOVERY_ACTION", {"task_id": t1["id"], "action": "retry"})
        assert r1["task"]["upload_stage"] == "queued"
        assert r1["task"]["retry_count"] == 1

        # Scenario 2: Network failure DURING upload without Video ID -> uncertain_remote, blind retry BLOCKED
        t2 = core.call("CREATE_UPLOAD_TASK_V4", {"video_id": vid["id"], "channel_id": ch["id"], "allow_reupload": True})
        _advance_task(core, t2["id"], ["browser_starting", "authenticating", "uploading", "requires_attention"], error_code="NETWORK_ERROR", error_message="Socket drop during chunked PUT")
        d2 = core.call("RUN_RECOVERY_DIAGNOSTIC", {"task_id": t2["id"]})
        assert d2["may_have_remote_upload"] is True
        assert d2["recommendation"] == "inspect_remote_studio_required"
        assert d2["recovery_status"] == "uncertain_remote"
        with pytest.raises(CoreClientError, match="Duplicate-upload protection"):
            core.call("EXECUTE_RECOVERY_ACTION", {"task_id": t2["id"], "action": "retry", "remote_check_confirmed": False})

        # Confirming remote inspection with an observed Video ID allows safe draft resume!
        r2 = core.call(
            "EXECUTE_RECOVERY_ACTION",
            {
                "task_id": t2["id"],
                "action": "resume",
                "remote_check_confirmed": True,
                "youtube_video_id": "YT_RECOVERED_NET_002",
            },
        )
        assert r2["task"]["upload_stage"] == "queued"
        assert r2["task"]["youtube_video_id"] == "YT_RECOVERED_NET_002"

        # Scenario 3: DNS resolution error before upload -> recoverable with exponential backoff (30 -> 60 -> 120)
        t3 = core.call("CREATE_UPLOAD_TASK_V4", {"video_id": vid["id"], "channel_id": ch["id"], "allow_reupload": True, "max_retries": 2})
        _advance_task(core, t3["id"], ["browser_starting", "failed"], error_code="DNS_ERROR", error_message="NXDOMAIN studio.youtube.com")
        d3_a = core.call("RUN_RECOVERY_DIAGNOSTIC", {"task_id": t3["id"]})
        assert d3_a["transient_backoff_seconds"] == 30
        core.call("EXECUTE_RECOVERY_ACTION", {"task_id": t3["id"], "action": "retry"})

        _advance_task(core, t3["id"], ["browser_starting", "failed"], error_code="DNS_ERROR", error_message="Temporary DNS timeout")
        d3_b = core.call("RUN_RECOVERY_DIAGNOSTIC", {"task_id": t3["id"]})
        assert d3_b["transient_backoff_seconds"] == 60
        core.call("EXECUTE_RECOVERY_ACTION", {"task_id": t3["id"], "action": "retry"})

        # Third failure hits max_retries=2 -> bounded retry policy halts automatic retry
        _advance_task(core, t3["id"], ["browser_starting", "failed"], error_code="DNS_ERROR", error_message="DNS still unreachable")
        d3_exhausted = core.call("RUN_RECOVERY_DIAGNOSTIC", {"task_id": t3["id"]})
        assert d3_exhausted["recommendation"] == "requires_manual_attention"
        with pytest.raises(CoreClientError, match="Retry limit"):
            core.call("EXECUTE_RECOVERY_ACTION", {"task_id": t3["id"], "action": "retry"})

        # Scenario 5: Browser crash during upload (after uploading without Video ID) -> lock cleared & manual attention
        t5 = core.call("CREATE_UPLOAD_TASK_V4", {"video_id": vid["id"], "channel_id": ch["id"], "allow_reupload": True})
        _advance_task(core, t5["id"], ["browser_starting", "authenticating", "uploading", "requires_attention"], error_code="BROWSER_CRASHED", error_message="Chromium renderer SIGSEGV")
        s5 = core.call("GET_UPLOAD_STATUS", {"task_id": t5["id"]})
        assert s5["task"]["lock_owner"] is None
        d5 = core.call("RUN_RECOVERY_DIAGNOSTIC", {"task_id": t5["id"]})
        assert d5["recommendation"] == "inspect_remote_studio_required"

        # Scenario 6: Worker crash mid-upload before file upload vs during upload
        t6 = core.call("CREATE_UPLOAD_TASK_V4", {"video_id": vid["id"], "channel_id": ch["id"], "allow_reupload": True})
        _advance_task(core, t6["id"], ["browser_starting", "authenticating", "failed"], error_code="WORKER_CRASHED", error_message="Worker subprocess killed")
        s6 = core.call("GET_UPLOAD_STATUS", {"task_id": t6["id"]})
        assert s6["task"]["lock_owner"] is None
        d6 = core.call("RUN_RECOVERY_DIAGNOSTIC", {"task_id": t6["id"]})
        assert d6["recommendation"] == "safe_fresh_retry"

        # Scenario 9: Processing delay timeout WITH known Video ID -> resumes existing Video ID
        t9 = core.call("CREATE_UPLOAD_TASK_V4", {"video_id": vid["id"], "channel_id": ch["id"], "allow_reupload": True})
        _advance_task(
            core,
            t9["id"],
            ["browser_starting", "authenticating", "uploading", "processing", "failed"],
            youtube_video_id="YT_PROC_DELAY_009",
            error_code="TIMEOUT",
            error_message="Processing status polling timed out after HD wait",
        )
        d9 = core.call("RUN_RECOVERY_DIAGNOSTIC", {"task_id": t9["id"]})
        assert d9["known_youtube_video_id"] == "YT_PROC_DELAY_009"
        assert d9["recommendation"] == "resume_existing_video_id"
        assert d9["safe_to_resume"] is True
        r9 = core.call("EXECUTE_RECOVERY_ACTION", {"task_id": t9["id"], "action": "resume"})
        assert r9["task"]["upload_stage"] == "queued"
        assert r9["task"]["youtube_video_id"] == "YT_PROC_DELAY_009"
    finally:
        core.stop()


def test_high_latency_slow_studio_and_error_recovery(tmp_path: Path) -> None:
    """Scenario 4: Real high-latency delayed mock Studio HTTP responses complete safely without spurious failure."""
    data_dir = tmp_path / "latency_appdata"
    core = CoreClient(data_dir=data_dir)
    core.start()
    try:
        ch, vid = _setup_channel_and_video(core, tmp_path, "latency")
        task = core.call("CREATE_UPLOAD_TASK_V4", {"video_id": vid["id"], "channel_id": ch["id"], "allow_reupload": True})

        with MultiChannelMockStudioServer() as upstream:
            # Start a thin HTTP proxy adding 0.25s latency per request
            class _SlowProxy(http.server.BaseHTTPRequestHandler):
                def log_message(self, _fmt: str, *_args: object) -> None:
                    return

                def do_GET(self) -> None:
                    time.sleep(0.25)
                    import urllib.request

                    with urllib.request.urlopen(f"{upstream.base_url}{self.path}", timeout=10) as resp:
                        body = resp.read()
                        self.send_response(resp.status)
                        self.send_header("Content-Type", resp.headers.get("Content-Type", "text/html; charset=utf-8"))
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)

                def do_POST(self) -> None:
                    time.sleep(0.25)
                    import urllib.request

                    length = int(self.headers.get("Content-Length") or "0")
                    req_body = self.rfile.read(length) if length > 0 else b"{}"
                    req = urllib.request.Request(
                        f"{upstream.base_url}{self.path}",
                        data=req_body,
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=10) as resp:
                        body = resp.read()
                        self.send_response(resp.status)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)

            proxy = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _SlowProxy)
            proxy_url = f"http://127.0.0.1:{proxy.server_port}"
            t_srv = threading.Thread(target=proxy.serve_forever, daemon=True)
            t_srv.start()
            try:
                pm = BrowserProfileManager(data_dir / "profiles")
                bm = BrowserManager(pm)
                rm = BrowserResourceManager(bm, max_concurrent_uploads=1, max_active_browsers=1)

                async def _run_slow() -> Any:
                    try:
                        svc = YouTubeStudioUploadService(
                            core,
                            rm,
                            config=StudioUploadConfig(
                                studio_base_url=proxy_url,
                                headless=True,
                                progress_poll_interval_sec=0.05,
                            ),
                        )
                        return await svc.execute_task(task["id"])
                    finally:
                        await bm.close_all()

                res = asyncio.run(_run_slow())
                assert res.final_stage == "completed"
                assert res.verification and res.verification.overall_status == "verified"
            finally:
                proxy.shutdown()
                proxy.server_close()

        # Also check HIGH_LATENCY error recovery categorization
        t_hl = core.call("CREATE_UPLOAD_TASK_V4", {"video_id": vid["id"], "channel_id": ch["id"], "allow_reupload": True})
        _advance_task(core, t_hl["id"], ["browser_starting", "failed"], error_code="HIGH_LATENCY", error_message="Upload gateway throttled")
        d_hl = core.call("RUN_RECOVERY_DIAGNOSTIC", {"task_id": t_hl["id"]})
        assert d_hl["recommendation"] == "safe_fresh_retry"
        assert d_hl["transient_backoff_seconds"] == 30
    finally:
        core.stop()


def test_forced_core_kill_startup_recovery_and_verify_again_after_shutdown(tmp_path: Path) -> None:
    """Scenarios 7, 8, 10: forced Rust Core kill mid-uploading, mid-details_saving (with Video ID), and mid-verifying."""
    data_dir = tmp_path / "kill_appdata"
    core = CoreClient(data_dir=data_dir)
    core.start()
    try:
        ch_a, vid_a = _setup_channel_and_video(core, tmp_path, "kill_a")
        ch_b, vid_b = _setup_channel_and_video(core, tmp_path, "kill_b")
        ch_c, vid_c = _setup_channel_and_video(core, tmp_path, "kill_c")

        # Task A (Scenario 7): Killed while actively locked in `uploading` without Video ID
        t_up = core.call("CREATE_UPLOAD_TASK_V4", {"video_id": vid_a["id"], "channel_id": ch_a["id"], "allow_reupload": True})
        _advance_task(core, t_up["id"], ["browser_starting", "authenticating", "uploading"])

        # Task B (Scenario 8): Killed while actively locked in `details_saving` WITH Video ID
        t_det = core.call("CREATE_UPLOAD_TASK_V4", {"video_id": vid_b["id"], "channel_id": ch_b["id"], "allow_reupload": True})
        _advance_task(
            core,
            t_det["id"],
            ["browser_starting", "authenticating", "uploading", "processing", "details_saving"],
            youtube_video_id="YT_CRASH_DETAILS_008",
        )

        # Task C (Scenario 10): Killed after upload & visibility while in `verifying` (before final verification!)
        t_ver = core.call("CREATE_UPLOAD_TASK_V4", {"video_id": vid_c["id"], "channel_id": ch_c["id"], "allow_reupload": True})
        _advance_task(
            core,
            t_ver["id"],
            [
                "browser_starting",
                "authenticating",
                "uploading",
                "processing",
                "details_saving",
                "visibility_configuring",
                "verifying",
            ],
            youtube_video_id="YT_CRASH_VERIFY_010",
        )

        # Forcibly SIGKILL / TerminateProcess Rust Core while locks & sessions are active!
        assert core._proc is not None
        core._proc.kill()
        core._proc.wait(timeout=5)
    finally:
        core.stop()

    # Restart Rust Core against the SAME SQLite database -> startup recovery must clean all 3!
    core2 = CoreClient(data_dir=data_dir)
    core2.start()
    try:
        # Scenario 7 check: uncertain upload marked requires_attention + interrupted, lock released
        s_up = core2.call("GET_UPLOAD_STATUS", {"task_id": t_up["id"]})
        assert s_up["task"]["upload_stage"] == "requires_attention"
        assert s_up["task"]["recovery_status"] == "interrupted"
        assert s_up["task"]["lock_owner"] is None
        d_up = core2.call("RUN_RECOVERY_DIAGNOSTIC", {"task_id": t_up["id"]})
        assert d_up["recommendation"] == "inspect_remote_studio_required"

        # Scenario 8 check: Video ID preserved, resumes draft without re-upload
        s_det = core2.call("GET_UPLOAD_STATUS", {"task_id": t_det["id"]})
        assert s_det["task"]["upload_stage"] == "requires_attention"
        assert s_det["task"]["youtube_video_id"] == "YT_CRASH_DETAILS_008"
        d_det = core2.call("RUN_RECOVERY_DIAGNOSTIC", {"task_id": t_det["id"]})
        assert d_det["recommendation"] == "resume_existing_video_id"
        r_det = core2.call("EXECUTE_RECOVERY_ACTION", {"task_id": t_det["id"], "action": "resume"})
        assert r_det["task"]["upload_stage"] == "queued"
        assert r_det["task"]["youtube_video_id"] == "YT_CRASH_DETAILS_008"

        # Scenario 10 check: Post-upload interrupted before final verification -> Verify Again -> completed & recovered!
        s_ver = core2.call("GET_UPLOAD_STATUS", {"task_id": t_ver["id"]})
        assert s_ver["task"]["upload_stage"] == "requires_attention"
        assert s_ver["task"]["verification_status"] in ("not_verified", "pending", "partial", "unverified")
        r_ver = core2.call(
            "EXECUTE_RECOVERY_ACTION",
            {"task_id": t_ver["id"], "action": "verify_again", "note": "Verify without re-upload after restart"},
        )
        assert r_ver["task"]["upload_stage"] == "verifying"

        # Complete verification directly against existing Video ID
        core2.call(
            "RECORD_UPLOAD_VERIFICATION",
            {
                "task_id": t_ver["id"],
                "session_id": s_ver["task"]["last_session_id"],
                "overall_status": "verified",
                "file_upload_verified": True,
                "video_record_verified": True,
                "metadata_verified": True,
                "thumbnail_verified": False,
                "visibility_verified": True,
                "schedule_verified": True,
                "observed_video_id": "YT_CRASH_VERIFY_010",
                "observed_video_url": "https://youtu.be/YT_CRASH_VERIFY_010",
                "observed_title": vid_c["filename"],
                "observed_visibility": "private",
                "limitations": [],
                "details_json": "{}",
            },
        )
        final_ver = core2.call("GET_UPLOAD_STATUS", {"task_id": t_ver["id"]})
        assert final_ver["task"]["upload_stage"] == "completed"
        assert final_ver["task"]["verification_status"] == "verified"
        assert final_ver["task"]["recovery_status"] == "recovered"
        assert len(final_ver["recovery_events"]) >= 1
    finally:
        core2.stop()
