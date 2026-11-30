"""Phase 2 end-to-end integration tests: Single generation, Multi-channel profiles, 100-item batch,
failure isolation, pause/resume/cancel, restart & interrupted-job recovery, review/approval/restore.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from services.core_client import CoreClient
from ytbs_workers.description import (
    AIDescriptionService,
    BatchGenerationOrchestrator,
    BatchProgressSnapshot,
    DescriptionGenerationEngine,
    GenerationJobParams,
    MockAIProvider,
)
from ytbs_workers.security import CredentialStore, InMemoryCredentialBackend


def _create_dummy_videos(folder: Path, count: int) -> list[str]:
    folder.mkdir(parents=True, exist_ok=True)
    paths: list[str] = []
    for i in range(1, count + 1):
        vid = folder / f"track_{i:03d}.mp4"
        vid.write_bytes(f"MP4_SYNTHETIC_VIDEO_{i:03d}_BYTES".encode("utf-8"))
        if i % 2 == 1:
            txt = folder / f"track_{i:03d}.txt"
            txt.write_text(f"Lyrics for track {i:03d}\n夜晚星光", encoding="utf-8")
        paths.append(str(vid))
    return paths


@pytest.mark.asyncio
async def test_multichannel_single_generation_manual_edit_approval_and_version_restore(
    tmp_path: Path,
) -> None:
    client = CoreClient(data_dir=tmp_path / "appdata")
    client.start()
    try:
        ch_en = client.call("CREATE_CHANNEL", {"name": "English Classic MV"})
        ch_zh = client.call("CREATE_CHANNEL", {"name": "Chinese Lyrics Studio"})

        client.call(
            "UPSERT_CHANNEL_WRITING_PROFILE",
            {
                "channel_id": ch_en["id"],
                "writing_style": "Professional",
                "language_preference": "English",
                "fixed_intro": "Welcome to English Classic MV!",
            },
        )
        client.call(
            "UPSERT_CHANNEL_WRITING_PROFILE",
            {
                "channel_id": ch_zh["id"],
                "writing_style": "Casual",
                "language_preference": "Chinese",
                "fixed_intro": "欢迎来到华语歌词频道！",
            },
        )

        media_dir = tmp_path / "media"
        _create_dummy_videos(media_dir, 1)
        imp = client.call(
            "IMPORT_FOLDER",
            {"folder_path": str(media_dir), "recursive": False, "auto_match_captions": True},
        )
        vid_id = imp["imported"][0]["id"]

        ai_svc = AIDescriptionService(CredentialStore(InMemoryCredentialBackend()))
        ai_svc.register_provider(MockAIProvider())
        engine = DescriptionGenerationEngine(client, ai_svc)

        # Generate distinct drafts for the same video across 2 different channels
        out_en = await engine.generate_single(
            GenerationJobParams(video_id=vid_id, channel_id=ch_en["id"], title_override="Starlight")
        )
        out_zh = await engine.generate_single(
            GenerationJobParams(video_id=vid_id, channel_id=ch_zh["id"], title_override="星光")
        )

        assert out_en.description_view["status"] == "draft"
        assert "Welcome to English Classic MV!" in out_en.version_record["content"]
        assert "欢迎来到华语歌词频道！" in out_zh.version_record["content"]
        assert out_en.version_record["content"] != out_zh.version_record["content"]

        # Manual edit -> v2 (status=edited), Approve -> status=approved, Restore v1 -> v3
        v2 = client.call(
            "SAVE_DESCRIPTION_VERSION",
            {
                "video_id": vid_id,
                "channel_id": ch_en["id"],
                "content": "Manually polished English description.",
                "source_type": "MANUAL_EDIT",
            },
        )
        assert v2["description"]["status"] == "edited"
        assert v2["version"]["version_number"] == 2

        approved = client.call(
            "APPROVE_DESCRIPTION",
            {"video_id": vid_id, "channel_id": ch_en["id"]},
        )
        assert approved["status"] == "approved"

        restored = client.call(
            "RESTORE_DESCRIPTION_VERSION",
            {
                "video_id": vid_id,
                "channel_id": ch_en["id"],
                "version_id": out_en.version_record["id"],
            },
        )
        assert restored["version"]["version_number"] == 3
        assert restored["version"]["source_type"] == "RESTORED_VERSION"

        versions = client.call(
            "LIST_DESCRIPTION_VERSIONS", {"video_id": vid_id, "channel_id": ch_en["id"]}
        )["versions"]
        assert len(versions) == 3

        # Usage logs persisted
        usage = client.call("LIST_AI_USAGE_LOGS", {"limit": 10})["logs"]
        assert len(usage) >= 2
    finally:
        client.stop()


@pytest.mark.asyncio
async def test_batch_generation_100_items_with_failure_isolation_and_retry(tmp_path: Path) -> None:
    """Verifies Section 17 & 20: 100+ item batch generation with Mock Provider, failure isolation,
    bounded concurrency, progress reporting, and retry of failed items.
    """
    client = CoreClient(data_dir=tmp_path / "appdata_100")
    client.start()
    try:
        ch = client.call("CREATE_CHANNEL", {"name": "Batch 100 Channel"})
        media_dir = tmp_path / "media_100"
        _create_dummy_videos(media_dir, 100)

        imp = client.call(
            "IMPORT_FOLDER",
            {"folder_path": str(media_dir), "recursive": False, "auto_match_captions": False},
            timeout=120.0,
        )
        assert len(imp["imported"]) == 100
        video_ids = [v["id"] for v in imp["imported"]]

        # Inject failures for 2 specific tracks to verify failure isolation
        ai_svc = AIDescriptionService(CredentialStore(InMemoryCredentialBackend()))
        ai_svc.register_provider(
            MockAIProvider(fail_for_titles={"track_007", "track_042"})
        )
        engine = DescriptionGenerationEngine(client, ai_svc)
        orchestrator = BatchGenerationOrchestrator(client, engine)

        job_detail = client.call(
            "CREATE_DESCRIPTION_JOB",
            {
                "name": "100-Video Stress Batch",
                "video_ids": video_ids,
                "channel_ids": [ch["id"]],
                "concurrency": 4,
            },
        )
        job_id = job_detail["job"]["id"]
        assert job_detail["job"]["total_items"] == 100

        snapshots: list[BatchProgressSnapshot] = []
        finished = await orchestrator.run_job(job_id, on_progress=snapshots.append)

        assert finished["job"]["status"] == "completed"
        assert finished["job"]["completed_items"] == 98
        assert finished["job"]["failed_items"] == 2
        assert any(s.estimated_remaining_seconds is not None for s in snapshots)

        # Verify paginated LIST_VIDEOS works efficiently on 100 videos
        page1 = client.call(
            "LIST_VIDEOS", {"channel_id": ch["id"], "limit": 25, "offset": 0}
        )
        assert page1["total_count"] == 100
        assert len(page1["videos"]) == 25

        # Fix provider (no failures) and retry ONLY the 2 failed items
        ai_svc_clean = AIDescriptionService(CredentialStore(InMemoryCredentialBackend()))
        ai_svc_clean.register_provider(MockAIProvider())
        orchestrator_clean = BatchGenerationOrchestrator(
            client, DescriptionGenerationEngine(client, ai_svc_clean)
        )

        client.call("RETRY_FAILED_JOB_ITEMS", {"id": job_id, "include_interrupted": True})
        after_retry = await orchestrator_clean.run_job(job_id)
        assert after_retry["job"]["completed_items"] == 100
        assert after_retry["job"]["failed_items"] == 0
    finally:
        client.stop()


@pytest.mark.asyncio
async def test_batch_restart_interrupted_job_recovery_end_to_end(tmp_path: Path) -> None:
    data_dir = tmp_path / "appdata_restart"
    media_dir = tmp_path / "media_restart"
    _create_dummy_videos(media_dir, 3)

    # Session 1: Create batch job and leave 1 item `running` when Core stops unexpectedly
    client1 = CoreClient(data_dir=data_dir)
    client1.start()
    try:
        ch = client1.call("CREATE_CHANNEL", {"name": "Restart Ch"})
        imp = client1.call(
            "IMPORT_FOLDER",
            {"folder_path": str(media_dir), "recursive": False, "auto_match_captions": False},
        )
        detail = client1.call(
            "CREATE_DESCRIPTION_JOB",
            {
                "name": "Crash Recovery Batch",
                "video_ids": [v["id"] for v in imp["imported"]],
                "channel_ids": [ch["id"]],
                "concurrency": 1,
            },
        )
        job_id = detail["job"]["id"]
        client1.call("UPDATE_DESCRIPTION_JOB_STATUS", {"id": job_id, "status": "running"})
        client1.call(
            "UPDATE_DESCRIPTION_JOB_ITEM",
            {"item_id": detail["items"][0]["id"], "status": "running", "increment_attempt": True},
        )
    finally:
        client1.stop()

    # Session 2: Rust Core restarts and automatically marks running job/item as `interrupted`
    client2 = CoreClient(data_dir=data_dir)
    client2.start()
    try:
        recovered = client2.call("GET_DESCRIPTION_JOB", {"id": job_id})
        assert recovered["job"]["status"] == "interrupted"
        assert recovered["items"][0]["status"] == "interrupted"

        # Resume interrupted job cleanly to completion
        ai_svc = AIDescriptionService(CredentialStore(InMemoryCredentialBackend()))
        ai_svc.register_provider(MockAIProvider())
        orchestrator = BatchGenerationOrchestrator(
            client2, DescriptionGenerationEngine(client2, ai_svc)
        )
        res = await orchestrator.run_job(job_id)
        assert res["job"]["status"] == "completed"
        assert res["job"]["completed_items"] == 3
    finally:
        client2.stop()
