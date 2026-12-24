"""Tests for bidirectional linked deletion between Upload History and Publishing Calendar."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from services.core_client import CoreClient
from ui.components.channel_widgets import DangerConfirmDialog
from ui.i18n import apply_language, tr
from ui.pages.history import HistoryPage
from ui.pages.publishing_calendar import PublishingCalendarPage


def _submit_scheduled_video(
    core: CoreClient,
    channel_id: str,
    batch_id: str,
    video_path: Path,
    title: str,
    days_ahead: int,
) -> dict[str, Any]:
    sched_utc = (
        (datetime.now(timezone.utc) + timedelta(days=days_ahead))
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )
    sched_local = (datetime.now(timezone.utc) + timedelta(days=days_ahead)).strftime(
        "%Y-%m-%dT%H:%M"
    )
    return core.call(
        "SUBMIT_QUICK_UPLOAD_BATCH",
        {
            "quick_batch_id": batch_id,
            "channel_id": channel_id,
            "items": [
                {
                    "item_key": f"item-{batch_id}",
                    "video_path": str(video_path),
                    "title": title,
                    "description": "Linked delete test",
                    "description_source": "manual",
                    "visibility": "scheduled",
                    "scheduled_publish_utc": sched_utc,
                    "scheduled_local_datetime": sched_local,
                    "scheduled_timezone": "UTC",
                    "allow_reupload": True,
                }
            ],
        },
    )


def _submit_immediate_video(
    core: CoreClient,
    channel_id: str,
    batch_id: str,
    video_path: Path,
    title: str,
) -> dict[str, Any]:
    return core.call(
        "SUBMIT_QUICK_UPLOAD_BATCH",
        {
            "quick_batch_id": batch_id,
            "channel_id": channel_id,
            "items": [
                {
                    "item_key": f"item-{batch_id}",
                    "video_path": str(video_path),
                    "title": title,
                    "description": "Immediate test",
                    "description_source": "manual",
                    "visibility": "private",
                    "allow_reupload": True,
                }
            ],
        },
    )


def _list_history_ids(core: CoreClient) -> set[str]:
    res = core.call("GET_UPLOAD_HISTORY", {"limit": 200})
    return {str(t["id"]) for t in (res.get("tasks") or [])}


def _list_pub_ids(core: CoreClient) -> set[str]:
    res = core.call("GET_CALENDAR_EVENTS", {"limit": 200})
    return {str(p["id"]) for p in (res.get("publications") or [])}


def test_core_bidirectional_linked_delete(tmp_path: Path) -> None:
    data_dir = tmp_path / "appdata"
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True)
    v1 = media_dir / "v1.mp4"
    v2 = media_dir / "v2.mp4"
    v3 = media_dir / "v3.mp4"
    v4 = media_dir / "v4.mp4"
    for idx, vp in enumerate((v1, v2, v3, v4), start=1):
        vp.write_bytes(f"TEST_VIDEO_BYTES_{idx}".encode("utf-8"))

    core = CoreClient(data_dir=data_dir)
    core.start()
    try:
        ch = core.call("CREATE_CHANNEL", {"name": "Linked Delete Channel"})
        ch_id = ch["id"]

        # 1. Single delete from History removes linked Calendar entry (even when completed!)
        r1 = _submit_scheduled_video(core, ch_id, "b1", v1, "Video One", 2)
        t1_id = r1["tasks"][0]["id"]
        p1_id = r1["scheduled_publications"][0]["id"]
        for st in (
            "preparing",
            "browser_starting",
            "authenticating",
            "uploading",
            "processing",
            "details_saving",
            "visibility_configuring",
            "verifying",
        ):
            core.call("UPDATE_UPLOAD_STAGE", {"task_id": t1_id, "stage": st})
        core.call(
            "RECORD_UPLOAD_VERIFICATION",
            {
                "task_id": t1_id,
                "overall_status": "verified",
                "file_upload_verified": True,
                "video_record_verified": True,
                "metadata_verified": True,
                "visibility_verified": True,
                "schedule_verified": True,
                "observed_video_id": "YT_LINKED_DEL_1",
            },
        )
        core.call(
            "UPDATE_UPLOAD_STAGE",
            {"task_id": t1_id, "stage": "completed", "youtube_video_id": "YT_LINKED_DEL_1"},
        )

        assert t1_id in _list_history_ids(core)
        assert p1_id in _list_pub_ids(core)

        del1 = core.call("DELETE_TASK", {"id": t1_id})
        assert del1["deleted"] is True
        assert del1["deleted_publication_id"] == p1_id
        assert t1_id not in _list_history_ids(core)
        assert p1_id not in _list_pub_ids(core)
        assert v1.is_file()  # Local file untouched

        # 2. Multi delete (mix of linked scheduled + immediate handoff + unlinked V4 task)
        r2 = _submit_scheduled_video(core, ch_id, "b2", v2, "Video Two", 3)
        r3 = _submit_immediate_video(core, ch_id, "b3", v3, "Video Three")
        t2_id = r2["tasks"][0]["id"]
        p2_id = r2["scheduled_publications"][0]["id"]
        t3_id = r3["tasks"][0]["id"]
        p3_id = r3["scheduled_publications"][0]["id"]

        imp_unlinked = core.call(
            "IMPORT_VIDEOS",
            {"file_paths": [str(v4)], "auto_match_captions": False},
        )
        v4_obj = imp_unlinked["imported"][0]
        ver_v4 = core.call(
            "SAVE_DESCRIPTION_VERSION",
            {
                "video_id": v4_obj["id"],
                "channel_id": ch_id,
                "content": "Unlinked V4 test",
                "source_type": "MANUAL_EDIT",
                "title_input": v4_obj["filename"],
                "confirm_overwrite_approved": True,
            },
        )
        core.call(
            "APPROVE_DESCRIPTION",
            {
                "video_id": v4_obj["id"],
                "channel_id": ch_id,
                "version_id": ver_v4["version"]["id"],
            },
        )
        t_unlinked = core.call(
            "CREATE_UPLOAD_TASK_V4",
            {
                "video_id": v4_obj["id"],
                "channel_id": ch_id,
                "visibility": "private",
            },
        )
        tu_id = t_unlinked["id"]

        del2 = core.call("DELETE_TASK", {"id": t2_id})
        del3 = core.call("DELETE_TASK", {"id": t3_id})
        del_u = core.call("DELETE_TASK", {"id": tu_id})
        assert del2["deleted_publication_id"] == p2_id
        assert del3["deleted_publication_id"] == p3_id
        assert del_u["deleted_publication_id"] is None
        assert t2_id not in _list_history_ids(core)
        assert t3_id not in _list_history_ids(core)
        assert tu_id not in _list_history_ids(core)
        assert p2_id not in _list_pub_ids(core)
        assert p3_id not in _list_pub_ids(core)

        # 3. Delete from Calendar removes linked History record
        r4 = _submit_scheduled_video(core, ch_id, "b4", v4, "Video Four", 4)
        t4_id = r4["tasks"][0]["id"]
        p4_id = r4["scheduled_publications"][0]["id"]
        assert t4_id in _list_history_ids(core)
        assert p4_id in _list_pub_ids(core)

        # Safety check: refuse deleting publication while linked upload is actively uploading
        for st in ("preparing", "browser_starting", "authenticating", "uploading"):
            core.call("UPDATE_UPLOAD_STAGE", {"task_id": t4_id, "stage": st})
        try:
            core.call("DELETE_SCHEDULED_PUBLICATION", {"id": p4_id})
            raise AssertionError("Expected conflict error while task is actively uploading")
        except Exception as exc:
            assert "actively executing" in str(exc).lower()
        assert t4_id in _list_history_ids(core)
        assert p4_id in _list_pub_ids(core)

        # Once failed/inactive, deleting from Calendar cascades to Upload History
        core.call(
            "UPDATE_UPLOAD_STAGE",
            {"task_id": t4_id, "stage": "failed", "error_message": "Stopped"},
        )
        del_pub = core.call("DELETE_SCHEDULED_PUBLICATION", {"id": p4_id})
        assert del_pub["deleted"] is True
        assert del_pub["deleted_task_ids"] == [t4_id]
        assert p4_id not in _list_pub_ids(core)
        assert t4_id not in _list_history_ids(core)
        assert v4.is_file()

        # Library videos are NOT deleted
        vids = core.call("LIST_VIDEOS", {"limit": 50})
        assert len(vids.get("videos") or []) >= 4
    finally:
        core.stop()


def test_history_page_single_and_multi_delete_ui(qtbot, monkeypatch) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []
    notes: list[tuple[str, bool]] = []
    tasks_store = [
        {
            "id": "t1",
            "title": "Alpha Video",
            "channel_id": "ch1",
            "channel_name": "Demo",
            "visibility": "scheduled",
            "upload_stage": "completed",
            "state": "completed",
            "verification_status": "verified",
            "youtube_video_id": "YT111",
            "scheduled_publication_id": "sp1",
            "is_simulated": False,
        },
        {
            "id": "t2",
            "title": "Beta Video",
            "channel_id": "ch1",
            "channel_name": "Demo",
            "visibility": "scheduled",
            "upload_stage": "failed",
            "state": "failed",
            "verification_status": "not_verified",
            "youtube_video_id": "",
            "scheduled_publication_id": "sp2",
            "is_simulated": False,
        },
        {
            "id": "t3",
            "title": "Gamma Video",
            "channel_id": "ch1",
            "channel_name": "Demo",
            "visibility": "private",
            "upload_stage": "completed",
            "state": "completed",
            "verification_status": "not_verified",
            "youtube_video_id": "YT333",
            "scheduled_publication_id": None,
            "is_simulated": False,
        },
    ]

    class _FakeCore:
        def call_async(self, cmd, payload=None, on_success=None, on_error=None):
            p = dict(payload or {})
            calls.append((cmd, p))
            if cmd == "GET_UPLOAD_HISTORY" and on_success:
                on_success({"tasks": list(tasks_store)})
            elif cmd == "DELETE_TASK" and on_success:
                tid = p["id"]
                matched = next((t for t in tasks_store if t["id"] == tid), None)
                spid = matched.get("scheduled_publication_id") if matched else None
                tasks_store[:] = [t for t in tasks_store if t["id"] != tid]
                on_success({"deleted": True, "id": tid, "deleted_publication_id": spid})
            elif cmd in ("LIST_TASK_LOGS", "GET_UPLOAD_STATUS") and on_success:
                on_success({"logs": [], "task": {}})

    page = HistoryPage(_FakeCore(), lambda msg, err=False: notes.append((msg, err)))  # type: ignore[arg-type]
    qtbot.addWidget(page)
    page.resize(1380, 820)
    page.show()
    page._load_history()
    qtbot.wait(20)

    assert page._table.rowCount() == 3
    assert page.delete_btn.isEnabled() is True
    assert page.delete_btn.text() == "Delete Record"

    # Cancel single delete -> no DELETE_TASK sent
    monkeypatch.setattr(
        DangerConfirmDialog,
        "exec",
        lambda _self: DangerConfirmDialog.DialogCode.Rejected,
    )
    page.delete_btn.click()
    assert not any(cmd == "DELETE_TASK" for cmd, _ in calls)

    # Accept single delete -> removes t1 and notifies linked calendar entry deletion
    monkeypatch.setattr(
        DangerConfirmDialog,
        "exec",
        lambda _self: DangerConfirmDialog.DialogCode.Accepted,
    )
    page.delete_btn.click()
    assert any(cmd == "DELETE_TASK" and p.get("id") == "t1" for cmd, p in calls)
    assert page._table.rowCount() == 2
    assert any("1 linked calendar" in m for m, err in notes if not err)

    # Multi-select both remaining rows (t2 linked + t3 unlinked)
    page._table.clearSelection()
    sm = page._table.selectionModel()
    assert sm is not None
    from PySide6.QtCore import QItemSelectionModel

    sm.select(
        page._table.model().index(0, 0),
        QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows,
    )
    sm.select(
        page._table.model().index(1, 0),
        QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows,
    )
    qtbot.wait(20)
    assert page.delete_btn.isEnabled() is True
    assert page.delete_btn.text() == "Delete Records (2)"

    calls.clear()
    notes.clear()
    page.delete_btn.click()
    deleted_ids = {p["id"] for cmd, p in calls if cmd == "DELETE_TASK"}
    assert deleted_ids == {"t2", "t3"}
    assert page._table.rowCount() == 0
    assert page.delete_btn.isEnabled() is False
    assert page.delete_btn.text() == "Delete Record"
    assert any("Deleted 2 record(s) and 1 linked calendar" in m for m, err in notes if not err)


def test_calendar_delete_notifies_linked_history_and_i18n(qtbot, monkeypatch) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []
    notes: list[tuple[str, bool]] = []
    prompts: list[str] = []

    class _FakeCore:
        def call_async(self, cmd, payload=None, on_success=None, on_error=None):
            p = dict(payload or {})
            calls.append((cmd, p))
            if cmd == "DELETE_SCHEDULED_PUBLICATION" and on_success:
                on_success({"deleted": True, "id": p["id"], "deleted_task_ids": ["t99"]})
            elif cmd == "LIST_SCHEDULED_PUBLICATIONS" and on_success:
                on_success({"publications": [], "total_count": 0})

    def _fake_question(_parent, _title, text, *_a, **_kw):
        prompts.append(str(text))
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", staticmethod(_fake_question))

    cal = PublishingCalendarPage(_FakeCore(), lambda msg, err=False: notes.append((msg, err)))  # type: ignore[arg-type]
    qtbot.addWidget(cal)
    cal._delete_publication({"id": "sp99", "title": "My Video", "linked_upload_task_id": "t99"})
    assert prompts and "linked Upload History record" in prompts[0]
    assert any(cmd == "DELETE_SCHEDULED_PUBLICATION" and p.get("id") == "sp99" for cmd, p in calls)
    assert any("1 linked upload history record" in m for m, err in notes if not err)

    # zh_CN translation check
    app = apply_language("zh_CN")
    try:
        assert tr("Delete Record") == "删除记录"
        assert tr("Delete Records (3)") == "删除记录 (3)"
        assert "联动删除 2 条日历排期" in tr("Deleted 3 record(s) and 2 linked calendar entry/entries.")
        assert "联动删除 1 条上传记录" in tr(
            "Deleted scheduled publication 'Demo' and 1 linked upload history record(s)."
        )
    finally:
        apply_language("en")
        _ = app
