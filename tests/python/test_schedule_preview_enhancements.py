"""Unit and UI verification for Quick Upload Step 2 Schedule Preview enhancements."""

from __future__ import annotations

import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QLabel

from ui.components import StatusBadge
from ui.components.quick_upload_controls import (
    _extract_video_frame_jpeg,
    _pick_auto_thumbnail_seek_seconds,
    compute_video_frame_cache_key,
)
from ui.pages.quick_upload import QuickUploadPage


class _DummyCore:
    def __init__(self, preview_rows: list[dict] | None = None) -> None:
        self._preview_rows = preview_rows or []
        self.last_preview_payload: dict | None = None

    def call(self, cmd: str, payload: dict | None = None):
        if cmd == "LIST_CHANNELS":
            return {
                "channels": [
                    {
                        "id": "ch-1",
                        "name": "JJ Siew",
                        "handle": "@jjsiew",
                        "verified_channel_id": "UCzTF7PicoN6cvglUWwwRtxQ",
                        "timezone": "Asia/Kuala_Lumpur",
                        "is_enabled": True,
                        "status": "connected",
                        "browser_profile_dir": "",
                    }
                ]
            }
        if cmd == "LIST_BROWSER_PROFILES":
            return {"profiles": []}
        if cmd == "LIST_TEMPLATES":
            return {"templates": []}
        if cmd == "GET_APP_SETTING":
            return {"value": None}
        if cmd == "GET_CALENDAR_EVENTS":
            return {"events": [], "publications": []}
        if cmd == "LIST_PLAYLISTS":
            return {"playlists": []}
        if cmd == "LIST_UPLOAD_BATCHES":
            return {"batches": []}
        if cmd == "PREVIEW_QUICK_BATCH_SCHEDULE":
            self.last_preview_payload = payload or {}
            rows = []
            for idx, it in enumerate((payload or {}).get("items") or []):
                st = "READY"
                warns: list[str] = []
                if idx == 1:
                    st = "WARNING"
                    warns = ["Close to existing slot"]
                elif idx == 2:
                    st = "CONFLICT"
                    warns = ["Slot conflict"]
                rows.append(
                    {
                        "item_key": it["item_key"],
                        "title": it["title"],
                        "channel_id": (payload or {}).get("channel_id"),
                        "channel_name": "JJ Siew",
                        "publication_date": (date.today() + timedelta(days=1)).isoformat(),
                        "publication_time": f"{10 + idx * 2:02d}:00",
                        "local_datetime": f"{(date.today() + timedelta(days=1)).isoformat()}T{10 + idx * 2:02d}:00",
                        "timezone": (payload or {}).get("timezone") or "Asia/Kuala_Lumpur",
                        "is_manual_override": idx == 1,
                        "schedule_status": st,
                        "warnings": warns,
                    }
                )
            return {
                "valid_count": 2,
                "conflict_count": 1,
                "unscheduled_count": 0,
                "days_used": 1,
                "timezone": (payload or {}).get("timezone") or "Asia/Kuala_Lumpur",
                "rows": rows,
                "unscheduled_items": [],
                "errors": [],
                "warnings": [],
            }
        return {}


class _DummyWorkers:
    class _TplEngine:
        def render(self, *_args, **_kwargs):
            return ""

    template_engine = _TplEngine()

    def __init__(self) -> None:
        pass


def _make_sample_png(path: Path, color: tuple[int, int, int]) -> None:
    img = QImage(320, 180, QImage.Format.Format_RGB32)
    img.fill(QColor(*color))
    assert img.save(str(path), "PNG")


def test_pick_auto_thumbnail_seek_seconds():
    # Long video -> 25% mark (matches YouTube Studio avoiding black intros)
    assert _pick_auto_thumbnail_seek_seconds(40.0)[0] == pytest.approx(10.0)
    # Very short video -> midpoint
    assert _pick_auto_thumbnail_seek_seconds(1.2)[0] == pytest.approx(0.6)
    # Unknown duration -> 1.0s then 0.0s fallback
    assert _pick_auto_thumbnail_seek_seconds(None) == [1.0, 0.0]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_extract_video_frame_jpeg_real_mp4(tmp_path: Path):
    mp4 = tmp_path / "sample.mp4"
    res = subprocess.run(
        [
            shutil.which("ffmpeg"),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x180:rate=10:duration=4",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(mp4),
        ],
        check=False,
        capture_output=True,
    )
    assert res.returncode == 0 and mp4.is_file()
    key = compute_video_frame_cache_key(str(mp4), 4.0)
    jpg = _extract_video_frame_jpeg(str(mp4), key, 4.0)
    assert jpg is not None and jpg.is_file() and jpg.stat().st_size > 0
    img = QImage(str(jpg))
    assert not img.isNull()
    assert img.width() == 160 and img.height() == 90


def test_schedule_preview_title_thumbs_avatar_widths_and_badges(qtbot, tmp_path: Path):
    custom_thumb = tmp_path / "custom_cover.png"
    _make_sample_png(custom_thumb, (99, 102, 241))

    avatar_png = tmp_path / "ch_avatar.png"
    _make_sample_png(avatar_png, (16, 185, 129))

    real_mp4 = tmp_path / "auto_frame.mp4"
    if shutil.which("ffmpeg"):
        subprocess.run(
            [
                shutil.which("ffmpeg"),
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=#3B82F6:s=320x180:d=4",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(real_mp4),
            ],
            check=True,
        )
    else:
        real_mp4.write_bytes(b"fake")

    bad_mp4 = tmp_path / "invalid.mp4"
    bad_mp4.write_bytes(b"not a real video")

    core = _DummyCore()
    workers = _DummyWorkers()
    page = QuickUploadPage(core, workers, lambda *_args: None)
    qtbot.addWidget(page)
    page._channel_profiles_by_id = {"ch-1": {"avatar_cache_path": str(avatar_png)}}

    page._items = [
        {
            "item_key": "k1",
            "filename": "RAW_CAM_0001.mp4",
            "video_path": str(real_mp4),
            "title": "Final Upload Title #1 (Custom Cover)",
            "thumbnail_override": str(custom_thumb),
            "selected": True,
            "file_size": 2_400_000,
            "duration_seconds": 4.0,
        },
        {
            "item_key": "k2",
            "filename": "RAW_CAM_0002.mp4",
            "video_path": str(real_mp4),
            "title": "Final YouTube Title #2 (Auto Frame)",
            "thumbnail_override": None,
            "selected": True,
            "file_size": 2_400_000,
            "duration_seconds": 4.0,
        },
        {
            "item_key": "k3",
            "filename": "RAW_CAM_0003.mp4",
            "video_path": str(bad_mp4),
            "title": "Final YouTube Title #3 (Fallback)",
            "thumbnail_override": None,
            "selected": True,
            "file_size": 1_200_000,
            "duration_seconds": None,
        },
    ]

    page.vis_schedule.setChecked(True)
    page._recompute_and_refresh_tables()
    qtbot.wait(300)

    tbl = page.schedule_table
    assert tbl.rowCount() == 3

    # 1. Final YouTube upload title sent to preview AND shown in col 0 (not raw filename)
    assert core.last_preview_payload is not None
    sent_titles = [it["title"] for it in core.last_preview_payload["items"]]
    assert sent_titles == [
        "Final Upload Title #1 (Custom Cover)",
        "Final YouTube Title #2 (Auto Frame)",
        "Final YouTube Title #3 (Fallback)",
    ]
    for row_idx, expected_title in enumerate(sent_titles):
        it0 = tbl.item(row_idx, 0)
        assert it0 is not None
        assert it0.data(Qt.ItemDataRole.UserRole) == f"k{row_idx + 1}"
        w0 = tbl.cellWidget(row_idx, 0)
        assert w0 is not None
        ttl_lbl = w0.findChild(QLabel, "ScheduleVideoTitleLabel")
        assert ttl_lbl is not None
        assert ttl_lbl.fullText() == expected_title
        thumb_lbl = w0.findChild(QLabel, "ScheduleThumbLabel")
        assert thumb_lbl is not None
        assert thumb_lbl.width() == 80 and thumb_lbl.height() == 45
        assert thumb_lbl.pixmap() is not None and not thumb_lbl.pixmap().isNull()

    # Wait briefly for async video frame extraction cache if ffmpeg is present
    if shutil.which("ffmpeg"):
        vkey = compute_video_frame_cache_key(str(real_mp4), 4.0)
        qtbot.waitUntil(lambda: vkey in page._VIDEO_FRAME_THUMB_CACHE, timeout=5000)
        assert not page._VIDEO_FRAME_THUMB_CACHE[vkey].isNull()

    # 2. Channel column has circular avatar widget + expanded width
    assert tbl.columnWidth(1) >= 140
    w1 = tbl.cellWidget(0, 1)
    assert w1 is not None
    av_lbl = w1.findChild(QLabel, "ScheduleChannelAvatarLabel")
    assert av_lbl is not None and av_lbl.pixmap() is not None and not av_lbl.pixmap().isNull()
    ch_name_lbl = w1.findChild(QLabel, "ScheduleChannelNameLabel")
    assert ch_name_lbl is not None and ch_name_lbl.fullText() == "JJ Siew"

    # 3. Timezone column has expanded width
    assert tbl.columnWidth(4) >= 150

    # 4. Status column renders unified StatusBadge pills
    assert tbl.columnWidth(6) >= 100
    expected_badges = [("Ready", "ready"), ("Warning", "warning"), ("Conflict", "error")]
    for row_idx, (exp_text, exp_key) in enumerate(expected_badges):
        ws = tbl.cellWidget(row_idx, 6)
        assert ws is not None
        badge = ws.findChild(StatusBadge)
        assert badge is not None
        assert badge._raw_text == exp_text
        assert badge._status_key == exp_key
        assert "border-radius: 10px" in badge.styleSheet()

    # 5. Row selection contract intact
    tbl.selectRow(1)
    sel = page._selected_schedule_item()
    assert sel is not None and sel["item_key"] == "k2"

    # 6. Editing item title in Inspector updates Schedule Preview immediately
    page._focused_item_key = "k2"
    page.insp_title_edit.setText("Updated Final YouTube Title #2")
    page._on_inspector_edited()
    w0_updated = tbl.cellWidget(1, 0)
    assert w0_updated is not None
    ttl_updated = w0_updated.findChild(QLabel, "ScheduleVideoTitleLabel")
    assert ttl_updated is not None and ttl_updated.fullText() == "Updated Final YouTube Title #2"

    # 7. Manual Override date picker has generous horizontal width
    assert page.manual_sched_date.minimumWidth() >= 200

    # 8. Immediate Publish Summary (Private / Unlisted / Public) matches Schedule Preview presentation
    imm = page._imm_table
    for radio, exp_vis, exp_tone in (
        (page.vis_private, "Private", "pending"),
        (page.vis_unlisted, "Unlisted", "warning"),
        (page.vis_public, "Public", "success"),
    ):
        radio.setChecked(True)
        page._recompute_and_refresh_tables()
        assert imm.rowCount() == 3
        assert imm.columnWidth(2) >= 160
        assert imm.columnWidth(3) >= 100
        w_vid = imm.cellWidget(1, 1)
        assert w_vid is not None
        imm_ttl = w_vid.findChild(QLabel, "ScheduleVideoTitleLabel")
        assert imm_ttl is not None and imm_ttl.fullText() == "Updated Final YouTube Title #2"
        imm_thumb = w_vid.findChild(QLabel, "ScheduleThumbLabel")
        assert imm_thumb is not None and imm_thumb.width() == 80 and imm_thumb.height() == 45
        w_ch = imm.cellWidget(1, 2)
        assert w_ch is not None
        imm_av = w_ch.findChild(QLabel, "ScheduleChannelAvatarLabel")
        assert imm_av is not None and imm_av.pixmap() is not None and not imm_av.pixmap().isNull()
        w_vis = imm.cellWidget(1, 3)
        assert w_vis is not None
        imm_badge = w_vis.findChild(StatusBadge)
        assert imm_badge is not None
        assert imm_badge._raw_text == exp_vis
        assert imm_badge._status_key == exp_tone
        assert "border-radius: 10px" in imm_badge.styleSheet()
        if exp_vis == "Public":
            assert "#38C998" in imm_badge.styleSheet() or "#047857" in imm_badge.styleSheet()

    # 9. Step 0 Prepare Media Queue embeds 80x45 thumbnail + filename + attribute in Video File (col 1)
    q_tbl = page.preview_table
    assert q_tbl.rowCount() == 3
    assert q_tbl.columnCount() == 9
    assert q_tbl.verticalHeader().defaultSectionSize() == 60
    # Row 0 has custom cover
    qw0 = q_tbl.cellWidget(0, 1)
    assert qw0 is not None
    q_img0 = qw0.findChild(QLabel, "ThumbPreviewLabel")
    q_fn0 = qw0.findChild(QLabel, "QueueVideoFileLabel")
    q_lbl0 = qw0.findChild(QLabel, "ThumbStatusLabel")
    assert q_img0 is not None and q_img0.width() == 80 and q_img0.height() == 45
    assert q_fn0 is not None and q_fn0.fullText() == "RAW_CAM_0001.mp4"
    assert q_lbl0 is not None and q_lbl0.fullText() == "Override"
    # Row 1 has no custom cover -> "Snapshot from Video" + auto-extracted frame
    qw1 = q_tbl.cellWidget(1, 1)
    assert qw1 is not None
    q_img1 = qw1.findChild(QLabel, "ThumbPreviewLabel")
    q_fn1 = qw1.findChild(QLabel, "QueueVideoFileLabel")
    q_lbl1 = qw1.findChild(QLabel, "ThumbStatusLabel")
    assert q_img1 is not None and q_img1.width() == 80 and q_img1.height() == 45
    assert q_img1.pixmap() is not None and not q_img1.pixmap().isNull()
    assert q_fn1 is not None and q_fn1.fullText() == "RAW_CAM_0002.mp4"
    assert q_lbl1 is not None and q_lbl1.fullText() == "Snapshot from Video"
    # Underlying helper status stays "None" for compatibility
    assert page._resolved_items[1]["thumb_status"] == "None"

    # 10. Step 0 Prepare Media Queue Grid View shows auto-frame thumbnails + source label
    page._set_queue_view_mode("grid")
    qtbot.wait(100)
    assert len(page._grid_cards) == 3
    g1 = page._grid_cards["k1"]
    g2 = page._grid_cards["k2"]
    g3 = page._grid_cards["k3"]
    assert g1.thumb_lbl.pixmap() is not None and not g1.thumb_lbl.pixmap().isNull()
    assert g1.thumb_source_lbl.text() == "Override"
    assert g2.thumb_lbl.pixmap() is not None and not g2.thumb_lbl.pixmap().isNull()
    assert g2.thumb_source_lbl.text() == "Snapshot from Video"
    assert g3.thumb_lbl.pixmap() is not None and not g3.thumb_lbl.pixmap().isNull()
    assert g3.thumb_source_lbl.text() == "Snapshot from Video"

    # 11. Step 3 Publish Upload Queue matches Schedule Preview layout & keeps 7-col URL contract
    page._active_task_ids = ["t1", "t2", "t3"]
    page._task_rows = {
        "t1": {
            "id": "t1",
            "title": "Final Upload Title #1 (Custom Cover)",
            "video_path": str(real_mp4),
            "video_filename": "RAW_CAM_0001.mp4",
            "channel_id": "ch-1",
            "channel_name": "JJ Siew",
            "upload_stage": "completed",
            "progress_percent": 100,
            "youtube_video_id": "abc123XYZ",
        },
        "t2": {
            "id": "t2",
            "title": "Updated Final YouTube Title #2",
            "video_path": str(real_mp4),
            "video_filename": "RAW_CAM_0002.mp4",
            "channel_id": "ch-1",
            "channel_name": "JJ Siew",
            "upload_stage": "uploading",
            "progress_percent": 58,
        },
        "t3": {
            "id": "t3",
            "title": "Final YouTube Title #3 (Fallback)",
            "video_path": str(bad_mp4),
            "video_filename": "RAW_CAM_0003.mp4",
            "channel_id": "ch-1",
            "channel_name": "JJ Siew",
            "upload_stage": "failed",
            "progress_percent": 12,
            "error_message": "Network reset",
        },
    }
    page.set_step(2)
    page._refresh_progress_panel()
    qtbot.wait(100)
    pt = page.progress_table
    assert pt.columnCount() == 7
    assert pt.rowCount() == 3
    assert pt.verticalHeader().defaultSectionSize() == 60
    assert pt.horizontalHeaderItem(1).text() == "Video"
    assert pt.horizontalHeaderItem(2).text() == "Channel"
    assert pt.horizontalHeaderItem(5).text() == "YouTube URL"
    # Col 1 Video cell: 80x45 thumb + title + size · duration meta
    pv0 = pt.cellWidget(0, 1)
    assert pv0 is not None
    p_th0 = pv0.findChild(QLabel, "PublishQueueThumbLabel")
    p_ttl0 = pv0.findChild(QLabel, "PublishQueueTitleLabel")
    p_meta0 = pv0.findChild(QLabel, "PublishQueueMetaLabel")
    assert p_th0 is not None and p_th0.width() == 80 and p_th0.height() == 45
    assert p_ttl0 is not None and p_ttl0.fullText() == "Final Upload Title #1 (Custom Cover)"
    assert p_meta0 is not None and "MB" in p_meta0.fullText() and "00:04" in p_meta0.fullText()
    # Col 2 Channel cell: circular avatar + name
    pch0 = pt.cellWidget(0, 2)
    assert pch0 is not None
    p_av0 = pch0.findChild(QLabel, "ScheduleChannelAvatarLabel")
    p_cn0 = pch0.findChild(QLabel, "ScheduleChannelNameLabel")
    assert p_av0 is not None and p_av0.pixmap() is not None and not p_av0.pixmap().isNull()
    assert p_cn0 is not None and p_cn0.fullText() == "JJ Siew"
    # Col 5 URL contract intact
    url_it = pt.item(0, 5)
    assert url_it is not None and url_it.data(Qt.ItemDataRole.UserRole) == "https://youtu.be/abc123XYZ"
    assert pt.cellWidget(0, 5) is not None
