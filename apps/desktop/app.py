"""Desktop application assembly wiring Rust Core IPC, Workers, and PySide6 UI."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from bootstrap import configure_logging, resolve_app_data_dir
from services import CoreClient, EventListener, WorkerManager
from ui.components import load_app_icon, resolve_app_ico_path, resolve_app_icon_path
from ui.i18n import apply_language
from ui.main_window import MainWindow
from ui.styles.theme_manager import apply_theme, load_dark_stylesheet
from ytbs_workers.notifications import (
    APP_DISPLAY_NAME,
    WINDOWS_APP_USER_MODEL_ID,
    ensure_windows_aumid_registered,
)

logger = logging.getLogger(__name__)


def load_stylesheet() -> str:
    return load_dark_stylesheet()


def create_application(
    argv: list[str] | None = None,
    *,
    data_dir: Path | None = None,
    core_binary: Path | None = None,
) -> tuple[QApplication, MainWindow, CoreClient]:
    """Initialize QApplication, start Rust Core IPC, and return the live MainWindow."""
    app_data_dir = resolve_app_data_dir(data_dir)
    configure_logging(app_data_dir)

    if sys.platform.startswith("win"):
        try:
            import ctypes
            from ctypes import wintypes

            set_aumid = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
            set_aumid.argtypes = [wintypes.LPCWSTR]
            set_aumid.restype = ctypes.c_long
            set_aumid(WINDOWS_APP_USER_MODEL_ID)
            ensure_windows_aumid_registered(
                WINDOWS_APP_USER_MODEL_ID,
                APP_DISPLAY_NAME,
                resolve_app_ico_path() or resolve_app_icon_path(),
            )
        except Exception:
            pass

    app = QApplication.instance() or QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("BatchPilot")
    app.setOrganizationName("YTBatchStudio")
    app_icon = load_app_icon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    qss = load_stylesheet()
    if qss:
        app.setStyleSheet(qss)

    events = EventListener()
    core = CoreClient(
        core_binary=core_binary,
        data_dir=app_data_dir,
        on_event=events.handle_ipc_event,
        on_disconnect=events.handle_disconnect,
        on_reconnect=events.handle_reconnect,
    )
    core.start()

    try:
        saved_settings = (core.call("GET_SETTINGS", {}) or {}).get("settings") or {}
        initial_appearance = str(saved_settings.get("ui.appearance") or "dark")
        initial_language = str(saved_settings.get("ui.language") or "en")
    except Exception:
        initial_appearance = "dark"
        initial_language = "en"
    apply_theme(initial_appearance, app)
    apply_language(initial_language, app)

    reports_dir = app_data_dir / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    workers = WorkerManager(core, reports_dir)
    events.raw_event.connect(workers.notification_service.handle_ipc_event)
    workers.start_folder_watcher()

    window = MainWindow(core, events, workers)
    return app, window, core


def run(argv: list[str] | None = None) -> int:
    app, window, core = create_application(argv)
    window.showMaximized()
    try:
        return int(app.exec())
    finally:
        window._workers.shutdown()
        core.stop()
