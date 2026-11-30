"""Reusable KPI metric card widget."""

from __future__ import annotations

from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout


class StatCard(QFrame):
    def __init__(
        self,
        title: str,
        value: str = "0",
        subtitle: str = "",
        accent_color: str = "#5E6AD2",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("StatCard")
        self.setMinimumHeight(92)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        accent = QFrame()
        accent.setFixedWidth(4)
        accent.setStyleSheet(
            f"background-color: {accent_color}; border-top-left-radius: 10px; border-bottom-left-radius: 10px;"
        )
        outer.addWidget(accent)

        body = QVBoxLayout()
        body.setContentsMargins(14, 12, 14, 12)
        body.setSpacing(4)

        self._label = QLabel(title)
        self._label.setObjectName("StatLabel")

        self._value = QLabel(value)
        self._value.setObjectName("StatValue")

        self._subtitle = QLabel(subtitle)
        self._subtitle.setObjectName("StatSub")
        self._subtitle.setVisible(bool(subtitle))

        body.addWidget(self._label)
        body.addWidget(self._value)
        body.addWidget(self._subtitle)
        body.addStretch(1)

        outer.addLayout(body, 1)

    def set_value(self, value: str | int, subtitle: str | None = None) -> None:
        self._value.setText(str(value))
        if subtitle is not None:
            self._subtitle.setText(subtitle)
            self._subtitle.setVisible(bool(subtitle))
