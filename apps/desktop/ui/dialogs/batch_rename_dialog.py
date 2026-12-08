"""Modal dialog for batch-renaming YouTube video titles with live preview."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)


class BatchRenameDialog(QDialog):
    """Modal dialog for batch-renaming YouTube video titles with live preview."""

    def __init__(self, items: list[dict[str, Any]], parent=None) -> None:
        super().__init__(parent)
        self._items = items
        self.reset_requested = False
        self.setWindowTitle("Batch Rename Video Titles")
        self.resize(740, 520)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        info = QLabel(
            "Customize YouTube upload titles in batch (local video files on disk are not renamed)."
        )
        info.setWordWrap(True)
        info.setStyleSheet("color: #A3B0C2; font-size: 12px;")
        lay.addWidget(info)

        form = QFormLayout()
        form.setSpacing(8)
        self.prefix_01_edit = QLineEdit()
        self.prefix_02_edit = QLineEdit()
        self.suffix_edit = QLineEdit()
        self.remove_edit = QLineEdit()
        self.replace_edit = QLineEdit()

        self.strip_numbers_cb = QCheckBox("Strip leading track numbers")
        self.regex_cb = QCheckBox("Use regular expression for Find / Remove")
        self.scope_combo = QComboBox()
        self.scope_combo.addItem("Selected videos only", True)
        self.scope_combo.addItem("All videos in table", False)

        form.addRow("Fixed Prefix 01:", self.prefix_01_edit)
        form.addRow("Fixed Prefix 02:", self.prefix_02_edit)
        form.addRow("Fixed Suffix:", self.suffix_edit)
        form.addRow("Remove / Find:", self.remove_edit)
        form.addRow("Replace With:", self.replace_edit)
        form.addRow("", self.strip_numbers_cb)
        form.addRow("", self.regex_cb)
        form.addRow("Apply To:", self.scope_combo)
        lay.addLayout(form)

        self.preview_table = QTableWidget(0, 2)
        self.preview_table.setShowGrid(False)
        self.preview_table.setAlternatingRowColors(True)
        self.preview_table.setHorizontalHeaderLabels(["Current Title", "Renamed Title Preview"])
        self.preview_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.preview_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.preview_table.verticalHeader().setVisible(False)
        self.preview_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lay.addWidget(self.preview_table, 1)

        self._error_lbl = QLabel("")
        self._error_lbl.setStyleSheet("color: #F16D75; font-size: 11px;")
        lay.addWidget(self._error_lbl)

        btns = QHBoxLayout()
        self.reset_btn = QPushButton("Reset to Original Filenames")
        self.reset_btn.clicked.connect(self._on_reset)
        btns.addWidget(self.reset_btn)
        btns.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        self.apply_btn = QPushButton("Apply Rename")
        self.apply_btn.setObjectName("PrimaryButton")
        self.apply_btn.clicked.connect(self.accept)
        btns.addWidget(cancel_btn)
        btns.addWidget(self.apply_btn)
        lay.addLayout(btns)

        for w in (self.prefix_01_edit, self.prefix_02_edit, self.suffix_edit, self.remove_edit, self.replace_edit):
            w.textChanged.connect(self._refresh_preview)
        self.strip_numbers_cb.toggled.connect(self._refresh_preview)
        self.regex_cb.toggled.connect(self._refresh_preview)
        self.scope_combo.currentIndexChanged.connect(self._refresh_preview)
        self._refresh_preview()

    def selected_only(self) -> bool:
        return bool(self.scope_combo.currentData())

    def _on_reset(self) -> None:
        self.reset_requested = True
        self.accept()

    def _refresh_preview(self) -> None:
        from ui.pages.quick_upload_helpers import apply_batch_rename_rule

        sel_only = self.selected_only()
        targets = [it for it in self._items if not sel_only or it.get("selected", True)]
        self.preview_table.setRowCount(len(targets))
        self._error_lbl.setText("")
        self.apply_btn.setEnabled(True)
        for row, it in enumerate(targets):
            orig = str(it.get("title") or "")
            try:
                renamed = apply_batch_rename_rule(
                    orig,
                    fixed_prefix_01=self.prefix_01_edit.text(),
                    fixed_prefix_02=self.prefix_02_edit.text(),
                    suffix=self.suffix_edit.text(),
                    remove_text=self.remove_edit.text(),
                    replace_with=self.replace_edit.text(),
                    strip_leading_numbers=self.strip_numbers_cb.isChecked(),
                    use_regex=self.regex_cb.isChecked(),
                )
            except Exception as exc:
                self._error_lbl.setText(f"Invalid pattern: {exc}")
                self.apply_btn.setEnabled(False)
                renamed = orig
            self.preview_table.setItem(row, 0, QTableWidgetItem(orig))
            self.preview_table.setItem(row, 1, QTableWidgetItem(renamed))
