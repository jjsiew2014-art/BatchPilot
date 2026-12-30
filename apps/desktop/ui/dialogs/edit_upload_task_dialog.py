"""Dialogs for editing single or multiple queued upload tasks before Batch Upload."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from PySide6.QtCore import QDate, Qt, QTime
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from ui.components.quick_upload_controls import (
    _ScheduleDateEdit,
    make_video_thumb_placeholder_pixmap,
)
from ui.components.quick_upload_widgets import (
    OverrideBadge,
    format_file_size,
    make_field_group,
    make_icon,
    make_rounded_pixmap,
)
from ui.i18n import tr
from ui.styles.theme_manager import is_light_theme
from ytbs_workers.description.template_engine import DescriptionTemplateEngine
from ytbs_workers.scheduling.helpers import COMMON_IANA_TIMEZONES, detect_system_iana_timezone

MAX_YOUTUBE_TITLE_CHARS = 100
MAX_YOUTUBE_DESCRIPTION_CHARS = 5000
MAX_YOUTUBE_TAGS_CHARS = 500
MAX_THUMBNAIL_BYTES = 2 * 1024 * 1024


def _parse_tags_text(raw: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for part in str(raw or "").replace("\n", ",").split(","):
        tag = part.strip()
        if not tag:
            continue
        low = tag.lower()
        if low not in seen:
            seen.add(low)
            out.append(tag)
    return out


def _compute_tags_char_count(tags: list[str]) -> int:
    cleaned = [t.strip() for t in tags if t and t.strip()]
    return len(",".join(cleaned)) if cleaned else 0

_VISIBILITY_CHOICES: tuple[tuple[str, str], ...] = (
    ("Private", "private"),
    ("Unlisted", "unlisted"),
    ("Public", "public"),
    ("Scheduled", "scheduled"),
)

_AUDIENCE_CHOICES: tuple[tuple[str, str], ...] = (
    ("Not Made for Kids", "not_made_for_kids"),
    ("Made for Kids", "made_for_kids"),
    ("Unset (Ask in Studio)", "unset"),
)

_ALTERED_CONTENT_CHOICES: tuple[tuple[str, str], ...] = (
    ("Leave Unset (Studio Default)", "unset"),
    ("No — Not altered / synthetic", "no"),
    ("Yes — Contains altered / AI content", "yes"),
)

_CONFIRM_MODE_CHOICES: tuple[tuple[str, str], ...] = (
    ("Manual Confirmation (Review in Studio)", "manual_confirmation"),
    ("Automatic (Unattended Publish)", "automated_after_explicit_opt_in"),
)

_SUBTITLE_LANGUAGES: tuple[tuple[str, str], ...] = (
    ("Auto (Filename Hint / Unset)", ""),
    ("English (en)", "en"),
    ("Chinese (zh)", "zh"),
    ("Malay (ms)", "ms"),
    ("Spanish (es)", "es"),
    ("Japanese (ja)", "ja"),
    ("Korean (ko)", "ko"),
    ("Indonesian (id)", "id"),
    ("French (fr)", "fr"),
    ("German (de)", "de"),
)

_RESETTABLE_STAGES = frozenset({"failed", "requires_attention", "cancelled"})


def parse_json_string_list(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x or "").strip()]
    if not raw:
        return []
    try:
        parsed = json.loads(str(raw))
        if isinstance(parsed, list):
            return [str(x).strip() for x in parsed if str(x or "").strip()]
    except Exception:
        pass
    return []


def extract_task_playlists(task: dict[str, Any]) -> list[str]:
    pls = parse_json_string_list(task.get("playlist_names_json"))
    if not pls:
        single = str(task.get("playlist_name") or "").strip()
        if single:
            pls = [single]
    return pls


def _populate_combo(combo: QComboBox, choices: tuple[tuple[str, str], ...], current: str) -> None:
    combo.clear()
    for label, val in choices:
        combo.addItem(tr(label), val)
    idx = combo.findData(current)
    if idx >= 0:
        combo.setCurrentIndex(idx)


def _populate_timezone_combo(combo: QComboBox, current_tz: str) -> None:
    combo.clear()
    sys_tz = detect_system_iana_timezone()
    seen: set[str] = set()
    ordered: list[str] = []
    for candidate in (current_tz, sys_tz, "UTC", *COMMON_IANA_TIMEZONES):
        c = str(candidate or "").strip()
        if c and c not in seen:
            seen.add(c)
            ordered.append(c)
    for tz in ordered:
        lbl = f"{tz} ({tr('System')})" if tz == sys_tz else tz
        combo.addItem(lbl, tz)
    idx = combo.findData(current_tz or sys_tz)
    if idx >= 0:
        combo.setCurrentIndex(idx)


def _utc_iso_to_qdate_qtime(raw_utc: str | None, tz_name: str) -> tuple[QDate, QTime]:
    try:
        tz: Any = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        tz = datetime.now().astimezone().tzinfo or timezone.utc
    if raw_utc and str(raw_utc).strip():
        try:
            dt = datetime.fromisoformat(str(raw_utc).strip().replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            local_dt = dt.astimezone(tz)
            return QDate(local_dt.year, local_dt.month, local_dt.day), QTime(local_dt.hour, local_dt.minute)
        except Exception:
            pass
    default_dt = (datetime.now(timezone.utc) + timedelta(hours=2)).astimezone(tz).replace(second=0, microsecond=0)
    return QDate(default_dt.year, default_dt.month, default_dt.day), QTime(default_dt.hour, default_dt.minute)


def _qdate_qtime_to_utc_iso(d: QDate, t: QTime, tz_name: str) -> str:
    try:
        tz: Any = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        tz = datetime.now().astimezone().tzinfo or timezone.utc
    dt_local = datetime(d.year(), d.month(), d.day(), t.hour(), t.minute(), 0, tzinfo=tz)
    return dt_local.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _read_srt_preview(path: str, max_lines: int = 24) -> str:
    p = Path(path)
    if not p.is_file():
        return ""
    try:
        text = p.read_text(encoding="utf-8-sig", errors="replace")
        lines = text.splitlines()
        snippet = "\n".join(lines[:max_lines])
        if len(lines) > max_lines:
            snippet += f"\n… ({len(lines) - max_lines} more lines)"
        return snippet
    except Exception as exc:
        return f"Unable to read subtitle file: {exc}"


class EditUploadTaskDialog(QDialog):
    """Full 3-tab editor for modifying a single queued/failed/attention/cancelled task before batch upload."""

    def __init__(
        self,
        task: dict[str, Any],
        *,
        channels: list[dict[str, Any]] | None = None,
        core: Any = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("EditUploadTaskDialog")
        self.setModal(True)
        self._task = dict(task)
        self._channels = list(channels or [])
        self._core = core
        self._templates: list[dict[str, Any]] = []
        self._tag_templates: list[dict[str, Any]] = []
        self._thumbnail_policy: str = "optional"

        self._initial_thumb_path = str(
            task.get("thumbnail_file_path") or task.get("thumbnail_path") or ""
        ).strip()
        self._current_thumb_path = self._initial_thumb_path
        self._thumb_modified = False

        self._initial_srt_path = str(task.get("subtitle_file_path") or "").strip()
        self._current_srt_path = self._initial_srt_path
        self._srt_modified = False

        self._selected_playlists: list[str] = extract_task_playlists(task)
        self._known_channel_playlists: list[str] = []

        fn = str(task.get("video_filename") or task.get("title") or "")
        self.setWindowTitle(tr(f"Edit Queued Video — {fn}"))
        self.setMinimumSize(720, 620)
        self.resize(780, 680)

        self._build_ui()
        self._populate_initial_values()
        self._update_validation()

        # Load channel playlists, templates, tag templates & upload settings asynchronously
        self._load_channel_context(str(self.channel_combo.currentData() or task.get("channel_id") or ""))

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        light = is_light_theme()
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 1. Header Strip
        header = QFrame()
        header.setObjectName("ChDialogHeader")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(20, 14, 20, 14)
        hl.setSpacing(12)

        self._hdr_thumb = QLabel()
        self._hdr_thumb.setFixedSize(72, 40)
        self._hdr_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hdr_thumb.setStyleSheet("background: transparent; border: none;")
        hl.addWidget(self._hdr_thumb, 0, Qt.AlignmentFlag.AlignVCenter)

        title_col = QVBoxLayout()
        title_col.setSpacing(3)
        t_row = QHBoxLayout()
        t_row.setSpacing(8)
        ttl = QLabel(tr("Edit Queued Video"))
        ttl.setObjectName("DialogTitle")
        stage = str(self._task.get("upload_stage") or self._task.get("state") or "queued")
        st_tone = "error" if stage in ("failed", "requires_attention", "cancelled") else "custom"
        self._stage_badge = OverrideBadge(stage.replace("_", " ").title(), st_tone)
        t_row.addWidget(ttl)
        t_row.addWidget(self._stage_badge)
        t_row.addStretch(1)

        fn = str(self._task.get("video_filename") or "")
        vpath = str(self._task.get("video_file_path") or self._task.get("video_path") or "")
        vsize = int(self._task.get("video_file_size") or 0)
        meta_parts = [fn] if fn else []
        if vsize > 0:
            meta_parts.append(format_file_size(vsize))
        if vpath and not Path(vpath).is_file():
            meta_parts.append(tr("Local file missing!"))
        self._hdr_sub = QLabel(" · ".join(meta_parts))
        self._hdr_sub.setObjectName("MetaText")
        self._hdr_sub.setWordWrap(True)
        if vpath:
            self._hdr_sub.setToolTip(vpath)
        title_col.addLayout(t_row)
        title_col.addWidget(self._hdr_sub)
        hl.addLayout(title_col, 1)

        # Target Channel selector in header
        ch_box = QVBoxLayout()
        ch_box.setSpacing(3)
        ch_lbl = QLabel(tr("Target Channel"))
        ch_lbl.setObjectName("MetaText")
        self.channel_combo = QComboBox()
        self.channel_combo.setMinimumWidth(190)
        self.channel_combo.setMinimumHeight(32)
        has_draft = bool(str(self._task.get("youtube_video_id") or "").strip())
        cur_ch_id = str(self._task.get("channel_id") or "")
        cur_ch_name = str(self._task.get("channel_name") or cur_ch_id or "—")
        found_cur = False
        for ch in self._channels:
            cid = str(ch.get("id") or "")
            cname = str(ch.get("name") or cid)
            if not ch.get("is_enabled", True) and cid != cur_ch_id:
                continue
            self.channel_combo.addItem(cname, cid)
            if cid == cur_ch_id:
                found_cur = True
        if not found_cur and cur_ch_id:
            self.channel_combo.addItem(cur_ch_name, cur_ch_id)
        idx = self.channel_combo.findData(cur_ch_id)
        if idx >= 0:
            self.channel_combo.setCurrentIndex(idx)
        if has_draft:
            self.channel_combo.setEnabled(False)
            self.channel_combo.setToolTip(
                tr("Target channel cannot be changed after a YouTube Studio draft has already been created.")
            )
        else:
            self.channel_combo.currentIndexChanged.connect(self._on_channel_changed)
        ch_box.addWidget(ch_lbl)
        ch_box.addWidget(self.channel_combo)
        hl.addLayout(ch_box)
        root.addWidget(header)

        # 2. Segmented Tab Bar
        tab_strip = QFrame()
        tab_strip.setObjectName("EditTaskTabStrip")
        ts_lay = QHBoxLayout(tab_strip)
        ts_lay.setContentsMargins(20, 10, 20, 10)
        ts_lay.setSpacing(8)

        self._tab_btns: list[QPushButton] = []
        self._tab_icons = ["nav_template", "image", "clock"]
        for i, (lbl, ic_name) in enumerate(
            [
                ("Details && Metadata", "nav_template"),
                ("Media Assets", "image"),
                ("Publishing && Schedule", "clock"),
            ]
        ):
            btn = QPushButton(tr(lbl))
            btn.setObjectName("InspectorTabBtn")
            btn.setProperty("active", i == 0)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(32)
            btn.setIcon(make_icon(ic_name, "#FFFFFF" if i == 0 else ("#475569" if light else "#94A0B8"), 13))
            btn.clicked.connect(lambda _c=False, idx=i: self._set_tab(idx))
            ts_lay.addWidget(btn, 1)
            self._tab_btns.append(btn)
        root.addWidget(tab_strip)

        # 3. Scrollable Tab Stack
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        scroll_host = QWidget()
        scroll_host.setObjectName("EditTaskScrollHost")
        scroll_host.setMinimumWidth(0)
        sh_lay = QVBoxLayout(scroll_host)
        sh_lay.setContentsMargins(20, 14, 20, 16)
        sh_lay.setSpacing(12)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_details_tab())
        self._stack.addWidget(self._build_assets_tab())
        self._stack.addWidget(self._build_schedule_tab())
        sh_lay.addWidget(self._stack, 1)
        scroll.setWidget(scroll_host)
        root.addWidget(scroll, 1)

        # 4. Footer Bar
        footer = QFrame()
        footer.setObjectName("EditTaskFooter")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(20, 12, 20, 12)
        fl.setSpacing(10)

        self._status_lbl = QLabel("")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        fl.addWidget(self._status_lbl, 1)

        cancel_btn = QPushButton(tr("Cancel"))
        cancel_btn.setObjectName("SecondaryButton")
        cancel_btn.setFixedHeight(34)
        cancel_btn.clicked.connect(self.reject)

        self.save_btn = QPushButton(tr("Save Changes"))
        self.save_btn.setObjectName("PrimaryButton")
        self.save_btn.setFixedHeight(34)
        self.save_btn.clicked.connect(self.accept)

        fl.addWidget(cancel_btn)
        fl.addWidget(self.save_btn)
        root.addWidget(footer)

    def _build_details_tab(self) -> QWidget:
        w = QWidget()
        w.setObjectName("TransparentHost")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        # Title + Counter + Chinese script quick toggle
        title_tools = QHBoxLayout()
        title_tools.setContentsMargins(0, 0, 0, 0)
        title_tools.setSpacing(6)
        self._title_counter_lbl = QLabel(f"0 / {MAX_YOUTUBE_TITLE_CHARS}")
        self._title_counter_lbl.setObjectName("MetaText")
        self.zh_trad_btn = QPushButton(tr("繁"))
        self.zh_trad_btn.setObjectName("GhostButton")
        self.zh_trad_btn.setFixedHeight(24)
        self.zh_trad_btn.setMinimumWidth(28)
        self.zh_trad_btn.setToolTip(tr("Convert title & description to Traditional Chinese"))
        self.zh_trad_btn.clicked.connect(lambda: self._convert_zh("traditional"))
        self.zh_simp_btn = QPushButton(tr("简"))
        self.zh_simp_btn.setObjectName("GhostButton")
        self.zh_simp_btn.setFixedHeight(24)
        self.zh_simp_btn.setMinimumWidth(28)
        self.zh_simp_btn.setToolTip(tr("Convert title & description to Simplified Chinese"))
        self.zh_simp_btn.clicked.connect(lambda: self._convert_zh("simplified"))
        title_tools_host = QWidget()
        title_tools_host.setObjectName("TransparentHost")
        title_tools.addWidget(self.zh_trad_btn)
        title_tools.addWidget(self.zh_simp_btn)
        title_tools.addWidget(self._title_counter_lbl)
        title_tools_host.setLayout(title_tools)

        self.title_edit = QLineEdit()
        self.title_edit.setMaxLength(MAX_YOUTUBE_TITLE_CHARS)
        self.title_edit.setPlaceholderText(tr("YouTube video title…"))
        self.title_edit.textChanged.connect(self._update_validation)
        lay.addWidget(make_field_group(tr("YouTube Title"), self.title_edit, title_tools_host))

        # Description + Template Quick-Apply
        desc_card = QFrame()
        desc_card.setObjectName("SubtleGroup")
        dl = QVBoxLayout(desc_card)
        dl.setContentsMargins(12, 10, 12, 10)
        dl.setSpacing(8)

        d_hdr = QHBoxLayout()
        d_hdr.setSpacing(8)
        d_lbl = QLabel(tr("Description"))
        d_lbl.setObjectName("FieldLabel")
        self._desc_counter_lbl = QLabel(f"0 / {MAX_YOUTUBE_DESCRIPTION_CHARS}")
        self._desc_counter_lbl.setObjectName("MetaText")
        d_hdr.addWidget(d_lbl)
        d_hdr.addStretch(1)
        d_hdr.addWidget(self._desc_counter_lbl)
        dl.addLayout(d_hdr)

        tpl_row = QHBoxLayout()
        tpl_row.setSpacing(6)
        self.desc_tpl_combo = QComboBox()
        self.desc_tpl_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.desc_tpl_combo.setMinimumContentsLength(16)
        self.desc_tpl_combo.addItem(tr("Apply Description Template…"), "")
        self.apply_desc_tpl_btn = QPushButton(tr("Apply Template"))
        self.apply_desc_tpl_btn.setObjectName("SecondaryButton")
        self.apply_desc_tpl_btn.setFixedHeight(32)
        self.apply_desc_tpl_btn.setEnabled(False)
        self.apply_desc_tpl_btn.clicked.connect(self._apply_selected_desc_template)
        self.desc_tpl_combo.currentIndexChanged.connect(
            lambda _i: self.apply_desc_tpl_btn.setEnabled(bool(self.desc_tpl_combo.currentData()))
        )
        tpl_row.addWidget(self.desc_tpl_combo, 1)
        tpl_row.addWidget(self.apply_desc_tpl_btn)
        dl.addLayout(tpl_row)

        self.desc_edit = QPlainTextEdit()
        self.desc_edit.setPlaceholderText(tr("Video description (optional, up to 5,000 characters)…"))
        self.desc_edit.setMinimumHeight(120)
        self.desc_edit.setMaximumHeight(180)
        self.desc_edit.textChanged.connect(self._update_validation)
        dl.addWidget(self.desc_edit)
        lay.addWidget(desc_card)

        # Tags + Tag Template
        tags_card = QFrame()
        tags_card.setObjectName("SubtleGroup")
        tgl = QVBoxLayout(tags_card)
        tgl.setContentsMargins(12, 10, 12, 10)
        tgl.setSpacing(8)

        tg_hdr = QHBoxLayout()
        tg_hdr.setSpacing(8)
        tg_lbl = QLabel(tr("Tags"))
        tg_lbl.setObjectName("FieldLabel")
        self._tags_counter_lbl = QLabel(f"0 / {MAX_YOUTUBE_TAGS_CHARS}")
        self._tags_counter_lbl.setObjectName("MetaText")
        tg_hdr.addWidget(tg_lbl)
        tg_hdr.addStretch(1)
        tg_hdr.addWidget(self._tags_counter_lbl)
        tgl.addLayout(tg_hdr)

        self.tags_edit = QLineEdit()
        self.tags_edit.setPlaceholderText(tr("Comma-separated tags (e.g., tutorial, 4k, ambient)…"))
        self.tags_edit.textChanged.connect(self._update_validation)
        tgl.addWidget(self.tags_edit)

        tt_row = QHBoxLayout()
        tt_row.setSpacing(6)
        self.tag_tpl_combo = QComboBox()
        self.tag_tpl_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.tag_tpl_combo.setMinimumContentsLength(16)
        self.tag_tpl_combo.addItem(tr("Append Tag Template…"), "")
        self.apply_tag_tpl_btn = QPushButton(tr("Append"))
        self.apply_tag_tpl_btn.setObjectName("SecondaryButton")
        self.apply_tag_tpl_btn.setFixedHeight(32)
        self.apply_tag_tpl_btn.setEnabled(False)
        self.apply_tag_tpl_btn.clicked.connect(self._append_selected_tag_template)
        self.tag_tpl_combo.currentIndexChanged.connect(
            lambda _i: self.apply_tag_tpl_btn.setEnabled(bool(self.tag_tpl_combo.currentData()))
        )
        tt_row.addWidget(self.tag_tpl_combo, 1)
        tt_row.addWidget(self.apply_tag_tpl_btn)
        tgl.addLayout(tt_row)
        lay.addWidget(tags_card)

        # Playlists Multi-Select
        pl_card = QFrame()
        pl_card.setObjectName("SubtleGroup")
        pll = QVBoxLayout(pl_card)
        pll.setContentsMargins(12, 10, 12, 10)
        pll.setSpacing(8)

        pl_hdr = QHBoxLayout()
        pl_lbl = QLabel(tr("Playlists"))
        pl_lbl.setObjectName("FieldLabel")
        self._pl_count_lbl = QLabel(tr("0 selected"))
        self._pl_count_lbl.setObjectName("MetaText")
        pl_hdr.addWidget(pl_lbl)
        pl_hdr.addStretch(1)
        pl_hdr.addWidget(self._pl_count_lbl)
        pll.addLayout(pl_hdr)

        self.playlists_list = QListWidget()
        self.playlists_list.setObjectName("EditTaskPlaylistList")
        self.playlists_list.setMinimumHeight(88)
        self.playlists_list.setMaximumHeight(130)
        self.playlists_list.itemChanged.connect(self._sync_playlist_count_label)
        pll.addWidget(self.playlists_list)

        pl_add = QHBoxLayout()
        pl_add.setSpacing(6)
        self.custom_playlist_edit = QLineEdit()
        self.custom_playlist_edit.setPlaceholderText(tr("Add playlist name…"))
        self.custom_playlist_edit.returnPressed.connect(self._add_custom_playlist)
        self.add_playlist_btn = QPushButton(tr("Add"))
        self.add_playlist_btn.setObjectName("SecondaryButton")
        self.add_playlist_btn.setFixedHeight(32)
        self.add_playlist_btn.clicked.connect(self._add_custom_playlist)
        pl_add.addWidget(self.custom_playlist_edit, 1)
        pl_add.addWidget(self.add_playlist_btn)
        pll.addLayout(pl_add)
        lay.addWidget(pl_card)

        # Audience & Altered Content
        aud_grid = QGridLayout()
        aud_grid.setContentsMargins(0, 0, 0, 0)
        aud_grid.setHorizontalSpacing(12)
        self.audience_combo = QComboBox()
        _populate_combo(self.audience_combo, _AUDIENCE_CHOICES, "not_made_for_kids")
        self.altered_combo = QComboBox()
        _populate_combo(self.altered_combo, _ALTERED_CONTENT_CHOICES, "unset")
        aud_grid.addWidget(make_field_group(tr("Audience (COPPA)"), self.audience_combo), 0, 0)
        aud_grid.addWidget(make_field_group(tr("Altered Content (AI Disclosure)"), self.altered_combo), 0, 1)
        lay.addLayout(aud_grid)

        lay.addStretch(1)
        return w

    def _build_assets_tab(self) -> QWidget:
        w = QWidget()
        w.setObjectName("TransparentHost")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        # Custom Thumbnail Card
        thumb_card = QFrame()
        thumb_card.setObjectName("SubtleGroup")
        tl = QVBoxLayout(thumb_card)
        tl.setContentsMargins(14, 12, 14, 12)
        tl.setSpacing(10)

        t_hdr = QHBoxLayout()
        t_lbl = QLabel(tr("Custom Thumbnail"))
        t_lbl.setObjectName("FieldLabel")
        self._thumb_policy_lbl = QLabel("")
        self._thumb_policy_lbl.setObjectName("MetaText")
        t_hdr.addWidget(t_lbl)
        t_hdr.addStretch(1)
        t_hdr.addWidget(self._thumb_policy_lbl)
        tl.addLayout(t_hdr)

        t_body = QHBoxLayout()
        t_body.setSpacing(14)

        self._thumb_preview_lbl = QLabel(tr("No Thumbnail"))
        self._thumb_preview_lbl.setObjectName("EditTaskThumbPreview")
        self._thumb_preview_lbl.setFixedSize(240, 135)
        self._thumb_preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        t_body.addWidget(self._thumb_preview_lbl)

        t_info = QVBoxLayout()
        t_info.setSpacing(8)
        self._thumb_meta_lbl = QLabel(tr("No custom thumbnail assigned"))
        self._thumb_meta_lbl.setObjectName("MetaText")
        self._thumb_meta_lbl.setWordWrap(True)
        t_info.addWidget(self._thumb_meta_lbl)

        t_btns = QHBoxLayout()
        t_btns.setSpacing(8)
        fg = "#475569" if is_light_theme() else "#CBD5E1"
        self.replace_thumb_btn = QPushButton(tr("Replace Thumbnail…"))
        self.replace_thumb_btn.setObjectName("SecondaryButton")
        self.replace_thumb_btn.setIcon(make_icon("image", fg, 13))
        self.replace_thumb_btn.clicked.connect(self._choose_thumbnail)

        self.clear_thumb_btn = QPushButton(tr("Clear Thumbnail"))
        self.clear_thumb_btn.setObjectName("SecondaryButton")
        self.clear_thumb_btn.clicked.connect(self._clear_thumbnail)
        t_btns.addWidget(self.replace_thumb_btn)
        t_btns.addWidget(self.clear_thumb_btn)
        t_btns.addStretch(1)
        t_info.addLayout(t_btns)

        hint = QLabel(
            tr("Supported formats: JPG, PNG, WEBP up to 2 MiB (16:9 recommended). YouTube Shorts skip custom thumbnails automatically.")
        )
        hint.setObjectName("MetaText")
        hint.setWordWrap(True)
        t_info.addWidget(hint)
        t_info.addStretch(1)
        t_body.addLayout(t_info, 1)
        tl.addLayout(t_body)
        lay.addWidget(thumb_card)

        # Subtitles (.srt) Card
        srt_card = QFrame()
        srt_card.setObjectName("SubtleGroup")
        sl = QVBoxLayout(srt_card)
        sl.setContentsMargins(14, 12, 14, 12)
        sl.setSpacing(10)

        s_hdr = QHBoxLayout()
        s_lbl = QLabel(tr("Subtitles (.srt)"))
        s_lbl.setObjectName("FieldLabel")
        self.srt_enabled_cb = QCheckBox(tr("Upload SRT subtitle"))
        self.srt_enabled_cb.toggled.connect(self._update_validation)
        s_hdr.addWidget(s_lbl)
        s_hdr.addStretch(1)
        s_hdr.addWidget(self.srt_enabled_cb)
        sl.addLayout(s_hdr)

        s_row = QHBoxLayout()
        s_row.setSpacing(6)
        self.srt_path_edit = QLineEdit()
        self.srt_path_edit.setReadOnly(True)
        self.srt_path_edit.setPlaceholderText(tr("No .srt file selected…"))
        self.choose_srt_btn = QPushButton(tr("Choose .srt…"))
        self.choose_srt_btn.setObjectName("SecondaryButton")
        self.choose_srt_btn.setIcon(make_icon("subtitles", fg, 13))
        self.choose_srt_btn.clicked.connect(self._choose_srt)
        self.clear_srt_btn = QPushButton(tr("Clear"))
        self.clear_srt_btn.setObjectName("SecondaryButton")
        self.clear_srt_btn.clicked.connect(self._clear_srt)
        s_row.addWidget(self.srt_path_edit, 1)
        s_row.addWidget(self.choose_srt_btn)
        s_row.addWidget(self.clear_srt_btn)
        sl.addLayout(s_row)

        self.srt_lang_combo = QComboBox()
        _populate_combo(self.srt_lang_combo, _SUBTITLE_LANGUAGES, "")
        sl.addWidget(make_field_group(tr("Subtitle Language"), self.srt_lang_combo))

        self.srt_preview_edit = QPlainTextEdit()
        self.srt_preview_edit.setObjectName("SrtPreviewEdit")
        self.srt_preview_edit.setReadOnly(True)
        self.srt_preview_edit.setMinimumHeight(110)
        self.srt_preview_edit.setMaximumHeight(160)
        self.srt_preview_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        sl.addWidget(self.srt_preview_edit)
        lay.addWidget(srt_card)

        lay.addStretch(1)
        return w

    def _build_schedule_tab(self) -> QWidget:
        w = QWidget()
        w.setObjectName("TransparentHost")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        # Visibility & Schedule Card
        vis_card = QFrame()
        vis_card.setObjectName("SubtleGroup")
        vl = QVBoxLayout(vis_card)
        vl.setContentsMargins(14, 12, 14, 12)
        vl.setSpacing(10)

        self.visibility_combo = QComboBox()
        _populate_combo(self.visibility_combo, _VISIBILITY_CHOICES, "private")
        self.visibility_combo.currentIndexChanged.connect(self._on_visibility_changed)
        vl.addWidget(make_field_group(tr("Visibility"), self.visibility_combo))

        self._schedule_box = QWidget()
        self._schedule_box.setObjectName("TransparentHost")
        sb_lay = QVBoxLayout(self._schedule_box)
        sb_lay.setContentsMargins(0, 4, 0, 0)
        sb_lay.setSpacing(10)

        sched_grid = QGridLayout()
        sched_grid.setContentsMargins(0, 0, 0, 0)
        sched_grid.setHorizontalSpacing(10)
        sched_grid.setVerticalSpacing(8)

        self.sched_date_edit = _ScheduleDateEdit(QDate.currentDate())
        self.sched_date_edit.setCalendarPopup(True)
        self.sched_date_edit.setDisplayFormat("yyyy-MM-dd")
        self.sched_date_edit.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.sched_date_edit.dateChanged.connect(self._update_validation)
        sched_grid.addWidget(make_field_group(tr("Publish Date"), self.sched_date_edit), 0, 0)

        self.sched_time_edit = QTimeEdit(QTime(10, 0))
        self.sched_time_edit.setDisplayFormat("HH:mm")
        self.sched_time_edit.timeChanged.connect(self._update_validation)
        sched_grid.addWidget(make_field_group(tr("Publish Time"), self.sched_time_edit), 0, 1)

        self.sched_tz_combo = QComboBox()
        self.sched_tz_combo.currentIndexChanged.connect(self._update_validation)
        sched_grid.addWidget(make_field_group(tr("Timezone"), self.sched_tz_combo), 0, 2)
        sched_grid.setColumnStretch(0, 2)
        sched_grid.setColumnStretch(1, 1)
        sched_grid.setColumnStretch(2, 3)
        sb_lay.addLayout(sched_grid)

        self.premiere_cb = QCheckBox(tr("Set as YouTube Premiere"))
        sb_lay.addWidget(self.premiere_cb)
        vl.addWidget(self._schedule_box)
        lay.addWidget(vis_card)

        # Confirmation Mode Card
        conf_card = QFrame()
        conf_card.setObjectName("SubtleGroup")
        cl = QVBoxLayout(conf_card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(8)
        self.confirm_mode_combo = QComboBox()
        _populate_combo(self.confirm_mode_combo, _CONFIRM_MODE_CHOICES, "manual_confirmation")
        cl.addWidget(make_field_group(tr("Publish Confirmation Mode"), self.confirm_mode_combo))
        conf_note = QLabel(
            tr("Manual Confirmation pauses in YouTube Studio before clicking Publish; Automatic completes publishing unattended.")
        )
        conf_note.setObjectName("MetaText")
        conf_note.setWordWrap(True)
        cl.addWidget(conf_note)
        lay.addWidget(conf_card)

        # Auto-Upload info box (if configured on task)
        self._auto_info_box = QFrame()
        self._auto_info_box.setObjectName("AutoUploadWarnBox")
        ai_lay = QVBoxLayout(self._auto_info_box)
        ai_lay.setContentsMargins(12, 9, 12, 9)
        self._auto_info_lbl = QLabel("")
        self._auto_info_lbl.setObjectName("AutoUploadWarnTitle")
        self._auto_info_lbl.setWordWrap(True)
        ai_lay.addWidget(self._auto_info_lbl)
        self._auto_info_box.setVisible(False)
        lay.addWidget(self._auto_info_box)

        # Reset Failed/Attention/Cancelled to Queued
        stage = str(self._task.get("upload_stage") or "queued").lower()
        self.reset_queued_cb = QCheckBox(
            tr("Reset this task back to Queued so it can run in Batch Upload")
        )
        self.reset_queued_cb.setChecked(stage in _RESETTABLE_STAGES)
        self.reset_queued_cb.setVisible(stage in _RESETTABLE_STAGES)
        lay.addWidget(self.reset_queued_cb)

        lay.addStretch(1)
        return w

    # ------------------------------------------------------------------
    # Data Hydration & Async Channel Context
    # ------------------------------------------------------------------
    def _populate_initial_values(self) -> None:
        t = self._task
        self.title_edit.setText(str(t.get("title") or t.get("video_filename") or ""))
        self.desc_edit.setPlainText(str(t.get("description") or ""))

        tags = parse_json_string_list(t.get("tags_json"))
        self.tags_edit.setText(", ".join(tags))

        self._rebuild_playlists_widget(self._selected_playlists)

        _populate_combo(
            self.audience_combo,
            _AUDIENCE_CHOICES,
            str(t.get("audience_setting") or "not_made_for_kids"),
        )
        _populate_combo(
            self.altered_combo,
            _ALTERED_CONTENT_CHOICES,
            str(t.get("altered_content") or "unset"),
        )

        # Thumbnail
        self._refresh_thumbnail_preview()

        # Subtitles
        self.srt_path_edit.setText(self._current_srt_path)
        self.srt_enabled_cb.setChecked(bool(t.get("subtitle_enabled")) and bool(self._current_srt_path))
        self.clear_srt_btn.setEnabled(bool(self._current_srt_path))
        _populate_combo(
            self.srt_lang_combo,
            _SUBTITLE_LANGUAGES,
            str(t.get("subtitle_language") or ""),
        )
        self._refresh_srt_preview()

        # Visibility & Schedule
        vis = str(t.get("visibility") or "private").lower()
        _populate_combo(self.visibility_combo, _VISIBILITY_CHOICES, vis)
        tz_name = str(t.get("scheduled_timezone") or "").strip() or detect_system_iana_timezone()
        _populate_timezone_combo(self.sched_tz_combo, tz_name)
        qdate, qtime = _utc_iso_to_qdate_qtime(
            t.get("scheduled_publish_utc") or t.get("scheduled_at"),
            tz_name,
        )
        self.sched_date_edit.setDate(qdate)
        self.sched_time_edit.setTime(qtime)
        self.premiere_cb.setChecked(bool(t.get("set_as_premiere")) and vis == "scheduled")
        self._on_visibility_changed()

        _populate_combo(
            self.confirm_mode_combo,
            _CONFIRM_MODE_CHOICES,
            str(t.get("confirmation_mode") or "manual_confirmation"),
        )

        # Auto-upload info
        if t.get("auto_upload_enabled") and t.get("auto_upload_at_utc"):
            raw_auto = str(t.get("auto_upload_at_utc") or "")
            try:
                adt = datetime.fromisoformat(raw_auto.replace("Z", "+00:00"))
                if adt.tzinfo is None:
                    adt = adt.replace(tzinfo=timezone.utc)
                local_txt = adt.astimezone().strftime("%Y-%m-%d %H:%M")
            except Exception:
                local_txt = raw_auto[:16].replace("T", " ")
            self._auto_info_lbl.setText(
                tr(
                    f"Auto-Upload Start Time is set to {local_txt}. If scheduling YouTube publication, keep it at least 15 minutes after Auto-Upload."
                )
            )
            self._auto_info_box.setVisible(True)

    def _load_channel_context(self, channel_id: str) -> None:
        if not channel_id or self._core is None or not hasattr(self._core, "call_async"):
            return

        def _on_ctx(res: dict[str, Any]) -> None:
            try:
                _ = self.isVisible()
            except RuntimeError:
                return
            data = res or {}
            settings = data.get("upload_settings") or {}
            self._thumbnail_policy = str(settings.get("thumbnail_policy") or "optional").lower()
            self._thumb_policy_lbl.setText(
                tr("Channel policy: Required") if self._thumbnail_policy == "required" else tr("Channel policy: Optional")
            )

            # Playlists
            pl_names: list[str] = []
            for p in data.get("playlists") or []:
                name = str(p.get("title") or "").strip()
                if name:
                    pl_names.append(name)
            self._known_channel_playlists = pl_names
            current_checked = self._checked_playlists()
            self._rebuild_playlists_widget(current_checked)

            # Description Templates
            self._templates = list(data.get("templates") or [])
            self.desc_tpl_combo.blockSignals(True)
            self.desc_tpl_combo.clear()
            self.desc_tpl_combo.addItem(tr("Apply Description Template…"), "")
            for tpl in self._templates:
                tid = str(tpl.get("id") or "")
                tname = str(tpl.get("name") or tid)
                if tid:
                    self.desc_tpl_combo.addItem(tname, tid)
            self.desc_tpl_combo.blockSignals(False)
            self.apply_desc_tpl_btn.setEnabled(False)

            # Tag Templates
            self._tag_templates = list(data.get("tag_templates") or [])
            self.tag_tpl_combo.blockSignals(True)
            self.tag_tpl_combo.clear()
            self.tag_tpl_combo.addItem(tr("Append Tag Template…"), "")
            for tt in self._tag_templates:
                ttid = str(tt.get("id") or "")
                ttname = str(tt.get("name") or ttid)
                if ttid:
                    self.tag_tpl_combo.addItem(ttname, ttid)
            self.tag_tpl_combo.blockSignals(False)
            self.apply_tag_tpl_btn.setEnabled(False)
            self._update_validation()

        self._core.call_async(
            "GET_CHANNEL_QUICK_CONTEXT",
            {"channel_id": channel_id},
            on_success=_on_ctx,
            on_error=lambda _e: None,
        )

    def _on_channel_changed(self) -> None:
        cid = str(self.channel_combo.currentData() or "")
        if cid:
            self._load_channel_context(cid)
        self._update_validation()

    # ------------------------------------------------------------------
    # Tab & Field Handlers
    # ------------------------------------------------------------------
    def _set_tab(self, index: int) -> None:
        self._stack.setCurrentIndex(index)
        light = is_light_theme()
        for i, btn in enumerate(self._tab_btns):
            active = i == index
            btn.setProperty("active", active)
            btn.setIcon(
                make_icon(
                    self._tab_icons[i],
                    "#FFFFFF" if active else ("#475569" if light else "#94A0B8"),
                    13,
                )
            )
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _convert_zh(self, target: str) -> None:
        from ui.pages.quick_upload_helpers import convert_chinese_script

        self.title_edit.setText(convert_chinese_script(self.title_edit.text(), target))
        self.desc_edit.setPlainText(convert_chinese_script(self.desc_edit.toPlainText(), target))

    def _apply_selected_desc_template(self) -> None:
        from ui.pages.quick_upload_helpers import render_quick_template

        tid = str(self.desc_tpl_combo.currentData() or "")
        tpl = next((x for x in self._templates if str(x.get("id") or "") == tid), None)
        if not tpl:
            return
        content = str(tpl.get("content") or tpl.get("body") or "")
        if not content:
            return
        rendered, err = render_quick_template(
            DescriptionTemplateEngine(),
            content,
            title=self.title_edit.text().strip() or str(self._task.get("video_filename") or ""),
            filename=str(self._task.get("video_filename") or ""),
            channel_name=self.channel_combo.currentText(),
            caption="",
            srt="",
        )
        if err:
            self._status_lbl.setText(str(err))
            return
        self.desc_edit.setPlainText(rendered)

    def _append_selected_tag_template(self) -> None:
        ttid = str(self.tag_tpl_combo.currentData() or "")
        tt = next((x for x in self._tag_templates if str(x.get("id") or "") == ttid), None)
        if not tt:
            return
        tpl_tags = parse_json_string_list(tt.get("tags_json") or tt.get("tags"))
        if not tpl_tags:
            return
        cur = _parse_tags_text(self.tags_edit.text())
        merged = _parse_tags_text(",".join([*cur, *tpl_tags]))
        self.tags_edit.setText(", ".join(merged))

    def _rebuild_playlists_widget(self, selected: list[str]) -> None:
        sel_low = {s.lower() for s in selected}
        merged: list[str] = []
        seen: set[str] = set()
        for name in [*self._known_channel_playlists, *selected]:
            n = name.strip()
            if n and n.lower() not in seen:
                seen.add(n.lower())
                merged.append(n)
        self.playlists_list.blockSignals(True)
        self.playlists_list.clear()
        for name in merged:
            it = QListWidgetItem(name)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(
                Qt.CheckState.Checked if name.lower() in sel_low else Qt.CheckState.Unchecked
            )
            self.playlists_list.addItem(it)
        self.playlists_list.blockSignals(False)
        self._sync_playlist_count_label()

    def _checked_playlists(self) -> list[str]:
        out: list[str] = []
        for i in range(self.playlists_list.count()):
            it = self.playlists_list.item(i)
            if it is not None and it.checkState() == Qt.CheckState.Checked:
                txt = it.text().strip()
                if txt:
                    out.append(txt)
        return out

    def _add_custom_playlist(self) -> None:
        name = self.custom_playlist_edit.text().strip()
        if not name:
            return
        self.custom_playlist_edit.clear()
        for i in range(self.playlists_list.count()):
            it = self.playlists_list.item(i)
            if it is not None and it.text().strip().lower() == name.lower():
                it.setCheckState(Qt.CheckState.Checked)
                self._sync_playlist_count_label()
                return
        it = QListWidgetItem(name)
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        it.setCheckState(Qt.CheckState.Checked)
        self.playlists_list.addItem(it)
        self._sync_playlist_count_label()

    def _sync_playlist_count_label(self) -> None:
        cnt = len(self._checked_playlists())
        self._pl_count_lbl.setText(tr(f"{cnt} selected"))

    def _choose_thumbnail(self) -> None:
        start_dir = str(Path(self._current_thumb_path).parent) if self._current_thumb_path else ""
        if not start_dir:
            vpath = str(self._task.get("video_file_path") or self._task.get("video_path") or "")
            if vpath:
                start_dir = str(Path(vpath).parent)
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("Select Custom Thumbnail"),
            start_dir,
            tr("Image Files (*.jpg *.jpeg *.png *.webp)"),
        )
        if not path:
            return
        self._current_thumb_path = path
        self._thumb_modified = True
        self._refresh_thumbnail_preview()
        self._update_validation()

    def _clear_thumbnail(self) -> None:
        self._current_thumb_path = ""
        self._thumb_modified = True
        self._refresh_thumbnail_preview()
        self._update_validation()

    def _refresh_thumbnail_preview(self) -> None:
        tp = self._current_thumb_path
        if tp and Path(tp).is_file():
            pm = QPixmap(tp)
            if not pm.isNull():
                self._thumb_preview_lbl.setPixmap(make_rounded_pixmap(pm, 240, 135, 8.0))
                self._hdr_thumb.setPixmap(make_rounded_pixmap(pm, 72, 40, 5.0))
            else:
                self._thumb_preview_lbl.setPixmap(make_video_thumb_placeholder_pixmap(240, 135))
                self._hdr_thumb.setPixmap(make_video_thumb_placeholder_pixmap(72, 40))
            size_b = Path(tp).stat().st_size
            dims = f"{pm.width()}×{pm.height()}" if not pm.isNull() else ""
            meta = f"{Path(tp).name} · {format_file_size(size_b)}"
            if dims:
                meta += f" · {dims}"
            self._thumb_meta_lbl.setText(meta)
            self._thumb_meta_lbl.setToolTip(tp)
            self.clear_thumb_btn.setEnabled(True)
        else:
            self._thumb_preview_lbl.setPixmap(make_video_thumb_placeholder_pixmap(240, 135))
            self._hdr_thumb.setPixmap(make_video_thumb_placeholder_pixmap(72, 40))
            if tp:
                self._thumb_meta_lbl.setText(tr(f"Missing file: {tp}"))
                self.clear_thumb_btn.setEnabled(True)
            else:
                self._thumb_meta_lbl.setText(tr("No custom thumbnail assigned"))
                self.clear_thumb_btn.setEnabled(False)

    def _choose_srt(self) -> None:
        start_dir = str(Path(self._current_srt_path).parent) if self._current_srt_path else ""
        if not start_dir:
            vpath = str(self._task.get("video_file_path") or self._task.get("video_path") or "")
            if vpath:
                start_dir = str(Path(vpath).parent)
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("Select SRT Subtitle File"),
            start_dir,
            tr("SubRip Subtitles (*.srt)"),
        )
        if not path:
            return
        self._current_srt_path = path
        self._srt_modified = True
        self.srt_path_edit.setText(path)
        self.srt_enabled_cb.setChecked(True)
        self.clear_srt_btn.setEnabled(True)
        self._refresh_srt_preview()
        self._update_validation()

    def _clear_srt(self) -> None:
        self._current_srt_path = ""
        self._srt_modified = True
        self.srt_path_edit.clear()
        self.srt_enabled_cb.setChecked(False)
        self.clear_srt_btn.setEnabled(False)
        self._refresh_srt_preview()
        self._update_validation()

    def _refresh_srt_preview(self) -> None:
        if self._current_srt_path:
            self.srt_preview_edit.setPlainText(_read_srt_preview(self._current_srt_path))
        else:
            self.srt_preview_edit.setPlainText("")

    def _on_visibility_changed(self) -> None:
        is_sched = str(self.visibility_combo.currentData() or "") == "scheduled"
        self._schedule_box.setVisible(is_sched)
        if not is_sched:
            self.premiere_cb.setChecked(False)
        self._update_validation()

    # ------------------------------------------------------------------
    # Validation & Payload Construction
    # ------------------------------------------------------------------
    def _update_validation(self, *_args) -> None:
        light = is_light_theme()
        title = self.title_edit.text().strip()
        desc = self.desc_edit.toPlainText()
        tags = _parse_tags_text(self.tags_edit.text())
        tags_len = _compute_tags_char_count(tags)

        self._title_counter_lbl.setText(f"{len(title)} / {MAX_YOUTUBE_TITLE_CHARS}")
        self._desc_counter_lbl.setText(f"{len(desc)} / {MAX_YOUTUBE_DESCRIPTION_CHARS}")
        self._tags_counter_lbl.setText(f"{tags_len} / {MAX_YOUTUBE_TAGS_CHARS}")

        err_msg = ""
        if not title:
            err_msg = tr("Video title cannot be empty.")
        elif len(title) > MAX_YOUTUBE_TITLE_CHARS:
            err_msg = tr(f"Title exceeds {MAX_YOUTUBE_TITLE_CHARS} characters.")
        elif len(desc) > MAX_YOUTUBE_DESCRIPTION_CHARS:
            err_msg = tr(f"Description exceeds {MAX_YOUTUBE_DESCRIPTION_CHARS} characters.")
        elif tags_len > MAX_YOUTUBE_TAGS_CHARS:
            err_msg = tr(f"Tags exceed YouTube's {MAX_YOUTUBE_TAGS_CHARS}-character limit ({tags_len} chars).")
        elif self._current_thumb_path:
            tp = Path(self._current_thumb_path)
            if not tp.is_file():
                err_msg = tr("Selected thumbnail file does not exist on disk.")
            elif tp.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
                err_msg = tr("Thumbnail must be JPG, PNG, or WEBP.")
            elif tp.stat().st_size > MAX_THUMBNAIL_BYTES:
                err_msg = tr("Thumbnail exceeds YouTube's 2 MiB size limit.")
        elif self._thumb_modified and not self._current_thumb_path and self._thumbnail_policy == "required" and not self._task.get("is_simulated"):
            err_msg = tr("This channel requires a custom thumbnail; please choose an image.")

        if not err_msg and self.srt_enabled_cb.isChecked():
            if not self._current_srt_path:
                err_msg = tr("Select an .srt file or uncheck 'Upload SRT subtitle'.")
            elif not Path(self._current_srt_path).is_file():
                err_msg = tr("Selected subtitle file does not exist on disk.")

        if not err_msg and str(self.visibility_combo.currentData() or "") == "scheduled":
            tz_name = str(self.sched_tz_combo.currentData() or "UTC")
            try:
                sched_iso = _qdate_qtime_to_utc_iso(
                    self.sched_date_edit.date(), self.sched_time_edit.time(), tz_name
                )
                sched_dt = datetime.fromisoformat(sched_iso.replace("Z", "+00:00"))
                if self._task.get("auto_upload_enabled") and self._task.get("auto_upload_at_utc"):
                    auto_dt = datetime.fromisoformat(
                        str(self._task["auto_upload_at_utc"]).replace("Z", "+00:00")
                    )
                    if auto_dt.tzinfo is None:
                        auto_dt = auto_dt.replace(tzinfo=timezone.utc)
                    if sched_dt < auto_dt + timedelta(minutes=15):
                        err_msg = tr(
                            "YouTube scheduled publish time must be at least 15 minutes after the task's Auto-Upload Start Time."
                        )
            except Exception:
                err_msg = tr("Select a valid scheduled publish date and time.")

        if err_msg:
            self._status_lbl.setText(err_msg)
            self._status_lbl.setStyleSheet(
                f"font-size: 11px; color: {'#DC2626' if light else '#F16D75'}; background: transparent;"
            )
            self.save_btn.setEnabled(False)
        else:
            self._status_lbl.setText(tr("Changes apply immediately before Batch Upload runs."))
            self._status_lbl.setStyleSheet(
                f"font-size: 11px; color: {'#475569' if light else '#94A3B8'}; background: transparent;"
            )
            self.save_btn.setEnabled(True)

    def payload(self) -> dict[str, Any]:
        vis = str(self.visibility_combo.currentData() or "private")
        tz_name = str(self.sched_tz_combo.currentData() or detect_system_iana_timezone() or "UTC")
        sched_utc: str | None = None
        if vis == "scheduled":
            sched_utc = _qdate_qtime_to_utc_iso(
                self.sched_date_edit.date(), self.sched_time_edit.time(), tz_name
            )

        out: dict[str, Any] = {
            "task_id": str(self._task.get("id") or ""),
            "title": self.title_edit.text().strip(),
            "description": self.desc_edit.toPlainText(),
            "visibility": vis,
            "scheduled_timezone": tz_name,
            "set_as_premiere": bool(self.premiere_cb.isChecked()) if vis == "scheduled" else False,
            "audience_setting": str(self.audience_combo.currentData() or "not_made_for_kids"),
            "altered_content": str(self.altered_combo.currentData() or "unset"),
            "tags": _parse_tags_text(self.tags_edit.text()),
            "playlist_names": self._checked_playlists(),
            "confirmation_mode": str(self.confirm_mode_combo.currentData() or "manual_confirmation"),
            "subtitle_language": str(self.srt_lang_combo.currentData() or ""),
            "subtitle_enabled": bool(self.srt_enabled_cb.isChecked()) and bool(self._current_srt_path),
            "reset_to_queued": bool(
                not self.reset_queued_cb.isHidden() and self.reset_queued_cb.isChecked()
            ),
        }
        if vis == "scheduled" and sched_utc:
            out["scheduled_publish_utc"] = sched_utc
        else:
            out["scheduled_publish_utc"] = ""

        if self.channel_combo.isEnabled():
            sel_ch = str(self.channel_combo.currentData() or "").strip()
            if sel_ch:
                out["channel_id"] = sel_ch

        if self._thumb_modified:
            out["thumbnail_file_path"] = self._current_thumb_path

        if self._srt_modified:
            out["subtitle_file_path"] = self._current_srt_path

        return out


class BulkEditUploadTasksDialog(QDialog):
    """Opt-in batch editor for updating selected fields across 2+ editable queue tasks atomically."""

    def __init__(
        self,
        tasks: list[dict[str, Any]],
        *,
        channels: list[dict[str, Any]] | None = None,
        core: Any = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("BulkEditUploadTasksDialog")
        self.setModal(True)
        self._tasks = list(tasks)
        self._channels = list(channels or [])
        self._core = core
        self._templates: list[dict[str, Any]] = []
        self._known_channel_playlists: list[str] = []

        cnt = len(self._tasks)
        self.setWindowTitle(tr(f"Batch Edit Tasks — {cnt} selected"))
        self.setMinimumSize(640, 560)
        self.resize(690, 640)

        self._build_ui()
        self._update_validation()

        # If all tasks share one channel, load its playlists & templates
        ch_ids = {str(t.get("channel_id") or "") for t in self._tasks if t.get("channel_id")}
        if len(ch_ids) == 1:
            self._load_channel_context(next(iter(ch_ids)))

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header
        header = QFrame()
        header.setObjectName("ChDialogHeader")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(20, 14, 20, 14)
        hl.setSpacing(12)

        ic = QLabel()
        ic.setPixmap(
            make_icon("rename", "#4F46E5" if is_light_theme() else "#8E95FF", 20).pixmap(20, 20)
        )
        hl.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)

        tcol = QVBoxLayout()
        tcol.setSpacing(2)
        cnt = len(self._tasks)
        ttl = QLabel(tr(f"Batch Edit {cnt} Queued Tasks"))
        ttl.setObjectName("DialogTitle")
        sub = QLabel(
            tr("Only checked fields will be modified. Unchecked fields keep each video's current value.")
        )
        sub.setObjectName("MetaText")
        sub.setWordWrap(True)
        tcol.addWidget(ttl)
        tcol.addWidget(sub)
        hl.addLayout(tcol, 1)
        root.addWidget(header)

        # Scrollable opt-in fields
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        host = QWidget()
        host.setObjectName("EditTaskScrollHost")
        host.setMinimumWidth(0)
        fl = QVBoxLayout(host)
        fl.setContentsMargins(20, 14, 20, 16)
        fl.setSpacing(10)

        def _make_opt_card(cb_label: str) -> tuple[QCheckBox, QWidget, QVBoxLayout]:
            card = QFrame()
            card.setObjectName("SubtleGroup")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 10, 12, 10)
            cl.setSpacing(8)
            cb = QCheckBox(tr(cb_label))
            cb.setObjectName("FieldLabel")
            body = QWidget()
            body.setObjectName("TransparentHost")
            body.setEnabled(False)
            bl = QVBoxLayout(body)
            bl.setContentsMargins(22, 0, 0, 0)
            bl.setSpacing(8)
            cb.toggled.connect(body.setEnabled)
            cb.toggled.connect(self._update_validation)
            cl.addWidget(cb)
            cl.addWidget(body)
            fl.addWidget(card)
            return cb, body, bl

        # 1. Target Channel
        any_draft = any(bool(str(t.get("youtube_video_id") or "").strip()) for t in self._tasks)
        self.cb_channel, _b_ch, bl_ch = _make_opt_card("Target Channel")
        self.channel_combo = QComboBox()
        for ch in self._channels:
            if not ch.get("is_enabled", True):
                continue
            self.channel_combo.addItem(str(ch.get("name") or ch.get("id") or ""), str(ch.get("id") or ""))
        if self.channel_combo.count() == 0:
            for t in self._tasks:
                cid = str(t.get("channel_id") or "")
                cname = str(t.get("channel_name") or cid)
                if cid and self.channel_combo.findData(cid) < 0:
                    self.channel_combo.addItem(cname, cid)
        self.channel_combo.currentIndexChanged.connect(
            lambda _i: self._load_channel_context(str(self.channel_combo.currentData() or ""))
        )
        bl_ch.addWidget(self.channel_combo)
        if any_draft:
            self.cb_channel.setEnabled(False)
            self.cb_channel.setToolTip(
                tr("Disabled because one or more selected tasks already have a YouTube Studio draft.")
            )

        # 2. Visibility & Schedule
        self.cb_visibility, _b_vis, bl_vis = _make_opt_card("Visibility && Schedule")
        self.visibility_combo = QComboBox()
        _populate_combo(self.visibility_combo, _VISIBILITY_CHOICES, "private")
        self.visibility_combo.currentIndexChanged.connect(self._on_visibility_changed)
        bl_vis.addWidget(self.visibility_combo)

        self._sched_wrap = QWidget()
        self._sched_wrap.setObjectName("TransparentHost")
        sg = QGridLayout(self._sched_wrap)
        sg.setContentsMargins(0, 2, 0, 0)
        sg.setHorizontalSpacing(8)
        tz_default = detect_system_iana_timezone()
        qdate, qtime = _utc_iso_to_qdate_qtime(None, tz_default)
        self.sched_date_edit = _ScheduleDateEdit(qdate)
        self.sched_date_edit.setCalendarPopup(True)
        self.sched_date_edit.setDisplayFormat("yyyy-MM-dd")
        self.sched_date_edit.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.sched_date_edit.dateChanged.connect(self._update_validation)
        self.sched_time_edit = QTimeEdit(qtime)
        self.sched_time_edit.setDisplayFormat("HH:mm")
        self.sched_time_edit.timeChanged.connect(self._update_validation)
        self.sched_tz_combo = QComboBox()
        _populate_timezone_combo(self.sched_tz_combo, tz_default)
        self.sched_tz_combo.currentIndexChanged.connect(self._update_validation)
        sg.addWidget(make_field_group(tr("Publish Date"), self.sched_date_edit), 0, 0)
        sg.addWidget(make_field_group(tr("Publish Time"), self.sched_time_edit), 0, 1)
        sg.addWidget(make_field_group(tr("Timezone"), self.sched_tz_combo), 0, 2)
        self.premiere_cb = QCheckBox(tr("Set as YouTube Premiere"))
        sg.addWidget(self.premiere_cb, 1, 0, 1, 3)
        self._sched_wrap.setVisible(False)
        bl_vis.addWidget(self._sched_wrap)

        # 3. Playlists
        self.cb_playlists, _b_pl, bl_pl = _make_opt_card("Playlists")
        pl_mode_row = QHBoxLayout()
        pl_mode_row.setSpacing(6)
        self.playlists_mode_combo = QComboBox()
        self.playlists_mode_combo.addItem(tr("Replace existing playlists"), "replace")
        self.playlists_mode_combo.addItem(tr("Append to existing playlists"), "append")
        pl_mode_row.addWidget(self.playlists_mode_combo, 1)
        bl_pl.addLayout(pl_mode_row)

        self.playlists_list = QListWidget()
        self.playlists_list.setObjectName("EditTaskPlaylistList")
        self.playlists_list.setMinimumHeight(76)
        self.playlists_list.setMaximumHeight(110)
        bl_pl.addWidget(self.playlists_list)

        pl_add = QHBoxLayout()
        pl_add.setSpacing(6)
        self.custom_playlist_edit = QLineEdit()
        self.custom_playlist_edit.setPlaceholderText(tr("Add playlist name…"))
        self.custom_playlist_edit.returnPressed.connect(self._add_custom_playlist)
        add_pl_btn = QPushButton(tr("Add"))
        add_pl_btn.setObjectName("SecondaryButton")
        add_pl_btn.setFixedHeight(32)
        add_pl_btn.clicked.connect(self._add_custom_playlist)
        pl_add.addWidget(self.custom_playlist_edit, 1)
        pl_add.addWidget(add_pl_btn)
        bl_pl.addLayout(pl_add)

        # 4. Tags
        self.cb_tags, _b_tg, bl_tg = _make_opt_card("Tags")
        tg_row = QHBoxLayout()
        tg_row.setSpacing(6)
        self.tags_mode_combo = QComboBox()
        self.tags_mode_combo.addItem(tr("Replace existing tags"), "replace")
        self.tags_mode_combo.addItem(tr("Append to existing tags"), "append")
        self._tags_counter_lbl = QLabel(f"0 / {MAX_YOUTUBE_TAGS_CHARS}")
        self._tags_counter_lbl.setObjectName("MetaText")
        tg_row.addWidget(self.tags_mode_combo, 1)
        tg_row.addWidget(self._tags_counter_lbl)
        bl_tg.addLayout(tg_row)

        self.tags_edit = QLineEdit()
        self.tags_edit.setPlaceholderText(tr("Comma-separated tags…"))
        self.tags_edit.textChanged.connect(self._update_validation)
        bl_tg.addWidget(self.tags_edit)

        # 5. Description
        self.cb_description, _b_desc, bl_desc = _make_opt_card("Description")
        dt_row = QHBoxLayout()
        dt_row.setSpacing(6)
        self.desc_tpl_combo = QComboBox()
        self.desc_tpl_combo.addItem(tr("Load from Description Template…"), "")
        self.apply_desc_tpl_btn = QPushButton(tr("Load"))
        self.apply_desc_tpl_btn.setObjectName("SecondaryButton")
        self.apply_desc_tpl_btn.setFixedHeight(32)
        self.apply_desc_tpl_btn.setEnabled(False)
        self.apply_desc_tpl_btn.clicked.connect(self._load_selected_desc_template)
        self.desc_tpl_combo.currentIndexChanged.connect(
            lambda _i: self.apply_desc_tpl_btn.setEnabled(bool(self.desc_tpl_combo.currentData()))
        )
        dt_row.addWidget(self.desc_tpl_combo, 1)
        dt_row.addWidget(self.apply_desc_tpl_btn)
        bl_desc.addLayout(dt_row)

        self.desc_edit = QPlainTextEdit()
        self.desc_edit.setPlaceholderText(tr("Apply this description text to all selected tasks…"))
        self.desc_edit.setMinimumHeight(85)
        self.desc_edit.setMaximumHeight(130)
        self.desc_edit.textChanged.connect(self._update_validation)
        bl_desc.addWidget(self.desc_edit)

        # 6. Audience (COPPA)
        self.cb_audience, _b_aud, bl_aud = _make_opt_card("Audience (COPPA)")
        self.audience_combo = QComboBox()
        _populate_combo(self.audience_combo, _AUDIENCE_CHOICES, "not_made_for_kids")
        bl_aud.addWidget(self.audience_combo)

        # 7. Altered Content
        self.cb_altered, _b_alt, bl_alt = _make_opt_card("Altered Content (AI Disclosure)")
        self.altered_combo = QComboBox()
        _populate_combo(self.altered_combo, _ALTERED_CONTENT_CHOICES, "unset")
        bl_alt.addWidget(self.altered_combo)

        # 8. Confirmation Mode
        self.cb_confirm, _b_cm, bl_cm = _make_opt_card("Publish Confirmation Mode")
        self.confirm_mode_combo = QComboBox()
        _populate_combo(self.confirm_mode_combo, _CONFIRM_MODE_CHOICES, "manual_confirmation")
        bl_cm.addWidget(self.confirm_mode_combo)

        # 9. Reset Failed/Attention/Cancelled to Queued
        has_resettable = any(
            str(t.get("upload_stage") or "").lower() in _RESETTABLE_STAGES for t in self._tasks
        )
        self.cb_reset_queued = QCheckBox(
            tr("Reset failed / attention / cancelled tasks back to Queued")
        )
        self.cb_reset_queued.setVisible(has_resettable)
        self.cb_reset_queued.toggled.connect(self._update_validation)
        fl.addWidget(self.cb_reset_queued)

        fl.addStretch(1)
        scroll.setWidget(host)
        root.addWidget(scroll, 1)

        # Footer
        footer = QFrame()
        footer.setObjectName("EditTaskFooter")
        foot = QHBoxLayout(footer)
        foot.setContentsMargins(20, 12, 20, 12)
        foot.setSpacing(10)

        self._status_lbl = QLabel("")
        self._status_lbl.setWordWrap(True)
        foot.addWidget(self._status_lbl, 1)

        cancel_btn = QPushButton(tr("Cancel"))
        cancel_btn.setObjectName("SecondaryButton")
        cancel_btn.setFixedHeight(34)
        cancel_btn.clicked.connect(self.reject)

        self.save_btn = QPushButton(tr(f"Apply to {len(self._tasks)} Tasks"))
        self.save_btn.setObjectName("PrimaryButton")
        self.save_btn.setFixedHeight(34)
        self.save_btn.clicked.connect(self.accept)

        foot.addWidget(cancel_btn)
        foot.addWidget(self.save_btn)
        root.addWidget(footer)

    def _load_channel_context(self, channel_id: str) -> None:
        if not channel_id or self._core is None or not hasattr(self._core, "call_async"):
            return

        def _on_ctx(res: dict[str, Any]) -> None:
            try:
                _ = self.isVisible()
            except RuntimeError:
                return
            data = res or {}
            checked = self._checked_playlists()
            sel_low = {s.lower() for s in checked}
            names: list[str] = []
            seen: set[str] = set()
            for p in data.get("playlists") or []:
                n = str(p.get("title") or "").strip()
                if n and n.lower() not in seen:
                    seen.add(n.lower())
                    names.append(n)
            for n in checked:
                if n.lower() not in seen:
                    seen.add(n.lower())
                    names.append(n)
            self._known_channel_playlists = names
            self.playlists_list.clear()
            for n in names:
                it = QListWidgetItem(n)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(
                    Qt.CheckState.Checked if n.lower() in sel_low else Qt.CheckState.Unchecked
                )
                self.playlists_list.addItem(it)

            self._templates = list(data.get("templates") or [])
            self.desc_tpl_combo.blockSignals(True)
            self.desc_tpl_combo.clear()
            self.desc_tpl_combo.addItem(tr("Load from Description Template…"), "")
            for tpl in self._templates:
                tid = str(tpl.get("id") or "")
                tname = str(tpl.get("name") or tid)
                if tid:
                    self.desc_tpl_combo.addItem(tname, tid)
            self.desc_tpl_combo.blockSignals(False)
            self.apply_desc_tpl_btn.setEnabled(False)

        self._core.call_async(
            "GET_CHANNEL_QUICK_CONTEXT",
            {"channel_id": channel_id},
            on_success=_on_ctx,
            on_error=lambda _e: None,
        )

    def _on_visibility_changed(self) -> None:
        is_sched = str(self.visibility_combo.currentData() or "") == "scheduled"
        self._sched_wrap.setVisible(is_sched)
        if not is_sched:
            self.premiere_cb.setChecked(False)
        self._update_validation()

    def _checked_playlists(self) -> list[str]:
        out: list[str] = []
        for i in range(self.playlists_list.count()):
            it = self.playlists_list.item(i)
            if it is not None and it.checkState() == Qt.CheckState.Checked:
                txt = it.text().strip()
                if txt:
                    out.append(txt)
        return out

    def _add_custom_playlist(self) -> None:
        name = self.custom_playlist_edit.text().strip()
        if not name:
            return
        self.custom_playlist_edit.clear()
        for i in range(self.playlists_list.count()):
            it = self.playlists_list.item(i)
            if it is not None and it.text().strip().lower() == name.lower():
                it.setCheckState(Qt.CheckState.Checked)
                return
        it = QListWidgetItem(name)
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        it.setCheckState(Qt.CheckState.Checked)
        self.playlists_list.addItem(it)

    def _load_selected_desc_template(self) -> None:
        tid = str(self.desc_tpl_combo.currentData() or "")
        tpl = next((x for x in self._templates if str(x.get("id") or "") == tid), None)
        if not tpl:
            return
        content = str(tpl.get("content") or tpl.get("body") or "")
        if content:
            self.desc_edit.setPlainText(content)

    def _any_field_checked(self) -> bool:
        return any(
            cb.isChecked()
            for cb in (
                self.cb_channel,
                self.cb_visibility,
                self.cb_playlists,
                self.cb_tags,
                self.cb_description,
                self.cb_audience,
                self.cb_altered,
                self.cb_confirm,
                self.cb_reset_queued,
            )
        )

    def _update_validation(self, *_args) -> None:
        light = is_light_theme()
        tags = _parse_tags_text(self.tags_edit.text())
        tags_len = _compute_tags_char_count(tags)
        self._tags_counter_lbl.setText(f"{tags_len} / {MAX_YOUTUBE_TAGS_CHARS}")

        err_msg = ""
        if not self._any_field_checked():
            self._status_lbl.setText(tr("Check at least one field above to apply batch changes."))
            self._status_lbl.setStyleSheet(
                f"font-size: 11px; color: {'#64748B' if light else '#94A3B8'}; background: transparent;"
            )
            self.save_btn.setEnabled(False)
            return

        if self.cb_tags.isChecked() and tags_len > MAX_YOUTUBE_TAGS_CHARS:
            err_msg = tr(f"Tags exceed YouTube's {MAX_YOUTUBE_TAGS_CHARS}-character limit ({tags_len} chars).")
        elif self.cb_description.isChecked() and len(self.desc_edit.toPlainText()) > MAX_YOUTUBE_DESCRIPTION_CHARS:
            err_msg = tr(f"Description exceeds {MAX_YOUTUBE_DESCRIPTION_CHARS} characters.")
        elif self.cb_visibility.isChecked() and str(self.visibility_combo.currentData() or "") == "scheduled":
            tz_name = str(self.sched_tz_combo.currentData() or "UTC")
            try:
                sched_iso = _qdate_qtime_to_utc_iso(
                    self.sched_date_edit.date(), self.sched_time_edit.time(), tz_name
                )
                sched_dt = datetime.fromisoformat(sched_iso.replace("Z", "+00:00"))
                for t in self._tasks:
                    if t.get("auto_upload_enabled") and t.get("auto_upload_at_utc"):
                        auto_dt = datetime.fromisoformat(
                            str(t["auto_upload_at_utc"]).replace("Z", "+00:00")
                        )
                        if auto_dt.tzinfo is None:
                            auto_dt = auto_dt.replace(tzinfo=timezone.utc)
                        if sched_dt < auto_dt + timedelta(minutes=15):
                            err_msg = tr(
                                "YouTube scheduled publish time must be at least 15 minutes after every selected task's Auto-Upload Start Time."
                            )
                            break
            except Exception:
                err_msg = tr("Select a valid scheduled publish date and time.")

        if err_msg:
            self._status_lbl.setText(err_msg)
            self._status_lbl.setStyleSheet(
                f"font-size: 11px; color: {'#DC2626' if light else '#F16D75'}; background: transparent;"
            )
            self.save_btn.setEnabled(False)
        else:
            self._status_lbl.setText(tr(f"Ready to update {len(self._tasks)} queued task(s)."))
            self._status_lbl.setStyleSheet(
                f"font-size: 11px; color: {'#4F46E5' if light else '#A5AAFF'}; background: transparent;"
            )
            self.save_btn.setEnabled(True)

    def payload(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "task_ids": [str(t["id"]) for t in self._tasks if t.get("id")],
        }
        if self.cb_channel.isChecked():
            cid = str(self.channel_combo.currentData() or "").strip()
            if cid:
                out["channel_id"] = cid
        if self.cb_visibility.isChecked():
            vis = str(self.visibility_combo.currentData() or "private")
            out["visibility"] = vis
            if vis == "scheduled":
                tz_name = str(self.sched_tz_combo.currentData() or detect_system_iana_timezone() or "UTC")
                out["scheduled_timezone"] = tz_name
                out["scheduled_publish_utc"] = _qdate_qtime_to_utc_iso(
                    self.sched_date_edit.date(), self.sched_time_edit.time(), tz_name
                )
                out["set_as_premiere"] = bool(self.premiere_cb.isChecked())
            else:
                out["set_as_premiere"] = False
        if self.cb_playlists.isChecked():
            out["playlist_names"] = self._checked_playlists()
            out["playlists_mode"] = str(self.playlists_mode_combo.currentData() or "replace")
        if self.cb_tags.isChecked():
            out["tags"] = _parse_tags_text(self.tags_edit.text())
            out["tags_mode"] = str(self.tags_mode_combo.currentData() or "replace")
        if self.cb_description.isChecked():
            out["description"] = self.desc_edit.toPlainText()
        if self.cb_audience.isChecked():
            out["audience_setting"] = str(self.audience_combo.currentData() or "not_made_for_kids")
        if self.cb_altered.isChecked():
            out["altered_content"] = str(self.altered_combo.currentData() or "unset")
        if self.cb_confirm.isChecked():
            out["confirmation_mode"] = str(self.confirm_mode_combo.currentData() or "manual_confirmation")
        if not self.cb_reset_queued.isHidden() and self.cb_reset_queued.isChecked():
            out["reset_to_queued"] = True
        return out
