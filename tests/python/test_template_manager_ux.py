"""UI & workflow tests for Description Template Manager (New / Edit / Save as New / Overwrite / Revert / Dirty guard / Scope filter)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox

REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (REPO_ROOT, REPO_ROOT / "apps" / "desktop", REPO_ROOT / "workers" / "python" / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from ui.components.channel_widgets import DangerConfirmDialog
from ui.components.template_widgets import TemplateListCard, VersionTimelineCard
from ui.pages.description_studio.template_manager_view import TemplateManagerView
from ytbs_workers.description import DescriptionTemplateEngine


class _FakeWorkers:
    def __init__(self) -> None:
        self.template_engine = DescriptionTemplateEngine()

    def inspect_template(self, src: str, ctx: Any = None):
        return self.template_engine.inspect_template(src, ctx)

    def render_template(self, src: str, ctx: Any) -> str:
        return self.template_engine.render(src, ctx)


class _FakeCore:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.channels = [
            {"id": "ch_a", "name": "Channel Alpha"},
            {"id": "ch_b", "name": "Channel Beta"},
        ]
        self.templates: list[dict[str, Any]] = [
            {
                "id": "tpl_1",
                "name": "Default Music",
                "category": "Music",
                "description": "Global default",
                "content": "{{ title }}\n#Music",
                "is_default": True,
                "channel_id": None,
                "current_version": 2,
            },
            {
                "id": "tpl_2",
                "name": "Alpha Retro",
                "category": "Retro",
                "description": "For Alpha",
                "content": "{{ clean_title }}\n#Retro",
                "is_default": False,
                "channel_id": "ch_a",
                "current_version": 1,
            },
        ]
        self._next_id = 3

    def call_async(
        self,
        command: str,
        payload: dict[str, Any],
        *,
        on_success=None,
        on_error=None,
    ) -> None:
        self.calls.append((command, dict(payload)))
        if command == "LIST_CHANNELS":
            if on_success:
                on_success({"channels": list(self.channels)})
        elif command == "LIST_DESCRIPTION_TEMPLATES":
            if on_success:
                on_success({"templates": [dict(t) for t in self.templates]})
        elif command == "LIST_TEMPLATE_VERSIONS":
            tid = payload["template_id"]
            tpl = next((t for t in self.templates if t["id"] == tid), None)
            versions = []
            if tpl:
                versions = [
                    {"version_number": tpl["current_version"], "content": tpl["content"], "created_at": "2026-12-15T10:00:00Z"},
                    {"version_number": 1, "content": "{{ title }}\n#OldV1", "created_at": "2026-12-14T10:00:00Z"},
                ]
            if on_success:
                on_success({"versions": versions})
        elif command == "CREATE_DESCRIPTION_TEMPLATE":
            new_tpl = {
                "id": f"tpl_{self._next_id}",
                "name": payload["name"],
                "category": payload.get("category", "General"),
                "description": payload.get("description", ""),
                "content": payload["content"],
                "is_default": bool(payload.get("is_default", False)),
                "channel_id": payload.get("channel_id"),
                "current_version": 1,
            }
            self._next_id += 1
            self.templates.append(new_tpl)
            if on_success:
                on_success({"template": dict(new_tpl)})
        elif command == "UPDATE_DESCRIPTION_TEMPLATE":
            tid = payload["id"]
            for t in self.templates:
                if t["id"] == tid:
                    t.update(
                        {
                            "name": payload["name"],
                            "category": payload.get("category", t["category"]),
                            "description": payload.get("description", t["description"]),
                            "content": payload["content"],
                            "is_default": bool(payload.get("is_default", t["is_default"])),
                            "channel_id": payload.get("channel_id"),
                            "current_version": int(t["current_version"]) + 1,
                        }
                    )
                    if on_success:
                        on_success({"template": dict(t)})
                    return
        elif command == "DUPLICATE_DESCRIPTION_TEMPLATE":
            src = next((t for t in self.templates if t["id"] == payload["id"]), None)
            if src:
                dup = dict(src)
                dup["id"] = f"tpl_{self._next_id}"
                dup["name"] = f"{src['name']} (Copy)"
                dup["is_default"] = False
                dup["current_version"] = 1
                self._next_id += 1
                self.templates.append(dup)
                if on_success:
                    on_success({"template": dict(dup)})
        elif command == "DELETE_DESCRIPTION_TEMPLATE":
            self.templates = [t for t in self.templates if t["id"] != payload["id"]]
            if on_success:
                on_success({"deleted": True})


def _make_view(qtbot: Any) -> tuple[TemplateManagerView, _FakeCore, list[tuple[str, bool]]]:
    core = _FakeCore()
    workers = _FakeWorkers()
    notes: list[tuple[str, bool]] = []
    view = TemplateManagerView(core, workers, lambda msg, err=False: notes.append((msg, err)))  # type: ignore[arg-type]
    qtbot.addWidget(view)
    view.refresh()
    return view, core, notes


def test_edit_mode_dirty_tracking_and_revert(qtbot: Any) -> None:
    view, _core, _notes = _make_view(qtbot)

    assert view._current_id == "tpl_1"
    assert view._save_btn.text() == "Save Changes"
    assert not view._save_btn.isEnabled()
    assert not view._revert_btn.isEnabled()
    assert not view._dirty_badge.isVisible()

    # Editing content marks dirty and enables Save Changes + Revert
    view._editor.setPlainText("{{ title }}\n#Updated")
    assert view._is_dirty()
    assert view._save_btn.isEnabled()
    assert view._revert_btn.isEnabled()

    # Revert restores original saved content and clears dirty state
    view._revert_changes()
    assert not view._is_dirty()
    assert view._editor.toPlainText() == "{{ title }}\n#Music"
    assert not view._save_btn.isEnabled()
    assert not view._revert_btn.isEnabled()


def test_new_template_resets_selection_and_fields_and_allows_reselecting_previous(qtbot: Any) -> None:
    view, _core, _notes = _make_view(qtbot)

    # Select channel-scoped template tpl_2 first
    view._list.setCurrentRow(1)
    assert view._current_id == "tpl_2"
    assert view._channel.currentData() == "ch_a"

    # Click + New Template
    view._new_blank()
    assert view._current_id is None
    assert view._list.currentRow() == -1
    assert view._save_btn.text() == "Create Template"
    assert view._category.currentText() == "General"
    assert view._channel.currentData() is None

    # Clicking previously selected row (1) must work immediately
    view._list.setCurrentRow(1)
    assert view._current_id == "tpl_2"
    assert view._save_btn.text() == "Save Changes"


def test_new_template_name_collision_offers_explicit_overwrite(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    view, core, _notes = _make_view(qtbot)
    view._new_blank()
    view._name.setText("Default Music")
    view._editor.setPlainText("{{ title }}\n#OverwrittenBody")

    # Simulate user clicking "Overwrite Existing"
    monkeypatch.setattr(view, "_prompt_overwrite_existing", lambda _existing: True)
    view._save_current()

    upd_calls = [p for cmd, p in core.calls if cmd == "UPDATE_DESCRIPTION_TEMPLATE"]
    assert len(upd_calls) == 1
    assert upd_calls[0]["id"] == "tpl_1"
    assert upd_calls[0]["content"] == "{{ title }}\n#OverwrittenBody"
    assert view._current_id == "tpl_1"


def test_save_as_new_creates_separate_template_without_overwriting_original(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    view, core, _notes = _make_view(qtbot)
    assert view._current_id == "tpl_1"
    view._editor.setPlainText("{{ title }}\n#Spinoff")

    monkeypatch.setattr(
        QInputDialog,
        "getText",
        lambda *args, **kwargs: ("Spinoff Music", True),
    )
    view._save_as_new()

    create_calls = [p for cmd, p in core.calls if cmd == "CREATE_DESCRIPTION_TEMPLATE"]
    assert len(create_calls) == 1
    assert create_calls[0]["name"] == "Spinoff Music"
    # Original tpl_1 remains untouched
    orig = next(t for t in core.templates if t["id"] == "tpl_1")
    assert orig["content"] == "{{ title }}\n#Music"
    # Newly created template is auto-selected
    assert view._current_id == "tpl_3"


def test_duplicate_auto_selects_copy_and_delete_last_enters_new_mode(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    view, core, _notes = _make_view(qtbot)
    view._duplicate_current()
    assert view._current_id == "tpl_3"

    # Delete all templates one by one using DangerConfirmDialog -> last delete enters New Template mode
    monkeypatch.setattr(
        DangerConfirmDialog,
        "exec",
        lambda _self: DangerConfirmDialog.DialogCode.Accepted,
    )
    while core.templates:
        view._delete_current()
    assert view._current_id is None
    assert view._in_new_mode is True
    assert view._save_btn.text() == "Create Template"


def test_kpis_cards_tabs_srt_toggle_and_copy(qtbot: Any) -> None:
    view, _core, _notes = _make_view(qtbot)

    # KPI values match seeded templates (2 total, 1 global, 1 channel, 1 default)
    assert view._kpi_total._value_lbl.text() == "2"
    assert view._kpi_global._value_lbl.text() == "1"
    assert view._kpi_channel._value_lbl.text() == "1"
    assert view._kpi_default._value_lbl.text() == "1"

    # Clicking KPI cards updates scope filter
    view._on_kpi_clicked("__global__")
    assert [t["id"] for t in view._filtered_templates] == ["tpl_1"]
    view._on_kpi_clicked("__channel__")
    assert [t["id"] for t in view._filtered_templates] == ["tpl_2"]
    view._on_kpi_clicked("__all__")
    assert len(view._filtered_templates) == 2

    # Custom cards mounted inside QListWidget while preserving item text contract
    w0 = view._list.itemWidget(view._list.item(0))
    assert isinstance(w0, TemplateListCard)
    assert "Default Music" in view._list.item(0).text()

    # Tabbed Inspector switches cleanly between Live Preview (0) and Version History (1)
    assert view._inspector_stack.currentIndex() == 0
    view._tab_history_btn.click()
    assert view._inspector_stack.currentIndex() == 1
    assert view._versions_list.count() == 2
    vw0 = view._versions_list.itemWidget(view._versions_list.item(0))
    assert isinstance(vw0, VersionTimelineCard)

    view._tab_preview_btn.click()
    assert view._inspector_stack.currentIndex() == 0

    # With SRT / Empty SRT toggle updates rendered preview and char quota bar
    view._editor.setPlainText("{{ title }}{% if srt %}\n{{ srt }}{% endif %}")
    assert "Line 1 from SRT subtitle" in view._preview.toPlainText()
    assert view._char_quota_bar._value > 0
    view._srt_toggle_btn.setChecked(False)
    assert "Line 1 from SRT subtitle" not in view._preview.toPlainText()

    # Copy preview writes rendered text to clipboard
    view._copy_preview_text()
    cb = QApplication.clipboard()
    if cb is not None:
        assert cb.text() == view._preview.toPlainText()

    # Refresh theme completes cleanly
    view.refresh_theme()


def test_scope_filter_filters_global_and_channel_templates(qtbot: Any) -> None:
    view, _core, _notes = _make_view(qtbot)
    assert len(view._filtered_templates) == 2

    # Global only
    idx_global = view._scope_filter.findData("__global__")
    view._scope_filter.setCurrentIndex(idx_global)
    assert [t["id"] for t in view._filtered_templates] == ["tpl_1"]

    # Channel Alpha
    idx_alpha = view._scope_filter.findData("ch_a")
    view._scope_filter.setCurrentIndex(idx_alpha)
    assert [t["id"] for t in view._filtered_templates] == ["tpl_2"]

    # All Scopes
    view._scope_filter.setCurrentIndex(0)
    assert len(view._filtered_templates) == 2
