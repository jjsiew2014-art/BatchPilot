"""Phase 3 End-to-End Integration Tests: Python <-> Rust Core JSON Lines IPC."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from services import CoreClient, CoreClientError, EventListener
from ytbs_workers.reporting import ReportExporter


def _seed_media(tmp_path: Path, count: int) -> list[str]:
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    paths: list[str] = []
    for i in range(1, count + 1):
        vp = media_dir / f"track_{i:03d}.mp4"
        tp = media_dir / f"track_{i:03d}.txt"
        vp.write_bytes(f"VIDEO_PAYLOAD_{i:03d}_PHASE3".encode("utf-8"))
        tp.write_text(f"Lyrics for track {i:03d}\n", encoding="utf-8")
        paths.append(str(vp))
    return paths


def test_phase3_full_ipc_workflow_bulk_100_conflicts_recurrence_due_and_restart(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "phase3_e2e_appdata"
    events = EventListener()
    core = CoreClient(
        data_dir=data_dir,
        on_event=events.handle_ipc_event,
        on_disconnect=events.handle_disconnect,
        on_reconnect=events.handle_reconnect,
    )
    core.start()
    try:
        # 1. Verify migrations 001..006+ applied
        info = core.call("GET_SYSTEM_INFO", {})
        assert len(info["migrations"]) >= 6

        # 2. Create 2 channels & configure scheduling profiles (Asia/Kuala_Lumpur & America/New_York)
        ch1 = core.call("CREATE_CHANNEL", {"name": "MY Music Hits"})
        ch2 = core.call("CREATE_CHANNEL", {"name": "US Retro Classics"})
        cid1, cid2 = ch1["id"], ch2["id"]

        for cid, tz in ((cid1, "Asia/Kuala_Lumpur"), (cid2, "America/New_York")):
            prof = core.call(
                "UPSERT_CHANNEL_SCHEDULE_PROFILE",
                {
                    "channel_id": cid,
                    "timezone": tz,
                    "allowed_days": [1, 2, 3, 4, 5, 6, 7],
                    "preferred_times": ["09:00", "12:00", "15:00", "18:00", "21:00"],
                    "max_per_day": 5,
                    "max_per_week": 35,
                    "min_interval_minutes": 60,
                    "blackout_dates": ["2030-08-05"],
                    "priority_dates": [],
                    "default_visibility": "public",
                    "default_publishing_mode": "scheduled",
                    "dst_ambiguous_policy": "earlier",
                    "dst_nonexistent_policy": "shift_forward",
                    "require_approved_description": False,
                    "missing_caption_policy": "warning",
                    "empty_caption_policy": "warning",
                },
            )
            assert prof["timezone"] == tz

        # 3. Import 100 videos
        media_paths = _seed_media(tmp_path, 100)
        imp = core.call(
            "IMPORT_VIDEOS",
            {"file_paths": media_paths, "auto_match_captions": True, "source_label": "p3_e2e"},
        )
        video_ids = [v["id"] for v in imp["imported"]]
        assert len(video_ids) == 100

        # 4. Bulk Schedule 100 videos across 2 channels (round_robin) -> preview + confirm
        bulk_req = {
            "plan_name": "E2E 100 Videos Round Robin",
            "video_ids": video_ids,
            "channel_ids": [cid1, cid2],
            "start_date": "2030-08-01",
            "end_date": "2030-08-25",
            "start_time": "09:00",
            "timezone": "CHANNEL_DEFAULT",
            "strategy": "round_robin",
            "blackout_dates": [],
            "priority_dates": [],
            "channel_overrides": [],
            "allow_duplicate": False,
            "allow_partial": False,
            "notes": "e2e bulk test",
        }
        preview = core.call("PREVIEW_BULK_SCHEDULE", bulk_req)
        assert preview["total_tasks"] == 100
        assert preview["blocked_count"] == 0
        # Blackout date 2030-08-05 must never be chosen
        assert all(it["scheduled_date"] != "2030-08-05" for it in preview["items"])

        confirmed = core.call("CONFIRM_BULK_SCHEDULE", bulk_req)
        assert len(confirmed["created"]) == 100

        # Duplicate bulk schedule rejected & rolled back
        with pytest.raises(CoreClientError):
            core.call("CONFIRM_BULK_SCHEDULE", bulk_req)

        # 5. Create colliding duplicate on explicit allow_duplicate -> conflict detected -> Auto-Resolve within range!
        colliding = core.call(
            "CREATE_SCHEDULED_PUBLICATION",
            {
                "video_id": video_ids[0],
                "channel_id": cid1,
                "title": "Colliding Slot Test",
                "local_datetime": "2030-08-01T09:00",
                "timezone": "Asia/Kuala_Lumpur",
                "allow_duplicate": True,
                "force_save_with_warnings": True,
            },
        )
        col_id = colliding["publication"]["id"]
        assert colliding["validation"]["overall_status"] == "blocked"

        resolved = core.call(
            "RESOLVE_SCHEDULE_CONFLICTS",
            {
                "publication_ids": [col_id],
                "start_date": "2030-08-01",
                "end_date": "2030-08-25",
                "apply": True,
            },
        )
        assert resolved["proposals"][0]["resolved"] is True

        # 6. Recurring rule creation, generation & deletion preserving confirmed tasks
        rule = core.call(
            "CREATE_RECURRING_RULE",
            {
                "name": "Weekly Special",
                "channel_id": cid2,
                "pattern_type": "custom_weekdays",
                "weekdays": [1, 3, 5],
                "times": ["20:00"],
                "day_time_map": {},
                "start_date": "2030-09-02",
                "end_date": None,
                "timezone": "America/New_York",
                "max_per_day": 1,
                "max_per_week": 3,
                "min_interval_minutes": 60,
                "planning_horizon_days": 30,
                "blackout_dates": [],
                "exception_dates": [],
                "is_enabled": True,
            },
        )
        # Passing video_ids[1] (already scheduled on cid2 by round-robin) is safely skipped by duplicate guard;
        # video_ids[0], video_ids[2], video_ids[4] are new to cid2 and all 3 get generated!
        gen = core.call(
            "GENERATE_FUTURE_RULE_TASKS",
            {"rule_id": rule["id"], "video_ids": [video_ids[0], video_ids[1], video_ids[2], video_ids[4]]},
        )
        assert len(gen["created"]) == 3
        core.call(
            "DELETE_RECURRING_RULE",
            {"id": rule["id"], "delete_future_generated_tasks": False},
        )

        # 7. Due task local scheduler tick -> moves valid due task to execution_pending (NEVER completed)
        soon = (datetime.now(timezone.utc) + timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M")
        due_pub = core.call(
            "CREATE_SCHEDULED_PUBLICATION",
            {
                "video_id": video_ids[1],
                "channel_id": cid1,
                "title": "Due Soon Test",
                "local_datetime": soon,
                "timezone": "UTC",
                "allow_duplicate": True,
                "force_save_with_warnings": True,
            },
        )
        due_id = due_pub["publication"]["id"]
        tick_now = (datetime.now(timezone.utc) + timedelta(minutes=25)).isoformat().replace("+00:00", "Z")
        tick = core.call("RUN_LOCAL_SCHEDULER_TICK", {"now_utc": tick_now})
        assert due_id in tick["moved_to_execution_pending"]

        # 8. Schedule report summary + real CSV/JSON/HTML export
        report_sum = core.call("GET_SCHEDULE_REPORT_SUMMARY", {})
        assert report_sum["total_publications"] >= 105
        assert report_sum["execution_pending_count"] >= 1
        exporter = ReportExporter(data_dir / "reports")
        for fmt in ("csv", "json", "html"):
            exp = exporter.export_schedule_report(report_sum, fmt)
            assert Path(exp.file_path).is_file()
    finally:
        core.stop()

    # 9. Full Rust Core restart persistence verification
    core2 = CoreClient(data_dir=data_dir)
    core2.start()
    try:
        q = core2.call("GET_PUBLISHING_QUEUE", {"limit": 200, "offset": 0})
        assert q["total_count"] >= 105
        st = core2.call("GET_LOCAL_SCHEDULER_STATUS", {})
        assert st["execution_pending_count"] >= 1
    finally:
        core2.stop()
