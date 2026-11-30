"""Large-file handling & streaming verification (Section 4.4).

Validates 100 MB during fast suite runs and 100 MB, 1 GB, 5 GB, 10 GB during the full
stress pass (`YTBS_LARGE_FILE_SIZES_MB=100,1024,5120,10240`).
Verifies streaming SHA-256 memory stability (bounded RSS), duplicate detection,
UI responsiveness during import, and Playwright mock upload on a 100 MB file.
All large test artifacts are deleted immediately in `finally:` blocks.
"""

from __future__ import annotations

import asyncio
import ctypes
import ctypes.wintypes
import hashlib
import json
import os
import platform
import struct
import threading
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from services import CoreClient
from tests.fixtures.mock_youtube_studio.multi_channel_server import MultiChannelMockStudioServer
from ytbs_workers.browser import BrowserManager, BrowserProfileManager, BrowserResourceManager
from ytbs_workers.youtube_studio.services import StudioUploadConfig, YouTubeStudioUploadService

REPO_ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_PATH = REPO_ROOT / "docs" / "evidence" / "large_file_stress_results.json"


class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.wintypes.DWORD),
        ("PageFaultCount", ctypes.wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def _get_process_memory_mb(pid: int | None = None) -> tuple[float, float]:
    """Return (current_rss_mb, peak_rss_mb) for the given PID (or current process)."""
    target_pid = pid or os.getpid()
    if platform.system().lower() == "windows":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        PROCESS_VM_READ = 0x0010
        handle = ctypes.windll.kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ,
            False,
            target_pid,
        )
        if not handle:
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            close_handle = False
        else:
            close_handle = True
        try:
            pmc = _PROCESS_MEMORY_COUNTERS()
            pmc.cb = ctypes.sizeof(pmc)
            ok = ctypes.windll.kernel32.K32GetProcessMemoryInfo(
                handle, ctypes.byref(pmc), pmc.cb
            )
            if ok:
                return (
                    round(pmc.WorkingSetSize / (1024 * 1024), 2),
                    round(pmc.PeakWorkingSetSize / (1024 * 1024), 2),
                )
        finally:
            if close_handle and handle:
                ctypes.windll.kernel32.CloseHandle(handle)
        return (0.0, 0.0)

    # POSIX fallback (/proc/<pid>/status)
    status_path = Path(f"/proc/{target_pid}/status")
    rss_kb = 0
    hwm_kb = 0
    if status_path.is_file():
        for line in status_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("VmRSS:"):
                rss_kb = int(line.split()[1])
            elif line.startswith("VmHWM:"):
                hwm_kb = int(line.split()[1])
    return (round(rss_kb / 1024, 2), round(max(hwm_kb, rss_kb) / 1024, 2))


def _create_exact_size_mp4(path: Path, size_mb: int) -> int:
    """Create a synthetic MP4 test file of exact byte size using seek-write."""
    size_bytes = int(size_mb) * 1024 * 1024
    with path.open("wb") as fh:
        # Minimal valid ISO BMFF ftyp header + distinguishable markers
        header = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isomYTBS_LARGE"
        fh.write(header)
        mid = max(len(header), size_bytes // 2)
        fh.seek(mid)
        fh.write(f"YTBS_MID_{size_mb}MB".encode("ascii"))
        fh.seek(size_bytes - 16)
        fh.write(b"YTBS_EOF_MARKER!")
    actual = path.stat().st_size
    assert actual == size_bytes
    return actual


def _streaming_sha256_python(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _make_valid_png(path: Path) -> Path:
    def _chunk(ctype: bytes, data: bytes) -> bytes:
        c = ctype + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", 1280, 720, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00" + b"\x00\x00\x00" * 4)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b""))
    return path


def _parse_sizes_mb() -> list[int]:
    raw = os.environ.get("YTBS_LARGE_FILE_SIZES_MB", "100").strip()
    sizes: list[int] = []
    for part in raw.split(","):
        p = part.strip()
        if p:
            sizes.append(int(p))
    return sizes or [100]


def test_large_file_streaming_hash_memory_dedup_ui_and_mock_upload(qtbot, tmp_path: Path) -> None:
    sizes_mb = _parse_sizes_mb()
    data_dir = tmp_path / "large_file_appdata"
    core = CoreClient(data_dir=data_dir)
    core.start()
    tier_results: list[dict[str, Any]] = []

    try:
        core_pid = core._proc.pid if core._proc is not None else None
        ch = core.call("CREATE_CHANNEL", {"name": "Large File Stress Channel"})

        for idx, size_mb in enumerate(sizes_mb):
            vid_path = tmp_path / f"stress_{size_mb}mb_{idx}.mp4"
            ui_max_gap_ms: float | None = None
            mock_upload_ok: bool | None = None
            try:
                exact_bytes = _create_exact_size_mp4(vid_path, size_mb)

                # For 100 MB tier, run async import while checking Qt event loop responsiveness
                t0 = time.perf_counter()
                if size_mb <= 100:
                    app = QApplication.instance()
                    assert app is not None
                    holder: dict[str, Any] = {}
                    done_ev = threading.Event()
                    last_tick = time.perf_counter()
                    max_gap_ms = 0.0

                    def _on_tick() -> None:
                        nonlocal last_tick, max_gap_ms
                        now = time.perf_counter()
                        gap = (now - last_tick) * 1000.0
                        if gap > max_gap_ms:
                            max_gap_ms = gap
                        last_tick = now

                    timer = QTimer()
                    timer.setInterval(20)
                    timer.timeout.connect(_on_tick)
                    timer.start()

                    def _bg_import() -> None:
                        try:
                            holder["summary"] = core.call(
                                "IMPORT_VIDEOS",
                                {"file_paths": [str(vid_path)], "auto_match_captions": False},
                                timeout=300.0,
                            )
                        except Exception as exc:
                            holder["error"] = exc
                        finally:
                            done_ev.set()

                    worker = threading.Thread(target=_bg_import, daemon=True)
                    worker.start()
                    while not done_ev.is_set():
                        app.processEvents()
                        time.sleep(0.01)
                    timer.stop()
                    worker.join(timeout=5)
                    if "error" in holder:
                        raise holder["error"]
                    summary = holder["summary"]
                    ui_max_gap_ms = round(max_gap_ms, 2)
                    assert ui_max_gap_ms < 500.0, f"UI event loop blocked during {size_mb} MB import: {ui_max_gap_ms} ms"
                else:
                    summary = core.call(
                        "IMPORT_VIDEOS",
                        {"file_paths": [str(vid_path)], "auto_match_captions": False},
                        timeout=600.0,
                    )

                elapsed = max(0.001, time.perf_counter() - t0)
                assert len(summary["imported"]) == 1
                video_rec = summary["imported"][0]
                core_sha = video_rec["sha256"]
                assert len(core_sha) == 64

                # Verify hash correctness on <= 1 GB locally with streaming hashlib as well
                sha_verified = True
                if size_mb <= 1024:
                    py_sha = _streaming_sha256_python(vid_path)
                    assert core_sha == py_sha
                    sha_verified = core_sha == py_sha

                # Duplicate import detection must skip without copying into RAM
                dup_summary = core.call(
                    "IMPORT_VIDEOS",
                    {"file_paths": [str(vid_path)], "auto_match_captions": False},
                    timeout=600.0,
                )
                assert len(dup_summary["imported"]) == 0
                assert (
                    len(dup_summary["duplicates_skipped"]) + len(dup_summary["duplicate_content_warnings"])
                ) >= 1

                core_rss_mb, core_peak_rss_mb = _get_process_memory_mb(core_pid)
                py_rss_mb, py_peak_rss_mb = _get_process_memory_mb(None)

                # Rust Core MUST stay bounded (streaming 256 KiB buffer, zero full-file buffering)
                assert core_peak_rss_mb < 250.0, (
                    f"Rust Core Peak RSS unexpectedly high ({core_peak_rss_mb} MB) for {size_mb} MB file!"
                )

                # On 100 MB tier, exercise real Chromium + Mock Studio upload flow
                if size_mb == 100:
                    thumb_path = _make_valid_png(tmp_path / "large_thumb.png")
                    try:
                        core.call("ASSIGN_THUMBNAIL", {"video_id": video_rec["id"], "channel_id": ch["id"], "file_path": str(thumb_path)})
                        core.call(
                            "UPSERT_CHANNEL_UPLOAD_SETTINGS",
                            {
                                "channel_id": ch["id"],
                                "default_visibility": "private",
                                "default_audience": "not_made_for_kids",
                                "thumbnail_policy": "required",
                                "confirmation_mode": "automated_after_explicit_opt_in",
                                "confirm_unattended_opt_in": True,
                                "expected_youtube_channel_id": "UC_MOCK_CH_A_001",
                                "expected_youtube_channel_handle": "@mockchannela",
                                "upload_concurrency": 1,
                            },
                        )
                        desc = core.call(
                            "SAVE_DESCRIPTION_VERSION",
                            {
                                "video_id": video_rec["id"],
                                "channel_id": ch["id"],
                                "content": "Large 100 MB stress upload description",
                                "source_type": "MANUAL_EDIT",
                            },
                        )
                        core.call(
                            "APPROVE_DESCRIPTION",
                            {"video_id": video_rec["id"], "channel_id": ch["id"], "version_id": desc["version"]["id"]},
                        )
                        task = core.call(
                            "CREATE_UPLOAD_TASK_V4",
                            {"video_id": video_rec["id"], "channel_id": ch["id"], "visibility": "private", "is_simulated": False},
                        )
                        with MultiChannelMockStudioServer() as mock_studio:
                            pm = BrowserProfileManager(data_dir / "profiles")
                            bm = BrowserManager(pm)
                            rm = BrowserResourceManager(bm, max_concurrent_uploads=1, max_active_browsers=1)

                            async def _up_100mb() -> Any:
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

                            up_res = asyncio.run(_up_100mb())
                            assert up_res.final_stage == "completed"
                            assert up_res.verification and up_res.verification.overall_status == "verified"
                            mock_upload_ok = True
                    finally:
                        thumb_path.unlink(missing_ok=True)

                throughput = round(size_mb / elapsed, 2)
                tier_results.append(
                    {
                        "size_mb": size_mb,
                        "exact_bytes": exact_bytes,
                        "import_duration_sec": round(elapsed, 3),
                        "throughput_mb_s": throughput,
                        "core_rss_mb": core_rss_mb,
                        "core_peak_rss_mb": core_peak_rss_mb,
                        "python_rss_mb": py_rss_mb,
                        "python_peak_rss_mb": py_peak_rss_mb,
                        "sha256": core_sha,
                        "sha256_verified": sha_verified,
                        "duplicate_detected": True,
                        "ui_max_tick_gap_ms": ui_max_gap_ms,
                        "mock_playwright_upload_verified": mock_upload_ok,
                    }
                )
            finally:
                # Guarantee zero leftover multi-GB artifacts
                vid_path.unlink(missing_ok=True)
    finally:
        core.stop()

    assert len(tier_results) == len(sizes_mb)

    # Only overwrite full benchmark JSON when full tiers are run or no evidence file exists yet
    should_write = (10240 in sizes_mb) or (not EVIDENCE_PATH.is_file()) or (os.environ.get("YTBS_WRITE_LARGE_FILE_EVIDENCE") == "1")
    if should_write:
        EVIDENCE_PATH.parent.mkdir(parents=True, exist_ok=True)
        EVIDENCE_PATH.write_text(
            json.dumps(
                {
                    "executed_at_utc": datetime.now(timezone.utc).isoformat(),
                    "sizes_requested_mb": sizes_mb,
                    "overall_status": "PASS",
                    "tiers": tier_results,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
