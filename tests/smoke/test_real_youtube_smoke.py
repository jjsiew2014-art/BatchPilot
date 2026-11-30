"""Opt-In Real YouTube Studio Smoke Test (NEVER executes during normal automated test runs).

Requires explicit user authorization via environment variables:
  YTBS_RUN_REAL_YOUTUBE_SMOKE=1
  YTBS_SMOKE_CHANNEL_ID=<internal channel UUID with manually authenticated browser profile>
  YTBS_SMOKE_VIDEO_PATH=<path to small private test video>
  YTBS_SMOKE_DATA_DIR=<app data directory containing authenticated profile>
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from services import CoreClient
from ytbs_workers.browser import BrowserManager, BrowserProfileManager, BrowserResourceManager
from ytbs_workers.youtube_studio.services import StudioUploadConfig, YouTubeStudioUploadService

_ENABLED = os.environ.get("YTBS_RUN_REAL_YOUTUBE_SMOKE") == "1"


@pytest.mark.skipif(
    not _ENABLED,
    reason="Opt-in real YouTube smoke test disabled by default. Set YTBS_RUN_REAL_YOUTUBE_SMOKE=1 to run manually.",
)
@pytest.mark.asyncio
async def test_opt_in_real_youtube_studio_private_smoke_upload() -> None:
    channel_id = os.environ["YTBS_SMOKE_CHANNEL_ID"].strip()
    video_path = Path(os.environ["YTBS_SMOKE_VIDEO_PATH"].strip())
    data_dir = Path(os.environ["YTBS_SMOKE_DATA_DIR"].strip())
    assert video_path.is_file(), f"Test video missing: {video_path}"

    core = CoreClient(data_dir=data_dir)
    core.start()
    pm = BrowserProfileManager(data_dir / "profiles")
    bm = BrowserManager(pm)
    rm = BrowserResourceManager(bm, max_concurrent_uploads=1, max_active_browsers=1)
    try:
        imp = core.call("IMPORT_VIDEOS", {"file_paths": [str(video_path)], "auto_match_captions": False})
        vid = imp["imported"][0]["id"] if imp["imported"] else core.call("LIST_VIDEOS", {"search": video_path.name})["videos"][0]["video"]["id"]
        saved = core.call(
            "SAVE_DESCRIPTION_VERSION",
            {
                "video_id": vid,
                "channel_id": channel_id,
                "content": "YT Batch Studio Opt-In Private Smoke Test Description",
                "source_type": "MANUAL_EDIT",
                "title_input": f"YTBS Private Smoke Test ({video_path.stem})",
                "confirm_overwrite_approved": True,
            },
        )
        core.call("APPROVE_DESCRIPTION", {"video_id": vid, "channel_id": channel_id, "version_id": saved["version"]["id"]})
        task = core.call(
            "CREATE_UPLOAD_TASK_V4",
            {
                "video_id": vid,
                "channel_id": channel_id,
                "visibility": "private",
                "confirmation_mode": "manual_confirmation",
                "allow_reupload": True,
                "is_simulated": False,
            },
        )
        svc = YouTubeStudioUploadService(
            core,
            rm,
            config=StudioUploadConfig(
                studio_base_url="https://studio.youtube.com",
                headless=False,
                keep_browser_open_on_attention=True,
                close_browser_on_complete=False,
                diagnostics_dir=str(data_dir / "diagnostics"),
            ),
        )
        outcome = await svc.execute_task(task["id"])
        assert outcome.final_stage in ("awaiting_confirmation", "completed")
    finally:
        await bm.close_all()
        core.stop()
