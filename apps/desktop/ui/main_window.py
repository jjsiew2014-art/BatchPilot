"""Main application window connecting streamlined sidebar navigation, 9 active pages, and live Rust Core events."""

from __future__ import annotations

import os

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QMainWindow,
    QMenu,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from services.auto_upload_scheduler import AutoUploadScheduler
from services.core_client import CoreClient
from services.event_listener import EventListener
from services.worker_manager import WorkerManager
from ytbs_workers.scheduling import detect_system_iana_timezone, format_utc_in_timezone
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
        enable_auto_upload_scheduler: bool | None = None,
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
        upload_queue_page = UploadQueuePage(self._core, self._workers, self.notify)
        calendar_page = PublishingCalendarPage(self._core, self.notify)
        history_page = HistoryPage(self._core, self.notify, workers=self._workers)
        settings_page = SettingsPage(self._core, self.notify, self._handle_reconnect, workers=self._workers)

        dashboard_page.open_page_requested.connect(self.switch_page)
        calendar_page.open_page_requested.connect(self.switch_page)
        upload_queue_page.open_page_requested.connect(self.switch_page)

        self.pages: dict[str, QWidget] = {
            "quick_upload": quick_page,
            "dashboard": dashboard_page,
            "channels": channels_page,
            "descriptions": descriptions_page,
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
        self._force_quit = False
        self._auto_pending_count = 0
        self._auto_running = False
        self._tray_hint_shown = False
        self._tray_icon: QSystemTrayIcon | None = None
        self._tray_status_action = None
        self._auto_upload_scheduler: AutoUploadScheduler | None = None

        is_offscreen = os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen"
        if enable_auto_upload_scheduler is None:
            disabled_sched = (
                os.environ.get("BATCHPILOT_DISABLE_AUTO_UPLOAD_SCHEDULER", "").strip() == "1"
            )
            sched_enabled = not is_offscreen and not disabled_sched
        else:
            sched_enabled = bool(enable_auto_upload_scheduler)

        if sched_enabled:
            self._init_system_tray()
            self._auto_upload_scheduler = AutoUploadScheduler(
                self._core, self._workers, parent=self
            )
            self._auto_upload_scheduler.summary_changed.connect(
                self._on_auto_upload_summary_changed
            )
            self._auto_upload_scheduler.auto_batch_started.connect(
                upload_queue_page.attach_external_batch_run
            )
            self._auto_upload_scheduler.auto_batch_progress.connect(
                upload_queue_page._on_batch_progress
            )
            self._auto_upload_scheduler.auto_batch_finished.connect(
                upload_queue_page._on_batch_finished
            )
            self._auto_upload_scheduler.notification_requested.connect(self.notify)
            self._events.task_changed.connect(
                lambda _n, _p: self._auto_upload_scheduler.refresh_summary()
                if self._auto_upload_scheduler is not None
                else None
            )
            self._auto_upload_scheduler.start()

        register_language_listener(self._on_language_changed)
        try:
            saved_settings = (self._core.call("GET_SETTINGS", {}) or {}).get("settings") or {}
            saved_appearance = str(saved_settings.get("ui.appearance") or get_theme_mode() or "dark")
            saved_language = str(saved_settings.get("ui.language") or get_language() or "en")
        except Exception:
            saved_appearance = get_theme_mode() or "dark"
            saved_language = get_language() or "en"
        # Always call apply_theme so _PageThemeFilter attaches to the newly created pages
        apply_theme(saved_appearance)
        if saved_language != get_language():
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
        self._events.channel_changed.connect(
            lambda _e, _p: (
                self._refresh_current_if({"dashboard", "channels", "descriptions", "publishing_calendar", "upload_queue"}),
                self.pages["quick_upload"].refresh_channels_non_destructive(),  # type: ignore[attr-defined]
            )
        )
        self._events.video_imported.connect(lambda _p: self._refresh_current_if({"dashboard", "publishing_calendar"}))
        self._events.template_updated.connect(lambda _p: self._refresh_current_if({"descriptions"}))
        self._events.description_v2_changed.connect(lambda _e, _p: self._refresh_current_if({"publishing_calendar"}))
        self._events.task_changed.connect(
            lambda n, p: (
                self._refresh_current_if({"dashboard", "channels", "upload_queue", "history"}),
                self.pages["quick_upload"].on_upload_event(n, p),  # type: ignore[attr-defined]
                self.pages["upload_queue"].on_upload_event(n, p),  # type: ignore[attr-defined]
            )
        )
        self._events.upload_v4_changed.connect(
            lambda n, p: (
                self._refresh_current_if({"dashboard", "channels", "upload_queue", "history"}),
                self.pages["quick_upload"].on_upload_event(n, p),  # type: ignore[attr-defined]
                self.pages["upload_queue"].on_upload_event(n, p),  # type: ignore[attr-defined]
            )
        )
        self._events.recovery_changed.connect(lambda _e, _p: self._refresh_current_if({"dashboard", "upload_queue", "history", "settings"}))
        self._events.watch_folder_changed.connect(lambda _e, _p: self._refresh_current_if({"dashboard", "channels", "upload_queue"}))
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
        if hasattr(page, "refresh_on_show"):
            page.refresh_on_show()  # type: ignore[attr-defined]
        elif hasattr(page, "refresh"):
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

    def _init_system_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(self)
        app_icon = load_app_icon()
        if not app_icon.isNull():
            tray.setIcon(app_icon)
        tray.setToolTip("BatchPilot")
        menu = QMenu(self)
        act_open = menu.addAction(tr("Open BatchPilot"))
        act_open.triggered.connect(self._restore_from_tray)
        self._tray_status_action = menu.addAction(tr("No pending Auto-Uploads"))
        self._tray_status_action.setEnabled(False)
        menu.addSeparator()
        act_quit = menu.addAction(tr("Quit BatchPilot"))
        act_quit.triggered.connect(self._quit_from_tray)
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray_icon = tray

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.DoubleClick,
            QSystemTrayIcon.ActivationReason.Trigger,
        ):
            self._restore_from_tray()

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit_from_tray(self) -> None:
        self._force_quit = True
        self.close()

    def _on_auto_upload_summary_changed(
        self, pending_count: int, next_at_utc: str, is_running: bool
    ) -> None:
        self._auto_pending_count = int(pending_count or 0)
        self._auto_running = bool(is_running)
        if self._tray_status_action is not None:
            if is_running:
                status_txt = tr("Auto-Upload running in background…")
            elif pending_count > 0 and next_at_utc:
                try:
                    local_txt = format_utc_in_timezone(
                        next_at_utc, detect_system_iana_timezone()
                    )
                except Exception:
                    local_txt = next_at_utc[:16].replace("T", " ")
                status_txt = tr(f"Next Auto-Upload: {local_txt} ({pending_count} pending)")
            elif pending_count > 0:
                status_txt = tr(f"{pending_count} Auto-Upload task(s) pending")
            else:
                status_txt = tr("No pending Auto-Uploads")
            self._tray_status_action.setText(status_txt)
            if self._tray_icon is not None:
                self._tray_icon.setToolTip(f"BatchPilot — {status_txt}")

    def closeEvent(self, event) -> None:  # noqa: N802
        should_tray = False
        if (
            not self._force_quit
            and self._tray_icon is not None
            and (self._auto_pending_count > 0 or self._auto_running)
        ):
            try:
                settings = self._workers.read_auto_upload_settings()
                should_tray = bool(settings.get("minimize_to_tray_on_close", True))
            except Exception:
                should_tray = False
        if should_tray and self._tray_icon is not None:
            event.ignore()
            self.hide()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                self._tray_icon.showMessage(
                    "BatchPilot",
                    tr(
                        "BatchPilot is still running in the system tray for scheduled Auto-Uploads."
                    ),
                    QSystemTrayIcon.MessageIcon.Information,
                    4000,
                )
            return

        if self._auto_upload_scheduler is not None:
            self._auto_upload_scheduler.stop()
        if self._tray_icon is not None:
            self._tray_icon.hide()
        unregister_language_listener(self._on_language_changed)
        self._workers.shutdown()
        self._core.stop()
        super().closeEvent(event)
