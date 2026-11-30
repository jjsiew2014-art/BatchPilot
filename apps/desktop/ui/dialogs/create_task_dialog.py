"""Modal dialog for creating simulated local upload tasks targeting a channel."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QDateTime, Qt, QTimeZone
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)


class CreateTaskDialog(QDialog):
    def __init__(
        self,
        videos: list[dict[str, Any]],
        channels: list[dict[str, Any]],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._videos = videos
        self._channels = channels
        self.setWindowTitle("Create Simulated Upload Task(s)")
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        banner = QFrame()
        banner.setObjectName("SimBanner")
        bl = QHBoxLayout(banner)
        bl.setContentsMargins(12, 8, 12, 8)
        lbl = QLabel(
            "Phase 1 Local Simulation Only: Tasks execute against MockUploadAdapter and will NOT upload to YouTube."
        )
        lbl.setObjectName("SimBannerText")
        lbl.setWordWrap(True)
        bl.addWidget(lbl)
        layout.addWidget(banner)

        form = QFormLayout()
        form.setSpacing(10)

        self._video_combo = QComboBox()
        for v in videos:
            self._video_combo.addItem(v["filename"], v["id"])

        self._channel_combo = QComboBox()
        for ch in channels:
            label = ch["name"] + ("" if ch.get("is_enabled", True) else " [Disabled]")
            self._channel_combo.addItem(label, ch["id"])

        self._use_schedule = QCheckBox("Schedule for later (UTC)")
        self._schedule_dt = QDateTimeEdit(QDateTime.currentDateTimeUtc().addSecs(3600))
        self._schedule_dt.setDisplayFormat("yyyy-MM-dd HH:mm:ss 'UTC'")
        self._schedule_dt.setTimeZone(QTimeZone.utc())
        self._schedule_dt.setEnabled(False)
        self._use_schedule.toggled.connect(self._schedule_dt.setEnabled)

        self._allow_reupload = QCheckBox(
            "Explicitly allow re-upload (bypass duplicate video+channel guard)"
        )
        self._allow_reupload.setChecked(False)

        form.addRow("Video", self._video_combo)
        form.addRow("Target Channel *", self._channel_combo)
        form.addRow("", self._use_schedule)
        form.addRow("Scheduled Time", self._schedule_dt)
        form.addRow("", self._allow_reupload)
        layout.addLayout(form)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        create_btn = QPushButton("Add Simulated Task")
        create_btn.setObjectName("PrimaryButton")
        create_btn.clicked.connect(self._validate)
        btns.addWidget(cancel_btn)
        btns.addWidget(create_btn)
        layout.addLayout(btns)

    def _validate(self) -> None:
        if self._video_combo.count() == 0:
            QMessageBox.warning(self, "No Videos", "Import at least one video first.")
            return
        if self._channel_combo.count() == 0:
            QMessageBox.warning(self, "No Channels", "Create at least one channel first.")
            return
        self.accept()

    def payload(self) -> dict[str, Any]:
        scheduled_at = None
        if self._use_schedule.isChecked():
            scheduled_at = self._schedule_dt.dateTime().toUTC().toString(Qt.DateFormat.ISODate)
        return {
            "video_id": self._video_combo.currentData(),
            "channel_id": self._channel_combo.currentData(),
            "is_simulated": True,
            "allow_reupload": self._allow_reupload.isChecked(),
            "scheduled_at": scheduled_at,
        }
