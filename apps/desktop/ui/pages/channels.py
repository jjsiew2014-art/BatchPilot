"""Channel Management page — Premium Dark Master-Detail layout aligned with Batch Upload."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QAction, QCursor, QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from services.core_client import CoreClient
from services.worker_manager import WorkerManager
from ui.components import (
    ChannelAvatarWidget,
    ChannelKpiCard,
    ChannelListCard,
    DangerConfirmDialog,
    EmptyStateWidget,
    OverrideBadge,
    StatPill,
    StatusBadge,
    UploadBreakdownBar,
    channel_connection_state,
    format_compact_number,
    make_divider,
    make_icon,
    make_page_title_icon,
    make_vdivider,
    resolve_channel_handle,
    resolve_verified_channel_id,
    resolve_youtube_url,
)
from ui.dialogs import (
    ChannelDialog,
    ChannelUploadSettingsDialog,
    ScheduleProfileDialog,
)
from ui.i18n import tr
from ui.styles.theme_manager import is_light_theme

_PAGE_SIZE = 20
_MAX_NOTES_CHARS = 1000


class ChannelsPage(QWidget):
    def __init__(
        self,
        core: CoreClient,
        notify_fn,
        workers: WorkerManager | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ChannelManagementPage")
        self._core = core
        self._notify = notify_fn
        self._workers = workers

        self._channels: list[dict[str, Any]] = []
        self._filtered_channels: list[dict[str, Any]] = []
        self._profiles_v4: dict[str, dict[str, Any]] = {}
        self._overview_by_id: dict[str, dict[str, Any]] = {}
        self._sched_profiles_by_id: dict[str, dict[str, Any]] = {}
        self._selected_channel_id: str | None = None
        self._channel_cards: dict[str, ChannelListCard] = {}
        self._current_page = 0
        self._active_tab = 0
        self._populating_inspector = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ------------------------------------------------------------------
        # 1. Header Bar
        # ------------------------------------------------------------------
        header_bar = QFrame()
        header_bar.setObjectName("ChHeaderBar")
        header = QHBoxLayout(header_bar)
        header.setContentsMargins(20, 14, 20, 12)
        header.setSpacing(12)

        title_box = QVBoxLayout()
        title_box.setSpacing(3)
        title_row = QHBoxLayout()
        title_row.setSpacing(10)

        self.title_label = QLabel(tr("Channel Management"))
        self.title_label.setObjectName("PageTitle")
        self._count_badge = QLabel(tr("0 channels"))
        self._count_badge.setObjectName("ChipBadge")
        title_row.addWidget(make_page_title_icon("nav_channels"), 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(self.title_label)
        title_row.addWidget(self._count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)

        self._subtitle_label = QLabel(
            tr("Manage your YouTube channels, view details and configure settings")
        )
        self._subtitle_label.setObjectName("PageSubtitle")
        title_box.addLayout(title_row)
        title_box.addWidget(self._subtitle_label)
        header.addLayout(title_box, 1)

        hdr_actions = QHBoxLayout()
        hdr_actions.setSpacing(8)
        self._hdr_refresh_btn = QPushButton(tr("Refresh"))
        self._hdr_refresh_btn.setObjectName("SecondaryButton")
        self._hdr_refresh_btn.setIcon(make_icon("refresh", "#CBD5E1", 14))
        self._hdr_refresh_btn.clicked.connect(self.refresh)

        self._add_btn = QPushButton(tr("Add Channel"))
        self._add_btn.setObjectName("PrimaryButton")
        self._add_btn.setIcon(make_icon("plus", "#FFFFFF", 14))
        self._add_btn.clicked.connect(self._add_channel)

        hdr_actions.addWidget(self._hdr_refresh_btn)
        hdr_actions.addWidget(make_vdivider())
        hdr_actions.addWidget(self._add_btn)
        header.addLayout(hdr_actions)
        root.addWidget(header_bar)

        # ------------------------------------------------------------------
        # 2. Content Container (KPI Row + 65/35 Master-Detail Splitter)
        # ------------------------------------------------------------------
        body = QVBoxLayout()
        body.setContentsMargins(18, 14, 18, 16)
        body.setSpacing(14)

        # Top 4 Compact KPI Cards
        kpi_row = QHBoxLayout()
        kpi_row.setContentsMargins(0, 0, 0, 0)
        kpi_row.setSpacing(12)

        self._kpi_total = ChannelKpiCard(
            "all",
            "users",
            "Total Channels",
            "0",
            tone="primary",
            tooltip="Show all channels",
        )
        self._kpi_connected = ChannelKpiCard(
            "connected",
            "check_circle_filled",
            "Connected",
            "0",
            tone="connected",
            tooltip="Filter connected & verified channels",
        )
        self._kpi_disconnected = ChannelKpiCard(
            "disconnected",
            "pause_circle",
            "Disconnected",
            "0",
            tone="disconnected",
            tooltip="Filter disconnected or unverified channels",
        )
        self._kpi_subscribers = ChannelKpiCard(
            "all",
            "trending_up",
            "Total Subscribers",
            "—",
            tone="info",
            tooltip="Sum of synced YouTube subscriber counts across channels (run Verify Identity / Sync to update)",
        )
        for card in (self._kpi_total, self._kpi_connected, self._kpi_disconnected, self._kpi_subscribers):
            card.clicked.connect(self._on_kpi_clicked)
            kpi_row.addWidget(card, 1)
        body.addLayout(kpi_row)

        # Horizontal Master-Detail Workspace (~65% List / ~35% Inspector)
        self._splitter = QSplitter(Qt.Orientation.Horizontal)
        self._splitter.setObjectName("ChannelsMainSplitter")
        self._splitter.setChildrenCollapsible(False)
        self._splitter.setHandleWidth(10)

        self._splitter.addWidget(self._build_directory_pane())
        self._splitter.addWidget(self._build_inspector_pane())
        self._splitter.setStretchFactor(0, 65)
        self._splitter.setStretchFactor(1, 35)
        self._splitter.setSizes([760, 410])

        body.addWidget(self._splitter, 1)
        root.addLayout(body, 1)

        self._action_buttons = (
            self._edit_btn,
            self._reload_action_btn,
            self._open_yt_btn,
            self._insp_refresh_icon_btn,
            self._url_open_btn,
            self._url_copy_btn,
            self._ver_id_copy_btn,
            self._pdir_copy_btn,
            self._sched_profile_btn,
            self._upload_settings_btn,
            self._open_browser_btn,
            self._verify_id_btn,
            self._toggle_btn,
            self._open_dir_btn,
            self._refresh_status_btn,
            self._an_sync_btn,
            self._clear_profile_btn,
            self._delete_btn,
        )
        self._set_actions_enabled(False)
        self._switch_inspector_tab(0)

    # ------------------------------------------------------------------
    # Left Pane — Channel Directory (~65%)
    # ------------------------------------------------------------------
    def _build_directory_pane(self) -> QFrame:
        dir_card = QFrame()
        dir_card.setObjectName("ChCard")
        dir_card.setMinimumWidth(480)
        dl = QVBoxLayout(dir_card)
        dl.setContentsMargins(14, 14, 14, 12)
        dl.setSpacing(10)

        # Toolbar: Search + Status Filter + Sort + Clear
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)

        self._search_edit = QLineEdit()
        self._search_edit.setObjectName("ChSearchInput")
        self._search_edit.setPlaceholderText(tr("Search channels, @handle, or notes..."))
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.addAction(
            make_icon("search", "#758398", 14),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self._search_edit.textChanged.connect(self._on_filter_changed)

        self._status_filter = QComboBox()
        for lbl, val in (
            ("All Statuses", "all"),
            ("Connected", "connected"),
            ("Disconnected", "disconnected"),
            ("Needs Setup", "setup"),
            ("Disabled", "disabled"),
        ):
            self._status_filter.addItem(tr(lbl), val)
        self._status_filter.setMinimumWidth(132)
        self._status_filter.currentIndexChanged.connect(self._on_filter_changed)

        self._sort_combo = QComboBox()
        for lbl, val in (
            ("Sort: Name (A–Z)", "name_asc"),
            ("Sort: Name (Z–A)", "name_desc"),
            ("Sort: Subscribers", "subscribers_desc"),
            ("Sort: Status", "status"),
            ("Sort: Completed", "completed_desc"),
            ("Sort: Queued", "queued_desc"),
            ("Sort: Last Upload", "last_upload_desc"),
            ("Sort: Created Date", "created_asc"),
        ):
            self._sort_combo.addItem(tr(lbl), val)
        self._sort_combo.setMinimumWidth(150)
        self._sort_combo.currentIndexChanged.connect(self._on_filter_changed)

        self._clear_filters_btn = QPushButton(tr("Clear"))
        self._clear_filters_btn.setObjectName("GhostButton")
        self._clear_filters_btn.setVisible(False)
        self._clear_filters_btn.clicked.connect(self._reset_filters)

        toolbar.addWidget(self._search_edit, 1)
        toolbar.addWidget(self._status_filter)
        toolbar.addWidget(self._sort_combo)
        toolbar.addWidget(self._clear_filters_btn)
        dl.addLayout(toolbar)

        # Scrollable Channel Card List
        self._list_scroll = QScrollArea()
        self._list_scroll.setObjectName("ChListScroll")
        self._list_scroll.setWidgetResizable(True)
        self._list_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._list_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._list_host = QWidget()
        self._list_host.setObjectName("ChScrollHost")
        self._list_layout = QVBoxLayout(self._list_host)
        self._list_layout.setContentsMargins(0, 2, 4, 2)
        self._list_layout.setSpacing(8)
        self._list_layout.addStretch(1)
        self._list_scroll.setWidget(self._list_host)

        # Empty States
        self._empty_no_channels = EmptyStateWidget(
            "nav_channels",
            tr("No YouTube channels yet"),
            tr("Add your first channel to isolate its browser profile, verify identity, and configure upload defaults."),
            action_text=tr("Add Channel"),
            on_action=self._add_channel,
        )

        self._empty_no_matches = EmptyStateWidget(
            "search",
            tr("No matching channels"),
            tr("Try adjusting your search query or clearing the active status filter."),
            action_text=tr("Clear Filters"),
            on_action=self._reset_filters,
        )

        self._list_stack = QStackedWidget()
        self._list_stack.addWidget(self._list_scroll)       # 0: cards
        self._list_stack.addWidget(self._empty_no_channels)  # 1: no channels at all
        self._list_stack.addWidget(self._empty_no_matches)   # 2: filtered empty
        dl.addWidget(self._list_stack, 1)

        # Bottom summary & pagination bar
        footer = QHBoxLayout()
        footer.setContentsMargins(2, 2, 2, 0)
        footer.setSpacing(8)

        self._range_label = QLabel(tr("Showing 0 channels"))
        self._range_label.setObjectName("MetaText")
        footer.addWidget(self._range_label)
        footer.addStretch(1)

        self._pager_widget = QWidget()
        pl = QHBoxLayout(self._pager_widget)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(6)
        self._prev_page_btn = QToolButton()
        self._prev_page_btn.setObjectName("ChPagerBtn")
        self._prev_page_btn.setIcon(make_icon("chevron_left", "#CBD5E1", 13))
        self._prev_page_btn.setFixedSize(26, 26)
        self._prev_page_btn.clicked.connect(lambda: self._goto_page(self._current_page - 1))

        self._page_num_lbl = QLabel("1 / 1")
        self._page_num_lbl.setObjectName("ChPagerLabel")

        self._next_page_btn = QToolButton()
        self._next_page_btn.setObjectName("ChPagerBtn")
        self._next_page_btn.setIcon(make_icon("chevron_right", "#CBD5E1", 13))
        self._next_page_btn.setFixedSize(26, 26)
        self._next_page_btn.clicked.connect(lambda: self._goto_page(self._current_page + 1))

        pl.addWidget(self._prev_page_btn)
        pl.addWidget(self._page_num_lbl)
        pl.addWidget(self._next_page_btn)
        self._pager_widget.setVisible(False)
        footer.addWidget(self._pager_widget)
        dl.addLayout(footer)

        return dir_card

    # ------------------------------------------------------------------
    # Right Pane — Channel Details Inspector (~35%)
    # ------------------------------------------------------------------
    def _build_inspector_pane(self) -> QFrame:
        insp_card = QFrame()
        insp_card.setObjectName("ChCard")
        insp_card.setMinimumWidth(340)
        outer = QVBoxLayout(insp_card)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Inspector Header Strip
        insp_hdr_frame = QFrame()
        insp_hdr_frame.setObjectName("ChInspHeader")
        ih = QHBoxLayout(insp_hdr_frame)
        ih.setContentsMargins(16, 12, 14, 10)
        ih.setSpacing(8)

        self._insp_hdr_icon = QLabel()
        self._insp_hdr_icon.setProperty("_ytbs_self_themed", True)
        self._insp_hdr_icon.setPixmap(make_icon("nav_channels", "#8B93FF", 16).pixmap(16, 16))
        self._insp_title_lbl = QLabel(tr("Channel Details"))
        self._insp_title_lbl.setObjectName("SectionTitle")
        self._insp_status_badge = StatusBadge("No Selection", "idle")

        self._insp_refresh_icon_btn = QToolButton()
        self._insp_refresh_icon_btn.setObjectName("ChCardMenuBtn")
        self._insp_refresh_icon_btn.setFixedSize(28, 28)
        self._insp_refresh_icon_btn.setIcon(make_icon("refresh", "#CBD5E1", 14))
        self._insp_refresh_icon_btn.setToolTip(tr("Refresh Status"))
        self._insp_refresh_icon_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._insp_refresh_icon_btn.clicked.connect(self._refresh_selected_status)

        ih.addWidget(self._insp_hdr_icon, 0, Qt.AlignmentFlag.AlignVCenter)
        ih.addWidget(self._insp_title_lbl)
        ih.addStretch(1)
        ih.addWidget(self._insp_status_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        ih.addWidget(self._insp_refresh_icon_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addWidget(insp_hdr_frame)

        # Scrollable Body
        insp_scroll = QScrollArea()
        insp_scroll.setWidgetResizable(True)
        insp_scroll.setFrameShape(QFrame.Shape.NoFrame)
        insp_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        insp_host = QWidget()
        insp_host.setObjectName("ChScrollHost")
        il = QVBoxLayout(insp_host)
        il.setContentsMargins(16, 12, 16, 10)
        il.setSpacing(9)

        # Hero Identity Section
        hero = QHBoxLayout()
        hero.setSpacing(12)
        self._insp_avatar = ChannelAvatarWidget("", seed="empty", size=58)
        hero.addWidget(self._insp_avatar, 0, Qt.AlignmentFlag.AlignTop)

        hero_txt = QVBoxLayout()
        hero_txt.setContentsMargins(0, 2, 0, 0)
        hero_txt.setSpacing(3)
        self._insp_name_lbl = QLabel(tr("Select a channel"))
        self._insp_name_lbl.setObjectName("ChHeroName")
        self._insp_name_lbl.setWordWrap(True)
        self._insp_name_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._insp_handle_lbl = QLabel("—")
        self._insp_handle_lbl.setObjectName("ChHeroHandle")
        self._insp_note_preview_lbl = QLabel("")
        self._insp_note_preview_lbl.setObjectName("MetaText")
        self._insp_note_preview_lbl.setWordWrap(True)
        self._insp_note_preview_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        hero_txt.addWidget(self._insp_name_lbl)
        hero_txt.addWidget(self._insp_handle_lbl)
        hero_txt.addWidget(self._insp_note_preview_lbl)
        hero.addLayout(hero_txt, 1)
        il.addLayout(hero)

        # Compact 3-Column Hero Summary Strip (Real Local Pipeline Data)
        summary_strip = QFrame()
        summary_strip.setObjectName("SubtleGroup")
        ss_lay = QHBoxLayout(summary_strip)
        ss_lay.setContentsMargins(8, 8, 8, 8)
        ss_lay.setSpacing(4)
        self._hero_stat_comp = self._make_hero_stat("0", "Completed", "check")
        self._hero_stat_pend = self._make_hero_stat("0", "Pending", "clock")
        self._hero_stat_sched = self._make_hero_stat("0", "Scheduled", "calendar")
        ss_lay.addWidget(self._hero_stat_comp["widget"], 1)
        ss_lay.addWidget(make_vdivider())
        ss_lay.addWidget(self._hero_stat_pend["widget"], 1)
        ss_lay.addWidget(make_vdivider())
        ss_lay.addWidget(self._hero_stat_sched["widget"], 1)
        il.addWidget(summary_strip)

        # 3 Segmented Tab Pills (Batch Upload InspectorTabBtn style)
        tab_row = QHBoxLayout()
        tab_row.setSpacing(6)
        self._tab_btns: list[QPushButton] = []
        for idx, (label, icon_name) in enumerate(
            (
                ("Basic Info", "user_card"),
                ("Settings", "settings_gear"),
                ("Analytics", "chart"),
            )
        ):
            btn = QPushButton(tr(label))
            btn.setObjectName("InspectorTabBtn")
            btn.setProperty("active", "true" if idx == 0 else "false")
            btn.setIcon(make_icon(icon_name, "#FFFFFF" if idx == 0 else "#94A0B8", 13))
            btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.clicked.connect(lambda _checked=False, i=idx: self._switch_inspector_tab(i))
            btn.setProperty("_tab_icon", icon_name)
            self._tab_btns.append(btn)
            tab_row.addWidget(btn)
        il.addLayout(tab_row)

        # Stacked Tab Content
        self._insp_stack = QStackedWidget()
        self._insp_stack.addWidget(self._build_basic_info_tab())
        self._insp_stack.addWidget(self._build_settings_tab())
        self._insp_stack.addWidget(self._build_analytics_tab())
        il.addWidget(self._insp_stack, 1)

        insp_scroll.setWidget(insp_host)
        outer.addWidget(insp_scroll, 1)

        # Sticky Bottom Action Bar: Reload | Edit | Open in YouTube
        action_bar = QFrame()
        action_bar.setObjectName("ChActionFooter")
        ab = QHBoxLayout(action_bar)
        ab.setContentsMargins(14, 10, 14, 12)
        ab.setSpacing(8)

        self._reload_action_btn = QPushButton(tr("Reload"))
        self._reload_action_btn.setObjectName("SecondaryButton")
        self._reload_action_btn.setIcon(make_icon("refresh", "#CBD5E1", 13))
        self._reload_action_btn.clicked.connect(self._reload_selected_channel)

        self._edit_btn = QPushButton(tr("Edit"))
        self._edit_btn.setObjectName("SecondaryButton")
        self._edit_btn.setIcon(make_icon("rename", "#CBD5E1", 13))
        self._edit_btn.clicked.connect(self._edit_selected)

        self._open_yt_btn = QPushButton(tr("Open in YouTube"))
        self._open_yt_btn.setObjectName("PrimaryButton")
        self._open_yt_btn.setIcon(make_icon("external", "#FFFFFF", 13))
        self._open_yt_btn.clicked.connect(self._open_in_youtube)

        ab.addWidget(self._reload_action_btn, 1)
        ab.addWidget(self._edit_btn, 1)
        ab.addWidget(self._open_yt_btn, 2)
        outer.addWidget(action_bar)

        return insp_card

    @staticmethod
    def _make_hero_stat(value: str, label: str, icon_name: str) -> dict[str, Any]:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setSpacing(1)
        top = QHBoxLayout()
        top.setSpacing(5)
        top.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ic = QLabel()
        ic.setProperty("_ytbs_self_themed", True)
        ic.setPixmap(make_icon(icon_name, "#94A3B8", 13).pixmap(13, 13))
        val_lbl = QLabel(value)
        val_lbl.setObjectName("ChHeroStatVal")
        top.addWidget(ic)
        top.addWidget(val_lbl)
        txt_lbl = QLabel(tr(label))
        txt_lbl.setObjectName("MetaText")
        txt_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addLayout(top)
        lay.addWidget(txt_lbl)
        return {"widget": box, "value": val_lbl, "label": txt_lbl, "icon": ic, "icon_name": icon_name}

    def _build_basic_info_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(8)

        # Inline Editable Channel Name
        name_lbl = QLabel(tr("Channel Name"))
        name_lbl.setObjectName("FieldLabel")
        self._basic_name_edit = QLineEdit()
        self._basic_name_edit.setPlaceholderText(tr("Channel Name"))
        self._basic_name_edit.textChanged.connect(self._on_basic_field_edited)
        lay.addWidget(name_lbl)
        lay.addWidget(self._basic_name_edit)

        # Inline Editable Channel Notes / Description
        notes_hdr = QHBoxLayout()
        notes_lbl = QLabel(tr("Channel Notes"))
        notes_lbl.setObjectName("FieldLabel")
        self._notes_counter_lbl = QLabel(f"0 / {_MAX_NOTES_CHARS}")
        self._notes_counter_lbl.setObjectName("MetaText")
        notes_hdr.addWidget(notes_lbl)
        notes_hdr.addStretch(1)
        notes_hdr.addWidget(self._notes_counter_lbl)
        lay.addLayout(notes_hdr)

        self._basic_notes_edit = QPlainTextEdit()
        self._basic_notes_edit.setPlaceholderText(tr("Optional local description or notes for this channel..."))
        self._basic_notes_edit.setFixedHeight(68)
        self._basic_notes_edit.textChanged.connect(self._on_basic_notes_changed)
        lay.addWidget(self._basic_notes_edit)

        # Conditional Save / Discard bar for inline Basic Info edits
        self._inline_save_row = QFrame()
        self._inline_save_row.setObjectName("SubtleGroup")
        sr = QHBoxLayout(self._inline_save_row)
        sr.setContentsMargins(8, 6, 8, 6)
        sr.setSpacing(6)
        dirty_lbl = QLabel(tr("Unsaved changes"))
        dirty_lbl.setObjectName("MetaText")
        self._inline_discard_btn = QPushButton(tr("Discard"))
        self._inline_discard_btn.setObjectName("GhostButton")
        self._inline_discard_btn.clicked.connect(self._discard_inline_basic_changes)
        self._inline_save_btn = QPushButton(tr("Save"))
        self._inline_save_btn.setObjectName("PrimaryButton")
        self._inline_save_btn.clicked.connect(self._save_inline_basic_changes)
        sr.addWidget(dirty_lbl, 1)
        sr.addWidget(self._inline_discard_btn)
        sr.addWidget(self._inline_save_btn)
        self._inline_save_row.setVisible(False)
        lay.addWidget(self._inline_save_row)

        # Channel URL Row with Copy + External Open
        url_lbl = QLabel(tr("Channel URL"))
        url_lbl.setObjectName("FieldLabel")
        lay.addWidget(url_lbl)
        url_row = QHBoxLayout()
        url_row.setSpacing(6)
        self._basic_url_edit = QLineEdit()
        self._basic_url_edit.setReadOnly(True)
        self._basic_url_edit.setPlaceholderText("https://www.youtube.com/@channel")
        self._url_copy_btn = QToolButton()
        self._url_copy_btn.setObjectName("ChIconBtn")
        self._url_copy_btn.setFixedSize(32, 32)
        self._url_copy_btn.setIcon(make_icon("copy", "#CBD5E1", 13))
        self._url_copy_btn.setToolTip(tr("Copy URL"))
        self._url_copy_btn.clicked.connect(lambda: self._copy_text(self._basic_url_edit.text(), "Channel URL"))
        self._url_open_btn = QToolButton()
        self._url_open_btn.setObjectName("ChIconBtn")
        self._url_open_btn.setFixedSize(32, 32)
        self._url_open_btn.setIcon(make_icon("external", "#CBD5E1", 13))
        self._url_open_btn.setToolTip(tr("Open in YouTube"))
        self._url_open_btn.clicked.connect(self._open_in_youtube)
        url_row.addWidget(self._basic_url_edit, 1)
        url_row.addWidget(self._url_copy_btn)
        url_row.addWidget(self._url_open_btn)
        lay.addLayout(url_row)

        # Compact Identity Metadata Card (Verified ID + Account Group)
        id_card = QFrame()
        id_card.setObjectName("SubtleGroup")
        idl = QVBoxLayout(id_card)
        idl.setContentsMargins(12, 10, 12, 10)
        idl.setSpacing(8)

        ver_row = QHBoxLayout()
        ver_key = QLabel(tr("Verified ID"))
        ver_key.setObjectName("MetaText")
        self._basic_ver_id_lbl = QLabel("—")
        self._basic_ver_id_lbl.setObjectName("ChKvValue")
        self._basic_ver_id_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._ver_id_copy_btn = QToolButton()
        self._ver_id_copy_btn.setObjectName("ChCardMenuBtn")
        self._ver_id_copy_btn.setFixedSize(22, 22)
        self._ver_id_copy_btn.setIcon(make_icon("copy", "#94A3B8", 12))
        self._ver_id_copy_btn.setToolTip(tr("Copy Verified ID"))
        self._ver_id_copy_btn.clicked.connect(lambda: self._copy_text(self._basic_ver_id_lbl.text(), "Verified ID"))
        ver_row.addWidget(ver_key)
        ver_row.addStretch(1)
        ver_row.addWidget(self._basic_ver_id_lbl)
        ver_row.addWidget(self._ver_id_copy_btn)
        idl.addLayout(ver_row)

        grp_row = QHBoxLayout()
        grp_key = QLabel(tr("Account Group"))
        grp_key.setObjectName("MetaText")
        self._basic_grp_badge = OverrideBadge("Isolated", "inherited")
        grp_row.addWidget(grp_key)
        grp_row.addStretch(1)
        grp_row.addWidget(self._basic_grp_badge)
        idl.addLayout(grp_row)

        lay.addWidget(id_card)
        lay.addStretch(1)
        return tab

    def _build_settings_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(10)

        # Authentication & Browser Profile Controls
        auth_lbl = QLabel(tr("Authentication & Browser Profile"))
        auth_lbl.setObjectName("FieldLabel")
        lay.addWidget(auth_lbl)

        self._open_browser_btn = QPushButton(tr("Open Browser (Login)"))
        self._open_browser_btn.setObjectName("AccentButton")
        self._open_browser_btn.setIcon(make_icon("play", "#A5AAFF", 13))
        self._open_browser_btn.clicked.connect(self._open_browser_for_login)
        lay.addWidget(self._open_browser_btn)

        auth_grid = QGridLayout()
        auth_grid.setContentsMargins(0, 0, 0, 0)
        auth_grid.setSpacing(6)

        self._verify_id_btn = QPushButton(tr("Verify Identity"))
        self._verify_id_btn.setObjectName("SecondaryButton")
        self._verify_id_btn.setIcon(make_icon("check_all", "#CBD5E1", 13))
        self._verify_id_btn.clicked.connect(self._verify_channel_identity)

        self._refresh_status_btn = QPushButton(tr("Refresh Status"))
        self._refresh_status_btn.setObjectName("SecondaryButton")
        self._refresh_status_btn.setIcon(make_icon("refresh", "#CBD5E1", 13))
        self._refresh_status_btn.clicked.connect(self._refresh_selected_status)

        self._open_dir_btn = QPushButton(tr("Profile Folder"))
        self._open_dir_btn.setObjectName("SecondaryButton")
        self._open_dir_btn.setIcon(make_icon("folder", "#CBD5E1", 13))
        self._open_dir_btn.clicked.connect(self._open_selected_dir)

        self._toggle_btn = QPushButton(tr("Disable Channel"))
        self._toggle_btn.setObjectName("SecondaryButton")
        self._toggle_btn.clicked.connect(self._toggle_selected)

        auth_grid.addWidget(self._verify_id_btn, 0, 0)
        auth_grid.addWidget(self._refresh_status_btn, 0, 1)
        auth_grid.addWidget(self._open_dir_btn, 1, 0)
        auth_grid.addWidget(self._toggle_btn, 1, 1)
        lay.addLayout(auth_grid)

        # Technical Browser Profile Details KV Card
        prof_card = QFrame()
        prof_card.setObjectName("SubtleGroup")
        pl = QVBoxLayout(prof_card)
        pl.setContentsMargins(12, 10, 12, 10)
        pl.setSpacing(6)

        pstat_row = QHBoxLayout()
        pstat_key = QLabel(tr("Profile Status"))
        pstat_key.setObjectName("MetaText")
        self._set_prof_badge = OverrideBadge("—", "inherited")
        pstat_row.addWidget(pstat_key)
        pstat_row.addStretch(1)
        pstat_row.addWidget(self._set_prof_badge)
        pl.addLayout(pstat_row)

        pchk_row = QHBoxLayout()
        pchk_key = QLabel(tr("Last Checked"))
        pchk_key.setObjectName("MetaText")
        self._set_last_check_lbl = QLabel("—")
        self._set_last_check_lbl.setObjectName("ChKvValue")
        pchk_row.addWidget(pchk_key)
        pchk_row.addStretch(1)
        pchk_row.addWidget(self._set_last_check_lbl)
        pl.addLayout(pchk_row)

        pdir_hdr = QHBoxLayout()
        pdir_key = QLabel(tr("Profile Path"))
        pdir_key.setObjectName("MetaText")
        self._pdir_copy_btn = QToolButton()
        self._pdir_copy_btn.setObjectName("ChCardMenuBtn")
        self._pdir_copy_btn.setFixedSize(22, 22)
        self._pdir_copy_btn.setIcon(make_icon("copy", "#94A3B8", 12))
        self._pdir_copy_btn.setToolTip(tr("Copy Profile Path"))
        self._pdir_copy_btn.clicked.connect(lambda: self._copy_text(self._set_pdir_lbl.toolTip(), "Profile Path"))
        pdir_hdr.addWidget(pdir_key)
        pdir_hdr.addStretch(1)
        pdir_hdr.addWidget(self._pdir_copy_btn)
        pl.addLayout(pdir_hdr)

        self._set_pdir_lbl = QLabel("—")
        self._set_pdir_lbl.setObjectName("ChPathText")
        self._set_pdir_lbl.setWordWrap(True)
        self._set_pdir_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._set_pdir_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        pl.addWidget(self._set_pdir_lbl)
        lay.addWidget(prof_card)

        # Channel Configuration Dialog Shortcuts
        cfg_lbl = QLabel(tr("Channel Configuration"))
        cfg_lbl.setObjectName("FieldLabel")
        lay.addWidget(cfg_lbl)

        self._upload_settings_btn, self._cfg_upload_summary = self._make_config_tile(
            "Upload Settings",
            "queue",
            "Private · Manual confirm · 1×",
            self._edit_upload_settings,
        )
        self._sched_profile_btn, self._cfg_sched_summary = self._make_config_tile(
            "Scheduling Profile",
            "calendar",
            "System timezone · Max 1/day",
            self._edit_schedule_profile,
        )

        for tile in (self._upload_settings_btn, self._sched_profile_btn):
            lay.addWidget(tile)

        lay.addWidget(make_divider())

        # Isolated Danger Zone Card
        danger_card = QFrame()
        danger_card.setObjectName("DangerZoneCard")
        dgl = QVBoxLayout(danger_card)
        dgl.setContentsMargins(12, 10, 12, 12)
        dgl.setSpacing(8)

        dg_hdr = QHBoxLayout()
        dg_hdr.setSpacing(6)
        dg_ic = QLabel()
        dg_ic.setProperty("_ytbs_self_themed", True)
        dg_ic.setPixmap(make_icon("shield_alert", "#F16D75", 14).pixmap(14, 14))
        dg_title = QLabel(tr("Danger Zone"))
        dg_title.setObjectName("DangerZoneTitle")
        dg_hdr.addWidget(dg_ic)
        dg_hdr.addWidget(dg_title)
        dg_hdr.addStretch(1)
        dgl.addLayout(dg_hdr)

        self._danger_hint_lbl = QLabel(
            tr("Clearing a profile removes local login sessions. Deleting a channel removes its linked tasks and schedules.")
        )
        self._danger_hint_lbl.setObjectName("DangerZoneHint")
        self._danger_hint_lbl.setWordWrap(True)
        dgl.addWidget(self._danger_hint_lbl)

        danger_row = QHBoxLayout()
        danger_row.setSpacing(8)
        self._clear_profile_btn = QPushButton(tr("Clear Profile"))
        self._clear_profile_btn.setObjectName("DangerButton")
        self._clear_profile_btn.setIcon(make_icon("reset", "#F16D75", 13))
        self._clear_profile_btn.clicked.connect(self._clear_selected_profile)

        self._delete_btn = QPushButton(tr("Delete Channel"))
        self._delete_btn.setObjectName("DangerButton")
        self._delete_btn.setIcon(make_icon("trash", "#F16D75", 13))
        self._delete_btn.clicked.connect(self._delete_selected)

        danger_row.addWidget(self._clear_profile_btn, 1)
        danger_row.addWidget(self._delete_btn, 1)
        dgl.addLayout(danger_row)

        lay.addWidget(danger_card)
        lay.addStretch(1)
        return tab

    def _make_config_tile(self, label: str, icon_name: str, summary: str, slot) -> tuple[QPushButton, QLabel]:
        btn = QPushButton()
        btn.setObjectName("ChConfigTileBtn")
        btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn.setMinimumHeight(56)
        btn.clicked.connect(slot)

        lay = QHBoxLayout(btn)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(10)

        ic_lbl = QLabel()
        ic_lbl.setProperty("_ytbs_self_themed", True)
        ic_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        ic_lbl.setPixmap(make_icon(icon_name, "#8B93FF", 16).pixmap(16, 16))
        btn.setProperty("_tile_icon", icon_name)
        btn._tile_ic_lbl = ic_lbl  # type: ignore[attr-defined]

        txt_col = QVBoxLayout()
        txt_col.setContentsMargins(0, 0, 0, 0)
        txt_col.setSpacing(2)
        ttl_lbl = QLabel(tr(label))
        ttl_lbl.setObjectName("ChConfigTileTitle")
        ttl_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        sum_lbl = QLabel(tr(summary))
        sum_lbl.setObjectName("ChConfigTileSummary")
        sum_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        sum_lbl.setWordWrap(False)
        txt_col.addWidget(ttl_lbl)
        txt_col.addWidget(sum_lbl)

        chev = QLabel()
        chev.setProperty("_ytbs_self_themed", True)
        chev.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        chev.setPixmap(make_icon("chevron_right", "#758398", 13).pixmap(13, 13))
        btn._tile_chev_lbl = chev  # type: ignore[attr-defined]

        lay.addWidget(ic_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(txt_col, 1)
        lay.addWidget(chev, 0, Qt.AlignmentFlag.AlignVCenter)
        return btn, sum_lbl

    def _make_config_btn(self, label: str, icon_name: str, slot) -> QPushButton:
        btn = QPushButton(tr(label))
        btn.setObjectName("SecondaryButton")
        btn.setIcon(make_icon(icon_name, "#CBD5E1", 13))
        btn.clicked.connect(slot)
        return btn

    def _build_analytics_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(8)

        pipe_lbl = QLabel(tr("Upload Pipeline"))
        pipe_lbl.setObjectName("FieldLabel")
        lay.addWidget(pipe_lbl)

        stats_grid = QGridLayout()
        stats_grid.setContentsMargins(0, 0, 0, 0)
        stats_grid.setSpacing(8)
        self._pill_sched = StatPill("Scheduled", 0, "info")
        self._pill_pend = StatPill("Pending", 0, "warning")
        self._pill_comp = StatPill("Completed", 0, "success")
        self._pill_fail = StatPill("Failed", 0, "error")
        stats_grid.addWidget(self._pill_sched, 0, 0)
        stats_grid.addWidget(self._pill_pend, 0, 1)
        stats_grid.addWidget(self._pill_comp, 1, 0)
        stats_grid.addWidget(self._pill_fail, 1, 1)
        lay.addLayout(stats_grid)

        # Distribution bar
        bar_box = QFrame()
        bar_box.setObjectName("SubtleGroup")
        bbl = QVBoxLayout(bar_box)
        bbl.setContentsMargins(12, 10, 12, 10)
        bbl.setSpacing(6)
        bar_hdr = QHBoxLayout()
        bar_title = QLabel(tr("Status Distribution"))
        bar_title.setObjectName("MetaText")
        self._an_total_tasks_lbl = QLabel(tr("0 total"))
        self._an_total_tasks_lbl.setObjectName("MetaText")
        bar_hdr.addWidget(bar_title)
        bar_hdr.addStretch(1)
        bar_hdr.addWidget(self._an_total_tasks_lbl)
        bbl.addLayout(bar_hdr)

        self._breakdown_bar = UploadBreakdownBar()
        bbl.addWidget(self._breakdown_bar)

        legend = QHBoxLayout()
        legend.setSpacing(10)
        for text, color in (
            ("Completed", "#38C998"),
            ("Scheduled", "#60A5FA"),
            ("Pending", "#F0AD55"),
            ("Failed", "#F16D75"),
        ):
            dot = QLabel(f"● {tr(text)}")
            dot.setProperty("_ytbs_self_themed", True)
            dot.setStyleSheet(f"font-size: 10px; color: {color}; font-weight: 600;")
            legend.addWidget(dot)
        legend.addStretch(1)
        bbl.addLayout(legend)
        lay.addWidget(bar_box)

        # Conditional Attention Banner
        self._an_attention_banner = QFrame()
        self._an_attention_banner.setObjectName("AuthWarningBanner")
        abl = QHBoxLayout(self._an_attention_banner)
        abl.setContentsMargins(10, 8, 10, 8)
        abl.setSpacing(8)
        att_ic = QLabel()
        att_ic.setProperty("_ytbs_self_themed", True)
        att_ic.setPixmap(make_icon("alert_circle_filled", "#F59E0B", 15).pixmap(15, 15))
        self._an_attention_lbl = QLabel("")
        self._an_attention_lbl.setStyleSheet("font-size: 12px; color: #FCD34D; font-weight: 500;")
        self._an_attention_lbl.setWordWrap(True)
        abl.addWidget(att_ic, 0, Qt.AlignmentFlag.AlignVCenter)
        abl.addWidget(self._an_attention_lbl, 1)
        self._an_attention_banner.setVisible(False)
        lay.addWidget(self._an_attention_banner)

        # Runtime Snapshot Card
        rt_lbl = QLabel(tr("Runtime Snapshot"))
        rt_lbl.setObjectName("FieldLabel")
        lay.addWidget(rt_lbl)

        rt_card = QFrame()
        rt_card.setObjectName("SubtleGroup")
        rtl = QVBoxLayout(rt_card)
        rtl.setContentsMargins(12, 10, 12, 10)
        rtl.setSpacing(7)

        self._an_last_upload_lbl = self._add_kv_row(rtl, "Last Upload", "Never")
        self._an_concurrency_lbl = self._add_kv_row(rtl, "Concurrency", "1")
        lay.addWidget(rt_card)

        # YouTube Channel Metrics Sync Card
        yt_card = QFrame()
        yt_card.setObjectName("SubtleGroup")
        ytl = QVBoxLayout(yt_card)
        ytl.setContentsMargins(12, 10, 12, 10)
        ytl.setSpacing(6)
        yt_hdr = QHBoxLayout()
        yt_title = QLabel(tr("YouTube Channel Stats"))
        yt_title.setObjectName("MetaText")
        self._an_sync_btn = QPushButton(tr("Sync from YouTube"))
        self._an_sync_btn.setObjectName("GhostButton")
        self._an_sync_btn.setIcon(make_icon("refresh", "#8B93FF", 12))
        self._an_sync_btn.clicked.connect(self._sync_channel_stats)
        yt_hdr.addWidget(yt_title)
        yt_hdr.addStretch(1)
        yt_hdr.addWidget(self._an_sync_btn)
        ytl.addLayout(yt_hdr)

        self._an_yt_subs_lbl = self._add_kv_row(ytl, "Subscribers", "—")
        self._an_yt_videos_lbl = self._add_kv_row(ytl, "Videos", "—")
        self._an_yt_views_lbl = self._add_kv_row(ytl, "Total Views", "—")
        self._an_yt_synced_lbl = self._add_kv_row(ytl, "Last Synced", "Never")
        lay.addWidget(yt_card)

        lay.addStretch(1)
        return tab

    @staticmethod
    def _add_kv_row(parent_lay: QVBoxLayout, key_text: str, value_text: str) -> QLabel:
        row = QHBoxLayout()
        k = QLabel(tr(key_text))
        k.setObjectName("MetaText")
        v = QLabel(tr(value_text))
        v.setObjectName("ChKvValue")
        row.addWidget(k)
        row.addStretch(1)
        row.addWidget(v)
        parent_lay.addLayout(row)
        return v

    # ------------------------------------------------------------------
    # Tab & Filter State Handlers
    # ------------------------------------------------------------------
    def _switch_inspector_tab(self, index: int) -> None:
        self._active_tab = index
        self._insp_stack.setCurrentIndex(index)
        light = is_light_theme()
        for i, btn in enumerate(self._tab_btns):
            active = i == index
            btn.setProperty("active", "true" if active else "false")
            icon_name = str(btn.property("_tab_icon") or "info")
            ic_color = "#FFFFFF" if active else ("#475569" if light else "#94A0B8")
            btn.setIcon(make_icon(icon_name, ic_color, 13))
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _set_actions_enabled(self, enabled: bool) -> None:
        for btn in self._action_buttons:
            btn.setEnabled(enabled)
        self._basic_name_edit.setEnabled(enabled)
        self._basic_notes_edit.setEnabled(enabled)

    def _on_kpi_clicked(self, filter_key: str) -> None:
        idx = self._status_filter.findData(filter_key)
        if idx >= 0:
            self._status_filter.setCurrentIndex(idx)

    def _on_filter_changed(self, _val=None) -> None:
        self._current_page = 0
        self._apply_filter_and_render(preserve_selection=True)

    def _goto_page(self, page_idx: int) -> None:
        total_pages = max(1, math.ceil(len(self._filtered_channels) / _PAGE_SIZE))
        clamped = max(0, min(page_idx, total_pages - 1))
        if clamped != self._current_page:
            self._current_page = clamped
            self._render_channel_list()

    def _reset_filters(self) -> None:
        self._search_edit.blockSignals(True)
        self._search_edit.clear()
        self._search_edit.blockSignals(False)
        self._status_filter.blockSignals(True)
        self._status_filter.setCurrentIndex(0)
        self._status_filter.blockSignals(False)
        self._current_page = 0
        self._apply_filter_and_render(preserve_selection=True)

    # ------------------------------------------------------------------
    # Data Loading
    # ------------------------------------------------------------------
    def refresh(self) -> None:
        self._core.call_async(
            "GET_CHANNEL_MANAGEMENT_OVERVIEW",
            {},
            on_success=self._on_overview,
        )
        self._core.call_async(
            "LIST_BROWSER_PROFILES",
            {},
            on_success=self._on_profiles_v4,
        )
        self._core.call_async(
            "LIST_CHANNEL_SCHEDULE_PROFILES",
            {},
            on_success=self._on_sched_profiles,
        )
        self._core.call_async(
            "LIST_CHANNELS",
            {},
            on_success=self._render_channels,
            on_error=lambda err: self._notify(f"Failed loading channels: {err}", True),
        )

    def _on_sched_profiles(self, res: dict[str, Any]) -> None:
        self._sched_profiles_by_id = {
            str(p["channel_id"]): p for p in (res.get("profiles") or [])
        }
        if self._channels:
            self._update_inspector()

    def _on_overview(self, res: dict[str, Any]) -> None:
        new_ov = {str(row["channel_id"]): row for row in (res.get("channels") or [])}
        if new_ov == self._overview_by_id:
            return
        self._overview_by_id = new_ov
        if self._channels:
            self._apply_filter_and_render(preserve_selection=True)

    def _on_profiles_v4(self, res: dict[str, Any]) -> None:
        new_pv = {str(p["channel_id"]): p for p in (res.get("profiles") or [])}
        if new_pv == self._profiles_v4:
            return
        self._profiles_v4 = new_pv
        if self._channels:
            self._apply_filter_and_render(preserve_selection=True)

    def _render_channels(self, result: dict[str, Any]) -> None:
        self._channels = list(result.get("channels") or [])
        self._apply_filter_and_render(preserve_selection=True)

    def _channel_statuses(self, ch: dict[str, Any]) -> tuple[str, str]:
        cid = str(ch["id"])
        pv4 = self._profiles_v4.get(cid, {})
        ov = self._overview_by_id.get(cid, {})
        auth_st = str(ov.get("auth_status") or pv4.get("auth_status") or "not_configured")
        prof_st = str(ov.get("profile_status") or ch.get("profile_status") or "not_configured")
        return auth_st, prof_st

    def _sort_key_fn(self, mode: str):
        def _key(ch: dict[str, Any]):
            cid = str(ch["id"])
            ov = self._overview_by_id.get(cid, {})
            pv4 = self._profiles_v4.get(cid, {})
            auth_st, _ = self._channel_statuses(ch)
            name = str(ch.get("name") or "").lower()
            if mode == "name_desc":
                return name
            if mode == "status":
                rank = 0 if (bool(ch.get("is_enabled", True)) and auth_st == "authenticated") else (
                    1 if auth_st in ("session_expired", "channel_mismatch", "requires_user_attention") else (
                        2 if bool(ch.get("is_enabled", True)) else 3
                    )
                )
                return (rank, name)
            if mode == "subscribers_desc":
                sub = ov.get("subscriber_count")
                if sub is None:
                    sub = pv4.get("subscriber_count")
                return (0 if sub is not None else 1, -int(sub or 0), name)
            if mode == "completed_desc":
                return (-int(ov.get("completed_uploads", 0) or 0), name)
            if mode == "queued_desc":
                q = int(ov.get("pending_uploads", 0) or 0) + int(ov.get("scheduled_tasks", 0) or 0)
                return (-q, name)
            if mode == "last_upload_desc":
                return str(ov.get("last_successful_upload_at") or "")
            if mode == "created_asc":
                return (str(ch.get("created_at") or ""), name)
            return (name, str(pv4.get("verified_channel_handle") or ""))

        return _key

    def _apply_filter_and_render(self, *, preserve_selection: bool = False) -> None:
        target_id = self._selected_channel_id if preserve_selection else None
        query = self._search_edit.text().strip().lower()
        mode = str(self._status_filter.currentData() or "all")
        sort_mode = str(self._sort_combo.currentData() or "name_asc")

        self._clear_filters_btn.setVisible(bool(query) or mode != "all")

        # Update Top KPI Cards (always computed across ALL channels)
        total = len(self._channels)
        connected_cnt = 0
        disconnected_cnt = 0
        subscribers_total = 0
        synced_sub_channels = 0

        filtered: list[dict[str, Any]] = []
        for ch in self._channels:
            cid = str(ch["id"])
            pv4 = self._profiles_v4.get(cid, {})
            ov = self._overview_by_id.get(cid, {})
            auth_st, prof_st = self._channel_statuses(ch)
            is_enabled = bool(ch.get("is_enabled", True))

            if is_enabled and auth_st == "authenticated":
                connected_cnt += 1
            else:
                disconnected_cnt += 1
            sub_val = ov.get("subscriber_count")
            if sub_val is None:
                sub_val = pv4.get("subscriber_count")
            if sub_val is not None:
                subscribers_total += int(sub_val)
                synced_sub_channels += 1

            handle = resolve_channel_handle(ch, ov, pv4)
            ver_id = resolve_verified_channel_id(ch, ov, pv4)
            grp = str(ch.get("account_group") or "")
            notes = str(ch.get("notes") or "")

            if query:
                hay = f"{ch.get('name', '')} {handle} {ver_id} {grp} {notes}".lower()
                if query not in hay:
                    continue

            if mode == "connected" and not (is_enabled and auth_st == "authenticated"):
                continue
            elif mode == "disconnected" and (is_enabled and auth_st == "authenticated"):
                continue
            elif mode == "setup" and prof_st == "profile_available":
                continue
            elif mode == "disabled" and is_enabled:
                continue

            filtered.append(ch)

        self._count_badge.setText(tr(f"{total} {'channel' if total == 1 else 'channels'}"))
        self._kpi_total.set_value(total)
        self._kpi_connected.set_value(connected_cnt)
        self._kpi_disconnected.set_value(disconnected_cnt)
        if synced_sub_channels > 0:
            self._kpi_subscribers.set_value(format_compact_number(subscribers_total))
        else:
            self._kpi_subscribers.set_value("—")

        self._kpi_total.set_active(mode == "all")
        self._kpi_connected.set_active(mode == "connected")
        self._kpi_disconnected.set_active(mode == "disconnected")
        self._kpi_subscribers.set_active(False)

        reverse_sort = sort_mode in ("name_desc", "last_upload_desc")
        filtered.sort(key=self._sort_key_fn(sort_mode), reverse=reverse_sort)
        self._filtered_channels = filtered

        # Keep selection valid
        valid_ids = {str(c["id"]) for c in filtered}
        if target_id and target_id in valid_ids:
            self._selected_channel_id = target_id
        elif filtered:
            self._selected_channel_id = str(filtered[0]["id"])
        else:
            self._selected_channel_id = None

        self._render_channel_list()
        self._update_inspector()

    def _render_channel_list(self) -> None:
        # Clear existing card widgets immediately so re-renders never overlap
        while self._list_layout.count() > 1:
            item = self._list_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._channel_cards.clear()

        total_all = len(self._channels)
        total_filt = len(self._filtered_channels)

        if total_all == 0:
            self._list_stack.setCurrentIndex(1)
            self._range_label.setText(tr("Showing 0 channels"))
            self._pager_widget.setVisible(False)
            return

        if total_filt == 0:
            self._list_stack.setCurrentIndex(2)
            self._range_label.setText(tr("Showing 0 channels"))
            self._pager_widget.setVisible(False)
            return

        self._list_stack.setCurrentIndex(0)
        total_pages = max(1, math.ceil(total_filt / _PAGE_SIZE))
        self._current_page = max(0, min(self._current_page, total_pages - 1))
        start = self._current_page * _PAGE_SIZE
        end = min(total_filt, start + _PAGE_SIZE)

        for ch in self._filtered_channels[start:end]:
            cid = str(ch["id"])
            card = ChannelListCard(
                ch,
                self._overview_by_id.get(cid, {}),
                self._profiles_v4.get(cid, {}),
                is_selected=(cid == self._selected_channel_id),
            )
            card.selected.connect(self._select_channel_by_id)
            card.menu_requested.connect(self._show_card_menu)
            self._channel_cards[cid] = card
            self._list_layout.insertWidget(self._list_layout.count() - 1, card)

        self._range_label.setText(
            tr(f"Showing {start + 1}–{end} of {total_filt} {'channel' if total_filt == 1 else 'channels'}")
        )
        self._pager_widget.setVisible(total_pages > 1)
        self._page_num_lbl.setText(f"{self._current_page + 1} / {total_pages}")
        self._prev_page_btn.setEnabled(self._current_page > 0)
        self._next_page_btn.setEnabled(self._current_page < total_pages - 1)

    def _select_channel_by_id(self, channel_id: str) -> None:
        if self._selected_channel_id == channel_id:
            return
        self._selected_channel_id = channel_id
        for cid, card in self._channel_cards.items():
            card.set_selected(cid == channel_id)
        self._update_inspector()

    def _show_card_menu(self, channel_id: str, anchor: QWidget) -> None:
        self._select_channel_by_id(channel_id)
        ch = self._raw_selected_channel()
        if ch is None:
            return
        enabled = bool(ch.get("is_enabled", True))
        menu = QMenu(self)

        a_login = QAction(make_icon("play", "#A5AAFF", 13), tr("Open Browser (Login)"), menu)
        a_login.triggered.connect(self._open_browser_for_login)
        menu.addAction(a_login)

        a_verify = QAction(make_icon("check_all", "#CBD5E1", 13), tr("Verify Identity"), menu)
        a_verify.triggered.connect(self._verify_channel_identity)
        menu.addAction(a_verify)

        a_open_yt = QAction(make_icon("external", "#CBD5E1", 13), tr("Open in YouTube"), menu)
        a_open_yt.triggered.connect(self._open_in_youtube)
        menu.addAction(a_open_yt)

        menu.addSeparator()

        a_edit = QAction(make_icon("rename", "#CBD5E1", 13), tr("Edit"), menu)
        a_edit.triggered.connect(self._edit_selected)
        menu.addAction(a_edit)

        a_folder = QAction(make_icon("folder", "#CBD5E1", 13), tr("Profile Folder"), menu)
        a_folder.triggered.connect(self._open_selected_dir)
        menu.addAction(a_folder)

        a_toggle = QAction(tr("Disable Channel" if enabled else "Enable Channel"), menu)
        a_toggle.triggered.connect(self._toggle_selected)
        menu.addAction(a_toggle)

        menu.addSeparator()

        a_del = QAction(make_icon("trash", "#F16D75", 13), tr("Delete Channel"), menu)
        a_del.triggered.connect(self._delete_selected)
        menu.addAction(a_del)

        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    # ------------------------------------------------------------------
    # Inspector Update
    # ------------------------------------------------------------------
    def _raw_selected_channel(self) -> dict[str, Any] | None:
        if not self._selected_channel_id:
            return None
        for ch in self._filtered_channels:
            if str(ch["id"]) == self._selected_channel_id:
                return ch
        return None

    def _shared_group_peer_count(self, ch: dict[str, Any]) -> int:
        grp = str(ch.get("account_group") or "").strip()
        if not grp:
            return 0
        return sum(1 for c in self._channels if str(c.get("account_group") or "").strip() == grp)

    def _update_inspector(self) -> None:
        ch = self._raw_selected_channel()
        self._populating_inspector = True
        try:
            if ch is None:
                self._set_actions_enabled(False)
                self._insp_status_badge.set_status("No Selection", "idle")
                self._insp_avatar.set_channel("", seed="empty")
                self._insp_name_lbl.setText(tr("Select a channel"))
                self._insp_handle_lbl.setText("—")
                self._insp_note_preview_lbl.setText("")
                for key in ("comp", "pend", "sched"):
                    getattr(self, f"_hero_stat_{key}")["value"].setText("0")

                self._basic_name_edit.clear()
                self._basic_notes_edit.clear()
                self._notes_counter_lbl.setText(f"0 / {_MAX_NOTES_CHARS}")
                self._inline_save_row.setVisible(False)
                self._basic_url_edit.clear()
                self._basic_ver_id_lbl.setText("—")
                self._basic_grp_badge.set_state("Isolated", "inherited")

                self._set_prof_badge.set_state("—", "inherited")
                self._set_last_check_lbl.setText("—")
                self._set_pdir_lbl.setText("—")
                self._set_pdir_lbl.setToolTip("")
                self._cfg_upload_summary.setText("")

                self._pill_sched.set_value(0, "muted")
                self._pill_pend.set_value(0, "muted")
                self._pill_comp.set_value(0, "muted")
                self._pill_fail.set_value(0, "muted")
                self._breakdown_bar.set_counts(0, 0, 0, 0)
                self._an_total_tasks_lbl.setText(tr("0 total"))
                self._an_attention_banner.setVisible(False)
                self._an_last_upload_lbl.setText(tr("Never"))
                self._an_concurrency_lbl.setText("1")
                self._an_yt_subs_lbl.setText("—")
                self._an_yt_videos_lbl.setText("—")
                self._an_yt_views_lbl.setText("—")
                self._an_yt_synced_lbl.setText(tr("Never"))
                return

            cid = str(ch["id"])
            pv4 = self._profiles_v4.get(cid, {})
            ov = self._overview_by_id.get(cid, {})
            _auth_st, status_lbl, status_key = channel_connection_state(ch, ov, pv4)
            _auth_raw, prof_st = self._channel_statuses(ch)
            enabled = bool(ch.get("is_enabled", True))
            ch_name = str(ch.get("name") or "")
            handle = resolve_channel_handle(ch, ov, pv4)
            ver_id = resolve_verified_channel_id(ch, ov, pv4)
            raw_notes = str(ch.get("notes") or "")
            yt_desc = str(ov.get("channel_description") or pv4.get("channel_description") or "").strip()
            avatar_path = str(ov.get("avatar_cache_path") or pv4.get("avatar_cache_path") or "").strip() or None
            sub_cnt = ov.get("subscriber_count") if ov.get("subscriber_count") is not None else pv4.get("subscriber_count")
            vid_cnt = ov.get("video_count") if ov.get("video_count") is not None else pv4.get("video_count")
            views_cnt = ov.get("total_views") if ov.get("total_views") is not None else pv4.get("total_views")
            synced_at = str(ov.get("metadata_synced_at") or pv4.get("metadata_synced_at") or "").replace("T", " ")[:19]
            grp = str(ch.get("account_group") or "").strip()
            peer_cnt = self._shared_group_peer_count(ch)

            self._set_actions_enabled(True)
            self._insp_status_badge.set_status(status_lbl, status_key)
            self._insp_avatar.set_channel(ch_name, seed=cid, avatar_path=avatar_path)
            self._insp_name_lbl.setText(ch_name)
            self._insp_handle_lbl.setText(handle if handle else tr("Not verified yet"))
            compact_note = " ".join((raw_notes or yt_desc).split())
            self._insp_note_preview_lbl.setText(compact_note[:110] + ("…" if len(compact_note) > 110 else ""))
            self._insp_note_preview_lbl.setVisible(bool(compact_note))

            sched_n = int(ov.get("scheduled_tasks", 0) or 0)
            pend_n = int(ov.get("pending_uploads", 0) or 0)
            comp_n = int(ov.get("completed_uploads", 0) or 0)
            fail_n = int(ov.get("failed_uploads", 0) or 0)
            attn_n = int(ov.get("requires_attention", 0) or 0)

            stat_ic_col = "#64748B" if is_light_theme() else "#94A3B8"
            if any(v is not None for v in (sub_cnt, vid_cnt, views_cnt)):
                self._hero_stat_comp["value"].setText(format_compact_number(sub_cnt))
                self._hero_stat_comp["label"].setText(tr("Subscribers"))
                self._hero_stat_comp["icon_name"] = "users"
                self._hero_stat_comp["icon"].setPixmap(make_icon("users", stat_ic_col, 13).pixmap(13, 13))
                self._hero_stat_pend["value"].setText(format_compact_number(vid_cnt))
                self._hero_stat_pend["label"].setText(tr("Videos"))
                self._hero_stat_pend["icon_name"] = "video"
                self._hero_stat_pend["icon"].setPixmap(make_icon("video", stat_ic_col, 13).pixmap(13, 13))
                self._hero_stat_sched["value"].setText(format_compact_number(views_cnt))
                self._hero_stat_sched["label"].setText(tr("Total Views"))
                self._hero_stat_sched["icon_name"] = "trending_up"
                self._hero_stat_sched["icon"].setPixmap(make_icon("trending_up", stat_ic_col, 13).pixmap(13, 13))
            else:
                self._hero_stat_comp["value"].setText(format_compact_number(comp_n))
                self._hero_stat_comp["label"].setText(tr("Completed"))
                self._hero_stat_comp["icon_name"] = "check"
                self._hero_stat_comp["icon"].setPixmap(make_icon("check", stat_ic_col, 13).pixmap(13, 13))
                self._hero_stat_pend["value"].setText(format_compact_number(pend_n))
                self._hero_stat_pend["label"].setText(tr("Pending"))
                self._hero_stat_pend["icon_name"] = "clock"
                self._hero_stat_pend["icon"].setPixmap(make_icon("clock", stat_ic_col, 13).pixmap(13, 13))
                self._hero_stat_sched["value"].setText(format_compact_number(sched_n))
                self._hero_stat_sched["label"].setText(tr("Scheduled"))
                self._hero_stat_sched["icon_name"] = "calendar"
                self._hero_stat_sched["icon"].setPixmap(make_icon("calendar", stat_ic_col, 13).pixmap(13, 13))

            # Basic Info Tab
            self._basic_name_edit.setText(ch_name)
            self._basic_notes_edit.setPlainText(raw_notes)
            self._notes_counter_lbl.setText(f"{len(raw_notes)} / {_MAX_NOTES_CHARS}")
            self._inline_save_row.setVisible(False)
            self._basic_url_edit.setText(str(ch.get("url") or resolve_youtube_url(ch, ov, pv4)))
            self._basic_ver_id_lbl.setText(ver_id if ver_id else tr("Unverified"))
            if grp:
                grp_text = f"{grp} ({peer_cnt})" if peer_cnt > 1 else grp
                self._basic_grp_badge.set_state(grp_text, "custom")
            else:
                self._basic_grp_badge.set_state("Isolated", "inherited")

            # Settings Tab
            self._toggle_btn.setText(tr("Disable Channel" if enabled else "Enable Channel"))
            prof_lbl = (
                "Available"
                if prof_st == "profile_available"
                else prof_st.replace("_", " ").title()
            )
            self._set_prof_badge.set_state(
                prof_lbl, "ready" if prof_st == "profile_available" else "warning"
            )
            last_chk = str(ch.get("profile_last_checked_at") or "").replace("T", " ")[:19]
            self._set_last_check_lbl.setText(last_chk if last_chk else tr("Never"))
            raw_pdir = str(ch.get("profile_dir") or "")
            wrap_pdir = raw_pdir.replace("\\", "\\\u200b").replace("/", "/\u200b") if raw_pdir else tr("Not configured")
            self._set_pdir_lbl.setText(wrap_pdir)
            self._set_pdir_lbl.setToolTip(raw_pdir)

            vis = str(ov.get("default_visibility") or "private").title()
            aud_raw = str(ov.get("default_audience") or "unset")
            aud_lbl = {
                "not_made_for_kids": tr("Not for kids"),
                "made_for_kids": tr("Made for kids"),
            }.get(aud_raw, tr("Unset"))
            conc = int(ov.get("upload_concurrency") or 1)
            cmode = str(ov.get("confirmation_mode") or "manual_confirmation")
            cmode_lbl = tr("Manual confirm") if cmode == "manual_confirmation" else tr("Auto opt-in")
            self._cfg_upload_summary.setText(f"{tr(vis)} · {aud_lbl} · {conc}× · {cmode_lbl}")

            sp = self._sched_profiles_by_id.get(cid, {})
            sp_tz = str(sp.get("timezone") or "").strip() or tr("System timezone")
            sp_max = int(sp.get("max_per_day") or 1)
            sp_thumb = str(ov.get("thumbnail_policy") or "optional")
            thumb_tag = f" · {tr('Thumb required')}" if sp_thumb == "required" else ""
            self._cfg_sched_summary.setText(f"{sp_tz} · {tr(f'Max {sp_max}/day')}{thumb_tag}")

            if grp and peer_cnt > 1:
                self._danger_hint_lbl.setText(
                    tr(
                        f"Shared login group '{grp}': clearing this profile will sign out {peer_cnt} linked channels at once."
                    )
                )
            else:
                self._danger_hint_lbl.setText(
                    tr("Clearing a profile removes local login sessions. Deleting a channel removes its linked tasks and schedules.")
                )

            # Analytics Tab
            self._pill_sched.set_value(sched_n, "info" if sched_n else "muted")
            self._pill_pend.set_value(pend_n, "warning" if pend_n else "muted")
            self._pill_comp.set_value(comp_n, "success" if comp_n else "muted")
            self._pill_fail.set_value(fail_n, "error" if fail_n else "muted")

            total_tasks = sched_n + pend_n + comp_n + fail_n
            self._breakdown_bar.set_counts(comp_n, sched_n, pend_n, fail_n)
            self._an_total_tasks_lbl.setText(tr(f"{total_tasks} total"))

            if attn_n > 0:
                self._an_attention_lbl.setText(
                    tr(f"{attn_n} upload task(s) require manual attention.")
                )
                self._an_attention_banner.setVisible(True)
            else:
                self._an_attention_banner.setVisible(False)

            last_up = str(ov.get("last_successful_upload_at") or "").replace("T", " ")[:19]
            self._an_last_upload_lbl.setText(last_up if last_up else tr("Never"))
            self._an_concurrency_lbl.setText(str(ov.get("upload_concurrency", 1)))
            self._an_yt_subs_lbl.setText(format_compact_number(sub_cnt))
            self._an_yt_videos_lbl.setText(format_compact_number(vid_cnt))
            self._an_yt_views_lbl.setText(format_compact_number(views_cnt))
            self._an_yt_synced_lbl.setText(synced_at if synced_at else tr("Never"))
        finally:
            self._populating_inspector = False

    # ------------------------------------------------------------------
    # Inline Basic Info Editing
    # ------------------------------------------------------------------
    def _on_basic_notes_changed(self) -> None:
        text = self._basic_notes_edit.toPlainText()
        if len(text) > _MAX_NOTES_CHARS:
            cursor = self._basic_notes_edit.textCursor()
            self._basic_notes_edit.blockSignals(True)
            self._basic_notes_edit.setPlainText(text[:_MAX_NOTES_CHARS])
            cursor.setPosition(_MAX_NOTES_CHARS)
            self._basic_notes_edit.setTextCursor(cursor)
            self._basic_notes_edit.blockSignals(False)
            text = text[:_MAX_NOTES_CHARS]
        self._notes_counter_lbl.setText(f"{len(text)} / {_MAX_NOTES_CHARS}")
        self._on_basic_field_edited()

    def _on_basic_field_edited(self) -> None:
        if self._populating_inspector:
            return
        ch = self._raw_selected_channel()
        if ch is None:
            self._inline_save_row.setVisible(False)
            return
        dirty = (
            self._basic_name_edit.text().strip() != str(ch.get("name") or "").strip()
            or self._basic_notes_edit.toPlainText().strip() != str(ch.get("notes") or "").strip()
        )
        self._inline_save_row.setVisible(dirty)
        self._inline_save_btn.setEnabled(bool(self._basic_name_edit.text().strip()))

    def _discard_inline_basic_changes(self) -> None:
        self._update_inspector()

    def _save_inline_basic_changes(self) -> None:
        ch = self._selected_channel()
        if not ch:
            return
        new_name = self._basic_name_edit.text().strip()
        if not new_name:
            self._notify("Channel name is required.", True)
            return
        new_notes = self._basic_notes_edit.toPlainText().strip()
        self._core.call_async(
            "UPDATE_CHANNEL",
            {"id": ch["id"], "name": new_name, "notes": new_notes},
            on_success=lambda _res: (self._notify("Channel updated."), self.refresh()),
            on_error=lambda err: self._notify(f"Update channel failed: {err}", True),
        )

    # ------------------------------------------------------------------
    # Existing Actions (Preserved 100%)
    # ------------------------------------------------------------------
    def _selected_channel(self) -> dict[str, Any] | None:
        ch = self._raw_selected_channel()
        if ch is not None:
            return ch
        self._notify("Select a channel first.", True)
        return None

    def _copy_text(self, text: str, label: str) -> None:
        val = str(text or "").strip()
        if not val or val in ("—", tr("Unverified"), tr("Not configured")):
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(val)
            self._notify(f"{label} copied to clipboard.")

    def _open_in_youtube(self) -> None:
        ch = self._selected_channel()
        if not ch:
            return
        cid = str(ch["id"])
        url = resolve_youtube_url(
            ch,
            self._overview_by_id.get(cid, {}),
            self._profiles_v4.get(cid, {}),
        )
        QDesktopServices.openUrl(QUrl(url))

    def _reload_selected_channel(self) -> None:
        ch = self._selected_channel()
        if not ch:
            return
        self._core.call_async(
            "REFRESH_CHANNEL_PROFILE_STATUS",
            {"id": ch["id"]},
            on_success=lambda _res: (self._notify("Profile status refreshed."), self.refresh()),
            on_error=lambda err: self._notify(f"Status refresh failed: {err}", True),
        )

    def _existing_account_groups(self) -> list[str]:
        return [
            str(c.get("account_group") or "").strip()
            for c in self._channels
            if str(c.get("account_group") or "").strip()
        ]

    def _add_channel(self) -> None:
        dlg = ChannelDialog(parent=self, existing_account_groups=self._existing_account_groups())
        if dlg.exec():
            self._core.call_async(
                "CREATE_CHANNEL",
                dlg.payload(),
                on_success=lambda _res: (self._notify("Channel created."), self.refresh()),
                on_error=lambda err: self._notify(f"Create channel failed: {err}", True),
            )

    def _edit_selected(self) -> None:
        ch = self._selected_channel()
        if not ch:
            return
        cid = str(ch["id"])
        ov = self._overview_by_id.get(cid, {})
        pv4 = self._profiles_v4.get(cid, {})
        enriched = dict(ch)
        avatar_path = str(ov.get("avatar_cache_path") or pv4.get("avatar_cache_path") or "").strip()
        if avatar_path:
            enriched["avatar_cache_path"] = avatar_path
        dlg = ChannelDialog(
            channel=enriched,
            parent=self,
            existing_account_groups=self._existing_account_groups(),
        )
        if dlg.exec():
            self._core.call_async(
                "UPDATE_CHANNEL",
                dlg.payload(),
                on_success=lambda _res: (self._notify("Channel updated."), self.refresh()),
                on_error=lambda err: self._notify(f"Update channel failed: {err}", True),
            )

    def _edit_schedule_profile(self) -> None:
        ch = self._selected_channel()
        if not ch:
            return
        self._core.call_async(
            "GET_CHANNEL_SCHEDULE_PROFILE",
            {"channel_id": ch["id"]},
            on_success=lambda prof: self._open_schedule_profile_dialog(ch, prof),
            on_error=lambda err: self._notify(f"Load scheduling profile failed: {err}", True),
        )

    def _open_schedule_profile_dialog(
        self, ch: dict[str, Any], profile: dict[str, Any]
    ) -> None:
        cid = str(ch["id"])
        ov = self._overview_by_id.get(cid, {})
        pv4 = self._profiles_v4.get(cid, {})
        avatar_path = str(ov.get("avatar_cache_path") or pv4.get("avatar_cache_path") or "").strip() or None
        dlg = ScheduleProfileDialog(ch, profile, parent=self, avatar_path=avatar_path)
        if dlg.exec():
            self._core.call_async(
                "UPSERT_CHANNEL_SCHEDULE_PROFILE",
                dlg.payload(),
                on_success=lambda _r: (
                    self._notify(f"Saved scheduling profile for channel '{ch['name']}'."),
                    self.refresh(),
                ),
                on_error=lambda err: self._notify(
                    f"Save scheduling profile failed: {err}", True
                ),
            )

    def _edit_upload_settings(self) -> None:
        ch = self._selected_channel()
        if not ch:
            return
        self._core.call_async(
            "GET_CHANNEL_UPLOAD_SETTINGS",
            {"channel_id": ch["id"]},
            on_success=lambda s: self._core.call_async(
                "LIST_DESCRIPTION_TEMPLATES",
                {},
                on_success=lambda tres: self._open_upload_settings_dialog(
                    ch, s, tres.get("templates") or []
                ),
                on_error=lambda _e: self._open_upload_settings_dialog(ch, s, None),
            ),
            on_error=lambda err: self._notify(f"Load upload settings failed: {err}", True),
        )

    def _open_upload_settings_dialog(
        self,
        ch: dict[str, Any],
        settings: dict[str, Any],
        templates: list[dict[str, Any]] | None = None,
    ) -> None:
        cid = str(ch["id"])
        ov = self._overview_by_id.get(cid, {})
        pv4 = self._profiles_v4.get(cid, {})
        avatar_path = str(ov.get("avatar_cache_path") or pv4.get("avatar_cache_path") or "").strip() or None
        ver_id = resolve_verified_channel_id(ch, ov, pv4) or None
        handle = resolve_channel_handle(ch, ov, pv4) or None
        dlg = ChannelUploadSettingsDialog(
            ch,
            settings,
            parent=self,
            templates=templates,
            verified_channel_id=ver_id,
            verified_channel_handle=handle,
            avatar_path=avatar_path,
        )
        if dlg.exec():
            pl = dlg.payload()
            tpl_id = pl.pop("default_template_id", None) if "default_template_id" in pl else None
            if templates is not None:
                self._core.call_async(
                    "UPDATE_CHANNEL",
                    {"id": ch["id"], "default_template_id": tpl_id},
                )
            self._core.call_async(
                "UPSERT_CHANNEL_UPLOAD_SETTINGS",
                pl,
                on_success=lambda _r: (
                    self._notify(f"Saved upload settings for channel '{ch['name']}'."),
                    self.refresh(),
                ),
                on_error=lambda err: self._notify(f"Save upload settings failed: {err}", True),
            )

    def _open_browser_for_login(self) -> None:
        ch = self._selected_channel()
        if not ch:
            return
        if self._workers is None:
            self._notify("Worker manager not attached.", True)
            return
        self._notify(
            f"Launching native system browser for '{ch['name']}' (no automation flags). Sign in to YouTube Studio, then close that browser window."
        )
        self._workers.open_channel_browser_for_login_async(
            ch,
            on_success=lambda res: self._on_native_login_closed(ch, res),
            on_error=lambda err: self._notify(f"Browser launch failed: {err}", True),
        )

    def _on_native_login_closed(self, ch: dict[str, Any], res: dict[str, Any]) -> None:
        bch = res.get("browser_channel", "chrome")
        lock_ok = bool(res.get("lock_released", True))
        self.refresh()
        if not lock_ok:
            self._notify(
                f"Browser closed for '{ch['name']}', but profile lock is still releasing. Wait 2s and click 'Verify Identity'.",
                True,
            )
            return
        if res.get("auto_verify", True):
            self._notify(
                f"Native '{bch}' login window closed & profile unlocked for '{ch['name']}'. Auto-verifying YouTube Studio channel identity…"
            )
            self._run_verify_for_channel(ch)
        else:
            self._notify(
                f"Native '{bch}' login window closed & profile unlocked for '{ch['name']}'. Click 'Verify Identity' to confirm authentication."
            )

    def _sync_channel_stats(self) -> None:
        ch = self._selected_channel()
        if not ch:
            return
        if self._workers is None:
            self._notify("Worker manager not attached.", True)
            return
        cid = str(ch["id"])
        ov = self._overview_by_id.get(cid, {})
        pv4 = self._profiles_v4.get(cid, {})
        ver_id = resolve_verified_channel_id(ch, ov, pv4)
        handle = resolve_channel_handle(ch, ov, pv4)
        if not ver_id and not handle and "youtube.com" not in str(ch.get("url") or "").lower():
            self._run_verify_for_channel(ch)
            return
        self._notify(f"Syncing public YouTube stats for '{ch['name']}'…")
        self._workers.sync_channel_public_metadata_async(
            ch,
            verified_channel_id=ver_id or None,
            verified_channel_handle=handle or None,
            on_success=lambda res: (
                self._notify(res.get("message", "Channel stats synced."), not bool(res.get("synced"))),
                self.refresh(),
            ),
            on_error=lambda err: self._notify(f"Sync failed: {err}", True),
        )

    def _verify_channel_identity(self) -> None:
        ch = self._selected_channel()
        if not ch:
            return
        self._run_verify_for_channel(ch)

    def _run_verify_for_channel(self, ch: dict[str, Any]) -> None:
        if self._workers is None:
            self._notify("Worker manager not attached.", True)
            return
        self._notify(f"Verifying live YouTube Studio identity for '{ch['name']}'…")
        self._workers.verify_channel_identity_async(
            ch,
            on_success=lambda res: (
                self._notify(res.message, not res.verified),
                self.refresh(),
            ),
            on_error=lambda err: self._notify(f"Identity verification failed: {err}", True),
        )

    def _toggle_selected(self) -> None:
        ch = self._selected_channel()
        if not ch:
            return
        self._core.call_async(
            "UPDATE_CHANNEL",
            {"id": ch["id"], "is_enabled": not bool(ch.get("is_enabled", True))},
            on_success=lambda _res: (self._notify("Channel state updated."), self.refresh()),
            on_error=lambda err: self._notify(f"Toggle failed: {err}", True),
        )

    def _open_selected_dir(self) -> None:
        ch = self._selected_channel()
        if not ch:
            return
        dir_str = ch.get("profile_dir") or ""
        if not dir_str:
            self._notify("Profile directory is not configured.", True)
            return
        p = Path(dir_str)
        p.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))

    def _refresh_selected_status(self) -> None:
        ch = self._selected_channel()
        if not ch:
            return
        self._core.call_async(
            "REFRESH_CHANNEL_PROFILE_STATUS",
            {"id": ch["id"]},
            on_success=lambda _res: (self._notify("Profile status refreshed."), self.refresh()),
            on_error=lambda err: self._notify(f"Status refresh failed: {err}", True),
        )

    def _clear_selected_profile(self) -> None:
        ch = self._selected_channel()
        if not ch:
            return
        grp = str(ch.get("account_group") or "").strip()
        peer_cnt = self._shared_group_peer_count(ch)
        extra = ""
        if grp and peer_cnt > 1:
            extra = tr(
                f"\n\nWarning: This profile is shared by {peer_cnt} channels in account group '{grp}'. All of them will be signed out."
            )
        dlg = DangerConfirmDialog(
            title="Confirm Clear Browser Profile",
            heading=f"Clear browser profile for '{ch['name']}'?",
            message=tr(
                "This removes all local browser session files inside that profile directory. You will need to sign in again before uploading."
            )
            + extra,
            confirm_button_text="Clear Profile",
            parent=self,
        )
        if not dlg.exec():
            return
        self._core.call_async(
            "CLEAR_CHANNEL_PROFILE",
            {"id": ch["id"], "confirmed": True},
            on_success=lambda _res: (self._notify("Browser profile directory cleared."), self.refresh()),
            on_error=lambda err: self._notify(f"Clear profile failed: {err}", True),
        )

    def _delete_selected(self) -> None:
        ch = self._selected_channel()
        if not ch:
            return
        cid = str(ch["id"])
        ov = self._overview_by_id.get(cid, {})
        linked = (
            int(ov.get("scheduled_tasks", 0) or 0)
            + int(ov.get("pending_uploads", 0) or 0)
            + int(ov.get("completed_uploads", 0) or 0)
            + int(ov.get("failed_uploads", 0) or 0)
        )
        ch_name = str(ch.get("name") or "")
        msg = tr(
            f"Delete channel '{ch_name}' and its associated records from SQLite?\n"
            f"Linked upload tasks affected: {linked}."
        )
        dlg = DangerConfirmDialog(
            title="Delete Channel",
            heading=f"Permanently delete '{ch_name}'?",
            message=msg,
            confirm_button_text="Delete Permanently",
            require_exact_text=ch_name,
            require_label=tr(f"Type '{ch_name}' to confirm deletion:"),
            parent=self,
        )
        if not dlg.exec():
            return
        self._selected_channel_id = None
        self._core.call_async(
            "DELETE_CHANNEL",
            {"id": cid},
            on_success=lambda _res: (self._notify("Channel deleted."), self.refresh()),
            on_error=lambda err: self._notify(f"Delete channel failed: {err}", True),
        )

    # ------------------------------------------------------------------
    # Live Theme & Language Hooks
    # ------------------------------------------------------------------
    def refresh_theme(self) -> None:
        light = is_light_theme()
        for card in (self._kpi_total, self._kpi_connected, self._kpi_disconnected, self._kpi_subscribers):
            card.refresh_theme()
        for card in self._channel_cards.values():
            card.refresh_theme()
        self._insp_status_badge.refresh_theme()
        self._basic_grp_badge.refresh_theme()
        self._set_prof_badge.refresh_theme()
        self._insp_avatar.update()
        self._breakdown_bar.update()
        self._pill_sched.refresh_theme()
        self._pill_pend.refresh_theme()
        self._pill_comp.refresh_theme()
        self._pill_fail.refresh_theme()
        self._insp_hdr_icon.setPixmap(
            make_icon("nav_channels", "#4F46E5" if light else "#8B93FF", 16).pixmap(16, 16)
        )
        self._empty_no_channels.refresh_theme()
        self._empty_no_matches.refresh_theme()
        stat_ic_color = "#64748B" if light else "#94A3B8"
        tile_ic_color = "#4F46E5" if light else "#8B93FF"
        for btn in (self._upload_settings_btn, self._sched_profile_btn):
            if hasattr(btn, "_tile_ic_lbl"):
                ic_name = str(btn.property("_tile_icon") or "settings_gear")
                btn._tile_ic_lbl.setPixmap(make_icon(ic_name, tile_ic_color, 16).pixmap(16, 16))
            if hasattr(btn, "_tile_chev_lbl"):
                btn._tile_chev_lbl.setPixmap(make_icon("chevron_right", stat_ic_color, 13).pixmap(13, 13))
        for key in ("comp", "pend", "sched"):
            st = getattr(self, f"_hero_stat_{key}")
            st["icon"].setPixmap(make_icon(st["icon_name"], stat_ic_color, 13).pixmap(13, 13))
        self._switch_inspector_tab(self._active_tab)

    def refresh_language(self) -> None:
        self.title_label.setText(tr("Channel Management"))
        self._subtitle_label.setText(tr("Manage your YouTube channels, view details and configure settings"))
        self._search_edit.setPlaceholderText(tr("Search channels, @handle, or notes..."))
        for card in (self._kpi_total, self._kpi_connected, self._kpi_disconnected, self._kpi_subscribers):
            card.refresh_language()
        tab_labels = ("Basic Info", "Settings", "Analytics")
        for btn, lbl in zip(self._tab_btns, tab_labels):
            btn.setText(tr(lbl))
        self._insp_title_lbl.setText(tr("Channel Details"))
        self._empty_no_channels._title_lbl.setText(tr("No YouTube channels yet"))
        self._empty_no_channels._desc_lbl.setText(
            tr("Add your first channel to isolate its browser profile, verify identity, and configure upload defaults.")
        )
        if self._empty_no_channels.action_btn is not None:
            self._empty_no_channels.action_btn.setText(tr("Add Channel"))
        self._empty_no_matches._title_lbl.setText(tr("No matching channels"))
        self._empty_no_matches._desc_lbl.setText(
            tr("Try adjusting your search query or clearing the active status filter.")
        )
        if self._empty_no_matches.action_btn is not None:
            self._empty_no_matches.action_btn.setText(tr("Clear Filters"))
        self._apply_filter_and_render(preserve_selection=True)
