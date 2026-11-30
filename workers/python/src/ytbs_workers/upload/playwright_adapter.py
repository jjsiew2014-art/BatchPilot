"""Playwright YouTube Studio Upload Adapter implementing BaseUploadAdapter (Phase 4)."""

from __future__ import annotations

import asyncio
from typing import Any

from ytbs_workers.browser import BrowserResourceManager
from ytbs_workers.youtube_studio.services import (
    StudioUploadConfig,
    YouTubeStudioUploadService,
)

from .base_adapter import (
    BaseUploadAdapter,
    ProgressCallback,
    UploadOutcomeStatus,
    UploadProgress,
    UploadRequest,
    UploadResult,
)


class PlaywrightUploadAdapter(BaseUploadAdapter):
    """Real browser-based YouTube Studio adapter backed by Playwright persistent profiles."""

    def __init__(
        self,
        core_client: Any,
        resource_manager: BrowserResourceManager,
        *,
        config: StudioUploadConfig | None = None,
    ) -> None:
        self._service = YouTubeStudioUploadService(
            core_client, resource_manager, config=config
        )

    @property
    def name(self) -> str:
        return "playwright_youtube_studio"

    @property
    def is_simulated(self) -> bool:
        return False

    def execute(
        self,
        request: UploadRequest,
        on_progress: ProgressCallback | None = None,
    ) -> UploadResult:
        self.validate_request(request)

        def _on_stage(stage: str, msg: str, pct: int | None) -> None:
            if on_progress is not None:
                on_progress(
                    UploadProgress(
                        task_id=request.task_id,
                        stage=stage,
                        percent=pct if pct is not None else 0,
                        message=msg,
                        is_simulated=False,
                    )
                )

        outcome = asyncio.run(
            self._service.execute_task(request.task_id, on_stage=_on_stage)
        )
        status_map = {
            "completed": UploadOutcomeStatus.COMPLETED,
            "cancelled": UploadOutcomeStatus.CANCELLED,
            "requires_attention": UploadOutcomeStatus.REQUIRES_ATTENTION,
            "awaiting_confirmation": UploadOutcomeStatus.REQUIRES_ATTENTION,
        }
        return UploadResult(
            task_id=request.task_id,
            adapter_name=self.name,
            is_simulated=False,
            status=status_map.get(outcome.final_stage, UploadOutcomeStatus.FAILED),
            summary=outcome.summary,
            error_code=outcome.error_code,
            error_message=outcome.error_message,
            external_reference=outcome.youtube_video_url or outcome.youtube_video_id,
        )
