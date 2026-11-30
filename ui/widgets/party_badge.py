"""党员发展阶段标识：红底金字徽章 + 淡淡的金色呼吸光。

本模块**零数据访问、零网络**：阶段名由调用方传入（唯一真源是
:mod:`core.party` 的 ``PARTY_STAGES``），这里只负责画。

★ 呼吸动效必须走共享低频时钟（``ui.materials.breathing_clock``）：
  — 页面隐藏 / 应用失焦 / 离屏平台时时钟自动停转（AGENTS §4 / 黑板 §5.4）；
  — **绝不挂 ``QGraphicsOpacityEffect``**（AGENTS §4b / §17：会缓存源 pixmap，
    导致整页空白与切页抖动）。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QSizePolicy, QWidget

from ui.materials import DEFAULT_STATIC_PHASE, breathing_clock, is_breathing_enabled
from ui.tokens import COLOR_PARTY_BADGE_BG, COLOR_PARTY_BADGE_GLOW, COLOR_PARTY_BADGE_TEXT

__all__ = [
    "PARTY_BADGE_HEIGHT",
    "PARTY_BADGE_MARGIN",
    "PartyGlowTicker",
    "PartyStageBadge",
    "badge_width",
    "paint_party_badge",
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
