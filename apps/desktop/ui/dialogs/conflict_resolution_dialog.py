"""Conflict Resolution dialog: inspects schedule conflicts and previews/applies Auto-Resolve within date range."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from PySide6.QtWidgets import (
    QDateEdit,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)
from PySide6.QtCore import QDate

from services.core_client import CoreClient
from ui.components import StatusBadge
from ui.i18n import tr


class ConflictResolutionDialog(QDialog):
    def __init__(
        self,
        core: CoreClient,
        publication_ids: list[str],
        conflicts: list[dict[str, Any]] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._core = core
        self._pub_ids = list(publication_ids)
        self._conflicts = list(conflicts or [])
        self._proposals: list[dict[str, Any]] = []
        self.resolved_applied = False

        self.setWindowTitle("Schedule Conflict Resolution")
        self.resize(760, 520)

        root = QVBoxLayout(self)
        root.setSpacing(12)

        hdr = QLabel("Detected Schedule Conflicts & Auto-Resolve")
        hdr.setObjectName("SectionTitle")
        root.addWidget(hdr)

        note = QLabel(
            "Auto-Resolve finds the next valid slot strictly within your chosen date range, respecting channel rules, limits, and blackout dates. It will never silently shift a task outside the range."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #94A0B8; font-size: 12px;")
        root.addWidget(note)

        # Range picker
        range_row = QHBoxLayout()
        range_row.addWidget(QLabel("Allowed Date Range:"))
        today = date.today()
        s_date = date.fromisoformat(start_date) if start_date else today
        e_date = date.fromisoformat(end_date) if end_date else (today + timedelta(days=30))
        self.start_edit = QDateEdit(QDate(s_date.year, s_date.month, s_date.day))
        self.start_edit.setCalendarPopup(True)
        self.start_edit.setDisplayFormat("yyyy-MM-dd")
        self.end_edit = QDateEdit(QDate(e_date.year, e_date.month, e_date.day))
        self.end_edit.setCalendarPopup(True)
        self.end_edit.setDisplayFormat("yyyy-MM-dd")
        range_row.addWidget(self.start_edit)
        range_row.addWidget(QLabel("to"))
        range_row.addWidget(self.end_edit)

        self.preview_btn = QPushButton("Preview Auto-Resolve")
        self.preview_btn.setObjectName("PrimaryButton")
        self.preview_btn.clicked.connect(lambda: self._run_resolve(apply=False))
        range_row.addWidget(self.preview_btn)
        range_row.addStretch(1)
        root.addLayout(range_row)

        # Conflicts table
        root.addWidget(QLabel("Active Conflicts:"))
        self.conflicts_table = QTableWidget(0, 4)
        self.conflicts_table.setHorizontalHeaderLabels(
            ["Code", "Severity", "Message", "Suggested Resolution"]
        )
        self.conflicts_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.conflicts_table.verticalHeader().setVisible(False)
        self.conflicts_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.conflicts_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.conflicts_table, 1)

        # Proposals table
        root.addWidget(QLabel("Auto-Resolve Slot Proposals:"))
        self.proposals_table = QTableWidget(0, 5)
        self.proposals_table.setHorizontalHeaderLabels(
            ["Publication", "Old UTC", "Proposed Local Slot", "Resolved", "Details"]
        )
        self.proposals_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.proposals_table.verticalHeader().setVisible(False)
        self.proposals_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.proposals_table, 1)

        self.status_lbl = QLabel("")
        self.status_lbl.setStyleSheet("color: #93C5FD; font-size: 12px;")
        root.addWidget(self.status_lbl)

        # Action buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.apply_btn = QPushButton("Apply Auto-Resolve")
        self.apply_btn.setObjectName("PrimaryButton")
        self.apply_btn.clicked.connect(lambda: self._run_resolve(apply=True))
        close_btn = QPushButton("Close / Keep Current")
        close_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.apply_btn)
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)

        self._render_conflicts()
        if not self._conflicts and len(self._pub_ids) == 1:
            self._load_conflicts()

    def _load_conflicts(self) -> None:
        self._core.call_async(
            "DETECT_SCHEDULE_CONFLICTS",
            {"publication_id": self._pub_ids[0]},
            on_success=self._on_conflicts_loaded,
        )

    def _on_conflicts_loaded(self, res: dict[str, Any]) -> None:
        self._conflicts = list(res.get("conflicts") or [])
        self._render_conflicts()

    def _render_conflicts(self) -> None:
        self.conflicts_table.setRowCount(len(self._conflicts))
        for r, c in enumerate(self._conflicts):
            self.conflicts_table.setItem(r, 0, QTableWidgetItem(str(c.get("conflict_code", ""))))
            sev = str(c.get("severity", "warning"))
            self.conflicts_table.setCellWidget(r, 1, StatusBadge(sev.upper(), sev))
            self.conflicts_table.setItem(r, 2, QTableWidgetItem(str(c.get("message", ""))))
            self.conflicts_table.setItem(
                r, 3, QTableWidgetItem(str(c.get("suggested_resolution") or ""))
            )

    def _run_resolve(self, *, apply: bool) -> None:
        if not self._pub_ids:
            self.status_lbl.setText("No publications selected for resolution.")
            return
        payload = {
            "publication_ids": self._pub_ids,
            "start_date": self.start_edit.date().toString("yyyy-MM-dd"),
            "end_date": self.end_edit.date().toString("yyyy-MM-dd"),
            "apply": apply,
        }
        self._core.call_async(
            "RESOLVE_SCHEDULE_CONFLICTS",
            payload,
            on_success=lambda res: self._on_resolve_result(res, apply=apply),
            on_error=lambda err: self.status_lbl.setText(tr(f"Auto-resolve failed: {err}")),
        )

    def _on_resolve_result(self, res: dict[str, Any], *, apply: bool) -> None:
        self._proposals = list(res.get("proposals") or [])
        self.proposals_table.setRowCount(len(self._proposals))
        resolved_count = 0
        for r, p in enumerate(self._proposals):
            ok = bool(p.get("resolved"))
            if ok:
                resolved_count += 1
            self.proposals_table.setItem(r, 0, QTableWidgetItem(str(p.get("publication_id", ""))[:8]))
            self.proposals_table.setItem(r, 1, QTableWidgetItem(str(p.get("old_utc", ""))[:19]))
            slot_txt = (
                f"{p.get('new_local', '')} ({p.get('timezone', '')})"
                if p.get("new_local")
                else tr("No slot in range")
            )
            self.proposals_table.setItem(r, 2, QTableWidgetItem(slot_txt))
            self.proposals_table.setCellWidget(
                r, 3, StatusBadge("Resolved" if ok else "Blocked", "pass" if ok else "blocked")
            )
            self.proposals_table.setItem(r, 4, QTableWidgetItem(str(p.get("reason", ""))))

        if apply:
            self.resolved_applied = resolved_count > 0
            self.status_lbl.setText(
                tr(f"Applied auto-resolve: {resolved_count}/{len(self._proposals)} publications moved to valid slots.")
            )
            if resolved_count == len(self._proposals) and resolved_count > 0:
                self.accept()
        else:
            self.status_lbl.setText(
                tr(f"Preview ready: {resolved_count}/{len(self._proposals)} conflicts can be resolved within range.")
            )
