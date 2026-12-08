"""五阶段党员发展交互时间轴组件（纯 QPainter 自绘）。

本模块**零数据访问、零网络**：阶段定义唯一真源来自
:data:`core.party.PARTY_STAGES`，颜色与尺寸下限全部读取 :mod:`ui.tokens`。

★ 硬约束：
  — 全程纯 ``QPainter`` 自绘，**严禁 ``QGraphicsOpacityEffect`` / ``QGraphicsDropShadowEffect``**；
  — 呼吸微光订阅共享低频时钟（``ui.materials.breathing_clock``），隐藏 / 失焦 /
    ``offscreen`` 时自动停转，import 期零副作用；
  — 每个阶段节点热区严格 ``>= 44×56px``，悬停 / 点击仅刷新绘制，零几何抖动。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Mapping

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from core.party import PARTY_STAGES
from ui.materials import (
    DEFAULT_STATIC_PHASE,
    breathing_clock,
    is_ambient_enabled,
    is_breathing_enabled,
)
from ui.tokens import (
    COLOR_LINE_DARK,
    COLOR_PARTY_BADGE_BG,
    COLOR_PARTY_BADGE_TEXT,
    COLOR_PARTY_CARD_GOLD_BORDER,
    COLOR_PARTY_CARD_GOLD_LIGHT,
    COLOR_PARTY_CARD_GOLD_RICH,
    COLOR_PARTY_TIMELINE_BADGE_BG,
    COLOR_PARTY_TIMELINE_BADGE_BORDER,
    COLOR_PARTY_TIMELINE_BADGE_TEXT,
    COLOR_PARTY_TIMELINE_BORDER,
    COLOR_PARTY_TIMELINE_MUTED,
    COLOR_PARTY_TIMELINE_NODE_ACTIVE_BG,
    COLOR_PARTY_TIMELINE_NODE_BG,
    COLOR_PARTY_TIMELINE_NODE_HOVER,
    COLOR_PARTY_TIMELINE_NODE_RING,
    COLOR_PARTY_TIMELINE_SURFACE,
    COLOR_PARTY_TIMELINE_TEXT,
    COLOR_PARTY_TIMELINE_TRACK,
    COLOR_PARTY_TIMELINE_TRACK_ACTIVE,
    COLOR_SURFACE_ALT,
    PARTY_TIMELINE_NODE_MIN_H,
    PARTY_TIMELINE_NODE_MIN_W,
)

__all__ = [
    "PARTY_TIMELINE_MIN_NODE_HEIGHT",
    "PARTY_TIMELINE_MIN_NODE_WIDTH",
    "PartyStageTimeline",
    "PartyTimelineNode",
]

PARTY_TIMELINE_MIN_NODE_WIDTH: int = PARTY_TIMELINE_NODE_MIN_W
PARTY_TIMELINE_MIN_NODE_HEIGHT: int = PARTY_TIMELINE_NODE_MIN_H


@dataclass(frozen=True)
class PartyTimelineNode:
    """时间轴上单个阶段节点的快照信息（逻辑坐标）。"""

    stage: str
    index: int
    rect: QRectF
    count: int
    selected: bool
    hovered: bool


def _star_polygon(center: QPointF, outer_r: float, inner_r: float) -> QPolygonF:
    points: list[QPointF] = []
    for idx in range(10):
        angle = -math.pi / 2.0 + idx * math.pi / 5.0
        radius = outer_r if idx % 2 == 0 else inner_r
        points.append(
            QPointF(
                center.x() + math.cos(angle) * radius,
                center.y() + math.sin(angle) * radius,
            )
        )
    return QPolygonF(points)


def _layout_node_rects(bounds: QRectF, count: int = len(PARTY_STAGES)) -> list[QRectF]:
    """根据控件逻辑矩形均匀切分不重叠的阶段节点热区（均 ``>= 44×56px``）。"""
    if count <= 0:
        return []
    width = max(float(bounds.width()), float(PARTY_TIMELINE_MIN_NODE_WIDTH * count + 4 * (count - 1) + 16))
    height = max(float(bounds.height()), float(PARTY_TIMELINE_MIN_NODE_HEIGHT + 16))

    pad_x = 12.0 if width >= 340.0 else 8.0
    pad_y = max(6.0, min(10.0, (height - float(PARTY_TIMELINE_MIN_NODE_HEIGHT)) / 2.0))
    gap = max(4.0, min(10.0, (width - pad_x * 2.0) * 0.014))

    avail_w = max(float(PARTY_TIMELINE_MIN_NODE_WIDTH * count), width - pad_x * 2.0 - gap * (count - 1))
    node_w = max(float(PARTY_TIMELINE_MIN_NODE_WIDTH), avail_w / float(count))
    node_h = max(float(PARTY_TIMELINE_MIN_NODE_HEIGHT), height - pad_y * 2.0)

    total_used_w = node_w * count + gap * (count - 1)
    start_x = bounds.left() + max(0.0, (width - total_used_w) / 2.0)
    top_y = bounds.top() + max(0.0, (height - node_h) / 2.0)

    return [
        QRectF(start_x + idx * (node_w + gap), top_y, node_w, node_h)
        for idx in range(count)
    ]


class PartyStageTimeline(QWidget):
    """纯 QPainter 五阶段交互时间轴组件。

    - 阶段序列固定取自 :data:`core.party.PARTY_STAGES`；
    - 支持每阶段人数徽标、悬停反馈、选中高亮与键盘方向键导航；
    - 节点热区严格 ``>= 44×56px``，点击发射 :attr:`stage_selected` 信号。
    """

    stage_selected = Signal(str)
    stage_hovered = Signal(str)

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        allow_toggle_off: bool = False,
    ) -> None:
        super().__init__(parent)
        self._allow_toggle_off = bool(allow_toggle_off)
        self._counts: dict[str, int] = dict.fromkeys(PARTY_STAGES, 0)
        self._selected_stage: str = ""
        self._hovered_stage: str = ""
        self._pressed_stage: str = ""
        self._phase: float = DEFAULT_STATIC_PHASE
        self._clock_bound = False

        self.setObjectName("PartyStageTimeline")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        min_w = len(PARTY_STAGES) * PARTY_TIMELINE_MIN_NODE_WIDTH + (len(PARTY_STAGES) - 1) * 4 + 24
        min_h = PARTY_TIMELINE_MIN_NODE_HEIGHT + 16
        self.setMinimumSize(min_w, min_h)
        self.resize(720, 96)
        self._sync_accessible()

    # ------------------------------------------------------------- 公开 API
    @property
    def stages(self) -> tuple[str, ...]:
        return PARTY_STAGES

    @property
    def selected_stage(self) -> str:
        return self._selected_stage

    @property
    def hovered_stage(self) -> str:
        return self._hovered_stage

    @property
    def allow_toggle_off(self) -> bool:
        return self._allow_toggle_off

    def set_allow_toggle_off(self, enabled: bool) -> None:
        self._allow_toggle_off = bool(enabled)

    @property
    def counts(self) -> dict[str, int]:
        return dict(self._counts)

    def set_counts(self, counts: Mapping[str, int] | None) -> None:
        updated = dict.fromkeys(PARTY_STAGES, 0)
        if counts is not None:
            for stage in PARTY_STAGES:
                try:
                    updated[stage] = max(0, int(counts.get(stage, 0)))
                except (TypeError, ValueError):
                    updated[stage] = 0
        if updated != self._counts:
            self._counts = updated
            self._sync_accessible()
            self._sync_tooltip()
            self.update()

    def set_selected_stage(self, stage: str | None) -> None:
        clean = str(stage or "").strip()
        if clean and clean not in PARTY_STAGES:
            expected = "、".join(PARTY_STAGES)
            raise ValueError(f"阶段须为空或以下之一：{expected}。")
        if clean == self._selected_stage:
            return
        self._selected_stage = clean
        self._sync_accessible()
        self.update()

    def clear_selection(self) -> None:
        self.set_selected_stage("")

    def node_rects(self) -> dict[str, QRectF]:
        rects = _layout_node_rects(QRectF(self.rect()), len(PARTY_STAGES))
        return dict(zip(PARTY_STAGES, rects))

    def node_rect(self, stage: str) -> QRectF:
        rects = self.node_rects()
        if stage not in rects:
            raise KeyError(stage)
        return QRectF(rects[stage])

    def nodes(self) -> tuple[PartyTimelineNode, ...]:
        rects = _layout_node_rects(QRectF(self.rect()), len(PARTY_STAGES))
        return tuple(
            PartyTimelineNode(
                stage=stage,
                index=idx,
                rect=rect,
                count=self._counts.get(stage, 0),
                selected=(stage == self._selected_stage),
                hovered=(stage == self._hovered_stage),
            )
            for idx, (stage, rect) in enumerate(zip(PARTY_STAGES, rects))
        )

    def stage_at(self, pos: QPoint | QPointF) -> str | None:
        pt = QPointF(pos)
        for stage, rect in self.node_rects().items():
            if rect.contains(pt):
                return stage
        return None

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(720, 96)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(self.minimumWidth(), self.minimumHeight())

    # ------------------------------------------------------------- 时钟与可访问性
    def _sync_accessible(self) -> None:
        summary = "，".join(f"{stage} {self._counts.get(stage, 0)} 人" for stage in PARTY_STAGES)
        current = f"当前选中 {self._selected_stage}" if self._selected_stage else "未选中阶段"
        self.setAccessibleName(f"党员发展五阶段时间轴，{current}")
        self.setAccessibleDescription(summary)

    def _sync_tooltip(self) -> None:
        if self._hovered_stage:
            count = self._counts.get(self._hovered_stage, 0)
            self.setToolTip(f"{self._hovered_stage}：{count} 人（点击筛选对应阶段）")
        else:
            self.setToolTip("")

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
        if self._selected_stage:
            self.update()

    # ------------------------------------------------------------- 事件处理
    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        self._ensure_clock()
        clock = breathing_clock(create=False)
        if clock is not None:
            clock.reconcile()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._hovered_stage = ""
        self._pressed_stage = ""
        self.setToolTip("")
        super().hideEvent(event)
        clock = breathing_clock(create=False)
        if clock is not None:
            clock.reconcile()

    def _update_hover(self, pos: QPoint | QPointF) -> None:
        hit = self.stage_at(pos) or ""
        if hit != self._hovered_stage:
            self._hovered_stage = hit
            self.setCursor(
                Qt.CursorShape.PointingHandCursor if hit else Qt.CursorShape.ArrowCursor
            )
            self._sync_tooltip()
            self.stage_hovered.emit(hit)
            self.update()

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._update_hover(event.position())
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._hovered_stage or self._pressed_stage:
            self._hovered_stage = ""
            self._pressed_stage = ""
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self._sync_tooltip()
            self.stage_hovered.emit("")
            self.update()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._update_hover(event.position())
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton:
            hit = self.stage_at(event.position())
            if hit:
                self._pressed_stage = hit
                self.update()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton and self._pressed_stage:
            pressed = self._pressed_stage
            self._pressed_stage = ""
            hit = self.stage_at(event.position())
            self.update()
            if hit == pressed:
                self._select_stage_by_user(pressed)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt API
        key = event.key()
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            step = -1 if key == Qt.Key.Key_Left else 1
            if self._selected_stage in PARTY_STAGES:
                idx = (PARTY_STAGES.index(self._selected_stage) + step) % len(PARTY_STAGES)
            else:
                idx = 0 if step > 0 else len(PARTY_STAGES) - 1
            target = PARTY_STAGES[idx]
            self.set_selected_stage(target)
            self.stage_selected.emit(target)
            event.accept()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            target = self._hovered_stage or self._selected_stage or PARTY_STAGES[0]
            self._select_stage_by_user(target)
            event.accept()
            return
        super().keyPressEvent(event)

    def _select_stage_by_user(self, stage: str) -> None:
        if self._allow_toggle_off and stage == self._selected_stage:
            self.set_selected_stage("")
            self.stage_selected.emit("")
            return
        self.set_selected_stage(stage)
        self.stage_selected.emit(stage)

    # ------------------------------------------------------------- 纯 QPainter 自绘
    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        w, h = float(self.width()), float(self.height())
        if w <= 8.0 or h <= 8.0:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        outer = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
        panel_path = QPainterPath()
        panel_path.addRoundedRect(outer, 12.0, 12.0)
        painter.fillPath(panel_path, QColor(COLOR_PARTY_TIMELINE_SURFACE))
        painter.setPen(QPen(QColor(COLOR_PARTY_TIMELINE_BORDER), 1.0))
        painter.drawPath(panel_path)

        nodes = self.nodes()
        if not nodes:
            painter.end()
            return

        selected_idx = (
            PARTY_STAGES.index(self._selected_stage)
            if self._selected_stage in PARTY_STAGES
            else -1
        )
        phase = self._phase if is_breathing_enabled() else DEFAULT_STATIC_PHASE
        ambient = is_ambient_enabled()

        # 1. 绘制节点热区背景底衬（悬停 / 选中）
        for node in nodes:
            r = node.rect
            is_pressed = node.stage == self._pressed_stage
            if node.selected:
                fill_grad = QLinearGradient(r.topLeft(), r.bottomRight())
                c_top = QColor(COLOR_PARTY_TIMELINE_BADGE_BG)
                c_bot = QColor(COLOR_PARTY_TIMELINE_NODE_HOVER)
                if is_pressed:
                    c_top = c_top.darker(104)
                fill_grad.setColorAt(0.0, c_top)
                fill_grad.setColorAt(1.0, c_bot)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(fill_grad)
                painter.drawRoundedRect(r, 10.0, 10.0)

                border_grad = QLinearGradient(r.topLeft(), r.bottomRight())
                border_grad.setColorAt(0.0, QColor(COLOR_PARTY_TIMELINE_TRACK_ACTIVE))
                border_grad.setColorAt(1.0, QColor(COLOR_PARTY_CARD_GOLD_RICH))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(border_grad, 1.3))
                painter.drawRoundedRect(r.adjusted(0.6, 0.6, -0.6, -0.6), 9.4, 9.4)
            elif node.hovered or is_pressed:
                bg_col = QColor(COLOR_PARTY_TIMELINE_NODE_HOVER)
                if is_pressed:
                    bg_col = bg_col.darker(104)
                painter.setBrush(bg_col)
                painter.setPen(QPen(QColor(COLOR_PARTY_TIMELINE_BADGE_BORDER), 1.0))
                painter.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 9.5, 9.5)

        # 2. 五阶段横贯轨道线
        node_h = nodes[0].rect.height()
        compact = node_h < 64.0
        track_y = nodes[0].rect.top() + (min(22.0, node_h * 0.34) if compact else min(26.0, node_h * 0.35))
        first_cx = nodes[0].rect.center().x()
        last_cx = nodes[-1].rect.center().x()

        track_pen = QPen(QColor(COLOR_PARTY_TIMELINE_TRACK), 3.0)
        track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(track_pen)
        painter.drawLine(QPointF(first_cx, track_y), QPointF(last_cx, track_y))

        if selected_idx > 0:
            active_end_x = nodes[selected_idx].rect.center().x()
            active_grad = QLinearGradient(QPointF(first_cx, track_y), QPointF(active_end_x, track_y))
            active_grad.setColorAt(0.0, QColor(COLOR_PARTY_TIMELINE_TRACK_ACTIVE))
            active_grad.setColorAt(1.0, QColor(COLOR_PARTY_CARD_GOLD_RICH))
            active_pen = QPen(active_grad, 3.5)
            active_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(active_pen)
            painter.drawLine(QPointF(first_cx, track_y), QPointF(active_end_x, track_y))

        # 3. 逐节点绘制圆徽、人数胶囊与阶段文本
        base_font = QFont(self.font())
        count_font = QFont(base_font)
        count_font.setPixelSize(11)
        count_font.setBold(True)
        count_metrics = QFontMetrics(count_font)

        step_font = QFont(base_font)
        step_font.setPixelSize(11)
        step_font.setBold(True)

        label_font_normal = QFont(base_font)
        label_font_normal.setPixelSize(12)
        label_font_normal.setBold(False)

        label_font_active = QFont(base_font)
        label_font_active.setPixelSize(12)
        label_font_active.setBold(True)

        for node in nodes:
            r = node.rect
            cx = r.center().x()
            circle_center = QPointF(cx, track_y)
            passed = selected_idx >= 0 and node.index < selected_idx
            has_members = node.count > 0

            painter.save()
            painter.setClipRect(r)

            # 3a. 选中节点外圈金色呼吸微光
            if node.selected and ambient:
                glow_r = 21.0 + 2.5 * phase
                glow = QRadialGradient(circle_center, glow_r)
                g0 = QColor(COLOR_PARTY_CARD_GOLD_RICH)
                g0.setAlpha(int(62 + 48 * phase))
                g1 = QColor(COLOR_PARTY_CARD_GOLD_RICH)
                g1.setAlpha(0)
                glow.setColorAt(0.0, g0)
                glow.setColorAt(1.0, g1)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(glow)
                painter.drawEllipse(circle_center, glow_r, glow_r)

            # 3b. 节点中心圆形徽章
            dot_r = (10.5 if compact else 12.0) if node.selected else (9.5 if compact else 11.0)
            if node.selected:
                dot_bg = QLinearGradient(
                    QPointF(cx, track_y - dot_r),
                    QPointF(cx, track_y + dot_r),
                )
                dot_bg.setColorAt(0.0, QColor(COLOR_PARTY_TIMELINE_TRACK_ACTIVE))
                dot_bg.setColorAt(1.0, QColor(COLOR_PARTY_TIMELINE_NODE_ACTIVE_BG))
                painter.setBrush(dot_bg)
                painter.setPen(QPen(QColor(COLOR_PARTY_CARD_GOLD_BORDER), 1.5))
                painter.drawEllipse(circle_center, dot_r, dot_r)

                # 圆心纯矢量金色五角星（零 emoji）
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(COLOR_PARTY_CARD_GOLD_LIGHT))
                painter.drawPolygon(_star_polygon(circle_center, 6.2, 2.6))
            else:
                painter.setBrush(QColor(COLOR_PARTY_TIMELINE_NODE_BG))
                if passed:
                    ring_color = QColor(COLOR_PARTY_TIMELINE_TRACK_ACTIVE)
                elif has_members:
                    ring_color = QColor(COLOR_PARTY_TIMELINE_NODE_RING)
                elif node.hovered:
                    ring_color = QColor(COLOR_PARTY_TIMELINE_TRACK_ACTIVE)
                else:
                    ring_color = QColor(COLOR_LINE_DARK)
                painter.setPen(QPen(ring_color, 1.8))
                painter.drawEllipse(circle_center, dot_r, dot_r)

                painter.setFont(step_font)
                painter.setPen(
                    QColor(
                        COLOR_PARTY_TIMELINE_BADGE_TEXT
                        if (passed or has_members or node.hovered)
                        else COLOR_PARTY_TIMELINE_MUTED
                    )
                )
                dot_rect = QRectF(cx - dot_r, track_y - dot_r, dot_r * 2.0, dot_r * 2.0)
                painter.drawText(dot_rect, int(Qt.AlignmentFlag.AlignCenter), str(node.index + 1))

            # 3c. 右上角人数徽标药丸（严格限制在 r 内部，不越界不重叠）
            count_text = str(node.count)
            pill_w = min(r.width() - 4.0, max(20.0, float(count_metrics.horizontalAdvance(count_text) + 10)))
            pill_h = 16.0
            pill_left = max(r.left() + 2.0, min(r.right() - 3.0 - pill_w, cx + 9.0))
            pill_top = max(r.top() + 2.0, track_y - (18.0 if compact else 20.0))
            pill_rect = QRectF(pill_left, pill_top, pill_w, pill_h)

            if node.selected:
                painter.setBrush(QColor(COLOR_PARTY_BADGE_BG))
                painter.setPen(QPen(QColor(COLOR_PARTY_CARD_GOLD_BORDER), 1.0))
                pill_text_color = QColor(COLOR_PARTY_BADGE_TEXT)
            elif has_members:
                painter.setBrush(QColor(COLOR_PARTY_TIMELINE_BADGE_BG))
                painter.setPen(QPen(QColor(COLOR_PARTY_TIMELINE_BADGE_BORDER), 1.0))
                pill_text_color = QColor(COLOR_PARTY_TIMELINE_BADGE_TEXT)
            else:
                painter.setBrush(QColor(COLOR_SURFACE_ALT))
                painter.setPen(QPen(QColor(COLOR_PARTY_TIMELINE_TRACK), 1.0))
                pill_text_color = QColor(COLOR_PARTY_TIMELINE_MUTED)

            painter.drawRoundedRect(pill_rect, pill_h / 2.0, pill_h / 2.0)
            painter.setFont(count_font)
            painter.setPen(pill_text_color)
            painter.drawText(pill_rect, int(Qt.AlignmentFlag.AlignCenter), count_text)

            # 3d. 下方阶段名称
            text_top = track_y + dot_r + (3.0 if compact else 5.0)
            text_rect = QRectF(
                r.left() + 3.0,
                text_top,
                max(0.0, r.width() - 6.0),
                max(18.0, r.bottom() - 2.0 - text_top),
            )
            use_font = label_font_active if (node.selected or node.hovered) else label_font_normal
            painter.setFont(use_font)
            text_metrics = QFontMetrics(use_font)
            shown_label = text_metrics.elidedText(
                node.stage,
                Qt.TextElideMode.ElideRight,
                max(8, int(text_rect.width())),
            )
            if node.selected:
                label_color = QColor(COLOR_PARTY_TIMELINE_BADGE_TEXT)
            elif node.hovered or has_members:
                label_color = QColor(COLOR_PARTY_TIMELINE_TEXT)
            else:
                label_color = QColor(COLOR_PARTY_TIMELINE_MUTED)
            painter.setPen(label_color)
            painter.drawText(text_rect, int(Qt.AlignmentFlag.AlignCenter), shown_label)

            painter.restore()

        painter.end()
