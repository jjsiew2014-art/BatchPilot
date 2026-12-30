"""Unit & Qt UI tests for Upload Queue single-task and bulk-task editing before batch upload."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from PySide6.QtCore import QDate, QItemSelectionModel, Qt, QTime
from PySide6.QtWidgets import QDialog

from ui.pages.upload_queue import UploadQueuePage
from ui.dialogs.edit_upload_task_dialog import (
    BulkEditUploadTasksDialog,
    EditUploadTaskDialog,
)
from ui.i18n import apply_language, tr
from ui.styles.theme_manager import apply_theme


class _DummyWorkers:
    def get_browser_resource_snapshot(self) -> dict[str, int]:
        return {"active_uploads": 0, "max_concurrent_uploads": 1, "max_active_browsers": 2}


class _DummyCore:
    def __init__(self, tasks: list[dict[str, Any]], *, thumb_policy: str = "optional") -> None:
        self.tasks = [dict(t) for t in tasks]
        self.thumb_policy = thumb_policy
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def call_async(self, cmd: str, payload: dict[str, Any], *, on_success=None, on_error=None) -> None:
        self.calls.append((cmd, dict(payload)))
        if cmd == "LIST_CHANNELS" and on_success:
            on_success(
                {
                    "channels": [
                        {"id": "ch_1", "name": "Studio Alpha", "is_enabled": True},
                        {"id": "ch_2", "name": "Studio Beta", "is_enabled": True},
                    ]
                }
            )
        elif cmd == "LIST_BROWSER_PROFILES" and on_success:
            on_success({"profiles": []})
        elif cmd == "GET_CHANNEL_QUICK_CONTEXT" and on_success:
            on_success(
                {
                    "playlists": [
                        {"title": "Ambient 4K"},
                        {"title": "Study Mix"},
                    ],
                    "templates": [
                        {
                            "id": "tpl_1",
                            "name": "Standard Intro",
                            "content": "Watch {{title}} on {{channel_name}}!",
                        }
                    ],
                    "tag_templates": [
                        {
                            "id": "tt_1",
                            "name": "LoFi Pack",
                            "tags_json": '["lofi", "focus"]',
                        }
                    ],
                    "upload_settings": {
                        "thumbnail_policy": self.thumb_policy,
                    },
                }
            )
        elif cmd == "GET_UPLOAD_QUEUE" and on_success:
            on_success({"tasks": [dict(t) for t in self.tasks]})
        elif cmd == "GET_UPLOAD_STATUS" and on_success:
            tid = payload.get("task_id")
            match = next((t for t in self.tasks if t.get("id") == tid), None)
            on_success({"task": match or {}, "artifacts": []})
        elif cmd == "UPDATE_UPLOAD_TASK_V4" and on_success:
            tid = payload.get("task_id")
            updated = None
            for t in self.tasks:
                if t.get("id") == tid:
                    if "title" in payload:
                        t["title"] = payload["title"]
                    if "description" in payload:
                        t["description"] = payload["description"]
                    if "visibility" in payload:
                        t["visibility"] = payload["visibility"]
                    if "tags" in payload:
                        import json

                        t["tags_json"] = json.dumps(payload["tags"])
                    if "playlist_names" in payload:
                        import json

                        t["playlist_names_json"] = json.dumps(payload["playlist_names"])
                        t["playlist_name"] = payload["playlist_names"][0] if payload["playlist_names"] else ""
                    if "thumbnail_file_path" in payload:
                        t["thumbnail_file_path"] = payload["thumbnail_file_path"] or None
                    if "subtitle_file_path" in payload:
                        t["subtitle_file_path"] = payload["subtitle_file_path"] or None
                    if "subtitle_enabled" in payload:
                        t["subtitle_enabled"] = bool(payload["subtitle_enabled"])
                    if "subtitle_language" in payload:
                        t["subtitle_language"] = payload["subtitle_language"]
                    if payload.get("reset_to_queued"):
                        t["upload_stage"] = "queued"
                        t["error_message"] = None
                    updated = dict(t)
                    break
            on_success(updated or {})
        elif cmd == "BULK_UPDATE_UPLOAD_TASKS_V4" and on_success:
            ids = set(payload.get("task_ids") or [])
            out = []
            for t in self.tasks:
                if t.get("id") in ids:
                    if "visibility" in payload:
                        t["visibility"] = payload["visibility"]
                    out.append(dict(t))
            on_success({"tasks": out})


def _make_sample_tasks(tmp_path: Path) -> list[dict[str, Any]]:
    thumb = tmp_path / "cover.jpg"
    thumb.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 64)
    srt = tmp_path / "ep01.srt"
    srt.write_text("1\n00:00:01,000 --> 00:00:03,000\nHello\n", encoding="utf-8")
    return [
        {
            "id": "t_queued_1",
            "is_simulated": False,
            "video_filename": "Ep01_Rain.mp4",
            "video_file_path": str(tmp_path / "Ep01_Rain.mp4"),
            "video_file_size": 1024 * 1024 * 5,
            "title": "Rain Study Beats",
            "description": "Original desc",
            "channel_id": "ch_1",
            "channel_name": "Studio Alpha",
            "visibility": "private",
            "scheduled_timezone": "UTC",
            "audience_setting": "not_made_for_kids",
            "altered_content": "unset",
            "tags_json": '["rain", "study"]',
            "playlist_name": "Ambient 4K",
            "playlist_names_json": '["Ambient 4K"]',
            "confirmation_mode": "manual_confirmation",
            "thumbnail_file_path": str(thumb),
            "subtitle_file_path": str(srt),
            "subtitle_language": "en",
            "subtitle_enabled": True,
            "upload_stage": "queued",
            "progress_percent": 0,
            "verification_status": "not_verified",
            "youtube_video_id": None,
            "retry_count": 0,
            "max_retries": 3,
        },
        {
            "id": "t_failed_2",
            "is_simulated": False,
            "video_filename": "Ep02_Forest.mp4",
            "video_file_path": str(tmp_path / "Ep02_Forest.mp4"),
            "video_file_size": 1024 * 1024 * 8,
            "title": "Forest Morning Walk",
            "description": "",
            "channel_id": "ch_1",
            "channel_name": "Studio Alpha",
            "visibility": "unlisted",
            "scheduled_timezone": "UTC",
            "audience_setting": "not_made_for_kids",
            "altered_content": "no",
            "tags_json": "[]",
            "playlist_name": "",
            "playlist_names_json": "[]",
            "confirmation_mode": "manual_confirmation",
            "upload_stage": "failed",
            "progress_percent": 20,
            "verification_status": "not_verified",
            "youtube_video_id": "YT_DRAFT_99",
            "error_message": "Timeout during metadata save",
            "retry_count": 1,
            "max_retries": 3,
        },
        {
            "id": "t_active_3",
            "is_simulated": False,
            "video_filename": "Ep03_Active.mp4",
            "title": "Currently Uploading",
            "channel_id": "ch_1",
            "channel_name": "Studio Alpha",
            "visibility": "public",
            "upload_stage": "uploading",
            "progress_percent": 45,
            "verification_status": "not_verified",
            "retry_count": 0,
            "max_retries": 3,
        },
    ]


def test_edit_upload_task_dialog_hydration_templates_and_validation(qtbot, tmp_path: Path) -> None:
    tasks = _make_sample_tasks(tmp_path)
    auto_at = (datetime.now(timezone.utc) + timedelta(hours=3)).replace(second=0, microsecond=0)
    tasks[0]["auto_upload_enabled"] = True
    tasks[0]["auto_upload_at_utc"] = auto_at.isoformat().replace("+00:00", "Z")

    core = _DummyCore(tasks, thumb_policy="required")
    channels = [
        {"id": "ch_1", "name": "Studio Alpha", "is_enabled": True},
        {"id": "ch_2", "name": "Studio Beta", "is_enabled": True},
    ]
    dlg = EditUploadTaskDialog(tasks[0], channels=channels, core=core)
    qtbot.addWidget(dlg)

    # Initial hydration + channel context load
    assert dlg.title_edit.text() == "Rain Study Beats"
    assert dlg.desc_edit.toPlainText() == "Original desc"
    assert dlg.tags_edit.text() == "rain, study"
    assert dlg.channel_combo.isEnabled() is True
    assert dlg.save_btn.isEnabled() is True
    assert dlg.playlists_list.count() == 2  # Ambient 4K + Study Mix

    # Apply description template & append tag template
    tpl_idx = dlg.desc_tpl_combo.findData("tpl_1")
    assert tpl_idx >= 0
    dlg.desc_tpl_combo.setCurrentIndex(tpl_idx)
    dlg.apply_desc_tpl_btn.click()
    assert "Watch Rain Study Beats on Studio Alpha!" in dlg.desc_edit.toPlainText()

    tt_idx = dlg.tag_tpl_combo.findData("tt_1")
    assert tt_idx >= 0
    dlg.tag_tpl_combo.setCurrentIndex(tt_idx)
    dlg.apply_tag_tpl_btn.click()
    assert "lofi" in dlg.tags_edit.text()
    assert "focus" in dlg.tags_edit.text()

    # Add custom playlist
    dlg.custom_playlist_edit.setText("Late Night Chill")
    dlg.add_playlist_btn.click()
    assert "Late Night Chill" in dlg._checked_playlists()

    # Empty title disables Save
    dlg.title_edit.setText("   ")
    assert dlg.save_btn.isEnabled() is False
    dlg.title_edit.setText("Updated Rain Study Beats")
    assert dlg.save_btn.isEnabled() is True

    # Clearing thumbnail when policy is required disables Save
    dlg._clear_thumbnail()
    assert dlg.save_btn.isEnabled() is False
    dlg._current_thumb_path = tasks[0]["thumbnail_file_path"]
    dlg._thumb_modified = False
    dlg._update_validation()
    assert dlg.save_btn.isEnabled() is True

    # Scheduled publish earlier than Auto-Upload + 15m disables Save
    vis_sched = dlg.visibility_combo.findData("scheduled")
    dlg.visibility_combo.setCurrentIndex(vis_sched)
    tz_utc = dlg.sched_tz_combo.findData("UTC")
    dlg.sched_tz_combo.setCurrentIndex(tz_utc)
    too_close = auto_at + timedelta(minutes=5)
    dlg.sched_date_edit.setDate(QDate(too_close.year, too_close.month, too_close.day))
    dlg.sched_time_edit.setTime(QTime(too_close.hour, too_close.minute))
    assert dlg.save_btn.isEnabled() is False

    # Scheduled publish 1 hour after Auto-Upload enables Save
    good_dt = auto_at + timedelta(hours=1)
    dlg.sched_date_edit.setDate(QDate(good_dt.year, good_dt.month, good_dt.day))
    dlg.sched_time_edit.setTime(QTime(good_dt.hour, good_dt.minute))
    dlg.premiere_cb.setChecked(True)
    assert dlg.save_btn.isEnabled() is True

    pl = dlg.payload()
    assert pl["task_id"] == "t_queued_1"
    assert pl["title"] == "Updated Rain Study Beats"
    assert pl["visibility"] == "scheduled"
    assert pl["set_as_premiere"] is True
    assert "thumbnail_file_path" not in pl  # unchanged thumbnail not resent
    assert "Late Night Chill" in pl["playlist_names"]

    # Task with existing youtube_video_id locks channel selector & defaults reset_to_queued checked
    dlg_failed = EditUploadTaskDialog(tasks[1], channels=channels, core=core)
    qtbot.addWidget(dlg_failed)
    assert dlg_failed.channel_combo.isEnabled() is False
    assert dlg_failed.reset_queued_cb.isHidden() is False
    assert dlg_failed.reset_queued_cb.isChecked() is True
    assert "channel_id" not in dlg_failed.payload()
    assert dlg_failed.payload()["reset_to_queued"] is True


def test_bulk_edit_upload_tasks_dialog_opt_in_payload(qtbot, tmp_path: Path) -> None:
    tasks = _make_sample_tasks(tmp_path)[:2]  # t_queued_1 (no draft) + t_failed_2 (has draft)
    core = _DummyCore(tasks)
    dlg = BulkEditUploadTasksDialog(
        tasks,
        channels=[{"id": "ch_1", "name": "Studio Alpha", "is_enabled": True}],
        core=core,
    )
    qtbot.addWidget(dlg)

    # No checkbox checked -> Save disabled; channel disabled because tasks[1] has youtube_video_id
    assert dlg.save_btn.isEnabled() is False
    assert dlg.cb_channel.isEnabled() is False
    assert dlg.cb_reset_queued.isHidden() is False

    # Check only Tags (append) and Audience
    dlg.cb_tags.setChecked(True)
    dlg.tags_mode_combo.setCurrentIndex(dlg.tags_mode_combo.findData("append"))
    dlg.tags_edit.setText("chill, 2026")

    dlg.cb_audience.setChecked(True)
    dlg.audience_combo.setCurrentIndex(dlg.audience_combo.findData("made_for_kids"))
    assert dlg.save_btn.isEnabled() is True

    pl = dlg.payload()
    assert pl["task_ids"] == ["t_queued_1", "t_failed_2"]
    assert pl["tags"] == ["chill", "2026"]
    assert pl["tags_mode"] == "append"
    assert pl["audience_setting"] == "made_for_kids"
    assert "visibility" not in pl
    assert "description" not in pl
    assert "channel_id" not in pl


def test_upload_queue_page_edit_entries_and_i18n(qtbot, tmp_path: Path, monkeypatch) -> None:
    tasks = _make_sample_tasks(tmp_path)
    core = _DummyCore(tasks)
    notifs: list[tuple[str, bool]] = []
    page = UploadQueuePage(core, _DummyWorkers(), lambda m, err=False: notifs.append((m, err)))  # type: ignore[arg-type]
    qtbot.addWidget(page)
    page.resize(1440, 860)
    page.show()
    page.refresh()
    qtbot.wait(30)

    # Row 0 (queued) -> Edit… & Edit Details enabled, Inspector shows playlists/tags/assets
    page._table.selectRow(0)
    assert page._edit_btn.isEnabled() is True
    assert page._edit_btn.text() == "Edit…"
    assert page._edit_insp_btn.isEnabled() is True
    assert "Ambient 4K" in page._kv_playlists.text()
    assert "rain, study" in page._kv_tags.text()
    assert "Custom Thumb ✓" in page._kv_assets.text()
    assert "SRT (en)" in page._kv_assets.text()

    # Row 2 (uploading) -> Edit disabled, double-click blocked with notification
    page._table.selectRow(2)
    assert page._edit_btn.isEnabled() is False
    assert page._edit_insp_btn.isEnabled() is False
    page._on_table_double_clicked(2, 0)
    assert any(err for _, err in notifs)

    # Multi-select Row 0 (queued) + Row 1 (failed) -> Batch Edit… enabled
    page._table.selectRow(0)
    sm = page._table.selectionModel()
    sm.select(
        page._table.model().index(1, 0),
        QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows,
    )
    assert page._edit_btn.isEnabled() is True
    assert page._edit_btn.text() == "Batch Edit…"

    # Trigger Batch Edit -> sends BULK_UPDATE_UPLOAD_TASKS_V4
    monkeypatch.setattr(BulkEditUploadTasksDialog, "exec", lambda _self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(
        BulkEditUploadTasksDialog,
        "payload",
        lambda _self: {"task_ids": ["t_queued_1", "t_failed_2"], "visibility": "public"},
    )
    page._edit_btn.click()
    assert any(cmd == "BULK_UPDATE_UPLOAD_TASKS_V4" for cmd, _ in core.calls)

    # Single edit via double-click on Row 0 -> sends UPDATE_UPLOAD_TASK_V4 & refreshes inspector
    page._table.selectRow(0)
    monkeypatch.setattr(EditUploadTaskDialog, "exec", lambda _self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(
        EditUploadTaskDialog,
        "payload",
        lambda _self: {
            "task_id": "t_queued_1",
            "title": "Edited Title Live",
            "tags": ["newtag"],
            "playlist_names": ["Study Mix"],
        },
    )
    page._on_table_double_clicked(0, 0)
    assert any(cmd == "UPDATE_UPLOAD_TASK_V4" for cmd, _ in core.calls)
    assert "Study Mix" in page._kv_playlists.text()
    assert "newtag" in page._kv_tags.text()

    # Theme refresh + zh_CN localization
    apply_theme("light")
    page.refresh_theme()
    apply_theme("dark")
    page.refresh_theme()

    apply_language("zh_CN")
    try:
        assert tr("Edit…") == "编辑…"
        assert tr("Batch Edit…") == "批量编辑…"
        assert tr("Edit Queued Video") == "编辑队列中的视频"
        assert tr("Batch Edit 3 Tasks…") == "批量编辑 3 个任务…"
    finally:
        apply_language("en")


def test_upload_queue_edit_e2e_with_real_rust_core(tmp_path: Path) -> None:
    """Real IPC round-trip: UPDATE_UPLOAD_TASK_V4 & BULK_UPDATE_UPLOAD_TASKS_V4 persist to SQLite."""
    from services.core_client import CoreClient

    data_dir = tmp_path / "appdata_edit_e2e"
    data_dir.mkdir(parents=True, exist_ok=True)
    core = CoreClient(data_dir=data_dir)
    core.start()
    try:
        ch = core.call("CREATE_CHANNEL", {"name": "E2E Edit Channel"})
        v1 = tmp_path / "e2e_v1.mp4"
        v2 = tmp_path / "e2e_v2.mp4"
        v1.write_bytes(b"E2E_VIDEO_ONE_BYTES")
        v2.write_bytes(b"E2E_VIDEO_TWO_BYTES")
        imp = core.call("IMPORT_VIDEOS", {"file_paths": [str(v1), str(v2)], "auto_match_captions": False})
        vids = imp["imported"]
        for vo in vids:
            ver = core.call(
                "SAVE_DESCRIPTION_VERSION",
                {
                    "video_id": vo["id"],
                    "channel_id": ch["id"],
                    "content": "Initial approved desc",
                    "source_type": "MANUAL_EDIT",
                    "title_input": vo["filename"],
                    "confirm_overwrite_approved": True,
                },
            )
            core.call(
                "APPROVE_DESCRIPTION",
                {"video_id": vo["id"], "channel_id": ch["id"], "version_id": ver["version"]["id"]},
            )

        t1 = core.call(
            "CREATE_UPLOAD_TASK_V4",
            {"video_id": vids[0]["id"], "channel_id": ch["id"], "title": "Before Edit 1", "visibility": "private"},
        )
        t2 = core.call(
            "CREATE_UPLOAD_TASK_V4",
            {"video_id": vids[1]["id"], "channel_id": ch["id"], "title": "Before Edit 2", "visibility": "private"},
        )

        # Single edit over real IPC
        updated = core.call(
            "UPDATE_UPLOAD_TASK_V4",
            {
                "task_id": t1["id"],
                "title": "After Single Edit",
                "description": "Fresh queue description",
                "visibility": "unlisted",
                "tags": ["alpha", "beta"],
                "playlist_names": ["Main List", "Bonus List"],
                "altered_content": "no",
            },
        )
        assert updated["title"] == "After Single Edit"
        assert updated["description"] == "Fresh queue description"
        assert updated["visibility"] == "unlisted"
        assert updated["playlist_name"] == "Main List"
        assert "Bonus List" in updated["playlist_names_json"]
        assert updated["altered_content"] == "no"

        # Bulk edit over real IPC
        bulk = core.call(
            "BULK_UPDATE_UPLOAD_TASKS_V4",
            {
                "task_ids": [t1["id"], t2["id"]],
                "visibility": "public",
                "tags": ["batch_tag"],
                "tags_mode": "append",
                "audience_setting": "not_made_for_kids",
            },
        )
        assert len(bulk["tasks"]) == 2
        queue_after = core.call("GET_UPLOAD_QUEUE", {"stage": "queued"})["tasks"]
        by_id = {t["id"]: t for t in queue_after}
        assert by_id[t1["id"]]["visibility"] == "public"
        assert by_id[t2["id"]]["visibility"] == "public"
        assert "alpha" in by_id[t1["id"]]["tags_json"]
        assert "batch_tag" in by_id[t1["id"]]["tags_json"]
        assert "batch_tag" in by_id[t2["id"]]["tags_json"]
    finally:
        core.stop()
