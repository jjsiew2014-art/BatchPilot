"""Modal Reuse Details dialog modeled on YouTube Studio, tailored for BatchPilot Presets & Drafts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ui.components.quick_upload_controls import make_video_thumb_placeholder_pixmap
from ui.components.quick_upload_widgets import (
    make_divider,
    make_icon,
    make_rounded_pixmap,
)
from ui.i18n import tr
from ui.pages.quick_upload_helpers import (
    build_history_reuse_config,
    format_rename_rule_summary,
    has_meaningful_rename_rule,
    parse_json_list_field,
)
from ui.styles.theme_manager import is_light_theme


def _mark_self_themed(widget: QWidget) -> None:
    widget.setProperty("_ytbs_self_themed", True)


def _qt_btn_text(text: str) -> str:
    """Escape single '&' so Qt does not treat it as an Alt-key mnemonic accelerator."""
    return str(text or "").replace("&", "&&")


class ReuseDetailsDialog(QDialog):
    """Browse Batch Presets, Session Drafts, and Recent Uploads and selectively apply sections."""

    def __init__(
        self,
        *,
        drafts: list[dict[str, Any]],
        history_tasks: list[dict[str, Any]],
        channels: list[dict[str, Any]],
        description_templates: list[dict[str, Any]],
        current_channel_id: str,
        current_channel_playlists: list[str],
        has_scanned_videos: bool,
        on_delete_draft: Callable[[str], bool] | None = None,
        on_toggle_pin: Callable[[str, bool], dict[str, Any] | None] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._drafts = list(drafts)
        self._history_tasks = list(history_tasks)
        self._channels = list(channels)
        self._channel_names = {str(c.get("id")): str(c.get("name") or "") for c in channels}
        self._tpl_names = {str(t.get("id")): str(t.get("name") or "") for t in description_templates}
        self._current_channel_id = str(current_channel_id or "")
        self._current_channel_playlists = {p.strip().lower() for p in current_channel_playlists if p.strip()}
        self._has_scanned_videos = bool(has_scanned_videos)
        self._on_delete_draft = on_delete_draft
        self._on_toggle_pin = on_toggle_pin

        self._active_tab = "saved"  # "saved" | "history"
        self._selected_source_kind: str = ""  # "preset" | "draft" | "history"
        self._selected_record: dict[str, Any] | None = None
        self._selected_cfg: dict[str, Any] = {}
        self._section_cbs: dict[str, QCheckBox] = {}
        self._section_desc_lbls: dict[str, QLabel] = {}
        self._section_cards: dict[str, QFrame] = {}

        self.setObjectName("ReuseDetailsDialog")
        self.setWindowTitle(tr("Batch Presets"))
        self.resize(960, 660)
        self.setMinimumSize(820, 560)

        self._build_ui()
        self._refresh_list()

    # --- Theme palette helper ---
    def _palette(self) -> dict[str, str]:
        light = is_light_theme()
        return {
            "text": "#0F172A" if light else "#F1F5F9",
            "muted": "#64748B" if light else "#94A3B8",
            "border": "#E2E8F0" if light else "#2A3447",
            "card_bg": "#FFFFFF" if light else "#141B29",
            "soft_bg": "#F8FAFC" if light else "#0F1623",
            "accent": "#4F46E5" if light else "#6366F1",
            "accent_bg": "#EEF2FF" if light else "#1E2240",
            "accent_fg": "#3730A3" if light else "#C7D2FE",
            "warn_bg": "#FFFBEB" if light else "#2B2111",
            "warn_fg": "#B45309" if light else "#FBBF24",
            "warn_bd": "#FDE68A" if light else "#78350F",
            "draft_bg": "#F1F5F9" if light else "#1E293B",
            "draft_fg": "#475569" if light else "#CBD5E1",
            "pin": "#D97706" if light else "#FBBF24",
        }

    def _build_ui(self) -> None:
        pal = self._palette()
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header Bar
        header_bar = QFrame()
        header_bar.setObjectName("QuickHeaderBar")
        hb_lay = QHBoxLayout(header_bar)
        hb_lay.setContentsMargins(18, 12, 18, 12)
        hb_lay.setSpacing(10)

        hdr_icon = QLabel()
        hdr_icon.setFixedSize(32, 32)
        hdr_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hdr_icon.setPixmap(make_icon("copy", pal["accent_fg"], 17).pixmap(17, 17))
        hdr_icon.setStyleSheet(
            f"background: {pal['accent_bg']}; border: 1px solid {pal['border']}; border-radius: 8px;"
        )
        _mark_self_themed(hdr_icon)

        hdr_col = QVBoxLayout()
        hdr_col.setContentsMargins(0, 0, 0, 0)
        hdr_col.setSpacing(2)
        title_lbl = QLabel(tr("Batch Presets"))
        title_lbl.setObjectName("DialogTitle")
        sub_lbl = QLabel(
            tr(
                "Pick a saved category preset, workspace draft, or recent upload — "
                "then choose exactly which settings to apply."
            )
        )
        sub_lbl.setObjectName("MetaText")
        sub_lbl.setWordWrap(True)
        hdr_col.addWidget(title_lbl)
        hdr_col.addWidget(sub_lbl)

        hb_lay.addWidget(hdr_icon, 0, Qt.AlignmentFlag.AlignVCenter)
        hb_lay.addLayout(hdr_col, 1)
        root.addWidget(header_bar)

        # Two-Pane Body
        body = QHBoxLayout()
        body.setContentsMargins(16, 12, 16, 12)
        body.setSpacing(14)

        # === Left Pane: Source Picker ===
        left_card = QFrame()
        left_card.setObjectName("QuickSectionCard")
        left_card.setMinimumWidth(380)
        left_card.setMaximumWidth(430)
        lc_lay = QVBoxLayout(left_card)
        lc_lay.setContentsMargins(12, 12, 12, 12)
        lc_lay.setSpacing(8)

        # Tabs
        tab_row = QHBoxLayout()
        tab_row.setSpacing(6)
        self.tab_saved_btn = QPushButton(_qt_btn_text(tr("Presets & Drafts")))
        self.tab_saved_btn.setCheckable(True)
        self.tab_saved_btn.setChecked(True)
        self.tab_saved_btn.setMinimumHeight(32)
        self.tab_saved_btn.setCursor(Qt.CursorShape.PointingHandCursor)

        self.tab_history_btn = QPushButton(_qt_btn_text(tr("Recent Uploads")))
        self.tab_history_btn.setCheckable(True)
        self.tab_history_btn.setMinimumHeight(32)
        self.tab_history_btn.setCursor(Qt.CursorShape.PointingHandCursor)

        self._tab_group = QButtonGroup(self)
        self._tab_group.setExclusive(True)
        self._tab_group.addButton(self.tab_saved_btn)
        self._tab_group.addButton(self.tab_history_btn)
        tab_row.addWidget(self.tab_saved_btn, 1)
        tab_row.addWidget(self.tab_history_btn, 1)
        lc_lay.addLayout(tab_row)

        # Search + Channel filter
        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText(tr("Search name, category, title..."))
        self.search_edit.setClearButtonEnabled(True)

        self.channel_filter_combo = QComboBox()
        self.channel_filter_combo.addItem(tr("All Channels"), "")
        for c in self._channels:
            self.channel_filter_combo.addItem(str(c.get("name") or ""), str(c.get("id") or ""))
        self.channel_filter_combo.setMinimumWidth(120)
        self.channel_filter_combo.setMaximumWidth(150)

        filter_row.addWidget(self.search_edit, 1)
        filter_row.addWidget(self.channel_filter_combo)
        lc_lay.addLayout(filter_row)

        # Source List
        self.source_list = QListWidget()
        self.source_list.setObjectName("ReuseSourceList")
        self.source_list.setSpacing(4)
        self.source_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.source_list.setStyleSheet(
            f"QListWidget#ReuseSourceList {{ background: {pal['soft_bg']}; "
            f"border: 1px solid {pal['border']}; border-radius: 8px; padding: 4px; }}"
            f"QListWidget#ReuseSourceList::item {{ border: 1px solid transparent; border-radius: 7px; padding: 2px; }}"
            f"QListWidget#ReuseSourceList::item:selected {{ background: {pal['accent_bg']}; "
            f"border: 1px solid {pal['accent']}; }}"
        )
        _mark_self_themed(self.source_list)
        lc_lay.addWidget(self.source_list, 1)

        # Selected Source Actions Row (Pin / Delete for Presets & Drafts)
        self._source_actions_row = QHBoxLayout()
        self._source_actions_row.setSpacing(6)
        self.pin_selected_btn = QPushButton(tr("Pin"))
        self.pin_selected_btn.setObjectName("SecondaryButton")
        self.pin_selected_btn.setIcon(make_icon("sparkles", pal["pin"], 13))
        self.pin_selected_btn.clicked.connect(self._toggle_selected_pin)

        self.delete_selected_btn = QPushButton(tr("Delete"))
        self.delete_selected_btn.setObjectName("DangerGhostButton")
        self.delete_selected_btn.setIcon(make_icon("trash", pal["muted"], 13))
        self.delete_selected_btn.clicked.connect(self._delete_selected_record)

        self._source_actions_row.addWidget(self.pin_selected_btn)
        self._source_actions_row.addWidget(self.delete_selected_btn)
        self._source_actions_row.addStretch(1)
        lc_lay.addLayout(self._source_actions_row)

        body.addWidget(left_card)

        # === Right Pane: Selective Reuse Checklist ===
        right_card = QFrame()
        right_card.setObjectName("QuickSectionCard")
        rc_lay = QVBoxLayout(right_card)
        rc_lay.setContentsMargins(14, 12, 14, 12)
        rc_lay.setSpacing(8)

        rh = QHBoxLayout()
        rh.setSpacing(8)
        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)
        self._detail_title = QLabel(tr("Select a preset, draft, or upload"))
        self._detail_title.setStyleSheet(f"font-size: 14px; font-weight: 700; color: {pal['text']};")
        _mark_self_themed(self._detail_title)
        self._detail_meta = QLabel("")
        self._detail_meta.setObjectName("MetaText")
        self._detail_meta.setWordWrap(True)
        title_col.addWidget(self._detail_title)
        title_col.addWidget(self._detail_meta)
        rh.addLayout(title_col, 1)

        self.select_all_btn = QPushButton(tr("Select All"))
        self.select_all_btn.setObjectName("SecondaryButton")
        self.select_all_btn.setMinimumHeight(26)
        self.select_all_btn.clicked.connect(self._select_all_enabled_sections)
        self.clear_all_btn = QPushButton(tr("Clear"))
        self.clear_all_btn.setObjectName("SecondaryButton")
        self.clear_all_btn.setMinimumHeight(26)
        self.clear_all_btn.clicked.connect(self._clear_all_sections)
        rh.addWidget(self.select_all_btn)
        rh.addWidget(self.clear_all_btn)
        rc_lay.addLayout(rh)

        rc_lay.addWidget(make_divider())

        # Scrollable Sections
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        sections_host = QWidget()
        sh_lay = QVBoxLayout(sections_host)
        sh_lay.setContentsMargins(0, 2, 4, 2)
        sh_lay.setSpacing(6)

        section_defs = [
            ("channel", tr("Target Channel")),
            ("title_rules", tr("Batch Title Rename & Chinese Script")),
            ("description", tr("Description")),
            ("playlists", tr("Playlists")),
            ("tags", tr("Tags")),
            ("audience_subtitles_ai", tr("Audience, Subtitles & AI Disclosure")),
            ("visibility_schedule", tr("Visibility & Schedule Strategy")),
            ("auto_upload_cooldown", tr("Auto-Upload & Cooldown")),
            ("folder_items", tr("Restore Folder & Per-Video Overrides")),
        ]
        for key, label in section_defs:
            card = QFrame()
            card.setObjectName("ReuseSectionCard")
            card.setStyleSheet(
                f"QFrame#ReuseSectionCard {{ background: {pal['soft_bg']}; border: 1px solid {pal['border']}; border-radius: 7px; }}"
            )
            _mark_self_themed(card)
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 8, 10, 8)
            cl.setSpacing(4)

            cb = QCheckBox(_qt_btn_text(label))
            cb_font = cb.font()
            cb_font.setPointSizeF(9.5)
            cb_font.setBold(True)
            cb.setFont(cb_font)
            cb.toggled.connect(self._update_apply_state)
            cl.addWidget(cb)

            desc = QLabel("—")
            desc.setWordWrap(True)
            desc.setStyleSheet(
                f"font-size: 11px; color: {pal['muted']}; background: transparent; padding-left: 22px;"
            )
            _mark_self_themed(desc)
            cl.addWidget(desc)

            if key == "tags":
                tag_opts = QWidget()
                _mark_self_themed(tag_opts)
                to_lay = QHBoxLayout(tag_opts)
                to_lay.setContentsMargins(22, 2, 0, 0)
                to_lay.setSpacing(12)
                self.tag_replace_radio = QRadioButton(tr("Replace current tags"))
                self.tag_replace_radio.setChecked(True)
                self.tag_append_radio = QRadioButton(tr("Append to current tags"))
                self._tag_mode_group = QButtonGroup(self)
                self._tag_mode_group.addButton(self.tag_replace_radio)
                self._tag_mode_group.addButton(self.tag_append_radio)
                to_lay.addWidget(self.tag_replace_radio)
                to_lay.addWidget(self.tag_append_radio)
                to_lay.addStretch(1)
                cl.addWidget(tag_opts)

            if key == "description":
                self._hist_desc_mode_wrap = QWidget()
                _mark_self_themed(self._hist_desc_mode_wrap)
                hd_lay = QVBoxLayout(self._hist_desc_mode_wrap)
                hd_lay.setContentsMargins(22, 2, 0, 0)
                hd_lay.setSpacing(4)
                self.hist_desc_template_radio = QRadioButton(tr("Use Description Template"))
                self.hist_desc_text_radio = QRadioButton(tr("Apply exact description text to all videos"))
                self._hist_desc_group = QButtonGroup(self)
                self._hist_desc_group.addButton(self.hist_desc_template_radio)
                self._hist_desc_group.addButton(self.hist_desc_text_radio)
                self.hist_desc_template_radio.setChecked(True)
                self.hist_desc_template_radio.toggled.connect(self._sync_hist_desc_mode_ui)
                hd_lay.addWidget(self.hist_desc_template_radio)
                hd_lay.addWidget(self.hist_desc_text_radio)
                self._hist_desc_mode_wrap.setVisible(False)
                cl.addWidget(self._hist_desc_mode_wrap)

                self._hist_desc_tpl_cb = QCheckBox(_qt_btn_text(tr("Also save as a new Description Template")))
                self._hist_desc_tpl_cb.setVisible(False)
                cl.addWidget(self._hist_desc_tpl_cb)

            if key == "playlists":
                self._pl_warn_lbl = QLabel("")
                self._pl_warn_lbl.setWordWrap(True)
                self._pl_warn_lbl.setStyleSheet(
                    f"font-size: 11px; color: {pal['warn_fg']}; background: {pal['warn_bg']}; "
                    f"border: 1px solid {pal['warn_bd']}; border-radius: 5px; padding: 4px 8px; margin-left: 22px;"
                )
                _mark_self_themed(self._pl_warn_lbl)
                self._pl_warn_lbl.setVisible(False)
                cl.addWidget(self._pl_warn_lbl)

            self._section_cbs[key] = cb
            self._section_desc_lbls[key] = desc
            self._section_cards[key] = card
            sh_lay.addWidget(card)

        sh_lay.addStretch(1)
        scroll.setWidget(sections_host)
        rc_lay.addWidget(scroll, 1)

        body.addWidget(right_card, 1)
        root.addLayout(body, 1)

        # Footer
        footer = QFrame()
        footer.setObjectName("StickyReviewBar")
        ft_lay = QHBoxLayout(footer)
        ft_lay.setContentsMargins(18, 10, 18, 10)
        ft_lay.setSpacing(10)

        self._footer_note = QLabel("")
        self._footer_note.setObjectName("MetaText")
        ft_lay.addWidget(self._footer_note, 1)

        self.cancel_btn = QPushButton(tr("Cancel"))
        self.cancel_btn.setObjectName("SecondaryButton")
        self.cancel_btn.clicked.connect(self.reject)

        self.apply_btn = QPushButton(tr("Apply Selected to Batch"))
        self.apply_btn.setObjectName("PrimaryButton")
        self.apply_btn.setMinimumHeight(34)
        self.apply_btn.setMinimumWidth(180)
        self.apply_btn.clicked.connect(self.accept)

        ft_lay.addWidget(self.cancel_btn)
        ft_lay.addWidget(self.apply_btn)
        root.addWidget(footer)

        # Wire Signals
        self.tab_saved_btn.toggled.connect(self._on_tab_toggled)
        self.search_edit.textChanged.connect(self._refresh_list)
        self.channel_filter_combo.currentIndexChanged.connect(self._refresh_list)
        self.source_list.currentItemChanged.connect(self._on_source_selection_changed)
        self._update_tab_styles()

    def _update_tab_styles(self) -> None:
        pal = self._palette()
        for btn, checked in (
            (self.tab_saved_btn, self._active_tab == "saved"),
            (self.tab_history_btn, self._active_tab == "history"),
        ):
            _mark_self_themed(btn)
            if checked:
                btn.setStyleSheet(
                    f"QPushButton {{ background: {pal['accent_bg']}; border: 1px solid {pal['accent']}; "
                    f"border-radius: 6px; color: {pal['accent_fg']}; font-weight: 600; font-size: 12px; }}"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background: {pal['soft_bg']}; border: 1px solid {pal['border']}; "
                    f"border-radius: 6px; color: {pal['muted']}; font-weight: 500; font-size: 12px; }}"
                )

    def _on_tab_toggled(self) -> None:
        self._active_tab = "saved" if self.tab_saved_btn.isChecked() else "history"
        self._update_tab_styles()
        self._refresh_list()

    def _build_preset_badges_line(self, rec: dict[str, Any], cfg: dict[str, Any]) -> str:
        parts: list[str] = []
        dmode = str(cfg.get("description_mode") or "none")
        if dmode == "template":
            parts.append(tr("Template"))
        elif dmode == "txt":
            parts.append("TXT")
        pls = parse_json_list_field(cfg.get("playlist_names") or cfg.get("playlist_name"))
        if pls:
            parts.append(f"{len(pls)} {tr('Playlist(s)')}")
        tags = parse_json_list_field(cfg.get("tags"))
        if tags:
            parts.append(f"{len(tags)} {tr('Tag(s)')}")
        if has_meaningful_rename_rule(cfg.get("batch_rename_rule")):
            parts.append(tr("Rename Rule"))
        if cfg.get("chinese_script_mode") in ("traditional", "simplified"):
            parts.append(tr("TC") if cfg["chinese_script_mode"] == "traditional" else tr("SC"))
        if str(cfg.get("visibility") or "") == "scheduled":
            parts.append(tr("Scheduled"))
        if cfg.get("auto_upload_enabled") or (
            isinstance(cfg.get("auto_upload_preset"), dict)
            and cfg["auto_upload_preset"].get("mode") in ("daily_time", "next_day_time")
        ):
            parts.append(tr("Auto-Upload"))
        return " · ".join(parts) if parts else tr("Basic settings")

    def _make_saved_row_widget(self, rec: dict[str, Any], cfg: dict[str, Any]) -> QWidget:
        pal = self._palette()
        kind = str(rec.get("kind") or "draft")
        is_preset = kind == "preset"
        is_pinned = bool(rec.get("is_pinned", False))

        w = QWidget()
        w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 7, 8, 7)
        lay.setSpacing(3)

        top = QHBoxLayout()
        top.setSpacing(6)
        badge = QLabel(tr("PRESET") if is_preset else tr("DRAFT"))
        _mark_self_themed(badge)
        if is_preset:
            badge.setStyleSheet(
                f"font-size: 9px; font-weight: 700; color: {pal['accent_fg']}; "
                f"background: {pal['accent_bg']}; border: 1px solid {pal['accent']}; "
                f"border-radius: 4px; padding: 1px 5px;"
            )
        else:
            badge.setStyleSheet(
                f"font-size: 9px; font-weight: 700; color: {pal['draft_fg']}; "
                f"background: {pal['draft_bg']}; border: 1px solid {pal['border']}; "
                f"border-radius: 4px; padding: 1px 5px;"
            )
        top.addWidget(badge)

        cat = str(rec.get("category") or "").strip()
        if is_preset and cat:
            cat_lbl = QLabel(tr(cat))
            cat_lbl.setStyleSheet(f"font-size: 10px; color: {pal['muted']}; background: transparent;")
            _mark_self_themed(cat_lbl)
            top.addWidget(cat_lbl)

        if is_pinned:
            star = QLabel("★")
            star.setStyleSheet(f"font-size: 12px; color: {pal['pin']}; background: transparent;")
            _mark_self_themed(star)
            top.addWidget(star)

        top.addStretch(1)
        use_cnt = int(rec.get("use_count") or 0)
        if is_preset and use_cnt > 0:
            ulbl = QLabel(tr(f"Used {use_cnt}×"))
            ulbl.setStyleSheet(f"font-size: 10px; color: {pal['muted']}; background: transparent;")
            _mark_self_themed(ulbl)
            top.addWidget(ulbl)
        elif not is_preset and str(rec.get("status") or "") == "submitted":
            slbl = QLabel(tr("Submitted"))
            slbl.setStyleSheet(f"font-size: 10px; color: {pal['muted']}; background: transparent;")
            _mark_self_themed(slbl)
            top.addWidget(slbl)
        lay.addLayout(top)

        name_lbl = QLabel(str(rec.get("name") or "Untitled"))
        name_lbl.setStyleSheet(f"font-size: 12.5px; font-weight: 600; color: {pal['text']}; background: transparent;")
        _mark_self_themed(name_lbl)
        lay.addWidget(name_lbl)

        ch_id = str(cfg.get("channel_id") or rec.get("channel_id") or "")
        ch_name = self._channel_names.get(ch_id, "")
        summary = self._build_preset_badges_line(rec, cfg)
        meta = f"{ch_name} · {summary}" if ch_name else summary
        meta_lbl = QLabel(meta)
        meta_lbl.setStyleSheet(f"font-size: 10.5px; color: {pal['muted']}; background: transparent;")
        _mark_self_themed(meta_lbl)
        meta_lbl.setWordWrap(True)
        lay.addWidget(meta_lbl)
        return w

    def _make_history_row_widget(self, task: dict[str, Any]) -> QWidget:
        pal = self._palette()
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(8, 7, 8, 7)
        lay.setSpacing(9)

        th_lbl = QLabel()
        th_lbl.setFixedSize(64, 36)
        th_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tp = str(task.get("thumbnail_file_path") or "").strip()
        if tp and Path(tp).is_file():
            pm = QPixmap(tp)
            if not pm.isNull():
                th_lbl.setPixmap(make_rounded_pixmap(pm, 64, 36, 4.0))
            else:
                th_lbl.setPixmap(make_video_thumb_placeholder_pixmap(64, 36))
        else:
            th_lbl.setPixmap(make_video_thumb_placeholder_pixmap(64, 36))
        lay.addWidget(th_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)
        t_lbl = QLabel(str(task.get("title") or task.get("video_filename") or "Untitled"))
        t_lbl.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {pal['text']}; background: transparent;")
        _mark_self_themed(t_lbl)
        t_lbl.setWordWrap(False)
        ch_name = str(task.get("channel_name") or "")
        vis = str(task.get("visibility") or "private").title()
        ts = str(task.get("completed_at") or task.get("updated_at") or "")[:10]
        m_lbl = QLabel(" · ".join(p for p in [ch_name, vis, ts] if p))
        m_lbl.setStyleSheet(f"font-size: 10.5px; color: {pal['muted']}; background: transparent;")
        _mark_self_themed(m_lbl)
        col.addWidget(t_lbl)
        col.addWidget(m_lbl)
        lay.addLayout(col, 1)
        return w

    def _refresh_list(self) -> None:
        query = self.search_edit.text().strip().lower()
        ch_filter = str(self.channel_filter_combo.currentData() or "")
        prev_id = str(self._selected_record.get("id") or "") if self._selected_record else ""

        self.source_list.clear()
        restore_row = 0

        if self._active_tab == "saved":
            self.pin_selected_btn.setVisible(True)
            self.delete_selected_btn.setVisible(True)
            for rec in self._drafts:
                try:
                    cfg = json.loads(str(rec.get("config_json") or "{}"))
                except Exception:
                    cfg = {}
                rec_ch = str(cfg.get("channel_id") or rec.get("channel_id") or "")
                if ch_filter and rec_ch != ch_filter:
                    continue
                hay = " ".join(
                    [
                        str(rec.get("name") or ""),
                        str(rec.get("category") or ""),
                        str(rec.get("notes") or ""),
                        self._channel_names.get(rec_ch, ""),
                    ]
                ).lower()
                if query and query not in hay:
                    continue

                item = QListWidgetItem(self.source_list)
                item.setData(Qt.ItemDataRole.UserRole, ("saved", rec, cfg))
                row_w = self._make_saved_row_widget(rec, cfg)
                item.setSizeHint(QSize(0, max(66, row_w.sizeHint().height())))
                self.source_list.setItemWidget(item, row_w)
                if prev_id and str(rec.get("id")) == prev_id:
                    restore_row = self.source_list.count() - 1
        else:
            self.pin_selected_btn.setVisible(False)
            self.delete_selected_btn.setVisible(False)
            for task in self._history_tasks:
                t_ch = str(task.get("channel_id") or "")
                if ch_filter and t_ch != ch_filter:
                    continue
                hay = " ".join(
                    [
                        str(task.get("title") or ""),
                        str(task.get("video_filename") or ""),
                        str(task.get("channel_name") or ""),
                    ]
                ).lower()
                if query and query not in hay:
                    continue

                cfg = build_history_reuse_config(task)
                item = QListWidgetItem(self.source_list)
                item.setData(Qt.ItemDataRole.UserRole, ("history", task, cfg))
                row_w = self._make_history_row_widget(task)
                item.setSizeHint(QSize(0, max(54, row_w.sizeHint().height())))
                self.source_list.setItemWidget(item, row_w)
                if prev_id and str(task.get("id")) == prev_id:
                    restore_row = self.source_list.count() - 1

        if self.source_list.count() > 0:
            self.source_list.setCurrentRow(restore_row)
        else:
            self._selected_record = None
            self._selected_source_kind = ""
            self._selected_cfg = {}
            self._populate_detail_sections()

    def _on_source_selection_changed(self, current: QListWidgetItem | None, _prev) -> None:
        if current is None:
            self._selected_record = None
            self._selected_source_kind = ""
            self._selected_cfg = {}
            self._populate_detail_sections()
            return
        src_group, rec, cfg = current.data(Qt.ItemDataRole.UserRole)
        self._selected_record = rec
        self._selected_cfg = cfg if isinstance(cfg, dict) else {}
        if src_group == "history":
            self._selected_source_kind = "history"
        else:
            self._selected_source_kind = "preset" if rec.get("kind") == "preset" else "draft"
        self._populate_detail_sections()

    def _set_section_state(self, key: str, *, enabled: bool, checked: bool, text: str, visible: bool = True) -> None:
        card = self._section_cards[key]
        cb = self._section_cbs[key]
        lbl = self._section_desc_lbls[key]
        card.setVisible(visible)
        cb.setEnabled(enabled)
        cb.blockSignals(True)
        cb.setChecked(checked if enabled and visible else False)
        cb.blockSignals(False)
        lbl.setText(text)

    def _populate_detail_sections(self) -> None:
        rec = self._selected_record
        cfg = self._selected_cfg
        kind = self._selected_source_kind
        has_rec = rec is not None

        self.pin_selected_btn.setEnabled(has_rec and kind == "preset" and self._on_toggle_pin is not None)
        self.delete_selected_btn.setEnabled(has_rec and kind in ("preset", "draft") and self._on_delete_draft is not None)
        if has_rec and kind == "preset":
            self.pin_selected_btn.setText(tr("Unpin") if rec.get("is_pinned") else tr("Pin"))

        if not has_rec:
            self._detail_title.setText(
                tr("No saved presets or drafts yet")
                if self._active_tab == "saved"
                else tr("No recent uploads found")
            )
            self._detail_meta.setText(
                tr("Use Save Preset in Batch Upload to create your first reusable category template.")
                if self._active_tab == "saved"
                else tr("Uploaded videos will appear here for one-click reuse.")
            )
            for k in self._section_cbs:
                self._set_section_state(k, enabled=False, checked=False, text="—", visible=(k != "folder_items"))
            self._hist_desc_mode_wrap.setVisible(False)
            self._hist_desc_tpl_cb.setVisible(False)
            self._pl_warn_lbl.setVisible(False)
            self._update_apply_state()
            return

        if kind == "history":
            self._detail_title.setText(str(rec.get("title") or rec.get("video_filename") or "Upload"))
            self._detail_meta.setText(
                f"{tr('Source')}: {tr('Recent Upload')} · {str(rec.get('channel_name') or '')}"
            )
        else:
            kind_lbl = tr("Batch Preset") if kind == "preset" else tr("Session Draft")
            cat = str(rec.get("category") or "").strip()
            meta_parts = [kind_lbl]
            if kind == "preset" and cat:
                meta_parts.append(tr(cat))
            notes = str(rec.get("notes") or "").strip()
            if notes:
                meta_parts.append(notes)
            self._detail_title.setText(str(rec.get("name") or "Untitled"))
            self._detail_meta.setText(" · ".join(meta_parts))

        # 1. Target Channel
        ch_id = str(cfg.get("channel_id") or rec.get("channel_id") or "")
        ch_name = self._channel_names.get(ch_id, "")
        self._set_section_state(
            "channel",
            enabled=bool(ch_id and ch_name),
            checked=bool(ch_id and ch_name),
            text=ch_name if ch_name else tr("No channel saved"),
        )

        # 2. Title Rename & Chinese Script
        rule = cfg.get("batch_rename_rule")
        zh_mode = str(cfg.get("chinese_script_mode") or "original")
        t_parts: list[str] = []
        rsum = format_rename_rule_summary(rule)
        if rsum:
            t_parts.append(rsum)
        if zh_mode in ("traditional", "simplified"):
            t_parts.append(
                tr("Convert to Traditional Chinese")
                if zh_mode == "traditional"
                else tr("Convert to Simplified Chinese")
            )
        has_title_rules = bool(t_parts)
        self._set_section_state(
            "title_rules",
            enabled=has_title_rules,
            checked=has_title_rules,
            text=" · ".join(t_parts) if has_title_rules else tr("Not saved in this source"),
            visible=(kind != "history"),
        )

        # 3. Description
        dmode = str(cfg.get("description_mode") or "none")
        if kind == "history":
            h_desc = str(cfg.get("history_description_text") or "").strip()
            h_tpl_id = str(cfg.get("template_id") or "").strip()
            h_tpl_name = self._tpl_names.get(h_tpl_id, "") or str(cfg.get("template_name") or "").strip()
            has_valid_tpl = bool(h_tpl_id and h_tpl_id in self._tpl_names)
            preview = (h_desc[:120] + "…") if len(h_desc) > 120 else h_desc
            if has_valid_tpl:
                desc_summary = f"{tr('Template')}: {h_tpl_name}" + (f"\n{preview}" if preview else "")
            else:
                desc_summary = preview if h_desc else tr("Empty description")
            self._set_section_state(
                "description",
                enabled=bool(has_valid_tpl or h_desc),
                checked=bool(has_valid_tpl or h_desc),
                text=desc_summary,
            )
            if has_valid_tpl:
                self.hist_desc_template_radio.setText(
                    _qt_btn_text(tr(f"Use Description Template: {h_tpl_name}"))
                )
                self.hist_desc_template_radio.blockSignals(True)
                self.hist_desc_template_radio.setChecked(True)
                self.hist_desc_template_radio.blockSignals(False)
                self.hist_desc_text_radio.setEnabled(bool(h_desc))
                self._hist_desc_mode_wrap.setVisible(True)
            else:
                self._hist_desc_mode_wrap.setVisible(False)
            self._hist_desc_tpl_cb.setChecked(False)
            self._sync_hist_desc_mode_ui()
        else:
            self._hist_desc_mode_wrap.setVisible(False)
            self._hist_desc_tpl_cb.setVisible(False)
            if dmode == "template":
                tpl_id = str(cfg.get("template_id") or "")
                tpl_name = self._tpl_names.get(tpl_id, tr("Missing template"))
                d_txt = f"{tr('Template')}: {tpl_name}"
            elif dmode == "txt":
                d_txt = tr("Read per-video .txt files")
            else:
                d_txt = tr("No description (blank)")
            self._set_section_state("description", enabled=True, checked=True, text=d_txt)

        # 4. Playlists
        pls = parse_json_list_field(cfg.get("playlist_names") or cfg.get("playlist_name"))
        self._set_section_state(
            "playlists",
            enabled=bool(pls),
            checked=bool(pls),
            text=", ".join(pls) if pls else tr("No playlists saved"),
        )
        self._update_playlist_warning(pls)

        # 5. Tags
        tags = parse_json_list_field(cfg.get("tags"))
        t_preview = ", ".join(tags[:8]) + (f" (+{len(tags) - 8})" if len(tags) > 8 else "")
        self._set_section_state(
            "tags",
            enabled=bool(tags),
            checked=bool(tags),
            text=f"{len(tags)} {tr('tag(s)')}: {t_preview}" if tags else tr("No tags saved"),
        )

        # 6. Audience, Subtitles & AI Disclosure
        aud = tr("Made for kids") if cfg.get("audience") == "made_for_kids" else tr("Not made for kids")
        sub = tr("Subtitles ON") if cfg.get("subtitle_enabled") else tr("Subtitles OFF")
        ac_raw = str(cfg.get("altered_content") or "unset").lower()
        ac_lbl = {"yes": tr("AI Altered: Yes"), "no": tr("AI Altered: No")}.get(ac_raw, tr("AI Altered: Unset"))
        self._set_section_state(
            "audience_subtitles_ai",
            enabled=True,
            checked=True,
            text=f"{aud} · {sub} · {ac_lbl}",
        )

        # 7. Visibility & Schedule Strategy
        vis = str(cfg.get("visibility") or "private").lower()
        if vis == "scheduled":
            strat = str(cfg.get("schedule_date_strategy") or "fixed_dates")
            strat_lbl = {
                "relative_tomorrow": tr("Start tomorrow (+1d)"),
                "relative_today": tr("Start today (+0d)"),
                "relative_offset": tr("Relative offset"),
            }.get(strat, tr("Exact dates (clamped ≥ today)"))
            ft = str(cfg.get("first_time") or "10:00")
            iv = int(cfg.get("interval_minutes") or 120)
            mpd = int(cfg.get("max_per_day") or 4)
            prem = f" · {tr('Premiere')}" if cfg.get("set_as_premiere") else ""
            v_txt = f"{tr('Scheduled')} · {strat_lbl} · {ft}, {iv}m, {mpd}/day{prem}"
        else:
            v_txt = vis.title()
        self._set_section_state("visibility_schedule", enabled=True, checked=True, text=v_txt)

        # 8. Auto-Upload & Cooldown
        au_parts: list[str] = []
        au_spec = cfg.get("auto_upload_preset")
        if isinstance(au_spec, dict) and au_spec.get("mode") in ("daily_time", "next_day_time"):
            m_lbl = tr("Daily") if au_spec["mode"] == "daily_time" else tr("Next day")
            au_parts.append(f"{tr('Auto-Upload')}: {m_lbl} {au_spec.get('local_time', '')}")
        elif cfg.get("auto_upload_enabled"):
            au_parts.append(tr("Auto-Upload: Enabled"))
        elif kind != "history":
            au_parts.append(tr("Auto-Upload: Off"))
        cmin = cfg.get("cooldown_min_sec")
        cmax = cfg.get("cooldown_max_sec")
        if cmin is not None or cmax is not None:
            au_parts.append(f"{tr('Cooldown')}: {cmin if cmin is not None else 5}–{cmax if cmax is not None else 10}s")
        self._set_section_state(
            "auto_upload_cooldown",
            enabled=bool(au_parts),
            checked=bool(au_parts),
            text=" · ".join(au_parts) if au_parts else tr("Not saved in this source"),
        )

        # 9. Folder & Per-Video Overrides (ONLY for Session Drafts!)
        if kind == "draft":
            folder = str(cfg.get("folder_path") or rec.get("folder_path") or "")
            try:
                saved_items = json.loads(str(rec.get("items_json") or "[]"))
            except Exception:
                saved_items = []
            fname = Path(folder).name if folder else tr("No folder")
            self._set_section_state(
                "folder_items",
                enabled=bool(folder or saved_items),
                checked=bool(folder or saved_items),
                text=f"{fname} ({len(saved_items)} {tr('saved video state(s)')})",
                visible=True,
            )
        else:
            self._set_section_state(
                "folder_items",
                enabled=False,
                checked=False,
                text="",
                visible=False,
            )

        self._update_apply_state()

    def _update_playlist_warning(self, playlists: list[str]) -> None:
        if not playlists:
            self._pl_warn_lbl.setVisible(False)
            return
        src_ch = str(self._selected_cfg.get("channel_id") or (self._selected_record or {}).get("channel_id") or "")
        applying_channel = self._section_cbs["channel"].isChecked()
        if (not applying_channel or src_ch != self._current_channel_id) and self._current_channel_playlists:
            missing = [p for p in playlists if p.strip().lower() not in self._current_channel_playlists]
            if missing and not applying_channel:
                self._pl_warn_lbl.setText(
                    tr(
                        f"Note: Not found in current channel's synced playlists: {', '.join(missing[:3])}."
                    )
                )
                self._pl_warn_lbl.setVisible(True)
                return
        self._pl_warn_lbl.setVisible(False)

    def _select_all_enabled_sections(self) -> None:
        for k, cb in self._section_cbs.items():
            if cb.isEnabled() and not self._section_cards[k].isHidden():
                cb.setChecked(True)

    def _clear_all_sections(self) -> None:
        for cb in self._section_cbs.values():
            cb.setChecked(False)

    def _update_apply_state(self) -> None:
        if "playlists" in self._section_cbs and self._selected_record is not None:
            pls = parse_json_list_field(
                self._selected_cfg.get("playlist_names") or self._selected_cfg.get("playlist_name")
            )
            self._update_playlist_warning(pls)

        checked = [
            k for k, cb in self._section_cbs.items()
            if cb.isChecked() and not self._section_cards[k].isHidden()
        ]
        self.apply_btn.setEnabled(bool(self._selected_record) and bool(checked))

        if "folder_items" in checked:
            self._footer_note.setText(tr("Draft folder & per-video overrides will be restored."))
        elif self._has_scanned_videos:
            self._footer_note.setText(tr("Your currently scanned videos will be kept."))
        else:
            self._footer_note.setText(tr("Settings will be applied to Batch Upload."))

    def _toggle_selected_pin(self) -> None:
        rec = self._selected_record
        if not rec or not self._on_toggle_pin:
            return
        new_pin = not bool(rec.get("is_pinned", False))
        updated = self._on_toggle_pin(str(rec["id"]), new_pin)
        if updated:
            for i, d in enumerate(self._drafts):
                if str(d.get("id")) == str(updated.get("id")):
                    self._drafts[i] = updated
                    break
            # Re-sort pinned presets first, then most recently used/updated
            self._drafts.sort(
                key=lambda d: (
                    0 if d.get("kind") == "preset" else 1,
                    0 if d.get("is_pinned") else 1,
                )
            )
            self._refresh_list()

    def _delete_selected_record(self) -> None:
        rec = self._selected_record
        if not rec or not self._on_delete_draft:
            return
        ans = QMessageBox.question(
            self,
            tr("Delete Saved Item"),
            tr(f'Delete "{rec.get("name") or ""}"? This cannot be undone.'),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        did = str(rec["id"])
        if self._on_delete_draft(did):
            self._drafts = [d for d in self._drafts if str(d.get("id")) != did]
            self._selected_record = None
            self._refresh_list()

    # --- Public Result Accessors ---
    def selected_source_kind(self) -> str:
        return self._selected_source_kind

    def selected_record(self) -> dict[str, Any] | None:
        return self._selected_record

    def selected_config(self) -> dict[str, Any]:
        return dict(self._selected_cfg)

    def selected_sections(self) -> set[str]:
        return {
            k for k, cb in self._section_cbs.items()
            if cb.isChecked() and not self._section_cards[k].isHidden()
        }

    def tag_merge_mode(self) -> str:
        return "append" if self.tag_append_radio.isChecked() else "replace"

    def _sync_hist_desc_mode_ui(self) -> None:
        if self._selected_source_kind != "history":
            self._hist_desc_tpl_cb.setVisible(False)
            return
        h_desc = str(self._selected_cfg.get("history_description_text") or "").strip()
        using_tpl = (not self._hist_desc_mode_wrap.isHidden()) and self.hist_desc_template_radio.isChecked()
        self._hist_desc_tpl_cb.setVisible(bool(h_desc) and not using_tpl)

    def history_description_mode(self) -> str:
        """Return 'template' if the user chose the history record's Description Template, else 'text'."""
        if (
            self._selected_source_kind == "history"
            and not self._hist_desc_mode_wrap.isHidden()
            and self.hist_desc_template_radio.isChecked()
        ):
            return "template"
        return "text"

    def save_history_desc_as_template(self) -> bool:
        return bool(not self._hist_desc_tpl_cb.isHidden() and self._hist_desc_tpl_cb.isChecked())
