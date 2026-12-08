"""Channel Management page styled in the unified V3 dark desktop Master-Detail design system."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services.core_client import CoreClient
from services.worker_manager import WorkerManager
from ui.components import StatusBadge
from ui.i18n import tr
from ui.components.quick_upload_widgets import (
    OverrideBadge,
    StatPill,
    make_divider,
    make_icon,
    make_page_title_icon,
    make_vdivider,
)
from ui.dialogs import (
    ChannelDialog,
    ChannelUploadSettingsDialog,
    ScheduleProfileDialog,
    WritingProfileDialog,
)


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
        self._selected_channel_id: str | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ------------------------------------------------------------------
        # 1. Unified V3 Header Bar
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

        self.title_label = QLabel("Channel Management")
        self.title_label.setObjectName("PageTitle")
        self._count_badge = QLabel("0 channels")
        self._count_badge.setObjectName("ChipBadge")
        title_row.addWidget(make_page_title_icon("nav_channels"), 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(self.title_label)
        title_row.addWidget(self._count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)

        sub = QLabel(
            "Manage YouTube channels, isolated browser profiles, authentication status, and upload settings"
        )
        sub.setObjectName("PageSubtitle")
        title_box.addLayout(title_row)
        title_box.addWidget(sub)
        header.addLayout(title_box, 1)

        hdr_actions = QHBoxLayout()
        hdr_actions.setSpacing(8)
        hdr_refresh = QPushButton("Refresh")
        hdr_refresh.setObjectName("SecondaryButton")
        hdr_refresh.setIcon(make_icon("refresh", "#CBD5E1", 14))
        hdr_refresh.clicked.connect(self.refresh)

        add_btn = QPushButton("Add Channel")
        add_btn.setObjectName("PrimaryButton")
        add_btn.setIcon(make_icon("plus", "#FFFFFF", 14))
        add_btn.clicked.connect(self._add_channel)

        hdr_actions.addWidget(hdr_refresh)
        hdr_actions.addWidget(make_vdivider())
        hdr_actions.addWidget(add_btn)
        header.addLayout(hdr_actions)
        root.addWidget(header_bar)

        # ------------------------------------------------------------------
        # 2. Compact Filter & Fleet Health Strip
        # ------------------------------------------------------------------
        filter_bar = QFrame()
        filter_bar.setObjectName("ChFilterBar")
        f_lay = QHBoxLayout(filter_bar)
        f_lay.setContentsMargins(20, 10, 20, 10)
        f_lay.setSpacing(8)

        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Search channel, verified ID, or account group...")
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.setMaximumWidth(320)
        self._search_edit.textChanged.connect(lambda _t: self._apply_filter_and_render(preserve_selection=True))

        self._status_filter = QComboBox()
        for lbl, val in (
            ("All Channels", "all"),
            ("Authenticated", "authenticated"),
            ("Available Profile", "available"),
            ("Needs Setup", "setup"),
            ("Disabled", "disabled"),
        ):
            self._status_filter.addItem(lbl, val)
        self._status_filter.setMinimumWidth(145)
        self._status_filter.currentIndexChanged.connect(lambda _i: self._apply_filter_and_render(preserve_selection=True))

        self._clear_filters_btn = QPushButton("Clear")
        self._clear_filters_btn.setObjectName("GhostButton")
        self._clear_filters_btn.setVisible(False)
        self._clear_filters_btn.clicked.connect(self._reset_filters)

        self._sum_auth_badge = OverrideBadge("0 Authenticated", "inherited")
        self._sum_avail_badge = OverrideBadge("0 Available", "inherited")
        self._sum_setup_badge = OverrideBadge("0 Needs Setup", "inherited")

        f_lay.addWidget(self._search_edit, 2)
        f_lay.addWidget(self._status_filter)
        f_lay.addWidget(self._clear_filters_btn)
        f_lay.addStretch(1)
        f_lay.addWidget(self._sum_auth_badge)
        f_lay.addWidget(self._sum_avail_badge)
        f_lay.addWidget(self._sum_setup_badge)
        root.addWidget(filter_bar)

        # ------------------------------------------------------------------
        # 3. Horizontal Master-Detail Workspace
        # ------------------------------------------------------------------
        body = QVBoxLayout()
        body.setContentsMargins(16, 12, 16, 14)
        body.setSpacing(0)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("ChannelsMainSplitter")
        splitter.setChildrenCollapsible(False)

        # Left Pane: Channel Directory Card
        dir_card = QFrame()
        dir_card.setObjectName("ChCard")
        dir_card.setMinimumWidth(460)
        dl = QVBoxLayout(dir_card)
        dl.setContentsMargins(14, 12, 14, 12)
        dl.setSpacing(8)

        d_hdr = QHBoxLayout()
        d_hdr.setSpacing(8)
        d_title = QLabel("Channels")
        d_title.setObjectName("SectionTitle")
        self._table_count_badge = QLabel("0")
        self._table_count_badge.setObjectName("ChipBadge")
        d_hint = QLabel("Select a channel to manage browser login, profiles, and settings")
        d_hint.setObjectName("MetaText")
        d_hdr.addWidget(d_title)
        d_hdr.addWidget(self._table_count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        d_hdr.addStretch(1)
        d_hdr.addWidget(d_hint)
        dl.addLayout(d_hdr)

        # Preserve exact 15 columns for Phase 4/5 contract
        self._table = QTableWidget(0, 15)
        self._table.setObjectName("ChannelsTable")
        self._table.setHorizontalHeaderLabels(
            [
                "Channel Name",
                "Verified ID",
                "Account Group",
                "Auth Status",
                "Profile Status",
                "Enabled",
                "Scheduled",
                "Pending",
                "Completed",
                "Failed",
                "Attention",
                "Last Upload",
                "Concurrency",
                "Watch Folders",
                "Local Profile Directory",
            ]
        )
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(42)

        hh = self._table.horizontalHeader()
        hh.setStretchLastSection(False)
        col_widths = {
            0: 195,
            1: 120,
            2: 112,
            3: 136,
            4: 132,
            5: 94,
            6: 82,
            7: 74,
            8: 84,
            9: 66,
            10: 78,
            11: 145,
            12: 92,
            13: 150,
            14: 260,
        }
        for col, width in col_widths.items():
            hh.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            self._table.setColumnWidth(col, width)

        self._table.itemSelectionChanged.connect(self._update_inspector)
        dl.addWidget(self._table, 1)
        splitter.addWidget(dir_card)

        # Right Pane: Contextual Channel Inspector Card
        insp_card = QFrame()
        insp_card.setObjectName("ChCard")
        insp_card.setMinimumWidth(350)
        insp_outer = QVBoxLayout(insp_card)
        insp_outer.setContentsMargins(0, 0, 0, 0)
        insp_outer.setSpacing(0)

        insp_scroll = QScrollArea()
        insp_scroll.setWidgetResizable(True)
        insp_scroll.setFrameShape(QFrame.Shape.NoFrame)
        insp_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        insp_host = QWidget()
        insp_host.setObjectName("ChScrollHost")
        il = QVBoxLayout(insp_host)
        il.setContentsMargins(14, 12, 14, 12)
        il.setSpacing(10)

        # Inspector Header: Name + Quick Edit
        insp_top = QHBoxLayout()
        insp_top.setSpacing(8)
        self._insp_name_lbl = QLabel("Select a channel")
        self._insp_name_lbl.setObjectName("SectionTitle")
        self._insp_name_lbl.setWordWrap(True)
        self._insp_name_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._edit_btn = QPushButton("Edit")
        self._edit_btn.setObjectName("SecondaryButton")
        self._edit_btn.setIcon(make_icon("rename", "#CBD5E1", 13))
        self._edit_btn.clicked.connect(self._edit_selected)
        insp_top.addWidget(self._insp_name_lbl, 1)
        insp_top.addWidget(self._edit_btn, 0, Qt.AlignmentFlag.AlignTop)
        il.addLayout(insp_top)

        # Status pills row
        badges_row = QHBoxLayout()
        badges_row.setSpacing(6)
        self._insp_auth_badge = OverrideBadge("No Selection", "inherited")
        self._insp_prof_badge = OverrideBadge("—", "inherited")
        self._insp_prof_badge.setVisible(False)
        self._insp_enabled_badge = OverrideBadge("—", "inherited")
        self._insp_enabled_badge.setVisible(False)
        badges_row.addWidget(self._insp_auth_badge)
        badges_row.addWidget(self._insp_prof_badge)
        badges_row.addWidget(self._insp_enabled_badge)
        badges_row.addStretch(1)
        il.addLayout(badges_row)

        # 2x2 Metric Stat Grid (prevents horizontal clipping on narrower panes)
        stats_grid = QGridLayout()
        stats_grid.setContentsMargins(0, 0, 0, 0)
        stats_grid.setSpacing(6)
        self._pill_sched = StatPill("Scheduled", 0, "info")
        self._pill_pend = StatPill("Pending", 0, "warning")
        self._pill_comp = StatPill("Completed", 0, "success")
        self._pill_fail = StatPill("Failed", 0, "error")
        stats_grid.addWidget(self._pill_sched, 0, 0)
        stats_grid.addWidget(self._pill_pend, 0, 1)
        stats_grid.addWidget(self._pill_comp, 1, 0)
        stats_grid.addWidget(self._pill_fail, 1, 1)
        il.addLayout(stats_grid)

        # Snapshot Metadata Card
        meta_group = QFrame()
        meta_group.setObjectName("SubtleGroup")
        mgl = QVBoxLayout(meta_group)
        mgl.setContentsMargins(12, 10, 12, 10)
        mgl.setSpacing(4)
        self._insp_meta_lbl = QLabel(
            "Select a channel from the table to inspect browser profile status, watch folders, and concurrency."
        )
        self._insp_meta_lbl.setWordWrap(True)
        self._insp_meta_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._insp_meta_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._insp_meta_lbl.setStyleSheet("font-size: 12px; color: #CBD5E1; line-height: 1.4;")
        mgl.addWidget(self._insp_meta_lbl)
        il.addWidget(meta_group)

        # Browser & Authentication Group
        auth_lbl = QLabel("Browser & Authentication")
        auth_lbl.setObjectName("FieldLabel")
        il.addWidget(auth_lbl)

        self._open_browser_btn = QPushButton("Open Browser (Login)")
        self._open_browser_btn.setObjectName("AccentButton")
        self._open_browser_btn.setIcon(make_icon("play", "#A5AAFF", 13))
        self._open_browser_btn.clicked.connect(self._open_browser_for_login)
        il.addWidget(self._open_browser_btn)

        auth_grid = QGridLayout()
        auth_grid.setContentsMargins(0, 0, 0, 0)
        auth_grid.setSpacing(6)
        self._verify_id_btn = QPushButton("Verify Identity")
        self._verify_id_btn.setObjectName("SecondaryButton")
        self._verify_id_btn.setIcon(make_icon("check_all", "#CBD5E1", 13))
        self._verify_id_btn.clicked.connect(self._verify_channel_identity)

        self._refresh_status_btn = QPushButton("Refresh Status")
        self._refresh_status_btn.setObjectName("SecondaryButton")
        self._refresh_status_btn.setIcon(make_icon("refresh", "#CBD5E1", 13))
        self._refresh_status_btn.clicked.connect(self._refresh_selected_status)

        self._open_dir_btn = QPushButton("Profile Folder")
        self._open_dir_btn.setObjectName("SecondaryButton")
        self._open_dir_btn.setIcon(make_icon("folder", "#CBD5E1", 13))
        self._open_dir_btn.clicked.connect(self._open_selected_dir)

        self._toggle_btn = QPushButton("Disable")
        self._toggle_btn.setObjectName("SecondaryButton")
        self._toggle_btn.clicked.connect(self._toggle_selected)

        auth_grid.addWidget(self._verify_id_btn, 0, 0)
        auth_grid.addWidget(self._refresh_status_btn, 0, 1)
        auth_grid.addWidget(self._open_dir_btn, 1, 0)
        auth_grid.addWidget(self._toggle_btn, 1, 1)
        il.addLayout(auth_grid)

        # Channel Configuration Group
        cfg_lbl = QLabel("Channel Configuration")
        cfg_lbl.setObjectName("FieldLabel")
        il.addWidget(cfg_lbl)

        self._upload_settings_btn = QPushButton("Upload Settings")
        self._upload_settings_btn.setObjectName("SecondaryButton")
        self._upload_settings_btn.setIcon(make_icon("queue", "#CBD5E1", 13))
        self._upload_settings_btn.clicked.connect(self._edit_upload_settings)

        self._profile_btn = QPushButton("Writing Profile")
        self._profile_btn.setObjectName("SecondaryButton")
        self._profile_btn.setIcon(make_icon("rename", "#CBD5E1", 13))
        self._profile_btn.clicked.connect(self._edit_writing_profile)

        self._sched_profile_btn = QPushButton("Scheduling Profile")
        self._sched_profile_btn.setObjectName("SecondaryButton")
        self._sched_profile_btn.setIcon(make_icon("calendar", "#CBD5E1", 13))
        self._sched_profile_btn.clicked.connect(self._edit_schedule_profile)

        for btn in (self._upload_settings_btn, self._profile_btn, self._sched_profile_btn):
            il.addWidget(btn)

        il.addWidget(make_divider())

        # Danger Zone
        danger_row = QHBoxLayout()
        danger_row.setSpacing(8)
        self._clear_profile_btn = QPushButton("Clear Profile")
        self._clear_profile_btn.setObjectName("DangerButton")
        self._clear_profile_btn.setIcon(make_icon("reset", "#F16D75", 13))
        self._clear_profile_btn.clicked.connect(self._clear_selected_profile)

        self._delete_btn = QPushButton("Delete")
        self._delete_btn.setObjectName("DangerButton")
        self._delete_btn.setIcon(make_icon("trash", "#F16D75", 13))
        self._delete_btn.clicked.connect(self._delete_selected)

        danger_row.addWidget(self._clear_profile_btn, 1)
        danger_row.addWidget(self._delete_btn, 1)
        il.addLayout(danger_row)

        il.addStretch(1)
        insp_scroll.setWidget(insp_host)
        insp_outer.addWidget(insp_scroll, 1)
        splitter.addWidget(insp_card)

        splitter.setSizes([780, 380])
        body.addWidget(splitter, 1)
        root.addLayout(body, 1)

        self._action_buttons = (
            self._edit_btn,
            self._profile_btn,
            self._sched_profile_btn,
            self._upload_settings_btn,
            self._open_browser_btn,
            self._verify_id_btn,
            self._toggle_btn,
            self._open_dir_btn,
            self._refresh_status_btn,
            self._clear_profile_btn,
            self._delete_btn,
        )
        self._set_actions_enabled(False)

    @staticmethod
    def _wrap_badge(text: str, status_key: str) -> QWidget:
        host = QWidget()
        lay = QHBoxLayout(host)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(StatusBadge(text, status_key))
        return host

    def _set_actions_enabled(self, enabled: bool) -> None:
        for btn in self._action_buttons:
            btn.setEnabled(enabled)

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
            "LIST_CHANNELS",
            {},
            on_success=self._render_channels,
            on_error=lambda err: self._notify(f"Failed loading channels: {err}", True),
        )

    def _on_overview(self, res: dict[str, Any]) -> None:
        self._overview_by_id = {
            str(row["channel_id"]): row for row in (res.get("channels") or [])
        }
        if self._channels:
            self._apply_filter_and_render(preserve_selection=True)

    def _on_profiles_v4(self, res: dict[str, Any]) -> None:
        self._profiles_v4 = {
            str(p["channel_id"]): p for p in (res.get("profiles") or [])
        }
        if self._channels:
            self._apply_filter_and_render(preserve_selection=True)

    def _render_channels(self, result: dict[str, Any]) -> None:
        self._channels = list(result.get("channels") or [])
        self._apply_filter_and_render(preserve_selection=True)

    def _reset_filters(self) -> None:
        self._search_edit.blockSignals(True)
        self._search_edit.clear()
        self._search_edit.blockSignals(False)
        self._status_filter.blockSignals(True)
        self._status_filter.setCurrentIndex(0)
        self._status_filter.blockSignals(False)
        self._apply_filter_and_render(preserve_selection=True)

    def _channel_statuses(self, ch: dict[str, Any]) -> tuple[str, str]:
        cid = str(ch["id"])
        pv4 = self._profiles_v4.get(cid, {})
        ov = self._overview_by_id.get(cid, {})
        auth_st = str(ov.get("auth_status") or pv4.get("auth_status") or "not_configured")
        prof_st = str(ov.get("profile_status") or ch.get("profile_status") or "not_configured")
        return auth_st, prof_st

    def _apply_filter_and_render(self, *, preserve_selection: bool = False) -> None:
        cur = self._raw_selected_channel() if preserve_selection else None
        target_id = str(cur["id"]) if cur else self._selected_channel_id

        query = self._search_edit.text().strip().lower()
        mode = self._status_filter.currentData() or "all"
        self._clear_filters_btn.setVisible(bool(query) or mode != "all")

        total = len(self._channels)
        self._count_badge.setText(tr(f"{total} {'channel' if total == 1 else 'channels'}"))

        auth_cnt = 0
        avail_cnt = 0
        setup_cnt = 0
        filtered: list[dict[str, Any]] = []

        for ch in self._channels:
            cid = str(ch["id"])
            pv4 = self._profiles_v4.get(cid, {})
            ov = self._overview_by_id.get(cid, {})
            auth_st, prof_st = self._channel_statuses(ch)
            is_enabled = bool(ch.get("is_enabled", True))

            if auth_st == "authenticated":
                auth_cnt += 1
            if prof_st == "profile_available":
                avail_cnt += 1
            else:
                setup_cnt += 1

            ver_id = str(
                ov.get("verified_channel_id")
                or pv4.get("verified_channel_id")
                or pv4.get("verified_channel_name")
                or ""
            )
            grp = str(ch.get("account_group") or "")
            if query:
                hay = f"{ch.get('name', '')} {ver_id} {grp}".lower()
                if query not in hay:
                    continue

            if mode == "authenticated" and auth_st != "authenticated":
                continue
            elif mode == "available" and prof_st != "profile_available":
                continue
            elif mode == "setup" and prof_st == "profile_available":
                continue
            elif mode == "disabled" and is_enabled:
                continue

            filtered.append(ch)

        self._sum_auth_badge.set_state(
            f"{auth_cnt} Authenticated", "ready" if auth_cnt else "inherited"
        )
        self._sum_avail_badge.set_state(
            f"{avail_cnt} Available", "custom" if avail_cnt else "inherited"
        )
        self._sum_setup_badge.set_state(
            f"{setup_cnt} Needs Setup", "warning" if setup_cnt else "inherited"
        )

        self._filtered_channels = filtered
        self._table_count_badge.setText(str(len(filtered)))

        self._table.blockSignals(True)
        self._table.setRowCount(0)
        self._table.setRowCount(len(filtered))
        restore_row = 0 if filtered else -1

        for r, ch in enumerate(filtered):
            cid = str(ch["id"])
            if target_id and cid == target_id:
                restore_row = r
            pv4 = self._profiles_v4.get(cid, {})
            ov = self._overview_by_id.get(cid, {})
            auth_st, prof_st = self._channel_statuses(ch)
            enabled = bool(ch.get("is_enabled", True))

            self._table.setItem(r, 0, QTableWidgetItem(str(ch.get("name", ""))))
            ver_id = (
                ov.get("verified_channel_id")
                or pv4.get("verified_channel_id")
                or pv4.get("verified_channel_name")
                or "Unverified"
            )
            self._table.setItem(r, 1, QTableWidgetItem(str(ver_id)))
            grp = str(ch.get("account_group") or "").strip() or "Isolated"
            self._table.setItem(r, 2, QTableWidgetItem(grp))

            self._table.setCellWidget(
                r, 3, self._wrap_badge(auth_st.replace("_", " ").title(), auth_st)
            )
            prof_lbl = (
                "Available"
                if prof_st == "profile_available"
                else prof_st.replace("_", " ").title()
            )
            self._table.setCellWidget(r, 4, self._wrap_badge(prof_lbl, prof_st))
            self._table.setCellWidget(
                r,
                5,
                self._wrap_badge("Enabled" if enabled else "Disabled", "ready" if enabled else "not_configured"),
            )

            self._table.setItem(r, 6, QTableWidgetItem(str(ov.get("scheduled_tasks", 0))))
            self._table.setItem(r, 7, QTableWidgetItem(str(ov.get("pending_uploads", 0))))
            self._table.setItem(r, 8, QTableWidgetItem(str(ov.get("completed_uploads", 0))))
            self._table.setItem(r, 9, QTableWidgetItem(str(ov.get("failed_uploads", 0))))
            self._table.setItem(r, 10, QTableWidgetItem(str(ov.get("requires_attention", 0))))
            last_up = str(ov.get("last_successful_upload_at") or "Never")[:19]
            self._table.setItem(r, 11, QTableWidgetItem(last_up))
            self._table.setItem(r, 12, QTableWidgetItem(str(ov.get("upload_concurrency", 1))))
            wf_paths = ov.get("watch_folder_paths") or []
            self._table.setItem(
                r,
                13,
                QTableWidgetItem(f"{len(wf_paths)}: {', '.join(wf_paths)}" if wf_paths else "None"),
            )
            self._table.setItem(r, 14, QTableWidgetItem(ch.get("profile_dir") or ""))

        if restore_row >= 0:
            self._table.selectRow(restore_row)
        self._table.blockSignals(False)
        self._update_inspector()

    def _raw_selected_channel(self) -> dict[str, Any] | None:
        row = self._table.currentRow()
        if 0 <= row < len(self._filtered_channels):
            return self._filtered_channels[row]
        return None

    def _update_inspector(self) -> None:
        ch = self._raw_selected_channel()
        if ch is None:
            self._selected_channel_id = None
            self._set_actions_enabled(False)
            self._insp_name_lbl.setText(tr("Select a channel"))
            self._insp_auth_badge.set_state("No Selection", "inherited")
            self._insp_prof_badge.setVisible(False)
            self._insp_enabled_badge.setVisible(False)
            self._pill_sched.set_value(0, "muted")
            self._pill_pend.set_value(0, "muted")
            self._pill_comp.set_value(0, "muted")
            self._pill_fail.set_value(0, "muted")
            self._insp_meta_lbl.setText(
                "Select a channel from the table to inspect browser profile status, watch folders, and concurrency."
            )
            return

        cid = str(ch["id"])
        self._selected_channel_id = cid
        self._set_actions_enabled(True)

        pv4 = self._profiles_v4.get(cid, {})
        ov = self._overview_by_id.get(cid, {})
        auth_st, prof_st = self._channel_statuses(ch)
        enabled = bool(ch.get("is_enabled", True))

        self._insp_name_lbl.setText(str(ch.get("name", "")))
        auth_tone = (
            "ready"
            if auth_st == "authenticated"
            else ("warning" if "unknown" in auth_st or "pending" in auth_st else "inherited")
        )
        self._insp_auth_badge.set_state(auth_st.replace("_", " ").title(), auth_tone)

        prof_lbl = (
            "Available"
            if prof_st == "profile_available"
            else prof_st.replace("_", " ").title()
        )
        self._insp_prof_badge.set_state(
            prof_lbl, "ready" if prof_st == "profile_available" else "warning"
        )
        self._insp_prof_badge.setVisible(True)

        self._insp_enabled_badge.set_state(
            "Enabled" if enabled else "Disabled", "custom" if enabled else "disabled"
        )
        self._insp_enabled_badge.setVisible(True)
        self._toggle_btn.setText(tr("Disable Channel" if enabled else "Enable Channel"))

        sched_n = int(ov.get("scheduled_tasks", 0) or 0)
        pend_n = int(ov.get("pending_uploads", 0) or 0)
        comp_n = int(ov.get("completed_uploads", 0) or 0)
        fail_n = int(ov.get("failed_uploads", 0) or 0)
        self._pill_sched.set_value(sched_n, "info" if sched_n else "muted")
        self._pill_pend.set_value(pend_n, "warning" if pend_n else "muted")
        self._pill_comp.set_value(comp_n, "success" if comp_n else "muted")
        self._pill_fail.set_value(fail_n, "error" if fail_n else "muted")

        ver_id = (
            ov.get("verified_channel_id")
            or pv4.get("verified_channel_id")
            or pv4.get("verified_channel_name")
            or "Unverified"
        )
        grp = str(ch.get("account_group") or "").strip() or "Isolated"
        wf_paths = ov.get("watch_folder_paths") or []
        wf_text = ", ".join(wf_paths) if wf_paths else "None"
        last_up = str(ov.get("last_successful_upload_at") or "Never").replace("T", " ")[:19]
        raw_pdir = str(ch.get("profile_dir") or "Not configured")
        wrap_pdir = raw_pdir.replace("\\", "\\\u200b").replace("/", "/\u200b")
        self._insp_meta_lbl.setToolTip(raw_pdir)
        self._insp_meta_lbl.setText(
            tr(
                f"Verified ID: {ver_id}\n"
                f"Account Group: {grp}  ·  Concurrency: {ov.get('upload_concurrency', 1)}\n"
                f"Last Upload: {last_up}\n"
                f"Watch Folders: {wf_text}\n"
                f"Profile Dir: {wrap_pdir}"
            )
        )

    def _selected_channel(self) -> dict[str, Any] | None:
        ch = self._raw_selected_channel()
        if ch is not None:
            return ch
        self._notify("Select a channel first.", True)
        return None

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
        dlg = ChannelDialog(
            channel=ch,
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

    def _edit_writing_profile(self) -> None:
        ch = self._selected_channel()
        if not ch:
            return

        def _load_bundle() -> None:
            self._core.call_async(
                "GET_CHANNEL_WRITING_PROFILE",
                {"channel_id": ch["id"]},
                on_success=lambda prof: self._core.call_async(
                    "LIST_DESCRIPTION_TEMPLATES",
                    {},
                    on_success=lambda tres: self._core.call_async(
                        "LIST_AI_PROVIDERS",
                        {},
                        on_success=lambda pres: self._core.call_async(
                            "LIST_PROMPT_PRESETS",
                            {"channel_id": ch["id"]},
                            on_success=lambda prres: self._open_profile_dialog(
                                ch,
                                prof,
                                tres.get("templates") or [],
                                pres.get("providers") or [],
                                prres.get("presets") or [],
                            ),
                        ),
                    ),
                ),
                on_error=lambda err: self._notify(f"Load writing profile failed: {err}", True),
            )

        _load_bundle()

    def _open_profile_dialog(
        self,
        ch: dict[str, Any],
        profile: dict[str, Any],
        templates: list[dict[str, Any]],
        providers: list[dict[str, Any]],
        presets: list[dict[str, Any]],
    ) -> None:
        dlg = WritingProfileDialog(ch, profile, templates, providers, presets, parent=self)
        if dlg.exec():
            self._core.call_async(
                "UPSERT_CHANNEL_WRITING_PROFILE",
                dlg.payload(),
                on_success=lambda _r: self._notify(
                    f"Saved writing profile for channel '{ch['name']}'."
                ),
                on_error=lambda err: self._notify(f"Save writing profile failed: {err}", True),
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
        dlg = ScheduleProfileDialog(ch, profile, parent=self)
        if dlg.exec():
            self._core.call_async(
                "UPSERT_CHANNEL_SCHEDULE_PROFILE",
                dlg.payload(),
                on_success=lambda _r: self._notify(
                    f"Saved scheduling profile for channel '{ch['name']}'."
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
        dlg = ChannelUploadSettingsDialog(ch, settings, parent=self, templates=templates)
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
        reply = QMessageBox.question(
            self,
            "Confirm Clear Browser Profile",
            f"Clear all local browser profile files for channel '{ch['name']}'?\n"
            "This removes local session files inside that profile directory.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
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
        reply = QMessageBox.question(
            self,
            "Delete Channel",
            f"Delete channel '{ch['name']}' and its associated tasks/schedules from SQLite?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        del_id = str(ch["id"])
        self._selected_channel_id = None
        self._core.call_async(
            "DELETE_CHANNEL",
            {"id": del_id},
            on_success=lambda _res: (self._notify("Channel deleted."), self.refresh()),
            on_error=lambda err: self._notify(f"Delete channel failed: {err}", True),
        )
