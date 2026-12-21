"""Template Manager workspace: library filter, Jinja2 editor, variable chips, live preview & version history."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from services.core_client import CoreClient
from services.worker_manager import WorkerManager
from ui.components.quick_upload_widgets import (
    FlowLayout,
    OverrideBadge,
    make_divider,
    make_field_group,
    make_icon,
)
from ui.i18n import tr
from ytbs_workers.description import (
    SUPPORTED_VARIABLES,
    TemplateContext,
    compute_clean_title,
)

_DEFAULT_NEW_TEMPLATE_BODY = (
    "{{ title }}\n\n"
    "{% if srt %}\n"
    "{{ srt }}\n"
    "{% endif %}\n\n"
    "{% if channel_name %}\n"
    "Subscribe to {{ channel_name }} for more music.\n"
    "{% endif %}\n"
    "#Music #MV"
)


class TemplateManagerView(QWidget):
    def __init__(
        self,
        core: CoreClient,
        workers: WorkerManager,
        notify_fn,
        on_count_changed: Callable[[int], None] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._core = core
        self._workers = workers
        self._notify = notify_fn
        self._on_count_changed = on_count_changed
        self._templates: list[dict[str, Any]] = []
        self._filtered_templates: list[dict[str, Any]] = []
        self._channels: list[dict[str, Any]] = []
        self._channel_names: dict[str, str] = {}
        self._current_id: str | None = None
        self._last_selected_id: str | None = None
        self._in_new_mode: bool = False
        self._loading_form: bool = False
        self._saved_snapshot: dict[str, Any] = {}
        self._loaded_version_number: int | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(0)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("DescMainSplitter")
        splitter.setChildrenCollapsible(False)

        # ------------------------------------------------------------------
        # Left Pane: Template Library
        # ------------------------------------------------------------------
        left_card = QFrame()
        left_card.setObjectName("DescCard")
        left_card.setMinimumWidth(230)
        ll = QVBoxLayout(left_card)
        ll.setContentsMargins(14, 12, 14, 12)
        ll.setSpacing(8)

        lib_hdr = QHBoxLayout()
        lib_hdr.setSpacing(6)
        lib_title = QLabel("Templates")
        lib_title.setObjectName("SectionTitle")
        self._lib_count_lbl = QLabel("0")
        self._lib_count_lbl.setObjectName("ChipBadge")
        lib_hdr.addWidget(lib_title)
        lib_hdr.addWidget(self._lib_count_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        lib_hdr.addStretch(1)
        ll.addLayout(lib_hdr)

        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Filter templates...")
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.textChanged.connect(self._on_filter_changed)
        ll.addWidget(self._search_edit)

        self._scope_filter = QComboBox()
        self._scope_filter.addItem("All Scopes", "__all__")
        self._scope_filter.addItem("Global Only", "__global__")
        self._scope_filter.currentIndexChanged.connect(self._on_filter_changed)
        ll.addWidget(self._scope_filter)

        self._list = QListWidget()
        self._list.setObjectName("TemplateList")
        self._list.setWordWrap(True)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.currentRowChanged.connect(self._on_list_row_changed)
        ll.addWidget(self._list, 1)

        ll.addWidget(make_divider())

        lib_actions = QHBoxLayout()
        lib_actions.setSpacing(8)
        self._dup_btn = QPushButton("Duplicate")
        self._dup_btn.setObjectName("SecondaryButton")
        self._dup_btn.setIcon(make_icon("copy", "#CBD5E1", 13))
        self._dup_btn.clicked.connect(self._duplicate_current)

        self._del_btn = QPushButton("Delete")
        self._del_btn.setObjectName("DangerButton")
        self._del_btn.setIcon(make_icon("trash", "#F16D75", 13))
        self._del_btn.clicked.connect(self._delete_current)

        lib_actions.addWidget(self._dup_btn, 1)
        lib_actions.addWidget(self._del_btn, 1)
        ll.addLayout(lib_actions)
        splitter.addWidget(left_card)

        # ------------------------------------------------------------------
        # Center Pane: Template Editor
        # ------------------------------------------------------------------
        mid_card = QFrame()
        mid_card.setObjectName("DescCard")
        mid_card.setMinimumWidth(430)
        mid_outer = QVBoxLayout(mid_card)
        mid_outer.setContentsMargins(0, 0, 0, 0)
        mid_outer.setSpacing(0)

        mid_scroll = QScrollArea()
        mid_scroll.setWidgetResizable(True)
        mid_scroll.setFrameShape(QFrame.Shape.NoFrame)
        mid_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        mid_host = QWidget()
        mid_host.setObjectName("DescScrollHost")
        ml = QVBoxLayout(mid_host)
        ml.setContentsMargins(16, 12, 16, 14)
        ml.setSpacing(10)

        # Editor header strip
        ed_hdr = QHBoxLayout()
        ed_hdr.setSpacing(8)
        self._editor_mode_lbl = QLabel("Edit Template")
        self._editor_mode_lbl.setObjectName("SectionTitle")
        self._version_badge = QLabel("v1")
        self._version_badge.setObjectName("ChipBadge")
        self._default_badge = OverrideBadge("Default", "custom")
        self._default_badge.setVisible(False)
        self._dirty_badge = OverrideBadge("Unsaved", "warning")
        self._dirty_badge.setVisible(False)
        self._status_badge = OverrideBadge("Valid Jinja2", "ready")

        ed_hdr.addWidget(self._editor_mode_lbl)
        ed_hdr.addWidget(self._version_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        ed_hdr.addWidget(self._default_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        ed_hdr.addWidget(self._dirty_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        ed_hdr.addStretch(1)
        ed_hdr.addWidget(self._status_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        ml.addLayout(ed_hdr)

        # Metadata card
        meta_group = QFrame()
        meta_group.setObjectName("SubtleGroup")
        mgl = QVBoxLayout(meta_group)
        mgl.setContentsMargins(12, 10, 12, 10)
        mgl.setSpacing(8)

        self._name = QLineEdit()
        self._name.setPlaceholderText("e.g. Classic MV Bilingual Standard")
        self._name.textChanged.connect(self._on_form_field_changed)

        self._category = QComboBox()
        self._category.setEditable(True)
        self._category.addItems(["Music", "Classic MV", "Lyrics", "Retro", "Podcast", "General"])
        self._category.currentTextChanged.connect(self._on_form_field_changed)

        row1 = QHBoxLayout()
        row1.setSpacing(10)
        row1.addWidget(make_field_group("Template Name *", self._name), 3)
        row1.addWidget(make_field_group("Category", self._category), 2)
        mgl.addLayout(row1)

        self._channel = QComboBox()
        self._channel.setMinimumWidth(0)
        self._channel.addItem("Global (All Channels)", None)
        self._channel.currentIndexChanged.connect(self._on_form_field_changed)

        self._desc = QLineEdit()
        self._desc.setPlaceholderText("Optional note describing when to use this template")
        self._desc.textChanged.connect(self._on_form_field_changed)

        row2 = QHBoxLayout()
        row2.setSpacing(10)
        row2.addWidget(make_field_group("Channel Scope", self._channel), 2)
        row2.addWidget(make_field_group("Notes", self._desc), 3)
        mgl.addLayout(row2)

        self._is_default = QCheckBox("Set as default template")
        self._is_default.toggled.connect(self._on_default_toggled)
        mgl.addWidget(self._is_default)
        ml.addWidget(meta_group)

        # Variable insertion chips (FlowLayout)
        var_hdr = QHBoxLayout()
        var_hdr.setSpacing(6)
        var_lbl = QLabel("Insert Variable")
        var_lbl.setObjectName("FieldLabel")
        var_hint = QLabel("Click a chip to insert at cursor")
        var_hint.setObjectName("MetaText")
        var_hdr.addWidget(var_lbl)
        var_hdr.addStretch(1)
        var_hdr.addWidget(var_hint)
        ml.addLayout(var_hdr)

        chips_host = QWidget()
        chips_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        chips_flow = FlowLayout(chips_host, margin=0, h_spacing=6, v_spacing=6)
        self._var_buttons: dict[str, QPushButton] = {}
        for var_name in SUPPORTED_VARIABLES:
            vbtn = QPushButton(f"{{{{ {var_name} }}}}")
            vbtn.setObjectName("VarChipBtn")
            vbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            vbtn.clicked.connect(
                lambda _checked=False, vn=var_name: self._insert_variable(vn)
            )
            self._var_buttons[var_name] = vbtn
            chips_flow.addWidget(vbtn)
        ml.addWidget(chips_host)

        # Code Editor section
        body_hdr = QHBoxLayout()
        body_hdr.setSpacing(6)
        body_lbl = QLabel("Template Body (Jinja2)")
        body_lbl.setObjectName("FieldLabel")
        self._editor_stats_lbl = QLabel("0 chars · 1 line")
        self._editor_stats_lbl.setObjectName("MetaText")
        body_hdr.addWidget(body_lbl)
        body_hdr.addStretch(1)
        body_hdr.addWidget(self._editor_stats_lbl)
        ml.addLayout(body_hdr)

        self._editor = QPlainTextEdit()
        self._editor.setObjectName("TemplateCodeEditor")
        self._editor.setMinimumHeight(140)
        self._editor.setPlaceholderText(
            "Write your Jinja2 description template using {{ title }}, {{ clean_title }}, {{ srt }}, etc..."
        )
        self._editor.textChanged.connect(self._on_editor_text_changed)
        ml.addWidget(self._editor, 1)

        mid_scroll.setWidget(mid_host)
        mid_outer.addWidget(mid_scroll, 1)

        # Pinned footer validation + explicit mode-aware CTAs (always visible)
        mid_outer.addWidget(make_divider())
        footer_host = QWidget()
        footer = QHBoxLayout(footer_host)
        footer.setContentsMargins(16, 10, 16, 12)
        footer.setSpacing(8)
        self._validation_label = QLabel("")
        self._validation_label.setWordWrap(True)
        self._validation_label.setStyleSheet("font-size: 11px; color: #38C998;")
        footer.addWidget(self._validation_label, 1)

        self._cancel_new_btn = QPushButton("Cancel")
        self._cancel_new_btn.setObjectName("GhostButton")
        self._cancel_new_btn.clicked.connect(self._cancel_new_template)
        self._cancel_new_btn.setVisible(False)
        footer.addWidget(self._cancel_new_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self._revert_btn = QPushButton("Revert")
        self._revert_btn.setObjectName("GhostButton")
        self._revert_btn.setToolTip("Discard unsaved edits and restore the last saved template.")
        self._revert_btn.clicked.connect(self._revert_changes)
        self._revert_btn.setEnabled(False)
        footer.addWidget(self._revert_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self._save_as_new_btn = QPushButton("Save as New…")
        self._save_as_new_btn.setObjectName("SecondaryButton")
        self._save_as_new_btn.setIcon(make_icon("copy", "#CBD5E1", 13))
        self._save_as_new_btn.setToolTip("Create a brand-new template from the current editor without overwriting this one.")
        self._save_as_new_btn.clicked.connect(self._save_as_new)
        footer.addWidget(self._save_as_new_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self._save_btn = QPushButton("Save Changes")
        self._save_btn.setObjectName("PrimaryButton")
        self._save_btn.setIcon(make_icon("save", "#FFFFFF", 14))
        self._save_btn.clicked.connect(self._save_current)
        footer.addWidget(self._save_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        mid_outer.addWidget(footer_host)
        splitter.addWidget(mid_card)

        # ------------------------------------------------------------------
        # Right Pane: Live Rendered Preview + Version History
        # ------------------------------------------------------------------
        right_split = QSplitter(Qt.Orientation.Vertical)
        right_split.setObjectName("DescRightSplitter")
        right_split.setChildrenCollapsible(False)
        right_split.setMinimumWidth(280)

        preview_card = QFrame()
        preview_card.setObjectName("DescCard")
        pl = QVBoxLayout(preview_card)
        pl.setContentsMargins(14, 12, 14, 12)
        pl.setSpacing(6)

        pv_hdr = QHBoxLayout()
        pv_hdr.setSpacing(8)
        pv_title = QLabel("Live Preview")
        pv_title.setObjectName("SectionTitle")
        pv_ctx_chip = QLabel("Sample")
        pv_ctx_chip.setObjectName("ChipBadge")
        self._preview_chars_lbl = QLabel("0 / 5,000 chars")
        self._preview_chars_lbl.setObjectName("MetaText")
        pv_hdr.addWidget(pv_title)
        pv_hdr.addWidget(pv_ctx_chip, 0, Qt.AlignmentFlag.AlignVCenter)
        pv_hdr.addStretch(1)
        pv_hdr.addWidget(self._preview_chars_lbl)
        pl.addLayout(pv_hdr)

        pv_sub = QLabel("Sample: 龙飘飘 - Midnight Starlight · SRT & Lyrics")
        pv_sub.setObjectName("MetaText")
        pl.addWidget(pv_sub)

        self._preview = QPlainTextEdit()
        self._preview.setObjectName("TemplatePreviewBox")
        self._preview.setReadOnly(True)
        pl.addWidget(self._preview, 1)
        right_split.addWidget(preview_card)

        hist_card = QFrame()
        hist_card.setObjectName("DescCard")
        hl = QVBoxLayout(hist_card)
        hl.setContentsMargins(14, 12, 14, 12)
        hl.setSpacing(6)

        vh_hdr = QHBoxLayout()
        vh_hdr.setSpacing(8)
        vh_title = QLabel("Version History")
        vh_title.setObjectName("SectionTitle")
        self._versions_count_badge = QLabel("0")
        self._versions_count_badge.setObjectName("ChipBadge")
        vh_hdr.addWidget(vh_title)
        vh_hdr.addWidget(self._versions_count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        vh_hdr.addStretch(1)
        hl.addLayout(vh_hdr)

        vh_sub = QLabel("Click any saved version to load it into the editor")
        vh_sub.setObjectName("MetaText")
        hl.addWidget(vh_sub)

        self._versions_list = QListWidget()
        self._versions_list.setObjectName("VersionList")
        self._versions_list.itemClicked.connect(self._on_version_clicked)
        hl.addWidget(self._versions_list, 1)
        right_split.addWidget(hist_card)
        right_split.setSizes([380, 210])

        splitter.addWidget(right_split)
        splitter.setSizes([275, 595, 360])
        root.addWidget(splitter, 1)

        self._saved_snapshot = self._current_form_state()
        self._update_action_buttons()

    # ------------------------------------------------------------------
    # Refresh & Data Loading
    # ------------------------------------------------------------------
    def refresh(self) -> None:
        self._core.call_async("LIST_CHANNELS", {}, on_success=self._set_channels)
        self._core.call_async("LIST_DESCRIPTION_TEMPLATES", {}, on_success=self._set_templates)

    def refresh_with_guard(self) -> None:
        if not self._confirm_discard_if_dirty():
            return
        self.refresh()

    def _set_channels(self, res: dict[str, Any]) -> None:
        self._channels = list(res.get("channels") or [])
        self._channel_names = {str(ch["id"]): str(ch["name"]) for ch in self._channels}

        cur_data = self._channel.currentData()
        cur_scope = self._scope_filter.currentData()

        self._loading_form = True
        try:
            self._channel.blockSignals(True)
            self._channel.clear()
            self._channel.addItem(tr("Global (All Channels)"), None)
            for ch in self._channels:
                self._channel.addItem(ch["name"], ch["id"])
            if cur_data is not None:
                idx = self._channel.findData(cur_data)
                if idx >= 0:
                    self._channel.setCurrentIndex(idx)
            self._channel.blockSignals(False)

            self._scope_filter.blockSignals(True)
            self._scope_filter.clear()
            self._scope_filter.addItem(tr("All Scopes"), "__all__")
            self._scope_filter.addItem(tr("Global Only"), "__global__")
            for ch in self._channels:
                self._scope_filter.addItem(ch["name"], str(ch["id"]))
            if cur_scope is not None:
                sidx = self._scope_filter.findData(cur_scope)
                if sidx >= 0:
                    self._scope_filter.setCurrentIndex(sidx)
            self._scope_filter.blockSignals(False)
        finally:
            self._loading_form = False

        if self._templates:
            self._apply_list_filter(preserve_selection=True, reload_editor=False)

    def _set_templates(self, res: dict[str, Any]) -> None:
        self._templates = list(res.get("templates") or [])
        count = len(self._templates)
        self._lib_count_lbl.setText(str(count))
        if self._on_count_changed is not None:
            self._on_count_changed(count)
        self._apply_list_filter(preserve_selection=True, reload_editor=not self._in_new_mode)

    # ------------------------------------------------------------------
    # Form State & Dirty Tracking
    # ------------------------------------------------------------------
    def _current_form_state(self) -> dict[str, Any]:
        return {
            "name": self._name.text().strip(),
            "category": self._category.currentText().strip() or "General",
            "description": self._desc.text().strip(),
            "content": self._editor.toPlainText(),
            "is_default": bool(self._is_default.isChecked()),
            "channel_id": self._channel.currentData(),
        }

    def _is_dirty(self) -> bool:
        if not self._saved_snapshot:
            return False
        return self._current_form_state() != self._saved_snapshot

    def _on_default_toggled(self, checked: bool) -> None:
        self._default_badge.setVisible(bool(checked))
        self._on_form_field_changed()

    def _on_form_field_changed(self, *_args: Any) -> None:
        if self._loading_form:
            return
        self._update_action_buttons()

    def _on_editor_text_changed(self) -> None:
        self._live_validate_and_preview()
        if not self._loading_form:
            self._loaded_version_number = None
            self._update_action_buttons()

    def _update_action_buttons(self) -> None:
        dirty = self._is_dirty()
        self._dirty_badge.setVisible(dirty)

        if self._current_id is None:
            # New Template mode
            self._editor_mode_lbl.setText(tr("New Template"))
            self._version_badge.setText(tr("Draft"))
            self._cancel_new_btn.setVisible(True)
            self._revert_btn.setVisible(False)
            self._save_as_new_btn.setVisible(False)
            self._save_btn.setText(tr("Create Template"))
            self._save_btn.setEnabled(True)
            self._dup_btn.setEnabled(False)
            self._del_btn.setEnabled(False)
        else:
            # Edit Template mode
            self._editor_mode_lbl.setText(tr("Edit Template"))
            self._cancel_new_btn.setVisible(False)
            self._revert_btn.setVisible(True)
            self._revert_btn.setEnabled(dirty)
            self._save_as_new_btn.setVisible(True)
            self._save_btn.setText(tr("Save Changes"))
            self._save_btn.setEnabled(dirty)
            self._dup_btn.setEnabled(True)
            self._del_btn.setEnabled(True)

    def _confirm_discard_if_dirty(self) -> bool:
        if not self._is_dirty():
            return True
        reply = QMessageBox.question(
            self,
            tr("Unsaved Changes"),
            tr("You have unsaved changes in the template editor. Discard them and continue?"),
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return reply == QMessageBox.StandardButton.Discard

    # ------------------------------------------------------------------
    # Filtering & Selection
    # ------------------------------------------------------------------
    def _on_filter_changed(self, *_args: Any) -> None:
        if self._loading_form:
            return
        self._apply_list_filter(preserve_selection=True, reload_editor=False)

    def _apply_list_filter(
        self,
        *,
        preserve_selection: bool = False,
        reload_editor: bool = True,
    ) -> None:
        query = self._search_edit.text().strip().lower()
        scope_val = self._scope_filter.currentData()
        target_id = self._current_id if preserve_selection else None

        filtered: list[dict[str, Any]] = []
        for t in self._templates:
            ch_id = t.get("channel_id")
            if scope_val == "__global__" and ch_id is not None:
                continue
            if scope_val not in (None, "__all__", "__global__") and str(ch_id or "") != str(scope_val):
                continue
            if query:
                if (
                    query not in str(t.get("name", "")).lower()
                    and query not in str(t.get("category", "")).lower()
                ):
                    continue
            filtered.append(t)
        self._filtered_templates = filtered

        self._list.blockSignals(True)
        self._list.clear()
        selected_row = -1
        for row_idx, t in enumerate(self._filtered_templates):
            tag = "  ★" if t.get("is_default") else ""
            ch_id = t.get("channel_id")
            scope = self._channel_names.get(str(ch_id), "Channel") if ch_id else "Global"
            item = QListWidgetItem(
                f"{t['name']}{tag}\n{t.get('category', 'General')} · v{t.get('current_version', 1)} · {scope}"
            )
            item.setData(Qt.ItemDataRole.UserRole, t.get("id"))
            self._list.addItem(item)
            if target_id and t.get("id") == target_id:
                selected_row = row_idx

        if not self._in_new_mode and selected_row < 0 and self._filtered_templates and reload_editor:
            selected_row = 0

        if selected_row >= 0:
            self._list.setCurrentRow(selected_row)
        else:
            self._list.setCurrentRow(-1)
            self._list.clearSelection()
        self._list.blockSignals(False)

        if not self._templates:
            self._enter_new_blank_state()
        elif reload_editor and selected_row >= 0:
            self._load_template_into_editor(self._filtered_templates[selected_row])

    def _on_list_row_changed(self, row: int) -> None:
        if not (0 <= row < len(self._filtered_templates)):
            return
        chosen = self._filtered_templates[row]
        if chosen.get("id") == self._current_id and not self._in_new_mode:
            return
        if not self._confirm_discard_if_dirty():
            # Restore previous selection in QListWidget without triggering signal loop
            self._list.blockSignals(True)
            if self._in_new_mode or self._current_id is None:
                self._list.setCurrentRow(-1)
                self._list.clearSelection()
            else:
                prev_row = next(
                    (i for i, t in enumerate(self._filtered_templates) if t.get("id") == self._current_id),
                    -1,
                )
                self._list.setCurrentRow(prev_row)
            self._list.blockSignals(False)
            return
        self._load_template_into_editor(chosen)

    def _on_selected(self, row: int) -> None:
        """Backwards-compatible alias for selecting a template row programmatically."""
        if 0 <= row < len(self._filtered_templates):
            self._load_template_into_editor(self._filtered_templates[row])

    def _load_template_into_editor(self, t: dict[str, Any]) -> None:
        self._in_new_mode = False
        self._current_id = str(t["id"])
        self._last_selected_id = self._current_id
        self._loaded_version_number = None

        self._loading_form = True
        try:
            self._version_badge.setText(f"v{t.get('current_version', 1)}")
            is_def = bool(t.get("is_default", False))
            self._default_badge.setVisible(is_def)

            self._name.setText(t.get("name", ""))
            self._category.setCurrentText(t.get("category", "General"))
            self._desc.setText(t.get("description", ""))
            self._is_default.setChecked(is_def)
            idx = self._channel.findData(t.get("channel_id"))
            self._channel.setCurrentIndex(idx if idx >= 0 else 0)
            self._apply_raw_content(t.get("content", ""))
        finally:
            self._loading_form = False

        self._saved_snapshot = self._current_form_state()
        self._update_action_buttons()
        self._core.call_async(
            "LIST_TEMPLATE_VERSIONS",
            {"template_id": t["id"]},
            on_success=self._render_versions,
        )

    def _on_version_clicked(self, item: QListWidgetItem) -> None:
        if self._loaded_version_number is None and not self._confirm_discard_if_dirty():
            return
        ver_data = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(ver_data, dict):
            content = str(ver_data.get("content") or "")
            ver_num = int(ver_data.get("version_number") or 1)
        else:
            content = str(ver_data or "")
            ver_num = 1

        self._loading_form = True
        try:
            self._editor.setPlainText(content)
        finally:
            self._loading_form = False
        self._loaded_version_number = ver_num
        self._live_validate_and_preview()
        self._update_action_buttons()
        self._validation_label.setStyleSheet("font-size: 11px; color: #F0AD55;")
        self._validation_label.setText(
            tr(f"Loaded v{ver_num} into editor — click 'Save Changes' to restore as a new version, or 'Revert' to cancel.")
        )

    def _apply_raw_content(self, raw_content: str) -> None:
        self._editor.setPlainText(raw_content)

    def _render_versions(self, res: dict[str, Any]) -> None:
        versions = list(res.get("versions") or [])
        self._versions_list.clear()
        self._versions_count_badge.setText(str(len(versions)))
        for v in versions:
            it = QListWidgetItem(f"v{v['version_number']} · {str(v['created_at'])[:19]}")
            it.setData(
                Qt.ItemDataRole.UserRole,
                {"version_number": v.get("version_number", 1), "content": v.get("content", "")},
            )
            self._versions_list.addItem(it)

    def _insert_variable(self, var_name: str) -> None:
        self._editor.insertPlainText(f"{{{{ {var_name} }}}}")
        self._editor.setFocus()

    # ------------------------------------------------------------------
    # Live Validation & Preview
    # ------------------------------------------------------------------
    def _sample_context(self) -> TemplateContext:
        sample_p1 = "龙飘飘"
        sample_p2 = " - "
        sample_prefix = f"{sample_p1}{sample_p2}"
        sample_suffix = " [Original Music Video]"
        sample_title = f"{sample_prefix}Midnight Starlight (夜晚的星光){sample_suffix}"
        return TemplateContext(
            title=sample_title,
            clean_title=compute_clean_title(
                sample_title,
                fixed_prefix=sample_prefix,
                fixed_suffix=sample_suffix,
            ),
            fixed_prefix=sample_prefix,
            fixed_prefix_01=sample_p1,
            fixed_prefix_02=sample_p2,
            fixed_suffix=sample_suffix,
            srt="Line 1 from SRT subtitle\nLine 2 from SRT subtitle",
            filename="001.mp4",
            channel_name="Demo Music Channel",
            year="2026",
        )

    def _live_validate_and_preview(self) -> None:
        src = self._editor.toPlainText()
        line_cnt = max(1, src.count("\n") + 1) if src else 1
        self._editor_stats_lbl.setText(tr(f"{len(src)} chars · {line_cnt} lines"))

        if not src.strip():
            self._status_badge.set_state("Empty", "warning")
            self._validation_label.setStyleSheet("font-size: 11px; color: #F0AD55;")
            self._validation_label.setText(tr("Template content cannot be empty."))
            self._preview.clear()
            self._preview_chars_lbl.setText(tr("0 / 5,000 chars"))
            return

        ctx = self._sample_context()
        res = self._workers.inspect_template(src, ctx)
        if not res.is_valid:
            self._status_badge.set_state("Syntax Error", "error")
            self._validation_label.setStyleSheet("font-size: 11px; color: #F16D75;")
            self._validation_label.setText(tr(f"Validation Error: {res.syntax_error}"))
            self._preview.clear()
            self._preview_chars_lbl.setText(tr("0 / 5,000 chars"))
            return

        self._status_badge.set_state("Valid Jinja2", "ready")
        self._validation_label.setStyleSheet("font-size: 11px; color: #38C998;")
        self._validation_label.setText(
            tr(f"Valid Jinja2 template · Variables: {', '.join(res.referenced_variables) or 'none'}")
        )
        try:
            rendered = self._workers.render_template(src, ctx)
            self._preview.setPlainText(rendered)
            pv_len = len(rendered)
            self._preview_chars_lbl.setText(tr(f"{pv_len:,} / 5,000 chars"))
            self._preview_chars_lbl.setStyleSheet(
                "font-size: 11px; color: #F0AD55;"
                if pv_len > 5000
                else "font-size: 11px; color: #758398;"
            )
        except Exception as exc:
            self._status_badge.set_state("Render Error", "error")
            self._validation_label.setStyleSheet("font-size: 11px; color: #F16D75;")
            self._validation_label.setText(str(exc))

    # ------------------------------------------------------------------
    # New / Save / Save as New / Overwrite / Revert / Duplicate / Delete
    # ------------------------------------------------------------------
    def _enter_new_blank_state(self) -> None:
        self._in_new_mode = True
        self._current_id = None
        self._loaded_version_number = None

        self._list.blockSignals(True)
        self._list.setCurrentRow(-1)
        self._list.clearSelection()
        self._list.blockSignals(False)

        self._loading_form = True
        try:
            self._default_badge.setVisible(False)
            self._name.clear()
            self._category.setCurrentText("General")
            self._channel.setCurrentIndex(0)
            self._desc.clear()
            self._is_default.setChecked(False)
            self._editor.setPlainText(_DEFAULT_NEW_TEMPLATE_BODY)
            self._versions_list.clear()
            self._versions_count_badge.setText("0")
        finally:
            self._loading_form = False

        self._saved_snapshot = self._current_form_state()
        self._update_action_buttons()
        self._name.setFocus()

    def _new_blank(self) -> None:
        if not self._confirm_discard_if_dirty():
            return
        self._enter_new_blank_state()

    def _cancel_new_template(self) -> None:
        if not self._confirm_discard_if_dirty():
            return
        self._in_new_mode = False
        target = next(
            (t for t in self._templates if str(t.get("id")) == str(self._last_selected_id or "")),
            self._templates[0] if self._templates else None,
        )
        if target is not None:
            self._current_id = str(target["id"])
            self._apply_list_filter(preserve_selection=True, reload_editor=True)
        else:
            self._enter_new_blank_state()

    def _revert_changes(self) -> None:
        if not self._current_id:
            return
        existing = next(
            (t for t in self._templates if str(t.get("id")) == str(self._current_id)),
            None,
        )
        if existing is not None:
            self._load_template_into_editor(existing)
            self._notify("Reverted unsaved template changes.")

    def _find_template_by_name(
        self, name: str, *, exclude_id: str | None = None
    ) -> dict[str, Any] | None:
        target = name.strip().lower()
        if not target:
            return None
        for t in self._templates:
            if exclude_id and str(t.get("id")) == str(exclude_id):
                continue
            if str(t.get("name") or "").strip().lower() == target:
                return t
        return None

    def _prompt_overwrite_existing(self, existing: dict[str, Any]) -> bool:
        ex_name = str(existing.get("name") or "")
        ex_ver = int(existing.get("current_version") or 1)
        ch_id = existing.get("channel_id")
        scope = self._channel_names.get(str(ch_id), "Channel") if ch_id else tr("Global")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr("Template Already Exists"))
        box.setText(
            tr(
                f"A template named '{ex_name}' (v{ex_ver} · {scope}) already exists.\n\n"
                "Do you want to overwrite it and record a new version?"
            )
        )
        overwrite_btn = box.addButton(tr("Overwrite Existing"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        return box.clickedButton() is overwrite_btn

    def _validate_before_save(self, name: str, src: str) -> bool:
        if not name:
            self._notify("Template name is required.", True)
            self._name.setFocus()
            return False
        if not src.strip():
            self._notify("Template content cannot be empty.", True)
            self._editor.setFocus()
            return False
        check = self._workers.inspect_template(src)
        if not check.is_valid:
            self._notify(f"Fix template before saving: {check.syntax_error}", True)
            return False
        return True

    def _build_payload(self, name: str) -> dict[str, Any]:
        return {
            "name": name,
            "category": self._category.currentText().strip() or "General",
            "description": self._desc.text().strip(),
            "content": self._editor.toPlainText(),
            "is_default": self._is_default.isChecked(),
            "channel_id": self._channel.currentData(),
        }

    def _save_current(self) -> None:
        name = self._name.text().strip()
        src = self._editor.toPlainText()
        if not self._validate_before_save(name, src):
            return
        payload = self._build_payload(name)

        if self._current_id:
            if not self._is_dirty():
                self._notify("No unsaved changes to save.")
                return
            collision = self._find_template_by_name(name, exclude_id=self._current_id)
            if collision is not None:
                QMessageBox.warning(
                    self,
                    tr("Template Already Exists"),
                    tr(
                        f"Another template named '{collision['name']}' already exists.\n"
                        "Please choose a different name, or select that template directly to overwrite it."
                    ),
                )
                self._name.setFocus()
                return
            payload["id"] = self._current_id
            self._core.call_async(
                "UPDATE_DESCRIPTION_TEMPLATE",
                payload,
                on_success=self._on_updated_template,
                on_error=lambda err: self._notify(f"Save template failed: {err}", True),
            )
            return

        # New Template mode: check for name collision and offer explicit Overwrite
        existing = self._find_template_by_name(name)
        if existing is not None:
            if not self._prompt_overwrite_existing(existing):
                self._name.setFocus()
                return
            payload["id"] = str(existing["id"])
            self._current_id = str(existing["id"])
            self._in_new_mode = False
            self._core.call_async(
                "UPDATE_DESCRIPTION_TEMPLATE",
                payload,
                on_success=lambda r: self._on_updated_template(
                    r, message="Existing template overwritten (new version recorded)."
                ),
                on_error=lambda err: self._notify(f"Overwrite template failed: {err}", True),
            )
            return

        self._core.call_async(
            "CREATE_DESCRIPTION_TEMPLATE",
            payload,
            on_success=self._on_created_template,
            on_error=lambda err: self._notify(f"Create template failed: {err}", True),
        )

    def _save_as_new(self) -> None:
        src = self._editor.toPlainText()
        if not src.strip():
            self._notify("Template content cannot be empty.", True)
            self._editor.setFocus()
            return
        check = self._workers.inspect_template(src)
        if not check.is_valid:
            self._notify(f"Fix template before saving: {check.syntax_error}", True)
            return

        cur_name = self._name.text().strip()
        orig_name = str(self._saved_snapshot.get("name") or "").strip()
        suggested = cur_name if (cur_name and cur_name.lower() != orig_name.lower()) else f"{cur_name or 'Template'} (Copy)"

        new_name, ok = QInputDialog.getText(
            self,
            tr("Save as New Template"),
            tr("New template name:"),
            text=suggested,
        )
        if not ok:
            return
        new_name = new_name.strip()
        if not new_name:
            self._notify("Template name is required.", True)
            return

        payload = self._build_payload(new_name)
        existing = self._find_template_by_name(new_name)
        if existing is not None:
            if not self._prompt_overwrite_existing(existing):
                return
            payload["id"] = str(existing["id"])
            self._current_id = str(existing["id"])
            self._in_new_mode = False
            self._core.call_async(
                "UPDATE_DESCRIPTION_TEMPLATE",
                payload,
                on_success=lambda r: self._on_updated_template(
                    r, message="Existing template overwritten (new version recorded)."
                ),
                on_error=lambda err: self._notify(f"Overwrite template failed: {err}", True),
            )
            return

        self._core.call_async(
            "CREATE_DESCRIPTION_TEMPLATE",
            payload,
            on_success=self._on_created_template,
            on_error=lambda err: self._notify(f"Create template failed: {err}", True),
        )

    def _on_created_template(self, res: dict[str, Any]) -> None:
        created = res.get("template") or res
        if isinstance(created, dict) and created.get("id"):
            self._current_id = str(created["id"])
            self._last_selected_id = self._current_id
        self._in_new_mode = False
        self._saved_snapshot = self._current_form_state()
        self._update_action_buttons()
        self._notify("Template created.")
        self.refresh()

    def _on_updated_template(
        self,
        res: dict[str, Any],
        *,
        message: str = "Template saved (new version recorded).",
    ) -> None:
        updated = res.get("template") or res
        if isinstance(updated, dict) and updated.get("id"):
            self._current_id = str(updated["id"])
            self._last_selected_id = self._current_id
        self._in_new_mode = False
        self._loaded_version_number = None
        self._saved_snapshot = self._current_form_state()
        self._update_action_buttons()
        self._notify(message)
        self.refresh()

    def _duplicate_current(self) -> None:
        if not self._current_id:
            self._notify("Select a template to duplicate.", True)
            return
        if not self._confirm_discard_if_dirty():
            return
        self._core.call_async(
            "DUPLICATE_DESCRIPTION_TEMPLATE",
            {"id": self._current_id},
            on_success=self._on_duplicated_template,
            on_error=lambda err: self._notify(f"Duplicate failed: {err}", True),
        )

    def _on_duplicated_template(self, res: dict[str, Any]) -> None:
        dup = res.get("template") or res
        if isinstance(dup, dict) and dup.get("id"):
            self._current_id = str(dup["id"])
            self._last_selected_id = self._current_id
        self._in_new_mode = False
        self._notify("Template duplicated.")
        self.refresh()

    def _delete_current(self) -> None:
        if not self._current_id:
            return
        reply = QMessageBox.question(
            self,
            tr("Delete Template"),
            tr(f"Delete template '{self._name.text()}'?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        del_id = self._current_id
        self._current_id = None
        if self._last_selected_id == del_id:
            self._last_selected_id = None
        self._in_new_mode = False
        self._core.call_async(
            "DELETE_DESCRIPTION_TEMPLATE",
            {"id": del_id},
            on_success=lambda _r: (self._notify("Template deleted."), self.refresh()),
            on_error=lambda err: self._notify(f"Delete failed: {err}", True),
        )

    def _export_json(self) -> None:
        target, _ = QFileDialog.getSaveFileName(
            self, "Export Description Templates", "ytbs_templates.json", "JSON (*.json)"
        )
        if not target:
            return
        self._core.call_async(
            "EXPORT_DESCRIPTION_TEMPLATES",
            {},
            on_success=lambda res: (
                Path(target).write_text(
                    self._workers.template_engine.serialize_export_bundle(res.get("templates") or []),
                    encoding="utf-8",
                ),
                self._notify(f"Exported templates to {target}"),
            ),
            on_error=lambda err: self._notify(f"Export failed: {err}", True),
        )

    def _import_json(self) -> None:
        src_path, _ = QFileDialog.getOpenFileName(
            self, "Import Description Templates", "", "JSON (*.json)"
        )
        if not src_path:
            return
        try:
            items = self._workers.template_engine.parse_import_bundle(
                Path(src_path).read_text(encoding="utf-8")
            )
        except Exception as exc:
            self._notify(f"Import validation failed: {exc}", True)
            return
        self._core.call_async(
            "IMPORT_DESCRIPTION_TEMPLATES",
            {"templates": items},
            on_success=lambda res: (
                self._notify(f"Imported {len(res.get('imported') or [])} template(s)."),
                self.refresh(),
            ),
            on_error=lambda err: self._notify(f"Import failed: {err}", True),
        )
