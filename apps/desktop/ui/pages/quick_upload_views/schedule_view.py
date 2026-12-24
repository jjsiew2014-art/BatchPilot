"""Step 2 (Schedule) builder: Visibility, Publishing Schedule, Advanced Pacing, Immediate Summary & Schedule Preview."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QDate, Qt, QTime
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from ui.components import (
    QuickMonthlyCalendar,
    StatusBadge,
    _ScheduleDateEdit,
    _TimezoneComboBox,
    make_divider,
    make_field_group,
    make_icon,
)
from ytbs_workers.scheduling import SYSTEM_TIMEZONE_SENTINEL

if TYPE_CHECKING:
    from ui.pages.quick_upload import QuickUploadPage


class _SchedulePreviewTable(QTableWidget):
    """QTableWidget that keeps Video column readable while expanding on wide screens."""

    _MIN_VIDEO_COL_WIDTH = 236

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.columnCount() < 7:
            return
        fixed = sum(self.columnWidth(c) for c in range(1, self.columnCount()))
        avail = max(self._MIN_VIDEO_COL_WIDTH, self.viewport().width() - fixed - 2)
        if self.columnWidth(0) != avail:
            self.setColumnWidth(0, avail)


def build_schedule_step(page: QuickUploadPage) -> QWidget:
    """Assemble Step 2 (Schedule): Left Configuration Stack + Right Schedule/Immediate Preview."""
    step_w = QWidget()
    outer = QVBoxLayout(step_w)
    outer.setContentsMargins(16, 12, 16, 10)
    outer.setSpacing(10)

    cols = QHBoxLayout()
    cols.setContentsMargins(0, 0, 0, 0)
    cols.setSpacing(12)

    # --- Left Column: Publishing Schedule + Advanced Scheduling Options ---
    left_scroll = QScrollArea()
    left_scroll.setWidgetResizable(True)
    left_scroll.setFrameShape(QFrame.Shape.NoFrame)
    left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    left_scroll.setMinimumWidth(380)
    page._schedule_left_scroll = left_scroll

    left_host = QWidget()
    left_host.setObjectName("QuickScrollHost")
    left_lay = QVBoxLayout(left_host)
    left_lay.setContentsMargins(0, 0, 6, 4)
    left_lay.setSpacing(12)

    _build_publishing_schedule_card(page, left_lay)
    _build_auto_upload_start_card(page, left_lay)
    page.schedule_monthly_calendar = QuickMonthlyCalendar()
    page.schedule_monthly_calendar.setVisible(False)
    page.schedule_monthly_calendar.scope_changed.connect(page._refresh_schedule_monthly_calendar)
    left_lay.addWidget(page.schedule_monthly_calendar)
    left_lay.addStretch(1)
    left_scroll.setWidget(left_host)

    # --- Right Column: Immediate Publish Summary (0) / Schedule Preview (1) ---
    right_col = QVBoxLayout()
    right_col.setContentsMargins(0, 0, 0, 0)
    right_col.setSpacing(12)

    page._schedule_right_stack = QStackedWidget()
    page._schedule_right_stack.addWidget(_build_immediate_summary_card(page))
    page._schedule_right_stack.addWidget(_build_schedule_preview_card(page))
    right_col.addWidget(page._schedule_right_stack, 1)

    cols.addWidget(left_scroll, 36)
    cols.addLayout(right_col, 64)
    outer.addLayout(cols, 1)

    # Bottom subtle review hint banner
    page._schedule_hint_banner = QFrame()
    page._schedule_hint_banner.setObjectName("SubtleGroup")
    hb_lay = QHBoxLayout(page._schedule_hint_banner)
    hb_lay.setContentsMargins(12, 8, 12, 8)
    hb_lay.setSpacing(10)
    hb_ic = QLabel()
    hb_ic.setPixmap(make_icon("info", "#7C83FF", 15).pixmap(15, 15))
    page._schedule_hint_title = QLabel("Schedule Preview")
    page._schedule_hint_title.setObjectName("FieldLabel")
    page._schedule_hint_text = QLabel(
        "Review your publishing visibility and timing plan before proceeding to upload."
    )
    page._schedule_hint_text.setObjectName("MetaText")
    page._schedule_hint_text.setWordWrap(True)
    hb_lay.addWidget(hb_ic, 0, Qt.AlignmentFlag.AlignTop)
    hb_txt_col = QVBoxLayout()
    hb_txt_col.setContentsMargins(0, 0, 0, 0)
    hb_txt_col.setSpacing(1)
    hb_txt_col.addWidget(page._schedule_hint_title)
    hb_txt_col.addWidget(page._schedule_hint_text)
    hb_lay.addLayout(hb_txt_col, 1)
    outer.addWidget(page._schedule_hint_banner)

    return step_w


def _build_publishing_schedule_card(page: QuickUploadPage, parent_lay: QVBoxLayout) -> None:
    card = QFrame()
    card.setObjectName("QuickSectionCard")
    page._publishing_schedule_card = card
    lay = QVBoxLayout(card)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(10)

    hdr = QHBoxLayout()
    hdr.setSpacing(8)
    ic = QLabel()
    ic.setPixmap(make_icon("calendar", "#8E95FF", 15).pixmap(15, 15))
    ttl = QLabel("Publishing Schedule")
    ttl.setObjectName("SectionTitle")
    page._confirm_policy_badge = StatusBadge("Manual Confirmation", "awaiting_confirmation")
    hdr.addWidget(ic)
    hdr.addWidget(ttl)
    hdr.addStretch(1)
    hdr.addWidget(page._confirm_policy_badge)
    lay.addLayout(hdr)

    vis_hdr = QHBoxLayout()
    vis_lbl = QLabel("Visibility")
    vis_lbl.setObjectName("FieldLabel")
    vis_hdr.addWidget(vis_lbl)
    vis_hdr.addStretch(1)
    lay.addLayout(vis_hdr)

    # Decision 2A: 4-way YouTube Studio visibility selector
    vis_grid = QGridLayout()
    vis_grid.setContentsMargins(0, 0, 0, 0)
    vis_grid.setSpacing(6)
    page.vis_private = QRadioButton("Private")
    page.vis_unlisted = QRadioButton("Unlisted")
    page.vis_public = QRadioButton("Public")
    page.vis_schedule = QRadioButton("Schedule")
    page.vis_private.setChecked(True)
    page._vis_group = QButtonGroup(page)
    for idx, rb in enumerate((page.vis_private, page.vis_unlisted, page.vis_public, page.vis_schedule)):
        page._style_segmented_radio(rb)
        page._vis_group.addButton(rb)
        rb.toggled.connect(page._on_visibility_changed)
        vis_grid.addWidget(rb, 0, idx)
    lay.addLayout(vis_grid)

    # Schedule sub-panel (visible ONLY when Visibility == Schedule)
    page.schedule_card = QWidget()
    s_lay = QVBoxLayout(page.schedule_card)
    s_lay.setContentsMargins(0, 4, 0, 0)
    s_lay.setSpacing(10)
    s_lay.addWidget(make_divider())

    s_hdr = QHBoxLayout()
    s_hdr.setSpacing(8)
    s_ttl = QLabel("Schedule Timing")
    s_ttl.setObjectName("SubSectionTitle")
    page._sched_summary_chip = QLabel("Multi-Day Range")
    page._sched_summary_chip.setObjectName("ChipBadge")
    page._sched_summary_chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
    page._sched_summary_chip.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    page.set_as_premiere_cb = QCheckBox("Set as Premiere")
    page.set_as_premiere_cb.setChecked(False)
    page.set_as_premiere_cb.setToolTip(
        "Check 'Set as Premiere' in YouTube Studio after scheduling date and time."
    )
    page.set_as_premiere_cb.toggled.connect(page._on_schedule_config_changed)
    s_hdr.addWidget(s_ttl)
    s_hdr.addWidget(page._sched_summary_chip)
    s_hdr.addStretch(1)
    s_hdr.addWidget(page.set_as_premiere_cb)
    s_lay.addLayout(s_hdr)

    # 3-mode Schedule Segmented Row
    sm_grid = QGridLayout()
    sm_grid.setContentsMargins(0, 0, 0, 0)
    sm_grid.setSpacing(6)
    page.sched_mode_same_day = QRadioButton("Same Day")
    page.sched_mode_multi_day = QRadioButton("Multi-Day Range")
    page.sched_mode_specific = QRadioButton("Specific Dates")
    page.sched_mode_multi_day.setChecked(True)
    page._sched_mode_group = QButtonGroup(page)
    for idx, rb in enumerate((page.sched_mode_same_day, page.sched_mode_multi_day, page.sched_mode_specific)):
        page._style_segmented_radio(rb)
        page._sched_mode_group.addButton(rb)
        rb.toggled.connect(page._on_schedule_config_changed)
        sm_grid.addWidget(rb, 0, idx)
    s_lay.addLayout(sm_grid)

    # Date, Time, Timezone 2x2 Grid
    grid = QGridLayout()
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setSpacing(8)
    tomorrow = QDate.currentDate().addDays(1)

    page.sched_start_date = _ScheduleDateEdit(tomorrow)
    page._configure_schedule_date_edit(page.sched_start_date, tomorrow)
    page.sched_start_date.dateChanged.connect(page._on_start_date_changed)
    page._start_date_group = make_field_group("Start Date", page.sched_start_date)
    grid.addWidget(page._start_date_group, 0, 0)

    page.sched_end_date = _ScheduleDateEdit(tomorrow.addDays(2))
    page._configure_schedule_date_edit(page.sched_end_date, tomorrow.addDays(2))
    page.sched_end_date.dateChanged.connect(page._on_end_date_changed)
    page._end_date_group = make_field_group("End Date", page.sched_end_date)
    page._end_date_lbl = page._end_date_group.findChild(QLabel)
    grid.addWidget(page._end_date_group, 0, 1)

    page.sched_first_time = QTimeEdit(QTime(10, 0))
    page.sched_first_time.setDisplayFormat("HH:mm")
    page._protect_wheel(page.sched_first_time)
    page.sched_first_time.timeChanged.connect(page._on_first_time_changed)
    grid.addWidget(make_field_group("Publish Time", page.sched_first_time), 1, 0)

    page.sched_timezone_combo = _TimezoneComboBox()
    page.sched_timezone_combo.populate_timezones(include_system_default=True)
    page.sched_timezone_combo.set_timezone_value(SYSTEM_TIMEZONE_SENTINEL)
    page._protect_wheel(page.sched_timezone_combo)
    page.sched_timezone_combo.currentTextChanged.connect(page._on_schedule_timezone_changed)
    grid.addWidget(make_field_group("Timezone", page.sched_timezone_combo), 1, 1)

    # Integrated Upload Interval, Window, Daily Cap directly inside Schedule Timing grid
    iv_wrap = QWidget()
    iv_box = QHBoxLayout(iv_wrap)
    iv_box.setContentsMargins(0, 0, 0, 0)
    iv_box.setSpacing(6)
    page.sched_interval_hours = QSpinBox()
    page.sched_interval_hours.setRange(0, 48)
    page.sched_interval_hours.setValue(2)
    page.sched_interval_hours.setSuffix("h")
    page._protect_wheel(page.sched_interval_hours)
    page.sched_interval_hours.valueChanged.connect(page._on_schedule_config_changed)
    page.sched_interval_mins = QSpinBox()
    page.sched_interval_mins.setRange(0, 59)
    page.sched_interval_mins.setValue(0)
    page.sched_interval_mins.setSuffix("m")
    page._protect_wheel(page.sched_interval_mins)
    page.sched_interval_mins.valueChanged.connect(page._on_schedule_config_changed)
    iv_box.addWidget(page.sched_interval_hours, 1)
    iv_box.addWidget(page.sched_interval_mins, 1)
    grid.addWidget(make_field_group("Upload Interval", iv_wrap), 2, 0)

    page.sched_window_start = QTimeEdit(QTime(8, 0))
    page.sched_window_start.setDisplayFormat("HH:mm")
    page._protect_wheel(page.sched_window_start)
    page.sched_window_start.timeChanged.connect(page._on_window_start_changed)
    grid.addWidget(make_field_group("Window Start", page.sched_window_start), 2, 1)

    page.sched_max_per_day = QSpinBox()
    page.sched_max_per_day.setRange(1, 100)
    page.sched_max_per_day.setValue(4)
    page._protect_wheel(page.sched_max_per_day)
    page.sched_max_per_day.valueChanged.connect(page._on_schedule_config_changed)
    grid.addWidget(make_field_group("Daily Upload Cap", page.sched_max_per_day), 3, 0)

    page.sched_window_end = QTimeEdit(QTime(22, 0))
    page.sched_window_end.setDisplayFormat("HH:mm")
    page._protect_wheel(page.sched_window_end)
    page.sched_window_end.timeChanged.connect(page._on_schedule_config_changed)
    grid.addWidget(make_field_group("Window End", page.sched_window_end), 3, 1)
    s_lay.addLayout(grid)

    # Specific Dates Picker Panel
    page._specific_dates_panel = QFrame()
    page._specific_dates_panel.setObjectName("SubtleGroup")
    sd_lay = QVBoxLayout(page._specific_dates_panel)
    sd_lay.setContentsMargins(10, 8, 10, 8)
    sd_lay.setSpacing(6)
    sd_top = QHBoxLayout()
    sd_top.setSpacing(6)
    page.specific_date_picker = _ScheduleDateEdit(tomorrow)
    page._configure_schedule_date_edit(page.specific_date_picker, tomorrow)
    page.add_specific_date_btn = QPushButton("+ Add Date")
    page.add_specific_date_btn.setObjectName("SecondaryButton")
    page.add_specific_date_btn.clicked.connect(page._add_specific_date)
    page.remove_specific_date_btn = QPushButton("Remove")
    page.remove_specific_date_btn.setObjectName("GhostButton")
    page.remove_specific_date_btn.clicked.connect(page._remove_specific_date)
    sd_top.addWidget(page.specific_date_picker, 1)
    sd_top.addWidget(page.add_specific_date_btn)
    sd_top.addWidget(page.remove_specific_date_btn)
    sd_lay.addLayout(sd_top)

    page.specific_dates_list = QListWidget()
    page.specific_dates_list.setMaximumHeight(82)
    sd_lay.addWidget(page.specific_dates_list)
    page._specific_dates_panel.setVisible(False)
    s_lay.addWidget(page._specific_dates_panel)

    # Following system timezone & Auto-Fit Dates placed cleanly below Schedule Timing grid
    page._tz_notice_frame = QFrame()
    page._tz_notice_frame.setObjectName("SubtleGroup")
    tz_row = QHBoxLayout(page._tz_notice_frame)
    tz_row.setContentsMargins(10, 7, 10, 7)
    tz_row.setSpacing(8)
    page._tz_notice_label = QLabel("")
    page._tz_notice_label.setStyleSheet("font-size: 11px; color: #94A3B8;")
    page._tz_notice_label.setWordWrap(True)
    page.use_local_tz_btn = QPushButton("Use System TZ")
    page.use_local_tz_btn.setObjectName("SecondaryButton")
    page.use_local_tz_btn.setToolTip(
        f"Follow your operating system's current timezone ({page._system_timezone})."
    )
    page.use_local_tz_btn.clicked.connect(page._use_local_timezone)
    page.use_local_tz_btn.setVisible(False)
    tz_row.addWidget(page._tz_notice_label, 1)
    tz_row.addWidget(page.use_local_tz_btn)
    s_lay.addWidget(page._tz_notice_frame)
    page._update_timezone_notice()

    cap_box = QFrame()
    cap_box.setObjectName("SubtleGroup")
    fit_row = QHBoxLayout(cap_box)
    fit_row.setContentsMargins(10, 8, 10, 8)
    fit_row.setSpacing(8)
    page._sched_capacity_label = QLabel("")
    page._sched_capacity_label.setStyleSheet("font-size: 11px; color: #A3B0C2;")
    page._sched_capacity_label.setWordWrap(True)
    page.sched_auto_fit_btn = QPushButton("Auto-Fit Dates")
    page.sched_auto_fit_btn.setObjectName("SecondaryButton")
    page.sched_auto_fit_btn.setToolTip(
        "Automatically extend End Date (or add Specific Dates) to fit all selected videos."
    )
    page.sched_auto_fit_btn.clicked.connect(lambda: page._auto_fit_schedule_dates(switch_same_day=True))
    fit_row.addWidget(page._sched_capacity_label, 1)
    fit_row.addWidget(page.sched_auto_fit_btn)
    s_lay.addWidget(cap_box)

    page.schedule_card.setVisible(False)
    lay.addWidget(page.schedule_card)
    parent_lay.addWidget(card)


def _build_auto_upload_start_card(page: QuickUploadPage, parent_lay: QVBoxLayout) -> None:
    """Standalone card for local Auto-Upload Start Time (works for ALL visibilities)."""
    from ui.i18n import tr

    card = QFrame()
    card.setObjectName("QuickSectionCard")
    page._auto_upload_card = card
    lay = QVBoxLayout(card)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(8)

    hdr = QHBoxLayout()
    hdr.setSpacing(8)
    ic = QLabel()
    ic.setPixmap(make_icon("clock", "#8E95FF", 15).pixmap(15, 15))
    ttl = QLabel(tr("Auto-Upload Start Time"))
    ttl.setObjectName("SectionTitle")
    page.auto_upload_enable_cb = QCheckBox(tr("Enable"))
    page.auto_upload_enable_cb.setChecked(False)
    page.auto_upload_enable_cb.setToolTip(
        tr("Automatically start uploading from this computer at the specified local time (silent background by default).")
    )
    page.auto_upload_enable_cb.toggled.connect(page._on_auto_upload_toggled)
    hdr.addWidget(ic)
    hdr.addWidget(ttl)
    hdr.addStretch(1)
    hdr.addWidget(page.auto_upload_enable_cb)
    lay.addLayout(hdr)

    sub = QLabel(
        tr("When this computer is on and BatchPilot is running, Playwright will start uploading silently in the background at this time (changeable in Settings).")
    )
    sub.setObjectName("MetaText")
    sub.setWordWrap(True)
    lay.addWidget(sub)

    page._auto_upload_body = QWidget()
    page._auto_upload_body.setObjectName("TransparentHost")
    body_lay = QVBoxLayout(page._auto_upload_body)
    body_lay.setContentsMargins(0, 4, 0, 0)
    body_lay.setSpacing(8)
    body_lay.addWidget(make_divider())

    dt_grid = QGridLayout()
    dt_grid.setContentsMargins(0, 0, 0, 0)
    dt_grid.setSpacing(8)
    today = QDate.currentDate()
    page.auto_upload_date = _ScheduleDateEdit(today)
    page._configure_schedule_date_edit(page.auto_upload_date, today)
    page.auto_upload_date.dateChanged.connect(page._on_auto_upload_changed)
    dt_grid.addWidget(make_field_group(tr("Start Date"), page.auto_upload_date), 0, 0)

    default_t = QTime.currentTime().addSecs(3600)
    page.auto_upload_time = QTimeEdit(QTime(default_t.hour(), (default_t.minute() // 5) * 5))
    page.auto_upload_time.setDisplayFormat("HH:mm")
    page._protect_wheel(page.auto_upload_time)
    page.auto_upload_time.timeChanged.connect(page._on_auto_upload_changed)
    dt_grid.addWidget(make_field_group(tr("Start Time (Local)"), page.auto_upload_time), 0, 1)
    body_lay.addLayout(dt_grid)

    preset_row = QHBoxLayout()
    preset_row.setContentsMargins(0, 0, 0, 0)
    preset_row.setSpacing(6)
    for label, key in [
        ("+30m", "plus_30m"),
        ("+1h", "plus_1h"),
        ("Tonight 23:00", "tonight_23"),
        ("Tomorrow 02:00", "tomorrow_02"),
    ]:
        pbtn = QPushButton(tr(label))
        pbtn.setObjectName("AutoUploadPresetBtn")
        pbtn.setCursor(Qt.CursorShape.PointingHandCursor)
        pbtn.setFixedHeight(26)
        pbtn.clicked.connect(lambda _c=False, k=key: page._apply_auto_upload_preset(k))
        preset_row.addWidget(pbtn)
    preset_row.addStretch(1)
    body_lay.addLayout(preset_row)

    page._auto_upload_status_lbl = QLabel("")
    page._auto_upload_status_lbl.setWordWrap(True)
    page._auto_upload_status_lbl.setObjectName("MetaText")
    body_lay.addWidget(page._auto_upload_status_lbl)

    page._auto_upload_body.setVisible(False)
    lay.addWidget(page._auto_upload_body)
    parent_lay.addWidget(card)


def _build_immediate_summary_card(page: QuickUploadPage) -> QWidget:
    card = QFrame()
    card.setObjectName("SchedulePreviewCard")
    page._immediate_summary_card = card
    lay = QVBoxLayout(card)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(10)

    hdr = QHBoxLayout()
    hdr.setSpacing(8)
    ic = QLabel()
    ic.setPixmap(make_icon("rocket", "#38C998", 15).pixmap(15, 15))
    ttl = QLabel("Immediate Publish Summary")
    ttl.setObjectName("SectionTitle")
    page._imm_vis_badge = StatusBadge("Private", "pending")
    hdr.addWidget(ic)
    hdr.addWidget(ttl)
    hdr.addStretch(1)
    hdr.addWidget(page._imm_vis_badge)
    lay.addLayout(hdr)

    page._imm_desc_label = QLabel(
        "Videos will be uploaded immediately in sequence with the selected visibility."
    )
    page._imm_desc_label.setObjectName("MetaText")
    page._imm_desc_label.setWordWrap(True)
    lay.addWidget(page._imm_desc_label)

    page._imm_table = QTableWidget(0, 4)
    page._imm_table.setObjectName("SchedulePreviewTable")
    page._imm_table.setShowGrid(False)
    page._imm_table.setAlternatingRowColors(True)
    page._imm_table.verticalHeader().setVisible(False)
    page._imm_table.verticalHeader().setDefaultSectionSize(60)
    page._imm_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    page._imm_table.setHorizontalHeaderLabels(["#", "Video", "Channel", "Visibility"])
    ih = page._imm_table.horizontalHeader()
    ih.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    ih.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
    page._imm_table.setColumnWidth(0, 38)
    page._imm_table.setColumnWidth(2, 168)
    page._imm_table.setColumnWidth(3, 112)
    vis_hdr = page._imm_table.horizontalHeaderItem(3)
    if vis_hdr is not None:
        vis_hdr.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
    num_hdr = page._imm_table.horizontalHeaderItem(0)
    if num_hdr is not None:
        num_hdr.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
    lay.addWidget(page._imm_table, 1)

    page._imm_footer_meta = QLabel("0 videos queued for immediate upload")
    page._imm_footer_meta.setObjectName("MetaText")
    lay.addWidget(page._imm_footer_meta)
    return card


def _build_schedule_preview_card(page: QuickUploadPage) -> QWidget:
    page.schedule_preview_card = QFrame()
    page.schedule_preview_card.setObjectName("SchedulePreviewCard")
    lay = QVBoxLayout(page.schedule_preview_card)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(10)

    hdr = QHBoxLayout()
    hdr.setSpacing(8)
    ic = QLabel()
    ic.setPixmap(make_icon("calendar", "#8E95FF", 15).pixmap(15, 15))
    ttl = QLabel("Schedule Preview")
    ttl.setObjectName("SectionTitle")
    page._sched_stats_label = QLabel("Valid: 0 · Conflicts: 0 · Days: 0")
    page._sched_stats_label.setObjectName("ChipBadge")
    page.refresh_schedule_btn = QPushButton("Refresh Preview")
    page.refresh_schedule_btn.setObjectName("SecondaryButton")
    page.refresh_schedule_btn.setIcon(make_icon("refresh", "#CBD5E1", 13))
    page.refresh_schedule_btn.clicked.connect(page._refresh_schedule_preview)
    hdr.addWidget(ic)
    hdr.addWidget(ttl)
    hdr.addWidget(page._sched_stats_label)
    hdr.addStretch(1)
    hdr.addWidget(page.refresh_schedule_btn)
    lay.addLayout(hdr)

    page.schedule_table = _SchedulePreviewTable(0, 7)
    page.schedule_table.setObjectName("SchedulePreviewTable")
    page.schedule_table.setShowGrid(False)
    page.schedule_table.setAlternatingRowColors(True)
    page.schedule_table.verticalHeader().setVisible(False)
    page.schedule_table.verticalHeader().setDefaultSectionSize(60)
    page.schedule_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    page.schedule_table.setHorizontalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
    page.schedule_table.setHorizontalHeaderLabels(
        ["Video", "Channel", "Date", "Time", "Timezone", "Visibility", "Status"]
    )
    sh = page.schedule_table.horizontalHeader()
    sh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    sh.setMinimumSectionSize(52)
    sh.setStretchLastSection(False)
    sh.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
    page.schedule_table.setColumnWidth(0, 240)
    page.schedule_table.setColumnWidth(1, 148)
    page.schedule_table.setColumnWidth(2, 88)
    page.schedule_table.setColumnWidth(3, 56)
    page.schedule_table.setColumnWidth(4, 154)
    page.schedule_table.setColumnWidth(5, 78)
    page.schedule_table.setColumnWidth(6, 100)
    st_hdr = page.schedule_table.horizontalHeaderItem(6)
    if st_hdr is not None:
        st_hdr.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
    page.schedule_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    page.schedule_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
    page.schedule_table.setMinimumHeight(210)
    page.schedule_table.currentCellChanged.connect(page._on_schedule_row_selected)
    lay.addWidget(page.schedule_table, 1)

    # Manual Per-Row Schedule Override Controls
    man_box = QFrame()
    man_box.setObjectName("SubtleGroup")
    man_outer = QVBoxLayout(man_box)
    man_outer.setContentsMargins(10, 8, 10, 8)
    man_outer.setSpacing(6)
    man_lbl = QLabel("Manual Override (Selected Schedule Row)")
    man_lbl.setObjectName("FieldLabel")
    man_outer.addWidget(man_lbl)

    man_row = QHBoxLayout()
    man_row.setSpacing(8)
    tomorrow_man = QDate.currentDate().addDays(1)
    page.manual_sched_date = _ScheduleDateEdit(tomorrow_man)
    page.manual_sched_date.setMinimumWidth(210)
    page.manual_sched_date.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
    page._configure_schedule_date_edit(page.manual_sched_date, tomorrow_man)
    page.manual_sched_time = QTimeEdit(QTime(12, 0))
    page.manual_sched_time.setDisplayFormat("HH:mm")
    page.manual_sched_time.setMinimumWidth(96)
    page._protect_wheel(page.manual_sched_time)
    page.apply_manual_sched_btn = QPushButton("Set Date/Time")
    page.apply_manual_sched_btn.setObjectName("SecondaryButton")
    page.apply_manual_sched_btn.clicked.connect(page._apply_manual_schedule_override)
    page.clear_manual_sched_btn = QPushButton("Clear Override")
    page.clear_manual_sched_btn.setObjectName("GhostButton")
    page.clear_manual_sched_btn.clicked.connect(page._clear_manual_schedule_override)
    man_row.addWidget(page.manual_sched_date)
    man_row.addWidget(page.manual_sched_time)
    man_row.addWidget(page.apply_manual_sched_btn)
    man_row.addWidget(page.clear_manual_sched_btn)
    man_row.addStretch(1)
    man_outer.addLayout(man_row)
    lay.addWidget(man_box)

    page._sched_warning_label = QLabel("")
    page._sched_warning_label.setStyleSheet("color: #F16D75; font-size: 11px;")
    page._sched_warning_label.setWordWrap(True)
    lay.addWidget(page._sched_warning_label)
    return page.schedule_preview_card
