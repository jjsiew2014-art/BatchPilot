"""Modal dialog for creating or editing Jinja2 description templates."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from ytbs_workers.description import SUPPORTED_VARIABLES


class TemplateDialog(QDialog):
    def __init__(
        self,
        channels: list[dict[str, Any]],
        template: dict[str, Any] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._template = template
        self.setWindowTitle("Edit Description Template" if template else "New Description Template")
        self.setMinimumSize(560, 440)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        form = QFormLayout()
        form.setSpacing(10)

        self._name = QLineEdit(template.get("name", "") if template else "")
        self._name.setPlaceholderText("e.g., Lyrics Channel Default")

        self._channel = QComboBox()
        self._channel.addItem("Global (All Channels)", None)
        for ch in channels:
            self._channel.addItem(ch["name"], ch["id"])
        if template and template.get("channel_id"):
            idx = self._channel.findData(template["channel_id"])
            if idx >= 0:
                self._channel.setCurrentIndex(idx)

        self._is_default = QCheckBox("Set as default template")
        self._is_default.setChecked(bool(template.get("is_default", False)) if template else False)

        form.addRow("Template Name *", self._name)
        form.addRow("Channel Scope", self._channel)
        form.addRow("", self._is_default)
        layout.addLayout(form)

        var_hint = QLabel("Variables: " + "  ".join(f"{{{{ {v} }}}}" for v in SUPPORTED_VARIABLES))
        var_hint.setStyleSheet("font-size: 11px; color: #93C5FD;")
        layout.addWidget(var_hint)

        self._content = QPlainTextEdit()
        self._content.setPlainText(
            template.get("content", "")
            if template
            else "{{ title }}\n{% if artist %}Artist: {{ artist }}\n{% endif %}\n{{ lyrics }}\n\nChannel: {{ channel_name }}\nDate: {{ upload_date }}"
        )
        layout.addWidget(self._content, 1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("Save Template")
        save_btn.setObjectName("PrimaryButton")
        save_btn.clicked.connect(self._validate_and_accept)
        btns.addWidget(cancel_btn)
        btns.addWidget(save_btn)
        layout.addLayout(btns)

    def _validate_and_accept(self) -> None:
        if not self._name.text().strip():
            QMessageBox.warning(self, "Validation Error", "Template name is required.")
            return
        if not self._content.toPlainText().strip():
            QMessageBox.warning(self, "Validation Error", "Template content cannot be empty.")
            return
        self.accept()

    def payload(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "name": self._name.text().strip(),
            "content": self._content.toPlainText(),
            "is_default": self._is_default.isChecked(),
            "channel_id": self._channel.currentData(),
        }
        if self._template:
            data["id"] = self._template["id"]
        return data
