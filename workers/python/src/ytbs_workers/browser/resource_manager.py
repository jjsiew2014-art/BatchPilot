"""Multi-channel Browser Resource Manager controlling upload concurrency & per-channel exclusive locks."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from pydantic import BaseModel, Field

from .browser_manager import BrowserError, BrowserManager


class BrowserResourceStatus(BaseModel):
    max_concurrent_uploads: int
    max_active_browsers: int
    active_uploads: int
    active_browsers: int
    queued_uploads: int
    active_channel_ids: list[str] = Field(default_factory=list)
    busy_upload_channel_ids: list[str] = Field(default_factory=list)


class BrowserResourceManager:
    """Enforces conservative concurrency & strict per-channel exclusion across unlimited registered channels.

    - Default upload concurrency: 1 (user-configurable).
    - Prevents two workers from controlling the same channel profile or uploading concurrently to the same channel.
    - Cleanly releases browser slots on completion, cancellation, or crash.
    """

    def __init__(
        self,
        browser_manager: BrowserManager,
        *,
        max_concurrent_uploads: int = 1,
        max_active_browsers: int = 2,
    ) -> None:
        self._browser = browser_manager
        self._max_uploads = max(1, min(8, int(max_concurrent_uploads)))
        self._max_browsers = max(self._max_uploads, min(10, int(max_active_browsers)))
        self._upload_sem = asyncio.Semaphore(self._max_uploads)
        self._channel_locks: dict[str, asyncio.Lock] = {}
        self._busy_upload_channels: set[str] = set()
        self._queued_uploads = 0

    @property
    def browser_manager(self) -> BrowserManager:
        return self._browser

    def configure_limits(
        self, *, max_concurrent_uploads: int | None = None, max_active_browsers: int | None = None
    ) -> None:
        if max_concurrent_uploads is not None:
            self._max_uploads = max(1, min(8, int(max_concurrent_uploads)))
            self._upload_sem = asyncio.Semaphore(self._max_uploads)
        if max_active_browsers is not None:
            self._max_browsers = max(self._max_uploads, min(10, int(max_active_browsers)))

    def _channel_lock(self, key: str) -> asyncio.Lock:
        lock = self._channel_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._channel_locks[key] = lock
        return lock

    def get_status(self) -> BrowserResourceStatus:
        sessions = self._browser.active_sessions()
        return BrowserResourceStatus(
            max_concurrent_uploads=self._max_uploads,
            max_active_browsers=self._max_browsers,
            active_uploads=len(self._busy_upload_channels),
            active_browsers=len(sessions),
            queued_uploads=self._queued_uploads,
            active_channel_ids=[s.channel_id for s in sessions],
            busy_upload_channel_ids=sorted(self._busy_upload_channels),
        )

    @asynccontextmanager
    async def acquire_upload_slot(
        self,
        channel_id: str,
        *,
        profile_dir: str | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> AsyncIterator[None]:
        """Acquire both a global upload concurrency slot and an exclusive per-profile/channel lock."""
        self._queued_uploads += 1
        sem = self._upload_sem
        sem_acquired = False
        lock_key = str(Path(profile_dir).resolve()) if (profile_dir and profile_dir.strip()) else channel_id
        ch_lock = self._channel_lock(lock_key)
        ch_acquired = False
        try:
            if cancel_event is not None and cancel_event.is_set():
                raise asyncio.CancelledError("Upload cancelled while queued for browser slot")

            await sem.acquire()
            sem_acquired = True

            if cancel_event is not None and cancel_event.is_set():
                raise asyncio.CancelledError("Upload cancelled before acquiring channel profile lock")

            await ch_lock.acquire()
            ch_acquired = True
            self._queued_uploads = max(0, self._queued_uploads - 1)

            # Enforce max_active_browsers ceiling by closing idle non-uploading sessions if needed
            if (
                not self._browser.is_channel_open(channel_id)
                and len(self._browser.active_sessions()) >= self._max_browsers
            ):
                idle = [
                    s.channel_id
                    for s in self._browser.active_sessions()
                    if s.channel_id not in self._busy_upload_channels
                ]
                if idle:
                    await self._browser.close_channel_context(idle[0])
                else:
                    raise BrowserError(
                        code="BROWSER_RESOURCE_LIMIT",
                        message=(
                            f"Maximum active browser instances ({self._max_browsers}) reached. "
                            "Task remains queued until an active browser closes."
                        ),
                        channel_id=channel_id,
                    )

            self._busy_upload_channels.add(channel_id)
            yield
        except BaseException:
            if not ch_acquired:
                self._queued_uploads = max(0, self._queued_uploads - 1)
            raise
        finally:
            self._busy_upload_channels.discard(channel_id)
            if ch_acquired:
                ch_lock.release()
            if sem_acquired:
                sem.release()
