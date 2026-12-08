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
from ui.i18n import tr
from ui.components.quick_upload_widgets import (
    FlowLayout,
    OverrideBadge,
    make_divider,
    make_field_group,
    make_icon,
)
from ytbs_workers.description import (
    SUPPORTED_VARIABLES,
    TemplateContext,
    compute_clean_title,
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
        self._search_edit.textChanged.connect(self._apply_list_filter)
        ll.addWidget(self._search_edit)

        self._list = QListWidget()
        self._list.setObjectName("TemplateList")
        self._list.setWordWrap(True)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.currentRowChanged.connect(self._on_selected)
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
        self._status_badge = OverrideBadge("Valid Jinja2", "ready")

        ed_hdr.addWidget(self._editor_mode_lbl)
        ed_hdr.addWidget(self._version_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        ed_hdr.addWidget(self._default_badge, 0, Qt.AlignmentFlag.AlignVCenter)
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
        self._category = QComboBox()
        self._category.setEditable(True)
        self._category.addItems(["Music", "Classic MV", "Lyrics", "Retro", "Podcast", "General"])

        row1 = QHBoxLayout()
        row1.setSpacing(10)
        row1.addWidget(make_field_group("Template Name *", self._name), 3)
        row1.addWidget(make_field_group("Category", self._category), 2)
        mgl.addLayout(row1)

        self._channel = QComboBox()
        self._channel.setMinimumWidth(0)
        self._desc = QLineEdit()
        self._desc.setPlaceholderText("Optional note describing when to use this template")

        row2 = QHBoxLayout()
        row2.setSpacing(10)
        row2.addWidget(make_field_group("Channel Scope", self._channel), 2)
        row2.addWidget(make_field_group("Notes", self._desc), 3)
        mgl.addLayout(row2)

        self._is_default = QCheckBox("Set as default template")
        self._is_default.toggled.connect(
            lambda checked: self._default_badge.setVisible(bool(checked))
        )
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
        self._editor.textChanged.connect(self._live_validate_and_preview)
        ml.addWidget(self._editor, 1)

        mid_scroll.setWidget(mid_host)
        mid_outer.addWidget(mid_scroll, 1)

        # Pinned footer validation + Primary Save CTA inside mid_card (always visible)
        mid_outer.addWidget(make_divider())
        footer_host = QWidget()
        footer = QHBoxLayout(footer_host)
        footer.setContentsMargins(16, 10, 16, 12)
        footer.setSpacing(10)
        self._validation_label = QLabel("")
        self._validation_label.setWordWrap(True)
        self._validation_label.setStyleSheet("font-size: 11px; color: #38C998;")
        footer.addWidget(self._validation_label, 1)

        save_btn = QPushButton("Validate && Save Template")
        save_btn.setObjectName("PrimaryButton")
        save_btn.setIcon(make_icon("save", "#FFFFFF", 14))
        save_btn.clicked.connect(self._save_current)
        footer.addWidget(save_btn, 0, Qt.AlignmentFlag.AlignVCenter)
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

    def refresh(self) -> None:
        self._core.call_async("LIST_CHANNELS", {}, on_success=self._set_channels)
        self._core.call_async("LIST_DESCRIPTION_TEMPLATES", {}, on_success=self._set_templates)

    def _set_channels(self, res: dict[str, Any]) -> None:
        self._channels = list(res.get("channels") or [])
        self._channel_names = {str(ch["id"]): str(ch["name"]) for ch in self._channels}
        cur_data = self._channel.currentData()
        self._channel.clear()
        self._channel.addItem("Global (All Channels)", None)
        for ch in self._channels:
            self._channel.addItem(ch["name"], ch["id"])
        if cur_data is not None:
            idx = self._channel.findData(cur_data)
            if idx >= 0:
                self._channel.setCurrentIndex(idx)
        if self._templates:
            self._apply_list_filter(preserve_selection=True)

    def _set_templates(self, res: dict[str, Any]) -> None:
        self._templates = list(res.get("templates") or [])
        count = len(self._templates)
        self._lib_count_lbl.setText(str(count))
        if self._on_count_changed is not None:
            self._on_count_changed(count)
        self._apply_list_filter(preserve_selection=True)

    def _apply_list_filter(self, _text: str = "", *, preserve_selection: bool = False) -> None:
        query = self._search_edit.text().strip().lower()
        target_id = self._current_id if preserve_selection else None
        if query:
            self._filtered_templates = [
                t
                for t in self._templates
                if query in str(t.get("name", "")).lower()
                or query in str(t.get("category", "")).lower()
            ]
        else:
            self._filtered_templates = list(self._templates)

        self._list.blockSignals(True)
        self._list.clear()
        selected_row = 0 if self._filtered_templates else -1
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
        self._list.blockSignals(False)

        if selected_row >= 0:
            self._list.setCurrentRow(selected_row)
            self._on_selected(selected_row)

    def _on_selected(self, row: int) -> None:
        if not (0 <= row < len(self._filtered_templates)):
            return
        t = self._filtered_templates[row]
        self._current_id = t["id"]
        self._editor_mode_lbl.setText("Edit Template")
        self._version_badge.setText(f"v{t.get('current_version', 1)}")
        is_def = bool(t.get("is_default", False))
        self._default_badge.setVisible(is_def)
        self._dup_btn.setEnabled(True)
        self._del_btn.setEnabled(True)

        self._name.setText(t.get("name", ""))
        self._category.setCurrentText(t.get("category", "General"))
        self._desc.setText(t.get("description", ""))
        self._is_default.setChecked(is_def)
        idx = self._channel.findData(t.get("channel_id"))
        self._channel.setCurrentIndex(idx if idx >= 0 else 0)
        self._apply_raw_content(t.get("content", ""))
        self._core.call_async(
            "LIST_TEMPLATE_VERSIONS",
            {"template_id": t["id"]},
            on_success=self._render_versions,
        )

    def _on_version_clicked(self, item: QListWidgetItem) -> None:
        self._editor.setPlainText(str(item.data(Qt.ItemDataRole.UserRole) or ""))

    def _apply_raw_content(self, raw_content: str) -> None:
        self._editor.setPlainText(raw_content)

    def _render_versions(self, res: dict[str, Any]) -> None:
        versions = list(res.get("versions") or [])
        self._versions_list.clear()
        self._versions_count_badge.setText(str(len(versions)))
        for v in versions:
            it = QListWidgetItem(f"v{v['version_number']} · {str(v['created_at'])[:19]}")
            it.setData(Qt.ItemDataRole.UserRole, v.get("content", ""))
            self._versions_list.addItem(it)

    def _insert_variable(self, var_name: str) -> None:
        self._editor.insertPlainText(f"{{{{ {var_name} }}}}")
        self._editor.setFocus()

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

    def _new_blank(self) -> None:
        self._current_id = None
        self._list.clearSelection()
        self._editor_mode_lbl.setText(tr("New Template"))
        self._version_badge.setText(tr("Draft"))
        self._default_badge.setVisible(False)
        self._dup_btn.setEnabled(False)
        self._del_btn.setEnabled(False)
        self._name.clear()
        self._desc.clear()
        self._is_default.setChecked(False)
        self._editor.setPlainText(
            "{{ title }}\n\n{% if srt %}\n{{ srt }}\n{% endif %}\n\n{% if channel_name %}\nSubscribe to {{ channel_name }} for more music.\n{% endif %}\n#Music #MV"
        )
        self._versions_list.clear()
        self._versions_count_badge.setText("0")
        self._name.setFocus()

    def _save_current(self) -> None:
        name = self._name.text().strip()
        src = self._editor.toPlainText()
        check = self._workers.inspect_template(src)
        if not name:
            self._notify("Template name is required.", True)
            return
        if not check.is_valid:
            self._notify(f"Fix template before saving: {check.syntax_error}", True)
            return
        payload: dict[str, Any] = {
            "name": name,
            "category": self._category.currentText().strip() or "General",
            "description": self._desc.text().strip(),
            "content": src,
            "is_default": self._is_default.isChecked(),
            "channel_id": self._channel.currentData(),
        }
        if self._current_id:
            payload["id"] = self._current_id
            self._core.call_async(
                "UPDATE_DESCRIPTION_TEMPLATE",
                payload,
                on_success=lambda _r: (self._notify("Template saved (new version recorded)."), self.refresh()),
                on_error=lambda err: self._notify(f"Save template failed: {err}", True),
            )
        else:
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
        self._notify("Template created.")
        self.refresh()

    def _duplicate_current(self) -> None:
        if not self._current_id:
            self._notify("Select a template to duplicate.", True)
            return
        self._core.call_async(
            "DUPLICATE_DESCRIPTION_TEMPLATE",
            {"id": self._current_id},
            on_success=lambda _r: (self._notify("Template duplicated."), self.refresh()),
            on_error=lambda err: self._notify(f"Duplicate failed: {err}", True),
        )

    def _delete_current(self) -> None:
        if not self._current_id:
            return
        reply = QMessageBox.question(
            self,
            "Delete Template",
            f"Delete template '{self._name.text()}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        del_id = self._current_id
        self._current_id = None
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
