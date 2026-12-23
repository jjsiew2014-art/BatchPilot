"""Premium Dark modal dialog for creating and editing YouTube channel profiles."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
)

from ui.components.channel_widgets import ChannelAvatarWidget
from ui.components.quick_upload_widgets import OverrideBadge, make_icon
from ui.i18n import tr
from ui.styles.theme_manager import is_light_theme

_MAX_NOTES_CHARS = 1000


class ChannelDialog(QDialog):
    """Unified Premium Dark dialog aligned with Channel Management design tokens."""

    def __init__(
        self,
        channel: dict[str, Any] | None = None,
        parent=None,
        existing_account_groups: list[str] | None = None,
    ) -> None:
        super().__init__(parent)
        self._channel = channel
        self._is_edit = channel is not None
        self._avatar_path = (
            str(channel.get("avatar_cache_path") or "").strip() or None
            if channel
            else None
        )
        self._avatar_seed = str(channel.get("id") or "new-channel") if channel else "new-channel"

        self.setObjectName("ChannelDialog")
        self.setWindowTitle(tr("Edit Channel" if self._is_edit else "Add Channel"))
        self.setMinimumWidth(600)
        self.resize(640, 640)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ------------------------------------------------------------------
        # 1. Header Strip (Live Avatar Preview + Title + Status Pill)
        # ------------------------------------------------------------------
        header = QFrame()
        header.setObjectName("ChDialogHeader")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(20, 16, 20, 14)
        hl.setSpacing(14)

        init_name = str(channel.get("name", "") if channel else "")
        self._avatar_preview = ChannelAvatarWidget(
            init_name or "New",
            seed=self._avatar_seed,
            size=48,
            avatar_path=self._avatar_path,
        )
        hl.addWidget(self._avatar_preview, 0, Qt.AlignmentFlag.AlignVCenter)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)
        self._title_lbl = QLabel(tr("Edit Channel" if self._is_edit else "Add Channel"))
        self._title_lbl.setObjectName("ChDialogTitle")
        self._subtitle_lbl = QLabel(
            tr(
                "Update channel details, browser profile isolation, and local notes."
                if self._is_edit
                else "Create a channel profile with isolated browser login and default settings."
            )
        )
        self._subtitle_lbl.setObjectName("ChDialogSubtitle")
        self._subtitle_lbl.setWordWrap(True)
        title_col.addWidget(self._title_lbl)
        title_col.addWidget(self._subtitle_lbl)
        hl.addLayout(title_col, 1)

        init_enabled = bool(channel.get("is_enabled", True)) if channel else True
        self._status_pill = OverrideBadge(
            ("Enabled" if init_enabled else "Disabled") if self._is_edit else "New",
            ("ready" if init_enabled else "disabled") if self._is_edit else "custom",
        )
        hl.addWidget(self._status_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(header)

        # ------------------------------------------------------------------
        # 2. Body Cards (Identity + Browser Session & Status)
        # ------------------------------------------------------------------
        body = QVBoxLayout()
        body.setContentsMargins(20, 16, 20, 16)
        body.setSpacing(14)

        # Card 1: Channel Identity
        id_card = QFrame()
        id_card.setObjectName("ChDialogCard")
        il = QVBoxLayout(id_card)
        il.setContentsMargins(16, 14, 16, 16)
        il.setSpacing(10)

        id_hdr = QHBoxLayout()
        id_hdr.setSpacing(8)
        self._id_icon = QLabel()
        self._id_icon.setProperty("_ytbs_self_themed", True)
        id_ttl = QLabel(tr("Channel Identity"))
        id_ttl.setObjectName("ChDialogSectionTitle")
        id_hdr.addWidget(self._id_icon)
        id_hdr.addWidget(id_ttl)
        id_hdr.addStretch(1)
        il.addLayout(id_hdr)

        # Channel Name *
        name_lbl = QLabel(tr("Channel Name *"))
        name_lbl.setObjectName("ChDialogFieldLabel")
        self._name = QLineEdit(init_name)
        self._name.setPlaceholderText(tr("e.g., Acoustic Vibes Channel"))
        self._name.textChanged.connect(self._on_name_changed)
        il.addWidget(name_lbl)
        il.addWidget(self._name)

        # Channel URL / UC ID
        url_lbl = QLabel(tr("Channel URL / UC ID"))
        url_lbl.setObjectName("ChDialogFieldLabel")
        self._url = QLineEdit(str(channel.get("url", "") if channel else ""))
        self._url.setPlaceholderText("https://www.youtube.com/@channel  or  UC...")
        url_hint = QLabel(
            tr("Used to verify channel identity, open YouTube, and sync public stats.")
        )
        url_hint.setObjectName("ChDialogMeta")
        il.addWidget(url_lbl)
        il.addWidget(self._url)
        il.addWidget(url_hint)

        # Notes with live char counter
        notes_hdr = QHBoxLayout()
        notes_lbl = QLabel(tr("Channel Notes"))
        notes_lbl.setObjectName("ChDialogFieldLabel")
        self._notes_counter = QLabel(f"0 / {_MAX_NOTES_CHARS}")
        self._notes_counter.setObjectName("ChDialogMeta")
        notes_hdr.addWidget(notes_lbl)
        notes_hdr.addStretch(1)
        notes_hdr.addWidget(self._notes_counter)
        il.addLayout(notes_hdr)

        self._notes = QPlainTextEdit()
        self._notes.setFixedHeight(74)
        self._notes.setPlaceholderText(
            tr("Optional local notes (never store passwords or secrets here)")
        )
        if channel:
            self._notes.setPlainText(str(channel.get("notes", "") or ""))
        self._notes.textChanged.connect(self._on_notes_changed)
        il.addWidget(self._notes)
        body.addWidget(id_card)

        # Card 2: Browser Session & Status
        prof_card = QFrame()
        prof_card.setObjectName("ChDialogCard")
        pl = QVBoxLayout(prof_card)
        pl.setContentsMargins(16, 14, 16, 16)
        pl.setSpacing(10)

        prof_hdr = QHBoxLayout()
        prof_hdr.setSpacing(8)
        self._prof_icon = QLabel()
        self._prof_icon.setProperty("_ytbs_self_themed", True)
        prof_ttl = QLabel(tr("Browser Session & Status"))
        prof_ttl.setObjectName("ChDialogSectionTitle")
        self._group_mode_badge = OverrideBadge("Isolated", "inherited")
        prof_hdr.addWidget(self._prof_icon)
        prof_hdr.addWidget(prof_ttl)
        prof_hdr.addStretch(1)
        prof_hdr.addWidget(self._group_mode_badge)
        pl.addLayout(prof_hdr)

        # Google Account Group
        grp_lbl = QLabel(tr("Google Account Group"))
        grp_lbl.setObjectName("ChDialogFieldLabel")
        self._account_group = QComboBox()
        self._account_group.setEditable(True)
        self._account_group.addItem("")
        seen_groups: set[str] = set()
        for grp in existing_account_groups or []:
            g = str(grp or "").strip()
            if g and g not in seen_groups:
                seen_groups.add(g)
                self._account_group.addItem(g)
        cur_grp = str(channel.get("account_group") or "").strip() if channel else ""
        if cur_grp and cur_grp not in seen_groups:
            self._account_group.addItem(cur_grp)
        self._account_group.setCurrentText(cur_grp)
        if self._account_group.lineEdit() is not None:
            self._account_group.lineEdit().setPlaceholderText(
                tr("Optional: leave blank for isolated profile per channel")
            )
            self._account_group.lineEdit().textChanged.connect(self._sync_group_badge)
        pl.addWidget(grp_lbl)
        pl.addWidget(self._account_group)

        # Browser Profile Directory
        pdir_lbl = QLabel(tr("Browser Profile Directory"))
        pdir_lbl.setObjectName("ChDialogFieldLabel")
        profile_row = QHBoxLayout()
        profile_row.setSpacing(8)
        init_pdir = str(channel.get("profile_dir") or "" if channel else "")
        self._profile_dir = QLineEdit(init_pdir)
        self._profile_dir.setPlaceholderText(tr("Leave empty to auto-create profile directory"))
        self._profile_dir.setToolTip(init_pdir)
        self._profile_dir.textChanged.connect(lambda t: self._profile_dir.setToolTip(t.strip()))
        self._browse_btn = QPushButton(tr("Browse…"))
        self._browse_btn.setObjectName("SecondaryButton")
        self._browse_btn.setIcon(make_icon("folder", "#CBD5E1", 13))
        self._browse_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._browse_btn.clicked.connect(self._browse_profile_dir)
        profile_row.addWidget(self._profile_dir, 1)
        profile_row.addWidget(self._browse_btn)
        pl.addWidget(pdir_lbl)
        pl.addLayout(profile_row)

        # Channel Enabled toggle strip
        enabled_strip = QFrame()
        enabled_strip.setObjectName("ChDialogSubtleStrip")
        esl = QHBoxLayout(enabled_strip)
        esl.setContentsMargins(12, 8, 12, 8)
        self._enabled = QCheckBox(tr("Channel enabled"))
        self._enabled.setChecked(init_enabled)
        self._enabled.toggled.connect(self._sync_status_pill)
        enabled_hint = QLabel(tr("Allow scheduling and uploads for this channel"))
        enabled_hint.setObjectName("ChDialogMeta")
        esl.addWidget(self._enabled)
        esl.addStretch(1)
        esl.addWidget(enabled_hint)
        pl.addWidget(enabled_strip)

        # Compact Info Banner
        info_banner = QFrame()
        info_banner.setObjectName("ChDialogSubtleStrip")
        ibl = QHBoxLayout(info_banner)
        ibl.setContentsMargins(10, 8, 10, 8)
        ibl.setSpacing(8)
        self._info_icon = QLabel()
        self._info_icon.setProperty("_ytbs_self_themed", True)
        security_note = QLabel(
            tr(
                "Leave Google Account Group blank for an isolated profile per channel. "
                "Set the same Google Account Group name on channels managed by one Google login to share session cookies and switch automatically."
            )
        )
        security_note.setObjectName("ChDialogMeta")
        security_note.setWordWrap(True)
        security_note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        ibl.addWidget(self._info_icon, 0, Qt.AlignmentFlag.AlignTop)
        ibl.addWidget(security_note, 1)
        pl.addWidget(info_banner)

        body.addWidget(prof_card)
        body.addStretch(1)
        root.addLayout(body, 1)

        # ------------------------------------------------------------------
        # 3. Sticky Footer Action Bar
        # ------------------------------------------------------------------
        footer = QFrame()
        footer.setObjectName("ChDialogFooter")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(20, 12, 20, 14)
        fl.setSpacing(8)

        self._error_lbl = QLabel("")
        self._error_lbl.setObjectName("ChDialogError")
        self._error_lbl.setVisible(False)
        fl.addWidget(self._error_lbl)
        fl.addStretch(1)

        self._cancel_btn = QPushButton(tr("Cancel"))
        self._cancel_btn.setObjectName("SecondaryButton")
        self._cancel_btn.setMinimumWidth(96)
        self._cancel_btn.clicked.connect(self.reject)

        self._save_btn = QPushButton(tr("Save Channel" if self._is_edit else "Add Channel"))
        self._save_btn.setObjectName("PrimaryButton")
        self._save_btn.setMinimumWidth(132)
        self._save_btn.setIcon(make_icon("check" if self._is_edit else "plus", "#FFFFFF", 14))
        self._save_btn.setDefault(True)
        self._save_btn.clicked.connect(self._validate_and_accept)

        fl.addWidget(self._cancel_btn)
        fl.addWidget(self._save_btn)
        root.addWidget(footer)

        self._on_notes_changed()
        self._sync_group_badge(cur_grp)
        self.refresh_theme()
        self._name.setFocus()

    def _on_name_changed(self, text: str) -> None:
        cleaned = text.strip()
        if cleaned and self._error_lbl.isVisible():
            self._error_lbl.setVisible(False)
        seed = self._avatar_seed if self._is_edit else (cleaned or "new-channel")
        self._avatar_preview.set_channel(cleaned or "New", seed=seed, avatar_path=self._avatar_path)

    def _on_notes_changed(self) -> None:
        text = self._notes.toPlainText()
        if len(text) > _MAX_NOTES_CHARS:
            cursor = self._notes.textCursor()
            self._notes.blockSignals(True)
            self._notes.setPlainText(text[:_MAX_NOTES_CHARS])
            cursor.setPosition(_MAX_NOTES_CHARS)
            self._notes.setTextCursor(cursor)
            self._notes.blockSignals(False)
            text = text[:_MAX_NOTES_CHARS]
        self._notes_counter.setText(f"{len(text)} / {_MAX_NOTES_CHARS}")

    def _sync_group_badge(self, text: str) -> None:
        grp = str(text or "").strip()
        if grp:
            self._group_mode_badge.set_state(tr("Shared Session"), "custom")
        else:
            self._group_mode_badge.set_state(tr("Isolated"), "inherited")

    def _sync_status_pill(self, checked: bool) -> None:
        if self._is_edit:
            self._status_pill.set_state("Enabled" if checked else "Disabled", "ready" if checked else "disabled")
        else:
            self._status_pill.set_state("New" if checked else "Disabled", "custom" if checked else "disabled")

    def _browse_profile_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, tr("Select Channel Browser Profile Directory"))
        if chosen:
            self._profile_dir.setText(chosen)
            self._profile_dir.setCursorPosition(len(chosen))

    def _validate_and_accept(self) -> None:
        if not self._name.text().strip():
            self._error_lbl.setText(tr("Channel name is required."))
            self._error_lbl.setVisible(True)
            self._name.setFocus()
            return
        self.accept()

    def payload(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "name": self._name.text().strip(),
            "url": self._url.text().strip(),
            "is_enabled": self._enabled.isChecked(),
            "notes": self._notes.toPlainText().strip(),
            "account_group": self._account_group.currentText().strip(),
        }
        profile_dir = self._profile_dir.text().strip()
        if profile_dir:
            data["profile_dir"] = profile_dir
        if self._channel:
            data["id"] = self._channel["id"]
        return data

    def refresh_theme(self) -> None:
        light = is_light_theme()
        accent_ic = "#4F46E5" if light else "#8B93FF"
        info_ic = "#2563EB" if light else "#60A5FA"
        self._id_icon.setPixmap(make_icon("user_card", accent_ic, 15).pixmap(15, 15))
        self._prof_icon.setPixmap(make_icon("settings_gear", accent_ic, 15).pixmap(15, 15))
        self._info_icon.setPixmap(make_icon("info", info_ic, 14).pixmap(14, 14))
        self._avatar_preview.update()
        self._status_pill.refresh_theme()
        self._group_mode_badge.refresh_theme()
