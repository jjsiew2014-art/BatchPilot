"""PySide6 pytest-qt UI tests for the streamlined Description Template (Template Manager) page."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QTextCursor

from services import CoreClient, EventListener, WorkerManager
from ui.main_window import MainWindow
from ytbs_workers.security import CredentialStore, InMemoryCredentialBackend


def test_phase2_description_template_manager_ui_flow(
    qtbot, tmp_path: Path
) -> None:
    data_dir = tmp_path / "phase2_ui_appdata"
    events = EventListener()
    core = CoreClient(
        data_dir=data_dir,
        on_event=events.handle_ipc_event,
        on_disconnect=events.handle_disconnect,
        on_reconnect=events.handle_reconnect,
    )
    core.start()
    try:
        reports_dir = data_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        cred_store = CredentialStore(InMemoryCredentialBackend())
        workers = WorkerManager(core, reports_dir, credential_store=cred_store)

        core.call("CREATE_CHANNEL", {"name": "Classic MV Channel"})

        win = MainWindow(core, events, workers)
        qtbot.addWidget(win)
        win.show()

        assert win.sidebar._buttons["descriptions"].text() == "Description Template"

        win.switch_page("descriptions")
        desc_page = win.pages["descriptions"]

        assert desc_page.title_label.text() == "Description Template"
        for removed_attr in (
            "tabs",
            "studio_view",
            "prompt_studio_view",
            "provider_settings_view",
            "batch_queue_view",
            "review_view",
            "version_history_view",
        ):
            assert not hasattr(desc_page, removed_attr)

        tpl_view = desc_page.template_manager_view
        qtbot.waitUntil(lambda: tpl_view._list.count() >= 1, timeout=5000)

        # Verify live Jinja2 validation + preview + undefined variable warning
        tpl_view._editor.setPlainText("{{ title }} {{ undefined_magic_var }}")
        assert "Validation Error" in tpl_view._validation_label.text()
        tpl_view._editor.setPlainText("{{ title }}\n{% if artist %}{{ artist }}{% endif %}")
        assert "Valid Jinja2 template" in tpl_view._validation_label.text()
        assert "Midnight Starlight" in tpl_view._preview.toPlainText()

        # Verify variable buttons and composite preview rendering
        assert not hasattr(tpl_view, "_fixed_prefix")
        assert not hasattr(tpl_view, "_fixed_suffix")
        for vk in ("title", "clean_title", "fixed_prefix_01", "fixed_prefix_02", "fixed_suffix", "srt"):
            assert vk in tpl_view._var_buttons
            assert tpl_view._var_buttons[vk].isVisible() is True
        for removed_vk in ("artist", "album", "lyrics", "custom_text"):
            assert removed_vk not in tpl_view._var_buttons

        tpl_view._editor.setPlainText("{{ fixed_prefix_01 }}{{ fixed_prefix_02 }}{{ clean_title }}{{ fixed_suffix }}\n")
        tpl_view._editor.moveCursor(QTextCursor.MoveOperation.End)
        tpl_view._var_buttons["srt"].click()
        preview_txt = tpl_view._preview.toPlainText()
        assert preview_txt.startswith("龙飘飘 - Midnight Starlight (夜晚的星光) [Original Music Video]")
        assert "Line 1 from SRT subtitle" in preview_txt

        # Verify creating & saving a new template persists and reloads in _list
        initial_count = tpl_view._list.count()
        tpl_view._new_blank()
        tpl_view._name.setText("UI Refactored Description Template")
        tpl_view._desc.setText("Created via Qt UI test")
        tpl_view._editor.setPlainText("{{ clean_title }}\n\n{{ srt }}")
        tpl_view._save_current()
        qtbot.waitUntil(lambda: tpl_view._list.count() == initial_count + 1, timeout=5000)
        names = [tpl_view._list.item(i).text() for i in range(tpl_view._list.count())]
        assert any("UI Refactored Description Template" in name for name in names)
    finally:
        core.stop()
