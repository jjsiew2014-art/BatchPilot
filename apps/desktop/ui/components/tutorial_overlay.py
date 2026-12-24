"""Reusable Spotlight Interactive Tutorial Overlay with smart popover placement."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ui.i18n import tr
from ui.styles.theme_manager import is_light_theme


@dataclass
class TutorialStep:
    """Definition of a single interactive spotlight tour step."""

    id: str
    title: str
    body: str
    target_getter: Callable[[], QWidget | None]
    on_enter: Callable[[], None] | None = None
    placement: str = "auto"  # "auto" | "bottom" | "top" | "left" | "right" | "center"
    padding: int = 6


class TutorialOverlay(QWidget):
    """Full-window dimmed spotlight coachmark overlay with keyboard & resize tracking."""

    completed = Signal()
    skipped = Signal()
    finished = Signal(bool)  # True if completed, False if skipped

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("TutorialOverlay")
        self.setProperty("_ytbs_self_themed", True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._steps: list[TutorialStep] = []
        self._index: int = 0
        self._active: bool = False
        self._spotlight_rect: QRect = QRect()

        self._popover = QFrame(self)
        self._popover.setObjectName("TutorialPopover")
        self._popover.setFixedWidth(360)

        pop_lay = QVBoxLayout(self._popover)
        pop_lay.setContentsMargins(16, 14, 16, 14)
        pop_lay.setSpacing(10)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        self._step_pill = QLabel("")
        self._step_pill.setObjectName("TutorialStepPill")
        self._skip_btn = QPushButton(tr("Skip"))
        self._skip_btn.setObjectName("GhostButton")
        self._skip_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._skip_btn.clicked.connect(self.skip)
        hdr.addWidget(self._step_pill)
        hdr.addStretch(1)
        hdr.addWidget(self._skip_btn)
        pop_lay.addLayout(hdr)

        self._title_lbl = QLabel("")
        self._title_lbl.setObjectName("TutorialTitle")
        self._title_lbl.setWordWrap(True)
        pop_lay.addWidget(self._title_lbl)

        self._body_lbl = QLabel("")
        self._body_lbl.setObjectName("TutorialBody")
        self._body_lbl.setWordWrap(True)
        pop_lay.addWidget(self._body_lbl)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self._dots_host = QWidget()
        self._dots_lay = QHBoxLayout(self._dots_host)
        self._dots_lay.setContentsMargins(0, 0, 0, 0)
        self._dots_lay.setSpacing(5)

        self._back_btn = QPushButton(tr("Back"))
        self._back_btn.setObjectName("SecondaryButton")
        self._back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._back_btn.clicked.connect(self.prev_step)

        self._next_btn = QPushButton(tr("Next"))
        self._next_btn.setObjectName("PrimaryButton")
        self._next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._next_btn.clicked.connect(self.next_step)

        footer.addWidget(self._dots_host)
        footer.addStretch(1)
        footer.addWidget(self._back_btn)
        footer.addWidget(self._next_btn)
        pop_lay.addLayout(footer)

        if parent is not None:
            parent.installEventFilter(self)

        self._apply_popover_theme()
        self.hide()

    def is_active(self) -> bool:
        return self._active

    def current_index(self) -> int:
        return self._index

    def step_count(self) -> int:
        return len(self._steps)

    def start(self, steps: list[TutorialStep], start_index: int = 0) -> None:
        if not steps:
            return
        self._steps = list(steps)
        self._index = max(0, min(start_index, len(self._steps) - 1))
        self._active = True
        self._sync_geometry()
        self._rebuild_dots()
        self.show()
        self.raise_()
        self.setFocus()
        self._apply_step(self._index)

    def next_step(self) -> None:
        if not self._active:
            return
        if self._index + 1 >= len(self._steps):
            self._finish(completed=True)
            return
        self._index += 1
        self._apply_step(self._index)

    def prev_step(self) -> None:
        if not self._active or self._index <= 0:
            return
        self._index -= 1
        self._apply_step(self._index)

    def skip(self) -> None:
        if not self._active:
            return
        self._finish(completed=False)

    def _finish(self, *, completed: bool) -> None:
        self._active = False
        self.hide()
        if completed:
            self.completed.emit()
        else:
            self.skipped.emit()
        self.finished.emit(completed)

    def _rebuild_dots(self) -> None:
        while self._dots_lay.count():
            item = self._dots_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._dot_labels: list[QLabel] = []
        for _ in range(len(self._steps)):
            dot = QLabel()
            dot.setFixedSize(7, 7)
            self._dots_lay.addWidget(dot)
            self._dot_labels.append(dot)

    def _update_dots(self) -> None:
        light = is_light_theme()
        active_col = "#4F46E5" if light else "#7C83FF"
        idle_col = "#CBD5E1" if light else "#334155"
        for i, dot in enumerate(getattr(self, "_dot_labels", [])):
            is_cur = i == self._index
            dot.setFixedSize(16 if is_cur else 7, 7)
            dot.setStyleSheet(
                f"background-color: {active_col if is_cur else idle_col}; border-radius: 3px;"
            )

    def _apply_step(self, index: int) -> None:
        if not (0 <= index < len(self._steps)):
            return
        step = self._steps[index]
        if step.on_enter is not None:
            try:
                step.on_enter()
            except Exception:
                pass

        self._step_pill.setText(tr(f"Step {index + 1} of {len(self._steps)}"))
        self._title_lbl.setText(tr(step.title))
        self._body_lbl.setText(tr(step.body))
        self._skip_btn.setText(tr("Skip"))
        self._back_btn.setText(tr("Back"))
        self._back_btn.setVisible(index > 0)
        is_last = index == len(self._steps) - 1
        self._next_btn.setText(tr("Get Started" if is_last else "Next"))
        self._update_dots()
        self._apply_popover_theme()

        # Reposition once now and again after layout/splitter/scroll settles from on_enter()
        self._reposition_spotlight_and_popover()
        QTimer.singleShot(0, self._reposition_spotlight_and_popover)
        QTimer.singleShot(60, self._reposition_spotlight_and_popover)

    def _compute_visible_spotlight_rect(self, target: QWidget | None, padding: int) -> QRect:
        if target is None or not target.isVisible() or target.width() <= 4 or target.height() <= 4:
            return QRect()

        # If target sits inside a QScrollArea, scroll it into view before measuring coordinates
        anc = target.parentWidget()
        scroll_areas: list[QScrollArea] = []
        while anc is not None and anc is not self and anc is not self.parentWidget():
            if isinstance(anc, QScrollArea):
                scroll_areas.append(anc)
            anc = anc.parentWidget()
        for sa in reversed(scroll_areas):
            try:
                sa.ensureWidgetVisible(target, 16, 16)
            except Exception:
                pass

        top_left = self.mapFromGlobal(target.mapToGlobal(QPoint(0, 0)))
        raw_rect = QRect(top_left, target.size())
        pad = max(2, int(padding))
        overlay_safe = self.rect().adjusted(8, 8, -8, -8)
        clip_rect = overlay_safe
        for sa in scroll_areas:
            vp = sa.viewport()
            if vp is not None and vp.isVisible():
                vp_top_left = self.mapFromGlobal(vp.mapToGlobal(QPoint(0, 0)))
                vp_rect = QRect(vp_top_left, vp.size()).adjusted(-pad, -pad, pad, pad)
                clip_rect = clip_rect.intersected(vp_rect)
        if clip_rect.isEmpty():
            clip_rect = overlay_safe
        return raw_rect.adjusted(-pad, -pad, pad, pad).intersected(clip_rect)

    def _reposition_spotlight_and_popover(self) -> None:
        if not self._active or not (0 <= self._index < len(self._steps)):
            return
        self._sync_geometry()
        if self.width() < 40 or self.height() < 40:
            return
        step = self._steps[self._index]
        target = None
        try:
            target = step.target_getter()
        except Exception:
            target = None

        self._spotlight_rect = self._compute_visible_spotlight_rect(target, step.padding)

        margin = 16 if self.width() >= 520 and self.height() >= 420 else 10
        bounds = self.rect().adjusted(margin, margin, -margin, -margin)
        if bounds.width() < 120 or bounds.height() < 120:
            bounds = self.rect()

        pw = min(380, max(220, bounds.width()))
        self._popover.setFixedWidth(pw)
        if self._popover.layout() is not None:
            self._popover.layout().activate()
        self._body_lbl.setMinimumWidth(max(160, pw - 36))
        self._popover.adjustSize()
        sh = self._popover.sizeHint()
        ph = min(bounds.height(), max(sh.height(), self._popover.height(), 148))
        self._popover.resize(pw, ph)

        gap = 14 if bounds.height() >= 420 else 10
        max_x = max(bounds.left(), bounds.right() - pw + 1)
        max_y = max(bounds.top(), bounds.bottom() - ph + 1)

        def _clamp(rx: int, ry: int) -> tuple[int, int]:
            return (
                max(bounds.left(), min(int(rx), max_x)),
                max(bounds.top(), min(int(ry), max_y)),
            )

        if self._spotlight_rect.isEmpty() or step.placement == "center":
            px = bounds.left() + (bounds.width() - pw) // 2
            py = bounds.top() + (bounds.height() - ph) // 2
        else:
            sr = self._spotlight_rect
            order = (
                [step.placement, "bottom", "right", "top", "left"]
                if step.placement != "auto"
                else ["bottom", "right", "top", "left"]
            )
            raw_candidates: list[tuple[int, int, int]] = []
            seen_sides: set[str] = set()
            for rank, side in enumerate(order):
                if side in seen_sides:
                    continue
                seen_sides.add(side)
                if side == "bottom":
                    raw_candidates.append((rank, *_clamp(sr.center().x() - pw // 2, sr.bottom() + gap)))
                    raw_candidates.append((rank + 4, *_clamp(sr.left(), sr.bottom() + gap)))
                    raw_candidates.append((rank + 4, *_clamp(sr.right() - pw + 1, sr.bottom() + gap)))
                elif side == "top":
                    raw_candidates.append((rank, *_clamp(sr.center().x() - pw // 2, sr.top() - gap - ph)))
                    raw_candidates.append((rank + 4, *_clamp(sr.left(), sr.top() - gap - ph)))
                    raw_candidates.append((rank + 4, *_clamp(sr.right() - pw + 1, sr.top() - gap - ph)))
                elif side == "right":
                    raw_candidates.append((rank, *_clamp(sr.right() + gap, sr.center().y() - ph // 2)))
                    raw_candidates.append((rank + 4, *_clamp(sr.right() + gap, sr.top())))
                    raw_candidates.append((rank + 4, *_clamp(sr.right() + gap, sr.bottom() - ph + 1)))
                elif side == "left":
                    raw_candidates.append((rank, *_clamp(sr.left() - gap - pw, sr.center().y() - ph // 2)))
                    raw_candidates.append((rank + 4, *_clamp(sr.left() - gap - pw, sr.top())))
                    raw_candidates.append((rank + 4, *_clamp(sr.left() - gap - pw, sr.bottom() - ph + 1)))

            # Screen corners / edge anchors for giant targets on very short or small windows
            for corner_x, corner_y in (
                (max_x, max_y),
                (bounds.left(), max_y),
                (max_x, bounds.top()),
                (bounds.left(), bounds.top()),
                (bounds.left() + (bounds.width() - pw) // 2, max_y),
            ):
                raw_candidates.append((20, *_clamp(corner_x, corner_y)))

            def _score(cand: tuple[int, int, int]) -> tuple[int, int, int]:
                rank, cx, cy = cand
                pop_rect = QRect(cx, cy, pw, ph)
                inter = pop_rect.intersected(sr)
                overlap = max(0, inter.width()) * max(0, inter.height())
                # Also reward leaving slight breathing room around spotlight border
                pad_inter = pop_rect.intersected(sr.adjusted(-4, -4, 4, 4))
                pad_overlap = max(0, pad_inter.width()) * max(0, pad_inter.height())
                dx = pop_rect.center().x() - sr.center().x()
                dy = pop_rect.center().y() - sr.center().y()
                dist = dx * dx + dy * dy
                if overlap == 0 and pad_overlap == 0:
                    return (0, rank, dist)
                if overlap == 0:
                    return (1, pad_overlap, rank * 10000 + dist)
                return (2 + overlap, rank, dist)

            _, px, py = min(raw_candidates, key=_score)

        self._popover.move(int(px), int(py))
        self.raise_()
        self._popover.raise_()
        self.update()

    def _sync_geometry(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())

    def _apply_popover_theme(self) -> None:
        light = is_light_theme()
        font_family = (
            'font-family: "Segoe UI", "Microsoft YaHei UI", "PingFang SC", "Inter", sans-serif;'
        )
        if light:
            self._popover.setStyleSheet(
                f"""
                QFrame#TutorialPopover {{
                    background-color: #FFFFFF;
                    border: 1px solid #C7D2FE;
                    border-radius: 12px;
                }}
                QFrame#TutorialPopover QPushButton {{
                    {font_family}
                    font-size: 13px;
                    border-radius: 7px;
                    padding: 7px 14px;
                }}
                QFrame#TutorialPopover QPushButton#GhostButton {{
                    background-color: transparent;
                    border: 1px solid transparent;
                    color: #475569;
                    font-weight: 500;
                    padding: 5px 10px;
                }}
                QFrame#TutorialPopover QPushButton#GhostButton:hover {{
                    background-color: #F1F5F9;
                    border-color: #CBD5E1;
                    color: #0F172A;
                }}
                QFrame#TutorialPopover QPushButton#GhostButton:pressed {{
                    background-color: #E2E8F0;
                    color: #0F172A;
                }}
                QFrame#TutorialPopover QPushButton#GhostButton:disabled {{
                    background-color: transparent;
                    border-color: transparent;
                    color: #94A3B8;
                }}
                QFrame#TutorialPopover QPushButton#SecondaryButton {{
                    background-color: #FFFFFF;
                    border: 1px solid #CBD5E1;
                    color: #1E293B;
                    font-weight: 500;
                }}
                QFrame#TutorialPopover QPushButton#SecondaryButton:hover {{
                    background-color: #F1F5F9;
                    border-color: #94A3B8;
                    color: #0F172A;
                }}
                QFrame#TutorialPopover QPushButton#SecondaryButton:pressed {{
                    background-color: #E2E8F0;
                }}
                QFrame#TutorialPopover QPushButton#SecondaryButton:disabled {{
                    background-color: #F8FAFC;
                    border-color: #E2E8F0;
                    color: #94A3B8;
                }}
                QFrame#TutorialPopover QPushButton#PrimaryButton {{
                    background-color: #4F46E5;
                    border: 1px solid #4338CA;
                    color: #FFFFFF;
                    font-weight: 600;
                }}
                QFrame#TutorialPopover QPushButton#PrimaryButton:hover {{
                    background-color: #4338CA;
                    border-color: #3730A3;
                }}
                QFrame#TutorialPopover QPushButton#PrimaryButton:pressed {{
                    background-color: #3730A3;
                }}
                QFrame#TutorialPopover QPushButton#PrimaryButton:disabled {{
                    background-color: #E2E8F0;
                    border-color: #CBD5E1;
                    color: #94A3B8;
                }}
                """
            )
            self._step_pill.setStyleSheet(
                f"{font_family} background-color: #EEF2FF; border: 1px solid #C7D2FE; color: #4338CA; "
                "border-radius: 9px; padding: 2px 9px; font-size: 11px; font-weight: 700;"
            )
            self._title_lbl.setStyleSheet(
                f"{font_family} font-size: 15px; font-weight: 700; color: #0F172A; background: transparent;"
            )
            self._body_lbl.setStyleSheet(
                f"{font_family} font-size: 12px; color: #475569; line-height: 1.4; background: transparent;"
            )
        else:
            self._popover.setStyleSheet(
                f"""
                QFrame#TutorialPopover {{
                    background-color: #14192B;
                    border: 1px solid #4950A8;
                    border-radius: 12px;
                }}
                QFrame#TutorialPopover QPushButton {{
                    {font_family}
                    font-size: 13px;
                    border-radius: 7px;
                    padding: 7px 14px;
                }}
                QFrame#TutorialPopover QPushButton#GhostButton {{
                    background-color: transparent;
                    border: 1px solid transparent;
                    color: #A3B0C2;
                    font-weight: 500;
                    padding: 5px 10px;
                }}
                QFrame#TutorialPopover QPushButton#GhostButton:hover {{
                    background-color: #1D2340;
                    border-color: #2D3752;
                    color: #F1F5F9;
                }}
                QFrame#TutorialPopover QPushButton#GhostButton:pressed {{
                    background-color: #141928;
                    color: #FFFFFF;
                }}
                QFrame#TutorialPopover QPushButton#GhostButton:disabled {{
                    background-color: transparent;
                    border-color: transparent;
                    color: #4E5869;
                }}
                QFrame#TutorialPopover QPushButton#SecondaryButton {{
                    background-color: #181E30;
                    border: 1px solid #2A334D;
                    color: #E6ECF5;
                    font-weight: 500;
                }}
                QFrame#TutorialPopover QPushButton#SecondaryButton:hover {{
                    background-color: #202840;
                    border-color: #3D496E;
                    color: #FFFFFF;
                }}
                QFrame#TutorialPopover QPushButton#SecondaryButton:pressed {{
                    background-color: #141928;
                }}
                QFrame#TutorialPopover QPushButton#SecondaryButton:disabled {{
                    background-color: #121624;
                    border-color: #1E2438;
                    color: #596477;
                }}
                QFrame#TutorialPopover QPushButton#PrimaryButton {{
                    background-color: #6366F1;
                    border: 1px solid #7C83FF;
                    color: #FFFFFF;
                    font-weight: 600;
                }}
                QFrame#TutorialPopover QPushButton#PrimaryButton:hover {{
                    background-color: #7C83FF;
                    border-color: #9DA9FF;
                }}
                QFrame#TutorialPopover QPushButton#PrimaryButton:pressed {{
                    background-color: #4F46E5;
                }}
                QFrame#TutorialPopover QPushButton#PrimaryButton:disabled {{
                    background-color: #1B2032;
                    border-color: #252D45;
                    color: #596477;
                }}
                """
            )
            self._step_pill.setStyleSheet(
                f"{font_family} background-color: #1D2342; border: 1px solid #3E4680; color: #A5AAFF; "
                "border-radius: 9px; padding: 2px 9px; font-size: 11px; font-weight: 700;"
            )
            self._title_lbl.setStyleSheet(
                f"{font_family} font-size: 15px; font-weight: 700; color: #F8FAFC; background: transparent;"
            )
            self._body_lbl.setStyleSheet(
                f"{font_family} font-size: 12px; color: #CBD5E1; line-height: 1.4; background: transparent;"
            )
        self._update_dots()

    def refresh_theme(self) -> None:
        self._apply_popover_theme()
        self.update()

    def refresh_language(self) -> None:
        if self._active and 0 <= self._index < len(self._steps):
            self._apply_step(self._index)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if watched is self.parentWidget() and self._active:
            if event.type() in (
                QEvent.Type.Resize,
                QEvent.Type.Show,
                QEvent.Type.Move,
                QEvent.Type.LayoutRequest,
                QEvent.Type.WindowStateChange,
            ):
                QTimer.singleShot(0, self._reposition_spotlight_and_popover)
                QTimer.singleShot(50, self._reposition_spotlight_and_popover)
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if not self._active:
            super().keyPressEvent(event)
            return
        k = event.key()
        if k == Qt.Key.Key_Escape:
            self.skip()
            event.accept()
            return
        if k in (Qt.Key.Key_Right, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.next_step()
            event.accept()
            return
        if k == Qt.Key.Key_Left:
            self.prev_step()
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        if not self._active:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        full_path = QPainterPath()
        full_path.setFillRule(Qt.FillRule.OddEvenFill)
        full_path.addRect(QRectF(self.rect()))

        if not self._spotlight_rect.isEmpty():
            spot_f = QRectF(self._spotlight_rect)
            full_path.addRoundedRect(spot_f, 12.0, 12.0)

        dim_color = QColor(15, 23, 42, 165) if is_light_theme() else QColor(6, 9, 17, 192)
        painter.fillPath(full_path, dim_color)

        if not self._spotlight_rect.isEmpty():
            spot_f = QRectF(self._spotlight_rect)
            outer_glow = QPen(QColor(99, 102, 241, 90), 6.0)
            painter.setPen(outer_glow)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(spot_f.adjusted(-1, -1, 1, 1), 13.0, 13.0)

            ring_pen = QPen(QColor("#4F46E5" if is_light_theme() else "#818CF8"), 2.0)
            painter.setPen(ring_pen)
            painter.drawRoundedRect(spot_f, 12.0, 12.0)

        painter.end()
