"""Settings page styled in V3 dark desktop design with integrated Diagnostics & Logs tab."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services.core_client import CoreClient
from services.worker_manager import WorkerManager
from ui.components import StatusBadge, load_app_pixmap
from ui.components.quick_upload_widgets import (
    make_divider,
    make_field_group,
    make_icon,
    make_page_title_icon,
    make_vdivider,
)
from ui.i18n import apply_language, get_language, normalize_language, tr
from ui.styles.theme_manager import apply_theme, get_theme_mode, is_light_theme
from ytbs_workers.browser import detect_system_browsers, redact_sensitive_text


class SettingsPage(QWidget):
    def __init__(
        self,
        core: CoreClient,
        notify_fn,
        reconnect_fn,
        parent=None,
        workers: WorkerManager | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SettingsPage")
        self._core = core
        self._notify = notify_fn
        self._reconnect = reconnect_fn
        self._workers = workers
        self._root_data_dir = ""
        self._logs_dir = ""
        self._section = "general"
        self._updating_ui = False
        self._core_connected = True
        self._core_detail = "Rust Core Connected"

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ------------------------------------------------------------------
        # 1. Unified V3 Header Bar + Segmented Section Switcher
        # ------------------------------------------------------------------
        header_bar = QFrame()
        header_bar.setObjectName("SettingsHeaderBar")
        header = QHBoxLayout(header_bar)
        header.setContentsMargins(20, 14, 20, 12)
        header.setSpacing(12)

        title_box = QVBoxLayout()
        title_box.setSpacing(3)
        title_row = QHBoxLayout()
        title_row.setSpacing(10)

        title = QLabel("Settings")
        title.setObjectName("PageTitle")

        seg_host = QFrame()
        seg_host.setObjectName("SettingsSegHost")
        seg_lay = QHBoxLayout(seg_host)
        seg_lay.setContentsMargins(3, 3, 3, 3)
        seg_lay.setSpacing(3)
        self._seg_btns: dict[str, QPushButton] = {}
        for sec_key, sec_lbl in (("general", "General && Engine"), ("diagnostics", "Diagnostics && Logs")):
            sbtn = QPushButton(sec_lbl)
            sbtn.setObjectName("ViewSegBtn")
            sbtn.setProperty("active", sec_key == "general")
            sbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            sbtn.clicked.connect(lambda _c=False, s=sec_key: self.set_section(s))
            seg_lay.addWidget(sbtn)
            self._seg_btns[sec_key] = sbtn

        title_row.addWidget(make_page_title_icon("nav_settings"), 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(title)
        title_row.addWidget(seg_host, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)

        sub = QLabel(
            "About BatchPilot, notifications, appearance, local storage, browser automation, and diagnostics"
        )
        sub.setObjectName("PageSubtitle")
        title_box.addLayout(title_row)
        title_box.addWidget(sub)
        header.addLayout(title_box, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        open_data_btn = QPushButton("Open Data Folder")
        open_data_btn.setObjectName("SecondaryButton")
        open_data_btn.setIcon(make_icon("folder", "#CBD5E1", 14))
        open_data_btn.clicked.connect(self._open_data_dir)

        refresh_btn = QPushButton("Refresh")
        refresh_btn.setObjectName("SecondaryButton")
        refresh_btn.setIcon(make_icon("refresh", "#CBD5E1", 14))
        refresh_btn.clicked.connect(self.refresh)

        save_btn = QPushButton("Save Settings")
        save_btn.setObjectName("PrimaryButton")
        save_btn.setIcon(make_icon("save", "#FFFFFF", 14))
        save_btn.clicked.connect(self._save_settings)

        actions.addWidget(open_data_btn)
        actions.addWidget(refresh_btn)
        actions.addWidget(make_vdivider())
        actions.addWidget(save_btn)
        header.addLayout(actions)
        root.addWidget(header_bar)

        # ------------------------------------------------------------------
        # 2. Stacked Content: General & Engine / Diagnostics & Logs
        # ------------------------------------------------------------------
        self._stack = QStackedWidget()
        root.addWidget(self._stack, 1)

        self._build_general_tab()
        self._build_diagnostics_tab()
        self.set_section("general")

    def _build_general_tab(self) -> None:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        host = QWidget()
        host.setObjectName("SettingsScrollHost")
        shell = QHBoxLayout(host)
        shell.setContentsMargins(24, 18, 24, 24)
        shell.setSpacing(0)

        col_wrap = QWidget()
        col_wrap.setMinimumWidth(560)
        col_wrap.setMaximumWidth(820)
        col_wrap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        col = QVBoxLayout(col_wrap)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(14)

        # Card 1: About BatchPilot
        about_card = QFrame()
        about_card.setObjectName("AboutCard")
        about_lay = QVBoxLayout(about_card)
        about_lay.setContentsMargins(24, 22, 24, 20)
        about_lay.setSpacing(5)
        about_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._about_icon_label = QLabel()
        self._about_icon_label.setObjectName("AboutAppIcon")
        self._about_icon_label.setFixedSize(56, 56)
        self._about_icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        about_pm = load_app_pixmap(56)
        if not about_pm.isNull():
            self._about_icon_label.setPixmap(about_pm)

        self._about_title_label = QLabel("BatchPilot")
        self._about_title_label.setObjectName("AboutAppTitle")
        self._about_title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._about_version_label = QLabel("v1.0.4")
        self._about_version_label.setObjectName("ChipBadge")
        self._about_version_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._about_tagline_label = QLabel("Take Control of your every upload.")
        self._about_tagline_label.setObjectName("AboutTagline")
        self._about_tagline_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._about_author_label = QLabel("Developed by jjsiew-2014-art")
        self._about_author_label.setObjectName("MetaText")
        self._about_author_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        about_lay.addWidget(self._about_icon_label, 0, Qt.AlignmentFlag.AlignCenter)
        about_lay.addSpacing(4)
        about_lay.addWidget(self._about_title_label, 0, Qt.AlignmentFlag.AlignCenter)
        about_lay.addWidget(self._about_version_label, 0, Qt.AlignmentFlag.AlignCenter)
        about_lay.addSpacing(2)
        about_lay.addWidget(self._about_tagline_label, 0, Qt.AlignmentFlag.AlignCenter)
        about_lay.addWidget(self._about_author_label, 0, Qt.AlignmentFlag.AlignCenter)
        col.addWidget(about_card)

        # Card 2: General (Appearance & Language)
        gen_card = QFrame()
        gen_card.setObjectName("SettingsCard")
        gen_lay = QVBoxLayout(gen_card)
        gen_lay.setContentsMargins(18, 16, 18, 16)
        gen_lay.setSpacing(12)

        gen_title = QLabel("General")
        gen_title.setObjectName("SectionTitle")
        gen_lay.addWidget(gen_title)

        app_row = QHBoxLayout()
        app_row.setSpacing(12)
        app_info = QVBoxLayout()
        app_info.setSpacing(2)
        app_lbl = QLabel("Appearance")
        app_lbl.setObjectName("SettingRowTitle")
        app_desc = QLabel("Choose how BatchPilot renders across the application (System, Light, or Dark).")
        app_desc.setObjectName("MetaText")
        app_desc.setWordWrap(True)
        app_info.addWidget(app_lbl)
        app_info.addWidget(app_desc)

        self._appearance_combo = QComboBox()
        self._appearance_combo.setMinimumWidth(210)
        self._appearance_combo.setMaximumWidth(230)
        self._appearance_combo.addItem("System", "system")
        self._appearance_combo.addItem("Light", "light")
        self._appearance_combo.addItem("Dark", "dark")
        cur_mode = get_theme_mode()
        idx_mode = self._appearance_combo.findData(cur_mode)
        self._appearance_combo.setCurrentIndex(idx_mode if idx_mode >= 0 else 2)
        self._appearance_combo.currentIndexChanged.connect(self._on_appearance_changed)

        app_row.addLayout(app_info, 1)
        app_row.addWidget(self._appearance_combo, 0, Qt.AlignmentFlag.AlignVCenter)
        gen_lay.addLayout(app_row)

        gen_lay.addWidget(make_divider())

        lang_row = QHBoxLayout()
        lang_row.setSpacing(12)
        lang_info = QVBoxLayout()
        lang_info.setSpacing(2)
        lang_lbl = QLabel("Language")
        lang_lbl.setObjectName("SettingRowTitle")
        lang_desc = QLabel("Choose the display language for BatchPilot (English or Simplified Chinese).")
        lang_desc.setObjectName("MetaText")
        lang_desc.setWordWrap(True)
        lang_info.addWidget(lang_lbl)
        lang_info.addWidget(lang_desc)

        self._language_combo = QComboBox()
        self._language_combo.setProperty("_bp_i18n_skip", True)
        self._language_combo.setMinimumWidth(210)
        self._language_combo.setMaximumWidth(230)
        self._language_combo.addItem("English", "en")
        self._language_combo.addItem("简体中文", "zh_CN")
        cur_lang = get_language()
        idx_lang = self._language_combo.findData(cur_lang)
        self._language_combo.setCurrentIndex(idx_lang if idx_lang >= 0 else 0)
        self._language_combo.currentIndexChanged.connect(self._on_language_changed)

        lang_row.addLayout(lang_info, 1)
        lang_row.addWidget(self._language_combo, 0, Qt.AlignmentFlag.AlignVCenter)
        gen_lay.addLayout(lang_row)
        col.addWidget(gen_card)

        # Card 3: System Notifications
        notif_card = QFrame()
        notif_card.setObjectName("SettingsCard")
        n_lay = QVBoxLayout(notif_card)
        n_lay.setContentsMargins(18, 16, 18, 16)
        n_lay.setSpacing(10)

        n_hdr = QHBoxLayout()
        n_title = QLabel("System Notifications")
        n_title.setObjectName("SectionTitle")
        test_notif_btn = QPushButton("Send Test Notification")
        test_notif_btn.setObjectName("SecondaryButton")
        test_notif_btn.clicked.connect(self._send_test_notification)
        n_hdr.addWidget(n_title)
        n_hdr.addStretch(1)
        n_hdr.addWidget(test_notif_btn)
        n_lay.addLayout(n_hdr)

        n_note = QLabel(
            "High-signal desktop alerts surface natively for upload completions, errors, and action prompts while BatchPilot is open."
        )
        n_note.setWordWrap(True)
        n_note.setObjectName("MetaText")
        n_lay.addWidget(n_note)

        master_box = QFrame()
        master_box.setObjectName("SubtleGroup")
        mbl = QHBoxLayout(master_box)
        mbl.setContentsMargins(12, 10, 12, 10)
        mbl.setSpacing(18)
        self._notif_enabled = QCheckBox("Enable Notifications")
        self._notif_desktop = QCheckBox("Native Desktop Toasts")
        self._notif_sound = QCheckBox("Play Sound")
        for cb in (self._notif_enabled, self._notif_desktop, self._notif_sound):
            cb.setChecked(True)
            mbl.addWidget(cb)
        mbl.addStretch(1)
        n_lay.addWidget(master_box)

        ev_lbl = QLabel("Notification Triggers")
        ev_lbl.setObjectName("FieldLabel")
        n_lay.addWidget(ev_lbl)

        ev_grid = QGridLayout()
        ev_grid.setSpacing(8)
        self._notif_event_cbs: dict[str, QCheckBox] = {}
        ev_defs = [
            ("upload_started", "Upload Started"),
            ("upload_completed", "Upload Completed"),
            ("video_published", "Video Published / Verified"),
            ("upload_failed", "Upload Failed"),
            ("authentication_required", "Authentication Required"),
            ("manual_attention_required", "Manual Attention Required"),
        ]
        for idx, (key, label) in enumerate(ev_defs):
            cb = QCheckBox(label)
            cb.setChecked(True)
            self._notif_event_cbs[key] = cb
            ev_grid.addWidget(cb, idx // 2, idx % 2)
        n_lay.addLayout(ev_grid)

        n_lay.addWidget(make_divider())

        n_foot = QHBoxLayout()
        n_foot.addStretch(1)
        save_notif_btn = QPushButton("Save Notification Preferences")
        save_notif_btn.setObjectName("AccentButton")
        save_notif_btn.setIcon(make_icon("save", "#A5AAFF", 13))
        save_notif_btn.clicked.connect(self._save_notification_preferences)
        n_foot.addWidget(save_notif_btn)
        n_lay.addLayout(n_foot)
        col.addWidget(notif_card)

        # Card 4: Core Engine & Local Storage
        sys_card = QFrame()
        sys_card.setObjectName("SettingsCard")
        sys_lay = QVBoxLayout(sys_card)
        sys_lay.setContentsMargins(18, 16, 18, 16)
        sys_lay.setSpacing(10)

        sys_hdr = QHBoxLayout()
        sys_hdr.setSpacing(8)
        sys_title = QLabel("Core Engine & Local Storage")
        sys_title.setObjectName("SectionTitle")

        self._core_status_pill = QFrame()
        self._core_status_pill.setObjectName("CoreStatusPill")
        pill_lay = QHBoxLayout(self._core_status_pill)
        pill_lay.setContentsMargins(9, 3, 10, 3)
        pill_lay.setSpacing(6)
        self._core_status_dot = QLabel("●")
        self._core_status_label = QLabel("Rust Core Connected")
        pill_lay.addWidget(self._core_status_dot)
        pill_lay.addWidget(self._core_status_label)

        sys_hdr.addWidget(sys_title)
        sys_hdr.addStretch(1)
        sys_hdr.addWidget(self._core_status_pill)
        sys_lay.addLayout(sys_hdr)

        info_box = QFrame()
        info_box.setObjectName("SubtleGroup")
        ibl = QVBoxLayout(info_box)
        ibl.setContentsMargins(12, 10, 12, 10)
        self._sys_info_label = QLabel("Loading Core Engine information…")
        self._sys_info_label.setWordWrap(True)
        self._sys_info_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._sys_info_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._sys_info_label.setStyleSheet("color: #CBD5E1; font-size: 12px; line-height: 1.4;")
        ibl.addWidget(self._sys_info_label)
        sys_lay.addWidget(info_box)

        sys_btns = QHBoxLayout()
        sys_btns.setSpacing(8)
        backup_btn = QPushButton("Create SQLite Backup")
        backup_btn.setObjectName("AccentButton")
        backup_btn.setIcon(make_icon("save", "#A5AAFF", 13))
        backup_btn.clicked.connect(self._backup_db)

        integrity_btn = QPushButton("Check DB Integrity")
        integrity_btn.setObjectName("SecondaryButton")
        integrity_btn.setIcon(make_icon("check_all", "#CBD5E1", 13))
        integrity_btn.clicked.connect(self._check_integrity)

        reconnect_btn = QPushButton("Reconnect Core")
        reconnect_btn.setObjectName("SecondaryButton")
        reconnect_btn.setIcon(make_icon("refresh", "#CBD5E1", 13))
        reconnect_btn.clicked.connect(self._reconnect)
        self._reconnect_btn = reconnect_btn

        sys_btns.addWidget(backup_btn)
        sys_btns.addWidget(integrity_btn)
        sys_btns.addWidget(reconnect_btn)
        sys_btns.addStretch(1)
        sys_lay.addLayout(sys_btns)
        self.set_connection_state(True, "Rust Core Connected")
        col.addWidget(sys_card)

        # Card 5: Browser Automation & Login Engine
        browser_card = QFrame()
        browser_card.setObjectName("SettingsCard")
        b_lay = QVBoxLayout(browser_card)
        b_lay.setContentsMargins(18, 16, 18, 16)
        b_lay.setSpacing(10)

        b_title = QLabel("Browser Automation & Login Engine")
        b_title.setObjectName("SectionTitle")
        b_lay.addWidget(b_title)

        det_box = QFrame()
        det_box.setObjectName("SubtleGroup")
        dbl = QVBoxLayout(det_box)
        dbl.setContentsMargins(10, 8, 10, 8)
        detected = detect_system_browsers()
        det_parts = [f"{k}: {v}" for k, v in detected.items()] or ["Playwright Bundled Chromium detected"]
        self._detected_browsers_raw = "Detected Browsers: " + " · ".join(det_parts)
        self._detected_browsers_lbl = QLabel(tr(self._detected_browsers_raw))
        self._detected_browsers_lbl.setWordWrap(True)
        self._detected_browsers_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._detected_browsers_lbl.setStyleSheet("color: #38C998; font-size: 11px;")
        dbl.addWidget(self._detected_browsers_lbl)
        b_lay.addWidget(det_box)

        self._browser_channel = QComboBox()
        self._browser_channel.addItem(
            "Auto (Recommended — System Chrome → Edge → Bundled Chromium)",
            "auto",
        )
        self._browser_channel.addItem("System Google Chrome (channel='chrome')", "chrome")
        self._browser_channel.addItem("System Microsoft Edge (channel='msedge')", "msedge")
        self._browser_channel.addItem("Playwright Bundled Chromium (channel='chromium')", "chromium")
        b_lay.addWidget(make_field_group("Preferred Browser Engine", self._browser_channel))

        self._browser_exe_path = QLineEdit()
        self._browser_exe_path.setPlaceholderText(
            "Optional custom executable path (leave blank to auto-detect)"
        )
        b_lay.addWidget(make_field_group("Custom Browser Executable Path", self._browser_exe_path))

        self._auto_verify_cb = QCheckBox(
            "Automatically run 'Verify Identity' after closing the manual login browser"
        )
        self._auto_verify_cb.setChecked(True)
        b_lay.addWidget(self._auto_verify_cb)
        col.addWidget(browser_card)
        col.addStretch(1)

        shell.addStretch(1)
        shell.addWidget(col_wrap, 100)
        shell.addStretch(1)
        scroll.setWidget(host)
        self._stack.addWidget(scroll)

    def _build_diagnostics_tab(self) -> None:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        host = QWidget()
        host.setObjectName("SettingsScrollHost")
        root = QVBoxLayout(host)
        root.setContentsMargins(16, 14, 16, 16)
        root.setSpacing(12)

        # System & Database Health Card
        sys_card = QFrame()
        sys_card.setObjectName("SettingsCard")
        sys_lay = QVBoxLayout(sys_card)
        sys_lay.setContentsMargins(16, 12, 16, 12)
        sys_lay.setSpacing(8)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        sys_title = QLabel("System & Database Health")
        sys_title.setObjectName("SectionTitle")
        self._integrity_badge = StatusBadge("Not Checked", "pending")
        check_btn = QPushButton("Check DB Integrity")
        check_btn.setObjectName("SecondaryButton")
        check_btn.setIcon(make_icon("check_all", "#CBD5E1", 13))
        check_btn.clicked.connect(self._check_integrity)
        top_row.addWidget(sys_title)
        top_row.addWidget(self._integrity_badge)
        top_row.addStretch(1)
        top_row.addWidget(check_btn)
        sys_lay.addLayout(top_row)

        self._diag_sys_label = QLabel("Loading Core diagnostics…")
        self._diag_sys_label.setWordWrap(True)
        self._diag_sys_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._diag_sys_label.setStyleSheet("color: #CBD5E1; font-size: 12px;")
        sys_lay.addWidget(self._diag_sys_label)
        root.addWidget(sys_card)

        # Backups & Recovery Split
        mid_row = QHBoxLayout()
        mid_row.setSpacing(12)

        bk_card = QFrame()
        bk_card.setObjectName("SettingsCard")
        bk_lay = QVBoxLayout(bk_card)
        bk_lay.setContentsMargins(14, 12, 14, 12)
        bk_lay.setSpacing(6)
        bk_t = QLabel("Recent SQLite Backups")
        bk_t.setObjectName("SectionTitle")
        bk_lay.addWidget(bk_t)
        self._backups_table = QTableWidget(0, 3)
        self._backups_table.setObjectName("SettingsTable")
        self._backups_table.setHorizontalHeaderLabels(["Created", "Size", "Backup File"])
        self._backups_table.verticalHeader().setVisible(False)
        self._backups_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._backups_table.setAlternatingRowColors(True)
        self._backups_table.setShowGrid(False)
        self._backups_table.setColumnWidth(0, 145)
        self._backups_table.setColumnWidth(1, 80)
        self._backups_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._backups_table.setMinimumHeight(160)
        bk_lay.addWidget(self._backups_table)
        mid_row.addWidget(bk_card, 1)

        rec_card = QFrame()
        rec_card.setObjectName("SettingsCard")
        rec_lay = QVBoxLayout(rec_card)
        rec_lay.setContentsMargins(14, 12, 14, 12)
        rec_lay.setSpacing(6)
        rec_t = QLabel("Recent Recovery Events")
        rec_t.setObjectName("SectionTitle")
        rec_lay.addWidget(rec_t)
        self._recovery_table = QTableWidget(0, 3)
        self._recovery_table.setObjectName("SettingsTable")
        self._recovery_table.setHorizontalHeaderLabels(["Time", "Action / Outcome", "Task"])
        self._recovery_table.verticalHeader().setVisible(False)
        self._recovery_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._recovery_table.setAlternatingRowColors(True)
        self._recovery_table.setShowGrid(False)
        self._recovery_table.setColumnWidth(0, 145)
        self._recovery_table.setColumnWidth(2, 110)
        self._recovery_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._recovery_table.setMinimumHeight(160)
        rec_lay.addWidget(self._recovery_table)
        mid_row.addWidget(rec_card, 1)
        root.addLayout(mid_row)

        # Notifications History Card
        notif_card = QFrame()
        notif_card.setObjectName("SettingsCard")
        notif_lay = QVBoxLayout(notif_card)
        notif_lay.setContentsMargins(14, 12, 14, 12)
        notif_lay.setSpacing(6)
        nt_title = QLabel("Recent Notification History")
        nt_title.setObjectName("SectionTitle")
        notif_lay.addWidget(nt_title)
        self._notif_table = QTableWidget(0, 4)
        self._notif_table.setObjectName("SettingsTable")
        self._notif_table.setHorizontalHeaderLabels(["Time", "Event", "Title", "Status"])
        self._notif_table.verticalHeader().setVisible(False)
        self._notif_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._notif_table.setAlternatingRowColors(True)
        self._notif_table.setShowGrid(False)
        self._notif_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._notif_table.setMinimumHeight(140)
        notif_lay.addWidget(self._notif_table)
        root.addWidget(notif_card)

        # Redacted Log Tail Card
        log_card = QFrame()
        log_card.setObjectName("SettingsCard")
        log_lay = QVBoxLayout(log_card)
        log_lay.setContentsMargins(14, 12, 14, 12)
        log_lay.setSpacing(6)
        lt_row = QHBoxLayout()
        lt_title = QLabel("Desktop Application Log Tail (Redacted)")
        lt_title.setObjectName("SectionTitle")
        self._log_path_label = QLabel("")
        self._log_path_label.setObjectName("MetaText")
        lt_row.addWidget(lt_title)
        lt_row.addStretch(1)
        lt_row.addWidget(self._log_path_label)
        log_lay.addLayout(lt_row)

        self._log_view = QPlainTextEdit()
        self._log_view.setObjectName("SettingsLogView")
        self._log_view.setReadOnly(True)
        self._log_view.setMinimumHeight(180)
        log_lay.addWidget(self._log_view)
        root.addWidget(log_card)

        scroll.setWidget(host)
        self._stack.addWidget(scroll)

    def set_section(self, section: str) -> None:
        self._section = section if section in ("general", "diagnostics") else "general"
        for k, btn in self._seg_btns.items():
            btn.setProperty("active", k == self._section)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._stack.setCurrentIndex(0 if self._section == "general" else 1)

    def refresh(self) -> None:
        self._core.call_async(
            "GET_SYSTEM_INFO",
            {},
            on_success=self._render_sys_info,
            on_error=lambda err: self._notify(f"System info failed: {err}", True),
        )
        self._core.call_async("GET_SETTINGS", {}, on_success=self._render_settings)
        self._core.call_async(
            "GET_NOTIFICATION_PREFERENCES",
            {},
            on_success=self._render_notification_preferences,
        )
        self._core.call_async("LIST_BACKUPS", {"limit": 20}, on_success=self._on_backups)
        self._core.call_async("LIST_RECOVERY_EVENTS", {"limit": 25}, on_success=self._on_recovery)
        self._core.call_async("LIST_NOTIFICATION_HISTORY", {"limit": 25}, on_success=self._on_notifs)

    def _render_sys_info(self, info: dict[str, Any]) -> None:
        self._last_sys_info = dict(info)
        paths = info.get("paths") or {}
        self._root_data_dir = str(paths.get("root_dir") or "")
        self._logs_dir = str(
            paths.get("logs_dir") or (Path(self._root_data_dir) / "logs" if self._root_data_dir else "")
        )
        migs = info.get("migrations") or []
        mig_str = ", ".join(f"v{m['version']}" for m in migs)
        summary = (
            f"App Version: {info.get('app_version') or info.get('core_version')} (Build {info.get('build_number', 100)})  |  "
            f"Protocol: v{info.get('protocol_version')}  |  Schema: v{info.get('db_migration_version', len(migs))}  |  "
            f"Platform: {info.get('os')}/{info.get('arch')}\n"
            f"Data Root: {paths.get('root_dir')}\n"
            f"SQLite DB: {paths.get('database_file')}\n"
            f"Profiles Dir: {paths.get('profiles_dir')}\n"
            f"Backups Dir: {paths.get('backups_dir')}\n"
            f"Applied Migrations: {mig_str}"
        )
        self._sys_info_label.setText(tr(summary))
        diag_summary = (
            f"Version: {info.get('app_version') or info.get('core_version')} (Build {info.get('build_number', 100)})  ·  "
            f"Schema v{info.get('db_migration_version')}  ·  Platform: {info.get('os')}/{info.get('arch')}\n"
            f"Database: {paths.get('database_file')}\n"
            f"Profiles: {paths.get('profiles_dir')}  ·  Diagnostics: {paths.get('diagnostics_dir')}"
        )
        self._diag_sys_label.setText(tr(diag_summary))
        self._load_log_tail()

    def _load_log_tail(self) -> None:
        if not self._logs_dir:
            self._log_view.setPlainText("Logs directory not resolved yet.")
            return
        log_file = Path(self._logs_dir) / "desktop.log"
        self._log_path_label.setText(str(log_file))
        if not log_file.is_file():
            self._log_view.setPlainText("No desktop.log entries recorded yet.")
            return
        try:
            lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()[-150:]
            self._log_view.setPlainText(redact_sensitive_text("\n".join(lines)))
        except Exception as exc:
            self._log_view.setPlainText(f"Could not read log file: {exc}")

    def _on_backups(self, res: dict[str, Any]) -> None:
        rows = list(res.get("backups") or [])
        self._backups_table.setRowCount(0)
        self._backups_table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            self._backups_table.setItem(i, 0, QTableWidgetItem(str(row.get("created_at") or "")[:19]))
            sz = int(row.get("file_size") or 0)
            self._backups_table.setItem(i, 1, QTableWidgetItem(f"{sz / 1024:.1f} KB" if sz else "-"))
            self._backups_table.setItem(i, 2, QTableWidgetItem(str(row.get("file_path") or row.get("filename") or "")))

    def _on_recovery(self, res: dict[str, Any]) -> None:
        events = list(res.get("events") or [])
        self._recovery_table.setRowCount(0)
        self._recovery_table.setRowCount(len(events))
        for i, ev in enumerate(events):
            self._recovery_table.setItem(i, 0, QTableWidgetItem(str(ev.get("created_at") or "")[:19]))
            msg = f"{ev.get('action', '')}: {ev.get('outcome', '')} — {ev.get('notes') or ev.get('reason') or ''}"
            self._recovery_table.setItem(i, 1, QTableWidgetItem(msg))
            self._recovery_table.setItem(i, 2, QTableWidgetItem(str(ev.get("task_id") or "")[:12]))

    def _on_notifs(self, res: dict[str, Any]) -> None:
        notifs = list(res.get("notifications") or [])
        self._notif_table.setRowCount(0)
        self._notif_table.setRowCount(len(notifs))
        for i, n in enumerate(notifs):
            self._notif_table.setItem(i, 0, QTableWidgetItem(str(n.get("created_at") or "")[:19]))
            self._notif_table.setItem(i, 1, QTableWidgetItem(str(n.get("event_type") or "")))
            self._notif_table.setItem(i, 2, QTableWidgetItem(str(n.get("title") or "")))
            self._notif_table.setItem(i, 3, QTableWidgetItem(str(n.get("delivery_status") or n.get("severity") or "")))

    def _render_settings(self, res: dict[str, Any]) -> None:
        settings = res.get("settings") or {}
        self._updating_ui = True
        try:
            if "ui.appearance" in settings:
                mode = str(settings["ui.appearance"] or "dark").strip().lower()
                idx_app = self._appearance_combo.findData(mode)
                if idx_app >= 0:
                    self._appearance_combo.setCurrentIndex(idx_app)
                if mode != get_theme_mode():
                    apply_theme(mode)

            if "ui.language" in settings:
                lang = normalize_language(str(settings["ui.language"] or "en"))
                idx_lang = self._language_combo.findData(lang)
                if idx_lang >= 0:
                    self._language_combo.setCurrentIndex(idx_lang)
                if lang != get_language():
                    apply_language(lang)

            if "browser.channel" in settings:
                idx = self._browser_channel.findData(str(settings["browser.channel"]))
                if idx >= 0:
                    self._browser_channel.setCurrentIndex(idx)
            if "browser.executable_path" in settings:
                self._browser_exe_path.setText(str(settings["browser.executable_path"] or ""))
            if "browser.auto_verify_after_login" in settings:
                self._auto_verify_cb.setChecked(bool(settings["browser.auto_verify_after_login"]))
        finally:
            self._updating_ui = False

    def _on_appearance_changed(self) -> None:
        if self._updating_ui:
            return
        mode = str(self._appearance_combo.currentData() or "dark")
        eff = apply_theme(mode)
        self._core.call_async(
            "SET_SETTING",
            {"key": "ui.appearance", "value": mode},
            on_error=lambda err: self._notify(f"Save appearance failed: {err}", True),
        )
        self._notify(tr(f"Appearance updated ({mode.title()} → {eff.title()})."))

    def _on_language_changed(self) -> None:
        if self._updating_ui:
            return
        lang = normalize_language(str(self._language_combo.currentData() or "en"))
        applied = apply_language(lang)
        self._core.call_async(
            "SET_SETTING",
            {"key": "ui.language", "value": applied},
            on_error=lambda err: self._notify(f"Save setting failed: {err}", True),
        )
        if applied == "zh_CN":
            self._notify(tr("Language preference updated to Simplified Chinese."))
        else:
            self._notify("Language preference updated to English.")

    def _render_notification_preferences(self, prefs: dict[str, Any]) -> None:
        self._notif_enabled.setChecked(bool(prefs.get("enabled", True)))
        self._notif_desktop.setChecked(bool(prefs.get("desktop_enabled", True)))
        self._notif_sound.setChecked(bool(prefs.get("sound_enabled", True)))
        for key, cb in self._notif_event_cbs.items():
            cb.setChecked(bool(prefs.get(key, True)))

    def _save_notification_preferences(self) -> None:
        payload: dict[str, Any] = {
            "enabled": self._notif_enabled.isChecked(),
            "desktop_enabled": self._notif_desktop.isChecked(),
            "sound_enabled": self._notif_sound.isChecked(),
        }
        for key, cb in self._notif_event_cbs.items():
            payload[key] = cb.isChecked()
        self._core.call_async(
            "UPDATE_NOTIFICATION_PREFERENCES",
            payload,
            on_success=lambda _r: self._notify("Notification preferences saved."),
            on_error=lambda err: self._notify(f"Save notification preferences failed: {err}", True),
        )

    def _send_test_notification(self) -> None:
        if self._workers is None:
            self._notify("Worker manager not attached.", True)
            return
        self._workers.send_test_notification_async(
            on_success=lambda _r: (self._notify("Test notification dispatched."), self.refresh()),
            on_error=lambda err: self._notify(f"Test notification failed: {err}", True),
        )

    def _save_settings(self) -> None:
        pairs = [
            ("ui.appearance", self._appearance_combo.currentData()),
            ("ui.language", self._language_combo.currentData()),
            ("browser.channel", self._browser_channel.currentData()),
            ("browser.executable_path", self._browser_exe_path.text().strip()),
            ("browser.auto_verify_after_login", self._auto_verify_cb.isChecked()),
        ]
        for key, value in pairs:
            self._core.call_async(
                "SET_SETTING",
                {"key": key, "value": value},
                on_error=lambda err: self._notify(f"Save setting failed: {err}", True),
            )
        self._notify(tr("Application & Browser Engine settings persisted to SQLite."))

    def _backup_db(self) -> None:
        self._core.call_async(
            "BACKUP_DATABASE",
            {"label": "manual"},
            on_success=lambda res: (
                self._notify(f"Backup created: {res.get('backup_path')}"),
                self.refresh(),
            ),
            on_error=lambda err: self._notify(f"Database backup failed: {err}", True),
        )

    def _check_integrity(self) -> None:
        self._core.call_async(
            "CHECK_DATABASE_INTEGRITY",
            {},
            on_success=self._on_integrity,
            on_error=lambda err: self._notify(f"Integrity check failed: {err}", True),
        )

    def _on_integrity(self, res: dict[str, Any]) -> None:
        ok = bool(res.get("integrity_ok") or res.get("ok") or res.get("integrity") == "ok")
        status_text = "PASS (SQLite OK)" if ok else f"FAIL ({res.get('messages') or res.get('message', 'error')})"
        self._integrity_badge.set_status(status_text, "ok" if ok else "failed")
        self._notify(f"SQLite Integrity Check: {status_text}", is_error=not ok)

    def _open_data_dir(self) -> None:
        if not self._root_data_dir:
            return
        p = Path(self._root_data_dir)
        p.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))

    def refresh_language(self) -> None:
        """Re-apply localized dynamic labels in Settings."""
        self.set_connection_state(self._core_connected, self._core_detail)
        if hasattr(self, "_detected_browsers_raw"):
            self._detected_browsers_lbl.setText(tr(self._detected_browsers_raw))
        if hasattr(self, "_last_sys_info") and self._last_sys_info:
            self._render_sys_info(self._last_sys_info)

    def refresh_theme(self) -> None:
        """Re-apply theme-aware styling on dynamically built Settings controls."""
        self.set_connection_state(self._core_connected, self._core_detail)

    def set_connection_state(self, connected: bool, detail: str = "") -> None:
        """Update the live Rust Core connection status pill inside Core Engine & Local Storage."""
        self._core_connected = connected
        self._core_detail = detail or ("Rust Core Connected" if connected else "Core Disconnected")
        light = is_light_theme()
        if connected:
            pill_qss = (
                "QFrame#CoreStatusPill { background-color: #ECFDF5; border: 1px solid #6EE7B7; border-radius: 11px; }"
                if light
                else "QFrame#CoreStatusPill { background-color: #142B22; border: 1px solid #1F6248; border-radius: 11px; }"
            )
            dot_col = "#047857" if light else "#38C998"
            lbl_col = "#047857" if light else "#6EE7B7"
            self._reconnect_btn.setObjectName("SecondaryButton")
        else:
            pill_qss = (
                "QFrame#CoreStatusPill { background-color: #FEF2F2; border: 1px solid #FCA5A5; border-radius: 11px; }"
                if light
                else "QFrame#CoreStatusPill { background-color: #2F191E; border: 1px solid #6E2832; border-radius: 11px; }"
            )
            dot_col = "#DC2626" if light else "#F16D75"
            lbl_col = "#B91C1C" if light else "#FCA5A5"
            self._reconnect_btn.setObjectName("DangerButton")

        self._core_status_pill.setStyleSheet(pill_qss)
        self._core_status_dot.setStyleSheet(
            f"color: {dot_col}; font-size: 11px; background: transparent; border: none;"
        )
        self._core_status_label.setStyleSheet(
            f"color: {lbl_col}; font-size: 11px; font-weight: 600; background: transparent; border: none;"
        )
        self._core_status_label.setText(tr(self._core_detail))
        self._reconnect_btn.style().unpolish(self._reconnect_btn)
        self._reconnect_btn.style().polish(self._reconnect_btn)
