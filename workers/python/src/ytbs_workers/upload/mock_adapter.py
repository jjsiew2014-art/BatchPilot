"""Phase 1 Mock Upload Adapter for local task queue testing ONLY.

Strictly labels every progress step and outcome as [SIMULATED] and NEVER reports
a simulated upload as a real YouTube upload.
"""

from __future__ import annotations

import time
from enum import Enum

from .base_adapter import (
    BaseUploadAdapter,
    ProgressCallback,
    UploadOutcomeStatus,
    UploadProgress,
    UploadRequest,
    UploadResult,
)


class MockUploadMode(str, Enum):
    SUCCESS = "success"
    FAIL_NETWORK = "fail_network"
    REQUIRES_ATTENTION = "requires_attention"


class MockUploadAdapter(BaseUploadAdapter):
    """Local simulation adapter used in Phase 1 to validate queue orchestration and state transitions."""

    def __init__(
        self,
        *,
        step_delay_seconds: float = 0.08,
        mode: MockUploadMode = MockUploadMode.SUCCESS,
    ) -> None:
        self._step_delay = max(0.0, step_delay_seconds)
        self._mode = mode

    @property
    def name(self) -> str:
        return "mock_upload_adapter"

    @property
    def is_simulated(self) -> bool:
        return True

    def execute(
        self,
        request: UploadRequest,
        on_progress: ProgressCallback | None = None,
    ) -> UploadResult:
        try:
            self.validate_request(request)
        except Exception as exc:
            return UploadResult(
                task_id=request.task_id,
                adapter_name=self.name,
                is_simulated=True,
                status=UploadOutcomeStatus.FAILED,
                summary=f"[SIMULATED] Pre-flight validation failed: {exc}",
                error_code="VALIDATION_FAILED",
                error_message=str(exc),
            )

        stages = [
            (15, "validating", "[SIMULATED] Checking local video file and channel profile isolation"),
            (45, "uploading", "[SIMULATED] Simulating chunk transfer (no network / no YouTube upload)"),
            (80, "processing", "[SIMULATED] Simulating metadata & description attachment"),
        ]

        for pct, stage, msg in stages:
            if on_progress is not None:
                on_progress(
                    UploadProgress(
                        task_id=request.task_id,
                        stage=stage,
                        percent=pct,
                        message=msg,
                        is_simulated=True,
                    )
                )
            if self._step_delay > 0:
                time.sleep(self._step_delay)

            if stage == "uploading" and self._mode == MockUploadMode.REQUIRES_ATTENTION:
                return UploadResult(
                    task_id=request.task_id,
                    adapter_name=self.name,
                    is_simulated=True,
                    status=UploadOutcomeStatus.REQUIRES_ATTENTION,
                    summary="[SIMULATED] Simulated security/login prompt — halted for user attention",
                    error_code="SIMULATED_ATTENTION_REQUIRED",
                    error_message="Simulated challenge requires manual user verification",
                )

            if stage == "uploading" and self._mode == MockUploadMode.FAIL_NETWORK:
                return UploadResult(
                    task_id=request.task_id,
                    adapter_name=self.name,
                    is_simulated=True,
                    status=UploadOutcomeStatus.FAILED,
                    summary="[SIMULATED] Simulated upload failure for retry testing",
                    error_code="SIMULATED_FAILURE",
                    error_message="Injected mock failure during simulated transfer",
                )

        if on_progress is not None:
            on_progress(
                UploadProgress(
                    task_id=request.task_id,
                    stage="completed",
                    percent=100,
                    message="[SIMULATED] Local mock upload finished (NOT uploaded to YouTube)",
                    is_simulated=True,
                )
            )

        return UploadResult(
            task_id=request.task_id,
            adapter_name=self.name,
            is_simulated=True,
            status=UploadOutcomeStatus.COMPLETED,
            summary=(
                f"[SIMULATED] Mock upload completed for '{request.title}' -> "
                f"channel '{request.channel_name}'. No real YouTube upload was performed."
            ),
            external_reference=f"simulated://task/{request.task_id}",
        )
