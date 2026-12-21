"""Modal dialog for batch-renaming YouTube video titles with live preview."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ui.components.quick_upload_widgets import (
    make_divider,
    make_field_group,
    make_icon,
)
from ui.i18n import tr
from ui.styles.theme_manager import is_light_theme


class BatchRenameDialog(QDialog):
    """Modal dialog for batch-renaming YouTube video titles styled to match Quick Upload."""

    def __init__(self, items: list[dict[str, Any]], parent=None) -> None:
        super().__init__(parent)
        self._items = items
        self.reset_requested = False
        self.setObjectName("BatchRenameDialog")
        self.setWindowTitle(tr("Batch Rename Video Titles"))
        self.resize(780, 580)
        self.setMinimumSize(620, 480)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header Bar (matches QuickHeaderBar)
        header_bar = QFrame()
        header_bar.setObjectName("QuickHeaderBar")
        hb_lay = QHBoxLayout(header_bar)
        hb_lay.setContentsMargins(18, 12, 18, 12)
        hb_lay.setSpacing(10)

        self._hdr_icon = QLabel()
        self._hdr_icon.setFixedSize(30, 30)
        self._hdr_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)

        hdr_col = QVBoxLayout()
        hdr_col.setContentsMargins(0, 0, 0, 0)
        hdr_col.setSpacing(2)
        title_lbl = QLabel(tr("Batch Rename Video Titles"))
        title_lbl.setObjectName("DialogTitle")
        info_lbl = QLabel(
            tr("Customize YouTube upload titles in batch (local video files on disk are not renamed).")
        )
        info_lbl.setObjectName("MetaText")
        info_lbl.setWordWrap(True)
        hdr_col.addWidget(title_lbl)
        hdr_col.addWidget(info_lbl)

        hb_lay.addWidget(self._hdr_icon, 0, Qt.AlignmentFlag.AlignVCenter)
        hb_lay.addLayout(hdr_col, 1)
        root.addWidget(header_bar)

        # Content Body
        body = QVBoxLayout()
        body.setContentsMargins(16, 12, 16, 12)
        body.setSpacing(12)

        # Card 1: Naming Rules
        rules_card = QFrame()
        rules_card.setObjectName("QuickSectionCard")
        rc_lay = QVBoxLayout(rules_card)
        rc_lay.setContentsMargins(14, 12, 14, 12)
        rc_lay.setSpacing(10)

        r_hdr = QHBoxLayout()
        r_hdr.setSpacing(8)
        self._rules_icon = QLabel()
        r_ttl = QLabel(tr("Naming Rules"))
        r_ttl.setObjectName("SectionTitle")
        r_hdr.addWidget(self._rules_icon)
        r_hdr.addWidget(r_ttl)
        r_hdr.addStretch(1)
        rc_lay.addLayout(r_hdr)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(10)

        self.prefix_01_edit = QLineEdit()
        self.prefix_01_edit.setClearButtonEnabled(True)
        self.prefix_02_edit = QLineEdit()
        self.prefix_02_edit.setClearButtonEnabled(True)
        self.suffix_edit = QLineEdit()
        self.suffix_edit.setClearButtonEnabled(True)
        self.remove_edit = QLineEdit()
        self.remove_edit.setClearButtonEnabled(True)
        self.replace_edit = QLineEdit()
        self.replace_edit.setClearButtonEnabled(True)

        self.scope_combo = QComboBox()
        self.scope_combo.addItem(tr("Selected videos only"), True)
        self.scope_combo.addItem(tr("All videos in table"), False)

        grid.addWidget(make_field_group(tr("Fixed Prefix 01"), self.prefix_01_edit), 0, 0)
        grid.addWidget(make_field_group(tr("Fixed Prefix 02"), self.prefix_02_edit), 0, 1)
        grid.addWidget(make_field_group(tr("Fixed Suffix"), self.suffix_edit), 1, 0)
        grid.addWidget(make_field_group(tr("Apply To"), self.scope_combo), 1, 1)
        grid.addWidget(make_field_group(tr("Remove / Find"), self.remove_edit), 2, 0)
        grid.addWidget(make_field_group(tr("Replace With"), self.replace_edit), 2, 1)
        rc_lay.addLayout(grid)

        opt_box = QFrame()
        opt_box.setObjectName("SubtleGroup")
        opt_lay = QHBoxLayout(opt_box)
        opt_lay.setContentsMargins(10, 7, 10, 7)
        opt_lay.setSpacing(16)
        self.strip_numbers_cb = QCheckBox(tr("Strip leading track numbers"))
        self.regex_cb = QCheckBox(tr("Use regular expression for Find / Remove"))
        opt_lay.addWidget(self.strip_numbers_cb)
        opt_lay.addWidget(self.regex_cb)
        opt_lay.addStretch(1)
        rc_lay.addWidget(opt_box)
        body.addWidget(rules_card)

        # Card 2: Live Preview Table
        prev_card = QFrame()
        prev_card.setObjectName("QuickSectionCard")
        pc_lay = QVBoxLayout(prev_card)
        pc_lay.setContentsMargins(14, 12, 14, 12)
        pc_lay.setSpacing(8)

        p_hdr = QHBoxLayout()
        p_hdr.setSpacing(8)
        self._prev_icon = QLabel()
        p_ttl = QLabel(tr("Live Title Preview"))
        p_ttl.setObjectName("SectionTitle")
        self._count_chip = QLabel("0 video(s)")
        self._count_chip.setObjectName("ChipBadge")
        self._count_chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._count_chip.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        p_hdr.addWidget(self._prev_icon)
        p_hdr.addWidget(p_ttl)
        p_hdr.addStretch(1)
        p_hdr.addWidget(self._count_chip, 0, Qt.AlignmentFlag.AlignVCenter)
        pc_lay.addLayout(p_hdr)

        self.preview_table = QTableWidget(0, 2)
        self.preview_table.setObjectName("VideoQueueTable")
        self.preview_table.setShowGrid(False)
        self.preview_table.setAlternatingRowColors(True)
        self.preview_table.setHorizontalHeaderLabels(
            [tr("Current Title"), tr("Renamed Title Preview")]
        )
        hh = self.preview_table.horizontalHeader()
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.preview_table.verticalHeader().setVisible(False)
        self.preview_table.verticalHeader().setDefaultSectionSize(34)
        self.preview_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.preview_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        pc_lay.addWidget(self.preview_table, 1)

        self._error_lbl = QLabel("")
        self._error_lbl.setWordWrap(True)
        self._error_lbl.setVisible(False)
        pc_lay.addWidget(self._error_lbl)
        body.addWidget(prev_card, 1)

        root.addLayout(body, 1)
        root.addWidget(make_divider())

        # Footer Bar (matches StickyReviewBar)
        footer = QFrame()
        footer.setObjectName("StickyReviewBar")
        fb_lay = QHBoxLayout(footer)
        fb_lay.setContentsMargins(16, 10, 16, 10)
        fb_lay.setSpacing(8)

        self.reset_btn = QPushButton(tr("Reset to Original Filenames"))
        self.reset_btn.setObjectName("SecondaryButton")
        self.reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_btn.clicked.connect(self._on_reset)

        self._cancel_btn = QPushButton(tr("Cancel"))
        self._cancel_btn.setObjectName("GhostButton")
        self._cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_btn.clicked.connect(self.reject)

        self.apply_btn = QPushButton(tr("Apply Rename"))
        self.apply_btn.setObjectName("PrimaryButton")
        self.apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.apply_btn.clicked.connect(self.accept)

        fb_lay.addWidget(self.reset_btn)
        fb_lay.addStretch(1)
        fb_lay.addWidget(self._cancel_btn)
        fb_lay.addWidget(self.apply_btn)
        root.addWidget(footer)

        for w in (self.prefix_01_edit, self.prefix_02_edit, self.suffix_edit, self.remove_edit, self.replace_edit):
            w.textChanged.connect(self._refresh_preview)
        self.strip_numbers_cb.toggled.connect(self._refresh_preview)
        self.regex_cb.toggled.connect(self._refresh_preview)
        self.scope_combo.currentIndexChanged.connect(self._refresh_preview)

        self.refresh_theme()
        self._refresh_preview()

    def refresh_theme(self) -> None:
        light = is_light_theme()
        accent = "#4F46E5" if light else "#8E95FF"
        icon_bg = "#E0E7FF" if light else "#1D243C"
        sec_ic = "#475569" if light else "#CBD5E1"
        self._hdr_icon.setPixmap(make_icon("rename", accent, 16).pixmap(16, 16))
        self._hdr_icon.setStyleSheet(f"background-color: {icon_bg}; border-radius: 8px;")
        self._rules_icon.setPixmap(make_icon("sliders", accent, 15).pixmap(15, 15))
        self._prev_icon.setPixmap(make_icon("eye", accent, 15).pixmap(15, 15))
        self.reset_btn.setIcon(make_icon("reset", sec_ic, 13))
        self._error_lbl.setStyleSheet(
            f"color: {'#DC2626' if light else '#F16D75'}; font-size: 11px; font-weight: 600;"
        )

    def selected_only(self) -> bool:
        return bool(self.scope_combo.currentData())

    def _on_reset(self) -> None:
        self.reset_requested = True
        self.accept()

    def _refresh_preview(self) -> None:
        from ui.pages.quick_upload_helpers import MAX_YOUTUBE_TITLE_CHARS, apply_batch_rename_rule

        sel_only = self.selected_only()
        targets = [it for it in self._items if not sel_only or it.get("selected", True)]
        self._count_chip.setText(tr(f"{len(targets)} video(s)"))
        self.preview_table.setRowCount(len(targets))
        self._error_lbl.setText("")
        self._error_lbl.setVisible(False)
        self.apply_btn.setEnabled(True)
        too_long_count = 0
        max_len_seen = 0
        light = is_light_theme()
        changed_col = QColor("#4338CA" if light else "#A5AAFF")
        orig_col = QColor("#475569" if light else "#94A3B8")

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
                self._error_lbl.setText(tr(f"Invalid pattern: {exc}"))
                self._error_lbl.setVisible(True)
                self.apply_btn.setEnabled(False)
                renamed = orig
            if len(renamed.strip()) > MAX_YOUTUBE_TITLE_CHARS:
                too_long_count += 1
                max_len_seen = max(max_len_seen, len(renamed.strip()))

            orig_item = QTableWidgetItem(orig)
            orig_item.setForeground(orig_col)
            orig_item.setToolTip(orig)
            ren_item = QTableWidgetItem(renamed)
            if renamed != orig:
                ren_item.setForeground(changed_col)
            ren_item.setToolTip(renamed)
            self.preview_table.setItem(row, 0, orig_item)
            self.preview_table.setItem(row, 1, ren_item)

        if too_long_count and self.apply_btn.isEnabled():
            self._error_lbl.setText(
                tr(
                    f"{too_long_count} renamed title(s) exceed YouTube {MAX_YOUTUBE_TITLE_CHARS}-character limit (max {max_len_seen}/{MAX_YOUTUBE_TITLE_CHARS})."
                )
            )
            self._error_lbl.setVisible(True)
            self.apply_btn.setEnabled(False)
