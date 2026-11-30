"""Modal dialog for configuring a Channel's Phase 2 Description Writing Profile."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)


class WritingProfileDialog(QDialog):
    def __init__(
        self,
        channel: dict[str, Any],
        profile: dict[str, Any],
        templates: list[dict[str, Any]],
        providers: list[dict[str, Any]],
        presets: list[dict[str, Any]],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._channel = channel
        self.setWindowTitle(f"Writing Profile — {channel.get('name', '')}")
        self.setMinimumSize(580, 560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        intro = QLabel(
            "Configure channel-specific writing defaults. A single video assigned to multiple "
            "channels will generate distinct drafts following each channel's writing profile."
        )
        intro.setWordWrap(True)
        intro.setStyleSheet("font-size: 12px; color: #94A0B8;")
        layout.addWidget(intro)

        form = QFormLayout()
        form.setSpacing(9)

        self._template_combo = QComboBox()
        self._template_combo.addItem("(Use Global Default)", None)
        for t in templates:
            self._template_combo.addItem(f"{t['name']} [{t.get('category', 'General')}]", t["id"])
        self._select_combo(self._template_combo, profile.get("default_template_id"))

        self._provider_combo = QComboBox()
        self._provider_combo.addItem("(Use Global Default)", None)
        for p in providers:
            self._provider_combo.addItem(f"{p['name']} ({p['provider_type']})", p["id"])
        self._select_combo(self._provider_combo, profile.get("default_provider_id"))

        self._model = QLineEdit(str(profile.get("default_model") or ""))
        self._model.setPlaceholderText("Optional channel default model override (e.g., qwen2.5:7b)")

        self._preset_combo = QComboBox()
        self._preset_combo.addItem("(Use Global Default)", None)
        for pr in presets:
            self._preset_combo.addItem(pr["name"], pr["id"])
        self._select_combo(self._preset_combo, profile.get("default_prompt_preset_id"))

        self._style = QComboBox()
        self._style.setEditable(True)
        self._style.addItems(["Professional", "Casual", "Nostalgic", "Minimal", "Storytelling", "Energetic"])
        self._style.setCurrentText(str(profile.get("writing_style") or "Professional"))

        self._language = QComboBox()
        self._language.setEditable(True)
        self._language.addItems(["Auto", "English", "Chinese", "Malay", "Bilingual (EN/ZH)", "Bilingual (EN/MS)"])
        self._language.setCurrentText(str(profile.get("language_preference") or "Auto"))

        self._hashtags = QLineEdit(str(profile.get("hashtag_rules") or ""))
        self._hashtags.setPlaceholderText("e.g., Include 2-5 relevant music hashtags only when appropriate.")

        self._fixed_intro = QPlainTextEdit(str(profile.get("fixed_intro") or ""))
        self._fixed_intro.setMaximumHeight(64)
        self._fixed_intro.setPlaceholderText("Optional fixed channel introduction…")

        self._copyright = QPlainTextEdit(str(profile.get("copyright_notice") or ""))
        self._copyright.setMaximumHeight(64)
        self._copyright.setPlaceholderText("Optional user-provided copyright notice (never fabricated by AI)…")

        self._instructions = QPlainTextEdit(str(profile.get("custom_instructions") or ""))
        self._instructions.setMaximumHeight(74)
        self._instructions.setPlaceholderText("Additional style instructions for this channel…")

        form.addRow("Default Template", self._template_combo)
        form.addRow("Default AI Provider", self._provider_combo)
        form.addRow("Default Model", self._model)
        form.addRow("Default Prompt Preset", self._preset_combo)
        form.addRow("Writing Style", self._style)
        form.addRow("Language Preference", self._language)
        form.addRow("Hashtag Rules", self._hashtags)
        form.addRow("Fixed Channel Intro", self._fixed_intro)
        form.addRow("User Copyright Notice", self._copyright)
        form.addRow("Custom Instructions", self._instructions)
        layout.addLayout(form)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("Save Writing Profile")
        save_btn.setObjectName("PrimaryButton")
        save_btn.clicked.connect(self.accept)
        btns.addWidget(cancel_btn)
        btns.addWidget(save_btn)
        layout.addLayout(btns)

    @staticmethod
    def _select_combo(combo: QComboBox, value: Any) -> None:
        if value is not None:
            idx = combo.findData(value)
            if idx >= 0:
                combo.setCurrentIndex(idx)

    def payload(self) -> dict[str, Any]:
        return {
            "channel_id": self._channel["id"],
            "default_template_id": self._template_combo.currentData(),
            "default_provider_id": self._provider_combo.currentData(),
            "default_model": self._model.text().strip(),
            "default_prompt_preset_id": self._preset_combo.currentData(),
            "writing_style": self._style.currentText().strip() or "Professional",
            "language_preference": self._language.currentText().strip() or "Auto",
            "hashtag_rules": self._hashtags.text().strip(),
            "fixed_intro": self._fixed_intro.toPlainText().strip(),
            "copyright_notice": self._copyright.toPlainText().strip(),
            "custom_instructions": self._instructions.toPlainText().strip(),
        }
