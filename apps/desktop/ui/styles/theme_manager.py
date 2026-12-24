"""Global Light / Dark / System theme manager for BatchPilot."""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QAbstractButton, QApplication, QDialog, QLabel, QMenu, QWidget

_THEME_MODE: str = "dark"  # "system" | "light" | "dark"
_EFFECTIVE_THEME: str = "dark"  # "light" | "dark"
_HAS_APPLIED_THEME: bool = False
_LISTENERS: list[Callable[[str], None]] = []
_OS_SIGNAL_CONNECTED: bool = False
_APPLYING_GUARD: bool = False

_HEX_RE = re.compile(r"#([0-9a-fA-F]{6})\b")

# Palette mapping from BatchPilot's curated Dark QSS tokens -> clean, high-contrast Light Mode palette
_DARK_TO_LIGHT_HEX: dict[str, str] = {
    # App / outer canvas backgrounds
    "#080A0E": "#0F172A",  # Video stage stays crisp dark
    "#0B0E14": "#111827",  # Video preview placeholder stays sleek studio dark
    "#0B0E17": "#F4F6FA",
    "#0D0F14": "#F3F5F9",
    "#0E121D": "#FFFFFF",
    "#0F131F": "#F8FAFC",
    "#0F1420": "#F3F5F9",
    "#101319": "#F4F6FA",
    "#10131B": "#FFFFFF",
    "#101420": "#FFFFFF",
    # Sidebar
    "#11141C": "#EAEFF6",
    "#11151C": "#EAEFF6",
    "#11151E": "#EAEFF6",
    # Elevated cards, headers & input surfaces
    "#111522": "#F8FAFC",
    "#121624": "#FFFFFF",
    "#13171F": "#FFFFFF",
    "#131722": "#FFFFFF",
    "#131726": "#FFFFFF",
    "#232A42": "#E2E8F0",
    "#0F1320": "#F8FAFC",
    "#111624": "#FFFFFF",
    "#121728": "#FFFFFF",
    "#131826": "#F8FAFC",
    "#141926": "#FFFFFF",
    "#151A2B": "#F8FAFC",
    "#161B29": "#F8FAFC",
    "#171D30": "#F1F5F9",
    "#192036": "#F1F5F9",
    "#1B2034": "#F1F5F9",
    "#1B2237": "#EEF2F7",
    "#1B2238": "#F1F5F9",
    "#1D2336": "#F1F5F9",
    "#1E2538": "#E2E8F0",
    "#1E253B": "#E2E8F0",
    "#1F263D": "#E2E8F0",
    "#20263A": "#E2E8F0",
    "#222B45": "#E2E8F0",
    "#232C46": "#E2E8F0",
    "#2A324D": "#CBD5E1",
    "#2A3452": "#CBD5E1",
    "#2B3450": "#CBD5E1",
    "#1B213D": "#EEF2FF",
    "#1E2440": "#EEF2FF",
    "#1E2442": "#EEF2FF",
    "#22294D": "#EEF2FF",
    "#252C52": "#EEF2FF",
    "#2A335C": "#E0E7FF",
    "#172136": "#EFF6FF",
    "#10261F": "#ECFDF5",
    "#11221F": "#ECFDF5",
    "#211419": "#FEF2F2",
    "#2A161D": "#FEF2F2",
    "#1A171E": "#FEF2F2",
    "#34252C": "#FEE2E2",
    "#131822": "#FFFFFF",
    "#131828": "#FFFFFF",
    "#141720": "#FFFFFF",
    "#141822": "#FFFFFF",
    "#141922": "#FFFFFF",
    "#141928": "#F8FAFC",
    "#151923": "#FFFFFF",
    "#151A22": "#FFFFFF",
    "#151B26": "#FFFFFF",
    "#161B23": "#F8FAFC",
    "#171C2E": "#F8FAFC",
    "#181E30": "#FFFFFF",
    "#191E25": "#FFFFFF",
    # Subtle groups, alternate rows & table headers
    "#121620": "#FFFFFF",
    "#151A25": "#F8FAFC",
    "#171C28": "#F1F5F9",
    "#181D2A": "#F8FAFC",
    "#181E27": "#F8FAFC",
    "#191E2B": "#F1F5F9",
    "#192030": "#F1F5F9",
    "#1A1F2C": "#E2E8F0",
    "#1A1F2D": "#F1F5F9",
    "#1A2029": "#F1F5F9",
    "#1A212D": "#F1F5F9",
    "#1B2030": "#E8EEF7",
    "#1C2130": "#F1F5F9",
    "#1C222D": "#F1F5F9",
    "#1D2230": "#EEF2F7",
    "#1D242E": "#F1F5F9",
    "#1E2530": "#F3F6FB",
    "#1E2533": "#EEF2F7",
    # Hover / secondary control fills
    "#1B2032": "#E2E8F0",
    "#1C2235": "#E2E8F0",
    "#1C2338": "#EEF2F7",
    "#1E2330": "#EAEFF7",
    "#1E2332": "#EAEFF7",
    "#1E242E": "#EAEFF7",
    "#1E2438": "#E2E8F0",
    "#1E243B": "#EEF2FF",
    "#1E2536": "#E8EEF7",
    "#1E253A": "#E2E8F0",
    "#1F2735": "#E8EEF7",
    "#202736": "#E6ECF5",
    "#202840": "#EAEFF7",
    "#222936": "#EAEFF7",
    "#222A34": "#E8EEF7",
    "#252D3A": "#E2E8F0",
    "#252E3C": "#E2E8F0",
    "#293341": "#DCE4F0",
    # Indigo active pills / selections
    "#1A2136": "#EEF2FF",
    "#1B2133": "#EEF2FF",
    "#1B2236": "#EEF2FF",
    "#1D2340": "#EEF2FF",
    "#1D243C": "#EEF2FF",
    "#1E2436": "#E0E7FF",
    "#1F2640": "#E8EEFF",
    "#1F2644": "#E8EEFF",
    "#222845": "#E0E7FF",
    "#242A4A": "#E0E7FF",
    "#242B49": "#E0E7FF",
    "#252C42": "#E0E7FF",
    "#252D52": "#E0E7FF",
    "#252E4A": "#E0E7FF",
    "#252E4D": "#E0E7FF",
    "#28315A": "#DCE4FF",
    "#2B3358": "#DCE4FF",
    "#313E63": "#D4DEFF",
    "#35406B": "#CFD9FF",
    "#36407A": "#C7D2FE",
    "#38446B": "#C7D2FE",
    "#3A4580": "#A5B4FC",
    "#3E4680": "#C7D2FE",
    # Borders & dividers
    "#222736": "#DDE4EE",
    "#22293F": "#DCE3EE",
    "#232838": "#DCE3EE",
    "#242C38": "#E2E8F0",
    "#242C3A": "#DCE3EE",
    "#252D45": "#CBD5E1",
    "#262C3D": "#CBD5E1",
    "#262D40": "#CBD5E1",
    "#27304A": "#CBD5E1",
    "#283045": "#CBD5E1",
    "#283347": "#CBD5E1",
    "#2A3145": "#CBD5E1",
    "#2A3248": "#CBD5E1",
    "#2A3342": "#DCE3EE",
    "#2A334A": "#CBD5E1",
    "#2A334D": "#CBD5E1",
    "#2A334E": "#CBD5E1",
    "#2C3347": "#CBD5E1",
    "#2C3646": "#CBD5E1",
    "#2D3752": "#C7D2FE",
    "#2E3752": "#C7D2FE",
    "#2E3760": "#C7D2FE",
    "#2E3849": "#CBD5E1",
    "#2F3954": "#CBD5E1",
    "#303A4A": "#CBD5E1",
    "#303B4C": "#CBD5E1",
    "#323B52": "#C7D2FE",
    "#343E4D": "#CBD5E1",
    "#384457": "#CBD5E1",
    "#3A465C": "#B6C2D4",
    "#3B4666": "#A5B4FC",
    "#3D4763": "#A5B4FC",
    "#3D496E": "#94A3B8",
    "#3F4966": "#A5B4FC",
    "#415068": "#94A3B8",
    "#465469": "#94A3B8",
    "#4E5869": "#94A3B8",
    # Primary & secondary typography
    "#FFFFFF": "#0F172A",
    "#F8FAFC": "#0F172A",
    "#F1F5F9": "#0F172A",
    "#E6ECF5": "#1E293B",
    "#E6E8EF": "#1E293B",
    "#E2E8F0": "#1E293B",
    "#CBD5E1": "#334155",
    "#A3B0C2": "#475569",
    "#9CA5BC": "#475569",
    "#94A0B8": "#475569",
    "#8B95A5": "#64748B",
    "#8A94AC": "#64748B",
    "#7C859C": "#64748B",
    "#758398": "#64748B",
    "#6B778C": "#64748B",
    "#6B748B": "#64748B",
    "#596477": "#94A3B8",
    "#576075": "#94A3B8",
    "#475569": "#94A3B8",
    # Indigo accents & light indigo text
    "#C7D2FE": "#3730A3",
    "#A5AAFF": "#4338CA",
    "#A1A6FF": "#4338CA",
    "#9DA9FF": "#4338CA",
    "#8D93FF": "#4F46E5",
    "#818CF8": "#4F46E5",
    "#7C83FF": "#4F46E5",
    "#6F7BF0": "#4F46E5",
    "#6D79E3": "#4F46E5",
    "#686FE8": "#4338CA",
    "#6366F1": "#4F46E5",
    "#5E6AD2": "#4F46E5",
    "#5860B8": "#4F46E5",
    "#4950A8": "#A5B4FC",
    # Semantic Green (Success)
    "#142B22": "#ECFDF5",
    "#162823": "#ECFDF5",
    "#1A3A2D": "#D1FAE5",
    "#1F6248": "#6EE7B7",
    "#235946": "#6EE7B7",
    "#38C998": "#047857",
    "#6EE7B7": "#047857",
    # Semantic Amber / Warning
    "#241E14": "#FFFBEB",
    "#272116": "#FFFBEB",
    "#282014": "#FFFBEB",
    "#2A1D14": "#FFFBEB",
    "#664920": "#FCD34D",
    "#6B4F1D": "#FCD34D",
    "#6E4F22": "#FCD34D",
    "#7C4A1E": "#FCD34D",
    "#F0AD55": "#B45309",
    "#F59E0B": "#B45309",
    "#F5C77E": "#92400E",
    "#FCD34D": "#92400E",
    # Semantic Red / Danger
    "#1E1A20": "#FEF2F2",
    "#2A161A": "#FEF2F2",
    "#2B1A20": "#FEF2F2",
    "#331B21": "#FEE2E2",
    "#33242A": "#FEF2F2",
    "#3D1C22": "#FEE2E2",
    "#3D2128": "#FEE2E2",
    "#45212A": "#FECACA",
    "#6B2632": "#FCA5A5",
    "#6B474D": "#FCA5A5",
    "#6F2E38": "#F87171",
    "#7D2F3A": "#FCA5A5",
    "#993243": "#F87171",
    "#A33D4B": "#F87171",
    "#F16D75": "#DC2626",
    "#FCA5A5": "#B91C1C",
    "#FFA3A9": "#B91C1C",
    # Additional dark surfaces, borders & calendar tints
    "#0F172A": "#F1F5F9",
    "#131924": "#FFFFFF",
    "#1D2432": "#F1F5F9",
    "#262E3D": "#CBD5E1",
    "#263042": "#CBD5E1",
    "#2A3241": "#DCE3EE",
    "#2B3546": "#CBD5E1",
    "#2D3748": "#CBD5E1",
    "#424E63": "#94A3B8",
    "#49506A": "#94A3B8",
    "#8892B0": "#475569",
    # Calendar & dialog semantic tints
    "#152923": "#ECFDF5",
    "#182336": "#EFF6FF",
    "#1D222B": "#F1F5F9",
    "#1E223D": "#EEF2FF",
    "#282115": "#FFFBEB",
    "#291A20": "#FEF2F2",
    "#2A2112": "#FFFBEB",
    "#78531A": "#FCD34D",
    "#2F191E": "#FEF2F2",
    "#6E2832": "#FCA5A5",
    "#60A5FA": "#2563EB",
    "#93C5FD": "#1D4ED8",
}

_LIGHT_QSS_OVERRIDES = """
/* ============================================================================
   BatchPilot Curated Light Mode Contrast & Polish Overrides
   ============================================================================ */

QPushButton#PrimaryButton,
QWidget#DashboardPage QPushButton#PrimaryButton,
QWidget#QuickUploadPage QPushButton#PrimaryButton,
QWidget#ChannelManagementPage QPushButton#PrimaryButton,
QWidget#DescriptionTemplatePage QPushButton#PrimaryButton,
QWidget#UploadQueuePage QPushButton#PrimaryButton,
QWidget#PublishingCalendarPage QPushButton#PrimaryButton,
QWidget#UploadHistoryPage QPushButton#PrimaryButton,
QWidget#SettingsPage QPushButton#PrimaryButton,
QDialog#BatchRenameDialog QPushButton#PrimaryButton {
    background-color: #4F46E5;
    border: 1px solid #4338CA;
    color: #FFFFFF;
}
QPushButton#PrimaryButton:hover,
QWidget#DashboardPage QPushButton#PrimaryButton:hover,
QWidget#QuickUploadPage QPushButton#PrimaryButton:hover,
QWidget#ChannelManagementPage QPushButton#PrimaryButton:hover,
QWidget#DescriptionTemplatePage QPushButton#PrimaryButton:hover,
QWidget#UploadQueuePage QPushButton#PrimaryButton:hover,
QWidget#PublishingCalendarPage QPushButton#PrimaryButton:hover,
QWidget#UploadHistoryPage QPushButton#PrimaryButton:hover,
QWidget#SettingsPage QPushButton#PrimaryButton:hover,
QDialog#BatchRenameDialog QPushButton#PrimaryButton:hover {
    background-color: #4338CA;
    border-color: #3730A3;
    color: #FFFFFF;
}
QPushButton#PrimaryButton:pressed,
QWidget#DashboardPage QPushButton#PrimaryButton:pressed,
QWidget#QuickUploadPage QPushButton#PrimaryButton:pressed,
QWidget#ChannelManagementPage QPushButton#PrimaryButton:pressed,
QWidget#DescriptionTemplatePage QPushButton#PrimaryButton:pressed,
QWidget#UploadQueuePage QPushButton#PrimaryButton:pressed,
QWidget#PublishingCalendarPage QPushButton#PrimaryButton:pressed,
QWidget#UploadHistoryPage QPushButton#PrimaryButton:pressed,
QWidget#SettingsPage QPushButton#PrimaryButton:pressed,
QDialog#BatchRenameDialog QPushButton#PrimaryButton:pressed {
    background-color: #3730A3;
    color: #FFFFFF;
}
QPushButton#PrimaryButton:disabled,
QWidget#DashboardPage QPushButton#PrimaryButton:disabled,
QWidget#QuickUploadPage QPushButton#PrimaryButton:disabled,
QWidget#ChannelManagementPage QPushButton#PrimaryButton:disabled,
QWidget#DescriptionTemplatePage QPushButton#PrimaryButton:disabled,
QWidget#UploadQueuePage QPushButton#PrimaryButton:disabled,
QWidget#PublishingCalendarPage QPushButton#PrimaryButton:disabled,
QWidget#UploadHistoryPage QPushButton#PrimaryButton:disabled,
QWidget#SettingsPage QPushButton#PrimaryButton:disabled,
QDialog#BatchRenameDialog QPushButton#PrimaryButton:disabled {
    background-color: #E2E8F0;
    border-color: #CBD5E1;
    color: #94A3B8;
}

QPushButton#AccentButton,
QWidget#DashboardPage QPushButton#AccentButton,
QWidget#QuickUploadPage QPushButton#AccentButton,
QWidget#SettingsPage QPushButton#AccentButton {
    background-color: #4F46E5;
    border: 1px solid #4338CA;
    color: #FFFFFF;
}
QPushButton#AccentButton:hover,
QWidget#DashboardPage QPushButton#AccentButton:hover,
QWidget#QuickUploadPage QPushButton#AccentButton:hover,
QWidget#SettingsPage QPushButton#AccentButton:hover {
    background-color: #4338CA;
    border-color: #3730A3;
    color: #FFFFFF;
}

QWidget#SettingsPage QPushButton#AccentButton {
    background-color: #EEF2FF;
    border: 1px solid #A5B4FC;
    color: #3730A3;
}
QWidget#SettingsPage QPushButton#AccentButton:hover {
    background-color: #E0E7FF;
    border-color: #6366F1;
    color: #312E81;
}
QWidget#SettingsPage QWidget#SettingsTransparentHost {
    background: transparent;
    border: none;
}
QWidget#SettingsPage QFrame#SettingsCard,
QWidget#SettingsPage QFrame#AboutCard,
QWidget#SettingsPage QFrame#ChKpiCard {
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
}
QWidget#SettingsPage QFrame#ChKpiCard[tone="connected"] {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #ECFDF5, stop:1 #FFFFFF);
    border-color: #A7F3D0;
}
QWidget#SettingsPage QFrame#ChKpiCard[tone="warning"] {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #FFFBEB, stop:1 #FFFFFF);
    border-color: #FCD34D;
}
QWidget#SettingsPage QFrame#ChKpiCard[tone="info"] {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #EFF6FF, stop:1 #FFFFFF);
    border-color: #BFDBFE;
}
QWidget#SettingsPage QLabel#ChKpiValue,
QWidget#SettingsPage QLabel#AboutAppTitle,
QWidget#SettingsPage QLabel#SettingRowTitle {
    color: #0F172A;
}
QWidget#SettingsPage QLabel#AboutTagline,
QWidget#SettingsPage QLabel#SettingsInfoText,
QWidget#SettingsPage QCheckBox {
    color: #334155;
}
QWidget#SettingsPage QFrame#SettingsDetectBanner {
    background-color: #ECFDF5;
    border: 1px solid #A7F3D0;
}
QWidget#SettingsPage QLabel#SettingsDetectText {
    color: #047857;
}
QWidget#SettingsPage QFrame#SettingsSegHost {
    background-color: #F1F5F9;
    border: 1px solid #CBD5E1;
}
QWidget#SettingsPage QPushButton#ViewSegBtn {
    color: #475569;
}
QWidget#SettingsPage QPushButton#ViewSegBtn:hover {
    background-color: #E2E8F0;
    color: #0F172A;
}
QWidget#SettingsPage QPushButton#ViewSegBtn[active="true"] {
    background-color: #4F46E5;
    border: 1px solid #4338CA;
    color: #FFFFFF;
}
QWidget#SettingsPage QPushButton#SettingsLogFilterChip {
    background-color: #F1F5F9;
    border: 1px solid #CBD5E1;
    color: #475569;
}
QWidget#SettingsPage QPushButton#SettingsLogFilterChip:hover {
    background-color: #E2E8F0;
    color: #0F172A;
}
QWidget#SettingsPage QPushButton#SettingsLogFilterChip[active="true"] {
    background-color: #EEF2FF;
    border-color: #4F46E5;
    color: #3730A3;
}
QWidget#SettingsPage QTableWidget#SettingsTable {
    background-color: #FFFFFF;
    alternate-background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
    selection-background-color: #EEF2FF;
    selection-color: #0F172A;
}
QWidget#SettingsPage QTableWidget#SettingsTable QHeaderView::section {
    background-color: #F1F5F9;
    color: #475569;
    border-bottom: 1px solid #E2E8F0;
}
QWidget#SettingsPage QTableWidget#SettingsTable::item {
    border: none;
    border-bottom: 1px solid #F1F5F9;
}
QWidget#SettingsPage QTableWidget#SettingsTable::item:hover {
    background-color: #F1F5F9;
}
QWidget#SettingsPage QTableWidget#SettingsTable::item:selected {
    background-color: #EEF2FF;
    color: #0F172A;
}
QWidget#SettingsPage QPlainTextEdit#SettingsLogView {
    background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
    color: #1E293B;
}

QPushButton#SecondaryButton,
QWidget#DashboardPage QPushButton#SecondaryButton,
QWidget#QuickUploadPage QPushButton#SecondaryButton,
QWidget#ChannelManagementPage QPushButton#SecondaryButton,
QWidget#DescriptionTemplatePage QPushButton#SecondaryButton,
QWidget#UploadQueuePage QPushButton#SecondaryButton,
QWidget#PublishingCalendarPage QPushButton#SecondaryButton,
QWidget#UploadHistoryPage QPushButton#SecondaryButton,
QWidget#SettingsPage QPushButton#SecondaryButton,
QDialog#BatchRenameDialog QPushButton#SecondaryButton {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    color: #1E293B;
}
QPushButton#SecondaryButton:hover,
QWidget#DashboardPage QPushButton#SecondaryButton:hover,
QWidget#QuickUploadPage QPushButton#SecondaryButton:hover,
QWidget#ChannelManagementPage QPushButton#SecondaryButton:hover,
QWidget#DescriptionTemplatePage QPushButton#SecondaryButton:hover,
QWidget#UploadQueuePage QPushButton#SecondaryButton:hover,
QWidget#PublishingCalendarPage QPushButton#SecondaryButton:hover,
QWidget#UploadHistoryPage QPushButton#SecondaryButton:hover,
QWidget#SettingsPage QPushButton#SecondaryButton:hover,
QDialog#BatchRenameDialog QPushButton#SecondaryButton:hover {
    background-color: #F1F5F9;
    border-color: #94A3B8;
    color: #0F172A;
}

QPushButton#DangerButton,
QWidget#DashboardPage QPushButton#DangerButton,
QWidget#QuickUploadPage QPushButton#DangerButton,
QWidget#ChannelManagementPage QPushButton#DangerButton,
QWidget#DescriptionTemplatePage QPushButton#DangerButton,
QWidget#UploadQueuePage QPushButton#DangerButton,
QWidget#PublishingCalendarPage QPushButton#DangerButton,
QWidget#UploadHistoryPage QPushButton#DangerButton,
QWidget#SettingsPage QPushButton#DangerButton {
    background-color: #FEF2F2;
    border: 1px solid #FCA5A5;
    color: #B91C1C;
}
QPushButton#DangerButton:hover,
QWidget#DashboardPage QPushButton#DangerButton:hover,
QWidget#QuickUploadPage QPushButton#DangerButton:hover,
QWidget#ChannelManagementPage QPushButton#DangerButton:hover,
QWidget#DescriptionTemplatePage QPushButton#DangerButton:hover,
QWidget#UploadQueuePage QPushButton#DangerButton:hover,
QWidget#PublishingCalendarPage QPushButton#DangerButton:hover,
QWidget#UploadHistoryPage QPushButton#DangerButton:hover,
QWidget#SettingsPage QPushButton#DangerButton:hover {
    background-color: #FEE2E2;
    border-color: #F87171;
    color: #991B1B;
}
QWidget#UploadQueuePage QPushButton#DangerButton:disabled,
QWidget#UploadHistoryPage QPushButton#DangerButton:disabled,
QWidget#PublishingCalendarPage QPushButton#DangerButton:disabled {
    background-color: #F1F5F9;
    border: 1px solid #E2E8F0;
    color: #94A3B8;
}

QPushButton#AutoUploadPresetBtn {
    background-color: #F1F5F9;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    padding: 3px 9px;
    font-size: 11px;
    font-weight: 600;
    color: #334155;
}
QPushButton#AutoUploadPresetBtn:hover {
    background-color: #EEF2FF;
    border-color: #6366F1;
    color: #3730A3;
}
QPushButton#AutoUploadPresetBtn:pressed {
    background-color: #E0E7FF;
    border-color: #4F46E5;
}

QDialog#AutoUploadScheduleDialog {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #E2E8F0;
}
QDialog#AutoUploadScheduleDialog QLabel#AutoUploadDialogTitle {
    font-size: 15px;
    font-weight: 700;
    color: #0F172A;
    background: transparent;
}
QDialog#AutoUploadScheduleDialog QLabel#AutoUploadDialogSubtitle {
    font-size: 11px;
    color: #64748B;
    background: transparent;
}
QDialog#AutoUploadScheduleDialog QFrame#AutoUploadWarnBox {
    background-color: #FFFBEB;
    border: 1px solid #FDE68A;
    border-radius: 8px;
}
QDialog#AutoUploadScheduleDialog QLabel#AutoUploadWarnTitle {
    font-size: 11px;
    font-weight: 600;
    color: #92400E;
    border: none;
    background: transparent;
}
QDialog#AutoUploadScheduleDialog QCheckBox#AutoUploadWarnCheck {
    font-size: 11px;
    color: #78350F;
    background: transparent;
}
QDialog#AutoUploadScheduleDialog QPushButton#SecondaryButton {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 8px;
    padding: 6px 14px;
    color: #1E293B;
    font-weight: 600;
}
QDialog#AutoUploadScheduleDialog QPushButton#SecondaryButton:hover {
    background-color: #F1F5F9;
    border-color: #94A3B8;
}
QDialog#AutoUploadScheduleDialog QPushButton#DangerButton {
    background-color: #FEF2F2;
    border: 1px solid #FCA5A5;
    border-radius: 8px;
    padding: 6px 14px;
    color: #B91C1C;
    font-weight: 600;
}
QDialog#AutoUploadScheduleDialog QPushButton#DangerButton:hover {
    background-color: #FEE2E2;
    border-color: #F87171;
    color: #991B1B;
}
QDialog#AutoUploadScheduleDialog QPushButton#PrimaryButton {
    background-color: #4F46E5;
    border: 1px solid #4338CA;
    border-radius: 8px;
    padding: 6px 16px;
    color: #FFFFFF;
    font-weight: 600;
}
QDialog#AutoUploadScheduleDialog QPushButton#PrimaryButton:hover {
    background-color: #4338CA;
}
QDialog#AutoUploadScheduleDialog QPushButton#PrimaryButton:disabled {
    background-color: #E2E8F0;
    border-color: #CBD5E1;
    color: #94A3B8;
}

QWidget#UQCellHost,
QWidget#HistoryCellHost {
    background: transparent;
    border: none;
}
QLabel#UQThumbLabel,
QLabel#UQChannelAvatarLabel,
QLabel#UHThumbLabel,
QLabel#UHChannelAvatarLabel {
    background: transparent;
    border: none;
}
QLabel#UQCellPctLabel {
    background: transparent;
    font-size: 11px;
    font-weight: 600;
    min-width: 34px;
}

QPushButton#NavButton {
    color: #475569;
}
QPushButton#NavButton:hover {
    background-color: #E0E7F1;
    color: #0F172A;
}
QPushButton#NavButton[active="true"] {
    background-color: #E0E7FF;
    color: #3730A3;
    border-left: 3px solid #4F46E5;
}

QPushButton#ViewSegBtn[active="true"],
QWidget#PublishingCalendarPage QPushButton#ViewSegBtn[active="true"],
QWidget#QuickUploadPage QRadioButton#SegmentedOption:checked {
    background-color: #E0E7FF;
    border: 1px solid #6366F1;
    color: #312E81;
}

QFrame#CalDayCell,
QWidget#PublishingCalendarPage QFrame#CalDayCell {
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
}
QFrame#CalDayCell[outside="true"],
QWidget#PublishingCalendarPage QFrame#CalDayCell[outside="true"] {
    background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
}
QFrame#CalDayCell[today="true"],
QWidget#PublishingCalendarPage QFrame#CalDayCell[today="true"] {
    background-color: #EEF2FF;
    border: 1px solid #6366F1;
}

QTableWidget, QTableView {
    selection-background-color: #E0E7FF;
    selection-color: #1E1B4B;
}

QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDateEdit, QTimeEdit, QDateTimeEdit {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    color: #0F172A;
    selection-background-color: #C7D2FE;
    selection-color: #1E1B4B;
}

QComboBox QAbstractItemView {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    selection-background-color: #E0E7FF;
    selection-color: #1E1B4B;
    color: #0F172A;
}

QToolTip {
    background-color: #0F172A;
    color: #F8FAFC;
    border: 1px solid #334155;
}

QWidget#QuickUploadPage QLabel#StepPill {
    background-color: #E0E7FF;
    color: #3730A3;
    border: 1px solid #C7D2FE;
}

QWidget#QuickUploadPage QToolButton#DateStepBtn {
    background-color: #F1F5F9;
}
QWidget#QuickUploadPage QToolButton#DateStepBtn:hover {
    background-color: #E2E8F0;
}
QWidget#QuickUploadPage QToolButton#DateStepBtn:pressed {
    background-color: #C7D2FE;
}

QWidget#QuickUploadPage QFrame#SettingTileCard[active="true"] {
    background-color: #EEF2FF;
    border: 1px solid #4F46E5;
}

QWidget#QuickUploadPage QPushButton#InspectorTabBtn[active="true"] {
    background-color: #4F46E5;
    border: 1px solid #4338CA;
    color: #FFFFFF;
}

QWidget#QuickUploadPage QPushButton#TutorialBtn {
    background-color: #EEF2FF;
    border: 1px solid #C7D2FE;
    color: #4338CA;
}

QWidget#QuickUploadPage QPushButton#TutorialBtn:hover {
    background-color: #E0E7FF;
    border-color: #6366F1;
    color: #312E81;
}

QWidget#QuickUploadPage QLabel#GridDurationPill {
    background-color: #0F172A;
    border: 1px solid #334155;
    color: #F8FAFC;
}

QWidget#QuickUploadPage QFrame#MediaGridThumbBox {
    background-color: #111827;
    border: 1px solid #CBD5E1;
}

QWidget#QuickUploadPage QFrame#VideoPlayerFrame {
    background-color: #F8FAFC;
    border: 1px solid #CBD5E1;
}

QWidget#QuickUploadPage QFrame#PlayerTransportBar {
    background-color: #FFFFFF;
    border-top: 1px solid #CBD5E1;
}

QDialog#BatchRenameDialog QLabel#DialogTitle {
    color: #0F172A;
}

QDialog#BatchRenameDialog QPushButton#PrimaryButton {
    background-color: #4F46E5;
    border: 1px solid #4338CA;
    color: #FFFFFF;
}

QDialog#BatchRenameDialog QPushButton#PrimaryButton:hover {
    background-color: #4338CA;
}

/* Batch Upload -> Publish Light Mode */
QWidget#QuickUploadPage QFrame#ProgressCard,
QWidget#QuickUploadPage QFrame#CurrentUploadCard,
QWidget#QuickUploadPage QFrame#QueueCard,
QWidget#QuickUploadPage QFrame#LiveActivityCard,
QWidget#QuickUploadPage QFrame#PublishSummaryBar {
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 14px;
}

QWidget#QuickUploadPage QLabel#PublishElapsedLabel {
    color: #64748B;
    background: transparent;
}

QWidget#QuickUploadPage QLabel#PublishHeadline,
QWidget#QuickUploadPage QLabel#PublishKpiValue {
    color: #0F172A;
    background: transparent;
}

QWidget#QuickUploadPage QFrame#PublishKpiDivider {
    background-color: #E2E8F0;
    border: none;
    max-width: 1px;
}

QWidget#QuickUploadPage QLabel#CurrentUploadPctLabel {
    color: #1E293B;
    background: transparent;
}

QWidget#QuickUploadPage QPushButton#AccentLinkButton {
    background: transparent;
    border: none;
    color: #4F46E5;
}

QWidget#QuickUploadPage QPushButton#AccentLinkButton:hover {
    color: #4338CA;
}

/* Channel Management Light Mode Overrides */
QWidget#ChannelManagementPage QFrame#ChCard,
QWidget#ChannelManagementPage QFrame#ChKpiCard {
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
}
QWidget#ChannelManagementPage QFrame#ChKpiCard[tone="connected"] {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #ECFDF5, stop:1 #FFFFFF);
    border-color: #A7F3D0;
}
QWidget#ChannelManagementPage QFrame#ChKpiCard[active="true"] {
    border: 1px solid #4F46E5;
}
QWidget#ChannelManagementPage QFrame#ChKpiCard[tone="connected"][active="true"] {
    border: 1px solid #059669;
}
QWidget#ChannelManagementPage QLabel#ChKpiValue,
QWidget#ChannelManagementPage QLabel#ChCardName,
QWidget#ChannelManagementPage QLabel#ChCardMetricVal,
QWidget#DashboardPage QLabel#ChCardName,
QWidget#DashboardPage QLabel#ChCardMetricVal,
QWidget#ChannelManagementPage QLabel#ChHeroName,
QWidget#ChannelManagementPage QLabel#ChHeroStatVal,
QWidget#ChannelManagementPage QLabel#ChKvValue {
    color: #0F172A;
}
QWidget#ChannelManagementPage QLabel#ChHeroHandle {
    color: #4F46E5;
}
QWidget#ChannelManagementPage QFrame#ChannelListCard,
QWidget#DashboardPage QFrame#ChannelListCard {
    background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
}
QWidget#ChannelManagementPage QFrame#ChannelListCard:hover,
QWidget#DashboardPage QFrame#ChannelListCard:hover {
    background-color: #F1F5F9;
    border-color: #CBD5E1;
}
QWidget#ChannelManagementPage QFrame#ChannelListCard[selected="true"],
QWidget#DashboardPage QFrame#ChannelListCard[selected="true"] {
    background-color: #EEF2FF;
    border: 1px solid #6366F1;
}
QWidget#DashboardPage QScrollArea#DashChListScroll,
QWidget#DashboardPage QWidget#DashScrollHost {
    background: transparent;
    border: none;
}
QWidget#TransparentHost {
    background: transparent;
    border: none;
}
QWidget#PublishingCalendarPage QPushButton#ViewSegBtn[active="true"] {
    background-color: #4F46E5;
    border: 1px solid #4338CA;
    color: #FFFFFF;
}
QWidget#PublishingCalendarPage QLabel#CalPeriodLabel,
QWidget#PublishingCalendarPage QLabel#CalDetailTitle {
    color: #0F172A;
}
QWidget#ChannelManagementPage QFrame#ChActionFooter,
QWidget#ChannelManagementPage QFrame#ChInspHeader {
    background-color: #FFFFFF;
    border-color: #E2E8F0;
}
QWidget#ChannelManagementPage QPushButton#InspectorTabBtn {
    background-color: #F1F5F9;
    border: 1px solid #CBD5E1;
    color: #475569;
}
QWidget#ChannelManagementPage QPushButton#InspectorTabBtn:hover {
    background-color: #E2E8F0;
    color: #0F172A;
}
QWidget#ChannelManagementPage QPushButton#InspectorTabBtn[active="true"] {
    background-color: #4F46E5;
    border: 1px solid #4338CA;
    color: #FFFFFF;
}
QWidget#ChannelManagementPage QPushButton#AccentButton {
    background-color: #4F46E5;
    border: 1px solid #4338CA;
    color: #FFFFFF;
}

/* Description Template Light Mode Overrides */
QWidget#DescriptionTemplatePage QFrame#DescCard,
QWidget#DescriptionTemplatePage QFrame#ChKpiCard {
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
}
QWidget#DescriptionTemplatePage QFrame#ChKpiCard[tone="connected"] {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #ECFDF5, stop:1 #FFFFFF);
    border-color: #A7F3D0;
}
QWidget#DescriptionTemplatePage QFrame#ChKpiCard[active="true"] {
    border: 1px solid #4F46E5;
}
QWidget#DescriptionTemplatePage QFrame#ChKpiCard[tone="connected"][active="true"] {
    border: 1px solid #059669;
}
QWidget#DescriptionTemplatePage QLabel#ChKpiValue,
QWidget#DescriptionTemplatePage QLabel#TplCardName {
    color: #0F172A;
}
QWidget#DescriptionTemplatePage QLabel#TplCardMeta {
    color: #64748B;
}
QWidget#DescriptionTemplatePage QLabel#TplMiniPill {
    background-color: #EEF2FF;
    border: 1px solid #C7D2FE;
    color: #4338CA;
}
QWidget#DescriptionTemplatePage QLabel#TplVersionSnippet {
    color: #334155;
}
QWidget#DescriptionTemplatePage QFrame#TemplateListCard,
QWidget#DescriptionTemplatePage QFrame#VersionTimelineCard {
    background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
}
QWidget#DescriptionTemplatePage QFrame#TemplateListCard:hover,
QWidget#DescriptionTemplatePage QFrame#VersionTimelineCard:hover {
    background-color: #F1F5F9;
    border-color: #CBD5E1;
}
QWidget#DescriptionTemplatePage QFrame#TemplateListCard[selected="true"] {
    background-color: #EEF2FF;
    border: 1px solid #6366F1;
}
QWidget#DescriptionTemplatePage QFrame#VersionTimelineCard[loaded="true"] {
    background-color: #FFFBEB;
    border: 1px solid #FCD34D;
}
QWidget#DescriptionTemplatePage QFrame#DescValidationStrip {
    background-color: #ECFDF5;
    border-top: 1px solid #A7F3D0;
}
QWidget#DescriptionTemplatePage QFrame#DescValidationStrip[tone="warning"] {
    background-color: #FFFBEB;
    border-top: 1px solid #FCD34D;
}
QWidget#DescriptionTemplatePage QFrame#DescValidationStrip[tone="error"] {
    background-color: #FEF2F2;
    border-top: 1px solid #FCA5A5;
}
QWidget#DescriptionTemplatePage QPushButton#InspectorTabBtn {
    background-color: #F1F5F9;
    border: 1px solid #CBD5E1;
    color: #475569;
}
QWidget#DescriptionTemplatePage QPushButton#InspectorTabBtn:hover {
    background-color: #E2E8F0;
    color: #0F172A;
}
QWidget#DescriptionTemplatePage QPushButton#InspectorTabBtn[active="true"] {
    background-color: #4F46E5;
    border: 1px solid #4338CA;
    color: #FFFFFF;
}
QWidget#DescriptionTemplatePage QPushButton#VarChipBtn {
    background-color: #EEF2FF;
    border: 1px solid #C7D2FE;
    color: #4338CA;
}
QWidget#DescriptionTemplatePage QPushButton#VarChipBtn:hover {
    background-color: #E0E7FF;
    border-color: #6366F1;
    color: #312E81;
}
QWidget#DescriptionTemplatePage QComboBox#TplCategoryCombo QLineEdit {
    background-color: transparent;
    border: none;
}

/* Upload Queue Light Mode Overrides */
QWidget#UploadQueuePage QFrame#UQCard,
QWidget#UploadQueuePage QFrame#ChKpiCard {
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
}
QWidget#UploadQueuePage QFrame#ChKpiCard[tone="connected"] {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #ECFDF5, stop:1 #FFFFFF);
    border-color: #A7F3D0;
}
QWidget#UploadQueuePage QFrame#ChKpiCard[active="true"] {
    border: 1px solid #4F46E5;
}
QWidget#UploadQueuePage QFrame#ChKpiCard[tone="connected"][active="true"] {
    border: 1px solid #059669;
}
QWidget#UploadQueuePage QLabel#ChKpiValue,
QWidget#UploadQueuePage QLabel#UQVideoTitleLabel,
QWidget#UploadQueuePage QLabel#UQKvValue {
    color: #0F172A;
}
QWidget#UploadQueuePage QLabel#UQVideoSubLabel,
QWidget#UploadQueuePage QLabel#UQChannelNameLabel {
    color: #475569;
}
QWidget#UploadQueuePage QFrame#UQErrorStrip {
    background-color: #FEF2F2;
    border: 1px solid #FCA5A5;
}
QWidget#UploadQueuePage QFrame#UQDiagBanner {
    background-color: #EEF2FF;
    border: 1px solid #A5B4FC;
}
QWidget#UploadQueuePage QFrame#DangerZoneCard {
    background-color: #FEF2F2;
    border: 1px solid #FCA5A5;
}
QWidget#UploadQueuePage QLabel#DangerZoneTitle {
    color: #B91C1C;
}
QWidget#UploadQueuePage QPushButton#UQCollapsibleHeader {
    color: #1E293B;
}
QWidget#UploadQueuePage QPushButton#UQCollapsibleHeader:hover {
    background-color: #E2E8F0;
    color: #0F172A;
}
QWidget#UploadQueuePage QPushButton#AccentButton {
    background-color: #4F46E5;
    border: 1px solid #4338CA;
    color: #FFFFFF;
}
QWidget#UploadQueuePage QPushButton#AccentButton:hover {
    background-color: #4338CA;
}
QWidget#UploadQueuePage QTableWidget#UQTable {
    background-color: #FFFFFF;
    alternate-background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
    selection-background-color: #EEF2FF;
    selection-color: #0F172A;
}
QWidget#UploadQueuePage QTableWidget#UQTable QHeaderView::section {
    background-color: #F1F5F9;
    color: #475569;
    border-bottom: 1px solid #E2E8F0;
}
QWidget#UploadQueuePage QTableWidget#UQTable::item {
    border: none;
    border-bottom: 1px solid #F1F5F9;
}
QWidget#UploadQueuePage QTableWidget#UQTable::item:hover {
    background-color: #F1F5F9;
}
QWidget#UploadQueuePage QTableWidget#UQTable::item:selected {
    background-color: #EEF2FF;
    color: #0F172A;
}

/* Upload Queue Segmented Switcher & Upload Progress View Light Mode */
QWidget#UploadQueuePage QFrame#UQSegHost {
    background-color: #F1F5F9;
    border: 1px solid #CBD5E1;
}
QWidget#UploadQueuePage QPushButton#ViewSegBtn {
    color: #475569;
}
QWidget#UploadQueuePage QPushButton#ViewSegBtn:hover {
    background-color: #E2E8F0;
    color: #0F172A;
}
QWidget#UploadQueuePage QPushButton#ViewSegBtn[active="true"] {
    background-color: #4F46E5;
    border: 1px solid #4338CA;
    color: #FFFFFF;
}
QWidget#UploadQueuePage QFrame#ProgressCard,
QWidget#UploadQueuePage QFrame#CurrentUploadCard,
QWidget#UploadQueuePage QFrame#QueueCard,
QWidget#UploadQueuePage QFrame#LiveActivityCard,
QWidget#UploadQueuePage QFrame#PublishSummaryBar {
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 14px;
}
QWidget#UploadQueuePage QLabel#PublishElapsedLabel {
    color: #64748B;
    background: transparent;
}
QWidget#UploadQueuePage QLabel#PublishHeadline,
QWidget#UploadQueuePage QLabel#PublishKpiValue {
    color: #0F172A;
    background: transparent;
}
QWidget#UploadQueuePage QFrame#PublishKpiDivider {
    background-color: #E2E8F0;
    border: none;
    max-width: 1px;
}
QWidget#UploadQueuePage QLabel#CurrentUploadPctLabel {
    color: #1E293B;
    background: transparent;
}
QWidget#UploadQueuePage QPushButton#AccentLinkButton {
    background: transparent;
    border: none;
    color: #4F46E5;
}
QWidget#UploadQueuePage QPushButton#AccentLinkButton:hover {
    color: #3730A3;
}
QWidget#UploadQueuePage QPushButton#QueueUrlLinkButton {
    background: transparent;
    border: none;
    color: #2563EB;
}
QWidget#UploadQueuePage QPushButton#QueueUrlLinkButton:hover {
    color: #1D4ED8;
    text-decoration: underline;
}
QWidget#UploadQueuePage QTableWidget#LiveProgressTable {
    background-color: transparent;
    border: none;
    gridline-color: transparent;
    selection-background-color: #EEF2FF;
    selection-color: #0F172A;
}
QWidget#UploadQueuePage QTableWidget#LiveProgressTable QHeaderView::section {
    background-color: transparent;
    color: #64748B;
    border: none;
    border-bottom: 1px solid #E2E8F0;
}
QWidget#UploadQueuePage QTableWidget#LiveProgressTable::item {
    border-bottom: 1px solid #EEF2F7;
}
QWidget#UploadQueuePage QTableWidget#LiveProgressTable::item:hover {
    background-color: #F8FAFC;
}
QWidget#UploadQueuePage QProgressBar#BatchUploadProgressBar {
    background-color: #E2E8F0;
    border: none;
    border-radius: 5px;
    min-height: 10px;
    max-height: 10px;
}
QWidget#UploadQueuePage QProgressBar#BatchUploadProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6366F1, stop:1 #4F46E5);
    border-radius: 5px;
}
QWidget#UploadQueuePage QWidget#QuickScrollHost,
QWidget#UploadQueuePage QFrame#LiveActivityFeedHost QScrollArea {
    background: transparent;
    border: none;
}

/* Upload History Light Mode Overrides */
QWidget#UploadHistoryPage QFrame#HistoryCard,
QWidget#UploadHistoryPage QFrame#ChKpiCard {
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
}
QWidget#UploadHistoryPage QFrame#ChKpiCard[tone="connected"] {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #ECFDF5, stop:1 #FFFFFF);
    border-color: #A7F3D0;
}
QWidget#UploadHistoryPage QFrame#ChKpiCard[tone="warning"] {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #FFFBEB, stop:1 #FFFFFF);
    border-color: #FCD34D;
}
QWidget#UploadHistoryPage QFrame#ChKpiCard[tone="info"] {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #EFF6FF, stop:1 #FFFFFF);
    border-color: #BFDBFE;
}
QWidget#UploadHistoryPage QFrame#ChKpiCard[active="true"] {
    border: 1px solid #4F46E5;
}
QWidget#UploadHistoryPage QFrame#ChKpiCard[tone="connected"][active="true"] {
    border: 1px solid #059669;
}
QWidget#UploadHistoryPage QFrame#ChKpiCard[tone="warning"][active="true"] {
    border: 1px solid #D97706;
}
QWidget#UploadHistoryPage QFrame#ChKpiCard[tone="info"][active="true"] {
    border: 1px solid #2563EB;
}
QWidget#UploadHistoryPage QLabel#ChKpiValue,
QWidget#UploadHistoryPage QLabel#HistoryHeroTitle,
QWidget#UploadHistoryPage QLabel#UHVideoTitleLabel,
QWidget#UploadHistoryPage QLabel#HistoryKvValue,
QWidget#UploadHistoryPage QLabel#HistoryLogMsg {
    color: #0F172A;
}
QWidget#UploadHistoryPage QLabel#UHVideoSubLabel,
QWidget#UploadHistoryPage QLabel#UHChannelNameLabel {
    color: #475569;
}
QWidget#UploadHistoryPage QFrame#HistoryMilestoneCard,
QWidget#UploadHistoryPage QFrame#HistoryKvCard,
QWidget#UploadHistoryPage QFrame#HistoryMiniCard {
    background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
}
QWidget#UploadHistoryPage QFrame#HistoryErrorStrip {
    background-color: #FEF2F2;
    border: 1px solid #FCA5A5;
}
QWidget#UploadHistoryPage QLabel#HistoryErrorText {
    color: #B91C1C;
}
QWidget#UploadHistoryPage QPushButton#HistoryDatePresetBtn,
QWidget#UploadHistoryPage QPushButton#HistoryLogFilterChip {
    background-color: #F1F5F9;
    border: 1px solid #CBD5E1;
    color: #475569;
}
QWidget#UploadHistoryPage QPushButton#HistoryDatePresetBtn:hover,
QWidget#UploadHistoryPage QPushButton#HistoryLogFilterChip:hover {
    background-color: #E2E8F0;
    color: #0F172A;
}
QWidget#UploadHistoryPage QPushButton#HistoryDatePresetBtn[active="true"],
QWidget#UploadHistoryPage QPushButton#HistoryLogFilterChip[active="true"] {
    background-color: #EEF2FF;
    border-color: #4F46E5;
    color: #3730A3;
}
QWidget#UploadHistoryPage QPushButton#InspectorTabBtn {
    background-color: #F1F5F9;
    border: 1px solid #CBD5E1;
    color: #475569;
}
QWidget#UploadHistoryPage QPushButton#InspectorTabBtn:hover {
    background-color: #E2E8F0;
    color: #0F172A;
}
QWidget#UploadHistoryPage QPushButton#InspectorTabBtn[active="true"] {
    background-color: #4F46E5;
    border: 1px solid #4338CA;
    color: #FFFFFF;
}
QWidget#UploadHistoryPage QWidget#HistoryTransparentHost {
    background: transparent;
    border: none;
}
QWidget#UploadHistoryPage QPushButton#HistoryCollapsibleHeader {
    background-color: #F1F5F9;
    border: 1px solid #CBD5E1;
    color: #1E293B;
}
QWidget#UploadHistoryPage QPushButton#HistoryCollapsibleHeader:hover {
    background-color: #E2E8F0;
    color: #0F172A;
}
QWidget#UploadHistoryPage QTableWidget#HistoryTable {
    background-color: #FFFFFF;
    alternate-background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
    selection-background-color: #EEF2FF;
    selection-color: #0F172A;
}
QWidget#UploadHistoryPage QTableWidget#HistoryTable QHeaderView::section {
    background-color: #F1F5F9;
    color: #475569;
    border-bottom: 1px solid #E2E8F0;
}
QWidget#UploadHistoryPage QTableWidget#HistoryTable::item {
    border: none;
    border-bottom: 1px solid #F1F5F9;
}
QWidget#UploadHistoryPage QTableWidget#HistoryTable::item:hover {
    background-color: #F1F5F9;
}
QWidget#UploadHistoryPage QTableWidget#HistoryTable::item:selected {
    background-color: #EEF2FF;
    color: #0F172A;
}
QWidget#UploadHistoryPage QPlainTextEdit#HistoryDetailsBox {
    background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
    color: #1E293B;
}
QWidget#UploadHistoryPage QListWidget#HistoryFeedList {
    background: transparent;
    color: #0F172A;
}
QDialog#ResolveManualDialog,
QDialog#ScreenshotViewerDialog {
    background-color: #F8FAFC;
    color: #0F172A;
}
QDialog#ResolveManualDialog QLabel#DialogTitle,
QDialog#ScreenshotViewerDialog QLabel#DialogTitle {
    color: #0F172A;
}
QWidget#ChannelManagementPage QFrame#DangerZoneCard,
QDialog#DangerConfirmDialog QFrame#DangerZoneCard {
    background-color: #FEF2F2;
    border: 1px solid #FCA5A5;
}
QWidget#ChannelManagementPage QLabel#DangerZoneTitle {
    color: #B91C1C;
}
QWidget#ChannelManagementPage QLabel#DangerZoneHint {
    color: #7F1D1D;
}
QWidget#ChannelManagementPage QFrame#ChCard QScrollArea#ChListScroll,
QWidget#ChannelManagementPage QFrame#ChCard QWidget#ChScrollHost {
    background-color: transparent;
}
QWidget#ChannelManagementPage QToolButton#ChIconBtn,
QWidget#ChannelManagementPage QToolButton#ChPagerBtn {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
}
QWidget#ChannelManagementPage QToolButton#ChIconBtn:hover,
QWidget#ChannelManagementPage QToolButton#ChPagerBtn:hover {
    background-color: #F1F5F9;
}
QWidget#ChannelManagementPage QComboBox::down-arrow {
    border-top-color: #475569;
}

/* Add / Edit Channel, Upload Settings & Schedule Profile Dialogs Light Mode Overrides */
QWidget#ChannelManagementPage QPushButton#ChConfigTileBtn {
    background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
}
QWidget#ChannelManagementPage QPushButton#ChConfigTileBtn:hover {
    background-color: #EEF2FF;
    border-color: #818CF8;
}
QWidget#ChannelManagementPage QLabel#ChConfigTileTitle {
    color: #0F172A;
}
QWidget#ChannelManagementPage QLabel#ChConfigTileSummary {
    color: #64748B;
}
QDialog#ChannelDialog,
QDialog#UploadSettingsDialog,
QDialog#ScheduleProfileDialog,
QDialog#UploadSettingsDialog QScrollArea#ChDialogScroll,
QDialog#ScheduleProfileDialog QScrollArea#ChDialogScroll,
QDialog#UploadSettingsDialog QWidget#ChDialogScrollHost,
QDialog#ScheduleProfileDialog QWidget#ChDialogScrollHost {
    background-color: #F4F6FA;
}
QDialog#ChannelDialog QFrame#ChDialogHeader,
QDialog#ChannelDialog QFrame#ChDialogFooter,
QDialog#UploadSettingsDialog QFrame#ChDialogHeader,
QDialog#UploadSettingsDialog QFrame#ChDialogFooter,
QDialog#ScheduleProfileDialog QFrame#ChDialogHeader,
QDialog#ScheduleProfileDialog QFrame#ChDialogFooter {
    background-color: #FFFFFF;
    border-color: #E2E8F0;
}
QDialog#ChannelDialog QFrame#ChDialogCard,
QDialog#UploadSettingsDialog QFrame#ChDialogCard,
QDialog#ScheduleProfileDialog QFrame#ChDialogCard {
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
}
QDialog#ChannelDialog QFrame#ChDialogSubtleStrip,
QDialog#UploadSettingsDialog QFrame#ChDialogSubtleStrip,
QDialog#ScheduleProfileDialog QFrame#ChDialogSubtleStrip {
    background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
}
QDialog#UploadSettingsDialog QFrame#ChDialogWarningBanner {
    background-color: #FFFBEB;
    border: 1px solid #FCD34D;
    border-left: 3px solid #D97706;
}
QDialog#UploadSettingsDialog QLabel#ChDialogWarningText {
    color: #92400E;
}
QDialog#ChannelDialog QLabel#ChDialogTitle,
QDialog#ChannelDialog QLabel#ChDialogSectionTitle,
QDialog#ChannelDialog QCheckBox,
QDialog#UploadSettingsDialog QLabel#ChDialogTitle,
QDialog#UploadSettingsDialog QLabel#ChDialogSectionTitle,
QDialog#UploadSettingsDialog QCheckBox,
QDialog#ScheduleProfileDialog QLabel#ChDialogTitle,
QDialog#ScheduleProfileDialog QLabel#ChDialogSectionTitle,
QDialog#ScheduleProfileDialog QCheckBox {
    color: #0F172A;
}
QDialog#ChannelDialog QLabel#ChDialogFieldLabel,
QDialog#UploadSettingsDialog QLabel#ChDialogFieldLabel,
QDialog#ScheduleProfileDialog QLabel#ChDialogFieldLabel {
    color: #334155;
}
QDialog#ChannelDialog QLabel#ChDialogSubtitle,
QDialog#ChannelDialog QLabel#ChDialogMeta,
QDialog#UploadSettingsDialog QLabel#ChDialogSubtitle,
QDialog#UploadSettingsDialog QLabel#ChDialogMeta,
QDialog#ScheduleProfileDialog QLabel#ChDialogSubtitle,
QDialog#ScheduleProfileDialog QLabel#ChDialogMeta {
    color: #64748B;
}
QDialog#ChannelDialog QLineEdit,
QDialog#ChannelDialog QPlainTextEdit,
QDialog#ChannelDialog QComboBox,
QDialog#UploadSettingsDialog QLineEdit,
QDialog#UploadSettingsDialog QComboBox,
QDialog#UploadSettingsDialog QSpinBox,
QDialog#ScheduleProfileDialog QLineEdit,
QDialog#ScheduleProfileDialog QComboBox,
QDialog#ScheduleProfileDialog QSpinBox {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    color: #0F172A;
}
QDialog#ChannelDialog QLineEdit:focus,
QDialog#ChannelDialog QPlainTextEdit:focus,
QDialog#ChannelDialog QComboBox:focus,
QDialog#UploadSettingsDialog QLineEdit:focus,
QDialog#UploadSettingsDialog QComboBox:focus,
QDialog#UploadSettingsDialog QSpinBox:focus,
QDialog#ScheduleProfileDialog QLineEdit:focus,
QDialog#ScheduleProfileDialog QComboBox:focus,
QDialog#ScheduleProfileDialog QSpinBox:focus {
    border: 1px solid #4F46E5;
    background-color: #FFFFFF;
}
QDialog#ChannelDialog QComboBox QLineEdit,
QDialog#UploadSettingsDialog QComboBox QLineEdit,
QDialog#ScheduleProfileDialog QComboBox QLineEdit {
    background: transparent;
    border: none;
    padding: 0px;
}
QDialog#ChannelDialog QComboBox::down-arrow,
QDialog#UploadSettingsDialog QComboBox::down-arrow,
QDialog#ScheduleProfileDialog QComboBox::down-arrow {
    border-top-color: #475569;
}
QDialog#UploadSettingsDialog QPushButton#ChCollapsibleToggle,
QDialog#ScheduleProfileDialog QPushButton#ChCollapsibleToggle {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    color: #334155;
}
QDialog#ScheduleProfileDialog QPushButton#ChWeekdayPill {
    background-color: #F1F5F9;
    border: 1px solid #CBD5E1;
    color: #475569;
}
QDialog#ScheduleProfileDialog QPushButton#ChWeekdayPill:checked {
    background-color: #4F46E5;
    border: 1px solid #4338CA;
    color: #FFFFFF;
}
QDialog#ChannelDialog QPushButton#PrimaryButton,
QDialog#UploadSettingsDialog QPushButton#PrimaryButton,
QDialog#ScheduleProfileDialog QPushButton#PrimaryButton {
    background-color: #4F46E5;
    border: 1px solid #4338CA;
    color: #FFFFFF;
}
QDialog#ChannelDialog QPushButton#SecondaryButton,
QDialog#UploadSettingsDialog QPushButton#SecondaryButton,
QDialog#ScheduleProfileDialog QPushButton#SecondaryButton {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    color: #1E293B;
}
QDialog#ChannelDialog QPushButton#SecondaryButton:hover,
QDialog#UploadSettingsDialog QPushButton#SecondaryButton:hover,
QDialog#ScheduleProfileDialog QPushButton#SecondaryButton:hover {
    background-color: #F1F5F9;
}

QWidget#QuickUploadPage QPushButton#QueueUrlLinkButton {
    background: transparent;
    border: none;
    color: #2563EB;
}

QWidget#QuickUploadPage QPushButton#QueueUrlLinkButton:hover {
    color: #1D4ED8;
    text-decoration: underline;
}

QWidget#QuickUploadPage QTableWidget#LiveProgressTable {
    background-color: transparent;
    border: none;
    gridline-color: transparent;
    selection-background-color: #EEF2FF;
    selection-color: #0F172A;
}

QWidget#QuickUploadPage QTableWidget#LiveProgressTable QHeaderView::section {
    background-color: transparent;
    color: #64748B;
    border: none;
    border-bottom: 1px solid #E2E8F0;
}

QWidget#QuickUploadPage QTableWidget#LiveProgressTable::item {
    border-bottom: 1px solid #EEF2F7;
}

QWidget#QuickUploadPage QTableWidget#LiveProgressTable::item:hover {
    background-color: #F8FAFC;
}

QWidget#QuickUploadPage QProgressBar#BatchUploadProgressBar {
    background-color: #E2E8F0;
    border: none;
    border-radius: 5px;
    min-height: 10px;
    max-height: 10px;
}

QWidget#QuickUploadPage QProgressBar#BatchUploadProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6366F1, stop:1 #4F46E5);
    border-radius: 5px;
}

/* Light Mode Global Checkbox & Radio Indicators */
QCheckBox:disabled, QRadioButton:disabled {
    color: #94A3B8;
}

QCheckBox::indicator,
QListWidget::indicator,
QTableWidget::indicator,
QTableView::indicator,
QTreeView::indicator {
    width: 16px;
    height: 16px;
    border-radius: 5px;
    background-color: #FFFFFF;
    border: 1.5px solid #94A3B8;
}

QCheckBox::indicator:unchecked,
QListWidget::indicator:unchecked,
QTableWidget::indicator:unchecked,
QTableView::indicator:unchecked,
QTreeView::indicator:unchecked {
    background-color: #FFFFFF;
    border: 1.5px solid #94A3B8;
}

QCheckBox::indicator:unchecked:hover,
QListWidget::indicator:unchecked:hover,
QTableWidget::indicator:unchecked:hover,
QTableView::indicator:unchecked:hover,
QTreeView::indicator:unchecked:hover {
    background-color: #EEF2FF;
    border: 1.5px solid #4F46E5;
}

QCheckBox::indicator:unchecked:pressed,
QListWidget::indicator:unchecked:pressed,
QTableWidget::indicator:unchecked:pressed,
QTableView::indicator:unchecked:pressed,
QTreeView::indicator:unchecked:pressed {
    background-color: #E0E7FF;
    border: 1.5px solid #4338CA;
}

QCheckBox::indicator:checked,
QListWidget::indicator:checked,
QTableWidget::indicator:checked,
QTableView::indicator:checked,
QTreeView::indicator:checked {
    background-color: #4F46E5;
    border: 1.5px solid #4F46E5;
    image: url(__ASSET_CHECK_WHITE__);
}

QCheckBox::indicator:checked:hover,
QListWidget::indicator:checked:hover,
QTableWidget::indicator:checked:hover,
QTableView::indicator:checked:hover,
QTreeView::indicator:checked:hover {
    background-color: #4338CA;
    border: 1.5px solid #4338CA;
    image: url(__ASSET_CHECK_WHITE__);
}

QCheckBox::indicator:indeterminate,
QListWidget::indicator:indeterminate,
QTableWidget::indicator:indeterminate,
QTableView::indicator:indeterminate,
QTreeView::indicator:indeterminate {
    background-color: #4F46E5;
    border: 1.5px solid #4F46E5;
    image: url(__ASSET_INDET_WHITE__);
}

QCheckBox::indicator:indeterminate:hover,
QListWidget::indicator:indeterminate:hover,
QTableWidget::indicator:indeterminate:hover,
QTableView::indicator:indeterminate:hover,
QTreeView::indicator:indeterminate:hover {
    background-color: #4338CA;
    border: 1.5px solid #4338CA;
    image: url(__ASSET_INDET_WHITE__);
}

QCheckBox::indicator:unchecked:disabled,
QListWidget::indicator:unchecked:disabled,
QTableWidget::indicator:unchecked:disabled,
QTableView::indicator:unchecked:disabled,
QTreeView::indicator:unchecked:disabled {
    background-color: #F1F5F9;
    border: 1.5px solid #CBD5E1;
}

QCheckBox::indicator:checked:disabled,
QListWidget::indicator:checked:disabled,
QTableWidget::indicator:checked:disabled,
QTableView::indicator:checked:disabled,
QTreeView::indicator:checked:disabled {
    background-color: #C7D2FE;
    border: 1.5px solid #A5B4FC;
    image: url(__ASSET_CHECK_DISABLED__);
}

QCheckBox::indicator:indeterminate:disabled,
QListWidget::indicator:indeterminate:disabled,
QTableWidget::indicator:indeterminate:disabled,
QTableView::indicator:indeterminate:disabled,
QTreeView::indicator:indeterminate:disabled {
    background-color: #C7D2FE;
    border: 1.5px solid #A5B4FC;
    image: url(__ASSET_CHECK_DISABLED__);
}

QRadioButton::indicator {
    width: 16px;
    height: 16px;
    border-radius: 8px;
    background-color: #FFFFFF;
    border: 1.5px solid #94A3B8;
}

QRadioButton::indicator:unchecked {
    background-color: #FFFFFF;
    border: 1.5px solid #94A3B8;
}

QRadioButton::indicator:unchecked:hover {
    background-color: #EEF2FF;
    border: 1.5px solid #4F46E5;
}

QRadioButton::indicator:unchecked:pressed {
    background-color: #E0E7FF;
    border: 1.5px solid #4338CA;
}

QRadioButton::indicator:checked {
    background-color: #4F46E5;
    border: 1.5px solid #4F46E5;
    image: url(__ASSET_RADIO_WHITE__);
}

QRadioButton::indicator:checked:hover {
    background-color: #4338CA;
    border: 1.5px solid #4338CA;
    image: url(__ASSET_RADIO_WHITE__);
}

QRadioButton::indicator:unchecked:disabled {
    background-color: #F1F5F9;
    border: 1.5px solid #CBD5E1;
}

QRadioButton::indicator:checked:disabled {
    background-color: #C7D2FE;
    border: 1.5px solid #A5B4FC;
    image: url(__ASSET_RADIO_DISABLED__);
}

QWidget#QuickUploadPage QRadioButton#SegmentedOption::indicator {
    width: 0px;
    height: 0px;
    border: none;
    background: transparent;
    image: none;
}
"""


def _replace_hex_tokens(text: str) -> str:
    def _sub(match: re.Match[str]) -> str:
        hex_code = "#" + match.group(1).upper()
        return _DARK_TO_LIGHT_HEX.get(hex_code, hex_code)

    return _HEX_RE.sub(_sub, text)


@lru_cache(maxsize=1)
def _resolve_indicator_icon_dir() -> Path | None:
    candidates = [Path(__file__).resolve().parent.parent / "assets"]
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "ui" / "assets")
        candidates.append(Path(sys.executable).resolve().parent / "ui" / "assets")
    for icon_dir in candidates:
        if icon_dir.is_dir():
            return icon_dir
    return None


def _substitute_asset_urls(qss: str) -> str:
    icon_dir = _resolve_indicator_icon_dir()
    if icon_dir is None:
        return qss
    mapping = {
        "__ASSET_CHECK_WHITE__": (icon_dir / "checkbox_check_white.svg").as_posix(),
        "__ASSET_CHECK_DISABLED__": (icon_dir / "checkbox_check_disabled.svg").as_posix(),
        "__ASSET_INDET_WHITE__": (icon_dir / "checkbox_indeterminate_white.svg").as_posix(),
        "__ASSET_RADIO_WHITE__": (icon_dir / "radio_dot_white.svg").as_posix(),
        "__ASSET_RADIO_DISABLED__": (icon_dir / "radio_dot_disabled.svg").as_posix(),
    }
    out = qss
    for token, path_str in mapping.items():
        if token in out:
            out = out.replace(token, path_str)
    return out


def load_dark_stylesheet() -> str:
    """Load the base dark QSS stylesheet from disk."""
    candidates = [Path(__file__).resolve().parent / "theme.qss"]
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "ui" / "styles" / "theme.qss")
        candidates.append(Path(sys.executable).resolve().parent / "ui" / "styles" / "theme.qss")
    for qss_path in candidates:
        if qss_path.is_file():
            return _substitute_asset_urls(qss_path.read_text(encoding="utf-8"))
    return ""


@lru_cache(maxsize=1)
def build_light_stylesheet() -> str:
    """Generate and cache the curated Light Mode stylesheet from the Dark QSS."""
    dark_qss = load_dark_stylesheet()
    if not dark_qss:
        return _substitute_asset_urls(_LIGHT_QSS_OVERRIDES)
    return _replace_hex_tokens(dark_qss) + "\n" + _substitute_asset_urls(_LIGHT_QSS_OVERRIDES)


@lru_cache(maxsize=256)
def transform_inline_qss_for_light(qss: str) -> str:
    """Translate inline widget dark stylesheet hex values to crisp light-mode colors."""
    if not qss:
        return qss
    return _replace_hex_tokens(qss)


def resolve_effective_theme(mode: str | None = None) -> str:
    """Resolve `"system" | "light" | "dark"` to effective `"light" | "dark"`."""
    clean = str(mode or _THEME_MODE or "dark").strip().lower()
    if clean == "light":
        return "light"
    if clean == "system":
        try:
            scheme = QGuiApplication.styleHints().colorScheme()
            if scheme == Qt.ColorScheme.Light:
                return "light"
        except Exception:
            pass
        return "dark"
    return "dark"


def get_theme_mode() -> str:
    return _THEME_MODE


def get_effective_theme() -> str:
    return _EFFECTIVE_THEME


def is_light_theme() -> bool:
    return _EFFECTIVE_THEME == "light"


def register_theme_listener(callback: Callable[[str], None]) -> None:
    if callback not in _LISTENERS:
        _LISTENERS.append(callback)


def _tint_pixmap(src: QPixmap, color_hex: str) -> QPixmap:
    if src.isNull():
        return src
    tinted = QPixmap(src.size())
    tinted.setDevicePixelRatio(src.devicePixelRatio())
    tinted.fill(Qt.GlobalColor.transparent)
    painter = QPainter(tinted)
    painter.drawPixmap(0, 0, src)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(tinted.rect(), QColor(color_hex))
    painter.end()
    return tinted


_TINTED_ICON_CACHE: dict[tuple[int, str], QIcon] = {}


def _tint_icon(icon: QIcon, color_hex: str) -> QIcon:
    cache_key = (int(icon.cacheKey()), color_hex)
    cached = _TINTED_ICON_CACHE.get(cache_key)
    if cached is not None:
        return cached
    out = QIcon()
    sizes = [s for s in icon.availableSizes() if not s.isEmpty()]
    target_sz = sizes[0] if sizes else None
    pm = icon.pixmap(target_sz) if target_sz is not None else icon.pixmap(16, 16)
    if not pm.isNull():
        out.addPixmap(_tint_pixmap(pm, color_hex))
    _TINTED_ICON_CACHE[cache_key] = out
    return out


def _apply_app_palette(app: QApplication, effective: str) -> None:
    light = effective == "light"
    pal = app.palette()
    if light:
        pal.setColor(QPalette.ColorRole.Window, QColor("#F4F6FA"))
        pal.setColor(QPalette.ColorRole.WindowText, QColor("#0F172A"))
        pal.setColor(QPalette.ColorRole.Base, QColor("#FFFFFF"))
        pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#F8FAFC"))
        pal.setColor(QPalette.ColorRole.Text, QColor("#0F172A"))
        pal.setColor(QPalette.ColorRole.Button, QColor("#FFFFFF"))
        pal.setColor(QPalette.ColorRole.ButtonText, QColor("#1E293B"))
        pal.setColor(QPalette.ColorRole.Light, QColor("#FFFFFF"))
        pal.setColor(QPalette.ColorRole.Midlight, QColor("#F1F5F9"))
        pal.setColor(QPalette.ColorRole.Mid, QColor("#CBD5E1"))
        pal.setColor(QPalette.ColorRole.Dark, QColor("#94A3B8"))
        pal.setColor(QPalette.ColorRole.Highlight, QColor("#E0E7FF"))
        pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#1E1B4B"))
        pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#0F172A"))
        pal.setColor(QPalette.ColorRole.ToolTipText, QColor("#F8FAFC"))
        if hasattr(QPalette.ColorRole, "Accent"):
            pal.setColor(QPalette.ColorRole.Accent, QColor("#4F46E5"))
    else:
        pal.setColor(QPalette.ColorRole.Window, QColor("#0B0E17"))
        pal.setColor(QPalette.ColorRole.WindowText, QColor("#E6E8EF"))
        pal.setColor(QPalette.ColorRole.Base, QColor("#10131B"))
        pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#151A25"))
        pal.setColor(QPalette.ColorRole.Text, QColor("#E6E8EF"))
        pal.setColor(QPalette.ColorRole.Button, QColor("#1E2330"))
        pal.setColor(QPalette.ColorRole.ButtonText, QColor("#E6E8EF"))
        pal.setColor(QPalette.ColorRole.Light, QColor("#2A3342"))
        pal.setColor(QPalette.ColorRole.Midlight, QColor("#1E2530"))
        pal.setColor(QPalette.ColorRole.Mid, QColor("#343E4D"))
        pal.setColor(QPalette.ColorRole.Dark, QColor("#0B0E14"))
        pal.setColor(QPalette.ColorRole.Highlight, QColor("#252E4A"))
        pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
        pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#121624"))
        pal.setColor(QPalette.ColorRole.ToolTipText, QColor("#E6E8EF"))
        if hasattr(QPalette.ColorRole, "Accent"):
            pal.setColor(QPalette.ColorRole.Accent, QColor("#7C83FF"))
    app.setPalette(pal)


_PAGE_QSS_RE = re.compile(r"QWidget#([A-Za-z0-9_]+Page)\b")
_QSS_BLOCK_RE = re.compile(r"([^{}]+)\{([^{}]*)\}")


@lru_cache(maxsize=2)
def _get_split_stylesheets(effective: str) -> tuple[str, dict[str, str]]:
    """Split full QSS into (global_qss, per_page_qss) so hidden pages don't slow down app.setStyleSheet."""
    full_qss = build_light_stylesheet() if effective == "light" else load_dark_stylesheet()
    stripped = re.sub(r"/\*.*?\*/", "", full_qss, flags=re.S)
    global_blocks: list[str] = []
    page_blocks: dict[str, list[str]] = {}
    for sel, body in _QSS_BLOCK_RE.findall(stripped):
        sel_clean = sel.strip()
        if not sel_clean:
            continue
        parts = [p.strip() for p in sel_clean.split(",") if p.strip()]
        if not parts:
            continue
        rem_global: list[str] = []
        for part in parts:
            m = _PAGE_QSS_RE.match(part)
            if m:
                page_blocks.setdefault(m.group(1), []).append(f"{part} {{{body}}}")
            else:
                rem_global.append(part)
        if rem_global:
            global_blocks.append(f"{', '.join(rem_global)} {{{body}}}")
    return "\n".join(global_blocks), {k: "\n".join(v) for k, v in page_blocks.items()}


_EV_SHOW = QEvent.Type.Show


class _PageThemeFilter(QObject):
    """Applies a page's scoped QSS + subtree widget sync lazily on Show after a theme change."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() != _EV_SHOW:
            return False
        if isinstance(watched, QWidget) and watched.property("_ytbs_applied_page_theme") != _EFFECTIVE_THEME:
            _apply_page_theme(watched, _EFFECTIVE_THEME)
        return False


class _PopupThemeFilter(QObject):
    """Applies global QSS + widget sync lazily to newly shown QDialog / QMenu popups."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() != _EV_SHOW:
            return False
        if isinstance(watched, (QDialog, QMenu)) and watched.property("_ytbs_applied_popup_theme") != _EFFECTIVE_THEME:
            global_qss, _ = _get_split_stylesheets(_EFFECTIVE_THEME)
            if watched.styleSheet() != global_qss:
                watched.setStyleSheet(global_qss)
            _sync_subtree(watched, _EFFECTIVE_THEME)
            watched.setProperty("_ytbs_applied_popup_theme", _EFFECTIVE_THEME)
        return False


_PAGE_THEME_FILTER: _PageThemeFilter | None = None
_POPUP_THEME_FILTER: _PopupThemeFilter | None = None


def _apply_page_theme(page: QWidget, effective: str) -> None:
    prev_theme = page.property("_ytbs_applied_page_theme")
    global_qss, page_map = _get_split_stylesheets(effective)
    page_qss = page_map.get(page.objectName(), "")
    combined = f"{global_qss}\n{page_qss}" if page_qss else global_qss
    if page.styleSheet() != combined:
        page.setStyleSheet(combined)
    # Widgets are constructed with Dark inline defaults, so skip expensive initial dark->dark walk.
    if not (effective == "dark" and prev_theme is None):
        _sync_subtree(page, effective)
        if hasattr(page, "refresh_theme"):
            try:
                page.refresh_theme()
            except Exception:
                pass
    page.setProperty("_ytbs_applied_page_theme", effective)


def _ensure_page_theme(page: QWidget, effective: str, *, force_if_visible: bool = True) -> None:
    global _PAGE_THEME_FILTER
    if _PAGE_THEME_FILTER is None:
        _PAGE_THEME_FILTER = _PageThemeFilter(QApplication.instance())
    if not page.property("_ytbs_page_filter_installed"):
        page.installEventFilter(_PAGE_THEME_FILTER)
        page.setProperty("_ytbs_page_filter_installed", True)
    if force_if_visible and page.isVisible():
        if page.property("_ytbs_applied_page_theme") != effective:
            _apply_page_theme(page, effective)


def _sync_single_widget(w: QWidget, light: bool) -> None:
    if w.property("_ytbs_self_themed"):
        return

    inline = w.styleSheet()
    orig_prop = w.property("_ytbs_dark_qss")
    if inline and orig_prop is None:
        w.setProperty("_ytbs_dark_qss", inline)
        orig_prop = inline
    if isinstance(orig_prop, str) and orig_prop:
        if light:
            target_qss = w.property("_ytbs_light_qss")
            if not isinstance(target_qss, str) or not target_qss:
                target_qss = transform_inline_qss_for_light(orig_prop)
                w.setProperty("_ytbs_light_qss", target_qss)
        else:
            target_qss = orig_prop
        if inline != target_qss:
            w.setStyleSheet(target_qss)

    if isinstance(w, QAbstractButton):
        obj = w.objectName()
        if obj not in (
            "PrimaryButton",
            "AccentButton",
            "NavButton",
            "StepNodeBtn",
            "InspectorTabBtn",
        ):
            ic = w.icon()
            if not ic.isNull():
                orig_ic = w.property("_ytbs_dark_icon")
                if orig_ic is None:
                    w.setProperty("_ytbs_dark_icon", ic)
                    orig_ic = ic
                if isinstance(orig_ic, QIcon) and not orig_ic.isNull():
                    if light:
                        light_ic = w.property("_ytbs_light_icon")
                        if not isinstance(light_ic, QIcon) or light_ic.isNull():
                            tint = "#475569"
                            if obj == "TutorialBtn":
                                tint = "#4338CA"
                            elif obj in ("DangerButton", "DangerGhostButton"):
                                tint = "#DC2626"
                            light_ic = _tint_icon(orig_ic, tint)
                            w.setProperty("_ytbs_light_icon", light_ic)
                        w.setIcon(light_ic)
                    else:
                        w.setIcon(orig_ic)

    if isinstance(w, QLabel) and w.objectName() == "PageTitleIcon":
        pm = w.pixmap()
        if pm is not None and not pm.isNull():
            orig_pm = w.property("_ytbs_dark_pm")
            if orig_pm is None:
                w.setProperty("_ytbs_dark_pm", pm)
                orig_pm = pm
            if isinstance(orig_pm, QPixmap) and not orig_pm.isNull():
                if light:
                    light_pm = w.property("_ytbs_light_pm")
                    if not isinstance(light_pm, QPixmap) or light_pm.isNull():
                        light_pm = _tint_pixmap(orig_pm, "#4F46E5")
                        w.setProperty("_ytbs_light_pm", light_pm)
                    w.setPixmap(light_pm)
                else:
                    w.setPixmap(orig_pm)


def _sync_subtree(root: QWidget, effective: str) -> None:
    light = effective == "light"
    stack: list[QWidget] = [root]
    while stack:
        cur = stack.pop()
        for child in cur.children():
            if not isinstance(child, QWidget):
                continue
            try:
                if child.property("_ytbs_self_themed"):
                    continue
                if hasattr(child, "refresh_theme"):
                    try:
                        child.refresh_theme()
                    except Exception:
                        pass
                    continue
                _sync_single_widget(child, light)
                stack.append(child)
            except RuntimeError:
                continue


def _sync_widgets_for_theme(app: QApplication, effective: str) -> None:
    light = effective == "light"
    global_qss, _ = _get_split_stylesheets(effective)

    for tw in list(app.topLevelWidgets()):
        try:
            if isinstance(tw, (QDialog, QMenu)):
                if tw.isVisible():
                    if tw.styleSheet() != global_qss:
                        tw.setStyleSheet(global_qss)
                    _sync_subtree(tw, effective)
                    tw.setProperty("_ytbs_applied_popup_theme", effective)
                continue

            # MainWindow or other top-level shell: update Sidebar & visible Page only
            for sb in tw.findChildren(QWidget, "Sidebar"):
                if sb.styleSheet() != global_qss:
                    sb.setStyleSheet(global_qss)
                _sync_subtree(sb, effective)
                sb.setProperty("_ytbs_applied_sidebar_theme", effective)

            for child in tw.findChildren(QWidget):
                obj_name = child.objectName()
                if obj_name.endswith("Page"):
                    _ensure_page_theme(child, effective, force_if_visible=True)
        except RuntimeError:
            continue


def _on_system_color_scheme_changed(*_args: object) -> None:
    if not _APPLYING_GUARD and _THEME_MODE == "system":
        apply_theme("system")


def apply_theme(mode: str | None = None, app: QApplication | None = None) -> str:
    """Apply `"system" | "light" | "dark"` across the entire QApplication."""
    global _THEME_MODE, _EFFECTIVE_THEME, _HAS_APPLIED_THEME, _OS_SIGNAL_CONNECTED, _APPLYING_GUARD, _POPUP_THEME_FILTER

    clean_mode = str(mode or _THEME_MODE or "dark").strip().lower()
    if clean_mode not in ("system", "light", "dark"):
        clean_mode = "dark"

    qt_app = app or QApplication.instance()
    _APPLYING_GUARD = True
    frozen_windows: list[object] = []
    try:
        if qt_app is not None:
            try:
                hints = qt_app.styleHints()
                if not _OS_SIGNAL_CONNECTED:
                    hints.colorSchemeChanged.connect(_on_system_color_scheme_changed)
                    _OS_SIGNAL_CONNECTED = True
            except Exception:
                pass

        next_effective = resolve_effective_theme(clean_mode)
        if _HAS_APPLIED_THEME and next_effective == _EFFECTIVE_THEME:
            _THEME_MODE = clean_mode
            if qt_app is not None:
                global_qss, _ = _get_split_stylesheets(next_effective)
                for tw in list(qt_app.topLevelWidgets()):
                    try:
                        for sb in tw.findChildren(QWidget, "Sidebar"):
                            if sb.property("_ytbs_applied_sidebar_theme") != next_effective:
                                if sb.styleSheet() != global_qss:
                                    sb.setStyleSheet(global_qss)
                                _sync_subtree(sb, next_effective)
                                sb.setProperty("_ytbs_applied_sidebar_theme", next_effective)
                        for child in tw.findChildren(QWidget):
                            if child.objectName().endswith("Page"):
                                _ensure_page_theme(child, next_effective, force_if_visible=True)
                    except RuntimeError:
                        continue
            return _EFFECTIVE_THEME

        _THEME_MODE = clean_mode
        _EFFECTIVE_THEME = next_effective

        if qt_app is not None:
            for tw in list(qt_app.topLevelWidgets()):
                try:
                    if tw.updatesEnabled():
                        tw.setUpdatesEnabled(False)
                        frozen_windows.append(tw)
                except RuntimeError:
                    pass

            global _POPUP_THEME_FILTER
            if _POPUP_THEME_FILTER is None:
                _POPUP_THEME_FILTER = _PopupThemeFilter(qt_app)
                qt_app.installEventFilter(_POPUP_THEME_FILTER)

            _apply_app_palette(qt_app, _EFFECTIVE_THEME)
            if qt_app.styleSheet():
                qt_app.setStyleSheet("")
            _sync_widgets_for_theme(qt_app, _EFFECTIVE_THEME)
            _HAS_APPLIED_THEME = True

        for cb in list(_LISTENERS):
            try:
                cb(_EFFECTIVE_THEME)
            except Exception:
                pass
    finally:
        for tw in frozen_windows:
            try:
                tw.setUpdatesEnabled(True)
                tw.update()
            except RuntimeError:
                pass
        _APPLYING_GUARD = False

    return _EFFECTIVE_THEME
