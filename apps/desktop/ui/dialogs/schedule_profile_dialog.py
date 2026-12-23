"""Premium Dark Channel Scheduling Profile dialog with weekday pills & collapsible advanced rules."""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ui.components import _TimezoneComboBox
from ui.components.channel_widgets import ChannelAvatarWidget
from ui.components.quick_upload_widgets import make_icon
from ui.i18n import tr
from ui.styles.theme_manager import is_light_theme
from ytbs_workers.scheduling import SYSTEM_TIMEZONE_SENTINEL

WEEKDAY_LABELS: list[tuple[int, str]] = [
    (1, "Mon"),
    (2, "Tue"),
    (3, "Wed"),
    (4, "Thu"),
    (5, "Fri"),
    (6, "Sat"),
    (7, "Sun"),
]

_CAPTION_POLICY_CHOICES: tuple[tuple[str, str], ...] = (
    ("Warn only", "warning"),
    ("Block scheduling", "blocked"),
    ("Ignore", "ignore"),
)

_PUB_MODE_CHOICES: tuple[tuple[str, str], ...] = (
    ("Scheduled", "scheduled"),
    ("Immediate draft", "immediate_draft"),
)

_DST_AMBIG_CHOICES: tuple[tuple[str, str], ...] = (
    ("Use earlier occurrence", "earlier"),
    ("Use later occurrence", "later"),
    ("Reject", "reject"),
)

_DST_NONEXIST_CHOICES: tuple[tuple[str, str], ...] = (
    ("Shift forward to next valid time", "shift_forward"),
    ("Reject", "reject"),
)


def _populate_combo(combo: QComboBox, choices: tuple[tuple[str, str], ...], current: str) -> None:
    combo.clear()
    for label, val in choices:
        combo.addItem(tr(label), val)
    idx = combo.findData(current)
    if idx >= 0:
        combo.setCurrentIndex(idx)


class ScheduleProfileDialog(QDialog):
    """Unified Premium Dark dialog for per-channel timezone, cadence, pre-publish checks, and DST rules."""

    def __init__(
        self,
        channel: dict[str, Any],
        profile: dict[str, Any] | None = None,
        parent=None,
        *,
        avatar_path: str | None = None,
    ) -> None:
        super().__init__(parent)
        self._channel = channel
        self._profile = profile or {}
        self._avatar_path = (
            (avatar_path or "").strip()
            or str(channel.get("avatar_cache_path") or "").strip()
            or None
        )
        # Keep existing visibility value silently for backend compatibility (UI unified in Upload Settings)
        self._preserved_visibility = str(self._profile.get("default_visibility") or "private")

        ch_name = str(channel.get("name") or "Channel")
        self.setObjectName("ScheduleProfileDialog")
        self.setWindowTitle(tr(f"Scheduling Profile — {ch_name}"))
        self.setMinimumWidth(620)
        self.resize(650, 725)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ------------------------------------------------------------------
        # 1. Header Strip
        # ------------------------------------------------------------------
        header = QFrame()
        header.setObjectName("ChDialogHeader")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(20, 14, 20, 14)
        hl.setSpacing(14)

        self._avatar = ChannelAvatarWidget(
            ch_name,
            seed=str(channel.get("id") or ch_name),
            size=44,
            avatar_path=self._avatar_path,
        )
        hl.addWidget(self._avatar, 0, Qt.AlignmentFlag.AlignVCenter)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)
        ttl = QLabel(tr("Scheduling Profile"))
        ttl.setObjectName("ChDialogTitle")
        sub = QLabel(
            tr(f"Timezone, publishing cadence, and pre-publish validation rules for '{ch_name}'.")
        )
        sub.setObjectName("ChDialogSubtitle")
        sub.setWordWrap(True)
        title_col.addWidget(ttl)
        title_col.addWidget(sub)
        hl.addLayout(title_col, 1)
        root.addWidget(header)

        # ------------------------------------------------------------------
        # 2. Scrollable Body Cards
        # ------------------------------------------------------------------
        scroll = QScrollArea()
        scroll.setObjectName("ChDialogScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        host = QWidget()
        host.setObjectName("ChDialogScrollHost")
        body = QVBoxLayout(host)
        body.setContentsMargins(20, 14, 20, 14)
        body.setSpacing(12)

        # Card 1: Timezone & Cadence
        cad_card = QFrame()
        cad_card.setObjectName("ChDialogCard")
        cl = QVBoxLayout(cad_card)
        cl.setContentsMargins(16, 14, 16, 16)
        cl.setSpacing(10)

        cad_hdr = QHBoxLayout()
        cad_hdr.setSpacing(8)
        self._cad_icon = QLabel()
        self._cad_icon.setProperty("_ytbs_self_themed", True)
        cad_ttl = QLabel(tr("Timezone & Publishing Cadence"))
        cad_ttl.setObjectName("ChDialogSectionTitle")
        cad_hdr.addWidget(self._cad_icon)
        cad_hdr.addWidget(cad_ttl)
        cad_hdr.addStretch(1)
        cl.addLayout(cad_hdr)

        tz_lbl = QLabel(tr("IANA Timezone"))
        tz_lbl.setObjectName("ChDialogFieldLabel")
        self.timezone_combo = _TimezoneComboBox()
        self.timezone_combo.populate_timezones(include_system_default=True)
        profile_saved = bool(str(self._profile.get("id") or "").strip())
        raw_tz = str(self._profile.get("timezone") or "").strip()
        cur_tz = raw_tz if (profile_saved and raw_tz) else SYSTEM_TIMEZONE_SENTINEL
        self.timezone_combo.set_timezone_value(cur_tz)
        cl.addWidget(tz_lbl)
        cl.addWidget(self.timezone_combo)

        # Weekday pill chips
        days_lbl = QLabel(tr("Allowed Weekdays"))
        days_lbl.setObjectName("ChDialogFieldLabel")
        cl.addWidget(days_lbl)

        raw_days = self._profile.get("allowed_days_json") or "[1,2,3,4,5,6,7]"
        try:
            allowed_set = set(json.loads(raw_days)) if isinstance(raw_days, str) else set(raw_days)
        except Exception:
            allowed_set = {1, 2, 3, 4, 5, 6, 7}

        days_row = QHBoxLayout()
        days_row.setSpacing(6)
        self._day_checks: dict[int, QPushButton] = {}
        for day_num, label in WEEKDAY_LABELS:
            btn = QPushButton(tr(label))
            btn.setObjectName("ChWeekdayPill")
            btn.setCheckable(True)
            btn.setChecked(day_num in allowed_set)
            btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self._day_checks[day_num] = btn
            days_row.addWidget(btn)
        cl.addLayout(days_row)

        # Preferred Times
        times_lbl = QLabel(tr("Preferred Times"))
        times_lbl.setObjectName("ChDialogFieldLabel")
        raw_times = self._profile.get("preferred_times_json") or '["12:00"]'
        try:
            times_list = json.loads(raw_times) if isinstance(raw_times, str) else list(raw_times)
        except Exception:
            times_list = ["12:00"]
        self.times_edit = QLineEdit(", ".join(str(t) for t in times_list))
        self.times_edit.setPlaceholderText("09:00, 14:30, 20:00 (24h HH:MM)")
        cl.addWidget(times_lbl)
        cl.addWidget(self.times_edit)

        # 3-col Limits Grid
        lim_grid = QGridLayout()
        lim_grid.setHorizontalSpacing(12)
        lim_grid.setVerticalSpacing(6)

        md_lbl = QLabel(tr("Max Uploads / Day"))
        md_lbl.setObjectName("ChDialogFieldLabel")
        mw_lbl = QLabel(tr("Max Uploads / Week"))
        mw_lbl.setObjectName("ChDialogFieldLabel")
        mi_lbl = QLabel(tr("Min Interval"))
        mi_lbl.setObjectName("ChDialogFieldLabel")

        self.max_day_spin = QSpinBox()
        self.max_day_spin.setRange(1, 100)
        self.max_day_spin.setValue(int(self._profile.get("max_per_day") or 1))

        self.max_week_spin = QSpinBox()
        self.max_week_spin.setRange(1, 500)
        self.max_week_spin.setValue(int(self._profile.get("max_per_week") or 7))

        self.min_interval_spin = QSpinBox()
        self.min_interval_spin.setRange(0, 10080)
        self.min_interval_spin.setSuffix(" min")
        self.min_interval_spin.setValue(int(self._profile.get("min_interval_minutes") or 1440))

        lim_grid.addWidget(md_lbl, 0, 0)
        lim_grid.addWidget(mw_lbl, 0, 1)
        lim_grid.addWidget(mi_lbl, 0, 2)
        lim_grid.addWidget(self.max_day_spin, 1, 0)
        lim_grid.addWidget(self.max_week_spin, 1, 1)
        lim_grid.addWidget(self.min_interval_spin, 1, 2)
        cl.addLayout(lim_grid)

        vis_note = QLabel(
            tr(
                "Default visibility is configured once in Upload Settings. "
                "Batch Upload uses Timezone and Max/Day as defaults; weekday/interval rules power Publishing Calendar conflict checks."
            )
        )
        vis_note.setObjectName("ChDialogMeta")
        vis_note.setWordWrap(True)
        cl.addWidget(vis_note)
        body.addWidget(cad_card)

        # Card 2: Pre-Publish Validation Rules
        val_card = QFrame()
        val_card.setObjectName("ChDialogCard")
        vl = QVBoxLayout(val_card)
        vl.setContentsMargins(16, 14, 16, 16)
        vl.setSpacing(10)

        val_hdr = QHBoxLayout()
        val_hdr.setSpacing(8)
        self._val_icon = QLabel()
        self._val_icon.setProperty("_ytbs_self_themed", True)
        val_ttl = QLabel(tr("Pre-Publish Safety Checks"))
        val_ttl.setObjectName("ChDialogSectionTitle")
        val_hdr.addWidget(self._val_icon)
        val_hdr.addWidget(val_ttl)
        val_hdr.addStretch(1)
        vl.addLayout(val_hdr)

        desc_strip = QFrame()
        desc_strip.setObjectName("ChDialogSubtleStrip")
        dsl = QHBoxLayout(desc_strip)
        dsl.setContentsMargins(12, 8, 12, 8)
        self.req_desc_cb = QCheckBox(tr("Require approved description before publishing"))
        self.req_desc_cb.setChecked(bool(self._profile.get("require_approved_description", True)))
        dsl.addWidget(self.req_desc_cb)
        dsl.addStretch(1)
        vl.addWidget(desc_strip)

        cap_grid = QGridLayout()
        cap_grid.setHorizontalSpacing(12)
        cap_grid.setVerticalSpacing(6)
        mc_lbl = QLabel(tr("Missing Caption Policy"))
        mc_lbl.setObjectName("ChDialogFieldLabel")
        ec_lbl = QLabel(tr("Empty Caption Policy"))
        ec_lbl.setObjectName("ChDialogFieldLabel")

        self.missing_cap_combo = QComboBox()
        _populate_combo(
            self.missing_cap_combo,
            _CAPTION_POLICY_CHOICES,
            str(self._profile.get("missing_caption_policy") or "warning"),
        )
        self.empty_cap_combo = QComboBox()
        _populate_combo(
            self.empty_cap_combo,
            _CAPTION_POLICY_CHOICES,
            str(self._profile.get("empty_caption_policy") or "warning"),
        )
        cap_grid.addWidget(mc_lbl, 0, 0)
        cap_grid.addWidget(ec_lbl, 0, 1)
        cap_grid.addWidget(self.missing_cap_combo, 1, 0)
        cap_grid.addWidget(self.empty_cap_combo, 1, 1)
        vl.addLayout(cap_grid)
        body.addWidget(val_card)

        # Card 3: Collapsible Advanced Calendar & DST Rules (collapsed by default)
        self._adv_toggle_btn = QPushButton(tr("Advanced Calendar && DST Rules"))
        self._adv_toggle_btn.setObjectName("ChCollapsibleToggle")
        self._adv_toggle_btn.setIcon(make_icon("chevron_right", "#94A3B8", 13))
        self._adv_toggle_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._adv_toggle_btn.clicked.connect(self._toggle_advanced)
        body.addWidget(self._adv_toggle_btn)

        self._adv_card = QFrame()
        self._adv_card.setObjectName("ChDialogCard")
        al = QVBoxLayout(self._adv_card)
        al.setContentsMargins(16, 12, 16, 14)
        al.setSpacing(10)

        date_grid = QGridLayout()
        date_grid.setHorizontalSpacing(12)
        date_grid.setVerticalSpacing(6)
        bd_lbl = QLabel(tr("Blackout Dates"))
        bd_lbl.setObjectName("ChDialogFieldLabel")
        pd_lbl = QLabel(tr("Priority Dates"))
        pd_lbl.setObjectName("ChDialogFieldLabel")

        raw_black = self._profile.get("blackout_dates_json") or "[]"
        try:
            black_list = json.loads(raw_black) if isinstance(raw_black, str) else list(raw_black)
        except Exception:
            black_list = []
        self.blackout_edit = QLineEdit(", ".join(str(d) for d in black_list))
        self.blackout_edit.setPlaceholderText("YYYY-MM-DD, YYYY-MM-DD")

        raw_prio = self._profile.get("priority_dates_json") or "[]"
        try:
            prio_list = json.loads(raw_prio) if isinstance(raw_prio, str) else list(raw_prio)
        except Exception:
            prio_list = []
        self.priority_edit = QLineEdit(", ".join(str(d) for d in prio_list))
        self.priority_edit.setPlaceholderText("YYYY-MM-DD, YYYY-MM-DD")

        date_grid.addWidget(bd_lbl, 0, 0)
        date_grid.addWidget(pd_lbl, 0, 1)
        date_grid.addWidget(self.blackout_edit, 1, 0)
        date_grid.addWidget(self.priority_edit, 1, 1)
        al.addLayout(date_grid)

        mode_lbl = QLabel(tr("Default Publishing Mode"))
        mode_lbl.setObjectName("ChDialogFieldLabel")
        self.mode_combo = QComboBox()
        _populate_combo(
            self.mode_combo,
            _PUB_MODE_CHOICES,
            str(self._profile.get("default_publishing_mode") or "scheduled"),
        )
        al.addWidget(mode_lbl)
        al.addWidget(self.mode_combo)

        dst_grid = QGridLayout()
        dst_grid.setHorizontalSpacing(12)
        dst_grid.setVerticalSpacing(6)
        da_lbl = QLabel(tr("DST Ambiguous Time Policy"))
        da_lbl.setObjectName("ChDialogFieldLabel")
        dn_lbl = QLabel(tr("DST Nonexistent Time Policy"))
        dn_lbl.setObjectName("ChDialogFieldLabel")

        self.dst_ambig_combo = QComboBox()
        _populate_combo(
            self.dst_ambig_combo,
            _DST_AMBIG_CHOICES,
            str(self._profile.get("dst_ambiguous_policy") or "earlier"),
        )
        self.dst_nonexist_combo = QComboBox()
        _populate_combo(
            self.dst_nonexist_combo,
            _DST_NONEXIST_CHOICES,
            str(self._profile.get("dst_nonexistent_policy") or "shift_forward"),
        )
        dst_grid.addWidget(da_lbl, 0, 0)
        dst_grid.addWidget(dn_lbl, 0, 1)
        dst_grid.addWidget(self.dst_ambig_combo, 1, 0)
        dst_grid.addWidget(self.dst_nonexist_combo, 1, 1)
        al.addLayout(dst_grid)

        self._adv_card.setVisible(False)
        body.addWidget(self._adv_card)
        body.addStretch(1)

        scroll.setWidget(host)
        root.addWidget(scroll, 1)

        # ------------------------------------------------------------------
        # 3. Sticky Footer Action Bar
        # ------------------------------------------------------------------
        footer = QFrame()
        footer.setObjectName("ChDialogFooter")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(20, 12, 20, 14)
        fl.setSpacing(8)
        fl.addStretch(1)

        cancel_btn = QPushButton(tr("Cancel"))
        cancel_btn.setObjectName("SecondaryButton")
        cancel_btn.setMinimumWidth(96)
        cancel_btn.clicked.connect(self.reject)

        save_btn = QPushButton(tr("Save Profile"))
        save_btn.setObjectName("PrimaryButton")
        save_btn.setMinimumWidth(132)
        save_btn.setIcon(make_icon("check", "#FFFFFF", 14))
        save_btn.setDefault(True)
        save_btn.clicked.connect(self.accept)

        fl.addWidget(cancel_btn)
        fl.addWidget(save_btn)
        root.addWidget(footer)

        self.refresh_theme()

    def _toggle_advanced(self) -> None:
        expanded = not self._adv_card.isVisible()
        self._adv_card.setVisible(expanded)
        ic_color = "#475569" if is_light_theme() else "#94A3B8"
        self._adv_toggle_btn.setIcon(
            make_icon("chevron_down" if expanded else "chevron_right", ic_color, 13)
        )

    def payload(self) -> dict[str, Any]:
        allowed_days = [d for d, btn in self._day_checks.items() if btn.isChecked()]
        if not allowed_days:
            allowed_days = [1, 2, 3, 4, 5, 6, 7]
        times = [t.strip() for t in self.times_edit.text().split(",") if t.strip()]
        if not times:
            times = ["12:00"]
        blackouts = [d.strip() for d in self.blackout_edit.text().split(",") if d.strip()]
        priorities = [d.strip() for d in self.priority_edit.text().split(",") if d.strip()]
        return {
            "channel_id": self._channel["id"],
            "timezone": self.timezone_combo.resolved_iana_timezone(),
            "allowed_days": allowed_days,
            "preferred_times": times,
            "max_per_day": self.max_day_spin.value(),
            "max_per_week": self.max_week_spin.value(),
            "min_interval_minutes": self.min_interval_spin.value(),
            "blackout_dates": blackouts,
            "priority_dates": priorities,
            "default_visibility": self._preserved_visibility,
            "default_publishing_mode": str(self.mode_combo.currentData() or self.mode_combo.currentText()),
            "dst_ambiguous_policy": str(
                self.dst_ambig_combo.currentData() or self.dst_ambig_combo.currentText()
            ),
            "dst_nonexistent_policy": str(
                self.dst_nonexist_combo.currentData() or self.dst_nonexist_combo.currentText()
            ),
            "require_approved_description": self.req_desc_cb.isChecked(),
            "missing_caption_policy": str(
                self.missing_cap_combo.currentData() or self.missing_cap_combo.currentText()
            ),
            "empty_caption_policy": str(
                self.empty_cap_combo.currentData() or self.empty_cap_combo.currentText()
            ),
        }

    def refresh_theme(self) -> None:
        light = is_light_theme()
        accent_ic = "#4F46E5" if light else "#8B93FF"
        muted_ic = "#475569" if light else "#94A3B8"
        self._cad_icon.setPixmap(make_icon("calendar", accent_ic, 15).pixmap(15, 15))
        self._val_icon.setPixmap(make_icon("check_all", accent_ic, 15).pixmap(15, 15))
        self._adv_toggle_btn.setIcon(
            make_icon("chevron_down" if self._adv_card.isVisible() else "chevron_right", muted_ic, 13)
        )
        self._avatar.update()
