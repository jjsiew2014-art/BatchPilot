"""Dialog for setting, staggering, or clearing local Auto-Upload Start Time on Upload Queue tasks."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from PySide6.QtCore import QDate, Qt, QTime
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QTimeEdit,
    QVBoxLayout,
)

from ui.components.quick_upload_controls import _ScheduleDateEdit
from ui.components.quick_upload_widgets import make_field_group, make_icon
from ui.i18n import tr
from ui.styles.theme_manager import is_light_theme


class AutoUploadScheduleDialog(QDialog):
    """Modal dialog for configuring local Auto-Upload Start Time on 1 or more queue tasks."""

    def __init__(self, tasks: list[dict[str, Any]], parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("AutoUploadScheduleDialog")
        self._tasks = list(tasks)
        self._cleared = False
        self.setModal(True)
        self.setWindowTitle(tr("Set Auto-Upload Start Time"))
        self.setMinimumWidth(440)

        light = is_light_theme()

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        ic = QLabel()
        ic.setPixmap(make_icon("clock", "#6366F1" if light else "#8E95FF", 20).pixmap(20, 20))
        hdr.addWidget(ic)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        cnt = len(self._tasks)
        t_lbl = QLabel(
            tr("Auto-Upload Start Time — 1 task")
            if cnt == 1
            else tr(f"Auto-Upload Start Time — {cnt} tasks")
        )
        t_lbl.setObjectName("AutoUploadDialogTitle")
        s_lbl = QLabel(
            tr("BatchPilot will start Playwright silently in the background at this local time (changeable in Settings).")
        )
        s_lbl.setObjectName("AutoUploadDialogSubtitle")
        s_lbl.setWordWrap(True)
        title_col.addWidget(t_lbl)
        title_col.addWidget(s_lbl)
        hdr.addLayout(title_col, 1)
        root.addLayout(hdr)

        # Initial datetime: reuse first task's existing auto_upload_at_utc if in future, else now + 1h
        now_local = datetime.now().astimezone()
        init_dt = (now_local + timedelta(hours=1)).replace(second=0, microsecond=0)
        if self._tasks:
            raw_existing = str(self._tasks[0].get("auto_upload_at_utc") or "").strip()
            if self._tasks[0].get("auto_upload_enabled") and raw_existing:
                try:
                    ex_dt = datetime.fromisoformat(raw_existing.replace("Z", "+00:00")).astimezone()
                    if ex_dt > now_local:
                        init_dt = ex_dt
                except Exception:
                    pass

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        self.date_edit = _ScheduleDateEdit(QDate(init_dt.year, init_dt.month, init_dt.day))
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("yyyy-MM-dd")
        self.date_edit.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.date_edit.setMinimumDate(QDate.currentDate())
        self.date_edit.setDate(QDate(init_dt.year, init_dt.month, init_dt.day))
        self.date_edit.dateChanged.connect(self._update_validation)
        grid.addWidget(make_field_group(tr("Start Date"), self.date_edit), 0, 0)

        self.time_edit = QTimeEdit(QTime(init_dt.hour, init_dt.minute))
        self.time_edit.setDisplayFormat("HH:mm")
        self.time_edit.timeChanged.connect(self._update_validation)
        grid.addWidget(make_field_group(tr("Start Time (Local)"), self.time_edit), 0, 1)
        root.addLayout(grid)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        for lbl, key in [
            ("+30m", "plus_30m"),
            ("+1h", "plus_1h"),
            ("Tonight 23:00", "tonight_23"),
            ("Tomorrow 02:00", "tomorrow_02"),
        ]:
            btn = QPushButton(tr(lbl))
            btn.setObjectName("AutoUploadPresetBtn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(26)
            btn.clicked.connect(lambda _c=False, k=key: self._apply_preset(k))
            preset_row.addWidget(btn)
        preset_row.addStretch(1)
        root.addLayout(preset_row)

        self.stagger_spin = QSpinBox()
        self.stagger_spin.setRange(0, 1440)
        self.stagger_spin.setValue(0)
        self.stagger_spin.setSuffix(tr(" min"))
        if cnt > 1:
            stg_wrap = make_field_group(
                tr("Stagger interval between tasks (0 = run together as one batch)"),
                self.stagger_spin,
            )
            root.addWidget(stg_wrap)

        has_manual = any(
            str(t.get("confirmation_mode") or "manual_confirmation") == "manual_confirmation"
            for t in self._tasks
        )
        self.switch_auto_confirm_cb = QCheckBox(
            tr("Switch selected task(s) to automatic publish confirmation so silent background upload can finish unattended")
        )
        self.switch_auto_confirm_cb.setChecked(has_manual)
        if has_manual:
            warn_box = QFrame()
            warn_box.setObjectName("AutoUploadWarnBox")
            wl = QVBoxLayout(warn_box)
            wl.setContentsMargins(10, 8, 10, 8)
            wl.setSpacing(6)
            wtxt = QLabel(
                tr("Some selected task(s) currently require manual confirmation before publishing.")
            )
            wtxt.setObjectName("AutoUploadWarnTitle")
            wtxt.setWordWrap(True)
            self.switch_auto_confirm_cb.setObjectName("AutoUploadWarnCheck")
            wl.addWidget(wtxt)
            wl.addWidget(self.switch_auto_confirm_cb)
            root.addWidget(warn_box)

        has_failed = any(
            str(t.get("upload_stage") or "").lower() in ("failed", "requires_attention", "cancelled")
            for t in self._tasks
        )
        self.reset_failed_cb = QCheckBox(
            tr("Reset failed / cancelled tasks back to Queued")
        )
        self.reset_failed_cb.setChecked(has_failed)
        self.reset_failed_cb.setVisible(has_failed)
        root.addWidget(self.reset_failed_cb)

        self._status_lbl = QLabel("")
        self._status_lbl.setWordWrap(True)
        root.addWidget(self._status_lbl)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        has_any_enabled = any(bool(t.get("auto_upload_enabled")) for t in self._tasks)
        self.clear_btn = QPushButton(tr("Clear Auto-Upload"))
        self.clear_btn.setObjectName("DangerButton")
        self.clear_btn.setFixedHeight(34)
        self.clear_btn.setVisible(has_any_enabled)
        self.clear_btn.clicked.connect(self._on_clear)
        btn_row.addWidget(self.clear_btn)
        btn_row.addStretch(1)

        cancel_btn = QPushButton(tr("Cancel"))
        cancel_btn.setObjectName("SecondaryButton")
        cancel_btn.setFixedHeight(34)
        cancel_btn.clicked.connect(self.reject)
        self.save_btn = QPushButton(tr("Save Auto-Upload"))
        self.save_btn.setObjectName("PrimaryButton")
        self.save_btn.setFixedHeight(34)
        self.save_btn.clicked.connect(self.accept)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(self.save_btn)
        root.addLayout(btn_row)

        self._update_validation()

    @property
    def cleared(self) -> bool:
        return self._cleared

    def _on_clear(self) -> None:
        self._cleared = True
        self.accept()

    def _apply_preset(self, key: str) -> None:
        now_local = datetime.now().astimezone()
        if key == "plus_30m":
            target = (now_local + timedelta(minutes=30)).replace(second=0, microsecond=0)
        elif key == "plus_1h":
            target = (now_local + timedelta(hours=1)).replace(second=0, microsecond=0)
        elif key == "tonight_23":
            target = now_local.replace(hour=23, minute=0, second=0, microsecond=0)
            if target <= now_local + timedelta(minutes=2):
                target += timedelta(days=1)
        elif key == "tomorrow_02":
            target = (now_local + timedelta(days=1)).replace(hour=2, minute=0, second=0, microsecond=0)
        else:
            return
        self.date_edit.blockSignals(True)
        self.time_edit.blockSignals(True)
        self.date_edit.setDate(QDate(target.year, target.month, target.day))
        self.time_edit.setTime(QTime(target.hour, target.minute))
        self.date_edit.blockSignals(False)
        self.time_edit.blockSignals(False)
        self._update_validation()

    def auto_upload_utc_iso(self) -> str:
        d = self.date_edit.date()
        t = self.time_edit.time()
        local_tz = datetime.now().astimezone().tzinfo or timezone.utc
        dt_local = datetime(d.year(), d.month(), d.day(), t.hour(), t.minute(), 0, tzinfo=local_tz)
        return dt_local.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    def payload(self) -> dict[str, Any]:
        task_ids = [str(t["id"]) for t in self._tasks if t.get("id")]
        if self._cleared:
            return {"task_ids": task_ids, "enabled": False}
        from ytbs_workers.scheduling import detect_system_iana_timezone

        return {
            "task_ids": task_ids,
            "enabled": True,
            "auto_upload_at_utc": self.auto_upload_utc_iso(),
            "auto_upload_timezone": detect_system_iana_timezone(),
            "stagger_minutes": int(self.stagger_spin.value()) if len(self._tasks) > 1 else 0,
            "switch_to_automatic_confirmation": bool(self.switch_auto_confirm_cb.isChecked()),
            "reset_failed_to_queued": bool(self.reset_failed_cb.isChecked()),
        }

    def _update_validation(self, *_args) -> None:
        light = is_light_theme()
        try:
            target_utc = datetime.fromisoformat(self.auto_upload_utc_iso().replace("Z", "+00:00"))
        except Exception:
            self._status_lbl.setText(tr("Select a valid date and time."))
            self._status_lbl.setStyleSheet("font-size: 11px; color: #F16D75; background: transparent;")
            self.save_btn.setEnabled(False)
            return

        now_utc = datetime.now(timezone.utc)
        mins = int((target_utc - now_utc).total_seconds() // 60)
        if mins < 1:
            self._status_lbl.setText(
                tr("Auto-Upload Start Time must be at least 1 minute in the future.")
            )
            self._status_lbl.setStyleSheet("font-size: 11px; color: #F16D75; background: transparent;")
            self.save_btn.setEnabled(False)
            return

        earliest_pub = None
        for t in self._tasks:
            if str(t.get("visibility") or "") != "scheduled":
                continue
            raw_pub = str(t.get("scheduled_publish_utc") or "").strip()
            if not raw_pub:
                continue
            try:
                pdt = datetime.fromisoformat(raw_pub.replace("Z", "+00:00"))
                if pdt.tzinfo is None:
                    pdt = pdt.replace(tzinfo=timezone.utc)
                pdt = pdt.astimezone(timezone.utc)
                if earliest_pub is None or pdt < earliest_pub:
                    earliest_pub = pdt
            except Exception:
                continue

        if earliest_pub is not None and target_utc > earliest_pub - timedelta(minutes=15):
            self._status_lbl.setText(
                tr("Auto-Upload Start Time must be at least 15 minutes before the earliest YouTube Publish Time.")
            )
            self._status_lbl.setStyleSheet("font-size: 11px; color: #F16D75; background: transparent;")
            self.save_btn.setEnabled(False)
            return

        hrs, rem = divmod(mins, 60)
        days, hrs = divmod(hrs, 24)
        cd = f"{days}d {hrs}h {rem}m" if days > 0 else (f"{hrs}h {rem}m" if hrs > 0 else f"{rem}m")
        local_txt = target_utc.astimezone().strftime("%Y-%m-%d %H:%M")
        self._status_lbl.setText(tr(f"Starts {local_txt} (in {cd})"))
        self._status_lbl.setStyleSheet(
            f"font-size: 11px; color: {'#4F46E5' if light else '#A5AAFF'}; background: transparent;"
        )
        self.save_btn.setEnabled(True)
