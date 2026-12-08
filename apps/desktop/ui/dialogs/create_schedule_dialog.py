"""Create or Edit Scheduled Publication dialog."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from PySide6.QtCore import QDate, QTime
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QTextEdit,
    QTimeEdit,
    QVBoxLayout,
)

from ui.components import _TimezoneComboBox
from ytbs_workers.scheduling import SYSTEM_TIMEZONE_SENTINEL


class CreateScheduleDialog(QDialog):
    def __init__(
        self,
        videos: list[dict[str, Any]],
        channels: list[dict[str, Any]],
        profiles_by_channel: dict[str, dict[str, Any]] | None = None,
        publication: dict[str, Any] | None = None,
        default_date: str | None = None,
        parent=None,
        core: Any = None,
    ) -> None:
        super().__init__(parent)
        self._videos = videos
        self._channels = channels
        self._profiles = profiles_by_channel or {}
        self._pub = publication
        self._core = core
        self._initial_description = ""

        self.setWindowTitle("Edit Scheduled Publication" if publication else "Schedule Publication")
        self.resize(560, 560)

        root = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)

        self.video_combo = QComboBox()
        for v in videos:
            vid_obj = v.get("video") if isinstance(v.get("video"), dict) else v
            vid_id = vid_obj.get("id", "")
            fname = vid_obj.get("filename", vid_id)
            self.video_combo.addItem(str(fname), vid_id)
        if publication:
            idx = self.video_combo.findData(publication.get("video_id"))
            if idx >= 0:
                self.video_combo.setCurrentIndex(idx)
            self.video_combo.setEnabled(False)
        form.addRow("Video:", self.video_combo)

        self.channel_combo = QComboBox()
        for ch in channels:
            self.channel_combo.addItem(str(ch.get("name", "")), ch.get("id", ""))
        if publication:
            idx = self.channel_combo.findData(publication.get("channel_id"))
            if idx >= 0:
                self.channel_combo.setCurrentIndex(idx)
        self.channel_combo.currentIndexChanged.connect(self._on_channel_changed)
        form.addRow("Channel:", self.channel_combo)

        self.title_edit = QLineEdit(str((publication or {}).get("title") or ""))
        self.title_edit.setPlaceholderText("Optional title override (defaults to video filename)")
        form.addRow("Title:", self.title_edit)

        self.description_edit = QTextEdit()
        self.description_edit.setMaximumHeight(90)
        self.description_edit.setPlaceholderText(
            "Video description content for this channel (edits & approves description on Save)…"
        )
        form.addRow("Description:", self.description_edit)

        # Date & Time
        dt_row = QHBoxLayout()
        if publication and publication.get("intended_local_datetime"):
            raw_local = str(publication["intended_local_datetime"])
            date_part, _, time_part = raw_local.partition("T")
            try:
                y, m, d = [int(x) for x in date_part.split("-")]
                qd = QDate(y, m, d)
            except Exception:
                qd = QDate.currentDate().addDays(1)
            try:
                hh, mm = [int(x) for x in time_part.split(":")[:2]]
                qt = QTime(hh, mm)
            except Exception:
                qt = QTime(12, 0)
        else:
            if default_date:
                try:
                    y, m, d = [int(x) for x in default_date.split("-")]
                    qd = QDate(y, m, d)
                except Exception:
                    qd = QDate.currentDate().addDays(1)
            else:
                tomorrow = datetime.now() + timedelta(days=1)
                qd = QDate(tomorrow.year, tomorrow.month, tomorrow.day)
            qt = QTime(12, 0)

        self.date_edit = QDateEdit(qd)
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("yyyy-MM-dd")
        self.time_edit = QTimeEdit(qt)
        self.time_edit.setDisplayFormat("HH:mm")
        dt_row.addWidget(self.date_edit)
        dt_row.addWidget(self.time_edit)
        form.addRow("Local Date & Time:", dt_row)

        self.tz_combo = _TimezoneComboBox()
        self.tz_combo.populate_timezones(include_system_default=True)
        init_tz = str((publication or {}).get("timezone") or "").strip()
        if not init_tz:
            cid = self.channel_combo.currentData()
            prof = self._profiles.get(cid) or {}
            prof_saved = bool(str(prof.get("id") or "").strip())
            prof_tz = str(prof.get("timezone") or "").strip()
            init_tz = prof_tz if (prof_saved and prof_tz) else SYSTEM_TIMEZONE_SENTINEL
        self.tz_combo.set_timezone_value(init_tz)
        form.addRow("IANA Timezone:", self.tz_combo)

        self.visibility_combo = QComboBox()
        self.visibility_combo.addItems(["public", "unlisted", "private"])
        self.visibility_combo.setCurrentText(str((publication or {}).get("visibility") or "public"))
        form.addRow("Visibility:", self.visibility_combo)

        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["scheduled", "immediate_draft"])
        self.mode_combo.setCurrentText(
            str((publication or {}).get("publishing_mode") or "scheduled")
        )
        form.addRow("Publishing Mode:", self.mode_combo)

        self.notes_edit = QTextEdit(str((publication or {}).get("notes") or ""))
        self.notes_edit.setMaximumHeight(72)
        form.addRow("Notes:", self.notes_edit)

        self.allow_dup_cb = QCheckBox("Explicitly allow duplicate (same video + channel)")
        self.force_warn_cb = QCheckBox("Save even if validation has warnings/conflicts (Requires Attention)")
        self.force_warn_cb.setChecked(True)
        if not publication:
            form.addRow("", self.allow_dup_cb)
        form.addRow("", self.force_warn_cb)

        root.addLayout(form)

        disclaimer = QLabel(
            "Local scheduling validates files, captions, descriptions, and channel rules. Real YouTube upload is reserved for Phase 4."
        )
        disclaimer.setWordWrap(True)
        disclaimer.setStyleSheet("color: #94A0B8; font-size: 11px;")
        root.addWidget(disclaimer)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self._load_description_for_selection()

    def _load_description_for_selection(self) -> None:
        if self._core is None:
            return
        vid_id = (
            str(self._pub.get("video_id") or "")
            if self._pub
            else str(self.video_combo.currentData() or "")
        )
        ch_id = str(self.channel_combo.currentData() or "")
        if not vid_id or not ch_id:
            return
        try:
            res = self._core.call(
                "GET_VIDEO_DESCRIPTION", {"video_id": vid_id, "channel_id": ch_id}
            )
            desc = res.get("description") or {}
            text = str(
                desc.get("approved_content")
                or desc.get("current_content")
                or ""
            )
            self._initial_description = text
            self.description_edit.setPlainText(text)
        except Exception:
            self._initial_description = ""

    def save_description_if_modified(self) -> bool:
        """Persist & approve modified description text for the publication's video + channel."""
        if self._core is None:
            return False
        new_text = self.description_edit.toPlainText()
        if new_text == self._initial_description or not new_text.strip():
            return False
        vid_id = (
            str(self._pub.get("video_id") or "")
            if self._pub
            else str(self.video_combo.currentData() or "")
        )
        ch_id = str(self.channel_combo.currentData() or "")
        if not vid_id or not ch_id:
            return False
        saved = self._core.call(
            "SAVE_DESCRIPTION_VERSION",
            {
                "video_id": vid_id,
                "channel_id": ch_id,
                "content": new_text,
                "source_type": "MANUAL_EDIT",
                "title_input": self.title_edit.text().strip() or None,
                "confirm_overwrite_approved": True,
            },
        )
        ver = saved.get("version") or {}
        if ver.get("id"):
            self._core.call(
                "APPROVE_DESCRIPTION",
                {
                    "video_id": vid_id,
                    "channel_id": ch_id,
                    "version_id": ver["id"],
                },
            )
        self._initial_description = new_text
        return True

    def _on_channel_changed(self) -> None:
        if self._pub:
            return
        cid = self.channel_combo.currentData()
        prof = self._profiles.get(cid)
        if prof and bool(str(prof.get("id") or "").strip()) and prof.get("timezone"):
            tz = str(prof["timezone"])
        else:
            tz = SYSTEM_TIMEZONE_SENTINEL
        self.tz_combo.set_timezone_value(tz)

    def payload(self) -> dict[str, Any]:
        local_dt = f"{self.date_edit.date().toString('yyyy-MM-dd')}T{self.time_edit.time().toString('HH:mm')}"
        title_val = self.title_edit.text().strip() or None
        resolved_tz = self.tz_combo.resolved_iana_timezone()
        if self._pub:
            return {
                "id": self._pub["id"],
                "channel_id": self.channel_combo.currentData(),
                "title": title_val,
                "local_datetime": local_dt,
                "timezone": resolved_tz,
                "visibility": self.visibility_combo.currentText(),
                "publishing_mode": self.mode_combo.currentText(),
                "notes": self.notes_edit.toPlainText().strip(),
                "allow_blocked_override": self.force_warn_cb.isChecked(),
            }
        return {
            "video_id": self.video_combo.currentData(),
            "channel_id": self.channel_combo.currentData(),
            "title": title_val,
            "local_datetime": local_dt,
            "timezone": resolved_tz,
            "visibility": self.visibility_combo.currentText(),
            "publishing_mode": self.mode_combo.currentText(),
            "notes": self.notes_edit.toPlainText().strip(),
            "allow_duplicate": self.allow_dup_cb.isChecked(),
            "force_save_with_warnings": self.force_warn_cb.isChecked(),
        }
