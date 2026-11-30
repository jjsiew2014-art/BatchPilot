"""Scheduler page providing calendar & list schedule record management (Phase 1 persistence)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QDate, QDateTime, Qt, QTimeZone
from PySide6.QtWidgets import (
    QCalendarWidget,
    QComboBox,
    QDateTimeEdit,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services.core_client import CoreClient
from ui.components import StatusBadge


class SchedulerPage(QWidget):
    def __init__(self, core: CoreClient, notify_fn, parent=None) -> None:
        super().__init__(parent)
        self._core = core
        self._notify = notify_fn
        self._schedules: list[dict[str, Any]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("Scheduler")
        title.setObjectName("PageTitle")
        sub = QLabel(
            "Plan and persist publish schedules per channel (Phase 1 stores schedule records locally; automated execution arrives in Phase 2)"
        )
        sub.setObjectName("PageSubtitle")
        title_box.addWidget(title)
        title_box.addWidget(sub)
        header.addLayout(title_box, 1)
        root.addLayout(header)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left: Calendar + Create Schedule form
        left_card = QFrame()
        left_card.setObjectName("Card")
        left_lay = QVBoxLayout(left_card)
        left_lay.setContentsMargins(14, 14, 14, 14)
        left_lay.setSpacing(12)

        self._calendar = QCalendarWidget()
        self._calendar.clicked.connect(self._on_date_clicked)
        left_lay.addWidget(self._calendar)

        form_title = QLabel("Create Schedule Record")
        form_title.setObjectName("SectionTitle")
        left_lay.addWidget(form_title)

        form = QFormLayout()
        self._name = QLineEdit()
        self._name.setPlaceholderText("e.g., Friday Evening Release")
        self._channel = QComboBox()
        self._dt = QDateTimeEdit(QDateTime.currentDateTimeUtc().addSecs(3600))
        self._dt.setDisplayFormat("yyyy-MM-dd HH:mm:ss 'UTC'")
        self._dt.setTimeZone(QTimeZone.utc())
        self._notes = QLineEdit()
        self._notes.setPlaceholderText("Optional notes…")

        form.addRow("Schedule Name *", self._name)
        form.addRow("Channel *", self._channel)
        form.addRow("Scheduled UTC *", self._dt)
        form.addRow("Notes", self._notes)
        left_lay.addLayout(form)

        create_btn = QPushButton("+ Save Schedule Record")
        create_btn.setObjectName("PrimaryButton")
        create_btn.clicked.connect(self._create_schedule)
        left_lay.addWidget(create_btn)

        splitter.addWidget(left_card)

        # Right: Persisted schedules list
        right_card = QFrame()
        right_card.setObjectName("Card")
        right_lay = QVBoxLayout(right_card)
        right_lay.setContentsMargins(14, 14, 14, 14)
        right_lay.setSpacing(10)

        top_row = QHBoxLayout()
        list_title = QLabel("Persisted Schedules")
        list_title.setObjectName("SectionTitle")
        del_btn = QPushButton("Delete Selected")
        del_btn.setObjectName("DangerButton")
        del_btn.clicked.connect(self._delete_selected)
        top_row.addWidget(list_title, 1)
        top_row.addWidget(del_btn)
        right_lay.addLayout(top_row)

        self._table = QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels(["Name", "Channel", "Scheduled (UTC)", "Status", "Notes"])
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.verticalHeader().setVisible(False)
        hh = self._table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        right_lay.addWidget(self._table, 1)

        splitter.addWidget(right_card)
        splitter.setSizes([420, 620])
        root.addWidget(splitter, 1)

    def refresh(self) -> None:
        self._core.call_async("LIST_CHANNELS", {}, on_success=self._set_channels)
        self._core.call_async("LIST_SCHEDULES", {}, on_success=self._render_schedules)

    def _on_date_clicked(self, date: QDate) -> None:
        cur_time = self._dt.time()
        self._dt.setDateTime(QDateTime(date, cur_time, QTimeZone.utc()))

    def _set_channels(self, res: dict[str, Any]) -> None:
        prev = self._channel.currentData()
        self._channel.clear()
        for ch in res.get("channels") or []:
            self._channel.addItem(ch["name"], ch["id"])
        if prev:
            idx = self._channel.findData(prev)
            if idx >= 0:
                self._channel.setCurrentIndex(idx)

    def _render_schedules(self, res: dict[str, Any]) -> None:
        self._schedules = list(res.get("schedules") or [])
        self._table.setRowCount(len(self._schedules))
        for r, sc in enumerate(self._schedules):
            self._table.setItem(r, 0, QTableWidgetItem(sc.get("name", "")))
            self._table.setItem(r, 1, QTableWidgetItem(sc.get("channel_name") or sc.get("channel_id", "")))
            self._table.setItem(r, 2, QTableWidgetItem(sc.get("scheduled_at", "")))
            st = sc.get("status", "active")
            self._table.setCellWidget(r, 3, StatusBadge(st.title(), st))
            self._table.setItem(r, 4, QTableWidgetItem(sc.get("notes", "")))

    def _create_schedule(self) -> None:
        name = self._name.text().strip()
        channel_id = self._channel.currentData()
        if not name:
            self._notify("Schedule name is required.", True)
            return
        if not channel_id:
            self._notify("Create and select a channel first.", True)
            return
        ts = self._dt.dateTime().toUTC().toString(Qt.DateFormat.ISODate)
        self._core.call_async(
            "CREATE_SCHEDULE",
            {
                "name": name,
                "channel_id": channel_id,
                "scheduled_at": ts,
                "timezone": "UTC",
                "status": "active",
                "notes": self._notes.text().strip(),
            },
            on_success=lambda _r: (
                self._name.clear(),
                self._notes.clear(),
                self._notify("Schedule record saved."),
                self.refresh(),
            ),
            on_error=lambda err: self._notify(f"Create schedule failed: {err}", True),
        )

    def _delete_selected(self) -> None:
        row = self._table.currentRow()
        if not (0 <= row < len(self._schedules)):
            self._notify("Select a schedule record to delete.", True)
            return
        sc = self._schedules[row]
        self._core.call_async(
            "DELETE_SCHEDULE",
            {"id": sc["id"]},
            on_success=lambda _r: (self._notify("Schedule deleted."), self.refresh()),
            on_error=lambda err: self._notify(f"Delete schedule failed: {err}", True),
        )
