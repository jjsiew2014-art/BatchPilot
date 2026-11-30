"""Abstract upload adapter contract for Mock (Phase 1) and future Playwright (Phase 2+) adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, Field


class UploadOutcomeStatus(str, Enum):
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    REQUIRES_ATTENTION = "requires_attention"


class UploadRequest(BaseModel):
    task_id: str
    video_id: str
    video_path: str
    channel_id: str
    channel_name: str
    profile_dir: str
    title: str
    description: str
    scheduled_at: str | None = None
    is_simulated: bool = True


class UploadProgress(BaseModel):
    task_id: str
    stage: str
    percent: int = Field(ge=0, le=100)
    message: str
    is_simulated: bool = True


class UploadResult(BaseModel):
    task_id: str
    adapter_name: str
    is_simulated: bool
    status: UploadOutcomeStatus
    summary: str
    error_code: str | None = None
    error_message: str | None = None
    external_reference: str | None = None


ProgressCallback = Callable[[UploadProgress], None]


class BaseUploadAdapter(ABC):
    """Base interface that both MockUploadAdapter and future PlaywrightYouTubeAdapter implement."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Adapter identifier."""

    @property
    @abstractmethod
    def is_simulated(self) -> bool:
        """True if this adapter only simulates uploads locally and performs NO YouTube network upload."""

    def validate_request(self, request: UploadRequest) -> None:
        if not request.video_path or not Path(request.video_path).is_file():
            raise FileNotFoundError(f"Video file not found on disk: {request.video_path}")
        if not request.channel_id.strip():
            raise ValueError("channel_id is required")
        if not request.profile_dir.strip():
            raise ValueError("Independent channel profile_dir is required")

    @abstractmethod
    def execute(
        self,
        request: UploadRequest,
        on_progress: ProgressCallback | None = None,
    ) -> UploadResult:
        """Run an upload (or simulated upload) and return a structured UploadResult."""
