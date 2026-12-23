"""Reusable Quick Upload & Scheduling controls (wheel guard, calendar popup, date stepper, timezone combo, thumbnail decoder)."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QDate,
    QEvent,
    QObject,
    QRect,
    QRectF,
    QRunnable,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QCalendarWidget,
    QComboBox,
    QCompleter,
    QDateEdit,
    QToolButton,
)

from ui.components.quick_upload_widgets import make_icon
from ui.i18n import tr
from ui.styles.theme_manager import is_light_theme
from ytbs_workers.scheduling import (
    SYSTEM_TIMEZONE_SENTINEL,
    extract_iana_timezone,
    format_timezone_label,
    list_international_timezone_entries,
    resolve_timezone_value,
    validate_timezone_name,
)


class _IgnoreUnfocusedWheelFilter(QObject):
    """Ignore wheel events on date/time/spin controls when scrolling the outer page.

    For QDateEdit, block ALL wheel events (even when focused) so scrolling the left panel
    never accidentally increments the selected Year section (e.g. 2026 -> 2027).
    """

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Wheel:
            if isinstance(watched, QDateEdit) or not getattr(watched, "hasFocus", lambda: False)():
                event.ignore()
                return True
        return False


class _CalendarPopupCommitFilter(QObject):
    """Guarantees single-click date selection inside QDateEdit's popup calendar commits cleanly on HiDPI Windows."""

    def __init__(self, editor: QDateEdit, calendar: QCalendarWidget) -> None:
        super().__init__(editor)
        self._editor = editor
        self._calendar = calendar
        self._pressed_valid_day_cell = False

    def sync_calendar_view(self) -> None:
        today = QDate.currentDate()
        if self._editor.minimumDate() < today:
            self._editor.setMinimumDate(today)
        cur = self._editor.date()
        if not cur.isValid() or cur < self._editor.minimumDate():
            cur = today.addDays(1)
            self._editor.setDate(cur)
        self._calendar.setSelectedDate(cur)
        self._calendar.setCurrentPage(cur.year(), cur.month())

    def commit_date(self, chosen: QDate) -> None:
        if not chosen.isValid():
            return
        if chosen < self._editor.minimumDate() or chosen > self._editor.maximumDate():
            return
        self._editor.setDate(chosen)
        pop = self._calendar.window()
        if pop is not None and pop is not self._editor and bool(pop.windowFlags() & Qt.WindowType.Popup):
            pop.close()
        # Prevent QCalendarPopup::hideEvent() resetButton() from reverting the date on 1px HiDPI mouse jitter
        QTimer.singleShot(
            0,
            lambda ed=self._editor, d=chosen: ed.setDate(d) if ed.date() != d else None,
        )

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        etype = event.type()
        if watched is self._calendar and etype == QEvent.Type.Show:
            self.sync_calendar_view()
            return False
        if etype == QEvent.Type.MouseButtonPress and getattr(event, "button", lambda: None)() == Qt.MouseButton.LeftButton:
            view = watched.parent() if watched is not None else None
            if view is not None and hasattr(view, "indexAt") and hasattr(event, "position"):
                idx = view.indexAt(event.position().toPoint())
                self._pressed_valid_day_cell = bool(
                    idx.isValid() and idx.row() >= 1 and bool(idx.flags() & Qt.ItemFlag.ItemIsEnabled)
                )
            else:
                self._pressed_valid_day_cell = False
        elif etype == QEvent.Type.MouseButtonRelease and getattr(event, "button", lambda: None)() == Qt.MouseButton.LeftButton:
            if self._pressed_valid_day_cell:
                self._pressed_valid_day_cell = False
                QTimer.singleShot(0, self, lambda: self.commit_date(self._calendar.selectedDate()))
        return False


class _ScheduleDateEdit(QDateEdit):
    """QDateEdit combining inline Up/Down date stepper buttons with the popup Calendar button."""

    _STEP_W = 20
    _CAL_W = 24

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._cal_icon = make_icon("calendar", "#94A3B8", 13)

        self.step_up_btn = QToolButton(self)
        self.step_up_btn.setObjectName("DateStepBtn")
        self.step_up_btn.setAutoRaise(True)
        self.step_up_btn.setAutoRepeat(True)
        self.step_up_btn.setAutoRepeatDelay(350)
        self.step_up_btn.setAutoRepeatInterval(70)
        self.step_up_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.step_up_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.step_up_btn.setIcon(make_icon("chevron_up", "#CBD5E1", 10))
        self.step_up_btn.setIconSize(QSize(10, 10))
        self.step_up_btn.setToolTip("Increase date (+1)")
        self.step_up_btn.setAccessibleName("Increase Date")
        self.step_up_btn.clicked.connect(lambda: self._step_date(1))

        self.step_down_btn = QToolButton(self)
        self.step_down_btn.setObjectName("DateStepBtn")
        self.step_down_btn.setAutoRaise(True)
        self.step_down_btn.setAutoRepeat(True)
        self.step_down_btn.setAutoRepeatDelay(350)
        self.step_down_btn.setAutoRepeatInterval(70)
        self.step_down_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.step_down_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.step_down_btn.setIcon(make_icon("chevron_down", "#CBD5E1", 10))
        self.step_down_btn.setIconSize(QSize(10, 10))
        self.step_down_btn.setToolTip("Decrease date (-1)")
        self.step_down_btn.setAccessibleName("Decrease Date")
        self.step_down_btn.clicked.connect(lambda: self._step_date(-1))

    def _step_date(self, delta: int) -> None:
        le = self.lineEdit()
        has_edit_focus = self.hasFocus() or (le is not None and le.hasFocus())
        if not has_edit_focus:
            self.setCurrentSection(QDateEdit.Section.DaySection)
        self.stepBy(delta)

    def sizeHint(self) -> QSize:  # noqa: N802
        sz = super().sizeHint()
        return QSize(max(sz.width(), 148), max(sz.height(), 30))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        sz = super().minimumSizeHint()
        return QSize(max(sz.width(), 140), max(sz.height(), 28))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        inset = 2
        x = max(0, self.width() - self._CAL_W - self._STEP_W)
        inner_h = max(8, self.height() - inset * 2)
        up_h = inner_h // 2
        down_h = inner_h - up_h
        self.step_up_btn.setGeometry(x, inset, self._STEP_W, up_h)
        self.step_down_btn.setGeometry(x, inset + up_h, self._STEP_W, down_h)
        self.step_up_btn.raise_()
        self.step_down_btn.raise_()

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        light = is_light_theme()
        painter = QPainter(self)
        painter.setPen(QPen(QColor("#CBD5E1" if light else "#2B3546"), 1))
        step_x = self.width() - self._CAL_W - self._STEP_W
        cal_x = self.width() - self._CAL_W
        if step_x > 2:
            painter.drawLine(step_x, 3, step_x, max(3, self.height() - 4))
        if cal_x > 2:
            painter.drawLine(cal_x, 3, cal_x, max(3, self.height() - 4))
            mid_y = self.height() // 2
            painter.drawLine(max(0, step_x + 1), mid_y, cal_x - 1, mid_y)
        cal_rect = QRect(cal_x + 5, max(0, (self.height() - 13) // 2), 13, 13)
        cal_ic = make_icon("calendar", "#64748B", 13) if light else self._cal_icon
        cal_ic.paint(painter, cal_rect)
        painter.end()


class _TimezoneComboBox(QComboBox):
    """Editable international timezone selector with crisp vector up/down indicator and substring search."""

    _ARROW_W = 26

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("TimezoneCombo")
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setMinimumContentsLength(18)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)

        comp = QCompleter(self.model(), self)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        comp.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.setCompleter(comp)

    def populate_timezones(self, *, include_system_default: bool = True) -> None:
        self.clear()
        self._raw_sys_label = ""
        for val, label in list_international_timezone_entries(
            include_system_default=include_system_default
        ):
            if val == SYSTEM_TIMEZONE_SENTINEL:
                self._raw_sys_label = label
                self.addItem(tr(label), val)
            else:
                self.addItem(label, val)

    def refresh_language(self) -> None:
        raw_sys = getattr(self, "_raw_sys_label", "")
        if not raw_sys:
            return
        was_blocked = self.blockSignals(True)
        try:
            cur_idx = self.currentIndex()
            for idx in range(self.count()):
                if str(self.itemData(idx) or "").strip() == SYSTEM_TIMEZONE_SENTINEL:
                    disp = tr(raw_sys)
                    was_cur = idx == cur_idx
                    self.setItemText(idx, disp)
                    if was_cur:
                        super().setCurrentText(disp)
                    break
        finally:
            self.blockSignals(was_blocked)

    def selected_timezone_value(self) -> str:
        cur_txt = self.currentText().strip()
        idx = self.currentIndex()
        if idx >= 0 and cur_txt == self.itemText(idx).strip():
            data = str(self.itemData(idx) or "").strip()
            if data:
                return data
        return extract_iana_timezone(cur_txt)

    def resolved_iana_timezone(self) -> str:
        return resolve_timezone_value(self.selected_timezone_value())

    def set_timezone_value(self, value: str) -> None:
        norm = extract_iana_timezone(value)
        idx = self.findData(norm)
        if idx >= 0:
            if self.currentIndex() != idx:
                self.setCurrentIndex(idx)
            else:
                lbl = self.itemText(idx)
                if super().currentText() != lbl:
                    super().setCurrentText(lbl)
            return
        if norm != SYSTEM_TIMEZONE_SENTINEL and validate_timezone_name(norm):
            self.addItem(format_timezone_label(norm), norm)
            self.setCurrentIndex(self.count() - 1)
            return
        super().setCurrentText(value)

    def setCurrentText(self, text: str) -> None:  # noqa: N802
        self.set_timezone_value(text)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        light = is_light_theme()
        painter = QPainter(self)
        sep_x = max(2, self.width() - self._ARROW_W)
        painter.setPen(QPen(QColor("#CBD5E1" if light else "#2B3546"), 1))
        painter.drawLine(sep_x, 4, sep_x, max(4, self.height() - 5))

        icon_color = "#475569" if light else "#CBD5E1"
        mid_y = self.height() // 2
        cx = sep_x + (self._ARROW_W - 10) // 2
        up_ic = make_icon("chevron_up", icon_color, 10)
        dn_ic = make_icon("chevron_down", icon_color, 10)
        up_ic.paint(painter, QRect(cx, max(2, mid_y - 10), 10, 10))
        dn_ic.paint(painter, QRect(cx, min(max(2, self.height() - 12), mid_y), 10, 10))
        painter.end()


class _ThumbBatchDecodeSignals(QObject):
    batch_ready = Signal(int, object)  # (generation, list[tuple[str, QImage]])
    finished = Signal(int)


class _ThumbBatchDecodeRunnable(QRunnable):
    """Low-priority off-thread thumbnail decoder so large folders never stutter the UI thread."""

    def __init__(
        self,
        generation: int,
        paths: list[str],
        is_current_fn,
        target_size: tuple[int, int] = (160, 90),
    ) -> None:
        super().__init__()
        self._generation = generation
        self._paths = paths
        self._is_current = is_current_fn
        self._target_w = max(32, int(target_size[0]))
        self._target_h = max(18, int(target_size[1]))
        self.signals = _ThumbBatchDecodeSignals()

    def run(self) -> None:
        batch: list[tuple[str, QImage]] = []
        try:
            for tp in self._paths:
                if not self._is_current(self._generation):
                    return
                try:
                    reader = QImageReader(tp)
                    reader.setAutoTransform(True)
                    sz = reader.size()
                    if sz.isValid() and sz.width() > 0 and sz.height() > 0:
                        scaled_sz = sz.scaled(
                            QSize(self._target_w * 2, self._target_h * 2),
                            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                        )
                        reader.setScaledSize(scaled_sz)
                    img = reader.read()
                    if not img.isNull():
                        img = img.scaled(
                            self._target_w,
                            self._target_h,
                            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                            Qt.TransformationMode.SmoothTransformation,
                        )
                    batch.append((tp, img))
                except Exception:
                    batch.append((tp, QImage()))

                if len(batch) >= 8:
                    if not self._is_current(self._generation):
                        return
                    try:
                        self.signals.batch_ready.emit(self._generation, batch)
                    except RuntimeError:
                        return
                    batch = []

            if batch and self._is_current(self._generation):
                try:
                    self.signals.batch_ready.emit(self._generation, batch)
                except RuntimeError:
                    return
        finally:
            try:
                self.signals.finished.emit(self._generation)
            except RuntimeError:
                pass


def compute_video_frame_cache_key(
    video_path: str,
    duration_seconds: float | int | None = None,
) -> str:
    """Return a stable cache key for an auto-extracted video frame thumbnail."""
    try:
        st = Path(video_path).stat()
        dur_tag = f"{float(duration_seconds):.1f}" if duration_seconds is not None else "auto"
        raw = f"{video_path}|{st.st_size}|{st.st_mtime_ns}|{dur_tag}"
    except OSError:
        raw = f"{video_path}|missing"
    return hashlib.sha1(raw.encode("utf-8", errors="ignore")).hexdigest()


def _pick_auto_thumbnail_seek_seconds(duration_seconds: float | int | None) -> list[float]:
    """Choose representative seek timestamps matching YouTube Studio's auto-thumbnail behavior."""
    if duration_seconds is not None:
        try:
            dur = float(duration_seconds)
            if dur > 2.0:
                primary = max(1.0, min(dur * 0.25, dur - 0.5))
                return [primary, 0.0]
            if dur > 0.2:
                return [dur * 0.5, 0.0]
        except (TypeError, ValueError):
            pass
    return [1.0, 0.0]


def _extract_video_frame_jpeg(
    video_path: str,
    cache_key: str,
    duration_seconds: float | int | None = None,
) -> Path | None:
    """Extract a single 16:9 representative video frame into the temp cache using ffmpeg."""
    if not video_path or not Path(video_path).is_file():
        return None
    cache_dir = Path(tempfile.gettempdir()) / "batchpilot_video_thumbs"
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    out_jpg = cache_dir / f"{cache_key}.jpg"
    if out_jpg.is_file() and out_jpg.stat().st_size > 0:
        return out_jpg

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return None

    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    for seek_s in _pick_auto_thumbnail_seek_seconds(duration_seconds):
        cmd = [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-y",
            "-ss",
            f"{seek_s:.2f}",
            "-i",
            video_path,
            "-frames:v",
            "1",
            "-vf",
            "scale=160:90:force_original_aspect_ratio=increase,crop=160:90",
            "-q:v",
            "4",
            str(out_jpg),
        ]
        try:
            res = subprocess.run(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=6,
                creationflags=creationflags,
                check=False,
            )
            if res.returncode == 0 and out_jpg.is_file() and out_jpg.stat().st_size > 0:
                return out_jpg
        except (OSError, subprocess.SubprocessError):
            break
    return None


def make_video_thumb_placeholder_pixmap(width: int = 80, height: int = 45) -> QPixmap:
    """Render a crisp rounded 16:9 fallback thumbnail with a subtle film icon."""
    scale = 2
    pm = QPixmap(width * scale, height * scale)
    pm.fill(Qt.GlobalColor.transparent)
    pm.setDevicePixelRatio(scale)

    light = is_light_theme()
    bg = QColor("#E2E8F0" if light else "#1A2034")
    border = QColor("#CBD5E1" if light else "#2A334D")
    icon_hex = "#64748B" if light else "#5B6B8A"

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    rect = QRectF(0.5, 0.5, float(width) - 1.0, float(height) - 1.0)
    path = QPainterPath()
    path.addRoundedRect(rect, 5.5, 5.5)
    p.fillPath(path, bg)
    p.setPen(QPen(border, 1.0))
    p.drawPath(path)

    ic_size = min(20, max(14, height - 22))
    ic = make_icon("video", icon_hex, ic_size)
    ic.paint(p, QRect((width - ic_size) // 2, (height - ic_size) // 2, ic_size, ic_size))
    p.end()
    return pm


class _ScheduleThumbBatchSignals(QObject):
    batch_ready = Signal(int, object)  # (generation, list[tuple[str, str, QImage]])
    finished = Signal(int)


class _ScheduleThumbBatchRunnable(QRunnable):
    """Off-thread loader for Schedule Preview custom thumbnails and auto-extracted video frames."""

    def __init__(
        self,
        generation: int,
        tasks: list[tuple[str, str, str, float | int | None]],
        is_current_fn,
        target_size: tuple[int, int] = (160, 90),
    ) -> None:
        super().__init__()
        self._generation = generation
        # Each task: (cache_key, mode["image"|"video"], path, duration_seconds)
        self._tasks = tasks
        self._is_current = is_current_fn
        self._target_w = max(32, int(target_size[0]))
        self._target_h = max(18, int(target_size[1]))
        self.signals = _ScheduleThumbBatchSignals()

    def _read_scaled(self, img_path: str) -> QImage:
        reader = QImageReader(img_path)
        reader.setAutoTransform(True)
        sz = reader.size()
        if sz.isValid() and sz.width() > 0 and sz.height() > 0:
            scaled_sz = sz.scaled(
                QSize(self._target_w * 2, self._target_h * 2),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            )
            reader.setScaledSize(scaled_sz)
        img = reader.read()
        if not img.isNull():
            img = img.scaled(
                self._target_w,
                self._target_h,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
        return img

    def run(self) -> None:
        batch: list[tuple[str, str, QImage]] = []
        try:
            for cache_key, mode, path, duration_s in self._tasks:
                if not self._is_current(self._generation):
                    return
                try:
                    if mode == "image":
                        img = self._read_scaled(path)
                    else:
                        frame_jpg = _extract_video_frame_jpeg(path, cache_key, duration_s)
                        img = self._read_scaled(str(frame_jpg)) if frame_jpg else QImage()
                except Exception:
                    img = QImage()
                batch.append((cache_key, mode, img))

                if len(batch) >= 4:
                    if not self._is_current(self._generation):
                        return
                    try:
                        self.signals.batch_ready.emit(self._generation, batch)
                    except RuntimeError:
                        return
                    batch = []

            if batch and self._is_current(self._generation):
                try:
                    self.signals.batch_ready.emit(self._generation, batch)
                except RuntimeError:
                    return
        finally:
            try:
                self.signals.finished.emit(self._generation)
            except RuntimeError:
                pass
