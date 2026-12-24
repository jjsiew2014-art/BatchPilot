"""Modal dialog for saving a Batch Preset (reusable template) or Session Draft."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ui.components.quick_upload_widgets import (
    make_divider,
    make_field_group,
    make_icon,
)
from ui.i18n import tr
from ui.pages.quick_upload_helpers import (
    PRESET_CATEGORIES,
    format_rename_rule_summary,
)
from ui.styles.theme_manager import is_light_theme


def _mark_self_themed(widget: QWidget) -> None:
    widget.setProperty("_ytbs_self_themed", True)


class SavePresetDialog(QDialog):
    """Save current Batch Upload settings as a reusable Category Preset or a Session Draft."""

    def __init__(
        self,
        *,
        cfg: Any,
        channel_name: str,
        template_name: str,
        rename_rule: dict[str, Any] | None,
        chinese_script_mode: str,
        items_count: int,
        overrides_count: int,
        active_preset: dict[str, Any] | None = None,
        active_draft: dict[str, Any] | None = None,
        default_kind: str = "preset",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._cfg = cfg
        self._channel_name = channel_name
        self._template_name = template_name
        self._rename_rule = rename_rule
        self._zh_mode = chinese_script_mode or "original"
        self._items_count = int(items_count)
        self._overrides_count = int(overrides_count)
        self._active_preset = active_preset
        self._active_draft = active_draft
        self._kind = "draft" if default_kind == "draft" else "preset"

        self.setObjectName("SavePresetDialog")
        self.setWindowTitle(tr("Save Batch Preset or Draft"))
        self.resize(580, 650)
        self.setMinimumSize(500, 520)

        light = is_light_theme()
        accent_bg = "#EEF2FF" if light else "#1E2240"
        accent_fg = "#4338CA" if light else "#C7D2FE"
        border_col = "#E2E8F0" if light else "#2A3447"
        muted_col = "#64748B" if light else "#94A3B8"
        text_col = "#0F172A" if light else "#F1F5F9"
        pill_bg = "#F1F5F9" if light else "#1A2332"

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header
        header_bar = QFrame()
        header_bar.setObjectName("QuickHeaderBar")
        hb_lay = QHBoxLayout(header_bar)
        hb_lay.setContentsMargins(18, 12, 18, 12)
        hb_lay.setSpacing(10)

        hdr_icon = QLabel()
        hdr_icon.setFixedSize(30, 30)
        hdr_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hdr_icon.setPixmap(make_icon("save", accent_fg, 16).pixmap(16, 16))
        hdr_icon.setStyleSheet(
            f"background: {accent_bg}; border: 1px solid {border_col}; border-radius: 8px;"
        )
        _mark_self_themed(hdr_icon)

        hdr_col = QVBoxLayout()
        hdr_col.setContentsMargins(0, 0, 0, 0)
        hdr_col.setSpacing(2)
        title_lbl = QLabel(tr("Save Batch Preset or Draft"))
        title_lbl.setObjectName("DialogTitle")
        sub_lbl = QLabel(
            tr("Save reusable category settings for future batches, or snapshot this workspace.")
        )
        sub_lbl.setObjectName("MetaText")
        sub_lbl.setWordWrap(True)
        hdr_col.addWidget(title_lbl)
        hdr_col.addWidget(sub_lbl)

        hb_lay.addWidget(hdr_icon, 0, Qt.AlignmentFlag.AlignVCenter)
        hb_lay.addLayout(hdr_col, 1)
        root.addWidget(header_bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll_host = QWidget()
        body = QVBoxLayout(scroll_host)
        body.setContentsMargins(16, 14, 16, 12)
        body.setSpacing(12)

        # Mode Selector Card
        mode_card = QFrame()
        mode_card.setObjectName("QuickSectionCard")
        mc_lay = QVBoxLayout(mode_card)
        mc_lay.setContentsMargins(14, 12, 14, 12)
        mc_lay.setSpacing(8)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(8)
        self.mode_preset_btn = QPushButton(tr("Batch Preset (Reusable)"))
        self.mode_preset_btn.setCheckable(True)
        self.mode_preset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mode_preset_btn.setMinimumHeight(34)

        self.mode_draft_btn = QPushButton(tr("Session Draft (Workspace Snapshot)"))
        self.mode_draft_btn.setCheckable(True)
        self.mode_draft_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mode_draft_btn.setMinimumHeight(34)

        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        self._mode_group.addButton(self.mode_preset_btn)
        self._mode_group.addButton(self.mode_draft_btn)
        mode_row.addWidget(self.mode_preset_btn, 1)
        mode_row.addWidget(self.mode_draft_btn, 1)
        mc_lay.addLayout(mode_row)

        self._mode_desc = QLabel("")
        self._mode_desc.setObjectName("MetaText")
        self._mode_desc.setWordWrap(True)
        mc_lay.addWidget(self._mode_desc)
        body.addWidget(mode_card)

        # Metadata Form Card
        meta_card = QFrame()
        meta_card.setObjectName("QuickSectionCard")
        fc_lay = QVBoxLayout(meta_card)
        fc_lay.setContentsMargins(14, 12, 14, 12)
        fc_lay.setSpacing(10)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(10)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(tr("e.g., Lo-fi Rain Music, Daily Shorts..."))

        self.category_combo = QComboBox()
        self.category_combo.setEditable(True)
        for cat in PRESET_CATEGORIES:
            self.category_combo.addItem(tr(cat), cat)

        grid.addWidget(make_field_group(tr("Name"), self.name_edit), 0, 0, 1, 1)
        grid.addWidget(make_field_group(tr("Category"), self.category_combo), 0, 1, 1, 1)
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 2)
        fc_lay.addLayout(grid)

        self.notes_edit = QLineEdit()
        self.notes_edit.setPlaceholderText(tr("Optional notes (e.g., best for 4K ambient videos)"))
        fc_lay.addWidget(make_field_group(tr("Notes"), self.notes_edit))

        self.pin_cb = QCheckBox(tr("Pin to top of Batch Presets"))
        fc_lay.addWidget(self.pin_cb)

        # Save Target (New vs Update Existing) — prevents accidental overwrites!
        self._target_wrap = QWidget()
        tw_lay = QVBoxLayout(self._target_wrap)
        tw_lay.setContentsMargins(0, 4, 0, 0)
        tw_lay.setSpacing(4)
        tw_lay.addWidget(make_divider())
        self._target_lbl = QLabel(tr("Save Target"))
        self._target_lbl.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {muted_col};")
        _mark_self_themed(self._target_lbl)
        tw_lay.addWidget(self._target_lbl)

        self.save_new_radio = QRadioButton(tr("Save as New"))
        self.save_new_radio.setChecked(True)
        self.update_existing_radio = QRadioButton(tr("Update Existing"))
        tw_lay.addWidget(self.save_new_radio)
        tw_lay.addWidget(self.update_existing_radio)
        fc_lay.addWidget(self._target_wrap)

        body.addWidget(meta_card)

        # Smart Reuse Strategy Card (Preset mode only)
        self._strategy_card = QFrame()
        self._strategy_card.setObjectName("QuickSectionCard")
        sc_lay = QVBoxLayout(self._strategy_card)
        sc_lay.setContentsMargins(14, 12, 14, 12)
        sc_lay.setSpacing(8)
        st_title = QLabel(tr("Reusable Strategy"))
        st_title.setObjectName("SectionTitle")
        sc_lay.addWidget(st_title)

        self._sched_strategy_wrap = QWidget()
        ss_lay = QHBoxLayout(self._sched_strategy_wrap)
        ss_lay.setContentsMargins(0, 0, 0, 0)
        ss_lay.setSpacing(8)
        ss_lbl = QLabel(tr("Schedule Dates"))
        ss_lbl.setStyleSheet(f"font-size: 12px; color: {text_col};")
        _mark_self_themed(ss_lbl)
        self.sched_strategy_combo = QComboBox()
        self.sched_strategy_combo.addItem(tr("Start Tomorrow (+1 day) — Recommended"), "relative_tomorrow")
        self.sched_strategy_combo.addItem(tr("Start Today (+0 days)"), "relative_today")
        self.sched_strategy_combo.addItem(tr("Keep Exact Dates"), "fixed_dates")
        ss_lay.addWidget(ss_lbl)
        ss_lay.addWidget(self.sched_strategy_combo, 1)
        sc_lay.addWidget(self._sched_strategy_wrap)

        self._auto_strategy_wrap = QWidget()
        au_lay = QHBoxLayout(self._auto_strategy_wrap)
        au_lay.setContentsMargins(0, 0, 0, 0)
        au_lay.setSpacing(8)
        au_lbl = QLabel(tr("Auto-Upload Time"))
        au_lbl.setStyleSheet(f"font-size: 12px; color: {text_col};")
        _mark_self_themed(au_lbl)
        local_hhmm = self._extract_auto_upload_local_hhmm()
        self.auto_strategy_combo = QComboBox()
        self.auto_strategy_combo.addItem(
            tr(f"Repeat at Local Time ({local_hhmm}) — Recommended"), "daily_time"
        )
        self.auto_strategy_combo.addItem(
            tr(f"Next Day at Local Time ({local_hhmm})"), "next_day_time"
        )
        self.auto_strategy_combo.addItem(tr("Don't Enable Auto-Upload"), "off")
        au_lay.addWidget(au_lbl)
        au_lay.addWidget(self.auto_strategy_combo, 1)
        sc_lay.addWidget(self._auto_strategy_wrap)

        self._sched_strategy_wrap.setVisible(getattr(cfg, "visibility", "private") == "scheduled")
        self._auto_strategy_wrap.setVisible(bool(getattr(cfg, "auto_upload_enabled", False)))
        body.addWidget(self._strategy_card)

        # Summary Preview Card
        sum_card = QFrame()
        sum_card.setObjectName("QuickSectionCard")
        sm_lay = QVBoxLayout(sum_card)
        sm_lay.setContentsMargins(14, 10, 14, 10)
        sm_lay.setSpacing(4)
        sm_title = QLabel(tr("Included in This Save"))
        sm_title.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {muted_col};")
        _mark_self_themed(sm_title)
        sm_lay.addWidget(sm_title)

        self._summary_lbl = QLabel("")
        self._summary_lbl.setWordWrap(True)
        self._summary_lbl.setStyleSheet(
            f"font-size: 12px; color: {text_col}; background: {pill_bg}; "
            f"border: 1px solid {border_col}; border-radius: 6px; padding: 8px 10px;"
        )
        _mark_self_themed(self._summary_lbl)
        sm_lay.addWidget(self._summary_lbl)
        body.addWidget(sum_card)
        body.addStretch(1)

        scroll.setWidget(scroll_host)
        root.addWidget(scroll, 1)

        # Footer
        footer = QFrame()
        footer.setObjectName("StickyReviewBar")
        ft_lay = QHBoxLayout(footer)
        ft_lay.setContentsMargins(18, 10, 18, 10)
        ft_lay.setSpacing(8)
        ft_lay.addStretch(1)

        self.cancel_btn = QPushButton(tr("Cancel"))
        self.cancel_btn.setObjectName("SecondaryButton")
        self.cancel_btn.clicked.connect(self.reject)

        self.save_btn = QPushButton(tr("Save Preset"))
        self.save_btn.setObjectName("PrimaryButton")
        self.save_btn.setMinimumWidth(130)
        self.save_btn.clicked.connect(self.accept)

        ft_lay.addWidget(self.cancel_btn)
        ft_lay.addWidget(self.save_btn)
        root.addWidget(footer)

        # Wire events
        self.mode_preset_btn.toggled.connect(self._on_mode_changed)
        self.update_existing_radio.toggled.connect(self._sync_save_target_fields)

        if self._kind == "draft":
            self.mode_draft_btn.setChecked(True)
        else:
            self.mode_preset_btn.setChecked(True)
        self._on_mode_changed()

    def _extract_auto_upload_local_hhmm(self) -> str:
        raw = str(getattr(self._cfg, "auto_upload_at_utc", "") or "").strip()
        if not raw:
            return "23:00"
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone()
            return dt.strftime("%H:%M")
        except Exception:
            return "23:00"

    def _active_record_for_mode(self) -> dict[str, Any] | None:
        return self._active_preset if self._kind == "preset" else self._active_draft

    def _on_mode_changed(self) -> None:
        self._kind = "preset" if self.mode_preset_btn.isChecked() else "draft"
        light = is_light_theme()
        active_bg = "#EEF2FF" if light else "#252B52"
        active_bd = "#6366F1" if light else "#6366F1"
        active_fg = "#3730A3" if light else "#E0E7FF"
        idle_bg = "#F8FAFC" if light else "#141B29"
        idle_bd = "#CBD5E1" if light else "#2A3447"
        idle_fg = "#475569" if light else "#94A3B8"
        for btn, checked in (
            (self.mode_preset_btn, self._kind == "preset"),
            (self.mode_draft_btn, self._kind == "draft"),
        ):
            _mark_self_themed(btn)
            if checked:
                btn.setStyleSheet(
                    f"QPushButton {{ background: {active_bg}; border: 1px solid {active_bd}; "
                    f"border-radius: 7px; color: {active_fg}; font-weight: 600; font-size: 12px; }}"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background: {idle_bg}; border: 1px solid {idle_bd}; "
                    f"border-radius: 7px; color: {idle_fg}; font-weight: 500; font-size: 12px; }}"
                )

        is_preset = self._kind == "preset"
        if is_preset:
            self._mode_desc.setText(
                tr(
                    "Saves reusable settings without binding specific video files. "
                    "Applying it later keeps your newly scanned videos intact."
                )
            )
            self.save_btn.setText(tr("Save Preset"))
        else:
            self._mode_desc.setText(
                tr(
                    "Snapshots this exact folder path, video order, and per-video overrides "
                    "so you can continue editing this batch later."
                )
            )
            self.save_btn.setText(tr("Save Draft"))

        self.pin_cb.setVisible(is_preset)
        has_strategy = is_preset and (
            self._sched_strategy_wrap.isVisible() or self._auto_strategy_wrap.isVisible()
        )
        self._strategy_card.setVisible(has_strategy)

        # Configure Save Target (always default to Save as New!)
        rec = self._active_record_for_mode()
        if rec and rec.get("id"):
            self._target_wrap.setVisible(True)
            label_kind = tr("Preset") if is_preset else tr("Draft")
            self.update_existing_radio.setText(
                tr(f'Update Existing {label_kind} "{rec.get("name") or ""}"')
            )
            self.save_new_radio.setChecked(True)
        else:
            self._target_wrap.setVisible(False)
            self.save_new_radio.setChecked(True)

        # Default name
        folder_name = Path(str(getattr(self._cfg, "folder_path", "") or "")).name
        if is_preset:
            base = self._channel_name or folder_name or "My Category"
            self.name_edit.setText(f"{base} Preset")
        else:
            self.name_edit.setText(f"Quick Batch — {folder_name or 'Draft'}")

        self._rebuild_summary()

    def _sync_save_target_fields(self, checked: bool) -> None:
        if not checked:
            return
        rec = self._active_record_for_mode()
        if not rec:
            return
        if rec.get("name"):
            self.name_edit.setText(str(rec["name"]))
        if rec.get("category"):
            idx = self.category_combo.findData(rec["category"])
            if idx >= 0:
                self.category_combo.setCurrentIndex(idx)
            else:
                self.category_combo.setCurrentText(str(rec["category"]))
        if rec.get("notes"):
            self.notes_edit.setText(str(rec["notes"]))
        self.pin_cb.setChecked(bool(rec.get("is_pinned", False)))

    def _rebuild_summary(self) -> None:
        cfg = self._cfg
        lines: list[str] = []
        if self._channel_name:
            lines.append(f"• {tr('Channel')}: {self._channel_name}")
        rename_txt = format_rename_rule_summary(self._rename_rule)
        if rename_txt:
            lines.append(f"• {tr('Batch Rename')}: {rename_txt}")
        if self._zh_mode in ("traditional", "simplified"):
            zh_lbl = tr("Traditional Chinese") if self._zh_mode == "traditional" else tr("Simplified Chinese")
            lines.append(f"• {tr('Chinese Script')}: {zh_lbl}")

        dmode = str(getattr(cfg, "description_mode", "none") or "none")
        if dmode == "template" and self._template_name:
            lines.append(f"• {tr('Description')}: {tr('Template')} — {self._template_name}")
        else:
            lines.append(f"• {tr('Description')}: {dmode.upper()}")

        pls = list(getattr(cfg, "playlist_names", None) or [])
        if pls:
            lines.append(f"• {tr('Playlists')}: {', '.join(pls[:3])}" + (f" (+{len(pls) - 3})" if len(pls) > 3 else ""))
        tags = list(getattr(cfg, "tags", None) or [])
        if tags:
            lines.append(f"• {tr('Tags')}: {len(tags)} {tr('tag(s)')}")

        aud = tr("Made for kids") if getattr(cfg, "audience", "") == "made_for_kids" else tr("Not made for kids")
        sub = tr("Subtitles ON") if getattr(cfg, "subtitle_enabled", False) else tr("Subtitles OFF")
        ac = str(getattr(cfg, "altered_content", "unset") or "unset").upper()
        lines.append(f"• {tr('Audience / Subtitles / AI')}: {aud} · {sub} · AI={ac}")

        vis = str(getattr(cfg, "visibility", "private") or "private").title()
        if vis == "Scheduled":
            prem = f" · {tr('Premiere')}" if getattr(cfg, "set_as_premiere", False) else ""
            lines.append(
                f"• {tr('Visibility')}: {vis} ({getattr(cfg, 'first_time', '10:00')}, "
                f"{getattr(cfg, 'max_per_day', 4)}/day{prem})"
            )
        else:
            lines.append(f"• {tr('Visibility')}: {vis}")

        if getattr(cfg, "auto_upload_enabled", False):
            hhmm = self._extract_auto_upload_local_hhmm()
            lines.append(
                f"• {tr('Auto-Upload')}: {hhmm} · {tr('Cooldown')} "
                f"{getattr(cfg, 'cooldown_min_sec', 5)}–{getattr(cfg, 'cooldown_max_sec', 10)}s"
            )
        else:
            lines.append(
                f"• {tr('Cooldown')}: {getattr(cfg, 'cooldown_min_sec', 5)}–"
                f"{getattr(cfg, 'cooldown_max_sec', 10)}s"
            )

        if self._kind == "draft":
            lines.append(
                f"• {tr('Workspace')}: {self._items_count} {tr('video(s)')}, "
                f"{self._overrides_count} {tr('override(s)')}"
            )
        self._summary_lbl.setText("\n".join(lines))

    def result_payload(self) -> dict[str, Any]:
        rec = self._active_record_for_mode()
        update_id = (
            str(rec["id"])
            if rec and rec.get("id") and self.update_existing_radio.isChecked()
            else None
        )
        cat_data = self.category_combo.currentData()
        cat_text = self.category_combo.currentText().strip()
        category = str(cat_data) if (cat_data and tr(str(cat_data)) == cat_text) else cat_text
        if not category:
            category = "General"

        name = self.name_edit.text().strip()
        if not name:
            folder_name = Path(str(getattr(self._cfg, "folder_path", "") or "")).name
            name = (
                f"{self._channel_name or 'Batch'} Preset"
                if self._kind == "preset"
                else f"Quick Batch — {folder_name or 'Draft'}"
            )

        sched_strategy = (
            str(self.sched_strategy_combo.currentData() or "relative_tomorrow")
            if self._kind == "preset" and getattr(self._cfg, "visibility", "private") == "scheduled"
            else "fixed_dates"
        )
        auto_strategy = (
            str(self.auto_strategy_combo.currentData() or "daily_time")
            if self._kind == "preset" and bool(getattr(self._cfg, "auto_upload_enabled", False))
            else "off"
        )
        return {
            "id": update_id,
            "kind": self._kind,
            "name": name,
            "category": category,
            "notes": self.notes_edit.text().strip(),
            "is_pinned": bool(self.pin_cb.isChecked()) if self._kind == "preset" else False,
            "schedule_date_strategy": sched_strategy,
            "auto_upload_strategy": auto_strategy,
            "auto_upload_local_time": self._extract_auto_upload_local_hhmm(),
        }
