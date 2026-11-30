"""Phase 4 Dialogs: Channel Upload Settings (with explicit unattended opt-in) & Create Real Upload Task."""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
)

from ytbs_workers.browser import PROFILE_SECURITY_WARNING


class ChannelUploadSettingsDialog(QDialog):
    def __init__(
        self,
        channel: dict[str, Any],
        settings: dict[str, Any] | None = None,
        parent=None,
        templates: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(parent)
        self._channel = channel
        self._settings = settings or {}
        self._templates = templates
        self.setWindowTitle(f"Upload Settings — {channel.get('name', 'Channel')}")
        self.resize(560, 510)

        root = QVBoxLayout(self)
        title = QLabel(f"YouTube Studio Upload Settings: {channel.get('name', '')}")
        title.setObjectName("SectionTitle")
        root.addWidget(title)

        warn = QLabel(PROFILE_SECURITY_WARNING)
        warn.setWordWrap(True)
        warn.setStyleSheet(
            "background: #2A2112; border: 1px solid #78531A; color: #FCD34D; "
            "border-radius: 6px; padding: 8px; font-size: 11px;"
        )
        root.addWidget(warn)

        form = QFormLayout()
        form.setSpacing(10)

        self.vis_combo = QComboBox()
        self.vis_combo.addItems(["private", "unlisted", "public", "scheduled"])
        self.vis_combo.setCurrentText(str(self._settings.get("default_visibility") or "private"))
        form.addRow("Default Visibility:", self.vis_combo)

        self.aud_combo = QComboBox()
        self.aud_combo.addItems(["unset", "not_made_for_kids", "made_for_kids"])
        self.aud_combo.setCurrentText(str(self._settings.get("default_audience") or "unset"))
        form.addRow("Audience Setting:", self.aud_combo)

        raw_tags = self._settings.get("default_tags_json") or "[]"
        try:
            tags_list = json.loads(raw_tags) if isinstance(raw_tags, str) else list(raw_tags)
        except Exception:
            tags_list = []
        self.tags_edit = QLineEdit(", ".join(str(t) for t in tags_list))
        self.tags_edit.setPlaceholderText("Comma-separated user-provided tags")
        form.addRow("Default Tags:", self.tags_edit)

        self.playlist_edit = QLineEdit(str(self._settings.get("default_playlist") or ""))
        form.addRow("Default Playlist:", self.playlist_edit)

        self.thumb_policy_combo = QComboBox()
        self.thumb_policy_combo.addItems(["optional", "required"])
        self.thumb_policy_combo.setCurrentText(
            str(self._settings.get("thumbnail_policy") or "optional")
        )
        form.addRow("Custom Thumbnail Policy:", self.thumb_policy_combo)

        self.confirm_mode_combo = QComboBox()
        self.confirm_mode_combo.addItem("Manual Confirmation (Recommended — pause before publish)", "manual_confirmation")
        self.confirm_mode_combo.addItem("Automated After Explicit Opt-In", "automated_after_explicit_opt_in")
        cur_mode = str(self._settings.get("confirmation_mode") or "manual_confirmation")
        idx = self.confirm_mode_combo.findData(cur_mode)
        if idx >= 0:
            self.confirm_mode_combo.setCurrentIndex(idx)
        form.addRow("Confirmation Mode:", self.confirm_mode_combo)

        self.opt_in_cb = QCheckBox(
            "I explicitly authorize unattended execution for this channel using saved visibility settings"
        )
        self.opt_in_cb.setChecked(bool(self._settings.get("unattended_opt_in_at")))
        form.addRow("Unattended Opt-In:", self.opt_in_cb)

        self.exp_id_edit = QLineEdit(str(self._settings.get("expected_youtube_channel_id") or ""))
        self.exp_id_edit.setPlaceholderText("Expected YouTube Channel ID (e.g. UC...)")
        form.addRow("Expected Channel ID:", self.exp_id_edit)

        self.exp_handle_edit = QLineEdit(
            str(self._settings.get("expected_youtube_channel_handle") or "")
        )
        self.exp_handle_edit.setPlaceholderText("Expected @handle (optional)")
        form.addRow("Expected Handle:", self.exp_handle_edit)

        self.concurrency_spin = QSpinBox()
        self.concurrency_spin.setRange(1, 4)
        self.concurrency_spin.setValue(int(self._settings.get("upload_concurrency") or 1))
        form.addRow("Upload Concurrency Limit:", self.concurrency_spin)

        self.template_combo: QComboBox | None = None
        if templates is not None:
            self.template_combo = QComboBox()
            self.template_combo.addItem("(None / Global Default)", None)
            cur_tpl = channel.get("default_template_id")
            for tpl in templates:
                self.template_combo.addItem(str(tpl.get("name", "")), tpl.get("id"))
            if cur_tpl:
                tidx = self.template_combo.findData(cur_tpl)
                if tidx >= 0:
                    self.template_combo.setCurrentIndex(tidx)
            form.addRow("Default Description Template:", self.template_combo)

        root.addLayout(form, 1)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        root.addWidget(btns)

    def payload(self) -> dict[str, Any]:
        tags = [t.strip() for t in self.tags_edit.text().split(",") if t.strip()]
        out: dict[str, Any] = {
            "channel_id": self._channel["id"],
            "default_visibility": self.vis_combo.currentText(),
            "default_audience": self.aud_combo.currentText(),
            "default_tags": tags,
            "default_playlist": self.playlist_edit.text().strip(),
            "thumbnail_policy": self.thumb_policy_combo.currentText(),
            "confirmation_mode": self.confirm_mode_combo.currentData(),
            "confirm_unattended_opt_in": self.opt_in_cb.isChecked(),
            "expected_youtube_channel_id": self.exp_id_edit.text().strip() or None,
            "expected_youtube_channel_handle": self.exp_handle_edit.text().strip() or None,
            "upload_concurrency": self.concurrency_spin.value(),
        }
        if self.template_combo is not None:
            out["default_template_id"] = self.template_combo.currentData()
        return out


class CreateUploadTaskV4Dialog(QDialog):
    def __init__(
        self,
        videos: list[dict[str, Any]],
        channels: list[dict[str, Any]],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Create YouTube Studio Upload Task (Playwright)")
        self.resize(520, 380)

        root = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)

        self.video_combo = QComboBox()
        for row in videos:
            v = row.get("video") if isinstance(row.get("video"), dict) else row
            self.video_combo.addItem(str(v.get("filename", "")), v.get("id"))
        form.addRow("Video:", self.video_combo)

        self.channel_combo = QComboBox()
        for ch in channels:
            self.channel_combo.addItem(str(ch.get("name", "")), ch.get("id"))
        form.addRow("Target Channel:", self.channel_combo)

        self.title_edit = QLineEdit("")
        self.title_edit.setPlaceholderText("Leave blank to use approved Description title / filename")
        form.addRow("Title Override:", self.title_edit)

        self.vis_combo = QComboBox()
        self.vis_combo.addItems(["private", "unlisted", "public", "scheduled"])
        form.addRow("Visibility:", self.vis_combo)

        self.sched_utc_edit = QLineEdit("")
        self.sched_utc_edit.setPlaceholderText("Required if Visibility=scheduled (YYYY-MM-DDTHH:MM:00Z)")
        form.addRow("Scheduled UTC:", self.sched_utc_edit)

        self.allow_reupload_cb = QCheckBox("Explicitly allow re-upload for same (video, channel)")
        form.addRow("", self.allow_reupload_cb)

        root.addLayout(form, 1)

        info = QLabel(
            "Uses the exact approved Description version for the selected (video, channel) and honors Channel Upload Settings."
        )
        info.setWordWrap(True)
        info.setStyleSheet("color: #94A0B8; font-size: 11px;")
        root.addWidget(info)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        root.addWidget(btns)

    def payload(self) -> dict[str, Any]:
        return {
            "video_id": self.video_combo.currentData(),
            "channel_id": self.channel_combo.currentData(),
            "title": self.title_edit.text().strip() or None,
            "visibility": self.vis_combo.currentText(),
            "scheduled_publish_utc": self.sched_utc_edit.text().strip() or None,
            "is_simulated": False,
            "allow_reupload": self.allow_reupload_cb.isChecked(),
        }
