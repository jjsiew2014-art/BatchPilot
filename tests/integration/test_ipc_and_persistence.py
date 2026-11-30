"""End-to-end integration tests between Python CoreClient and compiled Rust Core binary."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from services.core_client import (
    CoreClient,
    CoreClientError,
    CoreDisconnectedError,
    CoreTimeoutError,
)
from ytbs_workers.protocol import IpcEvent

FIXTURE_DATASET = Path(__file__).resolve().parents[1] / "fixtures" / "caption_dataset"


def test_ipc_communication_invalid_messages_and_protocol_version(tmp_path: Path) -> None:
    events: list[IpcEvent] = []
    client = CoreClient(data_dir=tmp_path / "appdata", on_event=events.append)
    client.start()
    try:
        pong = client.call("PING", {})
        assert pong["pong"] is True
        assert pong["protocol_version"] == "1.0"

        # Invalid JSON must return structured INVALID_JSON error without crashing Core
        bad_resp = client.send_raw_line("{not valid json!!!", expected_id="unknown")
        assert bad_resp.status == "error"
        assert bad_resp.error is not None
        assert bad_resp.error.code == "INVALID_JSON"

        # Unknown command returns structured VALIDATION_ERROR
        with pytest.raises(CoreClientError) as exc_info:
            client.call("EXEC_ARBITRARY_PYTHON", {"code": "print(1)"})
        assert exc_info.value.code == "VALIDATION_ERROR"

        # Unsupported protocol version returns UNSUPPORTED_PROTOCOL_VERSION
        with pytest.raises(CoreClientError) as exc_ver:
            client.call("PING", {}, version="9.0")
        assert exc_ver.value.code == "UNSUPPORTED_PROTOCOL_VERSION"

        # Core is still healthy after malformed requests
        assert client.call("PING", {})["pong"] is True
    finally:
        client.stop()


def test_ipc_timeout_and_core_disconnect_and_reconnect(tmp_path: Path) -> None:
    disconnect_event = threading.Event()
    disconnect_reasons: list[str] = []

    def _on_disc(reason: str) -> None:
        disconnect_reasons.append(reason)
        disconnect_event.set()

    client = CoreClient(data_dir=tmp_path / "appdata", on_disconnect=_on_disc)
    client.start()
    try:
        # Request timeout: create a tiny 0.00001s timeout against a real folder scan or raw wait
        with pytest.raises(CoreTimeoutError):
            client.send_raw_line(
                '{"id":"req-never-matched","type":"PING","payload":{}}',
                expected_id="different-id-that-never-arrives",
                timeout=0.05,
            )

        # Simulate unexpected Rust Core process crash / kill
        assert client._proc is not None
        client._proc.kill()
        assert disconnect_event.wait(timeout=5.0), "Disconnect callback was not fired"
        assert len(disconnect_reasons) == 1

        with pytest.raises(CoreDisconnectedError):
            client.call("PING", {})

        # Reconnect spawns a fresh Rust Core process seamlessly
        client.reconnect()
        assert client.call("PING", {})["pong"] is True
    finally:
        client.stop()


def test_end_to_end_persistence_caption_dataset_tasks_and_restart(tmp_path: Path) -> None:
    data_dir = tmp_path / "persistent_data"
    received_events: list[str] = []

    # Session 1: Create channels, import fixture dataset, save description, create schedule & mock task
    client1 = CoreClient(data_dir=data_dir, on_event=lambda e: received_events.append(e.event))
    client1.start()
    try:
        ch1 = client1.call("CREATE_CHANNEL", {"name": "Channel Alpha", "url": "https://youtube.com/@alpha"})
        ch2 = client1.call("CREATE_CHANNEL", {"name": "Channel Beta", "url": "https://youtube.com/@beta"})
        assert ch1["profile_dir"] != ch2["profile_dir"]

        summary = client1.call(
            "IMPORT_FOLDER",
            {"folder_path": str(FIXTURE_DATASET), "recursive": False, "auto_match_captions": True},
        )
        assert len(summary["imported"]) == 5
        assert summary["captions_matched"] == 3
        assert summary["captions_missing"] == 2
        assert summary["captions_orphan"] == 1

        videos = client1.call("LIST_VIDEOS", {})["videos"]
        vid_001 = next(v for v in videos if v["filename"] == "001.mp4")

        # Save approved description
        hist = client1.call(
            "SAVE_DESCRIPTION_HISTORY",
            {
                "video_id": vid_001["id"],
                "channel_id": ch1["id"],
                "mode": "template",
                "title_input": "Starlight 001",
                "generated_text": "Starlight 001\n夜晚的星光",
                "final_text": "Starlight 001\n夜晚的星光\nEdited",
                "is_approved": True,
            },
        )
        assert hist["is_approved"] is True

        # Queue same video to two different channels (independent videos <-> multi-channel tasks)
        t1 = client1.call(
            "CREATE_TASK",
            {"video_id": vid_001["id"], "channel_id": ch1["id"], "is_simulated": True},
        )
        t2 = client1.call(
            "CREATE_TASK",
            {"video_id": vid_001["id"], "channel_id": ch2["id"], "is_simulated": True},
        )
        assert t1["id"] != t2["id"]
        assert t1["is_simulated"] is True

        # Transition t1 to completed via state machine
        client1.call("TRANSITION_TASK_STATE", {"task_id": t1["id"], "target_state": "uploading"})
        client1.call("TRANSITION_TASK_STATE", {"task_id": t1["id"], "target_state": "processing"})
        client1.call("TRANSITION_TASK_STATE", {"task_id": t1["id"], "target_state": "completed"})

        # Create schedule record
        sched = client1.call(
            "CREATE_SCHEDULE",
            {
                "name": "Nightly Drop",
                "channel_id": ch2["id"],
                "task_id": t2["id"],
                "scheduled_at": "2026-12-01T12:00:00Z",
            },
        )
        assert sched["channel_id"] == ch2["id"]
    finally:
        client1.stop()

    # Session 2: Full restart — verify every record persisted in SQLite!
    client2 = CoreClient(data_dir=data_dir)
    client2.start()
    try:
        stats = client2.call("GET_DASHBOARD_STATS", {})
        assert stats["total_channels"] == 2
        assert stats["total_videos"] == 5
        assert stats["completed_tasks"] == 1
        assert stats["pending_tasks"] == 1
        assert len(stats["upcoming_schedules"]) == 1

        captions = client2.call("LIST_CAPTIONS", {})["captions"]
        statuses = {c["filename"]: c["status"] for c in captions}
        assert statuses["001.txt"] == "matched"
        assert statuses["002.txt"] == "matched"
        assert statuses["004.txt"] == "orphan_caption"
        assert statuses["005.txt"] == "matched"
    finally:
        client2.stop()

    assert "CHANNEL_ADDED" in received_events
    assert "VIDEO_IMPORTED" in received_events
    assert "CAPTION_MATCHED" in received_events
    assert "TASK_COMPLETED" in received_events
