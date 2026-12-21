"""Desktop application assembly wiring Rust Core IPC, Workers, and PySide6 UI."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from PySide6.QtCore import QtMsgType, qInstallMessageHandler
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
_PREV_QT_MSG_HANDLER = None


def _qt_message_filter(mode: QtMsgType, context, message: str) -> None:
    if "QWindowsWindow::setDarkBorderToWindow" in message:
        return
    # Windowed PyInstaller executables have sys.stderr=None. Raising from this
    # native callback can make QVideoWidget return NULL during backend logging.
    # Qt callbacks must never propagate Python exceptions into C++ constructors.
    try:
        if _PREV_QT_MSG_HANDLER is not None:
            _PREV_QT_MSG_HANDLER(mode, context, message)
        else:
            level = {
                QtMsgType.QtDebugMsg: logging.DEBUG,
                QtMsgType.QtInfoMsg: logging.INFO,
                QtMsgType.QtWarningMsg: logging.WARNING,
                QtMsgType.QtCriticalMsg: logging.ERROR,
                QtMsgType.QtFatalMsg: logging.CRITICAL,
            }.get(mode, logging.INFO)
            logging.getLogger("qt").log(level, "%s", message)
    except Exception:
        # Also protect against a stale previous handler or a closed log stream.
        pass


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

    global _PREV_QT_MSG_HANDLER
    if _PREV_QT_MSG_HANDLER is None:
        _PREV_QT_MSG_HANDLER = qInstallMessageHandler(_qt_message_filter)

    app = QApplication.instance() or QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("BatchPilot")
    app.setOrganizationName("YTBatchStudio")
    app_icon = load_app_icon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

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


def run_startup_smoke(result_path: Path) -> int:
    """Build the actual UI and probe native preview; exit with a machine-readable result.

    Used by release validation instead of treating a still-open traceback dialog
    as a successful window launch. Set YTBS_DATA_DIR to an isolated test directory.
    """
    import json
    from PySide6.QtCore import QTimer, qVersion
    from ui.components.video_preview_player import VideoPreviewPlayer

    window = None
    report: dict[str, object] = {"status": "FAIL"}
    try:
        app, window, core = create_application(["BatchPilot"])
        window.showMaximized()
        previews = window.findChildren(VideoPreviewPlayer)
        available = [preview._ensure_backend() for preview in previews]
        report.update(
            status="PASS",
            qt_version=qVersion(),
            preview_count=len(previews),
            preview_backends_available=bool(previews) and all(available),
            preview_errors=[preview._backend_error for preview in previews if preview._backend_error],
            core_connected=bool(core.call("PING", {}).get("pong")),
        )
        QTimer.singleShot(750, app.quit)
        app.exec()
    except Exception as exc:
        logger.exception("Startup smoke test failed")
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["status"] = "FAIL"
    finally:
        if window is not None:
            window.close()
        result_path.parent.mkdir(parents=True, exist_ok=True)
        result_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0 if report["status"] == "PASS" else 1


def run(argv: list[str] | None = None) -> int:
    app, window, core = create_application(argv)
    window.showMaximized()
    try:
        return int(app.exec())
    finally:
        window._workers.shutdown()
        core.stop()
