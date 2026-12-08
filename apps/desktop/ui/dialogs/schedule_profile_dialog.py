"""Channel Scheduling Profile dialog (IANA timezone, weekdays, times, limits, blackouts, DST & validation policies)."""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ui.components import _TimezoneComboBox
from ytbs_workers.scheduling import SYSTEM_TIMEZONE_SENTINEL

WEEKDAY_LABELS = [
    (1, "Mon"),
    (2, "Tue"),
    (3, "Wed"),
    (4, "Thu"),
    (5, "Fri"),
    (6, "Sat"),
    (7, "Sun"),
]


class ScheduleProfileDialog(QDialog):
    def __init__(
        self,
        channel: dict[str, Any],
        profile: dict[str, Any] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._channel = channel
        self._profile = profile or {}
        self.setWindowTitle(f"Scheduling Profile — {channel.get('name', 'Channel')}")
        self.resize(580, 620)

        outer = QVBoxLayout(self)
        title = QLabel(f"Scheduling Profile for {channel.get('name', '')}")
        title.setObjectName("SectionTitle")
        outer.addWidget(title)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        form = QFormLayout(body)
        form.setSpacing(10)

        # IANA Timezone
        self.timezone_combo = _TimezoneComboBox()
        self.timezone_combo.populate_timezones(include_system_default=True)
        profile_saved = bool(str(self._profile.get("id") or "").strip())
        raw_tz = str(self._profile.get("timezone") or "").strip()
        cur_tz = raw_tz if (profile_saved and raw_tz) else SYSTEM_TIMEZONE_SENTINEL
        self.timezone_combo.set_timezone_value(cur_tz)
        form.addRow("IANA Timezone:", self.timezone_combo)

        # Allowed weekdays
        raw_days = self._profile.get("allowed_days_json") or "[1,2,3,4,5,6,7]"
        try:
            allowed_set = set(json.loads(raw_days)) if isinstance(raw_days, str) else set(raw_days)
        except Exception:
            allowed_set = {1, 2, 3, 4, 5, 6, 7}
        days_row = QHBoxLayout()
        self._day_checks: dict[int, QCheckBox] = {}
        for day_num, label in WEEKDAY_LABELS:
            cb = QCheckBox(label)
            cb.setChecked(day_num in allowed_set)
            self._day_checks[day_num] = cb
            days_row.addWidget(cb)
        days_wrap = QWidget()
        days_wrap.setLayout(days_row)
        form.addRow("Allowed Weekdays:", days_wrap)

        # Preferred times
        raw_times = self._profile.get("preferred_times_json") or '["12:00"]'
        try:
            times_list = json.loads(raw_times) if isinstance(raw_times, str) else list(raw_times)
        except Exception:
            times_list = ["12:00"]
        self.times_edit = QLineEdit(", ".join(str(t) for t in times_list))
        self.times_edit.setPlaceholderText("e.g. 09:00, 14:30, 20:00 (24h HH:MM)")
        form.addRow("Preferred Times:", self.times_edit)

        # Limits
        self.max_day_spin = QSpinBox()
        self.max_day_spin.setRange(1, 100)
        self.max_day_spin.setValue(int(self._profile.get("max_per_day") or 1))
        form.addRow("Max Uploads / Day:", self.max_day_spin)

        self.max_week_spin = QSpinBox()
        self.max_week_spin.setRange(1, 500)
        self.max_week_spin.setValue(int(self._profile.get("max_per_week") or 7))
        form.addRow("Max Uploads / Week:", self.max_week_spin)

        self.min_interval_spin = QSpinBox()
        self.min_interval_spin.setRange(0, 10080)
        self.min_interval_spin.setSuffix(" min")
        self.min_interval_spin.setValue(int(self._profile.get("min_interval_minutes") or 1440))
        form.addRow("Min Interval Between Posts:", self.min_interval_spin)

        # Blackout & Priority dates
        raw_black = self._profile.get("blackout_dates_json") or "[]"
        try:
            black_list = json.loads(raw_black) if isinstance(raw_black, str) else list(raw_black)
        except Exception:
            black_list = []
        self.blackout_edit = QLineEdit(", ".join(str(d) for d in black_list))
        self.blackout_edit.setPlaceholderText("YYYY-MM-DD, YYYY-MM-DD")
        form.addRow("Blackout Dates:", self.blackout_edit)

        raw_prio = self._profile.get("priority_dates_json") or "[]"
        try:
            prio_list = json.loads(raw_prio) if isinstance(raw_prio, str) else list(raw_prio)
        except Exception:
            prio_list = []
        self.priority_edit = QLineEdit(", ".join(str(d) for d in prio_list))
        self.priority_edit.setPlaceholderText("YYYY-MM-DD, YYYY-MM-DD")
        form.addRow("Priority Dates:", self.priority_edit)

        # Visibility & mode
        self.visibility_combo = QComboBox()
        self.visibility_combo.addItems(["public", "unlisted", "private"])
        self.visibility_combo.setCurrentText(str(self._profile.get("default_visibility") or "public"))
        form.addRow("Default Visibility:", self.visibility_combo)

        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["scheduled", "immediate_draft"])
        self.mode_combo.setCurrentText(
            str(self._profile.get("default_publishing_mode") or "scheduled")
        )
        form.addRow("Default Publishing Mode:", self.mode_combo)

        # DST Policies
        self.dst_ambig_combo = QComboBox()
        self.dst_ambig_combo.addItems(["earlier", "later", "reject"])
        self.dst_ambig_combo.setCurrentText(
            str(self._profile.get("dst_ambiguous_policy") or "earlier")
        )
        form.addRow("DST Ambiguous Time Policy:", self.dst_ambig_combo)

        self.dst_nonexist_combo = QComboBox()
        self.dst_nonexist_combo.addItems(["shift_forward", "reject"])
        self.dst_nonexist_combo.setCurrentText(
            str(self._profile.get("dst_nonexistent_policy") or "shift_forward")
        )
        form.addRow("DST Nonexistent Time Policy:", self.dst_nonexist_combo)

        # Validation policies
        self.req_desc_cb = QCheckBox("Require approved description before publishing")
        self.req_desc_cb.setChecked(bool(self._profile.get("require_approved_description", True)))
        form.addRow("Description Policy:", self.req_desc_cb)

        self.missing_cap_combo = QComboBox()
        self.missing_cap_combo.addItems(["warning", "blocked", "ignore"])
        self.missing_cap_combo.setCurrentText(
            str(self._profile.get("missing_caption_policy") or "warning")
        )
        form.addRow("Missing Caption Policy:", self.missing_cap_combo)

        self.empty_cap_combo = QComboBox()
        self.empty_cap_combo.addItems(["warning", "blocked", "ignore"])
        self.empty_cap_combo.setCurrentText(
            str(self._profile.get("empty_caption_policy") or "warning")
        )
        form.addRow("Empty Caption Policy:", self.empty_cap_combo)

        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

    def payload(self) -> dict[str, Any]:
        allowed_days = [d for d, cb in self._day_checks.items() if cb.isChecked()]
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
            "default_visibility": self.visibility_combo.currentText(),
            "default_publishing_mode": self.mode_combo.currentText(),
            "dst_ambiguous_policy": self.dst_ambig_combo.currentText(),
            "dst_nonexistent_policy": self.dst_nonexist_combo.currentText(),
            "require_approved_description": self.req_desc_cb.isChecked(),
            "missing_caption_policy": self.missing_cap_combo.currentText(),
            "empty_caption_policy": self.empty_cap_combo.currentText(),
        }
