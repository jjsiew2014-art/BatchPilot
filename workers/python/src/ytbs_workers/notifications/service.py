"""Cross-platform non-blocking System Notification adapters and Rust Core event dispatcher."""

from __future__ import annotations

import logging
import os
import platform
import queue
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

APP_DISPLAY_NAME = "BatchPilot"
WINDOWS_APP_USER_MODEL_ID = "BatchPilot.Desktop.1.0"


def resolve_notification_icon_path() -> Path | None:
    """Locate the BatchPilot PNG icon across frozen bundles and source workspace."""
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "ui" / "assets" / "batchpilot_icon.png")
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "ui" / "assets" / "batchpilot_icon.png")
    parents = Path(__file__).resolve().parents
    if len(parents) > 5:
        repo_root = parents[5]
        candidates.extend(
            [
                repo_root / "apps" / "desktop" / "ui" / "assets" / "batchpilot_icon.png",
                repo_root / "BatchPilot icon.png",
            ]
        )
    for path in candidates:
        if path.is_file():
            return path
    return None


def ensure_windows_aumid_registered(
    app_id: str = WINDOWS_APP_USER_MODEL_ID,
    display_name: str = APP_DISPLAY_NAME,
    icon_path: Path | str | None = None,
) -> bool:
    """Register BatchPilot's Windows AppUserModelId under HKCU so toasts show BatchPilot name + icon."""
    if platform.system().lower() != "windows":
        return False
    try:
        import winreg

        resolved = Path(icon_path) if icon_path else resolve_notification_icon_path()
        key_path = rf"Software\Classes\AppUserModelId\{app_id}"
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, display_name)
            winreg.SetValueEx(key, "IconBackgroundColor", 0, winreg.REG_SZ, "00000000")
            if resolved is not None and resolved.is_file():
                winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(resolved.resolve()))
        return True
    except Exception as exc:
        logger.debug("Skipping HKCU AppUserModelId registration: %s", exc)
        return False

# Maps canonical notification event types -> notification_preferences column names
NOTIFICATION_PREF_MAP: dict[str, str] = {
    "new_video_imported": "new_video_imported",
    "description_matched": "description_matched",
    "upload_started": "upload_started",
    "upload_completed": "upload_completed",
    "video_published": "video_published",
    "upload_failed": "upload_failed",
    "authentication_required": "authentication_required",
    "manual_attention_required": "manual_attention_required",
    "recovery_completed": "recovery_completed",
    "report_generated": "report_generated",
}

# Only high-signal events surface as native desktop OS popups when `important_only` is active.
IMPORTANT_NOTIFICATION_EVENT_TYPES: frozenset[str] = frozenset(
    {
        "upload_failed",
        "authentication_required",
        "manual_attention_required",
        "batch_completed",
    }
)


class NotificationPayload(BaseModel):
    event_type: str
    title: str
    message: str
    severity: str = "info"  # info | success | warning | error
    important: bool = False
    silent: bool = False
    channel_id: str | None = None
    task_id: str | None = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class NotificationAdapter(Protocol):
    def send(self, payload: NotificationPayload) -> bool: ...


class InMemoryNotificationSink:
    """Deterministic in-memory notification sink used by automated & E2E tests."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.events: list[NotificationPayload] = []

    def send(self, payload: NotificationPayload) -> bool:
        with self._lock:
            self.events.append(payload)
        return True

    def clear(self) -> None:
        with self._lock:
            self.events.clear()


class WindowsNativeNotificationAdapter:
    """Non-blocking Windows native toast notification using WinRT ToastGeneric via PowerShell.

    All dynamic strings and paths are passed exclusively via environment variables (no string interpolation).
    """

    def __init__(
        self,
        *,
        app_id: str = WINDOWS_APP_USER_MODEL_ID,
        icon_path: Path | str | None = None,
    ) -> None:
        self._app_id = app_id
        self._icon_path = Path(icon_path) if icon_path else resolve_notification_icon_path()
        self._aumid_registered = False

    def send(self, payload: NotificationPayload) -> bool:
        if platform.system().lower() != "windows":
            return False

        icon_file = self._icon_path or resolve_notification_icon_path()
        if not self._aumid_registered:
            self._aumid_registered = ensure_windows_aumid_registered(
                self._app_id, APP_DISPLAY_NAME, icon_file
            )

        def _dispatch() -> None:
            script = (
                "$title = $env:YTBS_NOTIF_TITLE; "
                "$body = $env:YTBS_NOTIF_BODY; "
                "$appId = if ($env:YTBS_NOTIF_APP_ID) { $env:YTBS_NOTIF_APP_ID } else { 'BatchPilot.Desktop.1.0' }; "
                "$icon = $env:YTBS_NOTIF_ICON; "
                "$silent = $env:YTBS_NOTIF_SILENT; "
                "try { "
                "  [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null; "
                "  [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null; "
                "  $xml = [Windows.Data.Xml.Dom.XmlDocument]::new(); "
                "  $xml.LoadXml('<toast><visual><binding template=\"ToastGeneric\"><text/><text/></binding></visual></toast>'); "
                "  $nodes = $xml.GetElementsByTagName('text'); "
                "  $nodes.Item(0).AppendChild($xml.CreateTextNode($title)) | Out-Null; "
                "  $nodes.Item(1).AppendChild($xml.CreateTextNode($body)) | Out-Null; "
                "  if ($icon -and (Test-Path -LiteralPath $icon)) { "
                "    $binding = $xml.SelectSingleNode('/toast/visual/binding'); "
                "    $img = $xml.CreateElement('image'); "
                "    $img.SetAttribute('placement', 'appLogoOverride'); "
                "    $img.SetAttribute('hint-crop', 'none'); "
                "    $img.SetAttribute('src', ([Uri]::new($icon)).AbsoluteUri); "
                "    $binding.AppendChild($img) | Out-Null; "
                "  } "
                "  if ($silent -eq '1') { "
                "    $audio = $xml.CreateElement('audio'); "
                "    $audio.SetAttribute('silent', 'true'); "
                "    $xml.DocumentElement.AppendChild($audio) | Out-Null; "
                "  } "
                "  $toast = [Windows.UI.Notifications.ToastNotification]::new($xml); "
                "  $notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId); "
                "  $notifier.Show($toast); "
                "} catch { }"
            )
            env = os.environ.copy()
            env["YTBS_NOTIF_TITLE"] = payload.title[:160]
            env["YTBS_NOTIF_BODY"] = payload.message[:400]
            env["YTBS_NOTIF_APP_ID"] = self._app_id
            env["YTBS_NOTIF_ICON"] = str(icon_file.resolve()) if (icon_file and icon_file.is_file()) else ""
            env["YTBS_NOTIF_SILENT"] = "1" if payload.silent else "0"
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                subprocess.run(
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                    env=env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                    check=False,
                    creationflags=creationflags,
                )
            except Exception as exc:
                logger.debug("Windows toast notification skipped: %s", exc)

        threading.Thread(target=_dispatch, name="ytbs-win-notif", daemon=True).start()
        return True


class MacOSNativeNotificationAdapter:
    """Non-blocking macOS native notification via `osascript` argv parameters (no shell interpolation)."""

    def send(self, payload: NotificationPayload) -> bool:
        if platform.system().lower() != "darwin":
            return False

        def _dispatch() -> None:
            script = (
                'on run argv\n'
                'display notification (item 2 of argv) with title "BatchPilot" subtitle (item 1 of argv)\n'
                'end run'
            )
            try:
                subprocess.run(
                    ["osascript", "-e", script, payload.title[:160], payload.message[:400]],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                    check=False,
                )
            except Exception as exc:
                logger.debug("macOS notification skipped: %s", exc)

        threading.Thread(target=_dispatch, name="ytbs-mac-notif", daemon=True).start()
        return True


def create_default_notification_adapter() -> NotificationAdapter:
    sys_name = platform.system().lower()
    if sys_name == "windows":
        return WindowsNativeNotificationAdapter()
    if sys_name == "darwin":
        return MacOSNativeNotificationAdapter()
    return InMemoryNotificationSink()


class NotificationService:
    """Translates Rust Core IPC events into preference-checked native notifications + DB history.

    Uses a dedicated daemon worker queue so dispatching NEVER blocks the Qt UI thread or the
    `CoreClient` stdout reader thread (avoiding IPC reader deadlocks).
    """

    def __init__(
        self,
        core_client: Any,
        adapter: NotificationAdapter | None = None,
        *,
        important_only: bool | None = None,
    ) -> None:
        self._core = core_client
        self._adapter: NotificationAdapter = adapter or create_default_notification_adapter()
        # In production native desktop runtimes, suppress routine per-video/import chatter by default
        # so only important alerts (failures, auth/attention required, batch summary, test) pop up.
        self._important_only: bool = (
            isinstance(
                self._adapter,
                (WindowsNativeNotificationAdapter, MacOSNativeNotificationAdapter),
            )
            if important_only is None
            else bool(important_only)
        )
        self._queue: queue.Queue[NotificationPayload | None] = queue.Queue()
        self._stop = False
        self._worker = threading.Thread(
            target=self._worker_loop,
            name="ytbs-notif-dispatcher",
            daemon=True,
        )
        self._worker.start()

    @property
    def important_only(self) -> bool:
        return self._important_only

    def set_important_only(self, enabled: bool) -> None:
        self._important_only = bool(enabled)

    @staticmethod
    def is_important_payload(payload: NotificationPayload) -> bool:
        return bool(
            payload.important
            or payload.severity in ("warning", "error")
            or payload.event_type in IMPORTANT_NOTIFICATION_EVENT_TYPES
        )

    @property
    def adapter(self) -> NotificationAdapter:
        return self._adapter

    def set_adapter(self, adapter: NotificationAdapter) -> None:
        self._adapter = adapter

    def stop(self) -> None:
        self._stop = True
        self._queue.put(None)
        if self._worker.is_alive():
            self._worker.join(timeout=2.0)

    def flush(self, timeout: float = 5.0) -> bool:
        """Wait until all currently queued notifications have been processed (used in tests)."""
        done = threading.Event()

        def _wait() -> None:
            self._queue.join()
            done.set()

        t = threading.Thread(target=_wait, daemon=True)
        t.start()
        return done.wait(timeout=timeout)

    def handle_ipc_event(self, event_name: str, payload: dict[str, Any]) -> NotificationPayload | None:
        if event_name == "NOTIFICATION_RECORDED":
            return None
        mapped = self._map_ipc_event(event_name, payload)
        if mapped is None:
            return None
        self._queue.put(mapped)
        return mapped

    def notify_async(self, payload: NotificationPayload) -> None:
        self._queue.put(payload)

    def notify(self, payload: NotificationPayload) -> NotificationPayload | None:
        if self._important_only and not self.is_important_payload(payload):
            return None
        prefs = self._fetch_preferences()
        if not prefs.get("enabled", True):
            return None
        pref_key = NOTIFICATION_PREF_MAP.get(payload.event_type)
        if pref_key and not prefs.get(pref_key, True):
            return None

        delivered = False
        if prefs.get("desktop_enabled", True):
            sound_enabled = bool(prefs.get("sound_enabled", True))
            effective_payload = (
                payload
                if (sound_enabled and not payload.silent)
                else payload.model_copy(update={"silent": True})
            )
            try:
                delivered = bool(self._adapter.send(effective_payload))
            except Exception as exc:
                logger.warning("Notification adapter failed: %s", exc)
                delivered = False

        try:
            if self._core.is_connected:
                self._core.call(
                    "RECORD_NOTIFICATION_EVENT",
                    {
                        "event_type": payload.event_type,
                        "title": payload.title,
                        "message": payload.message,
                        "severity": payload.severity,
                        "delivered": delivered,
                        "channel_id": payload.channel_id,
                        "task_id": payload.task_id,
                    },
                    timeout=5.0,
                )
        except Exception as exc:
            logger.debug("Could not persist notification history: %s", exc)
        return payload

    def _worker_loop(self) -> None:
        while not self._stop:
            try:
                item = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                if item is None:
                    break
                self.notify(item)
            except Exception as exc:
                logger.debug("Notification dispatch loop error: %s", exc)
            finally:
                self._queue.task_done()

    def _fetch_preferences(self) -> dict[str, Any]:
        try:
            if self._core.is_connected:
                return dict(self._core.call("GET_NOTIFICATION_PREFERENCES", {}, timeout=3.0))
        except Exception:
            pass
        return {"enabled": True, "desktop_enabled": True}

    @staticmethod
    def _map_ipc_event(event_name: str, p: dict[str, Any]) -> NotificationPayload | None:
        cid = p.get("channel_id")
        tid = p.get("task_id")

        if event_name == "VIDEO_IMPORTED":
            return NotificationPayload(
                event_type="new_video_imported",
                title="New Video Imported",
                message=f"Imported '{p.get('filename', 'video')}' to Video Library.",
                severity="info",
                channel_id=cid,
            )
        if event_name in ("CAPTION_MATCHED", "DESCRIPTION_APPROVED"):
            msg = (
                f"Approved description saved (video {p.get('video_id', '')})."
                if event_name == "DESCRIPTION_APPROVED"
                else f"Matched TXT descriptions ({p.get('matched', 0)} matched)."
            )
            return NotificationPayload(
                event_type="description_matched",
                title="Description / Caption Matched",
                message=msg,
                severity="success",
                channel_id=cid,
            )
        if event_name == "UPLOAD_STARTED":
            return NotificationPayload(
                event_type="upload_started",
                title="Upload Started",
                message=f"Started upload task {str(tid or '')[:8]} (attempt #{p.get('attempt_number', 1)}).",
                severity="info",
                channel_id=cid,
                task_id=tid,
            )
        if event_name == "UPLOAD_COMPLETED":
            return NotificationPayload(
                event_type="upload_completed",
                title="Upload Completed",
                message=str(p.get("message") or f"Upload task {str(tid or '')[:8]} completed."),
                severity="success",
                channel_id=cid,
                task_id=tid,
            )
        if event_name == "UPLOAD_VERIFIED":
            return NotificationPayload(
                event_type="video_published",
                title="Video Verified / Published",
                message=str(p.get("message") or f"YouTube Studio verification completed for task {str(tid or '')[:8]}."),
                severity="success",
                channel_id=cid,
                task_id=tid,
            )
        if event_name in ("UPLOAD_FAILED", "TASK_FAILED"):
            return NotificationPayload(
                event_type="upload_failed",
                title="Upload Failed",
                message=str(p.get("message") or f"Upload task {str(tid or '')[:8]} failed."),
                severity="error",
                important=True,
                channel_id=cid,
                task_id=tid,
            )
        if event_name == "AUTHENTICATION_REQUIRED":
            return NotificationPayload(
                event_type="authentication_required",
                title="Channel Authentication Required",
                message=str(p.get("message") or "Manual sign-in or security verification required in Browser Profile."),
                severity="warning",
                important=True,
                channel_id=cid,
                task_id=tid,
            )
        if event_name in ("UPLOAD_REQUIRES_ATTENTION", "SCHEDULE_REQUIRES_ATTENTION", "BROWSER_CRASHED"):
            return NotificationPayload(
                event_type="manual_attention_required",
                title="Manual Attention Required",
                message=str(p.get("message") or "An upload or scheduled publication requires operator review."),
                severity="warning",
                important=True,
                channel_id=cid,
                task_id=tid,
            )
        if event_name == "UPLOAD_RECOVERY_COMPLETED":
            return NotificationPayload(
                event_type="recovery_completed",
                title="Recovery Action Completed",
                message=f"Task {str(tid or '')[:8]} recovery action '{p.get('action', 'completed')}' -> {p.get('new_stage', '')}.",
                severity="success",
                channel_id=cid,
                task_id=tid,
            )
        if event_name == "REPORT_GENERATED":
            return NotificationPayload(
                event_type="report_generated",
                title="Report Generated",
                message=f"Generated {p.get('report_type', 'report')} ({str(p.get('format', '')).upper()}): {p.get('file_path', '')}",
                severity="success",
                channel_id=cid,
            )
        return None
