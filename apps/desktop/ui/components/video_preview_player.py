"""Shared desktop video preview player widget used across Video Library and Quick Upload Inspector."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices

logger = logging.getLogger(__name__)
_MULTIMEDIA_IMPORT_ERROR = None
try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaMetaData, QMediaPlayer
    from PySide6.QtMultimediaWidgets import QVideoWidget
except (ImportError, OSError) as exc:
    # Preview is optional: missing Qt multimedia DLLs must not prevent app startup.
    _MULTIMEDIA_IMPORT_ERROR = exc
    QAudioOutput = QMediaMetaData = QMediaPlayer = QVideoWidget = None
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ui.components.quick_upload_widgets import make_icon
from ui.i18n import tr
from ui.styles.theme_manager import is_light_theme


def format_player_ms(ms: int) -> str:
    """Format milliseconds as MM:SS or H:MM:SS for transport bar display."""
    secs = max(0, int(ms) // 1000)
    mins, rem = divmod(secs, 60)
    hrs, mins = divmod(mins, 60)
    if hrs > 0:
        return f"{hrs}:{mins:02d}:{rem:02d}"
    return f"{mins:02d}:{rem:02d}"


class VideoPreviewPlayer(QFrame):
    """Embedded desktop video preview player with playback transport controls and safe fallback."""

    def __init__(
        self,
        parent=None,
        *,
        max_height_fraction: float = 0.56,
        min_viewport_height: int = 180,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("VideoPlayerFrame")
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._max_height_fraction = max(0.18, float(max_height_fraction))
        self._min_viewport_height = max(120, int(min_viewport_height))
        self._current_path: str = ""
        self._duration_ms: int = 0
        self._seeking: bool = False
        self._muted: bool = False
        self._aspect_ratio: float = 16.0 / 9.0
        self._load_gen: int = 0
        self._pending_autoplay: bool = False
        self._player = None
        self._audio = None
        self._video_widget = None
        self._backend_attempted = False
        self._backend_error: str = ""

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        viewport_row = QHBoxLayout()
        viewport_row.setContentsMargins(0, 0, 0, 0)
        viewport_row.setSpacing(0)
        self._viewport_stack = QStackedWidget()
        self._viewport_stack.setMinimumWidth(0)
        self._viewport_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._ph = QWidget()
        self._ph.setStyleSheet("background-color: #0B0E14; border-top-left-radius: 7px; border-top-right-radius: 7px;")
        ph_lay = QVBoxLayout(self._ph)
        ph_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ph_lay.setSpacing(8)
        self._ph_icon = QLabel()
        self._ph_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._ph_icon.setPixmap(make_icon("video", "#64748B", 28).pixmap(28, 28))
        self._ph_label = QLabel(tr("Select a video to preview"))
        self._ph_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._ph_label.setWordWrap(True)
        self._ph_label.setStyleSheet("font-size: 12px; color: #8B95A5; background: transparent;")
        ph_lay.addWidget(self._ph_icon)
        ph_lay.addWidget(self._ph_label)
        self._viewport_stack.addWidget(self._ph)

        # Create native multimedia objects only when a real file is selected.
        # QVideoWidget can raise SystemError in a frozen app with a broken backend.
        viewport_row.addWidget(self._viewport_stack, 1)
        lay.addLayout(viewport_row)

        bar = QFrame()
        bar.setObjectName("PlayerTransportBar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(8, 6, 8, 6)
        bl.setSpacing(5)

        self._play_btn = QPushButton()
        self._play_btn.setObjectName("IconToolBtn")
        self._play_btn.setToolTip(tr("Play / Pause"))
        self._play_btn.setIcon(make_icon("play", "#E2E8F0", 13))
        self._play_btn.clicked.connect(self.toggle_play)

        self._stop_btn = QPushButton()
        self._stop_btn.setObjectName("IconToolBtn")
        self._stop_btn.setToolTip(tr("Stop"))
        self._stop_btn.setIcon(make_icon("stop", "#CBD5E1", 12))
        self._stop_btn.clicked.connect(self.stop_playback)

        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setObjectName("VideoSeekSlider")
        self._slider.setRange(0, 0)
        self._slider.sliderPressed.connect(self._on_seek_start)
        self._slider.sliderReleased.connect(self._on_seek_end)
        self._slider.sliderMoved.connect(self._on_slider_moved)

        self._time_lbl = QLabel("00:00 / 00:00")
        self._time_lbl.setStyleSheet(
            "font-family: Consolas, 'Cascadia Code', monospace; font-size: 11px; color: #A3B0C2; min-width: 76px;"
        )
        self._time_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self._mute_btn = QPushButton()
        self._mute_btn.setObjectName("IconToolBtn")
        self._mute_btn.setToolTip(tr("Mute / Unmute"))
        self._mute_btn.setIcon(make_icon("volume", "#CBD5E1", 13))
        self._mute_btn.clicked.connect(self._toggle_mute)

        self._ext_btn = QPushButton()
        self._ext_btn.setObjectName("IconToolBtn")
        self._ext_btn.setToolTip(tr("Open in system media player"))
        self._ext_btn.setIcon(make_icon("external", "#CBD5E1", 13))
        self._ext_btn.clicked.connect(self._open_external)

        bl.addWidget(self._play_btn)
        bl.addWidget(self._stop_btn)
        bl.addWidget(self._slider, 1)
        bl.addWidget(self._time_lbl)
        bl.addWidget(self._mute_btn)
        bl.addWidget(self._ext_btn)
        lay.addWidget(bar)

        self._set_controls_enabled(False, external_ok=False)
        self._sync_viewport_geometry()
        self.refresh_theme()

    def _ensure_backend(self) -> bool:
        """Initialize optional native playback once, without taking down the UI."""
        if self._backend_attempted:
            return self._player is not None
        self._backend_attempted = True
        try:
            if _MULTIMEDIA_IMPORT_ERROR is not None:
                raise RuntimeError("Qt multimedia could not be imported") from _MULTIMEDIA_IMPORT_ERROR
            self._video_widget = QVideoWidget(self._viewport_stack)
            self._video_widget.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
            self._video_widget.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
            self._video_widget.setStyleSheet("background-color: #080A0E;")
            self._audio = QAudioOutput(self)
            self._player = QMediaPlayer(self)
            if not self._player.isAvailable():
                raise RuntimeError("No Qt multimedia backend is available")
            self._player.setAudioOutput(self._audio)
            self._player.setVideoOutput(self._video_widget)
            self._player.playbackStateChanged.connect(self._on_state_changed)
            self._player.mediaStatusChanged.connect(self._on_media_status_changed)
            self._player.positionChanged.connect(self._on_position_changed)
            self._player.durationChanged.connect(self._on_duration_changed)
            self._player.metaDataChanged.connect(self._on_metadata_changed)
            self._player.errorOccurred.connect(self._on_error)
            self._viewport_stack.addWidget(self._video_widget)
            return True
        except Exception as exc:
            # Includes PySide6's "returned NULL without setting an exception".
            self._backend_error = str(exc)
            logger.warning("Embedded video preview initialization failed; using external player", exc_info=True)
            if self._player is not None:
                try:
                    self._player.setVideoOutput(None)
                    self._player.setAudioOutput(None)
                except RuntimeError:
                    pass
            for name in ("_player", "_audio", "_video_widget"):
                obj = getattr(self, name)
                setattr(self, name, None)
                if obj is not None:
                    obj.deleteLater()
            self._show_backend_unavailable()
            return False

    def _show_backend_unavailable(self) -> None:
        self._pending_autoplay = False
        self._viewport_stack.setCurrentIndex(0)
        self._ph_label.setText(tr("Preview unavailable — use External Player"))
        has_file = bool(self._current_path and Path(self._current_path).is_file())
        self._set_controls_enabled(False, external_ok=has_file)

    def _set_aspect_ratio(self, width: Any = None, height: Any = None) -> None:
        try:
            w = float(width or 0)
            h = float(height or 0)
            if w > 0 and h > 0:
                new_ratio = max(9.0 / 16.0, min(21.0 / 9.0, w / h))
            else:
                new_ratio = 16.0 / 9.0
        except (TypeError, ValueError):
            new_ratio = 16.0 / 9.0
        if abs(new_ratio - self._aspect_ratio) < 0.02 and self._viewport_stack.height() >= self._min_viewport_height:
            return
        self._aspect_ratio = new_ratio
        self._sync_viewport_geometry()

    def _sync_viewport_geometry(self) -> None:
        avail_w = max(220, self.width() - 2)
        win = self.window()
        win_h = win.height() if (win is not None and win.height() > 240) else 900
        max_h = max(self._min_viewport_height, int(win_h * self._max_height_fraction))
        ideal_h = int(round(avail_w / self._aspect_ratio))
        if ideal_h <= max_h:
            target_w = avail_w
            target_h = max(self._min_viewport_height, ideal_h)
        else:
            target_h = max_h
            target_w = max(200, min(avail_w, int(round(target_h * self._aspect_ratio))))
        # Keep minimumWidth=0 so dragging QSplitter narrower always shrinks the player without clipping
        self._viewport_stack.setMinimumWidth(0)
        self._viewport_stack.setMaximumWidth(target_w)
        if self._viewport_stack.height() != target_h:
            self._viewport_stack.setFixedHeight(target_h)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._sync_viewport_geometry()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_viewport_geometry()

    def _on_metadata_changed(self) -> None:
        try:
            res = self._player.metaData().value(QMediaMetaData.Key.Resolution)
            if res is not None and hasattr(res, "width") and hasattr(res, "height"):
                if res.width() > 0 and res.height() > 0:
                    self._set_aspect_ratio(res.width(), res.height())
        except Exception:
            pass

    def _set_controls_enabled(self, media_ok: bool, *, external_ok: bool = False) -> None:
        self._play_btn.setEnabled(media_ok)
        self._stop_btn.setEnabled(media_ok)
        self._slider.setEnabled(media_ok)
        self._mute_btn.setEnabled(media_ok)
        self._ext_btn.setEnabled(external_ok)

    def load_video(
        self,
        file_path: str,
        *,
        is_missing: bool = False,
        autoplay: bool = True,
        width: Any = None,
        height: Any = None,
    ) -> None:
        self._load_gen += 1
        gen = self._load_gen
        self._pending_autoplay = False
        self.stop_playback()
        self._set_aspect_ratio(width, height)
        self._duration_ms = 0
        self._slider.setRange(0, 0)
        self._slider.setValue(0)
        self._time_lbl.setText("00:00 / 00:00")
        self._current_path = str(file_path or "").strip()

        if is_missing or not self._current_path or not Path(self._current_path).is_file():
            if self._player is not None:
                self._player.setSource(QUrl())
            self._viewport_stack.setCurrentIndex(0)
            self._ph_label.setText(
                tr("Video file missing on disk") if self._current_path else tr("Select a video to preview")
            )
            self._set_controls_enabled(False, external_ok=False)
            return

        if not self._ensure_backend():
            self._show_backend_unavailable()
            return
        self._viewport_stack.setCurrentIndex(1)
        self._set_controls_enabled(True, external_ok=True)
        want_play = bool(autoplay and os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen")
        target_path = self._current_path
        # Defer FFmpeg/WMF source open to next event-loop tick so selection & inspector repaint stay 0ms responsive
        QTimer.singleShot(0, self, lambda g=gen, p=target_path, ap=want_play: self._apply_deferred_source(g, p, ap))

    def _apply_deferred_source(self, gen: int, file_path: str, autoplay: bool) -> None:
        if self._player is None or gen != self._load_gen or file_path != self._current_path:
            return
        self._pending_autoplay = autoplay
        target_url = QUrl.fromLocalFile(file_path)
        if self._player.source() == target_url:
            if autoplay:
                self._pending_autoplay = False
                self._player.play()
            return
        self._player.setSource(target_url)

    def _on_media_status_changed(self, status: QMediaPlayer.MediaStatus) -> None:
        if not self._pending_autoplay:
            return
        if status in (
            QMediaPlayer.MediaStatus.LoadedMedia,
            QMediaPlayer.MediaStatus.BufferedMedia,
        ):
            self._pending_autoplay = False
            self._player.play()
        elif status in (
            QMediaPlayer.MediaStatus.InvalidMedia,
            QMediaPlayer.MediaStatus.NoMedia,
        ):
            self._pending_autoplay = False

    def clear(self) -> None:
        self._load_gen += 1
        self._pending_autoplay = False
        self._current_path = ""
        self._duration_ms = 0
        self._set_aspect_ratio(None, None)
        if self._player is not None:
            if self._player.playbackState() != QMediaPlayer.PlaybackState.StoppedState:
                self._player.stop()
            self._player.setSource(QUrl())
        self._slider.setRange(0, 0)
        self._time_lbl.setText("00:00 / 00:00")
        self._viewport_stack.setCurrentIndex(0)
        self._ph_label.setText(tr("Select a video to preview"))
        self._set_controls_enabled(False, external_ok=False)

    def stop_playback(self) -> None:
        self._pending_autoplay = False
        if self._player is not None and self._player.playbackState() != QMediaPlayer.PlaybackState.StoppedState:
            self._player.stop()
        self._sync_play_icon(False)

    def toggle_play(self) -> None:
        if not self._current_path or self._player is None:
            return
        if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._pending_autoplay = False
            self._player.pause()
        else:
            if self._viewport_stack.currentIndex() != 1:
                self._viewport_stack.setCurrentIndex(1)
            if self._player.mediaStatus() == QMediaPlayer.MediaStatus.LoadingMedia:
                self._pending_autoplay = True
            else:
                self._pending_autoplay = False
                self._player.play()

    def _toggle_mute(self) -> None:
        if self._audio is None:
            return
        self._muted = not self._muted
        self._audio.setMuted(self._muted)
        ic_col = "#334155" if is_light_theme() else "#CBD5E1"
        self._mute_btn.setIcon(make_icon("mute" if self._muted else "volume", ic_col, 13))

    def _open_external(self) -> None:
        if self._current_path and Path(self._current_path).is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._current_path))

    def _sync_play_icon(self, is_playing: bool) -> None:
        ic_col = "#334155" if is_light_theme() else "#E2E8F0"
        self._play_btn.setIcon(make_icon("pause" if is_playing else "play", ic_col, 13))

    def _on_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        self._sync_play_icon(state == QMediaPlayer.PlaybackState.PlayingState)

    def _on_duration_changed(self, duration_ms: int) -> None:
        self._duration_ms = max(0, int(duration_ms))
        self._slider.setRange(0, self._duration_ms)
        self._time_lbl.setText(f"{format_player_ms(self._player.position())} / {format_player_ms(self._duration_ms)}")

    def _on_position_changed(self, pos_ms: int) -> None:
        if not self._seeking:
            self._slider.setValue(int(pos_ms))
        self._time_lbl.setText(f"{format_player_ms(pos_ms)} / {format_player_ms(self._duration_ms)}")

    def _on_seek_start(self) -> None:
        self._seeking = True

    def _on_seek_end(self) -> None:
        self._seeking = False
        if self._player is not None:
            self._player.setPosition(self._slider.value())

    def _on_slider_moved(self, pos_ms: int) -> None:
        self._time_lbl.setText(f"{format_player_ms(pos_ms)} / {format_player_ms(self._duration_ms)}")

    def _on_error(self, _err, err_str: str) -> None:
        has_file = bool(self._current_path and Path(self._current_path).is_file())
        self._viewport_stack.setCurrentIndex(0)
        self._ph_label.setText(
            f"Preview unavailable ({err_str or 'unsupported format'}) — use External Player"
            if has_file
            else tr("Select a video to preview")
        )
        self._set_controls_enabled(False, external_ok=has_file)

    def refresh_theme(self) -> None:
        light = is_light_theme()
        ic_col = "#334155" if light else "#CBD5E1"
        is_playing = self._player is not None and self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        self._sync_play_icon(is_playing)
        self._stop_btn.setIcon(make_icon("stop", ic_col, 12))
        self._mute_btn.setIcon(make_icon("mute" if self._muted else "volume", ic_col, 13))
        self._ext_btn.setIcon(make_icon("external", ic_col, 13))
        self._time_lbl.setStyleSheet(
            f"font-family: Consolas, 'Cascadia Code', monospace; font-size: 11px; "
            f"color: {'#475569' if light else '#A3B0C2'}; min-width: 76px;"
        )
