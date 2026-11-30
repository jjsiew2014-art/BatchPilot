"""Drag-and-drop video/folder import zone widget."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDropEvent
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout


class VideoDropZone(QFrame):
    """Accepts dropped video files (MP4/MOV/MKV/AVI/WebM) or folders and emits local paths."""

    files_dropped = Signal(list)
    folder_dropped = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(76)
        self.setProperty("dragActive", False)

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(2)

        title = QLabel("Drag & Drop Videos or Folders Here")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-weight: 600; color: #E2E8F0;")

        sub = QLabel("Supports MP4, MOV, MKV, AVI, WebM + automatic sidecar .TXT caption matching")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setStyleSheet("font-size: 11px; color: #8A94AC;")

        layout.addWidget(title)
        layout.addWidget(sub)

    def _set_drag_active(self, active: bool) -> None:
        self.setProperty("dragActive", active)
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._set_drag_active(True)
        else:
            event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self._set_drag_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self._set_drag_active(False)
        urls = event.mimeData().urls()
        files: list[str] = []
        folders: list[str] = []
        for url in urls:
            local = url.toLocalFile()
            if not local:
                continue
            p = Path(local)
            if p.is_dir():
                folders.append(str(p))
            elif p.is_file():
                files.append(str(p))

        for folder in folders:
            self.folder_dropped.emit(folder)
        if files:
            self.files_dropped.emit(files)
        event.acceptProposedAction()
