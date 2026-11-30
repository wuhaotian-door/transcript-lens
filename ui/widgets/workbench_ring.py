"""工作台分布进度环与图例（全令牌配色 + QPainter 进场扫描动效）。"""

from __future__ import annotations

from math import atan2, cos, degrees, hypot, radians, sin

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QVBoxLayout, QWidget

from ui.materials import (
    DEFAULT_STATIC_PHASE,
    breathing_clock,
    is_ambient_enabled,
    is_breathing_enabled,
)
from ui.tokens import (
    COLOR_WB_NEUTRAL_DARK,
    COLOR_WB_NEUTRAL_HOVER,
    COLOR_WB_NEUTRAL_MUTED,
    COLOR_WB_NEUTRAL_SURFACE,
    COLOR_WB_NEUTRAL_TRACK,
    COLOR_WB_PRIMARY_SOFT,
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
