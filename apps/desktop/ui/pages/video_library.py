"""Video Library page styled in V3 dark desktop design with built-in Video Preview and merged Watch Folders."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtMultimedia import QAudioOutput, QMediaMetaData, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services.core_client import CoreClient
from services.worker_manager import WorkerManager
from ui.components import StatusBadge, VideoDropZone
from ui.i18n import tr
from ui.components.quick_upload_widgets import (
    OverrideBadge,
    format_file_size,
    make_divider,
    make_icon,
    make_page_title_icon,
    make_vdivider,
)
from ui.dialogs import CreateTaskDialog


def _fmt_ms(ms: int) -> str:
    secs = max(0, int(ms) // 1000)
    mins, rem = divmod(secs, 60)
    hrs, mins = divmod(mins, 60)
    if hrs > 0:
        return f"{hrs}:{mins:02d}:{rem:02d}"
    return f"{mins:02d}:{rem:02d}"


def _has_sibling_srt(video_file_path: str) -> bool:
    """Return True if the video's folder contains a matching `<stem>.srt` or `<stem>.<lang>.srt` file."""
    raw = str(video_file_path or "").strip()
    if not raw:
        return False
    try:
        vp = Path(raw)
        parent = vp.parent
        if not parent.is_dir():
            return False
        stem_low = vp.stem.lower()
        prefix = f"{stem_low}."
        for entry in parent.iterdir():
            if not entry.is_file() or entry.suffix.lower() != ".srt":
                continue
            cand_stem = entry.stem.lower()
            if cand_stem == stem_low or cand_stem.startswith(prefix):
                return True
    except OSError:
        return False
    return False


class WatchFolderDialog(QDialog):
    def __init__(
        self,
        channels: list[dict[str, Any]],
        folder: dict[str, Any] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._folder = folder
        self.setWindowTitle("Edit Watch Folder" if folder else "Add Watch Folder")
        self.resize(560, 460)

        lay = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)

        self.name_edit = QLineEdit(str((folder or {}).get("name") or ""))
        self.name_edit.setPlaceholderText("e.g. Channel A Auto Import")

        dir_row = QHBoxLayout()
        self.path_edit = QLineEdit(str((folder or {}).get("folder_path") or ""))
        self.path_edit.setPlaceholderText("e.g. D:\\YouTube\\Channel_A")
        browse_btn = QPushButton("Browse…")
        browse_btn.clicked.connect(self._browse)
        dir_row.addWidget(self.path_edit, 1)
        dir_row.addWidget(browse_btn)

        self.ch_combo = QComboBox()
        for ch in channels:
            self.ch_combo.addItem(str(ch.get("name", "")), ch.get("id"))
        if folder and folder.get("channel_id"):
            idx = self.ch_combo.findData(folder["channel_id"])
            if idx >= 0:
                self.ch_combo.setCurrentIndex(idx)

        def _parse_exts(raw: Any, default: str) -> str:
            try:
                if isinstance(raw, str):
                    return ", ".join(json.loads(raw))
                if isinstance(raw, list):
                    return ", ".join(str(x) for x in raw)
            except Exception:
                pass
            return default

        self.video_exts_edit = QLineEdit(
            _parse_exts((folder or {}).get("video_extensions_json"), "mp4, mov, mkv, avi, webm")
        )
        self.thumb_exts_edit = QLineEdit(
            _parse_exts((folder or {}).get("thumbnail_extensions_json"), "jpg, jpeg, png, webp")
        )

        self.stability_spin = QDoubleSpinBox()
        self.stability_spin.setRange(0.2, 60.0)
        self.stability_spin.setSingleStep(0.5)
        self.stability_spin.setValue(float((folder or {}).get("stability_seconds") or 2.0))

        self.policy_combo = QComboBox()
        self.policy_combo.addItem(
            "WATCH -> IMPORT -> REVIEW (Default — Require manual review)", "watch_import_review"
        )
        self.policy_combo.addItem(
            "WATCH -> IMPORT -> AUTO QUEUE (Only when approved description exists)", "auto_queue"
        )
        pidx = self.policy_combo.findData((folder or {}).get("automation_policy") or "watch_import_review")
        if pidx >= 0:
            self.policy_combo.setCurrentIndex(pidx)

        self.vis_combo = QComboBox()
        self.vis_combo.addItems(["private", "unlisted", "public", "scheduled"])
        self.vis_combo.setCurrentText(str((folder or {}).get("default_visibility") or "private"))

        self.recursive_cb = QCheckBox("Watch subdirectories recursively")
        self.recursive_cb.setChecked(bool((folder or {}).get("recursive", False)))
        self.txt_cb = QCheckBox("Automatically match same-basename .txt descriptions")
        self.txt_cb.setChecked(bool((folder or {}).get("auto_match_txt", True)))
        self.thumb_cb = QCheckBox("Automatically match same-basename thumbnails (JPG/PNG/WEBP)")
        self.thumb_cb.setChecked(bool((folder or {}).get("auto_match_thumbnail", True)))
        self.enabled_cb = QCheckBox("Enabled")
        self.enabled_cb.setChecked(bool((folder or {}).get("is_enabled", True)))

        form.addRow("Name:", self.name_edit)
        form.addRow("Directory Path:", dir_row)
        form.addRow("Assigned Channel:", self.ch_combo)
        form.addRow("Video Extensions:", self.video_exts_edit)
        form.addRow("Thumbnail Extensions:", self.thumb_exts_edit)
        form.addRow("Copy Stability Wait (s):", self.stability_spin)
        form.addRow("Automation Policy:", self.policy_combo)
        form.addRow("Default Visibility:", self.vis_combo)
        form.addRow("", self.recursive_cb)
        form.addRow("", self.txt_cb)
        form.addRow("", self.thumb_cb)
        form.addRow("", self.enabled_cb)
        lay.addLayout(form, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _browse(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Select Watch Directory")
        if chosen:
            self.path_edit.setText(chosen)
            if not self.name_edit.text().strip():
                self.name_edit.setText(chosen.replace("\\", "/").rstrip("/").split("/")[-1] or "Watch Folder")

    def payload(self) -> dict[str, Any]:
        v_exts = [e.strip().lstrip(".").lower() for e in self.video_exts_edit.text().split(",") if e.strip()]
        t_exts = [e.strip().lstrip(".").lower() for e in self.thumb_exts_edit.text().split(",") if e.strip()]
        pl: dict[str, Any] = {
            "name": self.name_edit.text().strip(),
            "folder_path": self.path_edit.text().strip(),
            "channel_id": self.ch_combo.currentData(),
            "is_enabled": self.enabled_cb.isChecked(),
            "recursive": self.recursive_cb.isChecked(),
            "video_extensions": v_exts or ["mp4", "mov", "mkv", "avi", "webm"],
            "thumbnail_extensions": t_exts or ["jpg", "jpeg", "png", "webp"],
            "auto_match_txt": self.txt_cb.isChecked(),
            "auto_match_thumbnail": self.thumb_cb.isChecked(),
            "stability_seconds": self.stability_spin.value(),
            "automation_policy": self.policy_combo.currentData(),
            "default_visibility": self.vis_combo.currentText(),
        }
        if self._folder:
            pl["id"] = self._folder["id"]
        return pl


class _VideoPreviewPlayer(QFrame):
    """Embedded desktop video preview player with playback transport controls and safe fallback."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("VideoPlayerFrame")
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._current_path: str = ""
        self._duration_ms: int = 0
        self._seeking: bool = False
        self._muted: bool = False
        self._aspect_ratio: float = 16.0 / 9.0

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        viewport_row = QHBoxLayout()
        viewport_row.setContentsMargins(0, 0, 0, 0)
        viewport_row.setSpacing(0)
        self._viewport_stack = QStackedWidget()
        self._viewport_stack.setMinimumWidth(0)
        self._viewport_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        ph = QWidget()
        ph.setStyleSheet("background-color: #0B0E14; border-top-left-radius: 7px; border-top-right-radius: 7px;")
        ph_lay = QVBoxLayout(ph)
        ph_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ph_lay.setSpacing(8)
        self._ph_icon = QLabel()
        self._ph_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._ph_icon.setPixmap(make_icon("video", "#64748B", 28).pixmap(28, 28))
        self._ph_label = QLabel("Select a video to preview")
        self._ph_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._ph_label.setWordWrap(True)
        self._ph_label.setStyleSheet("font-size: 12px; color: #8B95A5; background: transparent;")
        ph_lay.addWidget(self._ph_icon)
        ph_lay.addWidget(self._ph_label)
        self._viewport_stack.addWidget(ph)

        self._video_widget = QVideoWidget()
        self._video_widget.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
        self._video_widget.setStyleSheet("background-color: #080A0E;")
        self._viewport_stack.addWidget(self._video_widget)
        viewport_row.addWidget(self._viewport_stack, 1)
        lay.addLayout(viewport_row)

        bar = QFrame()
        bar.setObjectName("PlayerTransportBar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(10, 7, 10, 7)
        bl.setSpacing(6)

        self._play_btn = QPushButton()
        self._play_btn.setObjectName("IconToolBtn")
        self._play_btn.setToolTip("Play / Pause")
        self._play_btn.setIcon(make_icon("play", "#E2E8F0", 13))
        self._play_btn.clicked.connect(self.toggle_play)

        self._stop_btn = QPushButton()
        self._stop_btn.setObjectName("IconToolBtn")
        self._stop_btn.setToolTip("Stop")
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
            "font-family: Consolas, 'Cascadia Code', monospace; font-size: 11px; color: #A3B0C2; min-width: 78px;"
        )
        self._time_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self._mute_btn = QPushButton()
        self._mute_btn.setObjectName("IconToolBtn")
        self._mute_btn.setToolTip("Mute / Unmute")
        self._mute_btn.setIcon(make_icon("volume", "#CBD5E1", 13))
        self._mute_btn.clicked.connect(self._toggle_mute)

        self._ext_btn = QPushButton()
        self._ext_btn.setObjectName("IconToolBtn")
        self._ext_btn.setToolTip("Open in system media player")
        self._ext_btn.setIcon(make_icon("external", "#CBD5E1", 13))
        self._ext_btn.clicked.connect(self._open_external)

        bl.addWidget(self._play_btn)
        bl.addWidget(self._stop_btn)
        bl.addWidget(self._slider, 1)
        bl.addWidget(self._time_lbl)
        bl.addWidget(self._mute_btn)
        bl.addWidget(self._ext_btn)
        lay.addWidget(bar)

        self._player = QMediaPlayer(self)
        self._audio = QAudioOutput(self)
        self._player.setAudioOutput(self._audio)
        self._player.setVideoOutput(self._video_widget)
        self._player.playbackStateChanged.connect(self._on_state_changed)
        self._player.positionChanged.connect(self._on_position_changed)
        self._player.durationChanged.connect(self._on_duration_changed)
        self._player.metaDataChanged.connect(self._on_metadata_changed)
        self._player.errorOccurred.connect(self._on_error)

        self._set_controls_enabled(False, external_ok=False)
        self._sync_viewport_geometry()

    def _set_aspect_ratio(self, width: Any = None, height: Any = None) -> None:
        try:
            w = float(width or 0)
            h = float(height or 0)
            if w > 0 and h > 0:
                self._aspect_ratio = max(9.0 / 16.0, min(21.0 / 9.0, w / h))
            else:
                self._aspect_ratio = 16.0 / 9.0
        except (TypeError, ValueError):
            self._aspect_ratio = 16.0 / 9.0
        self._sync_viewport_geometry()

    def _sync_viewport_geometry(self) -> None:
        avail_w = max(220, self.width() - 2)
        win = self.window()
        win_h = win.height() if (win is not None and win.height() > 240) else 900
        max_h = max(240, int(win_h * 0.56))
        ideal_h = int(round(avail_w / self._aspect_ratio))
        if ideal_h <= max_h:
            target_w = avail_w
            target_h = max(180, ideal_h)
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
        self.stop_playback()
        self._set_aspect_ratio(width, height)
        self._duration_ms = 0
        self._slider.setRange(0, 0)
        self._slider.setValue(0)
        self._time_lbl.setText("00:00 / 00:00")
        self._current_path = str(file_path or "").strip()

        if is_missing or not self._current_path or not Path(self._current_path).is_file():
            self._player.setSource(QUrl())
            self._viewport_stack.setCurrentIndex(0)
            self._ph_label.setText(
                "Video file missing on disk" if self._current_path else "Select a video to preview"
            )
            self._set_controls_enabled(False, external_ok=False)
            return

        self._viewport_stack.setCurrentIndex(1)
        self._set_controls_enabled(True, external_ok=True)
        self._player.setSource(QUrl.fromLocalFile(self._current_path))
        if autoplay and os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen":
            self._player.play()

    def clear(self) -> None:
        self._current_path = ""
        self._duration_ms = 0
        self._set_aspect_ratio(None, None)
        self._player.stop()
        self._player.setSource(QUrl())
        self._slider.setRange(0, 0)
        self._time_lbl.setText("00:00 / 00:00")
        self._viewport_stack.setCurrentIndex(0)
        self._ph_label.setText("Select a video to preview")
        self._set_controls_enabled(False, external_ok=False)

    def stop_playback(self) -> None:
        if self._player.playbackState() != QMediaPlayer.PlaybackState.StoppedState:
            self._player.stop()
        self._play_btn.setIcon(make_icon("play", "#E2E8F0", 13))

    def toggle_play(self) -> None:
        if not self._current_path:
            return
        if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._player.pause()
        else:
            if self._viewport_stack.currentIndex() != 1:
                self._viewport_stack.setCurrentIndex(1)
            self._player.play()

    def _toggle_mute(self) -> None:
        self._muted = not self._muted
        self._audio.setMuted(self._muted)
        self._mute_btn.setIcon(make_icon("mute" if self._muted else "volume", "#CBD5E1", 13))

    def _open_external(self) -> None:
        if self._current_path and Path(self._current_path).is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._current_path))

    def _on_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        is_playing = state == QMediaPlayer.PlaybackState.PlayingState
        self._play_btn.setIcon(make_icon("pause" if is_playing else "play", "#E2E8F0", 13))

    def _on_duration_changed(self, duration_ms: int) -> None:
        self._duration_ms = max(0, int(duration_ms))
        self._slider.setRange(0, self._duration_ms)
        self._time_lbl.setText(f"{_fmt_ms(self._player.position())} / {_fmt_ms(self._duration_ms)}")

    def _on_position_changed(self, pos_ms: int) -> None:
        if not self._seeking:
            self._slider.setValue(int(pos_ms))
        self._time_lbl.setText(f"{_fmt_ms(pos_ms)} / {_fmt_ms(self._duration_ms)}")

    def _on_seek_start(self) -> None:
        self._seeking = True

    def _on_seek_end(self) -> None:
        self._seeking = False
        self._player.setPosition(self._slider.value())

    def _on_slider_moved(self, pos_ms: int) -> None:
        self._time_lbl.setText(f"{_fmt_ms(pos_ms)} / {_fmt_ms(self._duration_ms)}")

    def _on_error(self, _err, err_str: str) -> None:
        has_file = bool(self._current_path and Path(self._current_path).is_file())
        self._viewport_stack.setCurrentIndex(0)
        self._ph_label.setText(
            f"Preview unavailable ({err_str or 'unsupported format'}) — use External Player"
            if has_file
            else "Select a video to preview"
        )
        self._set_controls_enabled(False, external_ok=has_file)


class VideoLibraryPage(QWidget):
    def __init__(
        self,
        core: CoreClient,
        notify_fn,
        workers: WorkerManager | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("VideoLibraryPage")
        self._core = core
        self._notify = notify_fn
        self._workers = workers
        self._videos: list[dict[str, Any]] = []
        self._folders: list[dict[str, Any]] = []
        self._channels: list[dict[str, Any]] = []
        self._selected_video_id: str | None = None
        self._suppress_autoplay_once: bool = False
        self._view_mode: str = "library"

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ------------------------------------------------------------------
        # 1. Unified V3 Header Bar + Mode Switcher
        # ------------------------------------------------------------------
        header_bar = QFrame()
        header_bar.setObjectName("VLHeaderBar")
        header = QHBoxLayout(header_bar)
        header.setContentsMargins(20, 14, 20, 12)
        header.setSpacing(12)

        title_box = QVBoxLayout()
        title_box.setSpacing(3)
        title_row = QHBoxLayout()
        title_row.setSpacing(10)

        title = QLabel("Video Library")
        title.setObjectName("PageTitle")
        self._count_badge = QLabel("0 videos")
        self._count_badge.setObjectName("ChipBadge")

        seg_host = QFrame()
        seg_host.setObjectName("VLViewSegmentHost")
        seg_lay = QHBoxLayout(seg_host)
        seg_lay.setContentsMargins(3, 3, 3, 3)
        seg_lay.setSpacing(3)
        self._seg_btns: dict[str, QPushButton] = {}
        for mode_key, mode_lbl in (("library", "Library Assets"), ("watch_folders", "Watch Folders")):
            sbtn = QPushButton(mode_lbl)
            sbtn.setObjectName("ViewSegBtn")
            sbtn.setProperty("active", mode_key == "library")
            sbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            sbtn.clicked.connect(lambda _c=False, m=mode_key: self.set_view_mode(m))
            seg_lay.addWidget(sbtn)
            self._seg_btns[mode_key] = sbtn

        title_row.addWidget(make_page_title_icon("nav_library"), 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(title)
        title_row.addWidget(self._count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(seg_host, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)

        sub = QLabel(
            "Batch import, built-in video preview, SHA-256 verification, TXT caption matching, and automated Watch Folders"
        )
        sub.setObjectName("PageSubtitle")
        title_box.addLayout(title_row)
        title_box.addWidget(sub)
        header.addLayout(title_box, 1)

        hdr_actions = QHBoxLayout()
        hdr_actions.setSpacing(8)

        match_btn = QPushButton("Match Captions")
        match_btn.setObjectName("SecondaryButton")
        match_btn.setIcon(make_icon("subtitles", "#CBD5E1", 14))
        match_btn.clicked.connect(self._match_captions)

        verify_btn = QPushButton("Verify Files")
        verify_btn.setObjectName("SecondaryButton")
        verify_btn.setIcon(make_icon("check_all", "#CBD5E1", 14))
        verify_btn.clicked.connect(self._verify_files)

        import_folder_btn = QPushButton("Import Folder")
        import_folder_btn.setObjectName("SecondaryButton")
        import_folder_btn.setIcon(make_icon("folder", "#CBD5E1", 14))
        import_folder_btn.clicked.connect(self._browse_folder)

        import_files_btn = QPushButton("Import Videos")
        import_files_btn.setObjectName("PrimaryButton")
        import_files_btn.setIcon(make_icon("plus", "#FFFFFF", 14))
        import_files_btn.clicked.connect(self._browse_videos)

        hdr_actions.addWidget(match_btn)
        hdr_actions.addWidget(verify_btn)
        hdr_actions.addWidget(import_folder_btn)
        hdr_actions.addWidget(make_vdivider())
        hdr_actions.addWidget(import_files_btn)
        header.addLayout(hdr_actions)
        root.addWidget(header_bar)

        # ------------------------------------------------------------------
        # 2. Mode Stack (Page 0: Library Assets, Page 1: Watch Folders)
        # ------------------------------------------------------------------
        self._mode_stack = QStackedWidget()
        root.addWidget(self._mode_stack, 1)

        self._build_library_mode()
        self._build_watch_folders_mode()
        self.set_view_mode("library")

    def _build_library_mode(self) -> None:
        page = QWidget()
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(0)

        filter_bar = QFrame()
        filter_bar.setObjectName("VLFilterBar")
        f_lay = QHBoxLayout(filter_bar)
        f_lay.setContentsMargins(20, 10, 20, 10)
        f_lay.setSpacing(8)

        self._search = QLineEdit()
        self._search.setPlaceholderText("Search filename, path, or SHA-256...")
        self._search.setClearButtonEnabled(True)
        self._search.setMaximumWidth(320)
        self._search.returnPressed.connect(self.refresh)
        self._search.textChanged.connect(lambda _t: self.refresh())

        self._cap_filter = QComboBox()
        for label, val in [
            ("All Caption Statuses", "all"),
            ("Matched", "matched"),
            ("Manually Assigned", "manually_assigned"),
            ("Missing Caption", "missing_caption"),
            ("Empty Caption", "empty_caption"),
            ("Invalid Caption", "invalid_caption"),
        ]:
            self._cap_filter.addItem(label, val)
        self._cap_filter.setMinimumWidth(165)
        self._cap_filter.currentIndexChanged.connect(lambda _i: self.refresh())

        self._clear_filters_btn = QPushButton("Clear")
        self._clear_filters_btn.setObjectName("GhostButton")
        self._clear_filters_btn.setVisible(False)
        self._clear_filters_btn.clicked.connect(self._reset_filters)

        self._sum_matched_badge = OverrideBadge("0 Matched", "inherited")
        self._sum_missing_cap_badge = OverrideBadge("0 No Caption", "inherited")
        self._sum_missing_file_badge = OverrideBadge("0 Missing Files", "inherited")

        refresh_btn = QPushButton()
        refresh_btn.setObjectName("IconToolBtn")
        refresh_btn.setToolTip("Refresh Video Library")
        refresh_btn.setIcon(make_icon("refresh", "#CBD5E1", 14))
        refresh_btn.clicked.connect(self.refresh)

        f_lay.addWidget(self._search, 2)
        f_lay.addWidget(self._cap_filter)
        f_lay.addWidget(self._clear_filters_btn)
        f_lay.addStretch(1)
        f_lay.addWidget(self._sum_matched_badge)
        f_lay.addWidget(self._sum_missing_cap_badge)
        f_lay.addWidget(self._sum_missing_file_badge)
        f_lay.addWidget(refresh_btn)
        pl.addWidget(filter_bar)

        body = QVBoxLayout()
        body.setContentsMargins(16, 12, 16, 14)
        body.setSpacing(0)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("VLMainSplitter")
        splitter.setChildrenCollapsible(False)

        left_card = QFrame()
        left_card.setObjectName("VLCard")
        left_card.setMinimumWidth(420)
        ll = QVBoxLayout(left_card)
        ll.setContentsMargins(14, 12, 14, 12)
        ll.setSpacing(8)

        self._drop_zone = VideoDropZone()
        self._drop_zone.setMinimumHeight(56)
        self._drop_zone.setMaximumHeight(64)
        self._drop_zone.files_dropped.connect(self._import_files)
        self._drop_zone.folder_dropped.connect(self._import_folder)
        ll.addWidget(self._drop_zone)

        self._progress = QProgressBar()
        self._progress.setObjectName("VLProgressBar")
        self._progress.setVisible(False)
        ll.addWidget(self._progress)

        tbl_hdr = QHBoxLayout()
        tbl_hdr.setSpacing(8)
        tbl_title = QLabel("Library Assets")
        tbl_title.setObjectName("SectionTitle")
        self._table_count_badge = QLabel("0")
        self._table_count_badge.setObjectName("ChipBadge")
        self._sel_hint_lbl = QLabel("Click a video to preview · Multi-select supported")
        self._sel_hint_lbl.setObjectName("MetaText")
        tbl_hdr.addWidget(tbl_title)
        tbl_hdr.addWidget(self._table_count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        tbl_hdr.addStretch(1)
        tbl_hdr.addWidget(self._sel_hint_lbl)
        ll.addLayout(tbl_hdr)

        self._table = QTableWidget(0, 7)
        self._table.setObjectName("VLTable")
        self._table.setHorizontalHeaderLabels(
            ["Filename", "Size", "Metadata", "Caption", "Description", "SHA-256 (short)", "File State"]
        )
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(42)

        hh = self._table.horizontalHeader()
        hh.setStretchLastSection(False)
        hh.setMinimumSectionSize(72)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        col_widths = {1: 84, 2: 148, 3: 174, 4: 112, 5: 114, 6: 78}
        for col, width in col_widths.items():
            hh.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            self._table.setColumnWidth(col, width)

        self._table.itemSelectionChanged.connect(self._update_preview_pane)
        ll.addWidget(self._table, 1)

        ll.addWidget(make_divider())

        left_footer = QHBoxLayout()
        left_footer.setSpacing(8)
        self._assign_cap_btn = QPushButton("Assign TXT Caption")
        self._assign_cap_btn.setObjectName("SecondaryButton")
        self._assign_cap_btn.setIcon(make_icon("subtitles", "#CBD5E1", 13))
        self._assign_cap_btn.clicked.connect(self._assign_caption_selected)

        self._queue_btn = QPushButton("Queue Simulated Upload")
        self._queue_btn.setObjectName("AccentButton")
        self._queue_btn.setIcon(make_icon("queue", "#A5AAFF", 13))
        self._queue_btn.clicked.connect(self._queue_selected)

        self._del_btn = QPushButton("Remove Selected")
        self._del_btn.setObjectName("DangerButton")
        self._del_btn.setIcon(make_icon("trash", "#F16D75", 13))
        self._del_btn.clicked.connect(self._delete_selected)

        left_footer.addWidget(self._assign_cap_btn)
        left_footer.addWidget(self._queue_btn)
        left_footer.addStretch(1)
        left_footer.addWidget(self._del_btn)
        ll.addLayout(left_footer)
        splitter.addWidget(left_card)

        right_card = QFrame()
        right_card.setObjectName("VLCard")
        right_card.setMinimumWidth(380)
        right_outer = QVBoxLayout(right_card)
        right_outer.setContentsMargins(0, 0, 0, 0)
        right_outer.setSpacing(0)

        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setFrameShape(QFrame.Shape.NoFrame)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        right_host = QWidget()
        right_host.setObjectName("VLScrollHost")
        rl = QVBoxLayout(right_host)
        rl.setContentsMargins(14, 12, 14, 12)
        rl.setSpacing(10)

        insp_hdr = QHBoxLayout()
        insp_hdr.setSpacing(8)
        self._insp_title_lbl = QLabel("Video Preview")
        self._insp_title_lbl.setObjectName("SectionTitle")
        self._insp_title_lbl.setWordWrap(True)
        self._insp_title_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._insp_state_badge = OverrideBadge("No Selection", "inherited")
        insp_hdr.addWidget(self._insp_title_lbl, 1)
        insp_hdr.addWidget(self._insp_state_badge, 0, Qt.AlignmentFlag.AlignTop)
        rl.addLayout(insp_hdr)

        self._player_widget = _VideoPreviewPlayer()
        rl.addWidget(self._player_widget)

        meta_box = QFrame()
        meta_box.setObjectName("SubtleGroup")
        mbl = QVBoxLayout(meta_box)
        mbl.setContentsMargins(12, 10, 12, 10)
        mbl.setSpacing(4)
        self._meta_label = QLabel("Select a video to inspect details and caption text.")
        self._meta_label.setWordWrap(True)
        self._meta_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._meta_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._meta_label.setStyleSheet("font-size: 12px; color: #CBD5E1; line-height: 1.4;")
        mbl.addWidget(self._meta_label)
        rl.addWidget(meta_box)

        cap_hdr = QHBoxLayout()
        cap_hdr.setSpacing(6)
        cap_lbl = QLabel("Caption Preview")
        cap_lbl.setObjectName("FieldLabel")
        self._cap_file_badge = QLabel("None")
        self._cap_file_badge.setObjectName("ChipBadge")
        cap_hdr.addWidget(cap_lbl)
        cap_hdr.addStretch(1)
        cap_hdr.addWidget(self._cap_file_badge)
        rl.addLayout(cap_hdr)

        self._caption_preview = QPlainTextEdit()
        self._caption_preview.setObjectName("VLCaptionPreview")
        self._caption_preview.setReadOnly(True)
        self._caption_preview.setMinimumHeight(120)
        self._caption_preview.setPlaceholderText("Matched TXT caption content appears here.")
        rl.addWidget(self._caption_preview, 1)

        right_scroll.setWidget(right_host)
        right_outer.addWidget(right_scroll, 1)
        splitter.addWidget(right_card)

        splitter.setStretchFactor(0, 11)
        splitter.setStretchFactor(1, 9)
        splitter.setSizes([760, 620])
        body.addWidget(splitter, 1)
        pl.addLayout(body, 1)
        self._mode_stack.addWidget(page)
        self._set_selection_actions(False)

    def _build_watch_folders_mode(self) -> None:
        page = QWidget()
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(0)

        # Watch Folders toolbar strip
        wf_bar = QFrame()
        wf_bar.setObjectName("VLFilterBar")
        wbl = QHBoxLayout(wf_bar)
        wbl.setContentsMargins(20, 10, 20, 10)
        wbl.setSpacing(8)

        add_wf_btn = QPushButton("Add Watch Folder")
        add_wf_btn.setObjectName("PrimaryButton")
        add_wf_btn.setIcon(make_icon("plus", "#FFFFFF", 13))
        add_wf_btn.clicked.connect(self._add_watch_folder)

        scan_all_btn = QPushButton("Scan Now")
        scan_all_btn.setObjectName("SecondaryButton")
        scan_all_btn.setIcon(make_icon("scan", "#CBD5E1", 13))
        scan_all_btn.clicked.connect(lambda: self._scan_watch_folder(None))

        edit_wf_btn = QPushButton("Edit")
        edit_wf_btn.setObjectName("SecondaryButton")
        edit_wf_btn.clicked.connect(self._edit_watch_folder)

        pause_wf_btn = QPushButton("Pause")
        pause_wf_btn.setObjectName("SecondaryButton")
        pause_wf_btn.clicked.connect(lambda: self._set_watch_paused(True))

        resume_wf_btn = QPushButton("Resume")
        resume_wf_btn.setObjectName("SecondaryButton")
        resume_wf_btn.clicked.connect(lambda: self._set_watch_paused(False))

        toggle_wf_btn = QPushButton("Enable / Disable")
        toggle_wf_btn.setObjectName("SecondaryButton")
        toggle_wf_btn.clicked.connect(self._toggle_watch_enabled)

        pause_all_btn = QPushButton("Pause All")
        pause_all_btn.setObjectName("GhostButton")
        pause_all_btn.clicked.connect(lambda: self._pause_all_watchers(True))

        resume_all_btn = QPushButton("Resume All")
        resume_all_btn.setObjectName("GhostButton")
        resume_all_btn.clicked.connect(lambda: self._pause_all_watchers(False))

        rem_wf_btn = QPushButton("Remove")
        rem_wf_btn.setObjectName("DangerButton")
        rem_wf_btn.setIcon(make_icon("trash", "#F16D75", 13))
        rem_wf_btn.clicked.connect(self._remove_watch_folder)

        for b in (
            add_wf_btn,
            scan_all_btn,
            edit_wf_btn,
            pause_wf_btn,
            resume_wf_btn,
            toggle_wf_btn,
            pause_all_btn,
            resume_all_btn,
        ):
            wbl.addWidget(b)
        wbl.addStretch(1)
        wbl.addWidget(rem_wf_btn)
        pl.addWidget(wf_bar)

        body = QVBoxLayout()
        body.setContentsMargins(16, 12, 16, 14)
        body.setSpacing(12)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setObjectName("VLMainSplitter")
        splitter.setChildrenCollapsible(False)

        # Top Card: Watch Directories Table
        wf_card = QFrame()
        wf_card.setObjectName("VLCard")
        wl = QVBoxLayout(wf_card)
        wl.setContentsMargins(14, 12, 14, 12)
        wl.setSpacing(8)

        wf_hdr = QHBoxLayout()
        wf_hdr.setSpacing(8)
        wf_title = QLabel("Watched Directories")
        wf_title.setObjectName("SectionTitle")
        self._wf_count_badge = QLabel("0")
        self._wf_count_badge.setObjectName("ChipBadge")
        wf_note = QLabel(
            "Default Policy: WATCH → IMPORT → REVIEW · Monitoring runs while BatchPilot is open"
        )
        wf_note.setObjectName("MetaText")
        wf_hdr.addWidget(wf_title)
        wf_hdr.addWidget(self._wf_count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        wf_hdr.addStretch(1)
        wf_hdr.addWidget(wf_note)
        wl.addLayout(wf_hdr)

        self._watch_table = QTableWidget(0, 8)
        self._watch_table.setObjectName("VLTable")
        self._watch_table.setHorizontalHeaderLabels(
            ["Name", "Folder Path", "Channel", "Status", "Policy", "TXT / Thumb", "Wait (s)", "Last Scan / Error"]
        )
        self._watch_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._watch_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._watch_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._watch_table.setAlternatingRowColors(True)
        self._watch_table.setShowGrid(False)
        self._watch_table.verticalHeader().setVisible(False)
        self._watch_table.verticalHeader().setDefaultSectionSize(40)
        wh = self._watch_table.horizontalHeader()
        wh.setStretchLastSection(False)
        wh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        wh.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        wf_widths = {0: 145, 2: 145, 3: 108, 4: 140, 5: 108, 6: 74}
        for col, w in wf_widths.items():
            wh.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            self._watch_table.setColumnWidth(col, w)
        wl.addWidget(self._watch_table, 1)
        splitter.addWidget(wf_card)

        # Bottom Card: Watched Events Feed
        ev_card = QFrame()
        ev_card.setObjectName("VLCard")
        el = QVBoxLayout(ev_card)
        el.setContentsMargins(14, 12, 14, 12)
        el.setSpacing(8)

        ev_hdr = QHBoxLayout()
        ev_title = QLabel("Watched File Detection & Import Events")
        ev_title.setObjectName("SectionTitle")
        self._wf_events_badge = QLabel("0")
        self._wf_events_badge.setObjectName("ChipBadge")
        ev_hdr.addWidget(ev_title)
        ev_hdr.addWidget(self._wf_events_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        ev_hdr.addStretch(1)
        el.addLayout(ev_hdr)

        self._watch_events_table = QTableWidget(0, 6)
        self._watch_events_table.setObjectName("VLTable")
        self._watch_events_table.setHorizontalHeaderLabels(
            ["Timestamp (UTC)", "Filename", "Event", "Status", "SHA-256", "Message"]
        )
        self._watch_events_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._watch_events_table.setAlternatingRowColors(True)
        self._watch_events_table.setShowGrid(False)
        self._watch_events_table.verticalHeader().setVisible(False)
        self._watch_events_table.verticalHeader().setDefaultSectionSize(38)
        eh = self._watch_events_table.horizontalHeader()
        eh.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        for col, w in {0: 150, 1: 200, 2: 120, 3: 100, 4: 130}.items():
            eh.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            self._watch_events_table.setColumnWidth(col, w)
        el.addWidget(self._watch_events_table, 1)
        splitter.addWidget(ev_card)
        splitter.setSizes([320, 260])

        body.addWidget(splitter, 1)
        pl.addLayout(body, 1)
        self._mode_stack.addWidget(page)

    def set_view_mode(self, mode: str) -> None:
        self._view_mode = mode if mode in ("library", "watch_folders") else "library"
        for k, btn in self._seg_btns.items():
            btn.setProperty("active", k == self._view_mode)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._mode_stack.setCurrentIndex(0 if self._view_mode == "library" else 1)
        if self._view_mode == "watch_folders":
            self._player_widget.stop_playback()

    @staticmethod
    def _wrap_badge(text: str, status_key: str) -> QWidget:
        host = QWidget()
        lay = QHBoxLayout(host)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(StatusBadge(text, status_key))
        return host

    def _set_selection_actions(self, has_sel: bool) -> None:
        self._assign_cap_btn.setEnabled(has_sel)
        self._queue_btn.setEnabled(has_sel)
        self._del_btn.setEnabled(has_sel)

    def hideEvent(self, event) -> None:  # noqa: N802
        self._player_widget.stop_playback()
        super().hideEvent(event)

    def refresh(self) -> None:
        q = self._search.text().strip()
        cap_val = self._cap_filter.currentData() or "all"
        self._clear_filters_btn.setVisible(bool(q) or cap_val != "all")
        self._core.call_async(
            "LIST_VIDEOS",
            {
                "search": q,
                "caption_status": cap_val,
            },
            on_success=self._render_videos,
            on_error=lambda err: self._notify(f"Failed loading videos: {err}", True),
        )
        self._core.call_async("LIST_CHANNELS", {}, on_success=self._on_watch_channels)
        self._core.call_async(
            "LIST_WATCH_FOLDERS",
            {},
            on_success=self._render_watch_folders,
        )
        self._core.call_async(
            "LIST_WATCH_EVENTS",
            {"limit": 100},
            on_success=self._render_watch_events,
        )

    def _reset_filters(self) -> None:
        self._search.blockSignals(True)
        self._search.clear()
        self._search.blockSignals(False)
        self._cap_filter.blockSignals(True)
        self._cap_filter.setCurrentIndex(0)
        self._cap_filter.blockSignals(False)
        self.refresh()

    def handle_import_progress(self, payload: dict[str, Any]) -> None:
        total = max(1, int(payload.get("total") or 1))
        current = int(payload.get("current") or 0)
        self._progress.setVisible(True)
        self._progress.setRange(0, total)
        self._progress.setValue(current)
        self._progress.setFormat(f"Importing {current}/{total}…")

    def handle_import_completed(self, _payload: dict[str, Any]) -> None:
        self._progress.setVisible(False)
        self.refresh()

    def _render_videos(self, result: dict[str, Any]) -> None:
        cur_sel = self._selected_videos()
        target_id = str(cur_sel[0]["id"]) if cur_sel else self._selected_video_id

        self._videos = list(result.get("videos") or [])
        count = len(self._videos)
        self._count_badge.setText(tr(f"{count} {'video' if count == 1 else 'videos'}"))
        self._table_count_badge.setText(str(count))

        matched_cnt = sum(
            1 for v in self._videos if v.get("caption_status") in ("matched", "manually_assigned")
        )
        missing_cap_cnt = count - matched_cnt
        missing_file_cnt = sum(1 for v in self._videos if v.get("is_missing"))
        self._sum_matched_badge.set_state(
            f"{matched_cnt} Matched", "ready" if matched_cnt else "inherited"
        )
        self._sum_missing_cap_badge.set_state(
            f"{missing_cap_cnt} No Caption", "none" if missing_cap_cnt else "inherited"
        )
        self._sum_missing_file_badge.set_state(
            f"{missing_file_cnt} Missing Files", "error" if missing_file_cnt else "inherited"
        )

        self._table.blockSignals(True)
        self._table.setRowCount(0)
        self._table.setRowCount(count)
        restore_row = 0 if count > 0 else -1

        for r, v in enumerate(self._videos):
            if target_id and str(v.get("id")) == target_id:
                restore_row = r
            self._table.setItem(r, 0, QTableWidgetItem(v.get("filename", "")))
            self._table.setItem(r, 1, QTableWidgetItem(format_file_size(int(v.get("file_size") or 0))))

            meta_parts = [str(v.get("extension", "")).upper().lstrip(".")]
            if v.get("width") and v.get("height"):
                meta_parts.append(f"{v['width']}x{v['height']}")
            if v.get("duration_seconds"):
                meta_parts.append(f"{float(v['duration_seconds']):.1f}s")
            self._table.setItem(r, 2, QTableWidgetItem(" · ".join(p for p in meta_parts if p)))

            cap_st = str(v.get("caption_status") or "missing_caption")
            if cap_st == "missing_caption":
                if _has_sibling_srt(str(v.get("file_path") or "")):
                    cap_widget = self._wrap_badge("Matched SRT found", "matched_srt_found")
                else:
                    cap_widget = self._wrap_badge("None", "none")
            else:
                cap_widget = self._wrap_badge(cap_st.replace("_", " ").title(), cap_st)
            self._table.setCellWidget(r, 3, cap_widget)
            desc_st = v.get("description_status") or "none"
            self._table.setCellWidget(
                r, 4, self._wrap_badge(desc_st.replace("_", " ").title(), desc_st)
            )

            short_hash = str(v.get("sha256", ""))[:12]
            if int(v.get("duplicate_content_count") or 1) > 1:
                short_hash += " (DUP)"
            self._table.setItem(r, 5, QTableWidgetItem(short_hash))

            file_state = "Missing" if v.get("is_missing") else "OK"
            self._table.setCellWidget(
                r, 6, self._wrap_badge(file_state, "failed" if v.get("is_missing") else "matched")
            )

        if restore_row >= 0:
            self._table.selectRow(restore_row)
        self._table.blockSignals(False)

        self._suppress_autoplay_once = True
        self._update_preview_pane()

    def _selected_videos(self) -> list[dict[str, Any]]:
        rows = sorted({idx.row() for idx in self._table.selectedIndexes()})
        return [self._videos[r] for r in rows if 0 <= r < len(self._videos)]

    def _update_preview_pane(self) -> None:
        autoplay = not self._suppress_autoplay_once
        self._suppress_autoplay_once = False

        sel = self._selected_videos()
        if not sel:
            self._selected_video_id = None
            self._set_selection_actions(False)
            self._insp_title_lbl.setText("Video Preview")
            self._insp_state_badge.set_state("No Selection", "inherited")
            self._player_widget.clear()
            self._meta_label.setText("Select a video to inspect details and caption text.")
            self._cap_file_badge.setText("None")
            self._caption_preview.clear()
            return

        v = sel[0]
        self._selected_video_id = str(v.get("id") or "")
        self._set_selection_actions(True)
        self._insp_title_lbl.setText(str(v.get("filename") or "Video Preview"))

        is_missing = bool(v.get("is_missing"))
        self._insp_state_badge.set_state(
            "Missing" if is_missing else "Ready",
            "error" if is_missing else "ready",
        )

        file_path = str(v.get("file_path") or "")
        self._player_widget.load_video(
            file_path,
            is_missing=is_missing,
            autoplay=autoplay,
            width=v.get("width"),
            height=v.get("height"),
        )

        size_str = format_file_size(int(v.get("file_size") or 0))
        res_str = f"{v['width']}×{v['height']}" if v.get("width") and v.get("height") else "Unknown"
        dur_str = f"{float(v['duration_seconds']):.1f}s" if v.get("duration_seconds") else "—"
        wrap_path = file_path.replace("\\", "\\\u200b").replace("/", "/\u200b")
        dup_note = (
            f"\nDuplicate Warning: {v['duplicate_content_count']} entries share this SHA-256."
            if int(v.get("duplicate_content_count") or 1) > 1
            else ""
        )
        self._meta_label.setToolTip(file_path)
        self._meta_label.setText(
            tr(
                f"Size: {size_str}  ·  Resolution: {res_str}  ·  Duration: {dur_str}\n"
                f"SHA-256: {str(v.get('sha256') or '')[:24]}...\n"
                f"Path: {wrap_path}{dup_note}"
            )
        )

        self._cap_file_badge.setText(str(v.get("caption_filename") or tr("None")))
        self._caption_preview.setPlainText(v.get("caption_full_content") or "")

    # --- Video Library Handlers ---
    def _browse_videos(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Video Files",
            "",
            "Videos (*.mp4 *.mov *.mkv *.avi *.webm);;All Files (*.*)",
        )
        if files:
            self._import_files(files)

    def _browse_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Folder to Import Videos")
        if folder:
            self._import_folder(folder)

    def _import_files(self, paths: list[str]) -> None:
        self._progress.setVisible(True)
        self._progress.setRange(0, 0)
        self._core.call_async(
            "IMPORT_VIDEOS",
            {"file_paths": paths, "auto_match_captions": True},
            timeout=300.0,
            on_success=self._on_import_finished,
            on_error=lambda err: (
                self._progress.setVisible(False),
                self._notify(f"Import failed: {err}", True),
            ),
        )

    def _import_folder(self, folder: str) -> None:
        self._progress.setVisible(True)
        self._progress.setRange(0, 0)
        self._core.call_async(
            "IMPORT_FOLDER",
            {"folder_path": folder, "recursive": False, "auto_match_captions": True},
            timeout=300.0,
            on_success=self._on_import_finished,
            on_error=lambda err: (
                self._progress.setVisible(False),
                self._notify(f"Folder import failed: {err}", True),
            ),
        )

    def _on_import_finished(self, summary: dict[str, Any]) -> None:
        self._progress.setVisible(False)
        imp = len(summary.get("imported") or [])
        dups = len(summary.get("duplicates_skipped") or [])
        warns = len(summary.get("duplicate_content_warnings") or [])
        fails = len(summary.get("failures") or [])
        self._notify(
            f"Imported {imp} video(s) · {dups} duplicate path(s) skipped · "
            f"{warns} identical-content warning(s) · {fails} error(s)."
        )
        self.refresh()

    def _match_captions(self) -> None:
        self._core.call_async(
            "MATCH_CAPTIONS",
            {},
            on_success=lambda rep: (
                self._notify(
                    f"Captions matched: {rep.get('matched', 0)} · Missing: {rep.get('missing_caption', 0)} · "
                    f"Orphan: {rep.get('orphan_caption', 0)}"
                ),
                self.refresh(),
            ),
            on_error=lambda err: self._notify(f"Caption matching failed: {err}", True),
        )

    def _assign_caption_selected(self) -> None:
        sel = self._selected_videos()
        if not sel:
            self._notify("Select a video to assign a caption.", True)
            return
        txt_file, _ = QFileDialog.getOpenFileName(
            self, "Select TXT Caption File", "", "Text Files (*.txt)"
        )
        if not txt_file:
            return
        self._core.call_async(
            "ASSIGN_CAPTION",
            {"video_id": sel[0]["id"], "file_path": txt_file},
            on_success=lambda _r: (self._notify("Caption manually assigned."), self.refresh()),
            on_error=lambda err: self._notify(f"Assign caption failed: {err}", True),
        )

    def _queue_selected(self) -> None:
        sel = self._selected_videos()
        if not sel:
            self._notify("Select one or more videos to queue.", True)
            return
        self._core.call_async(
            "LIST_CHANNELS",
            {},
            on_success=lambda res: self._open_queue_dialog(sel, res.get("channels") or []),
            on_error=lambda err: self._notify(f"Could not load channels: {err}", True),
        )

    def _open_queue_dialog(
        self, selected_videos: list[dict[str, Any]], channels: list[dict[str, Any]]
    ) -> None:
        if not channels:
            self._notify("Create a channel first before queuing upload tasks.", True)
            return
        dlg = CreateTaskDialog(selected_videos, channels, parent=self)
        if not dlg.exec():
            return
        base = dlg.payload()
        for v in selected_videos:
            payload = dict(base)
            payload["video_id"] = v["id"]
            self._core.call_async(
                "CREATE_TASK",
                payload,
                on_success=lambda _r, fn=v["filename"]: self._notify(
                    f"[SIMULATED] Queued task for {fn}"
                ),
                on_error=lambda err: self._notify(f"Queue failed: {err}", True),
            )

    def _verify_files(self) -> None:
        self._core.call_async(
            "VERIFY_VIDEO_FILES",
            {},
            on_success=lambda r: (
                self._notify(f"Verified video files · Missing: {r.get('missing_count', 0)}"),
                self.refresh(),
            ),
            on_error=lambda err: self._notify(f"Verification failed: {err}", True),
        )

    def _delete_selected(self) -> None:
        sel = self._selected_videos()
        if not sel:
            self._notify("Select video(s) to remove.", True)
            return
        reply = QMessageBox.question(
            self,
            "Remove Selected Videos",
            f"Remove {len(sel)} video record(s) from library? (Local files on disk are NOT deleted.)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._player_widget.clear()
        self._selected_video_id = None
        for v in sel:
            self._core.call_async(
                "DELETE_VIDEO",
                {"id": v["id"]},
                on_success=lambda _r: self.refresh(),
                on_error=lambda err: self._notify(f"Delete video failed: {err}", True),
            )

    # --- Merged Watch Folders Handlers ---
    def _on_watch_channels(self, res: dict[str, Any]) -> None:
        self._channels = list(res.get("channels") or [])

    def _render_watch_folders(self, res: dict[str, Any]) -> None:
        self._folders = list(res.get("watch_folders") or [])
        self._wf_count_badge.setText(str(len(self._folders)))
        self._watch_table.setRowCount(0)
        self._watch_table.setRowCount(len(self._folders))
        for r, wf in enumerate(self._folders):
            self._watch_table.setItem(r, 0, QTableWidgetItem(str(wf.get("name", ""))))
            self._watch_table.setItem(r, 1, QTableWidgetItem(str(wf.get("folder_path", ""))))
            self._watch_table.setItem(r, 2, QTableWidgetItem(str(wf.get("channel_name", ""))))
            st = str(wf.get("status") or "watching")
            self._watch_table.setCellWidget(r, 3, self._wrap_badge(st.replace("_", " ").title(), st))
            self._watch_table.setItem(r, 4, QTableWidgetItem(str(wf.get("automation_policy", ""))))
            txt_th = f"{'TXT' if wf.get('auto_match_txt') else '—'} / {'Thumb' if wf.get('auto_match_thumbnail') else '—'}"
            self._watch_table.setItem(r, 5, QTableWidgetItem(txt_th))
            self._watch_table.setItem(r, 6, QTableWidgetItem(f"{wf.get('stability_seconds', 2.0):.1f}"))
            info = wf.get("last_error") or wf.get("last_scan_at") or "Never"
            self._watch_table.setItem(r, 7, QTableWidgetItem(str(info)))

    def _render_watch_events(self, res: dict[str, Any]) -> None:
        events = list(res.get("events") or [])
        self._wf_events_badge.setText(str(len(events)))
        self._watch_events_table.setRowCount(0)
        self._watch_events_table.setRowCount(len(events))
        for r, ev in enumerate(events):
            self._watch_events_table.setItem(r, 0, QTableWidgetItem(str(ev.get("created_at", ""))[:19]))
            self._watch_events_table.setItem(r, 1, QTableWidgetItem(str(ev.get("filename", ""))))
            et = str(ev.get("event_type", ""))
            self._watch_events_table.setCellWidget(r, 2, self._wrap_badge(et.replace("_", " ").title(), et))
            self._watch_events_table.setItem(r, 3, QTableWidgetItem(str(ev.get("status", ""))))
            self._watch_events_table.setItem(r, 4, QTableWidgetItem(str(ev.get("sha256") or "")[:16]))
            self._watch_events_table.setItem(r, 5, QTableWidgetItem(str(ev.get("message", ""))))

    def _selected_watch_folder(self) -> dict[str, Any] | None:
        row = self._watch_table.currentRow()
        if 0 <= row < len(self._folders):
            return self._folders[row]
        self._notify("Select a watch folder first.", True)
        return None

    def _add_watch_folder(self) -> None:
        if not self._channels:
            self._notify("Create a channel in Channel Management first.", True)
            return
        dlg = WatchFolderDialog(self._channels, parent=self)
        if dlg.exec():
            self._core.call_async(
                "CREATE_WATCH_FOLDER",
                dlg.payload(),
                on_success=lambda _r: (self._notify("Watch folder added."), self.refresh()),
                on_error=lambda err: self._notify(f"Add watch folder failed: {err}", True),
            )

    def _edit_watch_folder(self) -> None:
        wf = self._selected_watch_folder()
        if not wf:
            return
        dlg = WatchFolderDialog(self._channels, folder=wf, parent=self)
        if dlg.exec():
            self._core.call_async(
                "UPDATE_WATCH_FOLDER",
                dlg.payload(),
                on_success=lambda _r: (self._notify("Watch folder updated."), self.refresh()),
                on_error=lambda err: self._notify(f"Update failed: {err}", True),
            )

    def _set_watch_paused(self, paused: bool) -> None:
        wf = self._selected_watch_folder()
        if not wf:
            return
        cmd = "PAUSE_WATCH_FOLDER" if paused else "RESUME_WATCH_FOLDER"
        self._core.call_async(
            cmd,
            {"id": wf["id"]},
            on_success=lambda _r: (
                self._notify(f"Watch folder {'paused' if paused else 'resumed'}."),
                self.refresh(),
            ),
            on_error=lambda err: self._notify(f"Action failed: {err}", True),
        )

    def _pause_all_watchers(self, paused: bool) -> None:
        cmd = "PAUSE_ALL_WATCHERS" if paused else "RESUME_ALL_WATCHERS"
        self._core.call_async(
            cmd,
            {},
            on_success=lambda _r: (
                self._notify(f"All watch folders {'paused' if paused else 'resumed'}."),
                self.refresh(),
            ),
        )

    def _toggle_watch_enabled(self) -> None:
        wf = self._selected_watch_folder()
        if not wf:
            return
        self._core.call_async(
            "UPDATE_WATCH_FOLDER",
            {"id": wf["id"], "is_enabled": not bool(wf.get("is_enabled", True))},
            on_success=lambda _r: (self._notify("Watch folder enabled state updated."), self.refresh()),
        )

    def _remove_watch_folder(self) -> None:
        wf = self._selected_watch_folder()
        if not wf:
            return
        reply = QMessageBox.question(
            self,
            "Remove Watch Folder",
            f"Stop monitoring '{wf.get('folder_path', '')}'?\nLocal media files on disk are NOT deleted.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._core.call_async(
            "DELETE_WATCH_FOLDER",
            {"id": wf["id"]},
            on_success=lambda _r: (self._notify("Watch folder removed."), self.refresh()),
        )

    def _scan_watch_folder(self, folder_id: str | None) -> None:
        if self._workers is None:
            self._notify("Worker manager not attached for folder scan.", True)
            return
        self._workers.scan_watch_folder_async(
            folder_id,
            on_success=lambda res: (
                self._notify(f"Folder scan complete ({len(res)} file event(s) processed)."),
                self.refresh(),
            ),
            on_error=lambda err: self._notify(f"Scan failed: {err}", True),
        )
