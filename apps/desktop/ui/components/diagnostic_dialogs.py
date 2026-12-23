"""Shared diagnostic dialogs (screenshot & artifact viewer) for Upload Queue and Upload History."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QVBoxLayout,
)

from ui.components.quick_upload_widgets import make_icon
from ui.components.template_widgets import TemplateElidedLabel
from ui.i18n import tr
from ui.styles.theme_manager import is_light_theme


class ScreenshotViewerDialog(QDialog):
    """Premium Dark/Light diagnostic artifact & screenshot viewer."""

    def __init__(
        self,
        artifacts: list[dict[str, Any]],
        parent=None,
        *,
        initial_row: int = 0,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ScreenshotViewerDialog")
        self.setWindowTitle(tr("Diagnostic Screenshots & Artifacts"))
        self.resize(920, 620)
        self._artifacts = list(artifacts)
        self._current_path: Path | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        ic = QLabel()
        ic.setFixedSize(34, 34)
        ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        light = is_light_theme()
        ic.setStyleSheet(
            "background-color: #EFF6FF; border: 1px solid #93C5FD; border-radius: 17px;"
            if light
            else "background-color: #1C2A4A; border: 1px solid #3B5284; border-radius: 17px;"
        )
        ic.setPixmap(make_icon("image", "#2563EB" if light else "#60A5FA", 16).pixmap(16, 16))
        tcol = QVBoxLayout()
        tcol.setSpacing(1)
        ttl = QLabel(tr("Diagnostic Screenshots & Artifacts"))
        ttl.setObjectName("DialogTitle")
        cnt = QLabel(tr(f"{len(self._artifacts)} artifact(s) captured"))
        cnt.setObjectName("MetaText")
        tcol.addWidget(ttl)
        tcol.addWidget(cnt)
        hdr.addWidget(ic)
        hdr.addLayout(tcol, 1)
        root.addLayout(hdr)

        body = QHBoxLayout()
        body.setSpacing(12)

        list_card = QFrame()
        list_card.setObjectName("SubtleGroup")
        list_card.setFixedWidth(290)
        ll = QVBoxLayout(list_card)
        ll.setContentsMargins(8, 8, 8, 8)
        self._list = QListWidget()
        self._list.setObjectName("ArtifactList")
        self._list.setWordWrap(True)
        for a in self._artifacts:
            ts = str(a.get("created_at", ""))[:19].replace("T", " ")
            self._list.addItem(
                f"{a.get('artifact_type', 'artifact')} · {a.get('stage', '')}\n{ts}"
            )
        self._list.currentRowChanged.connect(self._show_idx)
        ll.addWidget(self._list)
        body.addWidget(list_card)

        prev_card = QFrame()
        prev_card.setObjectName("SubtleGroup")
        pl = QVBoxLayout(prev_card)
        pl.setContentsMargins(12, 12, 12, 12)
        pl.setSpacing(8)
        self._preview = QLabel(tr("Select an artifact to view screenshot."))
        self._preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview.setMinimumSize(460, 340)
        self._preview.setWordWrap(True)
        self._preview.setObjectName("MetaText")
        self._path_lbl = TemplateElidedLabel("")
        self._path_lbl.setObjectName("MetaText")
        pl.addWidget(self._preview, 1)
        pl.addWidget(self._path_lbl)
        body.addWidget(prev_card, 1)
        root.addLayout(body, 1)

        btns = QHBoxLayout()
        self._open_folder_btn = QPushButton(tr("Open Folder"))
        self._open_folder_btn.setObjectName("SecondaryButton")
        self._open_folder_btn.setIcon(make_icon("folder", "#475569" if light else "#CBD5E1", 13))
        self._open_folder_btn.setEnabled(False)
        self._open_folder_btn.clicked.connect(self._open_folder)
        btns.addWidget(self._open_folder_btn)
        btns.addStretch(1)
        close_btn = QPushButton(tr("Close"))
        close_btn.setObjectName("SecondaryButton")
        close_btn.clicked.connect(self.accept)
        btns.addWidget(close_btn)
        root.addLayout(btns)

        if self._artifacts:
            idx = initial_row if 0 <= initial_row < len(self._artifacts) else 0
            self._list.setCurrentRow(idx)

    def _open_folder(self) -> None:
        if self._current_path is None:
            return
        folder = self._current_path.parent if self._current_path.is_file() else self._current_path
        if folder.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _show_idx(self, row: int) -> None:
        if not (0 <= row < len(self._artifacts)):
            self._current_path = None
            self._open_folder_btn.setEnabled(False)
            return
        art = self._artifacts[row]
        fp = Path(str(art.get("file_path") or ""))
        self._current_path = fp
        self._open_folder_btn.setEnabled(fp.parent.exists() if str(fp) else False)
        self._path_lbl.setText(str(fp))
        self._path_lbl.setToolTip(str(fp))
        if fp.is_file() and fp.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
            pix = QPixmap(str(fp))
            if not pix.isNull():
                self._preview.setPixmap(
                    pix.scaled(
                        560,
                        400,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
                return
        self._preview.setPixmap(QPixmap())
        self._preview.setText(f"{tr('Artifact path')}: {fp}\n{tr('Note')}: {art.get('note', '')}")
