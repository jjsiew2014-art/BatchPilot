"""Tests for Auto-Upload Start Time: Rust Core IPC, Scheduler, WakeLock, Settings, Batch Upload Step 2 & Upload Queue UI."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from PySide6.QtCore import QDate, QTime
from PySide6.QtWidgets import QDialog

from services.auto_upload_scheduler import AutoUploadScheduler, WindowsWakeLock
from services.core_client import CoreClient
from ui.components.auto_upload_dialog import AutoUploadScheduleDialog
from ui.i18n import apply_language, tr
from ui.pages.quick_upload_helpers import QuickBatchConfig, validate_quick_batch
from ui.pages.settings import SettingsPage
from ui.pages.upload_queue import UploadQueuePage


def _rfc3339(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def test_core_auto_upload_lifecycle_claim_misfire_release(tmp_path: Path) -> None:
    data_dir = tmp_path / "appdata"
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True)
    v1 = media_dir / "a1.mp4"
    v2 = media_dir / "a2.mp4"
    v3 = media_dir / "a3.mp4"
    v4 = media_dir / "a4.mp4"
    for i, vp in enumerate((v1, v2, v3, v4), start=1):
        vp.write_bytes(f"AUTO_UPLOAD_TEST_{i}".encode("utf-8"))

    core = CoreClient(data_dir=data_dir)
    core.start()
    try:
        # 1. Verify seeded defaults
        settings = (core.call("GET_SETTINGS", {}) or {}).get("settings") or {}
        assert settings["auto_upload.window_mode"] == "background"
        assert settings["auto_upload.prevent_sleep"] is True
        assert settings["auto_upload.minimize_to_tray_on_close"] is True
        assert settings["auto_upload.misfire_grace_minutes"] == 30

        ch = core.call("CREATE_CHANNEL", {"name": "Auto Upload Channel"})
        ch_id = ch["id"]

        # 2. Submit batch with auto_upload_at_utc in the future -> NOT claimed yet
        future_at = _rfc3339(datetime.now(timezone.utc) + timedelta(hours=2))
        res_fut = core.call(
            "SUBMIT_QUICK_UPLOAD_BATCH",
            {
                "quick_batch_id": "qb-fut",
                "channel_id": ch_id,
                "auto_upload_enabled": True,
                "auto_upload_at_utc": future_at,
                "auto_upload_timezone": "UTC",
                "cooldown_min_sec": 7.0,
                "cooldown_max_sec": 12.0,
                "items": [
                    {
                        "item_key": "k1",
                        "video_path": str(v1),
                        "title": "Future Auto",
                        "description": "d",
                        "description_source": "manual",
                        "visibility": "private",
                        "allow_reupload": True,
                    }
                ],
            },
        )
        t1 = res_fut["tasks"][0]
        assert t1["auto_upload_enabled"] is True
        assert t1["auto_upload_cooldown_min_sec"] == 7.0
        assert t1["auto_upload_cooldown_max_sec"] == 12.0

        claim_empty = core.call("CLAIM_DUE_AUTO_UPLOAD_TASKS", {"grace_minutes": 30})
        assert claim_empty["claimed_tasks"] == []
        assert claim_empty["misfired_tasks"] == []
        assert claim_empty["pending_count"] == 1

        # 3. Bulk update v2 & v3 with stagger + switch_to_automatic_confirmation
        res_pair = core.call(
            "SUBMIT_QUICK_UPLOAD_BATCH",
            {
                "quick_batch_id": "qb-pair",
                "channel_id": ch_id,
                "items": [
                    {
                        "item_key": "k2",
                        "video_path": str(v2),
                        "title": "Due Video",
                        "description": "d",
                        "description_source": "manual",
                        "visibility": "private",
                        "allow_reupload": True,
                    },
                    {
                        "item_key": "k3",
                        "video_path": str(v3),
                        "title": "Misfired Video",
                        "description": "d",
                        "description_source": "manual",
                        "visibility": "private",
                        "allow_reupload": True,
                    },
                ],
            },
        )
        t2_id = res_pair["tasks"][0]["id"]
        t3_id = res_pair["tasks"][1]["id"]

        due_time = _rfc3339(datetime.now(timezone.utc) - timedelta(minutes=2))
        upd_due = core.call(
            "UPDATE_TASKS_AUTO_UPLOAD_SCHEDULE",
            {
                "task_ids": [t2_id],
                "enabled": True,
                "auto_upload_at_utc": due_time,
                "auto_upload_timezone": "UTC",
                "switch_to_automatic_confirmation": True,
            },
        )
        assert upd_due["tasks"][0]["auto_upload_enabled"] is True

        misfire_time = _rfc3339(datetime.now(timezone.utc) - timedelta(minutes=90))
        core.call(
            "UPDATE_TASKS_AUTO_UPLOAD_SCHEDULE",
            {
                "task_ids": [t3_id],
                "enabled": True,
                "auto_upload_at_utc": misfire_time,
                "auto_upload_timezone": "UTC",
            },
        )

        # Claim atomically: t2 claimed, t3 misfired, t1 still pending
        claim1 = core.call("CLAIM_DUE_AUTO_UPLOAD_TASKS", {"grace_minutes": 30})
        assert [t["id"] for t in claim1["claimed_tasks"]] == [t2_id]
        assert [t["id"] for t in claim1["misfired_tasks"]] == [t3_id]
        assert claim1["misfired_tasks"][0]["error_code"] == "AUTO_UPLOAD_MISFIRED"
        assert claim1["pending_count"] == 1

        # Second immediate claim MUST return empty (no double trigger!)
        claim2 = core.call("CLAIM_DUE_AUTO_UPLOAD_TASKS", {"grace_minutes": 30})
        assert claim2["claimed_tasks"] == []
        assert claim2["misfired_tasks"] == []

        # 4. Release claimed t2 (e.g. offline retry) -> becomes claimable again
        rel = core.call("RELEASE_CLAIMED_AUTO_UPLOAD_TASKS", {"task_ids": [t2_id]})
        assert rel["released"] == 1
        claim3 = core.call("CLAIM_DUE_AUTO_UPLOAD_TASKS", {"grace_minutes": 30})
        assert [t["id"] for t in claim3["claimed_tasks"]] == [t2_id]

        # 5. Manual start (preparing) clears auto_upload_enabled
        core.call("UPDATE_UPLOAD_STAGE", {"task_id": t2_id, "stage": "preparing"})
        t2_after = (core.call("GET_UPLOAD_STATUS", {"task_id": t2_id}) or {}).get("task") or {}
        assert t2_after["auto_upload_enabled"] is False

        # 6. Clear auto_upload on future task t1
        cleared = core.call(
            "UPDATE_TASKS_AUTO_UPLOAD_SCHEDULE",
            {"task_ids": [t1["id"]], "enabled": False},
        )
        assert cleared["tasks"][0]["auto_upload_enabled"] is False
        assert cleared["tasks"][0]["auto_upload_at_utc"] is None

        # 7. Auto-upload filter returns only auto_upload_enabled tasks
        summary = core.call("GET_AUTO_UPLOAD_SUMMARY", {})
        assert summary["pending_count"] == 0
        assert summary["misfired_count"] == 1
    finally:
        core.stop()


def test_validate_quick_batch_auto_upload_constraints() -> None:
    ch = {"id": "ch1", "name": "Demo", "is_enabled": True}
    items = [
        {
            "item_key": "k1",
            "video_path": "demo.mp4",
            "title": "Demo",
            "selected": True,
            "errors": [],
            "warnings": [],
            "is_duplicate": False,
            "allow_reupload": True,
        }
    ]

    # Past auto_upload_at_utc must block
    cfg_past = QuickBatchConfig(
        channel_id="ch1",
        channel_name="Demo",
        visibility="private",
        auto_upload_enabled=True,
        auto_upload_at_utc=_rfc3339(datetime.now(timezone.utc) - timedelta(minutes=5)),
    )
    ok, blocking, _ = validate_quick_batch(items, cfg_past, ch, None)
    assert not ok
    assert any("at least 1 minute in the future" in b for b in blocking)

    # Auto-upload < 15 minutes before YouTube Publish Time must block
    pub_dt = datetime.now(timezone.utc) + timedelta(hours=3)
    cfg_too_late = QuickBatchConfig(
        channel_id="ch1",
        channel_name="Demo",
        visibility="scheduled",
        auto_upload_enabled=True,
        auto_upload_at_utc=_rfc3339(pub_dt - timedelta(minutes=5)),
    )
    preview = {"rows": [{"item_key": "k1", "utc_rfc3339": _rfc3339(pub_dt)}], "errors": [], "warnings": [], "unscheduled_items": []}
    ok2, blocking2, _ = validate_quick_batch(items, cfg_too_late, ch, preview)
    assert not ok2
    assert any("at least 15 minutes before" in b for b in blocking2)

    # Auto-upload 30 minutes before YouTube Publish Time succeeds
    cfg_ok = QuickBatchConfig(
        channel_id="ch1",
        channel_name="Demo",
        visibility="scheduled",
        auto_upload_enabled=True,
        auto_upload_at_utc=_rfc3339(pub_dt - timedelta(minutes=30)),
    )
    ok3, blocking3, _ = validate_quick_batch(items, cfg_ok, ch, preview)
    assert ok3 and blocking3 == []


def test_scheduler_groups_by_channel_uses_background_mode_and_offline_retry(qtbot) -> None:
    released_ids: list[str] = []
    launched_batches: list[dict[str, Any]] = []
    started_events: list[tuple[str, list[dict[str, Any]]]] = []
    due_tasks = [
        {"id": "t1", "channel_id": "chA", "channel_name": "Alpha", "title": "A1"},
        {"id": "t2", "channel_id": "chB", "channel_name": "Beta", "title": "B1"},
        {"id": "t3", "channel_id": "chA", "channel_name": "Alpha", "title": "A2"},
    ]
    claim_calls = 0

    class _FakeCore:
        is_connected = True

        def call_async(self, cmd, payload=None, on_success=None, on_error=None):
            nonlocal claim_calls
            if cmd == "CLAIM_DUE_AUTO_UPLOAD_TASKS" and on_success:
                claim_calls += 1
                if claim_calls <= 2:
                    on_success({
                        "claimed_tasks": list(due_tasks),
                        "misfired_tasks": [],
                        "pending_count": 0,
                        "next_auto_upload_at_utc": None,
                    })
                else:
                    on_success({"claimed_tasks": [], "misfired_tasks": [], "pending_count": 0})
            elif cmd == "RELEASE_CLAIMED_AUTO_UPLOAD_TASKS":
                released_ids.extend((payload or {}).get("task_ids") or [])
                if on_success:
                    on_success({"released": len((payload or {}).get("task_ids") or [])})
            elif cmd == "GET_AUTO_UPLOAD_SUMMARY" and on_success:
                on_success({"pending_count": 0, "next_auto_upload_at_utc": None, "misfired_count": 0})

    class _FakeWorkers:
        notification_service = None

        def __init__(self):
            self.window_mode = "background"

        def read_auto_upload_settings(self):
            return {
                "window_mode": self.window_mode,
                "prevent_sleep": True,
                "minimize_to_tray_on_close": True,
                "misfire_grace_minutes": 30,
            }

        def has_active_uploads(self):
            return False

        def run_quick_upload_batch_async(self, task_ids, **kwargs):
            launched_batches.append({"task_ids": list(task_ids), **kwargs})
            return f"run-{len(launched_batches)}"

    class _FakeWakeLock(WindowsWakeLock):
        def __init__(self):
            super().__init__()
            self.calls: list[bool] = []

        def acquire(self) -> bool:
            self._active = True
            self.calls.append(True)
            return True

        def release(self) -> None:
            self._active = False
            self.calls.append(False)

    online = {"flag": False}
    wl = _FakeWakeLock()
    workers = _FakeWorkers()
    sched = AutoUploadScheduler(
        _FakeCore(),  # type: ignore[arg-type]
        workers,  # type: ignore[arg-type]
        tick_interval_ms=60_000,
        network_check_fn=lambda: online["flag"],
        wake_lock=wl,
    )
    sched.auto_batch_started.connect(lambda rid, ts: started_events.append((rid, ts)))

    # Tick 1 while offline -> releases claim for retry, does NOT launch Playwright
    sched.trigger_poll_now()
    assert set(released_ids) == {"t1", "t2", "t3"}
    assert launched_batches == []

    # Tick 2 while online -> groups chA (t1, t3) first with window_mode_override='background'
    online["flag"] = True
    sched._offline_backoff_until = 0.0
    sched.trigger_poll_now()
    assert len(launched_batches) == 1
    assert launched_batches[0]["task_ids"] == ["t1", "t3"]
    assert launched_batches[0]["window_mode_override"] == "background"
    assert len(started_events) == 1
    assert wl.is_active is True

    # Stop releases wake lock cleanly
    sched.stop()
    assert wl.is_active is False


def test_auto_upload_dialog_settings_and_queue_ui(qtbot, monkeypatch) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []
    tasks = [
        {
            "id": "t1",
            "title": "Queue Video 1",
            "channel_id": "ch1",
            "channel_name": "Demo",
            "visibility": "private",
            "upload_stage": "queued",
            "state": "pending",
            "verification_status": "not_verified",
            "confirmation_mode": "manual_confirmation",
            "auto_upload_enabled": False,
        },
        {
            "id": "t2",
            "title": "Queue Video 2",
            "channel_id": "ch1",
            "channel_name": "Demo",
            "visibility": "private",
            "upload_stage": "queued",
            "state": "pending",
            "verification_status": "not_verified",
            "confirmation_mode": "automated_after_explicit_opt_in",
            "auto_upload_enabled": True,
            "auto_upload_at_utc": _rfc3339(datetime.now(timezone.utc) + timedelta(hours=3)),
        },
    ]

    class _FakeCore:
        def call_async(self, cmd, payload=None, on_success=None, on_error=None):
            p = dict(payload or {})
            calls.append((cmd, p))
            if cmd == "GET_UPLOAD_QUEUE" and on_success:
                on_success({"tasks": list(tasks)})
            elif cmd == "LIST_CHANNELS" and on_success:
                on_success({"channels": [{"id": "ch1", "name": "Demo"}]})
            elif cmd == "LIST_BROWSER_PROFILES" and on_success:
                on_success({"profiles": []})
            elif cmd == "GET_UPLOAD_STATUS" and on_success:
                on_success({"task": {}, "artifacts": []})
            elif cmd == "UPDATE_TASKS_AUTO_UPLOAD_SCHEDULE" and on_success:
                on_success({"tasks": list(tasks)})
            elif cmd == "GET_SETTINGS" and on_success:
                on_success({
                    "settings": {
                        "auto_upload.window_mode": "background",
                        "auto_upload.misfire_grace_minutes": 30,
                        "auto_upload.prevent_sleep": True,
                        "auto_upload.minimize_to_tray_on_close": True,
                    }
                })

    class _FakeWorkers:
        def get_browser_resource_snapshot(self):
            return {"active_uploads": 0, "max_concurrent_uploads": 1, "max_active_browsers": 2}

    # 1. Dialog shows manual confirmation warning & stagger interval
    dlg = AutoUploadScheduleDialog(tasks)
    qtbot.addWidget(dlg)
    assert dlg.switch_auto_confirm_cb.isChecked() is True
    assert dlg.clear_btn.isVisibleTo(dlg) is True
    future_local = datetime.now().astimezone() + timedelta(hours=4)
    dlg.date_edit.setDate(QDate(future_local.year, future_local.month, future_local.day))
    dlg.time_edit.setTime(QTime(future_local.hour, future_local.minute))
    dlg.stagger_spin.setValue(15)
    p = dlg.payload()
    assert p["enabled"] is True
    assert p["stagger_minutes"] == 15
    assert p["switch_to_automatic_confirmation"] is True

    # 2. UploadQueuePage displays Auto-Upload row and keeps header buttons contract intact
    uq = UploadQueuePage(_FakeCore(), _FakeWorkers(), lambda *a, **k: None)  # type: ignore[arg-type]
    qtbot.addWidget(uq)
    uq.refresh()
    qtbot.wait(20)
    assert uq._state_filter.findData("auto_upload") >= 0
    assert "⏱ Auto:" in uq._table.item(1, 8).text()
    uq._table.selectRow(0)
    assert uq._auto_upload_btn.isEnabled() is True
    monkeypatch.setattr(AutoUploadScheduleDialog, "exec", lambda _self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(AutoUploadScheduleDialog, "payload", lambda _self: p)
    uq._auto_upload_btn.click()
    assert any(cmd == "UPDATE_TASKS_AUTO_UPLOAD_SCHEDULE" for cmd, _ in calls)

    # 3. SettingsPage defaults & persistence
    sp = SettingsPage(_FakeCore(), lambda *a, **k: None, lambda: None)  # type: ignore[arg-type]
    qtbot.addWidget(sp)
    sp.refresh()
    qtbot.wait(20)
    assert sp._auto_upload_window_mode.currentData() == "background"
    assert sp._auto_upload_misfire_combo.currentData() == 30
    assert sp._auto_upload_prevent_sleep_cb.isChecked() is True
    assert sp._auto_upload_tray_cb.isChecked() is True

    # 4. zh_CN translations
    apply_language("zh_CN")
    try:
        assert tr("Auto-Upload Start Time") == "本地自动上传时间"
        assert tr("Schedule Auto-Upload") == "预约自动上传"
        assert "后台静默模式" in tr("Starts 2026-12-25 02:00 (in 2h 10m) · Silent background mode")
        assert "自动：" in tr("⏱ Auto: Dec 25 02:00")
    finally:
        apply_language("en")
