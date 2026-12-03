"""工作台分布进度环与图例（全令牌配色 + QPainter 进场扫描动效）。"""

from __future__ import annotations

from dataclasses import dataclass
from math import atan2, cos, degrees, hypot, radians, sin

from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from ui.materials import (
    DEFAULT_STATIC_PHASE,
    breathing_clock,
    is_ambient_enabled,
    is_breathing_enabled,
)
from ui.tokens import (
    COLOR_DANGER,
    COLOR_DANGER_TEXT,
    COLOR_LINE,
    COLOR_LINE_DARK,
    COLOR_PRIMARY_LIGHT,
    COLOR_SURFACE,
    COLOR_SURFACE_ALT,
    COLOR_WARNING,
    COLOR_WARNING_TEXT,
    COLOR_WB_ACCENT,
    COLOR_WB_ACCENT_BG,
    COLOR_WB_ACCENT_BORDER,
    COLOR_WB_ACCENT_DARK,
    COLOR_WB_ACCENT_SOFT,
    COLOR_WB_NEUTRAL_DARK,
    COLOR_WB_NEUTRAL_HOVER,
    COLOR_WB_NEUTRAL_INK,
    COLOR_WB_NEUTRAL_MUTED,
    COLOR_WB_NEUTRAL_SUBTLE,
    COLOR_WB_NEUTRAL_SURFACE,
    COLOR_WB_NEUTRAL_TRACK,
    COLOR_WB_PRIMARY_SOFT,
    COLOR_WB_SECONDARY_BG,
    COLOR_WB_SECONDARY_BORDER,
    COLOR_WB_SECONDARY_DARK,
    COLOR_WB_SECONDARY_SOFT,
    WORKBENCH_RING_PALETTE,
    WORKBENCH_RING_SWEEP_DURATION_MS,
)
from ui.workbench_widgets import label

PALETTE = WORKBENCH_RING_PALETTE
_HEADLESS_PLATFORMS = frozenset({"offscreen", "minimal", "minimalegl"})


def _is_headless_platform() -> bool:
    app = QApplication.instance()
    if app is None:
        return True
    return (app.platformName() or "").strip().lower() in _HEADLESS_PLATFORMS


class _Ring(QWidget):
    """纯 QPainter 绘制的分布进度环，支持进场扫描与悬停高亮。"""

    def __init__(self, rows, unit: str, *, auto_sweep: bool = True) -> None:
        super().__init__()
        self.rows = list(rows)
        self.unit = unit
        self.total = sum(count for _, count in self.rows)
        self.active = -1
        self._phase = DEFAULT_STATIC_PHASE
        self._clock_bound = False
        self._auto_sweep = bool(auto_sweep)
        self._allow_offscreen = False
        self._sweep = 1.0
        self._sweep_anim: QVariantAnimation | None = None
        self.segments: list[tuple[float, float]] = []
        start = 0.0
        if self.total > 0:
            for _name, count in self.rows:
                span = 360.0 * count / self.total
                self.segments.append((start, span))
                start += span
        self.setFixedSize(152, 152)
        self.setMouseTracking(True)
        self.setAccessibleName(f"合计 {self.total} {unit}")
        self.setAccessibleDescription("，".join(f"{name} {count} {unit}" for name, count in self.rows))

    @property
    def sweep_progress(self) -> float:
        return self._sweep

    @property
    def is_sweeping(self) -> bool:
        return bool(
            self._sweep_anim is not None
            and self._sweep_anim.state() == QVariantAnimation.State.Running
        )

    @property
    def allow_offscreen(self) -> bool:
        return self._allow_offscreen

    @allow_offscreen.setter
    def allow_offscreen(self, value: bool) -> None:
        self._allow_offscreen = bool(value)

    def _can_animate(self) -> bool:
        if not is_breathing_enabled() or self.total <= 0:
            return False
        if not self.isVisible():
            return False
        if _is_headless_platform() and not self._allow_offscreen:
            return False
        return True

    def start_sweep(self, *, force: bool = False) -> None:
        """启动顺时针进场扫描动画；条件不满足时直接落定终态。"""
        self.stop_sweep(snap_to_end=False)
        if not (self._can_animate() or (force and is_breathing_enabled() and self.total > 0)):
            self._sweep = 1.0
            self.update()
            return
        self._sweep = 0.0
        anim = QVariantAnimation(self)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setDuration(WORKBENCH_RING_SWEEP_DURATION_MS)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(self._on_sweep_value)
        anim.finished.connect(self._on_sweep_finished)
        self._sweep_anim = anim
        anim.start()
        self.update()

    def stop_sweep(self, *, snap_to_end: bool = True) -> None:
        """立即停止扫描动画（用于隐藏、切页或切换关闭动效）。"""
        if self._sweep_anim is not None:
            if self._sweep_anim.state() == QVariantAnimation.State.Running:
                self._sweep_anim.stop()
            self._sweep_anim.deleteLater()
            self._sweep_anim = None
        if snap_to_end:
            self._sweep = 1.0
            self.update()

    def _on_sweep_value(self, value: object) -> None:
        try:
            self._sweep = max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            self._sweep = 1.0
        self.update()

    def _on_sweep_finished(self) -> None:
        self._sweep = 1.0
        if self._sweep_anim is not None:
            self._sweep_anim.deleteLater()
            self._sweep_anim = None
        self.update()

    def highlight(self, index: int) -> None:
        if index != self.active:
            self.active = index
            self.update()

    def _ensure_clock(self) -> None:
        if self._clock_bound:
            return
        clock = breathing_clock(create=True)
        if clock is not None:
            self._phase = clock.phase
            clock.register(self, self._on_phase)
            self._clock_bound = True

    def _on_phase(self, phase: float) -> None:
        if not is_ambient_enabled():
            return
        self._phase = phase
        self.update()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._ensure_clock()
        clock = breathing_clock(create=False)
        if clock is not None:
            clock.reconcile()
        if self._auto_sweep:
            self.start_sweep()

    def hideEvent(self, event) -> None:  # noqa: N802
        self.stop_sweep(snap_to_end=True)
        super().hideEvent(event)
        clock = breathing_clock(create=False)
        if clock is not None:
            clock.reconcile()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        point = event.position()
        x = point.x() - self.width() / 2.0
        y = point.y() - self.height() / 2.0
        radius = hypot(x, y)
        if 46.0 <= radius <= 74.0 and self.segments:
            angle = degrees(atan2(x, -y)) % 360.0
            self.highlight(
                next(
                    (i for i, (start, span) in enumerate(self.segments) if start <= angle < start + span),
                    -1,
                )
            )
        else:
            self.highlight(-1)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.highlight(-1)
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        center = QPointF(w / 2.0, h / 2.0)
        bounds = QRectF(self.rect()).adjusted(15.0, 15.0, -15.0, -15.0)
        phase = self._phase if is_breathing_enabled() else DEFAULT_STATIC_PHASE

        # 柔和外环微光
        if is_ambient_enabled():
            aura = QRadialGradient(center, w * 0.5)
            glow_hex = PALETTE[self.active % len(PALETTE)][1] if self.active >= 0 else COLOR_WB_PRIMARY_SOFT
            glow = QColor(glow_hex)
            glow.setAlpha(int(14 + 20 * phase))
            glow_end = QColor(glow)
            glow_end.setAlpha(0)
            aura.setColorAt(0.56, QColor(0, 0, 0, 0))
            aura.setColorAt(0.82, glow)
            aura.setColorAt(1.0, glow_end)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(aura)
            painter.drawEllipse(QRectF(self.rect()).adjusted(2.0, 2.0, -2.0, -2.0))

        # 中心浅白底圆与细腻轨道
        inner_disk = bounds.adjusted(9.0, 9.0, -9.0, -9.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLOR_WB_NEUTRAL_SURFACE))
        painter.drawEllipse(inner_disk)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(COLOR_WB_NEUTRAL_TRACK), 15.0))
        painter.drawEllipse(bounds)

        # 按当前扫描进度绘制各段圆弧
        sweep_limit = 360.0 * self._sweep
        active_tip_color = QColor(COLOR_WB_PRIMARY_SOFT)
        if sweep_limit > 0.25 and self.segments:
            for index, (start, span) in enumerate(self.segments):
                if start >= sweep_limit:
                    break
                visible_span = min(span, sweep_limit - start)
                if visible_span <= 0.2:
                    continue
                selected = index == self.active
                a, b = (QColor(color) for color in PALETTE[index % len(PALETTE)])
                active_tip_color = QColor(b)
                gradient = QLinearGradient(bounds.topLeft(), bounds.bottomRight())
                if self.active >= 0 and not selected:
                    a.setAlpha(125)
                    b.setAlpha(125)
                gradient.setColorAt(0.0, a)
                gradient.setColorAt(1.0, b)

                full_single = len(self.segments) == 1 and visible_span >= 359.5
                gap = 0.0 if full_single else min(2.2, visible_span * 0.16)
                arc_start = round((90.0 - start - gap / 2.0) * 16.0)
                arc_span = -max(1, round((visible_span - gap) * 16.0))

                if selected and is_ambient_enabled():
                    halo_color = QColor(b)
                    halo_color.setAlpha(int(40 + 32 * phase))
                    halo_pen = QPen(halo_color, 26.0)
                    halo_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                    painter.setPen(halo_pen)
                    if full_single:
                        painter.drawEllipse(bounds)
                    else:
                        painter.drawArc(bounds, arc_start, arc_span)

                pen = QPen(QBrush(gradient), 21.0 if selected else 15.5)
                pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                painter.setPen(pen)
                if full_single:
                    painter.drawEllipse(bounds)
                else:
                    painter.drawArc(bounds, arc_start, arc_span)

            # 扫描前沿微光点（仅扫描进行中可见）
            if 0.02 < self._sweep < 0.995 and is_ambient_enabled():
                tip_rad = radians(sweep_limit - 90.0)
                radius = bounds.width() / 2.0
                tip = QPointF(center.x() + cos(tip_rad) * radius, center.y() + sin(tip_rad) * radius)
                tip_glow = QRadialGradient(tip, 14.0)
                c0 = QColor(active_tip_color)
                c0.setAlpha(175)
                c1 = QColor(active_tip_color)
                c1.setAlpha(0)
                tip_glow.setColorAt(0.0, c0)
                tip_glow.setColorAt(1.0, c1)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(tip_glow)
                painter.drawEllipse(tip, 14.0, 14.0)

        # 中央数字与副标题
        if self.active >= 0 and self.active < len(self.rows):
            name, number = self.rows[self.active]
            display_number = number
            secondary = f"{name} · {number / self.total:.0%}" if self.total > 0 else name
        else:
            name = "合计"
            display_number = int(round(self.total * self._sweep)) if self._sweep < 0.999 else self.total
            secondary = f"{name}（{self.unit}）"

        value_text = f"{display_number:,}"
        font = self.font()
        font.setPixelSize(23 if len(value_text) < 6 else 18)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(COLOR_WB_NEUTRAL_DARK))
        painter.drawText(QRectF(18.0, 48.0, w - 36.0, 32.0), Qt.AlignmentFlag.AlignCenter, value_text)

        font.setPixelSize(11)
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QColor(COLOR_WB_NEUTRAL_MUTED))
        elided = QFontMetrics(font).elidedText(secondary, Qt.TextElideMode.ElideRight, int(w - 44))
        painter.drawText(QRectF(22.0, 81.0, w - 44.0, 20.0), Qt.AlignmentFlag.AlignCenter, elided)
        painter.end()


class _LegendDot(QWidget):
    """纯 QPainter 绘制的图例圆形色标，零硬编码样式表。"""

    def __init__(self, color_hex: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._color = QColor(color_hex)
        self.setFixedSize(10, 10)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)
        painter.drawEllipse(QRectF(1.0, 1.0, 8.0, 8.0))
        painter.end()


class _LegendItem(QFrame):
    """进度环右侧图例行：悬停时联动高亮对应弧段，零几何变化。"""

    def __init__(self, ring: _Ring, index: int, name: str, count: int, unit: str) -> None:
        super().__init__()
        self._ring = ring
        self._index = index
        self._hovered = False
        self._dot_color = PALETTE[index % len(PALETTE)][0]
        self.setObjectName("WorkbenchLegend")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFixedHeight(26)
        ratio = (count / ring.total) if ring.total > 0 else 0.0
        self.setToolTip(f"{name}　{count:,} {unit}（{ratio:.1%}）")

        row = QHBoxLayout(self)
        row.setContentsMargins(8, 2, 8, 2)
        row.setSpacing(8)
        row.addWidget(_LegendDot(self._dot_color, self))

        title = label(name, "WorkbenchLegendLabel")
        row.addWidget(title, 1)

        value = label(f"{count:,} {unit}", "WorkbenchLegendLabel")
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(value)

        pct = label(f"{ratio:.0%}", "WorkbenchCaption")
        pct.setFixedWidth(34)
        pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(pct)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self._ring.highlight(self._index)
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self._ring.highlight(-1)
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        if not self._hovered:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 6.0, 6.0)
        painter.fillPath(path, QColor(COLOR_WB_NEUTRAL_HOVER))
        accent = QColor(self._dot_color)
        accent.setAlpha(155)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        painter.drawRoundedRect(QRectF(1.5, 5.0, 2.5, max(4.0, rect.height() - 9.0)), 1.2, 1.2)
        painter.end()


class WorkbenchRingChart(QWidget):
    """工作台双栏分布进度环与自适应图例组件。"""

    def __init__(self, rows, unit: str, *, auto_sweep: bool = True) -> None:
        super().__init__()
        self.ring = _Ring(rows, unit, auto_sweep=auto_sweep)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 2, 0, 2)
        outer.setSpacing(14)
        outer.addWidget(self.ring, 0, Qt.AlignmentFlag.AlignVCenter)

        legend = QVBoxLayout()
        legend.setContentsMargins(0, 0, 0, 0)
        legend.setSpacing(4)
        legend.addStretch(1)
        for index, (name, count) in enumerate(rows):
            legend.addWidget(_LegendItem(self.ring, index, name, count, unit))
        legend.addStretch(1)
        outer.addLayout(legend, 1)

    @property
    def is_sweeping(self) -> bool:
        return self.ring.is_sweeping

    def set_allow_offscreen(self, allow: bool) -> None:
        self.ring.allow_offscreen = allow

    def replay_sweep(self, *, force: bool = False) -> None:
        self.ring.start_sweep(force=force)

    def stop_animation(self) -> None:
        self.ring.stop_sweep(snap_to_end=True)


# ---------------------------------------------------------------------------
# 心灵预警分布环图与异常名单浮层（纯 QPainter + 全令牌配色）
# ---------------------------------------------------------------------------

_PSYCH_ARC_COLORS: dict[str, tuple[str, str]] = {
    "danger": (COLOR_DANGER, COLOR_DANGER_TEXT),
    "amber": (COLOR_WB_ACCENT, COLOR_WB_ACCENT_SOFT),
    "warning": (COLOR_WARNING, COLOR_WB_ACCENT_SOFT),
    "success": (COLOR_WB_SECONDARY_DARK, COLOR_WB_SECONDARY_SOFT),
    "muted": (COLOR_WB_NEUTRAL_MUTED, COLOR_WB_NEUTRAL_SUBTLE),
}

_PSYCH_TONE_BADGE: dict[str, tuple[str, str, str]] = {
    "danger": (COLOR_DANGER, COLOR_DANGER_TEXT, COLOR_SURFACE_ALT),
    "amber": (COLOR_WB_ACCENT, COLOR_WB_ACCENT_DARK, COLOR_WB_ACCENT_BG),
    "warning": (COLOR_WARNING, COLOR_WARNING_TEXT, COLOR_WB_ACCENT_BG),
    "success": (COLOR_WB_SECONDARY_DARK, COLOR_WB_SECONDARY_DARK, COLOR_WB_SECONDARY_BG),
    "muted": (COLOR_WB_NEUTRAL_MUTED, COLOR_WB_NEUTRAL_MUTED, COLOR_SURFACE_ALT),
}


@dataclass(frozen=True)
class PsychAlertStudent:
    """心灵预警异常扇区内的学生摘要（仅已解锁态在内存中构建，锁定即清空）。"""

    sid: str
    name: str
    class_name: str
    status: str
    note: str = ""


@dataclass(frozen=True)
class PsychRingSegment:
    """心理状态圆环单个扇区数据。"""

    label: str
    count: int
    tone: str
    alert: bool = False
    students: tuple[PsychAlertStudent, ...] = ()


class _PsychStudentRow(QPushButton):
    """异常名单浮层内的单名学生按钮，点击按 sid 跳转该生资料详情页。"""

    def __init__(self, student: PsychAlertStudent, tone: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._student = student
        self._tone = tone
        self._hovered = False
        self.setObjectName("PsychAlertStudentRow")
        self.setFlat(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFixedHeight(48 if student.note else 38)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet(
            "QPushButton#PsychAlertStudentRow { border: 0px; padding: 0px; margin: 0px; background: transparent; }"
        )
        cls_text = student.class_name or "未分班"
        bare_sid = student.sid.removeprefix("sid:")
        self.setAccessibleName(f"{student.name} {bare_sid}")
        tip = f"{student.name} · {bare_sid} · {cls_text}"
        if student.note:
            tip = f"{tip}\n备注：{student.note}"
        self.setToolTip(tip)

    @property
    def sid(self) -> str:
        return self._student.sid

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 8.0, 8.0)

        dot_hex, text_hex, soft_bg_hex = _PSYCH_TONE_BADGE.get(self._tone, _PSYCH_TONE_BADGE["muted"])
        bg = QColor(COLOR_PRIMARY_LIGHT if self._hovered else COLOR_SURFACE_ALT)
        if self.isDown():
            bg = QColor(soft_bg_hex)
        painter.fillPath(path, bg)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(dot_hex if self._hovered else COLOR_LINE), 1.0))
        painter.drawPath(path)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(dot_hex))
        painter.drawEllipse(QPointF(13.0, rect.center().y()), 3.5, 3.5)

        bare_sid = self._student.sid.removeprefix("sid:")
        cls_text = self._student.class_name or "未分班"
        head_text = f"{self._student.name} · {bare_sid} · {cls_text}"

        action_font = self.font()
        action_font.setPixelSize(11)
        action_font.setBold(True)
        action_text = "查看 ›"
        action_w = QFontMetrics(action_font).horizontalAdvance(action_text) + 10.0

        text_x = 24.0
        text_w = max(40.0, rect.width() - text_x - action_w - 10.0)

        title_font = self.font()
        title_font.setPixelSize(12)
        title_font.setBold(True)
        painter.setFont(title_font)
        painter.setPen(QColor(COLOR_WB_NEUTRAL_DARK))
        elided_head = QFontMetrics(title_font).elidedText(head_text, Qt.TextElideMode.ElideRight, int(text_w))
        if self._student.note:
            painter.drawText(
                QRectF(text_x, 5.0, text_w, 18.0),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                elided_head,
            )
            note_font = self.font()
            note_font.setPixelSize(11)
            note_font.setBold(False)
            painter.setFont(note_font)
            painter.setPen(QColor(COLOR_WB_NEUTRAL_MUTED))
            elided_note = QFontMetrics(note_font).elidedText(
                self._student.note, Qt.TextElideMode.ElideRight, int(text_w)
            )
            painter.drawText(
                QRectF(text_x, 24.0, text_w, 17.0),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                elided_note,
            )
        else:
            painter.drawText(
                QRectF(text_x, 0.0, text_w, rect.height()),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                elided_head,
            )

        painter.setFont(action_font)
        painter.setPen(QColor(text_hex if self._hovered else COLOR_WB_NEUTRAL_MUTED))
        painter.drawText(
            QRectF(rect.right() - action_w - 8.0, 0.0, action_w, rect.height()),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            action_text,
        )
        painter.end()


class PsychAlertPopup(QFrame):
    """异常扇区悬停/点击弹出的学生名单浮层（独立轻量工具窗口，零抢焦）。"""

    student_selected = Signal(str)
    closed = Signal()
    mouse_left = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            parent,
            Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setObjectName("PsychAlertPopup")
        self.setFixedWidth(316)
        self._segment_index = -1
        self._rows: list[_PsychStudentRow] = []
        self._pointer_inside = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(0)

        self._panel = QFrame(self)
        self._panel.setObjectName("PsychAlertPopupPanel")
        panel_box = QVBoxLayout(self._panel)
        panel_box.setContentsMargins(14, 12, 14, 12)
        panel_box.setSpacing(8)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        self._title_label = label("心理异常关注名单", "H3")
        head.addWidget(self._title_label, 1)
        close_btn = QPushButton("关闭")
        close_btn.setObjectName("Ghost")
        close_btn.setMinimumHeight(26)
        close_btn.clicked.connect(self.dismiss)
        head.addWidget(close_btn)
        panel_box.addLayout(head)

        self._hint_label = label("点击学生可直达资料详情页", "WorkbenchCaption")
        panel_box.addWidget(self._hint_label)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setMaximumHeight(210)
        self._list_host = QWidget()
        self._list_layout = QVBoxLayout(self._list_host)
        self._list_layout.setContentsMargins(0, 0, 0, 0)
        self._list_layout.setSpacing(6)
        self._scroll.setWidget(self._list_host)
        panel_box.addWidget(self._scroll)

        outer.addWidget(self._panel)

    @property
    def segment_index(self) -> int:
        return self._segment_index

    @property
    def pointer_inside(self) -> bool:
        return self._pointer_inside

    def student_buttons(self) -> list[_PsychStudentRow]:
        return [row for row in self._rows if isValid(row)]

    def set_segment(self, index: int, segment: PsychRingSegment) -> None:
        self._segment_index = index
        self._clear_rows()
        self._title_label.setText(f"{segment.label} · {segment.count} 人")
        for student in segment.students:
            row = _PsychStudentRow(student, segment.tone, self._list_host)
            row.clicked.connect(lambda _=False, sid=student.sid: self._choose(sid))
            self._rows.append(row)
            self._list_layout.addWidget(row)
        self._list_layout.addStretch(1)
        content_h = sum(row.height() for row in self._rows) + max(0, len(self._rows) - 1) * 6 + 6
        self._scroll.setFixedHeight(min(210, max(44, content_h)))
        self.adjustSize()

    def _choose(self, sid: str) -> None:
        self.dismiss()
        if sid:
            self.student_selected.emit(sid)

    def _clear_rows(self) -> None:
        self._rows.clear()
        while self._list_layout.count():
            item = self._list_layout.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.hide()
                widget.deleteLater()

    def clear_students(self) -> None:
        self._segment_index = -1
        self._clear_rows()
        self.hide()

    def dismiss(self) -> None:
        self._pointer_inside = False
        self.hide()
        self.closed.emit()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._pointer_inside = True
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._pointer_inside = False
        self.mouse_left.emit()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self._panel.geometry()).adjusted(0.5, 0.5, -0.5, -0.5)
        if rect.width() <= 4.0 or rect.height() <= 4.0:
            return
        painter.setPen(Qt.PenStyle.NoPen)
        for spread, dy, alpha in ((3.0, 3.0, 12), (1.5, 1.5, 18)):
            shadow = rect.adjusted(-spread, -spread + dy, spread, spread + dy)
            painter.setBrush(QColor(15, 23, 42, alpha))
            painter.drawRoundedRect(shadow, 11.0 + spread, 11.0 + spread)
        path = QPainterPath()
        path.addRoundedRect(rect, 11.0, 11.0)
        painter.fillPath(path, QColor(COLOR_SURFACE))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(COLOR_LINE_DARK), 1.0))
        painter.drawPath(path)
        painter.end()


class _PsychRing(QWidget):
    """纯 QPainter 自绘心理状态圆环，支持异常扇区悬停/点击交互。"""

    segment_hovered = Signal(int, QPoint)
    segment_clicked = Signal(int, QPoint)

    def __init__(self, segments: tuple[PsychRingSegment, ...], *, auto_sweep: bool = True) -> None:
        super().__init__()
        self.segments_data = list(segments)
        self.total = sum(seg.count for seg in self.segments_data)
        self.alert_total = sum(seg.count for seg in self.segments_data if seg.alert)
        self.active = -1
        self._phase = DEFAULT_STATIC_PHASE
        self._clock_bound = False
        self._auto_sweep = bool(auto_sweep)
        self._allow_offscreen = False
        self._sweep = 1.0
        self._sweep_anim: QVariantAnimation | None = None
        # (原始 segment 下标, 起始角度, 跨度角度)
        self.arcs: list[tuple[int, float, float]] = []
        start = 0.0
        if self.total > 0:
            for idx, seg in enumerate(self.segments_data):
                if seg.count <= 0:
                    continue
                span = 360.0 * seg.count / self.total
                self.arcs.append((idx, start, span))
                start += span
        self.setFixedSize(152, 152)
        self.setMouseTracking(True)
        self.setAccessibleName(f"在册学生共 {self.total} 人，异常关注 {self.alert_total} 人")

    @property
    def sweep_progress(self) -> float:
        return self._sweep

    @property
    def is_sweeping(self) -> bool:
        return bool(
            self._sweep_anim is not None
            and self._sweep_anim.state() == QVariantAnimation.State.Running
        )

    @property
    def allow_offscreen(self) -> bool:
        return self._allow_offscreen

    @allow_offscreen.setter
    def allow_offscreen(self, value: bool) -> None:
        self._allow_offscreen = bool(value)

    def _can_animate(self) -> bool:
        if not is_breathing_enabled() or self.total <= 0:
            return False
        if not self.isVisible():
            return False
        if _is_headless_platform() and not self._allow_offscreen:
            return False
        return True

    def start_sweep(self, *, force: bool = False) -> None:
        self.stop_sweep(snap_to_end=False)
        if not (self._can_animate() or (force and is_breathing_enabled() and self.total > 0)):
            self._sweep = 1.0
            self.update()
            return
        self._sweep = 0.0
        anim = QVariantAnimation(self)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setDuration(WORKBENCH_RING_SWEEP_DURATION_MS)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(self._on_sweep_value)
        anim.finished.connect(self._on_sweep_finished)
        self._sweep_anim = anim
        anim.start()
        self.update()

    def stop_sweep(self, *, snap_to_end: bool = True) -> None:
        if self._sweep_anim is not None:
            if self._sweep_anim.state() == QVariantAnimation.State.Running:
                self._sweep_anim.stop()
            self._sweep_anim.deleteLater()
            self._sweep_anim = None
        if snap_to_end:
            self._sweep = 1.0
            self.update()

    def _on_sweep_value(self, value: object) -> None:
        try:
            self._sweep = max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            self._sweep = 1.0
        self.update()

    def _on_sweep_finished(self) -> None:
        self._sweep = 1.0
        if self._sweep_anim is not None:
            self._sweep_anim.deleteLater()
            self._sweep_anim = None
        self.update()

    def highlight(self, seg_index: int) -> None:
        if seg_index != self.active:
            self.active = seg_index
            self.update()

    def _hit_test(self, pos: QPointF) -> int:
        x = pos.x() - self.width() / 2.0
        y = pos.y() - self.height() / 2.0
        radius = hypot(x, y)
        if 42.0 <= radius <= 74.0 and self.arcs:
            angle = degrees(atan2(x, -y)) % 360.0
            return next(
                (seg_idx for seg_idx, start, span in self.arcs if start <= angle < start + span),
                -1,
            )
        return -1

    def segment_anchor(self, seg_index: int) -> QPoint:
        for idx, start, span in self.arcs:
            if idx == seg_index:
                mid = radians(start + span / 2.0 - 90.0)
                r = 64.0
                local = QPoint(int(round(self.width() / 2.0 + cos(mid) * r)),
                               int(round(self.height() / 2.0 + sin(mid) * r)))
                return self.mapToGlobal(local)
        return self.mapToGlobal(QPoint(self.width() // 2, self.height() // 2))

    def _ensure_clock(self) -> None:
        if self._clock_bound:
            return
        clock = breathing_clock(create=True)
        if clock is not None:
            self._phase = clock.phase
            clock.register(self, self._on_phase)
            self._clock_bound = True

    def _on_phase(self, phase: float) -> None:
        if not is_ambient_enabled():
            return
        self._phase = phase
        self.update()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._ensure_clock()
        clock = breathing_clock(create=False)
        if clock is not None:
            clock.reconcile()
        if self._auto_sweep:
            self.start_sweep()

    def hideEvent(self, event) -> None:  # noqa: N802
        self.stop_sweep(snap_to_end=True)
        super().hideEvent(event)
        clock = breathing_clock(create=False)
        if clock is not None:
            clock.reconcile()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        hit = self._hit_test(event.position())
        self.highlight(hit)
        is_clickable = hit >= 0 and hit < len(self.segments_data) and self.segments_data[hit].alert and self.segments_data[hit].count > 0
        self.setCursor(Qt.CursorShape.PointingHandCursor if is_clickable else Qt.CursorShape.ArrowCursor)
        global_pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else self.mapToGlobal(event.position().toPoint())
        self.segment_hovered.emit(hit, global_pos)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            hit = self._hit_test(event.position())
            if 0 <= hit < len(self.segments_data):
                seg = self.segments_data[hit]
                if seg.alert and seg.count > 0:
                    global_pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else self.mapToGlobal(event.position().toPoint())
                    self.segment_clicked.emit(hit, global_pos)
                    event.accept()
                    return
        super().mousePressEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.highlight(-1)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.segment_hovered.emit(-1, QPoint())
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        center = QPointF(w / 2.0, h / 2.0)
        bounds = QRectF(self.rect()).adjusted(15.0, 15.0, -15.0, -15.0)
        phase = self._phase if is_breathing_enabled() else DEFAULT_STATIC_PHASE

        if is_ambient_enabled():
            aura = QRadialGradient(center, w * 0.5)
            if 0 <= self.active < len(self.segments_data):
                glow_hex = _PSYCH_ARC_COLORS.get(self.segments_data[self.active].tone, _PSYCH_ARC_COLORS["muted"])[0]
            else:
                glow_hex = COLOR_DANGER if self.alert_total > 0 else COLOR_WB_SECONDARY_SOFT
            glow = QColor(glow_hex)
            glow.setAlpha(int(14 + 20 * phase))
            glow_end = QColor(glow)
            glow_end.setAlpha(0)
            aura.setColorAt(0.56, QColor(0, 0, 0, 0))
            aura.setColorAt(0.82, glow)
            aura.setColorAt(1.0, glow_end)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(aura)
            painter.drawEllipse(QRectF(self.rect()).adjusted(2.0, 2.0, -2.0, -2.0))

        inner_disk = bounds.adjusted(9.0, 9.0, -9.0, -9.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLOR_WB_NEUTRAL_SURFACE))
        painter.drawEllipse(inner_disk)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(COLOR_WB_NEUTRAL_TRACK), 15.0))
        painter.drawEllipse(bounds)

        sweep_limit = 360.0 * self._sweep
        active_tip_color = QColor(COLOR_WB_PRIMARY_SOFT)
        if sweep_limit > 0.25 and self.arcs:
            for seg_idx, start, span in self.arcs:
                if start >= sweep_limit:
                    break
                visible_span = min(span, sweep_limit - start)
                if visible_span <= 0.2:
                    continue
                seg = self.segments_data[seg_idx]
                selected = seg_idx == self.active
                c_a, c_b = _PSYCH_ARC_COLORS.get(seg.tone, _PSYCH_ARC_COLORS["muted"])
                a, b = QColor(c_a), QColor(c_b)
                active_tip_color = QColor(a)
                gradient = QLinearGradient(bounds.topLeft(), bounds.bottomRight())
                if self.active >= 0 and not selected:
                    a.setAlpha(120)
                    b.setAlpha(120)
                gradient.setColorAt(0.0, a)
                gradient.setColorAt(1.0, b)

                full_single = len(self.arcs) == 1 and visible_span >= 359.5
                gap = 0.0 if full_single else min(2.2, visible_span * 0.16)
                arc_start = round((90.0 - start - gap / 2.0) * 16.0)
                arc_span = -max(1, round((visible_span - gap) * 16.0))

                if selected and is_ambient_enabled():
                    halo_color = QColor(c_a)
                    halo_color.setAlpha(int(44 + 32 * phase))
                    halo_pen = QPen(halo_color, 26.0)
                    halo_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                    painter.setPen(halo_pen)
                    if full_single:
                        painter.drawEllipse(bounds)
                    else:
                        painter.drawArc(bounds, arc_start, arc_span)

                pen = QPen(QBrush(gradient), 21.0 if selected else 15.5)
                pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                painter.setPen(pen)
                if full_single:
                    painter.drawEllipse(bounds)
                else:
                    painter.drawArc(bounds, arc_start, arc_span)

            if 0.02 < self._sweep < 0.995 and is_ambient_enabled():
                tip_rad = radians(sweep_limit - 90.0)
                radius = bounds.width() / 2.0
                tip = QPointF(center.x() + cos(tip_rad) * radius, center.y() + sin(tip_rad) * radius)
                tip_glow = QRadialGradient(tip, 14.0)
                c0 = QColor(active_tip_color)
                c0.setAlpha(175)
                c1 = QColor(active_tip_color)
                c1.setAlpha(0)
                tip_glow.setColorAt(0.0, c0)
                tip_glow.setColorAt(1.0, c1)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(tip_glow)
                painter.drawEllipse(tip, 14.0, 14.0)

        if 0 <= self.active < len(self.segments_data):
            seg = self.segments_data[self.active]
            display_number = seg.count
            secondary = f"{seg.label} · {seg.count / self.total:.0%}" if self.total > 0 else seg.label
            number_color = _PSYCH_ARC_COLORS.get(seg.tone, _PSYCH_ARC_COLORS["muted"])[0] if seg.alert else COLOR_WB_NEUTRAL_DARK
        else:
            display_number = int(round(self.alert_total * self._sweep)) if self._sweep < 0.999 else self.alert_total
            secondary = "异常关注（人）" if self.alert_total > 0 else "暂无异常关注"
            number_color = COLOR_DANGER_TEXT if self.alert_total > 0 else COLOR_WB_NEUTRAL_DARK

        value_text = f"{display_number:,}"
        font = self.font()
        font.setPixelSize(23 if len(value_text) < 6 else 18)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(number_color))
        painter.drawText(QRectF(18.0, 48.0, w - 36.0, 32.0), Qt.AlignmentFlag.AlignCenter, value_text)

        font.setPixelSize(11)
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QColor(COLOR_WB_NEUTRAL_MUTED))
        elided = QFontMetrics(font).elidedText(secondary, Qt.TextElideMode.ElideRight, int(w - 44))
        painter.drawText(QRectF(22.0, 81.0, w - 44.0, 20.0), Qt.AlignmentFlag.AlignCenter, elided)
        painter.end()


class _PsychLegendItem(QFrame):
    """心灵预警图例行：悬停高亮对应弧段，异常关注行支持点击弹出学生名单。"""

    clicked = Signal(int)

    def __init__(self, ring: _PsychRing, index: int, seg: PsychRingSegment) -> None:
        super().__init__()
        self._ring = ring
        self._index = index
        self._seg = seg
        self._hovered = False
        self._dot_color = _PSYCH_ARC_COLORS.get(seg.tone, _PSYCH_ARC_COLORS["muted"])[0]
        self._clickable = bool(seg.alert and seg.count > 0)
        self.setObjectName("WorkbenchLegend")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFixedHeight(26)
        if self._clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        ratio = (seg.count / ring.total) if ring.total > 0 else 0.0
        tip = f"{seg.label}　{seg.count:,} 人（{ratio:.1%}）"
        if self._clickable:
            tip += "\n点击查看异常学生名单"
        self.setToolTip(tip)

        row = QHBoxLayout(self)
        row.setContentsMargins(8, 2, 8, 2)
        row.setSpacing(8)
        row.addWidget(_LegendDot(self._dot_color, self))

        title = label(seg.label, "WorkbenchLegendLabel")
        row.addWidget(title, 1)

        suffix = " ›" if self._clickable else ""
        value = label(f"{seg.count:,} 人{suffix}", "WorkbenchLegendLabel")
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(value)

        pct = label(f"{ratio:.0%}", "WorkbenchCaption")
        pct.setFixedWidth(34)
        pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(pct)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self._ring.highlight(self._index)
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self._ring.highlight(-1)
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self._clickable and event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._index)
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        if not self._hovered:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 6.0, 6.0)
        painter.fillPath(path, QColor(COLOR_WB_NEUTRAL_HOVER))
        accent = QColor(self._dot_color)
        accent.setAlpha(155)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        painter.drawRoundedRect(QRectF(1.5, 5.0, 2.5, max(4.0, rect.height() - 9.0)), 1.2, 1.2)
        painter.end()


class PsychRingChart(QWidget):
    """心灵预警分布进度环：支持异常扇区悬停/点击弹出名单，点击学生按 sid 跳转。"""

    student_selected = Signal(str)

    def __init__(self, segments: tuple[PsychRingSegment, ...], *, auto_sweep: bool = True) -> None:
        super().__init__()
        self._segments = list(segments)
        self.ring = _PsychRing(segments, auto_sweep=auto_sweep)
        self._popup: PsychAlertPopup | None = None
        self._pending_hover_index = -1
        self._pending_hover_pos = QPoint()

        self._hover_open_timer = QTimer(self, singleShot=True, interval=140)
        self._hover_open_timer.timeout.connect(self._open_pending_hover)
        self._hover_close_timer = QTimer(self, singleShot=True, interval=220)
        self._hover_close_timer.timeout.connect(self._close_if_left)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 2, 0, 2)
        outer.setSpacing(14)
        outer.addWidget(self.ring, 0, Qt.AlignmentFlag.AlignVCenter)

        legend = QVBoxLayout()
        legend.setContentsMargins(0, 0, 0, 0)
        legend.setSpacing(4)
        legend.addStretch(1)
        self._legend_items: list[_PsychLegendItem] = []
        for index, seg in enumerate(self._segments):
            item = _PsychLegendItem(self.ring, index, seg)
            item.clicked.connect(self._on_legend_clicked)
            self._legend_items.append(item)
            legend.addWidget(item)
        legend.addStretch(1)
        outer.addLayout(legend, 1)

        self.ring.segment_hovered.connect(self._on_segment_hovered)
        self.ring.segment_clicked.connect(self._on_segment_clicked)

    @property
    def segments(self) -> list[PsychRingSegment]:
        return list(self._segments)

    @property
    def popup(self) -> PsychAlertPopup | None:
        return self._popup

    @property
    def is_sweeping(self) -> bool:
        return self.ring.is_sweeping

    def set_allow_offscreen(self, allow: bool) -> None:
        self.ring.allow_offscreen = allow

    def replay_sweep(self, *, force: bool = False) -> None:
        self.ring.start_sweep(force=force)

    def stop_animation(self) -> None:
        self._hover_open_timer.stop()
        self._hover_close_timer.stop()
        self.ring.stop_sweep(snap_to_end=True)

    def _ensure_popup(self) -> PsychAlertPopup:
        if self._popup is None or not isValid(self._popup):
            self._popup = PsychAlertPopup(self)
            self._popup.student_selected.connect(self.student_selected.emit)
            self._popup.mouse_left.connect(self._hover_close_timer.start)
        return self._popup

    def open_segment_popup(self, index: int, anchor_global: QPoint | None = None) -> bool:
        """为指定异常扇区弹出学生名单；非异常或人数为 0 时返回 False。"""
        if not (0 <= index < len(self._segments)):
            return False
        seg = self._segments[index]
        if not seg.alert or seg.count <= 0 or not seg.students:
            return False
        self._hover_close_timer.stop()
        popup = self._ensure_popup()
        popup.set_segment(index, seg)
        pos = anchor_global if (anchor_global is not None and not anchor_global.isNull()) else self.ring.segment_anchor(index)
        screen = QApplication.screenAt(pos) or QApplication.primaryScreen()
        x = pos.x() + 12
        y = pos.y() + 12
        if screen is not None:
            avail = screen.availableGeometry()
            x = max(avail.left() + 8, min(x, avail.right() - popup.width() - 8))
            y = max(avail.top() + 8, min(y, avail.bottom() - popup.height() - 8))
        popup.move(x, y)
        popup.show()
        popup.raise_()
        return True

    def close_popup(self) -> None:
        self._hover_open_timer.stop()
        self._hover_close_timer.stop()
        if self._popup is not None and isValid(self._popup):
            self._popup.hide()

    def clear_data(self) -> None:
        """锁库、退出或换号时立即清空内存中的敏感名单与浮层。"""
        self.stop_animation()
        self._segments.clear()
        self.ring.segments_data.clear()
        self.ring.arcs.clear()
        self.ring.total = 0
        self.ring.alert_total = 0
        if self._popup is not None and isValid(self._popup):
            self._popup.clear_students()
            self._popup.deleteLater()
            self._popup = None

    def _on_segment_hovered(self, index: int, global_pos: QPoint) -> None:
        if 0 <= index < len(self._segments) and self._segments[index].alert and self._segments[index].count > 0:
            self._hover_close_timer.stop()
            if self._popup is not None and self._popup.isVisible() and self._popup.segment_index == index:
                return
            self._pending_hover_index = index
            self._pending_hover_pos = global_pos
            self._hover_open_timer.start()
        else:
            self._hover_open_timer.stop()
            self._pending_hover_index = -1
            if self._popup is not None and self._popup.isVisible():
                self._hover_close_timer.start()

    def _open_pending_hover(self) -> None:
        if self._pending_hover_index >= 0 and self.isVisible():
            self.open_segment_popup(self._pending_hover_index, self._pending_hover_pos)

    def _on_segment_clicked(self, index: int, global_pos: QPoint) -> None:
        self._hover_open_timer.stop()
        if self._popup is not None and self._popup.isVisible() and self._popup.segment_index == index:
            self._popup.dismiss()
            return
        self.open_segment_popup(index, global_pos)

    def _on_legend_clicked(self, index: int) -> None:
        self._hover_open_timer.stop()
        if 0 <= index < len(self._legend_items):
            item = self._legend_items[index]
            anchor = item.mapToGlobal(QPoint(item.width() // 2, item.height()))
            self.open_segment_popup(index, anchor)

    def _close_if_left(self) -> None:
        if self._popup is None or not isValid(self._popup) or not self._popup.isVisible():
            return
        if self._popup.pointer_inside or self._popup.geometry().contains(QCursor.pos()):
            return
        if self.ring.active >= 0 and 0 <= self.ring.active < len(self._segments) and self._segments[self.ring.active].alert:
            return
        self._popup.dismiss()

    def hideEvent(self, event) -> None:  # noqa: N802
        self.close_popup()
        super().hideEvent(event)
