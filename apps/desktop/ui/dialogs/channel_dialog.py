"""Modal dialog for creating and editing YouTube channel profiles."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)


class ChannelDialog(QDialog):
    def __init__(
        self,
        channel: dict[str, Any] | None = None,
        parent=None,
        existing_account_groups: list[str] | None = None,
    ) -> None:
        super().__init__(parent)
        self._channel = channel
        self.setWindowTitle("Edit Channel" if channel else "Add Channel")
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        form = QFormLayout()
        form.setSpacing(10)

        self._name = QLineEdit(channel.get("name", "") if channel else "")
        self._name.setPlaceholderText("e.g., Acoustic Vibes Channel")

        self._url = QLineEdit(channel.get("url", "") if channel else "")
        self._url.setPlaceholderText("https://studio.youtube.com/channel/UC... or @channel")

        self._account_group = QComboBox()
        self._account_group.setEditable(True)
        self._account_group.addItem("")
        seen_groups: set[str] = set()
        for grp in existing_account_groups or []:
            g = str(grp or "").strip()
            if g and g not in seen_groups:
                seen_groups.add(g)
                self._account_group.addItem(g)
        cur_grp = str(channel.get("account_group") or "").strip() if channel else ""
        if cur_grp and cur_grp not in seen_groups:
            self._account_group.addItem(cur_grp)
        self._account_group.setCurrentText(cur_grp)
        if self._account_group.lineEdit() is not None:
            self._account_group.lineEdit().setPlaceholderText(
                "Optional: e.g. Main Google Account (channels with the same group share one login session)"
            )

        profile_row = QHBoxLayout()
        self._profile_dir = QLineEdit(channel.get("profile_dir") or "" if channel else "")
        self._profile_dir.setPlaceholderText("Leave empty to auto-create profile directory")
        browse_btn = QPushButton("Browse…")
        browse_btn.clicked.connect(self._browse_profile_dir)
        profile_row.addWidget(self._profile_dir, 1)
        profile_row.addWidget(browse_btn)

        self._enabled = QCheckBox("Channel enabled")
        self._enabled.setChecked(bool(channel.get("is_enabled", True)) if channel else True)

        self._notes = QTextEdit()
        self._notes.setMaximumHeight(80)
        self._notes.setPlaceholderText("Optional local notes (never store passwords or secrets here)")
        if channel:
            self._notes.setPlainText(channel.get("notes", ""))

        form.addRow("Channel Name *", self._name)
        form.addRow("Channel URL / UC ID", self._url)
        form.addRow("Google Account Group", self._account_group)
        form.addRow("Browser Profile Dir", profile_row)
        form.addRow("", self._enabled)
        form.addRow("Notes", self._notes)
        layout.addLayout(form)

        security_note = QLabel(
            "Leave Google Account Group blank for an isolated profile per channel. "
            "Set the same Google Account Group name on channels managed by one Google login to share session cookies and switch automatically."
        )
        security_note.setWordWrap(True)
        security_note.setStyleSheet("font-size: 11px; color: #8A94AC;")
        layout.addWidget(security_note)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("Save Channel")
        save_btn.setObjectName("PrimaryButton")
        save_btn.clicked.connect(self._validate_and_accept)
        btns.addWidget(cancel_btn)
        btns.addWidget(save_btn)
        layout.addLayout(btns)

    def _browse_profile_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Select Channel Browser Profile Directory")
        if chosen:
            self._profile_dir.setText(chosen)

    def _validate_and_accept(self) -> None:
        if not self._name.text().strip():
            QMessageBox.warning(self, "Validation Error", "Channel name is required.")
            return
        self.accept()

    def payload(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "name": self._name.text().strip(),
            "url": self._url.text().strip(),
            "is_enabled": self._enabled.isChecked(),
            "notes": self._notes.toPlainText().strip(),
            "account_group": self._account_group.currentText().strip(),
        }
        profile_dir = self._profile_dir.text().strip()
        if profile_dir:
            data["profile_dir"] = profile_dir
        if self._channel:
            data["id"] = self._channel["id"]
        return data
