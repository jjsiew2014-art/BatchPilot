"""Regression coverage for optional Qt multimedia in frozen v1.1.0 startup."""

import logging
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QWidget

import ui.components.video_preview_player as preview_module
from ui.components.video_preview_player import VideoPreviewPlayer


def test_startup_does_not_construct_native_video_backend(qtbot, monkeypatch):
    def unexpected_constructor(*args, **kwargs):
        pytest.fail("Native multimedia must not be initialized during UI startup")

    monkeypatch.setattr(preview_module, "QVideoWidget", unexpected_constructor)
    widget = VideoPreviewPlayer()
    qtbot.addWidget(widget)
    widget.show()
    widget.refresh_theme()
    widget.stop_playback()
    widget.clear()
    widget.toggle_play()
    widget._toggle_mute()
    widget._on_seek_end()
    assert not widget._backend_attempted
    assert widget._player is None
    assert not widget._play_btn.isEnabled()
    assert not widget._ext_btn.isEnabled()


@pytest.mark.parametrize("component", ["QVideoWidget", "QAudioOutput", "QMediaPlayer"])
def test_constructor_system_error_uses_external_player(qtbot, tmp_path, monkeypatch, component):
    calls = []

    def broken_constructor(*args, **kwargs):
        calls.append(component)
        raise SystemError("returned NULL without setting an exception")

    monkeypatch.setattr(preview_module, component, broken_constructor)
    file_path = tmp_path / "video.mp4"
    file_path.write_bytes(b"placeholder")
    widget = VideoPreviewPlayer()
    qtbot.addWidget(widget)
    widget.load_video(str(file_path))
    widget.refresh_theme()
    widget.toggle_play()
    widget.stop_playback()
    widget._toggle_mute()
    widget._on_seek_end()
    assert widget._player is None
    assert widget._audio is None
    assert widget._video_widget is None
    assert widget._viewport_stack.currentIndex() == 0
    assert "External Player" in widget._ph_label.text()
    assert not widget._play_btn.isEnabled()
    assert widget._ext_btn.isEnabled()
    opened = []
    monkeypatch.setattr(preview_module.QDesktopServices, "openUrl", lambda url: opened.append(url) or True)
    widget._open_external()
    assert opened == [QUrl.fromLocalFile(str(file_path))]
    widget.load_video(str(file_path))
    assert calls == [component], "Do not retry a broken backend on every selection"
    widget.clear()
    assert not widget._ext_btn.isEnabled()
    assert widget._current_path == ""


def test_missing_multimedia_import_does_not_break_ui(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(preview_module, "_MULTIMEDIA_IMPORT_ERROR", ImportError("missing multimedia DLL"))
    widget = VideoPreviewPlayer()
    qtbot.addWidget(widget)
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"placeholder")
    widget.load_video(str(clip))
    assert widget._player is None
    assert widget._ext_btn.isEnabled()
    widget.clear()
    widget.refresh_theme()


def test_missing_video_never_initializes_backend(qtbot, tmp_path):
    widget = VideoPreviewPlayer()
    qtbot.addWidget(widget)
    widget.load_video(str(tmp_path / "missing.mp4"))
    assert not widget._backend_attempted
    assert not widget._ext_btn.isEnabled()
    assert "missing" in widget._ph_label.text()


def test_native_backend_available_and_created_only_once(qtbot):
    widget = VideoPreviewPlayer()
    qtbot.addWidget(widget)
    assert widget._ensure_backend(), widget._backend_error
    native_player = widget._player
    assert isinstance(widget._video_widget, QWidget)
    assert widget._ensure_backend()
    assert widget._player is native_player
    widget.refresh_theme()
    widget.clear()
    widget.stop_playback()


def test_deferred_source_after_clear_is_ignored(qtbot, tmp_path):
    widget = VideoPreviewPlayer()
    qtbot.addWidget(widget)
    assert widget._ensure_backend(), widget._backend_error
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"placeholder")
    widget.load_video(str(clip), autoplay=False)
    generation = widget._load_gen
    widget.clear()
    widget._apply_deferred_source(generation, str(clip), False)
    qtbot.wait(20)
    assert widget._player.source().isEmpty()
    assert not widget._pending_autoplay


def test_windowed_qt_message_handler_logs_without_stderr(monkeypatch, caplog):
    import app
    from PySide6.QtCore import QtMsgType

    monkeypatch.setattr(app, "_PREV_QT_MSG_HANDLER", None)
    monkeypatch.setattr(sys, "stderr", None)
    with caplog.at_level(logging.WARNING, logger="qt"):
        app._qt_message_filter(QtMsgType.QtWarningMsg, None, "multimedia smoke warning")
    assert "multimedia smoke warning" in caplog.text


def test_qt_message_handler_does_not_propagate_previous_handler_failure(monkeypatch):
    import app
    from PySide6.QtCore import QtMsgType

    def broken_handler(*args):
        raise RuntimeError("closed stream")

    monkeypatch.setattr(app, "_PREV_QT_MSG_HANDLER", broken_handler)
    app._qt_message_filter(QtMsgType.QtWarningMsg, None, "safe callback")


def test_qvideo_widget_in_fresh_windowed_process():
    # A fresh process is required: Qt only logs backend initialization once.
    root = Path(__file__).resolve().parents[2]
    paths = [str(root / "apps/desktop"), str(root / "workers/python/src")]
    script = f"""
import sys
sys.path[:0] = {paths!r}
from PySide6.QtCore import qInstallMessageHandler
from PySide6.QtWidgets import QApplication
from PySide6.QtMultimediaWidgets import QVideoWidget
import app
application = QApplication([])
qInstallMessageHandler(app._qt_message_filter)
sys.stderr = None
widget = QVideoWidget()
print('WINDOWED_VIDEO_WIDGET_OK')
"""
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert "WINDOWED_VIDEO_WIDGET_OK" in result.stdout


def test_spec_does_not_mix_interpreters():
    root = Path(__file__).resolve().parents[2]
    spec = (root / "packaging/windows/ytbs_desktop.spec").read_text(encoding="utf-8")
    assert "VENV_SITE" not in spec
    assert "pathex=[DESKTOP_DIR, WORKERS_SRC]" in spec
