"""Focused unit tests for the redesigned Settings page (General & Engine + Diagnostics & Logs)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ui.pages.settings import SettingsPage


class _DummyCore:
    def __init__(self, root_dir: str, logs_dir: str) -> None:
        self.root_dir = root_dir
        self.logs_dir = logs_dir
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def call_async(self, cmd: str, payload: dict[str, Any], *, on_success=None, on_error=None) -> None:
        self.calls.append((cmd, dict(payload)))
        if cmd == "GET_SYSTEM_INFO" and on_success:
            on_success(
                {
                    "app_version": "1.1.0",
                    "build_number": 108,
                    "protocol_version": 4,
                    "db_migration_version": 12,
                    "os": "windows",
                    "arch": "x86_64",
                    "migrations": [{"version": 1}, {"version": 12}],
                    "paths": {
                        "root_dir": self.root_dir,
                        "database_file": f"{self.root_dir}\\batchpilot.db",
                        "profiles_dir": f"{self.root_dir}\\profiles",
                        "backups_dir": f"{self.root_dir}\\backups",
                        "diagnostics_dir": f"{self.root_dir}\\diagnostics",
                        "logs_dir": self.logs_dir,
                    },
                }
            )
        elif cmd == "GET_SETTINGS" and on_success:
            on_success({"settings": {"ui.appearance": "dark", "ui.language": "en", "browser.channel": "auto"}})
        elif cmd == "GET_NOTIFICATION_PREFERENCES" and on_success:
            on_success({"enabled": True, "desktop_enabled": True, "sound_enabled": True})
        elif cmd == "LIST_BACKUPS" and on_success:
            on_success(
                {
                    "backups": [
                        {
                            "created_at": "2026-12-21T10:00:00Z",
                            "file_size": 409600,
                            "file_path": r"C:\Very\Long\Path\backups\manual_20261221.db",
                        }
                    ]
                }
            )
        elif cmd == "LIST_RECOVERY_EVENTS" and on_success:
            on_success(
                {
                    "events": [
                        {
                            "created_at": "2026-12-21T10:05:12Z",
                            "action": "safe_fresh_retry",
                            "outcome": "success",
                            "notes": "Recovered",
                            "task_id": "task_1234567890",
                        }
                    ]
                }
            )
        elif cmd == "LIST_NOTIFICATION_HISTORY" and on_success:
            on_success(
                {
                    "notifications": [
                        {
                            "created_at": "2026-12-21T10:00:05Z",
                            "event_type": "upload_completed",
                            "title": "Demo Video",
                            "delivery_status": "delivered",
                        }
                    ]
                }
            )


def test_settings_redesign_general_diagnostics_and_log_filter(qtbot, tmp_path: Path) -> None:
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    (logs_dir / "desktop.log").write_text(
        "2026-12-21 10:00:00 [INFO] Core connected\n"
        "2026-12-21 10:00:01 [WARN] Fallback thumbnail used\n"
        "2026-12-21 10:00:02 [ERROR] Publish confirmation timeout\n",
        encoding="utf-8",
    )

    page = SettingsPage(_DummyCore(str(tmp_path), str(logs_dir)), lambda *_a, **_kw: None, lambda: None)
    qtbot.addWidget(page)
    page.resize(1440, 860)
    page.show()
    page.refresh()
    qtbot.wait(30)

    # About banner contracts & Browse button
    assert page._about_title_label.text() == "BatchPilot"
    assert page._about_tagline_label.text() == "Take Control of your every upload."
    assert page._about_author_label.text() == "Developed by jjsiew-2014-art"
    assert page._browse_browser_btn.isVisible() is True
    assert "App Version: 1.1.0" in page._sys_info_label.text()

    # Switch to Diagnostics & Logs
    page.set_section("diagnostics")
    qtbot.wait(20)
    assert "Schema" in page._diag_sys_label.text()
    assert page._kpi_backups._value_lbl.text() == "1"
    assert page._kpi_recovery._value_lbl.text() == "1"
    assert page._kpi_notifs._value_lbl.text() == "1"

    # Integrity updates KPI card
    page._on_integrity({"integrity_ok": True})
    assert page._kpi_integrity._value_lbl.text() == "PASS"

    # Backups table shows filename with full path in tooltip
    bk_item = page._backups_table.item(0, 2)
    assert bk_item.text() == "manual_20261221.db"
    assert bk_item.toolTip() == r"C:\Very\Long\Path\backups\manual_20261221.db"

    # Notification table uses StatusBadge pill & explicit widths
    assert page._notif_table.columnWidth(1) >= 180
    assert page._notif_table.cellWidget(0, 3) is not None

    # Redacted log level & keyword filtering
    assert "Core connected" in page._log_view.toPlainText()
    page._set_log_level_filter("error")
    assert "Publish confirmation timeout" in page._log_view.toPlainText()
    assert "Core connected" not in page._log_view.toPlainText()

    page._set_log_level_filter("all")
    page._log_search_edit.setText("thumbnail")
    assert "Fallback thumbnail used" in page._log_view.toPlainText()
    assert "Publish confirmation timeout" not in page._log_view.toPlainText()

    # Theme & language refresh safe
    page.refresh_theme()
    page.refresh_language()
