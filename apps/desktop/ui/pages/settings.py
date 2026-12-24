"""Settings page — Premium Dark/Light Bento design for General & Engine and Diagnostics & Logs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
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
from ui.components.channel_widgets import ChannelKpiCard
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


def _fmt_ts(raw: Any) -> str:
    s = str(raw or "").strip()
    if not s:
        return "—"
    return s[:19].replace("T", " ")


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
        self._raw_log_lines: list[str] = []
        self._log_level_filter: str = "all"
        self._last_sys_info: dict[str, Any] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ------------------------------------------------------------------
        # 1. Unified Header Bar + Segmented Section Switcher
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

        title = QLabel(tr("Settings"))
        title.setObjectName("PageTitle")

        seg_host = QFrame()
        seg_host.setObjectName("SettingsSegHost")
        seg_lay = QHBoxLayout(seg_host)
        seg_lay.setContentsMargins(3, 3, 3, 3)
        seg_lay.setSpacing(3)
        self._seg_btns: dict[str, QPushButton] = {}
        for sec_key, sec_lbl in (
            ("general", "General && Engine"),
            ("diagnostics", "Diagnostics && Logs"),
        ):
            sbtn = QPushButton(tr(sec_lbl))
            sbtn.setObjectName("ViewSegBtn")
            sbtn.setProperty("active", "true" if sec_key == "general" else "false")
            sbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            sbtn.clicked.connect(lambda _c=False, s=sec_key: self.set_section(s))
            seg_lay.addWidget(sbtn)
            self._seg_btns[sec_key] = sbtn

        title_row.addWidget(make_page_title_icon("nav_settings"), 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(title)
        title_row.addWidget(seg_host, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)

        sub = QLabel(
            tr("About BatchPilot, notifications, appearance, local storage, browser automation, and diagnostics")
        )
        sub.setObjectName("PageSubtitle")
        title_box.addLayout(title_row)
        title_box.addWidget(sub)
        header.addLayout(title_box, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self._open_data_btn = QPushButton(tr("Open Data Folder"))
        self._open_data_btn.setObjectName("SecondaryButton")
        self._open_data_btn.clicked.connect(self._open_data_dir)

        self._refresh_btn = QPushButton(tr("Refresh"))
        self._refresh_btn.setObjectName("SecondaryButton")
        self._refresh_btn.clicked.connect(self.refresh)

        self._save_btn = QPushButton(tr("Save Settings"))
        self._save_btn.setObjectName("PrimaryButton")
        self._save_btn.clicked.connect(self._save_settings)

        actions.addWidget(self._open_data_btn)
        actions.addWidget(self._refresh_btn)
        actions.addWidget(make_vdivider())
        actions.addWidget(self._save_btn)
        header.addLayout(actions)
        root.addWidget(header_bar)

        # ------------------------------------------------------------------
        # 2. Stacked Content: General & Engine / Diagnostics & Logs
        # ------------------------------------------------------------------
        self._stack = QStackedWidget()
        self._stack.setObjectName("SettingsTransparentHost")
        root.addWidget(self._stack, 1)

        self._build_general_tab()
        self._build_diagnostics_tab()
        self._sync_icons()
        self.set_section("general")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _make_card_header(
        self, icon_name: str, title_text: str
    ) -> tuple[QHBoxLayout, QLabel]:
        row = QHBoxLayout()
        row.setSpacing(8)
        ic_lbl = QLabel()
        ic_lbl.setObjectName("SettingsCardIcon")
        ic_lbl.setFixedSize(26, 26)
        ic_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ic_lbl.setProperty("_icon_name", icon_name)
        ttl = QLabel(tr(title_text))
        ttl.setObjectName("SectionTitle")
        row.addWidget(ic_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(ttl, 0, Qt.AlignmentFlag.AlignVCenter)
        return row, ic_lbl

    @staticmethod
    def _wrap_badge(text: str, status_key: str, tooltip: str = "") -> QWidget:
        host = QWidget()
        host.setObjectName("SettingsTransparentHost")
        lay = QHBoxLayout(host)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        b = StatusBadge(text, status_key)
        if tooltip:
            b.setToolTip(tooltip)
        lay.addWidget(b)
        return host

    # ------------------------------------------------------------------
    # Tab 1: General & Engine (Compact Horizontal About + 2-Col Bento)
    # ------------------------------------------------------------------
    def _build_general_tab(self) -> None:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        host = QWidget()
        host.setObjectName("SettingsScrollHost")
        outer = QVBoxLayout(host)
        outer.setContentsMargins(20, 16, 20, 20)
        outer.setSpacing(14)

        self._card_icon_labels: list[QLabel] = []

        # Compact Horizontal About & Core Status Banner
        about_card = QFrame()
        about_card.setObjectName("AboutCard")
        ab_lay = QHBoxLayout(about_card)
        ab_lay.setContentsMargins(20, 14, 20, 14)
        ab_lay.setSpacing(16)

        self._about_icon_label = QLabel()
        self._about_icon_label.setObjectName("AboutAppIcon")
        self._about_icon_label.setFixedSize(48, 48)
        self._about_icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        about_pm = load_app_pixmap(48)
        if not about_pm.isNull():
            self._about_icon_label.setPixmap(about_pm)
        ab_lay.addWidget(self._about_icon_label, 0, Qt.AlignmentFlag.AlignVCenter)

        ab_text = QVBoxLayout()
        ab_text.setSpacing(3)
        ab_title_row = QHBoxLayout()
        ab_title_row.setSpacing(8)
        self._about_title_label = QLabel("BatchPilot")
        self._about_title_label.setObjectName("AboutAppTitle")
        self._about_version_label = QLabel("v1.1.2")
        self._about_version_label.setObjectName("ChipBadge")
        self._about_version_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ab_title_row.addWidget(self._about_title_label, 0, Qt.AlignmentFlag.AlignVCenter)
        ab_title_row.addWidget(self._about_version_label, 0, Qt.AlignmentFlag.AlignVCenter)
        ab_title_row.addStretch(1)

        ab_meta_row = QHBoxLayout()
        ab_meta_row.setSpacing(10)
        self._about_tagline_label = QLabel("Take Control of your every upload.")
        self._about_tagline_label.setObjectName("AboutTagline")
        dot_sep = QLabel("·")
        dot_sep.setObjectName("MetaText")
        self._about_author_label = QLabel("Developed by jjsiew-2014-art")
        self._about_author_label.setObjectName("MetaText")
        ab_meta_row.addWidget(self._about_tagline_label)
        ab_meta_row.addWidget(dot_sep)
        ab_meta_row.addWidget(self._about_author_label)
        ab_meta_row.addStretch(1)

        ab_text.addLayout(ab_title_row)
        ab_text.addLayout(ab_meta_row)
        ab_lay.addLayout(ab_text, 1)

        # Right side of About card: Live Rust Core Connection Pill
        self._core_status_pill = QFrame()
        self._core_status_pill.setObjectName("CoreStatusPill")
        pill_lay = QHBoxLayout(self._core_status_pill)
        pill_lay.setContentsMargins(11, 5, 12, 5)
        pill_lay.setSpacing(6)
        self._core_status_dot = QLabel("●")
        self._core_status_label = QLabel("Rust Core Connected")
        pill_lay.addWidget(self._core_status_dot)
        pill_lay.addWidget(self._core_status_label)
        ab_lay.addWidget(self._core_status_pill, 0, Qt.AlignmentFlag.AlignVCenter)

        outer.addWidget(about_card)

        # Balanced 2-Column Bento Grid
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(14)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        # --- Left Top: General (Appearance & Language) ---
        gen_card = QFrame()
        gen_card.setObjectName("SettingsCard")
        gen_lay = QVBoxLayout(gen_card)
        gen_lay.setContentsMargins(18, 16, 18, 16)
        gen_lay.setSpacing(12)

        gen_hdr, gen_ic = self._make_card_header("sliders", "General")
        self._card_icon_labels.append(gen_ic)
        gen_hdr.addStretch(1)
        gen_lay.addLayout(gen_hdr)

        app_row = QHBoxLayout()
        app_row.setSpacing(12)
        app_info = QVBoxLayout()
        app_info.setSpacing(2)
        app_lbl = QLabel(tr("Appearance"))
        app_lbl.setObjectName("SettingRowTitle")
        app_desc = QLabel(tr("Choose how BatchPilot renders across the application (System, Light, or Dark)."))
        app_desc.setObjectName("MetaText")
        app_desc.setWordWrap(True)
        app_info.addWidget(app_lbl)
        app_info.addWidget(app_desc)

        self._appearance_combo = QComboBox()
        self._appearance_combo.setMinimumWidth(180)
        self._appearance_combo.setMaximumWidth(210)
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
        lang_lbl = QLabel(tr("Language"))
        lang_lbl.setObjectName("SettingRowTitle")
        lang_desc = QLabel(tr("Choose the display language for BatchPilot (English or Simplified Chinese)."))
        lang_desc.setObjectName("MetaText")
        lang_desc.setWordWrap(True)
        lang_info.addWidget(lang_lbl)
        lang_info.addWidget(lang_desc)

        self._language_combo = QComboBox()
        self._language_combo.setProperty("_bp_i18n_skip", True)
        self._language_combo.setMinimumWidth(180)
        self._language_combo.setMaximumWidth(210)
        self._language_combo.addItem("English", "en")
        self._language_combo.addItem("简体中文", "zh_CN")
        cur_lang = get_language()
        idx_lang = self._language_combo.findData(cur_lang)
        self._language_combo.setCurrentIndex(idx_lang if idx_lang >= 0 else 0)
        self._language_combo.currentIndexChanged.connect(self._on_language_changed)

        lang_row.addLayout(lang_info, 1)
        lang_row.addWidget(self._language_combo, 0, Qt.AlignmentFlag.AlignVCenter)
        gen_lay.addLayout(lang_row)
        gen_lay.addStretch(1)
        grid.addWidget(gen_card, 0, 0)

        # --- Right Top: Core Engine & Local Storage ---
        sys_card = QFrame()
        sys_card.setObjectName("SettingsCard")
        sys_lay = QVBoxLayout(sys_card)
        sys_lay.setContentsMargins(18, 16, 18, 16)
        sys_lay.setSpacing(10)

        sys_hdr, sys_ic = self._make_card_header("settings_gear", "Core Engine & Local Storage")
        self._card_icon_labels.append(sys_ic)
        sys_hdr.addStretch(1)
        sys_lay.addLayout(sys_hdr)

        info_box = QFrame()
        info_box.setObjectName("SubtleGroup")
        ibl = QVBoxLayout(info_box)
        ibl.setContentsMargins(12, 10, 12, 10)
        self._sys_info_label = QLabel(tr("Loading Core Engine information…"))
        self._sys_info_label.setObjectName("SettingsInfoText")
        self._sys_info_label.setWordWrap(True)
        self._sys_info_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._sys_info_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ibl.addWidget(self._sys_info_label)
        sys_lay.addWidget(info_box, 1)

        sys_btns = QHBoxLayout()
        sys_btns.setSpacing(8)
        self._backup_btn = QPushButton(tr("Create SQLite Backup"))
        self._backup_btn.setObjectName("AccentButton")
        self._backup_btn.clicked.connect(self._backup_db)

        self._integrity_btn = QPushButton(tr("Check DB Integrity"))
        self._integrity_btn.setObjectName("SecondaryButton")
        self._integrity_btn.clicked.connect(self._check_integrity)

        self._reconnect_btn = QPushButton(tr("Reconnect Core"))
        self._reconnect_btn.setObjectName("SecondaryButton")
        self._reconnect_btn.clicked.connect(self._reconnect)

        sys_btns.addWidget(self._backup_btn)
        sys_btns.addWidget(self._integrity_btn)
        sys_btns.addWidget(self._reconnect_btn)
        sys_btns.addStretch(1)
        sys_lay.addLayout(sys_btns)
        grid.addWidget(sys_card, 0, 1)

        # --- Left Bottom: System Notifications ---
        notif_card = QFrame()
        notif_card.setObjectName("SettingsCard")
        n_lay = QVBoxLayout(notif_card)
        n_lay.setContentsMargins(18, 16, 18, 16)
        n_lay.setSpacing(10)

        n_hdr, n_ic = self._make_card_header("info", "System Notifications")
        self._card_icon_labels.append(n_ic)
        n_hdr.addStretch(1)
        self._test_notif_btn = QPushButton(tr("Send Test Notification"))
        self._test_notif_btn.setObjectName("SecondaryButton")
        self._test_notif_btn.setFixedHeight(30)
        self._test_notif_btn.clicked.connect(self._send_test_notification)
        n_hdr.addWidget(self._test_notif_btn)
        n_lay.addLayout(n_hdr)

        n_note = QLabel(
            tr("High-signal desktop alerts surface natively for upload completions, errors, and action prompts while BatchPilot is open.")
        )
        n_note.setWordWrap(True)
        n_note.setObjectName("MetaText")
        n_lay.addWidget(n_note)

        master_box = QFrame()
        master_box.setObjectName("SubtleGroup")
        mbl = QHBoxLayout(master_box)
        mbl.setContentsMargins(12, 9, 12, 9)
        mbl.setSpacing(14)
        self._notif_enabled = QCheckBox(tr("Enable Notifications"))
        self._notif_desktop = QCheckBox(tr("Native Desktop Toasts"))
        self._notif_sound = QCheckBox(tr("Play Sound"))
        for cb in (self._notif_enabled, self._notif_desktop, self._notif_sound):
            cb.setChecked(True)
            mbl.addWidget(cb)
        mbl.addStretch(1)
        n_lay.addWidget(master_box)

        ev_lbl = QLabel(tr("Notification Triggers"))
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
            cb = QCheckBox(tr(label))
            cb.setChecked(True)
            self._notif_event_cbs[key] = cb
            ev_grid.addWidget(cb, idx // 2, idx % 2)
        n_lay.addLayout(ev_grid)
        n_lay.addStretch(1)

        n_lay.addWidget(make_divider())
        n_foot = QHBoxLayout()
        n_foot.addStretch(1)
        self._save_notif_btn = QPushButton(tr("Save Notification Preferences"))
        self._save_notif_btn.setObjectName("AccentButton")
        self._save_notif_btn.clicked.connect(self._save_notification_preferences)
        n_foot.addWidget(self._save_notif_btn)
        n_lay.addLayout(n_foot)
        grid.addWidget(notif_card, 1, 0)

        # --- Right Bottom: Browser Automation & Login Engine ---
        browser_card = QFrame()
        browser_card.setObjectName("SettingsCard")
        b_lay = QVBoxLayout(browser_card)
        b_lay.setContentsMargins(18, 16, 18, 16)
        b_lay.setSpacing(10)

        b_hdr, b_ic = self._make_card_header("globe", "Browser Automation & Login Engine")
        self._card_icon_labels.append(b_ic)
        b_hdr.addStretch(1)
        b_lay.addLayout(b_hdr)

        det_box = QFrame()
        det_box.setObjectName("SettingsDetectBanner")
        dbl = QVBoxLayout(det_box)
        dbl.setContentsMargins(10, 8, 10, 8)
        detected = detect_system_browsers()
        det_parts = [f"{k}: {v}" for k, v in detected.items()] or ["Playwright Bundled Chromium detected"]
        self._detected_browsers_raw = "Detected Browsers: " + " · ".join(det_parts)
        self._detected_browsers_lbl = QLabel(tr(self._detected_browsers_raw))
        self._detected_browsers_lbl.setObjectName("SettingsDetectText")
        self._detected_browsers_lbl.setWordWrap(True)
        self._detected_browsers_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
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
        b_lay.addWidget(make_field_group(tr("Preferred Browser Engine"), self._browser_channel))

        self._browser_window_mode = QComboBox()
        self._browser_window_mode.addItem(
            tr("Visible Window — Anti-Minimize Protection (Recommended)"),
            "visible_guarded",
        )
        self._browser_window_mode.addItem(
            tr("Silent Background Mode (No popup window; auto-shows on login/manual confirm)"),
            "background",
        )
        self._browser_window_mode.addItem(
            tr("Standard Visible Window (No auto-restore)"),
            "visible",
        )
        b_lay.addWidget(make_field_group(tr("Upload Browser Window Mode"), self._browser_window_mode))

        exe_wrap = QWidget()
        exe_wrap.setObjectName("SettingsTransparentHost")
        exe_row = QHBoxLayout(exe_wrap)
        exe_row.setContentsMargins(0, 0, 0, 0)
        exe_row.setSpacing(6)
        self._browser_exe_path = QLineEdit()
        self._browser_exe_path.setPlaceholderText(
            tr("Optional custom executable path (leave blank to auto-detect)")
        )
        self._browse_browser_btn = QPushButton(tr("Browse..."))
        self._browse_browser_btn.setObjectName("SecondaryButton")
        self._browse_browser_btn.setFixedHeight(32)
        self._browse_browser_btn.clicked.connect(self._browse_browser_executable)
        exe_row.addWidget(self._browser_exe_path, 1)
        exe_row.addWidget(self._browse_browser_btn)
        b_lay.addWidget(make_field_group(tr("Custom Browser Executable Path"), exe_wrap))

        self._auto_verify_cb = QCheckBox(
            tr("Automatically run 'Verify Identity' after closing the manual login browser")
        )
        self._auto_verify_cb.setChecked(True)
        b_lay.addWidget(self._auto_verify_cb)
        b_lay.addStretch(1)
        grid.addWidget(browser_card, 1, 1)

        # --- Row 2 (Full Width): Auto-Upload Automation ---
        auto_card = QFrame()
        auto_card.setObjectName("SettingsCard")
        au_lay = QVBoxLayout(auto_card)
        au_lay.setContentsMargins(18, 16, 18, 16)
        au_lay.setSpacing(10)

        au_hdr, au_ic = self._make_card_header("clock", "Auto-Upload Automation")
        self._card_icon_labels.append(au_ic)
        au_hdr.addStretch(1)
        au_lay.addLayout(au_hdr)

        au_grid = QGridLayout()
        au_grid.setContentsMargins(0, 0, 0, 0)
        au_grid.setHorizontalSpacing(18)
        au_grid.setVerticalSpacing(10)

        self._auto_upload_window_mode = QComboBox()
        self._auto_upload_window_mode.addItem(
            tr("Silent Background Mode (Recommended — No popup window)"),
            "background",
        )
        self._auto_upload_window_mode.addItem(
            tr("Visible Window — Anti-Minimize Protection"),
            "visible_guarded",
        )
        self._auto_upload_window_mode.addItem(
            tr("Standard Visible Window (No auto-restore)"),
            "visible",
        )
        au_grid.addWidget(
            make_field_group(tr("Auto-Upload Browser Window Mode"), self._auto_upload_window_mode),
            0,
            0,
        )

        self._auto_upload_misfire_combo = QComboBox()
        self._auto_upload_misfire_combo.addItem(tr("Auto-run if missed within 15 minutes"), 15)
        self._auto_upload_misfire_combo.addItem(
            tr("Auto-run if missed within 30 minutes (Recommended)"), 30
        )
        self._auto_upload_misfire_combo.addItem(tr("Auto-run if missed within 60 minutes"), 60)
        self._auto_upload_misfire_combo.addItem(tr("Always auto-run missed tasks"), -1)
        self._auto_upload_misfire_combo.addItem(tr("Skip missed tasks & notify"), 0)
        self._auto_upload_misfire_combo.setCurrentIndex(1)
        au_grid.addWidget(
            make_field_group(tr("Missed Auto-Upload Policy"), self._auto_upload_misfire_combo),
            0,
            1,
        )

        self._auto_upload_prevent_sleep_cb = QCheckBox(
            tr("Keep computer awake while Auto-Upload tasks are pending or running (screen may turn off)")
        )
        self._auto_upload_prevent_sleep_cb.setChecked(True)
        au_grid.addWidget(self._auto_upload_prevent_sleep_cb, 1, 0)

        self._auto_upload_tray_cb = QCheckBox(
            tr("Minimize to system tray on close when Auto-Upload tasks are pending")
        )
        self._auto_upload_tray_cb.setChecked(True)
        au_grid.addWidget(self._auto_upload_tray_cb, 1, 1)
        au_grid.setColumnStretch(0, 1)
        au_grid.setColumnStretch(1, 1)
        au_lay.addLayout(au_grid)
        grid.addWidget(auto_card, 2, 0, 1, 2)

        outer.addLayout(grid)
        outer.addStretch(1)

        self.set_connection_state(True, "Rust Core Connected")
        scroll.setWidget(host)
        self._stack.addWidget(scroll)

    # ------------------------------------------------------------------
    # Tab 2: Diagnostics & Logs (KPI Row + Crisp Tables + Filterable Logs)
    # ------------------------------------------------------------------
    def _build_diagnostics_tab(self) -> None:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        host = QWidget()
        host.setObjectName("SettingsScrollHost")
        root = QVBoxLayout(host)
        root.setContentsMargins(20, 16, 20, 20)
        root.setSpacing(12)

        # Top 4 KPI Summary Cards
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)
        self._kpi_integrity = ChannelKpiCard(
            "integrity",
            "check_circle_filled",
            "DB Integrity",
            tr("Pending"),
            tone="primary",
            tooltip="Latest SQLite integrity check status",
        )
        self._kpi_backups = ChannelKpiCard(
            "backups",
            "save",
            "SQLite Backups",
            0,
            tone="connected",
            tooltip="Number of saved database backups",
        )
        self._kpi_recovery = ChannelKpiCard(
            "recovery",
            "refresh",
            "Recovery Events",
            0,
            tone="info",
            tooltip="Recent upload recovery events",
        )
        self._kpi_notifs = ChannelKpiCard(
            "notifs",
            "info",
            "Notifications",
            0,
            tone="warning",
            tooltip="Recent desktop notification records",
        )
        for card in (
            self._kpi_integrity,
            self._kpi_backups,
            self._kpi_recovery,
            self._kpi_notifs,
        ):
            kpi_row.addWidget(card, 1)
        root.addLayout(kpi_row)

        # System & Database Health Card
        sys_card = QFrame()
        sys_card.setObjectName("SettingsCard")
        sys_lay = QVBoxLayout(sys_card)
        sys_lay.setContentsMargins(16, 13, 16, 13)
        sys_lay.setSpacing(8)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        sys_title = QLabel(tr("System & Database Health"))
        sys_title.setObjectName("SectionTitle")
        self._integrity_badge = StatusBadge("Not Checked", "pending")
        self._diag_check_btn = QPushButton(tr("Check DB Integrity"))
        self._diag_check_btn.setObjectName("SecondaryButton")
        self._diag_check_btn.setFixedHeight(30)
        self._diag_check_btn.clicked.connect(self._check_integrity)
        top_row.addWidget(sys_title)
        top_row.addWidget(self._integrity_badge)
        top_row.addStretch(1)
        top_row.addWidget(self._diag_check_btn)
        sys_lay.addLayout(top_row)

        self._diag_sys_label = QLabel(tr("Loading Core diagnostics…"))
        self._diag_sys_label.setObjectName("SettingsInfoText")
        self._diag_sys_label.setWordWrap(True)
        self._diag_sys_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sys_lay.addWidget(self._diag_sys_label)
        root.addWidget(sys_card)

        # Backups & Recovery Split
        mid_row = QHBoxLayout()
        mid_row.setSpacing(12)

        bk_card = QFrame()
        bk_card.setObjectName("SettingsCard")
        bk_lay = QVBoxLayout(bk_card)
        bk_lay.setContentsMargins(16, 12, 16, 12)
        bk_lay.setSpacing(8)
        bk_t = QLabel(tr("Recent SQLite Backups"))
        bk_t.setObjectName("SectionTitle")
        bk_lay.addWidget(bk_t)
        self._backups_table = QTableWidget(0, 3)
        self._backups_table.setObjectName("SettingsTable")
        self._backups_table.setHorizontalHeaderLabels([tr("Created"), tr("Size"), tr("Backup File")])
        self._backups_table.verticalHeader().setVisible(False)
        self._backups_table.verticalHeader().setDefaultSectionSize(38)
        self._backups_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._backups_table.setAlternatingRowColors(True)
        self._backups_table.setShowGrid(False)
        self._backups_table.setColumnWidth(0, 148)
        self._backups_table.setColumnWidth(1, 78)
        self._backups_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._backups_table.setMinimumHeight(116)
        bk_lay.addWidget(self._backups_table)
        mid_row.addWidget(bk_card, 1)

        rec_card = QFrame()
        rec_card.setObjectName("SettingsCard")
        rec_lay = QVBoxLayout(rec_card)
        rec_lay.setContentsMargins(16, 12, 16, 12)
        rec_lay.setSpacing(8)
        rec_t = QLabel(tr("Recent Recovery Events"))
        rec_t.setObjectName("SectionTitle")
        rec_lay.addWidget(rec_t)
        self._recovery_table = QTableWidget(0, 3)
        self._recovery_table.setObjectName("SettingsTable")
        self._recovery_table.setHorizontalHeaderLabels([tr("Time"), tr("Action / Outcome"), tr("Task")])
        self._recovery_table.verticalHeader().setVisible(False)
        self._recovery_table.verticalHeader().setDefaultSectionSize(38)
        self._recovery_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._recovery_table.setAlternatingRowColors(True)
        self._recovery_table.setShowGrid(False)
        self._recovery_table.setColumnWidth(0, 148)
        self._recovery_table.setColumnWidth(2, 112)
        self._recovery_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._recovery_table.setMinimumHeight(116)
        rec_lay.addWidget(self._recovery_table)
        mid_row.addWidget(rec_card, 1)
        root.addLayout(mid_row)

        # Notifications History Card (Explicit widths prevent clipping)
        notif_card = QFrame()
        notif_card.setObjectName("SettingsCard")
        notif_lay = QVBoxLayout(notif_card)
        notif_lay.setContentsMargins(16, 12, 16, 12)
        notif_lay.setSpacing(8)
        nt_title = QLabel(tr("Recent Notification History"))
        nt_title.setObjectName("SectionTitle")
        notif_lay.addWidget(nt_title)
        self._notif_table = QTableWidget(0, 4)
        self._notif_table.setObjectName("SettingsTable")
        self._notif_table.setHorizontalHeaderLabels([tr("Time"), tr("Event"), tr("Title"), tr("Status")])
        self._notif_table.verticalHeader().setVisible(False)
        self._notif_table.verticalHeader().setDefaultSectionSize(38)
        self._notif_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._notif_table.setAlternatingRowColors(True)
        self._notif_table.setShowGrid(False)
        self._notif_table.setColumnWidth(0, 148)
        self._notif_table.setColumnWidth(1, 195)
        self._notif_table.setColumnWidth(3, 108)
        self._notif_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        nh_hi = self._notif_table.horizontalHeaderItem(3)
        if nh_hi is not None:
            nh_hi.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self._notif_table.setMinimumHeight(108)
        notif_lay.addWidget(self._notif_table)
        root.addWidget(notif_card)

        # Redacted Log Tail Card (Filterable + Copy + Open Folder)
        log_card = QFrame()
        log_card.setObjectName("SettingsCard")
        log_lay = QVBoxLayout(log_card)
        log_lay.setContentsMargins(16, 12, 16, 12)
        log_lay.setSpacing(8)

        lt_row = QHBoxLayout()
        lt_row.setSpacing(8)
        lt_title = QLabel(tr("Desktop Application Log Tail (Redacted)"))
        lt_title.setObjectName("SectionTitle")
        self._log_path_label = QLabel("")
        self._log_path_label.setObjectName("MetaText")
        lt_row.addWidget(lt_title)
        lt_row.addStretch(1)
        lt_row.addWidget(self._log_path_label)
        log_lay.addLayout(lt_row)

        log_tb = QHBoxLayout()
        log_tb.setSpacing(6)
        self._log_level_btns: dict[str, QPushButton] = {}
        for lvl_key, lvl_lbl in [("all", "All"), ("info", "INFO"), ("warn", "WARN"), ("error", "ERROR")]:
            lb = QPushButton(tr(lvl_lbl))
            lb.setObjectName("SettingsLogFilterChip")
            lb.setCursor(Qt.CursorShape.PointingHandCursor)
            lb.setProperty("active", "true" if lvl_key == "all" else "false")
            lb.clicked.connect(lambda _c=False, k=lvl_key: self._set_log_level_filter(k))
            self._log_level_btns[lvl_key] = lb
            log_tb.addWidget(lb)

        self._log_search_edit = QLineEdit()
        self._log_search_edit.setPlaceholderText(tr("Filter logs..."))
        self._log_search_edit.setClearButtonEnabled(True)
        self._log_search_edit.setMinimumWidth(180)
        self._log_search_edit.setMaximumWidth(280)
        self._log_search_edit.textChanged.connect(self._apply_log_filter)
        log_tb.addSpacing(6)
        log_tb.addWidget(self._log_search_edit)
        log_tb.addStretch(1)

        self._copy_logs_btn = QPushButton(tr("Copy Logs"))
        self._copy_logs_btn.setObjectName("SecondaryButton")
        self._copy_logs_btn.setFixedHeight(30)
        self._copy_logs_btn.clicked.connect(self._copy_logs)

        self._open_logs_btn = QPushButton(tr("Open Logs Folder"))
        self._open_logs_btn.setObjectName("SecondaryButton")
        self._open_logs_btn.setFixedHeight(30)
        self._open_logs_btn.clicked.connect(self._open_logs_dir)

        log_tb.addWidget(self._copy_logs_btn)
        log_tb.addWidget(self._open_logs_btn)
        log_lay.addLayout(log_tb)

        self._log_view = QPlainTextEdit()
        self._log_view.setObjectName("SettingsLogView")
        self._log_view.setReadOnly(True)
        self._log_view.setMinimumHeight(180)
        log_lay.addWidget(self._log_view)
        root.addWidget(log_card)

        scroll.setWidget(host)
        self._stack.addWidget(scroll)

    # ------------------------------------------------------------------
    # Theme, Icons & Section Switching
    # ------------------------------------------------------------------
    def _sync_icons(self) -> None:
        light = is_light_theme()
        fg = "#475569" if light else "#CBD5E1"
        accent = "#3730A3" if light else "#A5AAFF"
        card_ic_fg = "#4F46E5" if light else "#8B93FF"
        card_ic_bg = "#EEF2FF" if light else "#22264B"
        card_ic_bd = "#C7D2FE" if light else "#353C6E"

        self._open_data_btn.setIcon(make_icon("folder", fg, 14))
        self._refresh_btn.setIcon(make_icon("refresh", fg, 14))
        self._save_btn.setIcon(make_icon("save", "#FFFFFF", 14))
        self._backup_btn.setIcon(make_icon("save", accent, 13))
        self._save_notif_btn.setIcon(make_icon("save", accent, 13))
        self._integrity_btn.setIcon(make_icon("check_all", fg, 13))
        self._diag_check_btn.setIcon(make_icon("check_all", fg, 13))
        self._reconnect_btn.setIcon(make_icon("refresh", fg, 13))
        self._browse_browser_btn.setIcon(make_icon("folder", fg, 13))
        self._copy_logs_btn.setIcon(make_icon("copy", fg, 13))
        self._open_logs_btn.setIcon(make_icon("folder", fg, 13))

        for ic_lbl in getattr(self, "_card_icon_labels", []):
            name = str(ic_lbl.property("_icon_name") or "settings_gear")
            ic_lbl.setStyleSheet(
                f"background-color: {card_ic_bg}; border: 1px solid {card_ic_bd}; border-radius: 7px;"
            )
            ic_lbl.setPixmap(make_icon(name, card_ic_fg, 14).pixmap(14, 14))

    def set_section(self, section: str) -> None:
        self._section = section if section in ("general", "diagnostics") else "general"
        for k, btn in self._seg_btns.items():
            btn.setProperty("active", "true" if k == self._section else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._stack.setCurrentIndex(0 if self._section == "general" else 1)
        if self._section == "diagnostics" and getattr(self, "_diagnostics_dirty", True):
            self._load_diagnostics_data()

    def _browse_browser_executable(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("Select Browser Executable"),
            str(Path(self._browser_exe_path.text().strip()).parent) if self._browser_exe_path.text().strip() else "",
            "Executables (*.exe);;All Files (*)",
        )
        if path:
            self._browser_exe_path.setText(path)

    # ------------------------------------------------------------------
    # Data Loading & Diagnostics
    # ------------------------------------------------------------------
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
        self._diagnostics_dirty = True
        if self._section == "diagnostics":
            self._load_diagnostics_data()

    def _load_diagnostics_data(self) -> None:
        self._diagnostics_dirty = False
        self._core.call_async("LIST_BACKUPS", {"limit": 20}, on_success=self._on_backups)
        self._core.call_async("LIST_RECOVERY_EVENTS", {"limit": 25}, on_success=self._on_recovery)
        self._core.call_async("LIST_NOTIFICATION_HISTORY", {"limit": 25}, on_success=self._on_notifs)
        if self._logs_dir:
            self._load_log_tail()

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
        if self._section == "diagnostics":
            self._load_log_tail()

    def _load_log_tail(self) -> None:
        if not self._logs_dir:
            self._raw_log_lines = []
            self._log_view.setPlainText(tr("Logs directory not resolved yet."))
            return
        log_file = Path(self._logs_dir) / "desktop.log"
        self._log_path_label.setText(str(log_file))
        self._log_path_label.setToolTip(str(log_file))
        if not log_file.is_file():
            self._raw_log_lines = []
            self._log_view.setPlainText(tr("No desktop.log entries recorded yet."))
            return
        try:
            raw_lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]
            self._raw_log_lines = [redact_sensitive_text(ln) for ln in raw_lines]
            self._apply_log_filter()
        except Exception as exc:
            self._raw_log_lines = []
            self._log_view.setPlainText(f"Could not read log file: {exc}")

    def _set_log_level_filter(self, key: str) -> None:
        self._log_level_filter = key
        for k, btn in self._log_level_btns.items():
            btn.setProperty("active", "true" if k == key else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._apply_log_filter()

    def _apply_log_filter(self) -> None:
        if not self._raw_log_lines:
            return
        q = self._log_search_edit.text().strip().lower()
        lvl = self._log_level_filter
        out: list[str] = []
        for ln in self._raw_log_lines:
            low = ln.lower()
            if lvl == "info" and "[info]" not in low and " info " not in low:
                continue
            if lvl == "warn" and "[warn" not in low and " warn" not in low:
                continue
            if lvl == "error" and "[error]" not in low and " error " not in low:
                continue
            if q and q not in low:
                continue
            out.append(ln)
        self._log_view.setPlainText("\n".join(out) if out else tr("No matching logs"))

    def _copy_logs(self) -> None:
        txt = self._log_view.toPlainText()
        if txt:
            QApplication.clipboard().setText(txt)
            self._notify(tr("Logs copied to clipboard."))

    def _open_logs_dir(self) -> None:
        if not self._logs_dir:
            return
        p = Path(self._logs_dir)
        p.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))

    def _on_backups(self, res: dict[str, Any]) -> None:
        rows = list(res.get("backups") or [])
        self._kpi_backups.set_value(len(rows))
        self._backups_table.setRowCount(0)
        self._backups_table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            self._backups_table.setItem(i, 0, QTableWidgetItem(_fmt_ts(row.get("created_at"))))
            sz = int(row.get("file_size") or 0)
            sz_it = QTableWidgetItem(f"{sz / 1024:.1f} KB" if sz else "—")
            sz_it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._backups_table.setItem(i, 1, sz_it)
            fp = str(row.get("file_path") or row.get("filename") or "")
            name = Path(fp).name if fp else "—"
            f_it = QTableWidgetItem(name)
            f_it.setToolTip(fp)
            self._backups_table.setItem(i, 2, f_it)

    def _on_recovery(self, res: dict[str, Any]) -> None:
        events = list(res.get("events") or [])
        self._kpi_recovery.set_value(len(events))
        self._recovery_table.setRowCount(0)
        self._recovery_table.setRowCount(len(events))
        for i, ev in enumerate(events):
            self._recovery_table.setItem(i, 0, QTableWidgetItem(_fmt_ts(ev.get("created_at"))))
            msg = f"{ev.get('action', '')}: {ev.get('outcome', '')} — {ev.get('notes') or ev.get('reason') or ''}"
            m_it = QTableWidgetItem(msg)
            m_it.setToolTip(msg)
            self._recovery_table.setItem(i, 1, m_it)
            tid = str(ev.get("task_id") or "")
            t_it = QTableWidgetItem(tid[:12] if tid else "—")
            t_it.setToolTip(tid)
            self._recovery_table.setItem(i, 2, t_it)

    def _on_notifs(self, res: dict[str, Any]) -> None:
        notifs = list(res.get("notifications") or [])
        self._kpi_notifs.set_value(len(notifs))
        self._notif_table.setRowCount(0)
        self._notif_table.setRowCount(len(notifs))
        for i, n in enumerate(notifs):
            self._notif_table.setItem(i, 0, QTableWidgetItem(_fmt_ts(n.get("created_at"))))
            ev_txt = str(n.get("event_type") or "")
            ev_it = QTableWidgetItem(ev_txt)
            ev_it.setToolTip(ev_txt)
            self._notif_table.setItem(i, 1, ev_it)
            t_txt = str(n.get("title") or "")
            t_it = QTableWidgetItem(t_txt)
            t_it.setToolTip(t_txt)
            self._notif_table.setItem(i, 2, t_it)
            st_raw = str(n.get("delivery_status") or n.get("severity") or "info").lower()
            st_key = (
                "verified"
                if st_raw in ("delivered", "ok", "sent", "success")
                else ("failed" if st_raw in ("failed", "error") else "warning")
            )
            self._notif_table.setCellWidget(i, 3, self._wrap_badge(st_raw.title(), st_key))

    # ------------------------------------------------------------------
    # Settings Persistence & Live Preferences
    # ------------------------------------------------------------------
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
            if "browser.upload_window_mode" in settings:
                wm = str(settings["browser.upload_window_mode"] or "visible_guarded").strip().lower()
                idx_wm = self._browser_window_mode.findData(wm)
                if idx_wm >= 0:
                    self._browser_window_mode.setCurrentIndex(idx_wm)
            if "browser.executable_path" in settings:
                self._browser_exe_path.setText(str(settings["browser.executable_path"] or ""))
            if "browser.auto_verify_after_login" in settings:
                self._auto_verify_cb.setChecked(bool(settings["browser.auto_verify_after_login"]))
            if "auto_upload.window_mode" in settings:
                awm = str(settings["auto_upload.window_mode"] or "background").strip().lower()
                idx_awm = self._auto_upload_window_mode.findData(awm)
                if idx_awm >= 0:
                    self._auto_upload_window_mode.setCurrentIndex(idx_awm)
            if "auto_upload.misfire_grace_minutes" in settings:
                gm = int(settings["auto_upload.misfire_grace_minutes"])
                idx_gm = self._auto_upload_misfire_combo.findData(gm)
                if idx_gm >= 0:
                    self._auto_upload_misfire_combo.setCurrentIndex(idx_gm)
            if "auto_upload.prevent_sleep" in settings:
                self._auto_upload_prevent_sleep_cb.setChecked(bool(settings["auto_upload.prevent_sleep"]))
            if "auto_upload.minimize_to_tray_on_close" in settings:
                self._auto_upload_tray_cb.setChecked(
                    bool(settings["auto_upload.minimize_to_tray_on_close"])
                )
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
            ("browser.upload_window_mode", self._browser_window_mode.currentData()),
            ("browser.executable_path", self._browser_exe_path.text().strip()),
            ("browser.auto_verify_after_login", self._auto_verify_cb.isChecked()),
            ("auto_upload.window_mode", self._auto_upload_window_mode.currentData()),
            ("auto_upload.misfire_grace_minutes", self._auto_upload_misfire_combo.currentData()),
            ("auto_upload.prevent_sleep", self._auto_upload_prevent_sleep_cb.isChecked()),
            ("auto_upload.minimize_to_tray_on_close", self._auto_upload_tray_cb.isChecked()),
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
        self._kpi_integrity.set_value(tr("PASS") if ok else tr("FAIL"))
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
        if self._last_sys_info:
            self._render_sys_info(self._last_sys_info)

    def refresh_theme(self) -> None:
        """Re-apply theme-aware styling on dynamically built Settings controls."""
        self._sync_icons()
        self.set_connection_state(self._core_connected, self._core_detail)
        for card in (
            self._kpi_integrity,
            self._kpi_backups,
            self._kpi_recovery,
            self._kpi_notifs,
        ):
            if hasattr(card, "refresh_theme"):
                card.refresh_theme()

    def set_connection_state(self, connected: bool, detail: str = "") -> None:
        """Update the live Rust Core connection status pill inside the About banner."""
        self._core_connected = connected
        self._core_detail = detail or ("Rust Core Connected" if connected else "Core Disconnected")
        light = is_light_theme()
        if connected:
            pill_qss = (
                "QFrame#CoreStatusPill { background-color: #ECFDF5; border: 1px solid #6EE7B7; border-radius: 12px; }"
                if light
                else "QFrame#CoreStatusPill { background-color: #142B22; border: 1px solid #1F6248; border-radius: 12px; }"
            )
            dot_col = "#047857" if light else "#38C998"
            lbl_col = "#047857" if light else "#6EE7B7"
            self._reconnect_btn.setObjectName("SecondaryButton")
        else:
            pill_qss = (
                "QFrame#CoreStatusPill { background-color: #FEF2F2; border: 1px solid #FCA5A5; border-radius: 12px; }"
                if light
                else "QFrame#CoreStatusPill { background-color: #2F191E; border: 1px solid #6E2832; border-radius: 12px; }"
            )
            dot_col = "#DC2626" if light else "#F16D75"
            lbl_col = "#B91C1C" if light else "#FCA5A5"
            self._reconnect_btn.setObjectName("DangerButton")

        self._core_status_pill.setStyleSheet(pill_qss)
        self._core_status_dot.setStyleSheet(
            f"color: {dot_col}; font-size: 11px; background: transparent; border: none;"
        )
        self._core_status_label.setStyleSheet(
            f"color: {lbl_col}; font-size: 11.5px; font-weight: 600; background: transparent; border: none;"
        )
        self._core_status_label.setText(tr(self._core_detail))
        self._reconnect_btn.style().unpolish(self._reconnect_btn)
        self._reconnect_btn.style().polish(self._reconnect_btn)
