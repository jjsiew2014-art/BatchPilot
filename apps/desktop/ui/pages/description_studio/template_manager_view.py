"""Template Manager workspace — Premium Dark/Light 3-column Bento layout aligned with Batch Upload & Channel Management."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from services.core_client import CoreClient
from services.worker_manager import WorkerManager
from ui.components.channel_widgets import (
    ChannelKpiCard,
    DangerConfirmDialog,
    make_channel_avatar_icon,
)
from ui.components.quick_upload_widgets import (
    EmptyStateWidget,
    FlowLayout,
    OverrideBadge,
    make_divider,
    make_field_group,
    make_icon,
)
from ui.components.template_widgets import (
    CharQuotaBar,
    TemplateIconBadge,
    TemplateListCard,
    VersionTimelineCard,
)
from ui.i18n import tr
from ui.styles.theme_manager import is_light_theme
from ytbs_workers.description import (
    SUPPORTED_VARIABLES,
    TemplateContext,
    compute_clean_title,
)

_DEFAULT_NEW_TEMPLATE_BODY = (
    "{{ title }}\n\n"
    "{% if srt %}\n"
    "{{ srt }}\n"
    "{% endif %}\n\n"
    "{% if channel_name %}\n"
    "Subscribe to {{ channel_name }} for more music.\n"
    "{% endif %}\n"
    "#Music #MV"
)

_VARIABLE_TOOLTIPS: dict[str, str] = {
    "title": "Full original video title before stripping prefix/suffix.",
    "clean_title": "Title with configured fixed prefix and suffix removed.",
    "fixed_prefix_01": "First part of fixed prefix (e.g. artist name).",
    "fixed_prefix_02": "Second part of fixed prefix (e.g. separator ' - ').",
    "fixed_suffix": "Fixed trailing suffix (e.g. ' [Original Music Video]').",
    "srt": "Matched subtitle / lyrics text extracted from .srt file.",
    "filename": "Original video filename including extension.",
    "channel_name": "Target YouTube channel display name.",
    "upload_date": "Formatted upload date (YYYY-MM-DD).",
    "year": "Current 4-digit year.",
}


class TemplateManagerView(QWidget):
    def __init__(
        self,
        core: CoreClient,
        workers: WorkerManager,
        notify_fn,
        on_count_changed: Callable[[int], None] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._core = core
        self._workers = workers
        self._notify = notify_fn
        self._on_count_changed = on_count_changed
        self._templates: list[dict[str, Any]] = []
        self._filtered_templates: list[dict[str, Any]] = []
        self._channels: list[dict[str, Any]] = []
        self._channel_names: dict[str, str] = {}
        self._channel_avatars: dict[str, str] = {}
        self._versions_data: list[dict[str, Any]] = []
        self._list_cards: dict[str, TemplateListCard] = {}
        self._version_cards: list[tuple[int, VersionTimelineCard]] = []
        self._current_id: str | None = None
        self._last_selected_id: str | None = None
        self._in_new_mode: bool = False
        self._loading_form: bool = False
        self._saved_snapshot: dict[str, Any] = {}
        self._loaded_version_number: int | None = None
        self._sample_include_srt: bool = True
        self._active_inspector_tab: int = 0
        self._active_kpi_key: str = "__all__"

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 14)
        root.setSpacing(12)

        # ------------------------------------------------------------------
        # 1. Top 4 Compact KPI Summary Cards (aligned with Channel Management)
        # ------------------------------------------------------------------
        kpi_row = QHBoxLayout()
        kpi_row.setContentsMargins(0, 0, 0, 0)
        kpi_row.setSpacing(12)

        self._kpi_total = ChannelKpiCard(
            "__all__",
            "nav_template",
            "Total Templates",
            "0",
            tone="primary",
            tooltip="Show all templates",
        )
        self._kpi_global = ChannelKpiCard(
            "__global__",
            "globe",
            "Global",
            "0",
            tone="info",
            tooltip="Filter global templates available to all channels",
        )
        self._kpi_channel = ChannelKpiCard(
            "__channel__",
            "nav_channels",
            "Channel-Scoped",
            "0",
            tone="connected",
            tooltip="Filter templates bound to a specific channel",
        )
        self._kpi_default = ChannelKpiCard(
            "__default__",
            "sparkles",
            "Default",
            "0",
            tone="warning",
            tooltip="Jump to the default template",
        )
        self._kpi_cards = (self._kpi_total, self._kpi_global, self._kpi_channel, self._kpi_default)
        for card in self._kpi_cards:
            card.clicked.connect(self._on_kpi_clicked)
            kpi_row.addWidget(card, 1)
        root.addLayout(kpi_row)

        # ------------------------------------------------------------------
        # 2. Main 3-Column Bento Workspace (12px gap, 14px rounded cards)
        # ------------------------------------------------------------------
        cols = QHBoxLayout()
        cols.setContentsMargins(0, 0, 0, 0)
        cols.setSpacing(12)

        # --- Left Column (~24%): Template Library ---
        left_card = QFrame()
        left_card.setObjectName("DescCard")
        left_card.setMinimumWidth(262)
        ll = QVBoxLayout(left_card)
        ll.setContentsMargins(14, 14, 14, 12)
        ll.setSpacing(10)

        lib_hdr = QHBoxLayout()
        lib_hdr.setSpacing(8)
        lib_title = QLabel(tr("Templates"))
        lib_title.setObjectName("SectionTitle")
        self._lib_count_lbl = QLabel("0")
        self._lib_count_lbl.setObjectName("ChipBadge")
        lib_hdr.addWidget(lib_title)
        lib_hdr.addWidget(self._lib_count_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        lib_hdr.addStretch(1)
        ll.addLayout(lib_hdr)

        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText(tr("Filter templates..."))
        self._search_edit.setClearButtonEnabled(True)
        self._search_action = self._search_edit.addAction(
            make_icon("search", "#64748B" if is_light_theme() else "#8B95A5", 13),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self._search_edit.textChanged.connect(self._on_filter_changed)
        ll.addWidget(self._search_edit)

        self._scope_filter = QComboBox()
        self._scope_filter.setIconSize(QSize(18, 18))
        self._scope_filter.addItem(tr("All Scopes"), "__all__")
        self._scope_filter.addItem(tr("Global Only"), "__global__")
        self._scope_filter.addItem(tr("Channel-Scoped Only"), "__channel__")
        self._scope_filter.currentIndexChanged.connect(self._on_filter_changed)
        ll.addWidget(self._scope_filter)

        self._list_stack = QStackedWidget()
        self._list = QListWidget()
        self._list.setObjectName("TemplateList")
        self._list.setWordWrap(True)
        self._list.setSpacing(6)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.currentRowChanged.connect(self._on_list_row_changed)
        self._list_stack.addWidget(self._list)

        self._list_empty = EmptyStateWidget(
            "nav_template",
            "No templates match your filter",
            "Try clearing search or scope filters, or create a new template.",
            action_text="Clear Filters",
            on_action=self._clear_filters,
        )
        self._list_stack.addWidget(self._list_empty)
        ll.addWidget(self._list_stack, 1)

        ll.addWidget(make_divider())

        lib_actions = QHBoxLayout()
        lib_actions.setSpacing(8)
        self._dup_btn = QPushButton(tr("Duplicate Template"))
        self._dup_btn.setObjectName("SecondaryButton")
        self._dup_btn.setFixedHeight(32)
        self._dup_btn.clicked.connect(self._duplicate_current)

        self._del_btn = QPushButton(tr("Delete"))
        self._del_btn.setObjectName("DangerButton")
        self._del_btn.setFixedHeight(32)
        self._del_btn.clicked.connect(self._delete_current)

        lib_actions.addWidget(self._dup_btn, 1)
        lib_actions.addWidget(self._del_btn, 1)
        ll.addLayout(lib_actions)
        cols.addWidget(left_card, 25)

        # --- Center Column (~46%): Template Editor ---
        mid_card = QFrame()
        mid_card.setObjectName("DescCard")
        mid_card.setMinimumWidth(440)
        mid_outer = QVBoxLayout(mid_card)
        mid_outer.setContentsMargins(0, 0, 0, 0)
        mid_outer.setSpacing(0)

        mid_scroll = QScrollArea()
        mid_scroll.setWidgetResizable(True)
        mid_scroll.setFrameShape(QFrame.Shape.NoFrame)
        mid_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        mid_host = QWidget()
        mid_host.setObjectName("DescScrollHost")
        ml = QVBoxLayout(mid_host)
        ml.setContentsMargins(18, 14, 18, 12)
        ml.setSpacing(12)

        # Editor Sub-Header
        ed_hdr = QHBoxLayout()
        ed_hdr.setSpacing(8)
        self._editor_cat_badge = TemplateIconBadge("General", size=30)
        self._editor_mode_lbl = QLabel(tr("Edit Template"))
        self._editor_mode_lbl.setObjectName("SectionTitle")
        self._version_badge = QLabel("v1")
        self._version_badge.setObjectName("ChipBadge")
        self._default_badge = OverrideBadge("Default", "warning")
        self._default_badge.setVisible(False)
        self._dirty_badge = OverrideBadge("Unsaved", "custom")
        self._dirty_badge.setVisible(False)
        self._status_badge = OverrideBadge("Valid Jinja2", "ready")

        ed_hdr.addWidget(self._editor_cat_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        ed_hdr.addWidget(self._editor_mode_lbl)
        ed_hdr.addWidget(self._version_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        ed_hdr.addWidget(self._default_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        ed_hdr.addWidget(self._dirty_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        ed_hdr.addStretch(1)
        ed_hdr.addWidget(self._status_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        ml.addLayout(ed_hdr)

        # Compact Metadata Card
        meta_group = QFrame()
        meta_group.setObjectName("SubtleGroup")
        mgl = QVBoxLayout(meta_group)
        mgl.setContentsMargins(14, 12, 14, 11)
        mgl.setSpacing(9)

        self._name = QLineEdit()
        self._name.setPlaceholderText(tr("e.g. Classic MV Bilingual Standard"))
        self._name.textChanged.connect(self._on_form_field_changed)

        self._category = QComboBox()
        self._category.setObjectName("TplCategoryCombo")
        self._category.setEditable(True)
        self._category.addItems(["Music", "Classic MV", "Lyrics", "Retro", "Podcast", "General"])
        self._category.currentTextChanged.connect(self._on_category_changed)

        row1 = QHBoxLayout()
        row1.setSpacing(10)
        row1.addWidget(make_field_group("Template Name *", self._name), 3)
        row1.addWidget(make_field_group("Category", self._category), 2)
        mgl.addLayout(row1)

        self._channel = QComboBox()
        self._channel.setMinimumWidth(0)
        self._channel.setIconSize(QSize(18, 18))
        self._channel.addItem(tr("Global (All Channels)"), None)
        self._channel.currentIndexChanged.connect(self._on_form_field_changed)

        self._desc = QLineEdit()
        self._desc.setPlaceholderText(tr("Optional note describing when to use this template"))
        self._desc.textChanged.connect(self._on_form_field_changed)

        row2 = QHBoxLayout()
        row2.setSpacing(10)
        row2.addWidget(make_field_group("Channel Scope", self._channel), 2)
        row2.addWidget(make_field_group("Notes", self._desc), 3)
        mgl.addLayout(row2)

        self._is_default = QCheckBox(tr("Set as default template"))
        self._is_default.toggled.connect(self._on_default_toggled)
        mgl.addWidget(self._is_default)
        ml.addWidget(meta_group)

        # Variable insertion pill bar (balanced 2-row FlowLayout + hover tooltips)
        var_box = QFrame()
        var_box.setObjectName("SubtleGroup")
        vl = QVBoxLayout(var_box)
        vl.setContentsMargins(12, 9, 12, 9)
        vl.setSpacing(7)

        var_hdr = QHBoxLayout()
        var_hdr.setSpacing(6)
        var_lbl = QLabel(tr("Insert Variable"))
        var_lbl.setObjectName("FieldLabel")
        var_hint = QLabel(tr("Click a chip to insert at cursor"))
        var_hint.setObjectName("MetaText")
        var_hdr.addWidget(var_lbl)
        var_hdr.addStretch(1)
        var_hdr.addWidget(var_hint)
        vl.addLayout(var_hdr)

        chips_host = QWidget()
        chips_host.setObjectName("TransparentHost")
        chips_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        chips_flow = FlowLayout(chips_host, margin=0, h_spacing=5, v_spacing=5)
        self._var_buttons: dict[str, QPushButton] = {}
        for var_name in SUPPORTED_VARIABLES:
            vbtn = QPushButton(f"{{{{ {var_name} }}}}")
            vbtn.setObjectName("VarChipBtn")
            vbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            tip = _VARIABLE_TOOLTIPS.get(var_name, "")
            if tip:
                vbtn.setToolTip(tr(tip))
            vbtn.clicked.connect(
                lambda _checked=False, vn=var_name: self._insert_variable(vn)
            )
            self._var_buttons[var_name] = vbtn
            chips_flow.addWidget(vbtn)
        vl.addWidget(chips_host)
        ml.addWidget(var_box)

        # Code Editor section
        body_hdr = QHBoxLayout()
        body_hdr.setSpacing(6)
        body_lbl = QLabel(tr("Template Body (Jinja2)"))
        body_lbl.setObjectName("FieldLabel")
        self._editor_stats_lbl = QLabel("0 chars · 1 line")
        self._editor_stats_lbl.setObjectName("MetaText")
        body_hdr.addWidget(body_lbl)
        body_hdr.addStretch(1)
        body_hdr.addWidget(self._editor_stats_lbl)
        ml.addLayout(body_hdr)

        self._editor = QPlainTextEdit()
        self._editor.setObjectName("TemplateCodeEditor")
        self._editor.setMinimumHeight(150)
        self._editor.setPlaceholderText(
            tr("Write your Jinja2 description template using {{ title }}, {{ clean_title }}, {{ srt }}, etc...")
        )
        self._editor.textChanged.connect(self._on_editor_text_changed)
        ml.addWidget(self._editor, 1)

        mid_scroll.setWidget(mid_host)
        mid_outer.addWidget(mid_scroll, 1)

        # Dedicated Validation Strip (separated from footer CTAs)
        self._validation_strip = QFrame()
        self._validation_strip.setObjectName("DescValidationStrip")
        self._validation_strip.setProperty("tone", "ready")
        vs_lay = QHBoxLayout(self._validation_strip)
        vs_lay.setContentsMargins(16, 7, 16, 7)
        vs_lay.setSpacing(8)
        self._validation_ic = QLabel()
        self._validation_ic.setFixedSize(14, 14)
        self._validation_ic.setStyleSheet("background: transparent; border: none;")
        self._validation_label = QLabel("")
        self._validation_label.setObjectName("DescValidationText")
        self._validation_label.setWordWrap(True)
        vs_lay.addWidget(self._validation_ic, 0, Qt.AlignmentFlag.AlignVCenter)
        vs_lay.addWidget(self._validation_label, 1, Qt.AlignmentFlag.AlignVCenter)
        mid_outer.addWidget(self._validation_strip)

        # Pinned Footer Action Bar (always visible)
        mid_outer.addWidget(make_divider())
        footer_host = QWidget()
        footer = QHBoxLayout(footer_host)
        footer.setContentsMargins(16, 10, 16, 12)
        footer.setSpacing(8)

        self._cancel_new_btn = QPushButton(tr("Cancel"))
        self._cancel_new_btn.setObjectName("GhostButton")
        self._cancel_new_btn.setFixedHeight(34)
        self._cancel_new_btn.clicked.connect(self._cancel_new_template)
        self._cancel_new_btn.setVisible(False)
        footer.addWidget(self._cancel_new_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self._revert_btn = QPushButton(tr("Revert"))
        self._revert_btn.setObjectName("GhostButton")
        self._revert_btn.setFixedHeight(34)
        self._revert_btn.setToolTip(tr("Discard unsaved edits and restore the last saved template."))
        self._revert_btn.clicked.connect(self._revert_changes)
        self._revert_btn.setEnabled(False)
        footer.addWidget(self._revert_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        footer.addStretch(1)

        self._save_as_new_btn = QPushButton(tr("Save as New…"))
        self._save_as_new_btn.setObjectName("SecondaryButton")
        self._save_as_new_btn.setFixedHeight(34)
        self._save_as_new_btn.setToolTip(
            tr("Create a brand-new template from the current editor without overwriting this one.")
        )
        self._save_as_new_btn.clicked.connect(self._save_as_new)
        footer.addWidget(self._save_as_new_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self._save_btn = QPushButton(tr("Save Changes"))
        self._save_btn.setObjectName("PrimaryButton")
        self._save_btn.setFixedHeight(34)
        self._save_btn.setIcon(make_icon("save", "#FFFFFF", 14))
        self._save_btn.clicked.connect(self._save_current)
        footer.addWidget(self._save_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        mid_outer.addWidget(footer_host)
        cols.addWidget(mid_card, 46)

        # --- Right Column (~29%): Tabbed Inspector (Live Preview | Version History) ---
        right_card = QFrame()
        right_card.setObjectName("DescCard")
        right_card.setMinimumWidth(300)
        rl = QVBoxLayout(right_card)
        rl.setContentsMargins(14, 14, 14, 14)
        rl.setSpacing(12)

        # Segmented Pill Tabs (matching Channel Management & Quick Upload)
        tab_bar = QHBoxLayout()
        tab_bar.setContentsMargins(0, 0, 0, 0)
        tab_bar.setSpacing(8)
        self._tab_preview_btn = QPushButton(tr("Live Preview"))
        self._tab_preview_btn.setObjectName("InspectorTabBtn")
        self._tab_preview_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tab_preview_btn.clicked.connect(lambda: self._set_inspector_tab(0))

        self._tab_history_btn = QPushButton(tr("Version History"))
        self._tab_history_btn.setObjectName("InspectorTabBtn")
        self._tab_history_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tab_history_btn.clicked.connect(lambda: self._set_inspector_tab(1))

        tab_bar.addWidget(self._tab_preview_btn, 1)
        tab_bar.addWidget(self._tab_history_btn, 1)
        rl.addLayout(tab_bar)

        self._inspector_stack = QStackedWidget()

        # Tab 0: Live Preview
        pv_page = QWidget()
        pv_page.setObjectName("TransparentHost")
        pl = QVBoxLayout(pv_page)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(10)

        pv_ctrl = QHBoxLayout()
        pv_ctrl.setSpacing(6)
        self._srt_toggle_btn = QPushButton(tr("With SRT"))
        self._srt_toggle_btn.setObjectName("SecondaryButton")
        self._srt_toggle_btn.setCheckable(True)
        self._srt_toggle_btn.setChecked(True)
        self._srt_toggle_btn.setFixedHeight(28)
        self._srt_toggle_btn.setToolTip(tr("Toggle sample SRT content to verify {% if srt %} blocks"))
        self._srt_toggle_btn.toggled.connect(self._on_sample_srt_toggled)

        self._copy_preview_btn = QPushButton(tr("Copy"))
        self._copy_preview_btn.setObjectName("SecondaryButton")
        self._copy_preview_btn.setFixedHeight(28)
        self._copy_preview_btn.clicked.connect(self._copy_preview_text)

        pv_ctrl.addWidget(self._srt_toggle_btn)
        pv_ctrl.addStretch(1)
        pv_ctrl.addWidget(self._copy_preview_btn)
        pl.addLayout(pv_ctrl)

        pv_sub = QLabel(tr("Sample: 龙飘飘 - Midnight Starlight · SRT & Lyrics"))
        pv_sub.setObjectName("MetaText")
        pv_sub.setWordWrap(True)
        pl.addWidget(pv_sub)

        # YouTube 5,000-character quota progress bar
        quota_box = QFrame()
        quota_box.setObjectName("SubtleGroup")
        ql = QVBoxLayout(quota_box)
        ql.setContentsMargins(10, 8, 10, 8)
        ql.setSpacing(6)
        q_hdr = QHBoxLayout()
        q_lbl = QLabel(tr("YouTube Description Length"))
        q_lbl.setObjectName("MetaText")
        self._preview_chars_lbl = QLabel("0 / 5,000 chars")
        self._preview_chars_lbl.setObjectName("MetaText")
        q_hdr.addWidget(q_lbl)
        q_hdr.addStretch(1)
        q_hdr.addWidget(self._preview_chars_lbl)
        ql.addLayout(q_hdr)
        self._char_quota_bar = CharQuotaBar(5000)
        ql.addWidget(self._char_quota_bar)
        pl.addWidget(quota_box)

        self._preview = QPlainTextEdit()
        self._preview.setObjectName("TemplatePreviewBox")
        self._preview.setReadOnly(True)
        pl.addWidget(self._preview, 1)
        self._inspector_stack.addWidget(pv_page)

        # Tab 1: Version History
        vh_page = QWidget()
        vh_page.setObjectName("TransparentHost")
        hl = QVBoxLayout(vh_page)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(8)

        vh_hdr = QHBoxLayout()
        vh_hdr.setSpacing(8)
        vh_sub = QLabel(tr("Click any saved version to load it into the editor"))
        vh_sub.setObjectName("MetaText")
        vh_sub.setWordWrap(True)
        self._versions_count_badge = QLabel("0")
        self._versions_count_badge.setObjectName("ChipBadge")
        vh_hdr.addWidget(vh_sub, 1)
        vh_hdr.addWidget(self._versions_count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        hl.addLayout(vh_hdr)

        self._versions_list = QListWidget()
        self._versions_list.setObjectName("VersionList")
        self._versions_list.setSpacing(6)
        self._versions_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._versions_list.itemClicked.connect(self._on_version_clicked)
        hl.addWidget(self._versions_list, 1)
        self._inspector_stack.addWidget(vh_page)

        rl.addWidget(self._inspector_stack, 1)
        cols.addWidget(right_card, 29)

        root.addLayout(cols, 1)

        self._set_inspector_tab(0)
        self._sync_icons()
        self._saved_snapshot = self._current_form_state()
        self._update_action_buttons()

    # ------------------------------------------------------------------
    # Theme & Icon Synchronization
    # ------------------------------------------------------------------
    def _sync_icons(self) -> None:
        light = is_light_theme()
        fg = "#475569" if light else "#CBD5E1"
        muted = "#64748B" if light else "#8B95A5"
        self._search_action.setIcon(make_icon("search", muted, 13))
        self._dup_btn.setIcon(make_icon("copy", fg, 13))
        self._del_btn.setIcon(make_icon("trash", "#DC2626" if light else "#F16D75", 13))
        self._save_as_new_btn.setIcon(make_icon("copy", fg, 13))
        self._save_btn.setIcon(make_icon("save", "#FFFFFF", 14))
        self._copy_preview_btn.setIcon(make_icon("copy", fg, 12))
        self._srt_toggle_btn.setIcon(make_icon("subtitles", fg, 12))
        self._tab_preview_btn.setIcon(
            make_icon("play", "#FFFFFF" if self._active_inspector_tab == 0 else fg, 12)
        )
        self._tab_history_btn.setIcon(
            make_icon("clock", "#FFFFFF" if self._active_inspector_tab == 1 else fg, 12)
        )
        for card in self._kpi_cards:
            card.refresh_theme()
        for tcard in self._list_cards.values():
            tcard.refresh_theme()
        self._editor_cat_badge.update()
        self._char_quota_bar.update()
        self._sync_validation_strip_style(self._validation_strip.property("tone") or "ready")

    def refresh_theme(self) -> None:
        self._sync_icons()

    def _set_inspector_tab(self, idx: int) -> None:
        self._active_inspector_tab = 0 if idx == 0 else 1
        self._inspector_stack.setCurrentIndex(self._active_inspector_tab)
        for i, btn in ((0, self._tab_preview_btn), (1, self._tab_history_btn)):
            active = i == self._active_inspector_tab
            btn.setProperty("active", active)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        fg = "#475569" if is_light_theme() else "#CBD5E1"
        self._tab_preview_btn.setIcon(
            make_icon("play", "#FFFFFF" if self._active_inspector_tab == 0 else fg, 12)
        )
        self._tab_history_btn.setIcon(
            make_icon("clock", "#FFFFFF" if self._active_inspector_tab == 1 else fg, 12)
        )

    def _sync_validation_strip_style(self, tone: str) -> None:
        self._validation_strip.setProperty("tone", tone)
        self._validation_strip.style().unpolish(self._validation_strip)
        self._validation_strip.style().polish(self._validation_strip)
        light = is_light_theme()
        if tone == "error":
            ic_name, fg = "alert_circle_filled", "#DC2626" if light else "#F16D75"
        elif tone == "warning":
            ic_name, fg = "info", "#B45309" if light else "#F0AD55"
        else:
            ic_name, fg = "check_circle_filled", "#047857" if light else "#38C998"
        self._validation_ic.setPixmap(make_icon(ic_name, fg, 14).pixmap(14, 14))
        self._validation_label.setStyleSheet(
            f"background: transparent; border: none; font-size: 11px; color: {fg};"
        )

    # ------------------------------------------------------------------
    # Refresh & Data Loading
    # ------------------------------------------------------------------
    def refresh(self) -> None:
        self._core.call_async("LIST_CHANNELS", {}, on_success=self._set_channels)
        self._core.call_async(
            "LIST_BROWSER_PROFILES",
            {},
            on_success=self._set_browser_profiles,
            on_error=lambda _e: None,
        )
        self._core.call_async("LIST_DESCRIPTION_TEMPLATES", {}, on_success=self._set_templates)

    def refresh_with_guard(self) -> None:
        if not self._confirm_discard_if_dirty():
            return
        self.refresh()

    def _set_browser_profiles(self, res: dict[str, Any]) -> None:
        avatars: dict[str, str] = {}
        for p in (res.get("profiles") or []):
            cid = str(p.get("channel_id") or "")
            ap = str(p.get("avatar_cache_path") or "").strip()
            if cid and ap:
                avatars[cid] = ap
        self._channel_avatars = avatars
        if self._channels:
            self._populate_channel_combos()
        if self._templates:
            self._apply_list_filter(preserve_selection=True, reload_editor=False)

    def _set_channels(self, res: dict[str, Any]) -> None:
        self._channels = list(res.get("channels") or [])
        self._channel_names = {str(ch["id"]): str(ch["name"]) for ch in self._channels}
        self._populate_channel_combos()
        if self._templates:
            self._apply_list_filter(preserve_selection=True, reload_editor=False)

    def _populate_channel_combos(self) -> None:
        cur_data = self._channel.currentData()
        cur_scope = self._scope_filter.currentData()

        self._loading_form = True
        try:
            self._channel.blockSignals(True)
            self._channel.clear()
            self._channel.addItem(
                make_icon("globe", "#60A5FA" if not is_light_theme() else "#2563EB", 16),
                tr("Global (All Channels)"),
                None,
            )
            for ch in self._channels:
                cid = str(ch["id"])
                cname = str(ch["name"])
                ic = make_channel_avatar_icon(
                    cname,
                    seed=cid,
                    size=18,
                    avatar_path=self._channel_avatars.get(cid),
                )
                self._channel.addItem(ic, cname, ch["id"])
            if cur_data is not None:
                idx = self._channel.findData(cur_data)
                if idx >= 0:
                    self._channel.setCurrentIndex(idx)
            self._channel.blockSignals(False)

            self._scope_filter.blockSignals(True)
            self._scope_filter.clear()
            self._scope_filter.addItem(tr("All Scopes"), "__all__")
            self._scope_filter.addItem(
                make_icon("globe", "#60A5FA" if not is_light_theme() else "#2563EB", 15),
                tr("Global Only"),
                "__global__",
            )
            self._scope_filter.addItem(
                make_icon("nav_channels", "#38C998" if not is_light_theme() else "#059669", 15),
                tr("Channel-Scoped Only"),
                "__channel__",
            )
            for ch in self._channels:
                cid = str(ch["id"])
                cname = str(ch["name"])
                ic = make_channel_avatar_icon(
                    cname,
                    seed=cid,
                    size=18,
                    avatar_path=self._channel_avatars.get(cid),
                )
                self._scope_filter.addItem(ic, cname, cid)
            if cur_scope is not None:
                sidx = self._scope_filter.findData(cur_scope)
                if sidx >= 0:
                    self._scope_filter.setCurrentIndex(sidx)
            self._scope_filter.blockSignals(False)
        finally:
            self._loading_form = False

    def _set_templates(self, res: dict[str, Any]) -> None:
        self._templates = list(res.get("templates") or [])
        self._update_kpis()
        count = len(self._templates)
        self._lib_count_lbl.setText(str(count))
        if self._on_count_changed is not None:
            self._on_count_changed(count)
        self._apply_list_filter(preserve_selection=True, reload_editor=not self._in_new_mode)

    def _update_kpis(self) -> None:
        total = len(self._templates)
        global_cnt = sum(1 for t in self._templates if t.get("channel_id") is None)
        ch_cnt = total - global_cnt
        defaults = [t for t in self._templates if t.get("is_default")]
        self._kpi_total.set_value(total)
        self._kpi_global.set_value(global_cnt)
        self._kpi_channel.set_value(ch_cnt)
        self._kpi_default.set_value(len(defaults))
        if defaults:
            self._kpi_default.setToolTip(
                tr("Default") + ": " + ", ".join(str(t.get("name") or "") for t in defaults)
            )
        else:
            self._kpi_default.setToolTip(tr("No default template set"))
        self._sync_kpi_active_state()

    def _sync_kpi_active_state(self) -> None:
        scope_val = self._scope_filter.currentData() or "__all__"
        for card in self._kpi_cards:
            if card is self._kpi_default:
                card.set_active(False)
            else:
                card.set_active(card._filter_key == str(scope_val))

    def _on_kpi_clicked(self, key: str) -> None:
        if key == "__default__":
            def_tpl = next((t for t in self._templates if t.get("is_default")), None)
            if def_tpl is not None:
                # Ensure scope filter shows it
                if not any(str(t.get("id")) == str(def_tpl.get("id")) for t in self._filtered_templates):
                    self._clear_filters()
                row_idx = next(
                    (i for i, t in enumerate(self._filtered_templates) if str(t.get("id")) == str(def_tpl.get("id"))),
                    -1,
                )
                if row_idx >= 0:
                    self._list.setCurrentRow(row_idx)
            return
        idx = self._scope_filter.findData(key)
        if idx >= 0:
            self._scope_filter.setCurrentIndex(idx)

    def _clear_filters(self) -> None:
        self._search_edit.blockSignals(True)
        self._search_edit.clear()
        self._search_edit.blockSignals(False)
        self._scope_filter.blockSignals(True)
        self._scope_filter.setCurrentIndex(0)
        self._scope_filter.blockSignals(False)
        self._apply_list_filter(preserve_selection=True, reload_editor=False)

    # ------------------------------------------------------------------
    # Form State & Dirty Tracking
    # ------------------------------------------------------------------
    def _current_form_state(self) -> dict[str, Any]:
        return {
            "name": self._name.text().strip(),
            "category": self._category.currentText().strip() or "General",
            "description": self._desc.text().strip(),
            "content": self._editor.toPlainText(),
            "is_default": bool(self._is_default.isChecked()),
            "channel_id": self._channel.currentData(),
        }

    def _is_dirty(self) -> bool:
        if not self._saved_snapshot:
            return False
        return self._current_form_state() != self._saved_snapshot

    def _on_category_changed(self, text: str) -> None:
        self._editor_cat_badge.set_category(text or "General")
        self._on_form_field_changed()

    def _on_default_toggled(self, checked: bool) -> None:
        self._default_badge.setVisible(bool(checked))
        self._on_form_field_changed()

    def _on_form_field_changed(self, *_args: Any) -> None:
        if self._loading_form:
            return
        self._update_action_buttons()

    def _on_editor_text_changed(self) -> None:
        self._live_validate_and_preview()
        if not self._loading_form:
            self._loaded_version_number = None
            self._sync_version_card_loaded_state()
            self._update_action_buttons()

    def _update_action_buttons(self) -> None:
        dirty = self._is_dirty()
        self._dirty_badge.setVisible(dirty)

        if self._current_id is None:
            self._editor_mode_lbl.setText(tr("New Template"))
            self._version_badge.setText(tr("Draft"))
            self._cancel_new_btn.setVisible(True)
            self._revert_btn.setVisible(False)
            self._save_as_new_btn.setVisible(False)
            self._save_btn.setText(tr("Create Template"))
            self._save_btn.setEnabled(True)
            self._dup_btn.setEnabled(False)
            self._del_btn.setEnabled(False)
        else:
            self._editor_mode_lbl.setText(tr("Edit Template"))
            self._cancel_new_btn.setVisible(False)
            self._revert_btn.setVisible(True)
            self._revert_btn.setEnabled(dirty)
            self._save_as_new_btn.setVisible(True)
            self._save_btn.setText(tr("Save Changes"))
            self._save_btn.setEnabled(dirty)
            self._dup_btn.setEnabled(True)
            self._del_btn.setEnabled(True)

    def _confirm_discard_if_dirty(self) -> bool:
        if not self._is_dirty():
            return True
        reply = QMessageBox.question(
            self,
            tr("Unsaved Changes"),
            tr("You have unsaved changes in the template editor. Discard them and continue?"),
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return reply == QMessageBox.StandardButton.Discard

    # ------------------------------------------------------------------
    # Filtering & Selection (Card List backed by QListWidget)
    # ------------------------------------------------------------------
    def _on_filter_changed(self, *_args: Any) -> None:
        if self._loading_form:
            return
        self._apply_list_filter(preserve_selection=True, reload_editor=False)

    def _apply_list_filter(
        self,
        *,
        preserve_selection: bool = False,
        reload_editor: bool = True,
    ) -> None:
        query = self._search_edit.text().strip().lower()
        scope_val = self._scope_filter.currentData()
        target_id = self._current_id if preserve_selection else None

        filtered: list[dict[str, Any]] = []
        for t in self._templates:
            ch_id = t.get("channel_id")
            if scope_val == "__global__" and ch_id is not None:
                continue
            if scope_val == "__channel__" and ch_id is None:
                continue
            if (
                scope_val not in (None, "__all__", "__global__", "__channel__")
                and str(ch_id or "") != str(scope_val)
            ):
                continue
            if query:
                if (
                    query not in str(t.get("name", "")).lower()
                    and query not in str(t.get("category", "")).lower()
                    and query not in str(t.get("description", "")).lower()
                ):
                    continue
            filtered.append(t)
        self._filtered_templates = filtered
        self._sync_kpi_active_state()

        self._list.blockSignals(True)
        self._list.clear()
        self._list_cards.clear()
        selected_row = -1
        for row_idx, t in enumerate(self._filtered_templates):
            tid = str(t.get("id") or "")
            tag = "  ★" if t.get("is_default") else ""
            ch_id = t.get("channel_id")
            ch_name = self._channel_names.get(str(ch_id), "Channel") if ch_id else "Global"
            item = QListWidgetItem(
                f"{t['name']}{tag}\n{t.get('category', 'General')} · v{t.get('current_version', 1)} · {ch_name}"
            )
            item.setData(Qt.ItemDataRole.UserRole, tid)
            # Clear visible raw item painting so the custom card shines cleanly while item.text() stays intact
            item.setForeground(Qt.GlobalColor.transparent)
            is_sel = bool(target_id and tid == target_id)
            card = TemplateListCard(
                t,
                channel_name=ch_name if ch_id else "",
                channel_avatar_path=self._channel_avatars.get(str(ch_id)) if ch_id else None,
                selected=is_sel,
            )
            card.menu_requested.connect(self._open_card_menu)
            item.setSizeHint(QSize(0, max(64, card.sizeHint().height())))
            self._list.addItem(item)
            self._list.setItemWidget(item, card)
            self._list_cards[tid] = card
            if is_sel:
                selected_row = row_idx

        if not self._in_new_mode and selected_row < 0 and self._filtered_templates and reload_editor:
            selected_row = 0

        if selected_row >= 0:
            self._list.setCurrentRow(selected_row)
            sel_tid = str(self._filtered_templates[selected_row].get("id") or "")
            self._sync_list_card_selection(sel_tid)
        else:
            self._list.setCurrentRow(-1)
            self._list.clearSelection()
            self._sync_list_card_selection(None)
        self._list.blockSignals(False)

        self._list_stack.setCurrentIndex(0 if self._filtered_templates else 1)

        if not self._templates:
            self._enter_new_blank_state()
        elif reload_editor and selected_row >= 0:
            self._load_template_into_editor(self._filtered_templates[selected_row])

    def _sync_list_card_selection(self, active_id: str | None) -> None:
        for tid, card in self._list_cards.items():
            card.set_selected(bool(active_id and tid == active_id))

    def _open_card_menu(self, template_id: str, anchor: QWidget) -> None:
        row_idx = next(
            (i for i, t in enumerate(self._filtered_templates) if str(t.get("id")) == template_id),
            -1,
        )
        if row_idx >= 0 and str(self._current_id or "") != template_id:
            self._list.setCurrentRow(row_idx)
        menu = QMenu(self)
        dup_act = QAction(tr("Duplicate Template"), menu)
        dup_act.triggered.connect(self._duplicate_current)
        del_act = QAction(tr("Delete"), menu)
        del_act.triggered.connect(self._delete_current)
        menu.addAction(dup_act)
        menu.addSeparator()
        menu.addAction(del_act)
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def _on_list_row_changed(self, row: int) -> None:
        if not (0 <= row < len(self._filtered_templates)):
            return
        chosen = self._filtered_templates[row]
        if chosen.get("id") == self._current_id and not self._in_new_mode:
            self._sync_list_card_selection(self._current_id)
            return
        if not self._confirm_discard_if_dirty():
            self._list.blockSignals(True)
            if self._in_new_mode or self._current_id is None:
                self._list.setCurrentRow(-1)
                self._list.clearSelection()
                self._sync_list_card_selection(None)
            else:
                prev_row = next(
                    (i for i, t in enumerate(self._filtered_templates) if t.get("id") == self._current_id),
                    -1,
                )
                self._list.setCurrentRow(prev_row)
                self._sync_list_card_selection(self._current_id)
            self._list.blockSignals(False)
            return
        self._load_template_into_editor(chosen)

    def _on_selected(self, row: int) -> None:
        """Backwards-compatible alias for selecting a template row programmatically."""
        if 0 <= row < len(self._filtered_templates):
            self._load_template_into_editor(self._filtered_templates[row])

    def _load_template_into_editor(self, t: dict[str, Any]) -> None:
        self._in_new_mode = False
        self._current_id = str(t["id"])
        self._last_selected_id = self._current_id
        self._loaded_version_number = None
        self._sync_list_card_selection(self._current_id)

        self._loading_form = True
        try:
            self._version_badge.setText(f"v{t.get('current_version', 1)}")
            is_def = bool(t.get("is_default", False))
            self._default_badge.setVisible(is_def)
            cat = str(t.get("category") or "General")
            self._editor_cat_badge.set_category(cat)

            self._name.setText(t.get("name", ""))
            self._category.setCurrentText(cat)
            self._desc.setText(t.get("description", ""))
            self._is_default.setChecked(is_def)
            idx = self._channel.findData(t.get("channel_id"))
            self._channel.setCurrentIndex(idx if idx >= 0 else 0)
            self._apply_raw_content(t.get("content", ""))
        finally:
            self._loading_form = False

        self._saved_snapshot = self._current_form_state()
        self._update_action_buttons()
        self._core.call_async(
            "LIST_TEMPLATE_VERSIONS",
            {"template_id": t["id"]},
            on_success=self._render_versions,
        )

    def _on_version_clicked(self, item: QListWidgetItem) -> None:
        if self._loaded_version_number is None and not self._confirm_discard_if_dirty():
            return
        ver_data = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(ver_data, dict):
            content = str(ver_data.get("content") or "")
            ver_num = int(ver_data.get("version_number") or 1)
        else:
            content = str(ver_data or "")
            ver_num = 1

        self._loading_form = True
        try:
            self._editor.setPlainText(content)
        finally:
            self._loading_form = False
        self._loaded_version_number = ver_num
        self._sync_version_card_loaded_state()
        self._live_validate_and_preview()
        self._update_action_buttons()
        self._sync_validation_strip_style("warning")
        self._validation_label.setText(
            tr(f"Loaded v{ver_num} into editor — click 'Save Changes' to restore as a new version, or 'Revert' to cancel.")
        )

    def _sync_version_card_loaded_state(self) -> None:
        for vnum, card in self._version_cards:
            card.set_loaded(self._loaded_version_number == vnum)

    def _apply_raw_content(self, raw_content: str) -> None:
        self._editor.setPlainText(raw_content)

    def _render_versions(self, res: dict[str, Any]) -> None:
        versions = list(res.get("versions") or [])
        self._versions_data = versions
        self._versions_list.clear()
        self._version_cards.clear()
        cnt = len(versions)
        self._versions_count_badge.setText(str(cnt))
        self._tab_history_btn.setText(f"{tr('Version History')} ({cnt})")
        max_ver = max((int(v.get("version_number") or 0) for v in versions), default=0)
        for v in versions:
            v_num = int(v.get("version_number") or 1)
            it = QListWidgetItem(f"v{v_num} · {str(v.get('created_at') or '')[:19]}")
            it.setData(
                Qt.ItemDataRole.UserRole,
                {"version_number": v_num, "content": v.get("content", "")},
            )
            it.setForeground(Qt.GlobalColor.transparent)
            vcard = VersionTimelineCard(
                v,
                is_current=(v_num == max_ver),
                is_loaded=(self._loaded_version_number == v_num),
            )
            it.setSizeHint(QSize(0, max(76, vcard.sizeHint().height())))
            self._versions_list.addItem(it)
            self._versions_list.setItemWidget(it, vcard)
            self._version_cards.append((v_num, vcard))

    def _insert_variable(self, var_name: str) -> None:
        self._editor.insertPlainText(f"{{{{ {var_name} }}}}")
        self._editor.setFocus()

    # ------------------------------------------------------------------
    # Live Validation & Preview
    # ------------------------------------------------------------------
    def _on_sample_srt_toggled(self, checked: bool) -> None:
        self._sample_include_srt = bool(checked)
        self._srt_toggle_btn.setText(tr("With SRT") if checked else tr("Empty SRT"))
        self._live_validate_and_preview()

    def _copy_preview_text(self) -> None:
        text = self._preview.toPlainText()
        if not text:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)
        self._copy_preview_btn.setText(tr("Copied!"))
        QTimer.singleShot(1200, self, self._reset_copy_preview_label)

    def _reset_copy_preview_label(self) -> None:
        try:
            self._copy_preview_btn.setText(tr("Copy"))
        except RuntimeError:
            pass

    def _sample_context(self) -> TemplateContext:
        sample_p1 = "龙飘飘"
        sample_p2 = " - "
        sample_prefix = f"{sample_p1}{sample_p2}"
        sample_suffix = " [Original Music Video]"
        sample_title = f"{sample_prefix}Midnight Starlight (夜晚的星光){sample_suffix}"
        return TemplateContext(
            title=sample_title,
            clean_title=compute_clean_title(
                sample_title,
                fixed_prefix=sample_prefix,
                fixed_suffix=sample_suffix,
            ),
            fixed_prefix=sample_prefix,
            fixed_prefix_01=sample_p1,
            fixed_prefix_02=sample_p2,
            fixed_suffix=sample_suffix,
            srt="Line 1 from SRT subtitle\nLine 2 from SRT subtitle" if self._sample_include_srt else "",
            filename="001.mp4",
            channel_name="Demo Music Channel",
            year="2026",
        )

    def _live_validate_and_preview(self) -> None:
        src = self._editor.toPlainText()
        line_cnt = max(1, src.count("\n") + 1) if src else 1
        self._editor_stats_lbl.setText(tr(f"{len(src)} chars · {line_cnt} lines"))

        if not src.strip():
            self._status_badge.set_state("Empty", "warning")
            self._sync_validation_strip_style("warning")
            self._validation_label.setText(tr("Template content cannot be empty."))
            self._preview.clear()
            self._preview_chars_lbl.setText(tr("0 / 5,000 chars"))
            self._char_quota_bar.set_value(0)
            return

        ctx = self._sample_context()
        res = self._workers.inspect_template(src, ctx)
        if not res.is_valid:
            self._status_badge.set_state("Syntax Error", "error")
            self._sync_validation_strip_style("error")
            self._validation_label.setText(tr(f"Validation Error: {res.syntax_error}"))
            self._preview.clear()
            self._preview_chars_lbl.setText(tr("0 / 5,000 chars"))
            self._char_quota_bar.set_value(0)
            return

        self._status_badge.set_state("Valid Jinja2", "ready")
        self._sync_validation_strip_style("ready")
        self._validation_label.setText(
            tr(f"Valid Jinja2 template · Variables: {', '.join(res.referenced_variables) or 'none'}")
        )
        try:
            rendered = self._workers.render_template(src, ctx)
            self._preview.setPlainText(rendered)
            pv_len = len(rendered)
            self._char_quota_bar.set_value(pv_len)
            self._preview_chars_lbl.setText(tr(f"{pv_len:,} / 5,000 chars"))
            light = is_light_theme()
            if pv_len > 5000:
                col = "#DC2626" if light else "#F16D75"
            elif pv_len > 4500:
                col = "#B45309" if light else "#F0AD55"
            else:
                col = "#64748B" if light else "#8B95A5"
            self._preview_chars_lbl.setStyleSheet(f"background: transparent; font-size: 11px; color: {col};")
        except Exception as exc:
            self._status_badge.set_state("Render Error", "error")
            self._sync_validation_strip_style("error")
            self._validation_label.setText(str(exc))

    # ------------------------------------------------------------------
    # New / Save / Save as New / Overwrite / Revert / Duplicate / Delete
    # ------------------------------------------------------------------
    def _enter_new_blank_state(self) -> None:
        self._in_new_mode = True
        self._current_id = None
        self._loaded_version_number = None

        self._list.blockSignals(True)
        self._list.setCurrentRow(-1)
        self._list.clearSelection()
        self._sync_list_card_selection(None)
        self._list.blockSignals(False)

        self._loading_form = True
        try:
            self._default_badge.setVisible(False)
            self._editor_cat_badge.set_category("General")
            self._name.clear()
            self._category.setCurrentText("General")
            self._channel.setCurrentIndex(0)
            self._desc.clear()
            self._is_default.setChecked(False)
            self._editor.setPlainText(_DEFAULT_NEW_TEMPLATE_BODY)
            self._versions_list.clear()
            self._version_cards.clear()
            self._versions_count_badge.setText("0")
            self._tab_history_btn.setText(f"{tr('Version History')} (0)")
        finally:
            self._loading_form = False

        self._saved_snapshot = self._current_form_state()
        self._update_action_buttons()
        self._name.setFocus()

    def _new_blank(self) -> None:
        if not self._confirm_discard_if_dirty():
            return
        self._enter_new_blank_state()

    def _cancel_new_template(self) -> None:
        if not self._confirm_discard_if_dirty():
            return
        self._in_new_mode = False
        target = next(
            (t for t in self._templates if str(t.get("id")) == str(self._last_selected_id or "")),
            self._templates[0] if self._templates else None,
        )
        if target is not None:
            self._current_id = str(target["id"])
            self._apply_list_filter(preserve_selection=True, reload_editor=True)
        else:
            self._enter_new_blank_state()

    def _revert_changes(self) -> None:
        if not self._current_id:
            return
        existing = next(
            (t for t in self._templates if str(t.get("id")) == str(self._current_id)),
            None,
        )
        if existing is not None:
            self._load_template_into_editor(existing)
            self._notify("Reverted unsaved template changes.")

    def _find_template_by_name(
        self, name: str, *, exclude_id: str | None = None
    ) -> dict[str, Any] | None:
        target = name.strip().lower()
        if not target:
            return None
        for t in self._templates:
            if exclude_id and str(t.get("id")) == str(exclude_id):
                continue
            if str(t.get("name") or "").strip().lower() == target:
                return t
        return None

    def _prompt_overwrite_existing(self, existing: dict[str, Any]) -> bool:
        ex_name = str(existing.get("name") or "")
        ex_ver = int(existing.get("current_version") or 1)
        ch_id = existing.get("channel_id")
        scope = self._channel_names.get(str(ch_id), "Channel") if ch_id else tr("Global")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr("Template Already Exists"))
        box.setText(
            tr(
                f"A template named '{ex_name}' (v{ex_ver} · {scope}) already exists.\n\n"
                "Do you want to overwrite it and record a new version?"
            )
        )
        overwrite_btn = box.addButton(tr("Overwrite Existing"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        return box.clickedButton() is overwrite_btn

    def _validate_before_save(self, name: str, src: str) -> bool:
        if not name:
            self._notify("Template name is required.", True)
            self._name.setFocus()
            return False
        if not src.strip():
            self._notify("Template content cannot be empty.", True)
            self._editor.setFocus()
            return False
        check = self._workers.inspect_template(src)
        if not check.is_valid:
            self._notify(f"Fix template before saving: {check.syntax_error}", True)
            return False
        return True

    def _build_payload(self, name: str) -> dict[str, Any]:
        return {
            "name": name,
            "category": self._category.currentText().strip() or "General",
            "description": self._desc.text().strip(),
            "content": self._editor.toPlainText(),
            "is_default": self._is_default.isChecked(),
            "channel_id": self._channel.currentData(),
        }

    def _save_current(self) -> None:
        name = self._name.text().strip()
        src = self._editor.toPlainText()
        if not self._validate_before_save(name, src):
            return
        payload = self._build_payload(name)

        if self._current_id:
            if not self._is_dirty():
                self._notify("No unsaved changes to save.")
                return
            collision = self._find_template_by_name(name, exclude_id=self._current_id)
            if collision is not None:
                QMessageBox.warning(
                    self,
                    tr("Template Already Exists"),
                    tr(
                        f"Another template named '{collision['name']}' already exists.\n"
                        "Please choose a different name, or select that template directly to overwrite it."
                    ),
                )
                self._name.setFocus()
                return
            payload["id"] = self._current_id
            self._core.call_async(
                "UPDATE_DESCRIPTION_TEMPLATE",
                payload,
                on_success=self._on_updated_template,
                on_error=lambda err: self._notify(f"Save template failed: {err}", True),
            )
            return

        existing = self._find_template_by_name(name)
        if existing is not None:
            if not self._prompt_overwrite_existing(existing):
                self._name.setFocus()
                return
            payload["id"] = str(existing["id"])
            self._current_id = str(existing["id"])
            self._in_new_mode = False
            self._core.call_async(
                "UPDATE_DESCRIPTION_TEMPLATE",
                payload,
                on_success=lambda r: self._on_updated_template(
                    r, message="Existing template overwritten (new version recorded)."
                ),
                on_error=lambda err: self._notify(f"Overwrite template failed: {err}", True),
            )
            return

        self._core.call_async(
            "CREATE_DESCRIPTION_TEMPLATE",
            payload,
            on_success=self._on_created_template,
            on_error=lambda err: self._notify(f"Create template failed: {err}", True),
        )

    def _save_as_new(self) -> None:
        src = self._editor.toPlainText()
        if not src.strip():
            self._notify("Template content cannot be empty.", True)
            self._editor.setFocus()
            return
        check = self._workers.inspect_template(src)
        if not check.is_valid:
            self._notify(f"Fix template before saving: {check.syntax_error}", True)
            return

        cur_name = self._name.text().strip()
        orig_name = str(self._saved_snapshot.get("name") or "").strip()
        suggested = (
            cur_name
            if (cur_name and cur_name.lower() != orig_name.lower())
            else f"{cur_name or 'Template'} (Copy)"
        )

        new_name, ok = QInputDialog.getText(
            self,
            tr("Save as New Template"),
            tr("New template name:"),
            text=suggested,
        )
        if not ok:
            return
        new_name = new_name.strip()
        if not new_name:
            self._notify("Template name is required.", True)
            return

        payload = self._build_payload(new_name)
        existing = self._find_template_by_name(new_name)
        if existing is not None:
            if not self._prompt_overwrite_existing(existing):
                return
            payload["id"] = str(existing["id"])
            self._current_id = str(existing["id"])
            self._in_new_mode = False
            self._core.call_async(
                "UPDATE_DESCRIPTION_TEMPLATE",
                payload,
                on_success=lambda r: self._on_updated_template(
                    r, message="Existing template overwritten (new version recorded)."
                ),
                on_error=lambda err: self._notify(f"Overwrite template failed: {err}", True),
            )
            return

        self._core.call_async(
            "CREATE_DESCRIPTION_TEMPLATE",
            payload,
            on_success=self._on_created_template,
            on_error=lambda err: self._notify(f"Create template failed: {err}", True),
        )

    def _on_created_template(self, res: dict[str, Any]) -> None:
        created = res.get("template") or res
        if isinstance(created, dict) and created.get("id"):
            self._current_id = str(created["id"])
            self._last_selected_id = self._current_id
        self._in_new_mode = False
        self._saved_snapshot = self._current_form_state()
        self._update_action_buttons()
        self._notify("Template created.")
        self.refresh()

    def _on_updated_template(
        self,
        res: dict[str, Any],
        *,
        message: str = "Template saved (new version recorded).",
    ) -> None:
        updated = res.get("template") or res
        if isinstance(updated, dict) and updated.get("id"):
            self._current_id = str(updated["id"])
            self._last_selected_id = self._current_id
        self._in_new_mode = False
        self._loaded_version_number = None
        self._saved_snapshot = self._current_form_state()
        self._update_action_buttons()
        self._notify(message)
        self.refresh()

    def _duplicate_current(self) -> None:
        if not self._current_id:
            self._notify("Select a template to duplicate.", True)
            return
        if not self._confirm_discard_if_dirty():
            return
        self._core.call_async(
            "DUPLICATE_DESCRIPTION_TEMPLATE",
            {"id": self._current_id},
            on_success=self._on_duplicated_template,
            on_error=lambda err: self._notify(f"Duplicate failed: {err}", True),
        )

    def _on_duplicated_template(self, res: dict[str, Any]) -> None:
        dup = res.get("template") or res
        if isinstance(dup, dict) and dup.get("id"):
            self._current_id = str(dup["id"])
            self._last_selected_id = self._current_id
        self._in_new_mode = False
        self._notify("Template duplicated.")
        self.refresh()

    def _delete_current(self) -> None:
        if not self._current_id:
            return
        t_name = self._name.text().strip() or tr("Untitled Template")
        dlg = DangerConfirmDialog(
            title="Delete Template",
            heading=f"Delete '{t_name}'?",
            message=tr(
                "This permanently removes the template and all of its saved version history. "
                "Existing upload batches that already rendered their descriptions will not be affected."
            ),
            confirm_button_text="Delete Template",
            parent=self,
        )
        if dlg.exec() != DangerConfirmDialog.DialogCode.Accepted:
            return
        del_id = self._current_id
        self._current_id = None
        if self._last_selected_id == del_id:
            self._last_selected_id = None
        self._in_new_mode = False
        self._core.call_async(
            "DELETE_DESCRIPTION_TEMPLATE",
            {"id": del_id},
            on_success=lambda _r: (self._notify("Template deleted."), self.refresh()),
            on_error=lambda err: self._notify(f"Delete failed: {err}", True),
        )

    def _export_json(self) -> None:
        target, _ = QFileDialog.getSaveFileName(
            self, "Export Description Templates", "ytbs_templates.json", "JSON (*.json)"
        )
        if not target:
            return
        self._core.call_async(
            "EXPORT_DESCRIPTION_TEMPLATES",
            {},
            on_success=lambda res: (
                Path(target).write_text(
                    self._workers.template_engine.serialize_export_bundle(res.get("templates") or []),
                    encoding="utf-8",
                ),
                self._notify(f"Exported templates to {target}"),
            ),
            on_error=lambda err: self._notify(f"Export failed: {err}", True),
        )

    def _import_json(self) -> None:
        src_path, _ = QFileDialog.getOpenFileName(
            self, "Import Description Templates", "", "JSON (*.json)"
        )
        if not src_path:
            return
        try:
            items = self._workers.template_engine.parse_import_bundle(
                Path(src_path).read_text(encoding="utf-8")
            )
        except Exception as exc:
            self._notify(f"Import validation failed: {exc}", True)
            return
        self._core.call_async(
            "IMPORT_DESCRIPTION_TEMPLATES",
            {"templates": items},
            on_success=lambda res: (
                self._notify(f"Imported {len(res.get('imported') or [])} template(s)."),
                self.refresh(),
            ),
            on_error=lambda err: self._notify(f"Import failed: {err}", True),
        )
