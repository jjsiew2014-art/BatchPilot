"""Premium Dark Channel Upload Settings dialog."""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ui.components.channel_widgets import ChannelAvatarWidget
from ui.components.quick_upload_widgets import OverrideBadge, make_icon
from ui.i18n import tr
from ui.styles.theme_manager import is_light_theme
from ytbs_workers.browser import PROFILE_SECURITY_WARNING

_VISIBILITY_CHOICES: tuple[tuple[str, str], ...] = (
    ("Private", "private"),
    ("Unlisted", "unlisted"),
    ("Public", "public"),
    ("Scheduled", "scheduled"),
)

_AUDIENCE_CHOICES: tuple[tuple[str, str], ...] = (
    ("Ask each time (Unset)", "unset"),
    ("Not made for kids", "not_made_for_kids"),
    ("Made for kids", "made_for_kids"),
)

_THUMB_POLICY_CHOICES: tuple[tuple[str, str], ...] = (
    ("Optional", "optional"),
    ("Required before upload", "required"),
)

_CONFIRM_MODE_CHOICES: tuple[tuple[str, str], ...] = (
    ("Manual Confirmation (Recommended)", "manual_confirmation"),
    ("Automated After Explicit Opt-In", "automated_after_explicit_opt_in"),
)


def _populate_combo(combo: QComboBox, choices: tuple[tuple[str, str], ...], current: str) -> None:
    combo.clear()
    for label, val in choices:
        combo.addItem(tr(label), val)
    idx = combo.findData(current)
    if idx >= 0:
        combo.setCurrentIndex(idx)


class _ComboCompatProxy:
    """Tiny compatibility note: dialogs expose QComboBox directly with data=enum values."""


class ChannelUploadSettingsDialog(QDialog):
    """Premium Dark Channel Upload Settings dialog with deduplicated hierarchy & collapsible legacy defaults."""

    def __init__(
        self,
        channel: dict[str, Any],
        settings: dict[str, Any] | None = None,
        parent=None,
        templates: list[dict[str, Any]] | None = None,
        *,
        verified_channel_id: str | None = None,
        verified_channel_handle: str | None = None,
        avatar_path: str | None = None,
    ) -> None:
        super().__init__(parent)
        self._channel = channel
        self._settings = settings or {}
        self._templates = templates
        self._verified_id = (verified_channel_id or "").strip()
        self._verified_handle = (verified_channel_handle or "").strip()
        self._avatar_path = (
            (avatar_path or "").strip()
            or str(channel.get("avatar_cache_path") or "").strip()
            or None
        )

        ch_name = str(channel.get("name") or "Channel")
        self.setObjectName("UploadSettingsDialog")
        self.setWindowTitle(tr(f"Upload Settings — {ch_name}"))
        self.setMinimumWidth(600)
        self.resize(640, 725)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ------------------------------------------------------------------
        # 1. Header Strip
        # ------------------------------------------------------------------
        header = QFrame()
        header.setObjectName("ChDialogHeader")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(20, 14, 20, 14)
        hl.setSpacing(14)

        self._avatar = ChannelAvatarWidget(
            ch_name,
            seed=str(channel.get("id") or ch_name),
            size=44,
            avatar_path=self._avatar_path,
        )
        hl.addWidget(self._avatar, 0, Qt.AlignmentFlag.AlignVCenter)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)
        ttl = QLabel(tr("Upload Settings"))
        ttl.setObjectName("ChDialogTitle")
        sub = QLabel(
            tr(f"Default publishing policy and identity guard for '{ch_name}'.")
        )
        sub.setObjectName("ChDialogSubtitle")
        sub.setWordWrap(True)
        title_col.addWidget(ttl)
        title_col.addWidget(sub)
        hl.addLayout(title_col, 1)

        cur_mode = str(self._settings.get("confirmation_mode") or "manual_confirmation")
        self._mode_badge = OverrideBadge(
            "Auto Opt-In" if cur_mode == "automated_after_explicit_opt_in" else "Manual Confirm",
            "warning" if cur_mode == "automated_after_explicit_opt_in" else "ready",
        )
        hl.addWidget(self._mode_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(header)

        # ------------------------------------------------------------------
        # 2. Scrollable Body Cards
        # ------------------------------------------------------------------
        scroll = QScrollArea()
        scroll.setObjectName("ChDialogScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        host = QWidget()
        host.setObjectName("ChDialogScrollHost")
        body = QVBoxLayout(host)
        body.setContentsMargins(20, 14, 20, 14)
        body.setSpacing(12)

        # Card 1: Upload Defaults
        def_card = QFrame()
        def_card.setObjectName("ChDialogCard")
        dl = QVBoxLayout(def_card)
        dl.setContentsMargins(16, 14, 16, 16)
        dl.setSpacing(10)

        def_hdr = QHBoxLayout()
        def_hdr.setSpacing(8)
        self._def_icon = QLabel()
        self._def_icon.setProperty("_ytbs_self_themed", True)
        def_ttl = QLabel(tr("Upload Defaults"))
        def_ttl.setObjectName("ChDialogSectionTitle")
        def_hdr.addWidget(self._def_icon)
        def_hdr.addWidget(def_ttl)
        def_hdr.addStretch(1)
        dl.addLayout(def_hdr)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)

        vis_lbl = QLabel(tr("Default Visibility"))
        vis_lbl.setObjectName("ChDialogFieldLabel")
        self.vis_combo = QComboBox()
        _populate_combo(
            self.vis_combo,
            _VISIBILITY_CHOICES,
            str(self._settings.get("default_visibility") or "private"),
        )

        aud_lbl = QLabel(tr("Audience Setting"))
        aud_lbl.setObjectName("ChDialogFieldLabel")
        self.aud_combo = QComboBox()
        _populate_combo(
            self.aud_combo,
            _AUDIENCE_CHOICES,
            str(self._settings.get("default_audience") or "unset"),
        )

        thumb_lbl = QLabel(tr("Custom Thumbnail Policy"))
        thumb_lbl.setObjectName("ChDialogFieldLabel")
        self.thumb_policy_combo = QComboBox()
        _populate_combo(
            self.thumb_policy_combo,
            _THUMB_POLICY_CHOICES,
            str(self._settings.get("thumbnail_policy") or "optional"),
        )

        conc_lbl = QLabel(tr("Upload Concurrency Limit"))
        conc_lbl.setObjectName("ChDialogFieldLabel")
        self.concurrency_spin = QSpinBox()
        self.concurrency_spin.setRange(1, 4)
        self.concurrency_spin.setSuffix(tr(" concurrent"))
        self.concurrency_spin.setValue(int(self._settings.get("upload_concurrency") or 1))

        grid.addWidget(vis_lbl, 0, 0)
        grid.addWidget(aud_lbl, 0, 1)
        grid.addWidget(self.vis_combo, 1, 0)
        grid.addWidget(self.aud_combo, 1, 1)
        grid.addWidget(thumb_lbl, 2, 0)
        grid.addWidget(conc_lbl, 2, 1)
        grid.addWidget(self.thumb_policy_combo, 3, 0)
        grid.addWidget(self.concurrency_spin, 3, 1)
        dl.addLayout(grid)

        def_hint = QLabel(
            tr("Unified default visibility for this channel. Batch Upload lets you override visibility and audience per batch.")
        )
        def_hint.setObjectName("ChDialogMeta")
        def_hint.setWordWrap(True)
        dl.addWidget(def_hint)
        body.addWidget(def_card)

        # Card 2: Safety & Identity Guard
        safe_card = QFrame()
        safe_card.setObjectName("ChDialogCard")
        sl = QVBoxLayout(safe_card)
        sl.setContentsMargins(16, 14, 16, 16)
        sl.setSpacing(10)

        safe_hdr = QHBoxLayout()
        safe_hdr.setSpacing(8)
        self._safe_icon = QLabel()
        self._safe_icon.setProperty("_ytbs_self_themed", True)
        safe_ttl = QLabel(tr("Safety & Identity Guard"))
        safe_ttl.setObjectName("ChDialogSectionTitle")
        safe_hdr.addWidget(self._safe_icon)
        safe_hdr.addWidget(safe_ttl)
        safe_hdr.addStretch(1)
        sl.addLayout(safe_hdr)

        cm_lbl = QLabel(tr("Confirmation Mode"))
        cm_lbl.setObjectName("ChDialogFieldLabel")
        self.confirm_mode_combo = QComboBox()
        _populate_combo(self.confirm_mode_combo, _CONFIRM_MODE_CHOICES, cur_mode)
        self.confirm_mode_combo.currentIndexChanged.connect(self._sync_opt_in_visibility)
        sl.addWidget(cm_lbl)
        sl.addWidget(self.confirm_mode_combo)

        # Contextual Opt-In Authorization Strip
        self._opt_in_strip = QFrame()
        self._opt_in_strip.setObjectName("ChDialogSubtleStrip")
        oil = QVBoxLayout(self._opt_in_strip)
        oil.setContentsMargins(12, 8, 12, 8)
        oil.setSpacing(4)
        self.opt_in_cb = QCheckBox(
            tr("I explicitly authorize unattended execution for this channel using saved visibility settings")
        )
        self.opt_in_cb.setChecked(bool(self._settings.get("unattended_opt_in_at")))
        oil.addWidget(self.opt_in_cb)
        opt_note = QLabel(
            tr("Applies to single tasks in Upload Queue. Batch Upload already uses explicit batch review before starting.")
        )
        opt_note.setObjectName("ChDialogMeta")
        opt_note.setWordWrap(True)
        oil.addWidget(opt_note)
        sl.addWidget(self._opt_in_strip)

        # Identity Guard (Expected ID / Handle + 1-click fill)
        id_row_hdr = QHBoxLayout()
        id_sub_lbl = QLabel(tr("Expected Channel Identity (Anti-Mismatch Lock)"))
        id_sub_lbl.setObjectName("ChDialogFieldLabel")
        self._use_verified_btn = QPushButton(tr("Use Verified Identity"))
        self._use_verified_btn.setObjectName("GhostButton")
        self._use_verified_btn.setIcon(make_icon("check_all", "#8B93FF", 12))
        self._use_verified_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._use_verified_btn.setEnabled(bool(self._verified_id or self._verified_handle))
        self._use_verified_btn.setToolTip(
            tr("Fill using the live verified YouTube Channel ID and @handle")
            if (self._verified_id or self._verified_handle)
            else tr("Verify channel identity first to auto-fill these fields")
        )
        self._use_verified_btn.clicked.connect(self._fill_verified_identity)
        id_row_hdr.addWidget(id_sub_lbl)
        id_row_hdr.addStretch(1)
        id_row_hdr.addWidget(self._use_verified_btn)
        sl.addLayout(id_row_hdr)

        id_grid = QGridLayout()
        id_grid.setHorizontalSpacing(12)
        id_grid.setVerticalSpacing(6)
        eid_lbl = QLabel(tr("Expected Channel ID"))
        eid_lbl.setObjectName("ChDialogMeta")
        eh_lbl = QLabel(tr("Expected Handle"))
        eh_lbl.setObjectName("ChDialogMeta")
        self.exp_id_edit = QLineEdit(str(self._settings.get("expected_youtube_channel_id") or ""))
        self.exp_id_edit.setPlaceholderText("UC...")
        self.exp_handle_edit = QLineEdit(str(self._settings.get("expected_youtube_channel_handle") or ""))
        self.exp_handle_edit.setPlaceholderText("@channel")
        id_grid.addWidget(eid_lbl, 0, 0)
        id_grid.addWidget(eh_lbl, 0, 1)
        id_grid.addWidget(self.exp_id_edit, 1, 0)
        id_grid.addWidget(self.exp_handle_edit, 1, 1)
        sl.addLayout(id_grid)

        # Security Warning Banner
        warn_box = QFrame()
        warn_box.setObjectName("ChDialogWarningBanner")
        wl = QHBoxLayout(warn_box)
        wl.setContentsMargins(10, 8, 10, 8)
        wl.setSpacing(8)
        self._warn_icon = QLabel()
        self._warn_icon.setProperty("_ytbs_self_themed", True)
        warn = QLabel(PROFILE_SECURITY_WARNING)
        warn.setWordWrap(True)
        warn.setObjectName("ChDialogWarningText")
        wl.addWidget(self._warn_icon, 0, Qt.AlignmentFlag.AlignTop)
        wl.addWidget(warn, 1)
        sl.addWidget(warn_box)
        body.addWidget(safe_card)

        # Card 3: Collapsible Single-Task Defaults (collapsed by default)
        self._legacy_toggle_btn = QPushButton(tr("Single-Task Upload Defaults"))
        self._legacy_toggle_btn.setObjectName("ChCollapsibleToggle")
        self._legacy_toggle_btn.setIcon(make_icon("chevron_right", "#94A3B8", 13))
        self._legacy_toggle_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._legacy_toggle_btn.clicked.connect(self._toggle_legacy_section)
        body.addWidget(self._legacy_toggle_btn)

        self._legacy_card = QFrame()
        self._legacy_card.setObjectName("ChDialogCard")
        ll = QVBoxLayout(self._legacy_card)
        ll.setContentsMargins(16, 12, 16, 14)
        ll.setSpacing(9)

        leg_note = QLabel(
            tr(
                "Used only for single tasks created directly in Upload Queue. "
                "Batch Upload manages its own Description Templates, Tag Templates, and synced YouTube Playlists."
            )
        )
        leg_note.setObjectName("ChDialogMeta")
        leg_note.setWordWrap(True)
        ll.addWidget(leg_note)

        raw_tags = self._settings.get("default_tags_json") or "[]"
        try:
            tags_list = json.loads(raw_tags) if isinstance(raw_tags, str) else list(raw_tags)
        except Exception:
            tags_list = []
        tags_lbl = QLabel(tr("Default Tags"))
        tags_lbl.setObjectName("ChDialogFieldLabel")
        self.tags_edit = QLineEdit(", ".join(str(t) for t in tags_list))
        self.tags_edit.setPlaceholderText(tr("Comma-separated user-provided tags"))
        ll.addWidget(tags_lbl)
        ll.addWidget(self.tags_edit)

        pl_lbl = QLabel(tr("Default Playlist"))
        pl_lbl.setObjectName("ChDialogFieldLabel")
        self.playlist_edit = QLineEdit(str(self._settings.get("default_playlist") or ""))
        self.playlist_edit.setPlaceholderText(tr("Optional playlist title"))
        ll.addWidget(pl_lbl)
        ll.addWidget(self.playlist_edit)

        self.template_combo: QComboBox | None = None
        if templates is not None:
            tpl_lbl = QLabel(tr("Default Description Template"))
            tpl_lbl.setObjectName("ChDialogFieldLabel")
            self.template_combo = QComboBox()
            self.template_combo.addItem(tr("(None / Global Default)"), None)
            cur_tpl = channel.get("default_template_id")
            for tpl in templates:
                self.template_combo.addItem(str(tpl.get("name", "")), tpl.get("id"))
            if cur_tpl:
                tidx = self.template_combo.findData(cur_tpl)
                if tidx >= 0:
                    self.template_combo.setCurrentIndex(tidx)
            ll.addWidget(tpl_lbl)
            ll.addWidget(self.template_combo)

        self._legacy_card.setVisible(False)
        body.addWidget(self._legacy_card)
        body.addStretch(1)

        scroll.setWidget(host)
        root.addWidget(scroll, 1)

        # ------------------------------------------------------------------
        # 3. Sticky Footer Action Bar
        # ------------------------------------------------------------------
        footer = QFrame()
        footer.setObjectName("ChDialogFooter")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(20, 12, 20, 14)
        fl.setSpacing(8)
        fl.addStretch(1)

        cancel_btn = QPushButton(tr("Cancel"))
        cancel_btn.setObjectName("SecondaryButton")
        cancel_btn.setMinimumWidth(96)
        cancel_btn.clicked.connect(self.reject)

        save_btn = QPushButton(tr("Save Settings"))
        save_btn.setObjectName("PrimaryButton")
        save_btn.setMinimumWidth(132)
        save_btn.setIcon(make_icon("check", "#FFFFFF", 14))
        save_btn.setDefault(True)
        save_btn.clicked.connect(self.accept)

        fl.addWidget(cancel_btn)
        fl.addWidget(save_btn)
        root.addWidget(footer)

        self._sync_opt_in_visibility()
        self.refresh_theme()

    def _toggle_legacy_section(self) -> None:
        expanded = not self._legacy_card.isVisible()
        self._legacy_card.setVisible(expanded)
        ic_color = "#475569" if is_light_theme() else "#94A3B8"
        self._legacy_toggle_btn.setIcon(
            make_icon("chevron_down" if expanded else "chevron_right", ic_color, 13)
        )

    def _sync_opt_in_visibility(self) -> None:
        is_auto = self.confirm_mode_combo.currentData() == "automated_after_explicit_opt_in"
        self._opt_in_strip.setVisible(is_auto or self.opt_in_cb.isChecked())
        self._mode_badge.set_state(
            "Auto Opt-In" if is_auto else "Manual Confirm",
            "warning" if is_auto else "ready",
        )

    def _fill_verified_identity(self) -> None:
        if self._verified_id:
            self.exp_id_edit.setText(self._verified_id)
        if self._verified_handle:
            self.exp_handle_edit.setText(self._verified_handle)

    def payload(self) -> dict[str, Any]:
        tags = [t.strip() for t in self.tags_edit.text().split(",") if t.strip()]
        out: dict[str, Any] = {
            "channel_id": self._channel["id"],
            "default_visibility": str(self.vis_combo.currentData() or self.vis_combo.currentText()),
            "default_audience": str(self.aud_combo.currentData() or self.aud_combo.currentText()),
            "default_tags": tags,
            "default_playlist": self.playlist_edit.text().strip(),
            "thumbnail_policy": str(
                self.thumb_policy_combo.currentData() or self.thumb_policy_combo.currentText()
            ),
            "confirmation_mode": self.confirm_mode_combo.currentData(),
            "confirm_unattended_opt_in": self.opt_in_cb.isChecked(),
            "expected_youtube_channel_id": self.exp_id_edit.text().strip() or None,
            "expected_youtube_channel_handle": self.exp_handle_edit.text().strip() or None,
            "upload_concurrency": self.concurrency_spin.value(),
        }
        if self.template_combo is not None:
            out["default_template_id"] = self.template_combo.currentData()
        return out

    def refresh_theme(self) -> None:
        light = is_light_theme()
        accent_ic = "#4F46E5" if light else "#8B93FF"
        muted_ic = "#475569" if light else "#94A3B8"
        self._def_icon.setPixmap(make_icon("upload", accent_ic, 15).pixmap(15, 15))
        self._safe_icon.setPixmap(make_icon("shield_alert", accent_ic, 15).pixmap(15, 15))
        self._warn_icon.setPixmap(make_icon("alert_circle_filled", "#F59E0B", 15).pixmap(15, 15))
        self._legacy_toggle_btn.setIcon(
            make_icon("chevron_down" if self._legacy_card.isVisible() else "chevron_right", muted_ic, 13)
        )
        self._avatar.update()
        self._mode_badge.refresh_theme()
