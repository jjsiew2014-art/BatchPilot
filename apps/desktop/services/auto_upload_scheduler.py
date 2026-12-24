"""Background Auto-Upload Start Time scheduler with Windows WakeLock and channel-grouped batching."""

from __future__ import annotations

import logging
import socket
import sys
import time
from collections import OrderedDict
from typing import Any, Callable

from PySide6.QtCore import QObject, QTimer, Signal

from services.core_client import CoreClient
from services.worker_manager import WorkerManager
from ytbs_workers.notifications import NotificationPayload

logger = logging.getLogger(__name__)

_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001
_MAX_OFFLINE_RETRIES = 5
_OFFLINE_BACKOFF_SEC = 60.0


def default_network_check(host: str = "studio.youtube.com", port: int = 443, timeout: float = 3.0) -> bool:
    """Lightweight TCP reachability check before launching headless Playwright."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


class WindowsWakeLock:
    """Prevents Windows system sleep (screen may still turn off) while Auto-Uploads are pending/running."""

    def __init__(self) -> None:
        self._active = False

    @property
    def is_active(self) -> bool:
        return self._active

    def acquire(self) -> bool:
        if self._active:
            return True
        if sys.platform == "win32":
            try:
                import ctypes

                res = ctypes.windll.kernel32.SetThreadExecutionState(
                    _ES_CONTINUOUS | _ES_SYSTEM_REQUIRED
                )
                if res == 0:
                    logger.warning("SetThreadExecutionState(ES_SYSTEM_REQUIRED) returned 0")
                    return False
            except Exception as exc:
                logger.debug("Failed to acquire Windows WakeLock: %s", exc)
                return False
        self._active = True
        return True

    def release(self) -> None:
        if not self._active:
            return
        if sys.platform == "win32":
            try:
                import ctypes

                ctypes.windll.kernel32.SetThreadExecutionState(_ES_CONTINUOUS)
            except Exception as exc:
                logger.debug("Failed to release Windows WakeLock: %s", exc)
        self._active = False

    def set_held(self, should_hold: bool) -> None:
        if should_hold:
            self.acquire()
        else:
            self.release()


class AutoUploadScheduler(QObject):
    """Polls Rust Core for due Auto-Upload Start Time tasks and dispatches them silently in background."""

    summary_changed = Signal(int, str, bool)  # (pending_count, next_at_utc, is_running_auto_batch)
    auto_batch_started = Signal(str, list)  # (run_id, tasks)
    auto_batch_progress = Signal(dict)
    auto_batch_finished = Signal(dict, int)  # (summary, total)
    notification_requested = Signal(str, bool)  # (message, is_error)

    def __init__(
        self,
        core: CoreClient,
        workers: WorkerManager,
        parent: QObject | None = None,
        *,
        tick_interval_ms: int = 15_000,
        network_check_fn: Callable[[], bool] | None = None,
        wake_lock: WindowsWakeLock | None = None,
        studio_url: str = "https://studio.youtube.com",
    ) -> None:
        super().__init__(parent)
        self._core = core
        self._workers = workers
        self._network_check = network_check_fn or default_network_check
        self._wake_lock = wake_lock or WindowsWakeLock()
        self._studio_url = studio_url

        self._timer = QTimer(self)
        self._timer.setInterval(max(100, int(tick_interval_ms)))
        self._timer.timeout.connect(self._on_tick)

        self._poll_in_flight = False
        self._running_auto_batch = False
        self._active_run_id: str | None = None
        self._active_batch_size = 0
        self._pending_count = 0
        self._next_at_utc = ""
        self._pending_channel_groups: list[list[dict[str, Any]]] = []
        self._offline_retries: dict[str, int] = {}
        self._offline_backoff_until: float = 0.0
        self._current_settings: dict[str, Any] = {
            "window_mode": "background",
            "prevent_sleep": True,
            "minimize_to_tray_on_close": True,
            "misfire_grace_minutes": 30,
        }

    @property
    def wake_lock(self) -> WindowsWakeLock:
        return self._wake_lock

    @property
    def pending_count(self) -> int:
        return self._pending_count

    @property
    def next_at_utc(self) -> str:
        return self._next_at_utc

    @property
    def is_running_auto_batch(self) -> bool:
        return self._running_auto_batch

    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start()
        self.refresh_summary()

    def stop(self) -> None:
        if self._timer.isActive():
            self._timer.stop()
        self._pending_channel_groups.clear()
        self._wake_lock.release()

    def trigger_poll_now(self) -> None:
        self._on_tick()

    def _read_settings(self) -> dict[str, Any]:
        if hasattr(self._workers, "read_auto_upload_settings"):
            try:
                self._current_settings = dict(self._workers.read_auto_upload_settings())
            except Exception:
                pass
        return self._current_settings

    def _update_wake_lock(self) -> None:
        prevent_sleep = bool(self._current_settings.get("prevent_sleep", True))
        should_hold = prevent_sleep and (
            self._pending_count > 0
            or self._running_auto_batch
            or bool(self._pending_channel_groups)
        )
        self._wake_lock.set_held(should_hold)

    def _emit_summary(self, pending_count: int, next_at_utc: str | None) -> None:
        self._pending_count = max(0, int(pending_count or 0))
        self._next_at_utc = str(next_at_utc or "")
        self._update_wake_lock()
        self.summary_changed.emit(
            self._pending_count,
            self._next_at_utc,
            self._running_auto_batch,
        )

    def refresh_summary(self) -> None:
        self._read_settings()

        def _on_ok(res: dict[str, Any]) -> None:
            self._emit_summary(
                int((res or {}).get("pending_count") or 0),
                (res or {}).get("next_auto_upload_at_utc"),
            )

        self._core.call_async(
            "GET_AUTO_UPLOAD_SUMMARY",
            {},
            on_success=_on_ok,
            on_error=lambda _e: None,
        )

    def _on_tick(self) -> None:
        if self._poll_in_flight:
            return
        if not self._core.is_connected:
            return

        settings = self._read_settings()
        has_active = bool(
            hasattr(self._workers, "has_active_uploads") and self._workers.has_active_uploads()
        )

        # If we have queued channel groups from a previous claim, run next when idle
        if not self._running_auto_batch and not has_active and self._pending_channel_groups:
            if time.monotonic() >= self._offline_backoff_until:
                nxt = self._pending_channel_groups.pop(0)
                self._launch_channel_group(nxt, settings)
            return

        if self._running_auto_batch or has_active:
            self.refresh_summary()
            return

        if time.monotonic() < self._offline_backoff_until:
            self.refresh_summary()
            return

        grace = int(settings.get("misfire_grace_minutes", 30))
        self._poll_in_flight = True

        def _on_claimed(res: dict[str, Any]) -> None:
            self._poll_in_flight = False
            data = res or {}
            claimed = list(data.get("claimed_tasks") or [])
            misfired = list(data.get("misfired_tasks") or [])
            self._emit_summary(
                int(data.get("pending_count") or 0),
                data.get("next_auto_upload_at_utc"),
            )
            if misfired:
                self._handle_misfired(misfired)
            if claimed:
                self._handle_claimed(claimed, settings)

        def _on_err(exc: Exception) -> None:
            self._poll_in_flight = False
            logger.debug("AutoUploadScheduler poll failed: %s", exc)

        self._core.call_async(
            "CLAIM_DUE_AUTO_UPLOAD_TASKS",
            {"grace_minutes": grace},
            on_success=_on_claimed,
            on_error=_on_err,
        )

    def _notify_desktop(self, title: str, message: str, *, is_error: bool = False) -> None:
        self.notification_requested.emit(message, is_error)
        ns = getattr(self._workers, "notification_service", None)
        if ns is not None and hasattr(ns, "notify_async"):
            try:
                ns.notify_async(
                    NotificationPayload(
                        event_type="upload_failed" if is_error else "upload_started",
                        title=title,
                        message=message,
                        severity="error" if is_error else "info",
                        important=is_error,
                    )
                )
            except Exception:
                pass

    def _handle_misfired(self, misfired: list[dict[str, Any]]) -> None:
        cnt = len(misfired)
        if cnt == 1:
            ttl = str(misfired[0].get("title") or misfired[0].get("video_filename") or "video")
            msg = f"Missed Auto-Upload Start Time for '{ttl}'. Review it in Upload Queue."
        else:
            msg = f"Missed Auto-Upload Start Time for {cnt} tasks. Review them in Upload Queue."
        self._notify_desktop("Auto-Upload Missed", msg, is_error=True)

    def _handle_claimed(self, claimed: list[dict[str, Any]], settings: dict[str, Any]) -> None:
        if not self._network_check():
            retry_ids: list[str] = []
            exhausted: list[dict[str, Any]] = []
            for t in claimed:
                tid = str(t.get("id") or "")
                if not tid:
                    continue
                attempts = self._offline_retries.get(tid, 0) + 1
                if attempts >= _MAX_OFFLINE_RETRIES:
                    self._offline_retries.pop(tid, None)
                    exhausted.append(t)
                else:
                    self._offline_retries[tid] = attempts
                    retry_ids.append(tid)
            if retry_ids:
                self._offline_backoff_until = time.monotonic() + _OFFLINE_BACKOFF_SEC
                self._core.call_async(
                    "RELEASE_CLAIMED_AUTO_UPLOAD_TASKS",
                    {"task_ids": retry_ids},
                    on_success=lambda _r: self.refresh_summary(),
                    on_error=lambda _e: None,
                )
                self._notify_desktop(
                    "Auto-Upload Waiting for Network",
                    f"Network unavailable for {len(retry_ids)} Auto-Upload task(s). Will retry in 60s.",
                    is_error=True,
                )
            for t in exhausted:
                self._core.call_async(
                    "UPDATE_UPLOAD_STAGE",
                    {
                        "task_id": str(t["id"]),
                        "stage": "failed",
                        "error_code": "NETWORK_UNAVAILABLE",
                        "error_message": "Auto-Upload failed after 5 offline retry attempts.",
                    },
                    on_error=lambda _e: None,
                )
            if exhausted:
                self._notify_desktop(
                    "Auto-Upload Failed (Offline)",
                    f"{len(exhausted)} Auto-Upload task(s) failed due to no network connection.",
                    is_error=True,
                )
            return

        # Online — reset offline retry counters for claimed tasks
        for t in claimed:
            self._offline_retries.pop(str(t.get("id") or ""), None)

        groups: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
        for t in claimed:
            cid = str(t.get("channel_id") or "")
            groups.setdefault(cid, []).append(t)

        grouped_lists = list(groups.values())
        first_group = grouped_lists[0]
        self._pending_channel_groups.extend(grouped_lists[1:])
        self._launch_channel_group(first_group, settings)

    def _launch_channel_group(
        self, tasks: list[dict[str, Any]], settings: dict[str, Any]
    ) -> None:
        if not tasks:
            return
        task_ids = [str(t["id"]) for t in tasks if t.get("id")]
        if not task_ids:
            return

        win_mode = str(settings.get("window_mode") or "background").strip().lower()
        cd_mins = [
            float(t["auto_upload_cooldown_min_sec"])
            for t in tasks
            if t.get("auto_upload_cooldown_min_sec") is not None
        ]
        cd_maxs = [
            float(t["auto_upload_cooldown_max_sec"])
            for t in tasks
            if t.get("auto_upload_cooldown_max_sec") is not None
        ]
        min_delay = max(cd_mins) if cd_mins else 5.0
        max_delay = max(cd_maxs) if cd_maxs else max(min_delay, 10.0)

        ch_name = str(tasks[0].get("channel_name") or "Channel")
        self._running_auto_batch = True
        self._active_batch_size = len(task_ids)
        self._update_wake_lock()
        self.summary_changed.emit(self._pending_count, self._next_at_utc, True)

        def _on_progress(ev: dict[str, Any]) -> None:
            self.auto_batch_progress.emit(ev)

        def _on_success(summary: dict[str, Any]) -> None:
            self._running_auto_batch = False
            self._active_run_id = None
            total = self._active_batch_size
            self._active_batch_size = 0
            self.auto_batch_finished.emit(summary or {}, total)
            self._notify_desktop(
                "Auto-Upload Completed",
                f"Finished Auto-Upload batch on '{ch_name}' ({total} task(s)).",
                is_error=False,
            )
            self.refresh_summary()
            if self._pending_channel_groups:
                nxt = self._pending_channel_groups.pop(0)
                QTimer.singleShot(500, lambda g=nxt: self._launch_channel_group(g, self._read_settings()))

        def _on_error(exc: Exception) -> None:
            self._running_auto_batch = False
            self._active_run_id = None
            total = self._active_batch_size
            self._active_batch_size = 0
            self.auto_batch_finished.emit({"error": str(exc)}, total)
            self._notify_desktop(
                "Auto-Upload Error",
                f"Auto-Upload batch on '{ch_name}' encountered an error: {exc}",
                is_error=True,
            )
            self.refresh_summary()
            if self._pending_channel_groups:
                nxt = self._pending_channel_groups.pop(0)
                QTimer.singleShot(500, lambda g=nxt: self._launch_channel_group(g, self._read_settings()))

        run_id = self._workers.run_quick_upload_batch_async(
            task_ids,
            studio_url=self._studio_url,
            headless=False,
            window_mode_override=win_mode,
            min_delay_sec=min_delay,
            max_delay_sec=max_delay,
            on_task_progress=_on_progress,
            on_success=_on_success,
            on_error=_on_error,
        )
        self._active_run_id = run_id
        self.auto_batch_started.emit(run_id, tasks)
        self._notify_desktop(
            "Auto-Upload Started",
            f"Auto-Upload started for {len(task_ids)} video(s) on '{ch_name}' ({win_mode}).",
            is_error=False,
        )
