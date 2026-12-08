"""党员发展阶段标识：红底金字徽章 + 淡淡的金色呼吸光。

本模块**零数据访问、零网络**：阶段名由调用方传入（唯一真源是
:mod:`core.party` 的 ``PARTY_STAGES``），这里只负责画。

★ 呼吸动效必须走共享低频时钟（``ui.materials.breathing_clock``）：
  — 页面隐藏 / 应用失焦 / 离屏平台时时钟自动停转（AGENTS §4 / 黑板 §5.4）；
  — **绝不挂 ``QGraphicsOpacityEffect``**（AGENTS §4b / §17：会缓存源 pixmap，
    导致整页空白与切页抖动）。
"""

from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, Signal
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

from ui.materials import (
    DEFAULT_STATIC_PHASE,
    breathing_clock,
    is_ambient_enabled,
    is_breathing_enabled,
)
from ui.tokens import (
    COLOR_PARTY_BADGE_BG,
    COLOR_PARTY_BADGE_GLOW,
    COLOR_PARTY_BADGE_TEXT,
    COLOR_PARTY_CARD_CTA_BG,
    COLOR_PARTY_CARD_GOLD,
    COLOR_PARTY_CARD_GOLD_BORDER,
    COLOR_PARTY_CARD_GOLD_LIGHT,
    COLOR_PARTY_CARD_GOLD_RICH,
    COLOR_PARTY_CARD_RED_BRIGHT,
    COLOR_PARTY_CARD_RED_DARK,
    COLOR_PARTY_CARD_RED_MID,
    COLOR_PARTY_CARD_SHADOW,
    PARTY_EMPTY_CARD_SIZE,
)

__all__ = [
    "PARTY_BADGE_HEIGHT",
    "PARTY_BADGE_MARGIN",
    "PartyEmptyHeroCard",
    "PartyGlowTicker",
    "PartyStageBadge",
    "badge_width",
    "paint_party_badge",
    "paint_party_empty_card",
]

#: 徽章本体高度（不含呼吸光晕留白）
PARTY_BADGE_HEIGHT = 18
#: 徽章左右内边距
PARTY_BADGE_PADDING_X = 7
#: 独立控件四周为呼吸光晕预留的空白
PARTY_BADGE_MARGIN = 5


def badge_width(stage: str, font: QFont) -> int:
    """按字体算出徽章本体宽度（含左右内边距）。"""
    if not stage:
        return 0
    advance = QFontMetrics(font).horizontalAdvance(stage)
    return max(PARTY_BADGE_HEIGHT, advance + PARTY_BADGE_PADDING_X * 2)


def paint_party_badge(
    painter: QPainter,
    rect: QRectF,
    stage: str,
    *,
    phase: float = DEFAULT_STATIC_PHASE,
    font: QFont | None = None,
) -> None:
    """在 ``rect`` 里画一个党员发展阶段徽章（红底金字 + 金色呼吸光）。

    Args:
        painter: 调用方负责 save / restore 之外的重绘状态；本函数自己 save。
        rect: 徽章本体区域（不含外圈光晕）。
        stage: 阶段名（如「中共党员」）。
        phase: 共享时钟的呼吸相位 ``[0, 1]``。
        font: 徽章字体；缺省用 painter 当前字体。
    """
    if not stage or rect.width() <= 0 or rect.height() <= 0:
        return

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    badge_font = QFont(font if font is not None else painter.font())
    badge_font.setBold(True)
    painter.setFont(badge_font)

    center = QRectF(rect).center()
    radius = max(rect.width(), rect.height()) * 0.62

    # 淡淡的金色呼吸光（纯径向渐变，不改几何）
    if is_breathing_enabled() and phase > 0:
        glow = QRadialGradient(center, radius)
        inner = QColor(COLOR_PARTY_BADGE_GLOW)
        inner.setAlpha(int(26 + 46 * max(0.0, min(1.0, phase))))
        outer = QColor(COLOR_PARTY_BADGE_GLOW)
        outer.setAlpha(0)
        glow.setColorAt(0.0, inner)
        glow.setColorAt(1.0, outer)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(center, radius, radius)

    # 红底
    painter.setPen(QPen(QColor(COLOR_PARTY_BADGE_GLOW), 1.0))
    painter.setBrush(QColor(COLOR_PARTY_BADGE_BG))
    painter.drawRoundedRect(QRectF(rect), rect.height() / 2.0, rect.height() / 2.0)

    # 金字
    painter.setPen(QColor(COLOR_PARTY_BADGE_TEXT))
    painter.drawText(
        QRectF(rect),
        int(Qt.AlignmentFlag.AlignCenter),
        stage,
    )
    painter.restore()


class PartyStageBadge(QWidget):
    """独立党员阶段徽章控件（用于详情抬头等非 delegate 场景）。

    尺寸 = 徽章本体 + 四周 ``PARTY_BADGE_MARGIN`` 的光晕留白；隐藏时布局不占位。
    """

    def __init__(self, stage: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._stage = ""
        self._phase: float = DEFAULT_STATIC_PHASE
        self._clock_bound = False
        self.setObjectName("PartyStageBadge")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._sync_size()
        self.set_stage(stage)

    @property
    def stage(self) -> str:
        return self._stage

    def set_stage(self, stage: str) -> None:
        clean = stage if stage else ""
        if clean == self._stage:
            return
        self._stage = clean
        self._sync_size()
        self.update()

    def _badge_font(self) -> QFont:
        font = QFont(self.font())
        base = font.pointSizeF()
        if base <= 0:
            base = 10.0
        font.setPointSizeF(max(8.0, base - 0.5))
        font.setBold(True)
        return font

    def _sync_size(self) -> None:
        width = badge_width(self._stage, self._badge_font()) if self._stage else PARTY_BADGE_HEIGHT
        self.setFixedSize(
            width + PARTY_BADGE_MARGIN * 2,
            PARTY_BADGE_HEIGHT + PARTY_BADGE_MARGIN * 2,
        )

    def _ensure_clock(self) -> None:
        if self._clock_bound:
            return
        clock = breathing_clock(create=True)
        if clock is not None:
            self._phase = clock.phase
            clock.register(self, self._on_phase)
            self._clock_bound = True

    def _on_phase(self, phase: float) -> None:
        self._phase = phase
        self.update()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        self._ensure_clock()
        clock = breathing_clock(create=False)
        if clock is not None:
            clock.reconcile()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().hideEvent(event)
        clock = breathing_clock(create=False)
        if clock is not None:
            clock.reconcile()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.type() == QEvent.Type.FontChange:
            self._sync_size()
        super().changeEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        if not self._stage:
            return
        painter = QPainter(self)
        phase = self._phase if is_breathing_enabled() else DEFAULT_STATIC_PHASE
        rect = QRectF(self.rect()).adjusted(
            PARTY_BADGE_MARGIN,
            PARTY_BADGE_MARGIN,
            -PARTY_BADGE_MARGIN,
            -PARTY_BADGE_MARGIN,
        )
        paint_party_badge(painter, rect, self._stage, phase=phase, font=self._badge_font())


class PartyGlowTicker(QObject):
    """为 delegate 名单提供共享呼吸相位，并按相位刷新列表 viewport。

    ★ 订阅的是 ``viewport`` 这个 QWidget：页面隐藏时 viewport 也隐藏，
      :class:`ui.materials.BreathingClock` 会自动停表（黑板 §5.4）。
    """

    def __init__(self, viewport: QWidget, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._viewport = viewport
        self._phase: float = DEFAULT_STATIC_PHASE
        self._bound = False

    @property
    def phase(self) -> float:
        return self._phase if is_breathing_enabled() else DEFAULT_STATIC_PHASE

    @property
    def bound(self) -> bool:
        return self._bound

    def attach(self) -> None:
        if self._bound:
            return
        clock = breathing_clock(create=True)
        if clock is None:
            return
        self._phase = clock.phase
        clock.register(self._viewport, self._on_phase)
        self._bound = True

    def detach(self) -> None:
        if not self._bound:
            return
        clock = breathing_clock(create=False)
        if clock is not None:
            clock.unregister(self._viewport)
        self._bound = False

    def _on_phase(self, phase: float) -> None:
        self._phase = phase
        try:
            self._viewport.update()
        except RuntimeError:  # viewport 已销毁（页面关闭）
            self.detach()


def _star_polygon(center: QPointF, outer_r: float, inner_r: float) -> QPolygonF:
    """生成纯矢量正五角星顶点集合（零 emoji）。"""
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


def _empty_card_rect(bounds: QRectF) -> QRectF:
    """从控件外框扣除纯自绘悬浮阴影与外晕留白后的卡片本体矩形。"""
    return QRectF(bounds).adjusted(12.0, 10.0, -12.0, -14.0)


def paint_party_empty_card(
    painter: QPainter,
    bounds: QRectF,
    *,
    title: str = "暂无党支部",
    subtitle: str = "导入学校或学院组织架构，自动识别各级党支部\n分支部管理发展名册与五阶段进度",
    action_text: str = "批量导入党支部",
    phase: float = DEFAULT_STATIC_PHASE,
    hovered: bool = False,
    pressed: bool = False,
    hover_pos: QPointF | None = None,
    ambient: bool = True,
    font: QFont | None = None,
) -> QRectF:
    """纯 QPainter 绘制党建空态红底金字高光呼吸悬浮卡。

    全程使用多层 ``QRadialGradient``、``QLinearGradient`` 与多层透明投影，
    **零 QGraphicsOpacityEffect / 零 QGraphicsDropShadowEffect**。返回卡片本体矩形。
    """
    if bounds.width() <= 32 or bounds.height() <= 32:
        return QRectF()

    card_rect = _empty_card_rect(bounds)
    if card_rect.width() <= 8 or card_rect.height() <= 8:
        return QRectF()

    clamped = max(0.0, min(1.0, float(phase)))
    inv = 1.0 - clamped
    radius = 16.0

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

    # 1. 多层纯 QPainter 外层金色呼吸晕染（不占 graphicsEffect 槽位）
    if ambient:
        aura_center = QPointF(
            card_rect.center().x() + (clamped - 0.5) * 14.0,
            card_rect.top() + card_rect.height() * 0.42,
        )
        aura_radius = max(card_rect.width(), card_rect.height()) * (0.58 + 0.05 * clamped)
        aura = QRadialGradient(aura_center, aura_radius)
        c_core = QColor(COLOR_PARTY_CARD_GOLD_RICH)
        c_core.setAlpha(int((34 if hovered else 20) + 28 * clamped))
        c_mid = QColor(COLOR_PARTY_CARD_GOLD_BORDER)
        c_mid.setAlpha(int((14 if hovered else 8) + 14 * clamped))
        c_end = QColor(COLOR_PARTY_CARD_GOLD_BORDER)
        c_end.setAlpha(0)
        aura.setColorAt(0.0, c_core)
        aura.setColorAt(0.65, c_mid)
        aura.setColorAt(1.0, c_end)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(aura)
        painter.drawRoundedRect(card_rect.adjusted(-8.0, -6.0, 8.0, 10.0), radius + 6.0, radius + 6.0)

    # 2. 多层悬浮投影（纯自绘，向下柔和偏移）
    shadow_layers = (
        (0.0, 2.0, 0.0, 44 if hovered else 36),
        (0.0, 5.0, 2.0, 28 if hovered else 22),
        (0.0, 8.0, 4.0, 16 if hovered else 12),
    )
    painter.setPen(Qt.PenStyle.NoPen)
    for dx, dy, spread, alpha in shadow_layers:
        s_color = QColor(COLOR_PARTY_CARD_SHADOW)
        s_color.setAlpha(alpha)
        s_rect = card_rect.translated(dx, dy).adjusted(-spread, -spread * 0.4, spread, spread)
        painter.setBrush(s_color)
        painter.drawRoundedRect(s_rect, radius + spread * 0.5, radius + spread * 0.5)

    # 3. 红底主体渐变（裁切至卡片圆角）
    card_path = QPainterPath()
    card_path.addRoundedRect(card_rect, radius, radius)
    painter.save()
    painter.setClipPath(card_path)

    body_grad = QLinearGradient(card_rect.topLeft(), card_rect.bottomRight())
    top_col = QColor(COLOR_PARTY_CARD_RED_BRIGHT)
    mid_col = QColor(COLOR_PARTY_CARD_RED_MID)
    bot_col = QColor(COLOR_PARTY_CARD_RED_DARK)
    if pressed:
        top_col = top_col.darker(108)
        mid_col = mid_col.darker(106)
    elif hovered:
        top_col = top_col.lighter(106)
    body_grad.setColorAt(0.0, top_col)
    body_grad.setColorAt(0.52, mid_col)
    body_grad.setColorAt(1.0, bot_col)
    painter.fillPath(card_path, body_grad)

    # 4. 卡内多层金色 QRadialGradient 呼吸高光
    if ambient:
        # 主核：左上偏中朝曦金光斑
        g1_center = QPointF(
            card_rect.left() + card_rect.width() * (0.24 + 0.08 * clamped),
            card_rect.top() + card_rect.height() * (0.18 + 0.06 * inv),
        )
        g1_radius = max(card_rect.width(), card_rect.height()) * (0.56 + 0.07 * clamped)
        g1 = QRadialGradient(g1_center, g1_radius)
        g1_c0 = QColor(COLOR_PARTY_CARD_GOLD_LIGHT)
        g1_c0.setAlpha(int((48 if hovered else 32) + 34 * clamped))
        g1_c1 = QColor(COLOR_PARTY_CARD_GOLD_RICH)
        g1_c1.setAlpha(int((20 if hovered else 12) + 18 * clamped))
        g1_c2 = QColor(COLOR_PARTY_CARD_GOLD_RICH)
        g1_c2.setAlpha(0)
        g1.setColorAt(0.0, g1_c0)
        g1.setColorAt(0.45, g1_c1)
        g1.setColorAt(1.0, g1_c2)
        painter.fillRect(card_rect, g1)

        # 副核：右下反相位流金波纹
        g2_center = QPointF(
            card_rect.left() + card_rect.width() * (0.80 - 0.06 * clamped),
            card_rect.top() + card_rect.height() * (0.82 - 0.05 * inv),
        )
        g2_radius = max(card_rect.width(), card_rect.height()) * (0.50 + 0.06 * inv)
        g2 = QRadialGradient(g2_center, g2_radius)
        g2_c0 = QColor(COLOR_PARTY_CARD_GOLD)
        g2_c0.setAlpha(int((34 if hovered else 20) + 26 * inv))
        g2_c1 = QColor(COLOR_PARTY_CARD_GOLD_BORDER)
        g2_c1.setAlpha(0)
        g2.setColorAt(0.0, g2_c0)
        g2.setColorAt(1.0, g2_c1)
        painter.fillRect(card_rect, g2)

        # 悬停跟随金色局部高光
        if hovered and hover_pos is not None:
            g3 = QRadialGradient(hover_pos, card_rect.width() * 0.38)
            g3_c0 = QColor(COLOR_PARTY_CARD_GOLD_LIGHT)
            g3_c0.setAlpha(58 if not pressed else 36)
            g3_c1 = QColor(COLOR_PARTY_CARD_GOLD_LIGHT)
            g3_c1.setAlpha(0)
            g3.setColorAt(0.0, g3_c0)
            g3.setColorAt(1.0, g3_c1)
            painter.fillRect(card_rect, g3)

    # 顶部琉璃光泽斜带
    sheen = QLinearGradient(
        card_rect.topLeft(),
        QPointF(card_rect.left(), card_rect.top() + card_rect.height() * 0.42),
    )
    s_top = QColor(COLOR_PARTY_CARD_GOLD_LIGHT)
    s_top.setAlpha(28 if hovered else 18)
    s_end = QColor(COLOR_PARTY_CARD_GOLD_LIGHT)
    s_end.setAlpha(0)
    sheen.setColorAt(0.0, s_top)
    sheen.setColorAt(1.0, s_end)
    painter.fillRect(card_rect, sheen)

    painter.restore()

    # 5. 金丝渐变边框与内高光细线
    border_grad = QLinearGradient(card_rect.topLeft(), card_rect.bottomRight())
    b0 = QColor(COLOR_PARTY_CARD_GOLD_LIGHT)
    b0.setAlpha(int((215 if hovered else 175) + 40 * clamped))
    b1 = QColor(COLOR_PARTY_CARD_GOLD_BORDER)
    b1.setAlpha(int((185 if hovered else 145) + 35 * inv))
    b2 = QColor(COLOR_PARTY_CARD_GOLD_RICH)
    b2.setAlpha(int(155 + 45 * clamped))
    border_grad.setColorAt(0.0, b0)
    border_grad.setColorAt(0.5, b1)
    border_grad.setColorAt(1.0, b2)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(border_grad, 1.4))
    painter.drawRoundedRect(card_rect.adjusted(0.5, 0.5, -0.5, -0.5), radius - 0.5, radius - 0.5)

    # 6. 顶部纯矢量金色星徽（圆环 + 五角星，零 emoji）
    emblem_center = QPointF(card_rect.center().x(), card_rect.top() + 36.0)
    emblem_r = 17.0
    emblem_glow = QRadialGradient(emblem_center, emblem_r * 1.9)
    eg0 = QColor(COLOR_PARTY_CARD_GOLD_LIGHT)
    eg0.setAlpha(int(55 + 45 * clamped))
    eg1 = QColor(COLOR_PARTY_CARD_GOLD_LIGHT)
    eg1.setAlpha(0)
    emblem_glow.setColorAt(0.0, eg0)
    emblem_glow.setColorAt(1.0, eg1)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(emblem_glow)
    painter.drawEllipse(emblem_center, emblem_r * 1.9, emblem_r * 1.9)

    ring_grad = QLinearGradient(
        QPointF(emblem_center.x(), emblem_center.y() - emblem_r),
        QPointF(emblem_center.x(), emblem_center.y() + emblem_r),
    )
    ring_grad.setColorAt(0.0, QColor(COLOR_PARTY_CARD_GOLD_LIGHT))
    ring_grad.setColorAt(1.0, QColor(COLOR_PARTY_CARD_GOLD_RICH))
    painter.setBrush(QColor(COLOR_PARTY_CARD_CTA_BG))
    painter.setPen(QPen(ring_grad, 1.4))
    painter.drawEllipse(emblem_center, emblem_r, emblem_r)

    star_grad = QLinearGradient(
        QPointF(emblem_center.x(), emblem_center.y() - 9.0),
        QPointF(emblem_center.x(), emblem_center.y() + 9.0),
    )
    star_grad.setColorAt(0.0, QColor(COLOR_PARTY_CARD_GOLD_LIGHT))
    star_grad.setColorAt(1.0, QColor(COLOR_PARTY_CARD_GOLD_RICH))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(star_grad)
    painter.drawPolygon(_star_polygon(emblem_center, 9.5, 4.0))

    # 7. 红底金字标题与引导副标题
    base_font = QFont(font if font is not None else painter.font())
    title_font = QFont(base_font)
    title_font.setPixelSize(18)
    title_font.setBold(True)
    painter.setFont(title_font)
    painter.setPen(QColor(COLOR_PARTY_CARD_GOLD_LIGHT))
    title_rect = QRectF(
        card_rect.left() + 24.0,
        card_rect.top() + 62.0,
        card_rect.width() - 48.0,
        28.0,
    )
    painter.drawText(title_rect, int(Qt.AlignmentFlag.AlignCenter), title)

    sub_font = QFont(base_font)
    sub_font.setPixelSize(12)
    sub_font.setBold(False)
    painter.setFont(sub_font)
    sub_color = QColor(COLOR_PARTY_CARD_GOLD)
    sub_color.setAlpha(235)
    painter.setPen(sub_color)
    sub_rect = QRectF(
        card_rect.left() + 28.0,
        card_rect.top() + 94.0,
        card_rect.width() - 56.0,
        46.0,
    )
    painter.drawText(
        sub_rect,
        int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap),
        subtitle,
    )

    # 8. 底部交互胶囊按钮区（纯自绘，零布局抖动）
    cta_font = QFont(base_font)
    cta_font.setPixelSize(13)
    cta_font.setBold(True)
    painter.setFont(cta_font)
    cta_metrics = QFontMetrics(cta_font)
    cta_w = min(
        card_rect.width() - 48.0,
        max(164.0, float(cta_metrics.horizontalAdvance(action_text) + 44)),
    )
    cta_h = 36.0
    cta_rect = QRectF(
        card_rect.center().x() - cta_w / 2.0,
        card_rect.bottom() - 52.0,
        cta_w,
        cta_h,
    )
    cta_bg = QLinearGradient(cta_rect.topLeft(), cta_rect.bottomRight())
    cta_top = QColor(COLOR_PARTY_CARD_CTA_BG)
    cta_bot = QColor(COLOR_PARTY_CARD_RED_DARK)
    if pressed:
        cta_top = cta_top.darker(110)
    elif hovered:
        cta_top = QColor(COLOR_PARTY_CARD_RED_MID)
    cta_bg.setColorAt(0.0, cta_top)
    cta_bg.setColorAt(1.0, cta_bot)
    painter.setBrush(cta_bg)
    cta_pen_color = QColor(
        COLOR_PARTY_CARD_GOLD_LIGHT if hovered else COLOR_PARTY_CARD_GOLD_BORDER
    )
    painter.setPen(QPen(cta_pen_color, 1.25))
    painter.drawRoundedRect(cta_rect, cta_h / 2.0, cta_h / 2.0)

    painter.setPen(QColor(COLOR_PARTY_CARD_GOLD_LIGHT))
    painter.drawText(cta_rect, int(Qt.AlignmentFlag.AlignCenter), action_text)

    painter.restore()
    return card_rect


class PartyEmptyHeroCard(QWidget):
    """党建空态红底金字高光呼吸悬浮卡（约 440×240，纯 QPainter 自绘）。

    * 订阅全局共享低频时钟（``ui.materials.breathing_clock``），隐藏 / 失焦 /
      offscreen 时自动停转；import 阶段零副作用。
    * 全程零 ``QGraphicsOpacityEffect`` / ``QGraphicsDropShadowEffect``。
    * 悬停与点击仅触发重绘，不改任何控件几何尺寸。
    """

    clicked = Signal()
    create_requested = Signal()

    def __init__(
        self,
        title: str = "暂无党支部",
        subtitle: str = "导入学校或学院组织架构，自动识别各级党支部\n分支部管理发展名册与五阶段进度",
        action_text: str = "批量导入党支部",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._title = str(title or "").strip() or "暂无党支部"
        self._subtitle = str(subtitle or "").strip()
        self._action_text = str(action_text or "").strip() or "批量导入党支部"
        self._phase: float = DEFAULT_STATIC_PHASE
        self._clock_bound = False
        self._hovered = False
        self._pressed = False
        self._hover_pos: QPointF | None = None

        self.setObjectName("PartyEmptyHeroCard")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        w, h = PARTY_EMPTY_CARD_SIZE
        self.setMinimumSize(400, 220)
        self.resize(w, h)
        self._sync_accessible()

    @property
    def phase(self) -> float:
        return self._phase if is_breathing_enabled() else DEFAULT_STATIC_PHASE

    @property
    def is_hovered(self) -> bool:
        return self._hovered

    @property
    def title(self) -> str:
        return self._title

    @property
    def subtitle(self) -> str:
        return self._subtitle

    @property
    def action_text(self) -> str:
        return self._action_text

    def set_texts(
        self,
        *,
        title: str | None = None,
        subtitle: str | None = None,
        action_text: str | None = None,
    ) -> None:
        if title is not None:
            self._title = str(title).strip() or "暂无党支部"
        if subtitle is not None:
            self._subtitle = str(subtitle).strip()
        if action_text is not None:
            self._action_text = str(action_text).strip() or "批量导入党支部"
        self._sync_accessible()
        self.update()

    def _sync_accessible(self) -> None:
        self.setAccessibleName(f"{self._title}，{self._action_text}")
        self.setAccessibleDescription(self._subtitle)
        self.setToolTip(f"{self._title}：{self._action_text}")

    def card_rect(self) -> QRectF:
        """返回扣除投影留白后的红底卡片本体逻辑矩形。"""
        return _empty_card_rect(QRectF(self.rect()))

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(*PARTY_EMPTY_CARD_SIZE)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(400, 220)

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

    def _trigger_action(self) -> None:
        self.clicked.emit()
        self.create_requested.emit()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        self._ensure_clock()
        clock = breathing_clock(create=False)
        if clock is not None:
            clock.reconcile()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._hovered = False
        self._pressed = False
        self._hover_pos = None
        super().hideEvent(event)
        clock = breathing_clock(create=False)
        if clock is not None:
            clock.reconcile()

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._hovered = True
        pos = event.position()
        self._hover_pos = QPointF(pos)
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._hovered = False
        self._pressed = False
        self._hover_pos = None
        self.update()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._hovered = True
        self._hover_pos = QPointF(event.position())
        self.update()
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self._hover_pos = QPointF(event.position())
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton and self._pressed:
            was_inside = self.rect().contains(event.position().toPoint())
            self._pressed = False
            self.update()
            if was_inside:
                self._trigger_action()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self._trigger_action()
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        phase = self._phase if is_breathing_enabled() else DEFAULT_STATIC_PHASE
        paint_party_empty_card(
            painter,
            QRectF(self.rect()),
            title=self._title,
            subtitle=self._subtitle,
            action_text=self._action_text,
            phase=phase,
            hovered=self._hovered,
            pressed=self._pressed,
            hover_pos=self._hover_pos,
            ambient=is_ambient_enabled(),
            font=self.font(),
        )
        painter.end()
