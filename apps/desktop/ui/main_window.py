"""Main application window connecting streamlined sidebar navigation, 9 active pages, and live Rust Core events."""

from __future__ import annotations

import os

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from services.core_client import CoreClient
from services.event_listener import EventListener
from services.worker_manager import WorkerManager
from ui.components import Sidebar, apply_windows_taskbar_icon, load_app_icon
from ui.i18n import (
    apply_language,
    get_language,
    register_language_listener,
    tr,
    unregister_language_listener,
)
from ui.styles.theme_manager import apply_theme, get_theme_mode
from ui.pages import (
    ChannelsPage,
    DashboardPage,
    DescriptionsPage,
    HistoryPage,
    PublishingCalendarPage,
    QuickUploadPage,
    SettingsPage,
    UploadQueuePage,
    VideoLibraryPage,
)


class MainWindow(QMainWindow):
    def __init__(
        self,
        core_client: CoreClient,
        event_listener: EventListener,
        worker_manager: WorkerManager,
        parent=None,
        *,
        enable_first_run_tutorial: bool | None = None,
    ) -> None:
        super().__init__(parent)
        self._core = core_client
        self._events = event_listener
        self._workers = worker_manager

        self.setWindowTitle("BatchPilot")
        self._win_taskbar_icon_applied = False
        app_icon = load_app_icon()
        if not app_icon.isNull():
            self.setWindowIcon(app_icon)
            qt_app = QApplication.instance()
            if qt_app is not None:
                qt_app.setWindowIcon(app_icon)
        self.resize(1380, 860)
        self.setMinimumSize(1120, 700)

        root = QWidget()
        root.setObjectName("CentralRoot")
        self.setCentralWidget(root)

        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.sidebar = Sidebar()
        self.sidebar.page_selected.connect(self.switch_page)
        outer.addWidget(self.sidebar)

        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(0)

        self.stack = QStackedWidget()
        right_col.addWidget(self.stack, 1)
        self._last_notification: tuple[str, bool] = ("Ready — Connected to Rust Core Engine", False)

        outer.addLayout(right_col, 1)

        quick_page = QuickUploadPage(
            self._core,
            self._workers,
            self.notify,
            open_page_fn=self._open_from_quick_upload,
        )
        dashboard_page = DashboardPage(self._core, self.notify)
        channels_page = ChannelsPage(self._core, self.notify, self._workers)
        descriptions_page = DescriptionsPage(self._core, self._workers, self.notify)
        video_library_page = VideoLibraryPage(self._core, self.notify, workers=self._workers)
        upload_queue_page = UploadQueuePage(self._core, self._workers, self.notify)
        calendar_page = PublishingCalendarPage(self._core, self.notify)
        history_page = HistoryPage(self._core, self.notify, workers=self._workers)
        settings_page = SettingsPage(self._core, self.notify, self._handle_reconnect, workers=self._workers)

        dashboard_page.open_page_requested.connect(self.switch_page)
        calendar_page.open_page_requested.connect(self.switch_page)

        self.pages: dict[str, QWidget] = {
            "quick_upload": quick_page,
            "dashboard": dashboard_page,
            "channels": channels_page,
            "descriptions": descriptions_page,
            "video_library": video_library_page,
            "upload_queue": upload_queue_page,
            "publishing_calendar": calendar_page,
            "history": history_page,
            "settings": settings_page,
        }
        for page in self.pages.values():
            self.stack.addWidget(page)
        # Backward-compatible Phase 1 route alias
        self.pages["scheduler"] = calendar_page

        self._wire_events()
        register_language_listener(self._on_language_changed)
        try:
            saved_settings = (self._core.call("GET_SETTINGS", {}) or {}).get("settings") or {}
            saved_appearance = str(saved_settings.get("ui.appearance") or get_theme_mode() or "dark")
            saved_language = str(saved_settings.get("ui.language") or get_language() or "en")
        except Exception:
            saved_appearance = get_theme_mode() or "dark"
            saved_language = get_language() or "en"
        apply_theme(saved_appearance)
        apply_language(saved_language)

        if enable_first_run_tutorial is None:
            is_offscreen = os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen"
            disabled_env = os.environ.get("BATCHPILOT_DISABLE_AUTO_TUTORIAL", "").strip() == "1"
            auto_tutorial_enabled = not is_offscreen and not disabled_env
        else:
            auto_tutorial_enabled = bool(enable_first_run_tutorial)

        tutorial_done = bool(saved_settings.get("ui.quick_upload_tutorial_v1_done", False))
        if auto_tutorial_enabled and not tutorial_done:
            self.switch_page("quick_upload")
            QTimer.singleShot(
                350,
                lambda: quick_page.start_tutorial(manual=False) if self._current_page_key == "quick_upload" else None,
            )
        else:
            self.switch_page("dashboard")

    def _on_language_changed(self, _lang: str) -> None:
        current = getattr(self, "_current_page_key", "")
        if current and current in self.pages and current not in ("settings", "quick_upload"):
            page = self.pages[current]
            if hasattr(page, "refresh"):
                try:
                    page.refresh()  # type: ignore[attr-defined]
                except Exception:
                    pass

    def _open_from_quick_upload(self, page_key: str, subtab: str | None = None) -> None:
        self.switch_page(page_key)

    def _wire_events(self) -> None:
        self._events.core_disconnected.connect(self._on_core_disconnected)
        self._events.core_reconnected.connect(self._on_core_reconnected)
        self._events.import_progress.connect(
            self.pages["video_library"].handle_import_progress  # type: ignore[attr-defined]
        )
        self._events.import_completed.connect(
            self.pages["video_library"].handle_import_completed  # type: ignore[attr-defined]
        )
        self._events.channel_changed.connect(
            lambda _e, _p: (
                self._refresh_current_if({"dashboard", "channels", "descriptions", "video_library", "publishing_calendar", "upload_queue"}),
                self.pages["quick_upload"].refresh_channels_non_destructive(),  # type: ignore[attr-defined]
            )
        )
        self._events.video_imported.connect(lambda _p: self._refresh_current_if({"dashboard", "video_library", "publishing_calendar"}))
        self._events.caption_matched.connect(lambda _p: self._refresh_current_if({"video_library"}))
        self._events.description_generated.connect(lambda _p: self._refresh_current_if({"video_library"}))
        self._events.template_updated.connect(lambda _p: self._refresh_current_if({"descriptions"}))
        self._events.description_v2_changed.connect(lambda _e, _p: self._refresh_current_if({"video_library", "publishing_calendar"}))
        self._events.task_changed.connect(
            lambda n, p: (
                self._refresh_current_if({"dashboard", "channels", "upload_queue", "history"}),
                self.pages["quick_upload"].on_upload_event(n, p),  # type: ignore[attr-defined]
            )
        )
        self._events.upload_v4_changed.connect(
            lambda n, p: (
                self._refresh_current_if({"dashboard", "channels", "upload_queue", "history"}),
                self.pages["quick_upload"].on_upload_event(n, p),  # type: ignore[attr-defined]
            )
        )
        self._events.recovery_changed.connect(lambda _e, _p: self._refresh_current_if({"dashboard", "upload_queue", "history", "settings"}))
        self._events.watch_folder_changed.connect(lambda _e, _p: self._refresh_current_if({"dashboard", "channels", "video_library", "upload_queue"}))
        self._events.report_generated.connect(lambda _p: self._refresh_current_if({"settings"}))
        self._events.schedule_changed.connect(lambda _p: self._refresh_current_if({"dashboard", "publishing_calendar"}))

    def switch_page(self, key: str) -> None:
        resolved = "publishing_calendar" if key == "scheduler" else key
        page = self.pages.get(resolved)
        if page is None:
            return
        self._current_page_key = resolved
        self.stack.setCurrentWidget(page)
        self.sidebar.select_page(resolved, emit=False)
        if hasattr(page, "refresh"):
            page.refresh()  # type: ignore[attr-defined]

    def _refresh_current_if(self, keys: set[str]) -> None:
        current = getattr(self, "_current_page_key", "")
        if current in keys:
            page = self.pages[current]
            if hasattr(page, "refresh"):
                page.refresh()  # type: ignore[attr-defined]

    def notify(self, message: str, is_error: bool = False) -> None:
        self._last_notification = (tr(message), is_error)

    def _on_core_disconnected(self, reason: str) -> None:
        self.pages["settings"].set_connection_state(False, "Core Disconnected")  # type: ignore[attr-defined]
        self.notify(tr(reason), is_error=True)

    def _on_core_reconnected(self) -> None:
        self.pages["settings"].set_connection_state(True, "Rust Core Connected")  # type: ignore[attr-defined]
        self.notify(tr("Reconnected to Rust Core Engine."))
        self.switch_page(getattr(self, "_current_page_key", "quick_upload"))

    def _handle_reconnect(self) -> None:
        try:
            self._core.reconnect()
        except Exception as exc:
            self.notify(f"Reconnect failed: {exc}", is_error=True)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._win_taskbar_icon_applied:
            self._win_taskbar_icon_applied = True
            wh = self.windowHandle()
            if wh is not None and not self.windowIcon().isNull():
                wh.setIcon(self.windowIcon())
            apply_windows_taskbar_icon(self)

    def closeEvent(self, event) -> None:  # noqa: N802
        unregister_language_listener(self._on_language_changed)
        self._workers.shutdown()
        self._core.stop()
        super().closeEvent(event)
