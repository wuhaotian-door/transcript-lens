"""登录成功后的欢迎页 —— 打招呼，停 0.9 秒，淡出，让位给主界面。

时序（全部走 QTimer / QPropertyAnimation，**一处 time.sleep 都没有**）::

    opacity 0 → 1   (180ms)
    停留 900ms      (QTimer.singleShot)
    opacity 1 → 0   (180ms)
    finished 信号   → 主程序淡入主窗口

★ 时序是量出来的，不是拍的
--------------------------

「登录成功 → 用户真的看见主界面」原来要 2020ms，是整条启动链上最大的一块。
问候语只有一行、日期只有一行，扫一眼就够了，1500ms 是纯粹站着等。
现在 180 + 900 + 180 = 1260ms。

★ 主窗口在这 900ms 里**已经建好了**（见 ``main.AppFlow`` 的预热），
  所以这条线跑完就能直接淡入，不用再等一次原生窗口创建。

★ 时段划分（按系统本地时间）

======  ==========
时间    问候
======  ==========
05:00–11:59  早上好
12:00–17:59  下午好
18:00–04:59  晚上好
======  ==========

判定逻辑抽成了纯函数 :func:`greeting_for`，因为它有边界（4:59 / 5:00 / 11:59 /
12:00 / 17:59 / 18:00 六个点），必须能离线单测 —— 靠改系统时间来测不现实。
"""

from __future__ import annotations

import math
import time
from datetime import datetime
from typing import Callable

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from core.crypto_store import CryptoError, CryptoStore, UnknownUserError
from core.mentor_points import (
    PracticeSummary,
    default_practice_summary,
    effective_display_name,
    get_practice_summary,
)
from core.version import CURRENT_VERSION
from ui.anim import apply_shadow, window_fade
from ui.frameless import SHADOW_BLUR, SHADOW_MARGIN, apply_frameless
from ui.materials import (
    DEFAULT_STATIC_PHASE,
    AmbientSurfaceFrame,
    BreathingIndicator,
    breathing_clock,
    is_ambient_enabled,
    is_breathing_enabled,
    plain_tooltip,
)
from ui.tokens import (
    COLOR_AMBIENT_DAWN_GOLD,
    COLOR_PARTY_CARD_GOLD,
    COLOR_PARTY_CARD_GOLD_BORDER,
    COLOR_PARTY_CARD_GOLD_LIGHT,
    COLOR_PARTY_CARD_GOLD_RICH,
    COLOR_WB_ACCENT_SOFT,
)

__all__ = [
    "FADE_MS",
    "HOLD_MS",
    "WelcomeWindow",
    "greeting_for",
    "greeting_text",
]

#: 淡入 / 淡出各用多久
FADE_MS = 180

#: 完全显示后停留多久。
#:
#: ★ **1500ms 是 charter 6.3 写死的**（"有效 → 欢迎页（1.5s 时间问候）→ 主界面"）。
#:   中间一度被压到 900ms —— 那是性能整改时按"扫一眼够了"自己定的，
#:   不是文档要求。charter 是唯一权威，这里回到 1.5s。
#:
#: ★ 主窗的构造（实测约 600ms）**藏在这 1500ms 里面**，不是加在它后面
#:   —— 见 :meth:`WelcomeWindow._after_in` 的 ``remaining``。
#:   所以"登录 → 看见主界面"增加的是 600ms，不是 1500ms + 600ms。
HOLD_MS = 1500

#: 停留时间的下限。预热再慢也要让人看清是谁进来了。
_MIN_HOLD_MS = 400

_CARD_W = 520
_CARD_H = 280

#: 星期几（datetime.weekday() 返回 0=周一）
_WEEKDAYS = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")


def greeting_for(hour: int) -> str:
    """按小时给问候语。**纯函数**，边界可直接单测。

    >>> [greeting_for(h) for h in (0, 4, 5, 11, 12, 17, 18, 23)]
    ['晚上好', '晚上好', '早上好', '早上好', '下午好', '下午好', '晚上好', '晚上好']
    """
    if 5 <= hour < 12:
        return "早上好"
    if 12 <= hour < 18:
        return "下午好"
    return "晚上好"


def greeting_text(username: str, now: datetime | None = None) -> str:
    """``{时段}，{用户名}``。"""
    moment = now or datetime.now()
    return f"{greeting_for(moment.hour)}，{username}"


def date_text(now: datetime | None = None) -> str:
    moment = now or datetime.now()
    return (
        f"{moment.year} 年 {moment.month} 月 {moment.day} 日"
        f"　{_WEEKDAYS[moment.weekday()]}"
    )


def _resolve_display_name(
    username: str,
    *,
    display_name: str = "",
    store: CryptoStore | None = None,
    root: str | None = None,
) -> str:
    """解析欢迎页问候使用的展示名；未设置或未知用户时回退登录用户名。"""
    explicit = (display_name or "").strip()
    if explicit:
        return explicit
    user = (username or "").strip()
    if not user:
        return ""
    try:
        active_store = store if store is not None else CryptoStore(root)
        return active_store.get_display_name(user)
    except (UnknownUserError, CryptoError, OSError):
        return user


def _resolve_practice_summary(
    username: str,
    *,
    store: CryptoStore | None = None,
    root: str | None = None,
) -> PracticeSummary:
    """无库密读取导师刷题等级与称号摘要；任何异常均静默回退默认，绝不阻断欢迎页。"""
    user = (username or "").strip()
    if not user:
        return default_practice_summary()
    try:
        active_store = store if store is not None else CryptoStore(root)
        return get_practice_summary(active_store, user)
    except Exception:  # noqa: BLE001 - 绝不阻断自动登录与欢迎页
        return default_practice_summary()


def _sparkle_diamond(center: QPointF, outer_r: float, inner_r: float) -> QPolygonF:
    """生成纯矢量四角星芒多边形（零 emoji）。"""
    pts: list[QPointF] = []
    for idx in range(8):
        angle = -math.pi / 2.0 + idx * math.pi / 4.0
        radius = outer_r if idx % 2 == 0 else inner_r
        pts.append(
            QPointF(
                center.x() + math.cos(angle) * radius,
                center.y() + math.sin(angle) * radius,
            )
        )
    return QPolygonF(pts)


class _WelcomeGoldShimmerOverlay(QWidget):
    """欢迎页 Lv.6 顶级称号纯 QPainter 金色流光层（订阅共享时钟，零 graphicsEffect）。"""

    def __init__(self, host: QWidget) -> None:
        super().__init__(host)
        self._host = host
        self._active = False
        self._phase = DEFAULT_STATIC_PHASE
        self._clock_bound = False
        self.setObjectName("WelcomeGoldShimmer")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setGeometry(host.rect())
        host.installEventFilter(self)
        self.hide()

    @property
    def is_active(self) -> bool:
        return self._active

    @property
    def phase(self) -> float:
        return self._phase if is_breathing_enabled() else DEFAULT_STATIC_PHASE

    def set_active(self, active: bool) -> None:
        target = bool(active)
        if target == self._active:
            return
        self._active = target
        if self._active:
            self.setGeometry(self._host.rect())
            self.show()
            self.raise_()
            if self.isVisible():
                self._ensure_clock()
                clock = breathing_clock(create=False)
                if clock is not None:
                    clock.reconcile()
            self.update()
        else:
            self.hide()
            self._detach_clock()

    def step_for_test(self, phase: float) -> float:
        """测试专用：直接推进金色流光相位并请求重绘。"""
        self._phase = max(0.0, min(1.0, float(phase)))
        self.update()
        return self._phase

    def _ensure_clock(self) -> None:
        if self._clock_bound or not self._active:
            return
        clock = breathing_clock(create=True)
        if clock is not None:
            self._phase = clock.phase
            clock.register(self, self._on_phase)
            self._clock_bound = True

    def _detach_clock(self) -> None:
        if not self._clock_bound:
            return
        clock = breathing_clock(create=False)
        if clock is not None:
            clock.unregister(self)
        self._clock_bound = False

    def _on_phase(self, phase: float) -> None:
        if not self._active:
            return
        self._phase = phase
        self.update()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        if self._active:
            self._ensure_clock()
            clock = breathing_clock(create=False)
            if clock is not None:
                clock.reconcile()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().hideEvent(event)
        clock = breathing_clock(create=False)
        if clock is not None:
            clock.reconcile()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        if obj is self._host and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.setGeometry(self._host.rect())
            if self._active:
                self.raise_()
        return False

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        if not self._active:
            return
        rect = QRectF(self.rect())
        w, h = rect.width(), rect.height()
        if w <= 8.0 or h <= 8.0:
            return

        phase = self._phase if is_breathing_enabled() else DEFAULT_STATIC_PHASE
        clamped = max(0.0, min(1.0, float(phase)))
        inv = 1.0 - clamped
        ambient = is_ambient_enabled()
        radius = 16.0

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        clip = QPainterPath()
        clip.addRoundedRect(rect, radius, radius)
        painter.setClipPath(clip)

        if ambient:
            # 1. 双核金色流光光晕（保留深色底与高对比度文字）
            g1_center = QPointF(w * (0.76 - 0.14 * clamped), h * (0.24 + 0.10 * inv))
            g1 = QRadialGradient(g1_center, max(w, h) * 0.56)
            c1_in = QColor(COLOR_PARTY_CARD_GOLD_LIGHT)
            c1_in.setAlpha(int(24 + 24 * clamped))
            c1_mid = QColor(COLOR_AMBIENT_DAWN_GOLD)
            c1_mid.setAlpha(int(12 + 12 * clamped))
            c1_out = QColor(COLOR_AMBIENT_DAWN_GOLD)
            c1_out.setAlpha(0)
            g1.setColorAt(0.0, c1_in)
            g1.setColorAt(0.50, c1_mid)
            g1.setColorAt(1.0, c1_out)
            painter.fillRect(rect, g1)

            g2_center = QPointF(w * (0.22 + 0.12 * clamped), h * (0.82 - 0.08 * clamped))
            g2 = QRadialGradient(g2_center, max(w, h) * 0.48)
            c2_in = QColor(COLOR_WB_ACCENT_SOFT)
            c2_in.setAlpha(int(16 + 18 * inv))
            c2_out = QColor(COLOR_WB_ACCENT_SOFT)
            c2_out.setAlpha(0)
            g2.setColorAt(0.0, c2_in)
            g2.setColorAt(1.0, c2_out)
            painter.fillRect(rect, g2)

            # 2. 斜向流金掠影光带（随呼吸相位自左向右平缓移动）
            sweep_pos = -0.15 + 1.30 * clamped
            band = QLinearGradient(
                QPointF(w * (sweep_pos - 0.28), 0.0),
                QPointF(w * (sweep_pos + 0.28), h),
            )
            b_zero = QColor(COLOR_PARTY_CARD_GOLD_LIGHT)
            b_zero.setAlpha(0)
            b_edge = QColor(COLOR_WB_ACCENT_SOFT)
            b_edge.setAlpha(int(16 + 16 * math.sin(math.pi * clamped)))
            b_core = QColor(COLOR_PARTY_CARD_GOLD_LIGHT)
            b_core.setAlpha(int(26 + 26 * math.sin(math.pi * clamped)))
            band.setColorAt(0.0, b_zero)
            band.setColorAt(0.38, b_edge)
            band.setColorAt(0.50, b_core)
            band.setColorAt(0.62, b_edge)
            band.setColorAt(1.0, b_zero)
            painter.fillRect(rect, band)

            # 3. 右上角纯矢量金色星芒（不遮挡问候语）
            painter.setPen(Qt.PenStyle.NoPen)
            for cx, cy, outer_r, inner_r, strength in (
                (w - 48.0, 40.0, 7.5 + 1.5 * clamped, 2.2, 130 + int(95 * clamped)),
                (w - 72.0, 58.0, 4.5 + 1.0 * inv, 1.5, 95 + int(85 * inv)),
            ):
                star_col = QColor(COLOR_PARTY_CARD_GOLD_LIGHT)
                star_col.setAlpha(strength)
                painter.setBrush(star_col)
                painter.drawPolygon(_sparkle_diamond(QPointF(cx, cy), outer_r, inner_r))

        # 4. 1.5px 金丝流光边框（顶部与两翼呈渐次流动光泽）
        border_rect = rect.adjusted(0.75, 0.75, -0.75, -0.75)
        border_path = QPainterPath()
        border_path.addRoundedRect(border_rect, max(0.0, radius - 0.75), max(0.0, radius - 0.75))
        border_grad = QLinearGradient(
            QPointF(w * clamped, 0.0),
            QPointF(w * inv, h),
        )
        e0 = QColor(COLOR_PARTY_CARD_GOLD_LIGHT)
        e0.setAlpha(int(180 + 60 * clamped))
        e1 = QColor(COLOR_PARTY_CARD_GOLD_BORDER)
        e1.setAlpha(int(140 + 55 * inv))
        e2 = QColor(COLOR_PARTY_CARD_GOLD_RICH)
        e2.setAlpha(int(130 + 65 * clamped))
        border_grad.setColorAt(0.0, e0)
        border_grad.setColorAt(0.5, e1)
        border_grad.setColorAt(1.0, e2)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(border_grad, 1.5))
        painter.drawPath(border_path)
        painter.end()


class WelcomeWindow(QWidget):
    """欢迎页。

    Signals:
        finished(): 整套时序跑完（或 :meth:`skip_to_end` 被调用）。
    """

    finished = Signal()

    def __init__(
        self,
        username: str,
        *,
        display_name: str = "",
        root: str | None = None,
        store: CryptoStore | None = None,
        hold_ms: int = HOLD_MS,
        fade_ms: int = FADE_MS,
        now: datetime | None = None,
        on_shown: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self._username = username or ""
        self._raw_display_name = _resolve_display_name(
            self._username,
            display_name=display_name,
            store=store,
            root=root,
        )
        self._practice_summary = _resolve_practice_summary(
            self._username,
            store=store,
            root=root,
        )
        self._title_glow_active = bool(
            self._practice_summary.is_max_level and self._practice_summary.title_replace_enabled
        )
        self._display_name = (
            effective_display_name(self._raw_display_name, self._practice_summary)
            if self._raw_display_name
            else ""
        )
        self._hold_ms = hold_ms
        self._fade_ms = fade_ms
        #: 淡入结束、这一页**真的画在屏幕上**之后调一次（只调一次）。
        #: 主程序用它来预热主窗 —— 见 :meth:`_after_in`。
        self._on_shown = on_shown
        self._done = False

        apply_frameless(self)
        self.setWindowTitle("朝夕工作台")
        self.resize(_CARD_W + 2 * SHADOW_MARGIN, _CARD_H + 2 * SHADOW_MARGIN)
        self.setWindowOpacity(0.0)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(
            SHADOW_MARGIN, SHADOW_MARGIN, SHADOW_MARGIN, SHADOW_MARGIN
        )
        card = AmbientSurfaceFrame("welcome", object_name="WelcomeCard")
        apply_shadow(card, blur=SHADOW_BLUR + 9, dy=4, alpha=60)
        outer.addWidget(card)
        self._card = card
        self._gold_shimmer = _WelcomeGoldShimmerOverlay(card)

        box = QVBoxLayout(card)
        box.setContentsMargins(42, 40, 42, 34)
        box.setSpacing(0)

        moment = now or datetime.now()
        self._greeting = QLabel(greeting_text(self._display_name, moment))
        self._greeting.setObjectName("WelcomeGreeting")
        self._greeting.setTextFormat(Qt.TextFormat.PlainText)
        self._greeting.setWordWrap(True)
        box.addWidget(self._greeting)

        box.addSpacing(10)

        self._date = QLabel(date_text(moment))
        self._date.setObjectName("WelcomeDate")
        box.addWidget(self._date)

        box.addStretch(1)

        # ★ 底部一行：左边"正在进入…"，右边版本号小字（charter v1.8 第五节：
        #   欢迎页 = 问候语 + 版本号小字）。
        #
        #   为什么并排放而不是再叠一行：欢迎页卡片高度是**写死**的
        #   （``_CARD_H = 280``），且外面套着固定尺寸的无边框+阴影窗口。
        #   多叠一行会把 hint 挤出卡片下沿 —— 而这类"控件都在、几何也对、
        #   就是看不见"的毛病，静态断言全绿也发现不了（AGENTS.md 4c）。
        #   并排的话高度需求一个字都没变。
        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        bottom.setSpacing(8)

        self._indicator = BreathingIndicator("amber", size=11)
        bottom.addWidget(self._indicator)

        hint = QLabel("正在进入朝夕工作台…")
        hint.setObjectName("WelcomeHint")
        bottom.addWidget(hint)
        bottom.addStretch(1)

        self._version = QLabel(f"v{CURRENT_VERSION}")
        self._version.setObjectName("WelcomeVersion")
        bottom.addWidget(self._version)

        box.addLayout(bottom)
        self._apply_title_visuals()

    def _apply_title_visuals(self) -> None:
        """按当前称号状态同步欢迎语金色视觉、原名悬浮提示与金色流光层。"""
        active = bool(self._title_glow_active and self._raw_display_name)
        self._gold_shimmer.set_active(active)
        if active:
            self._greeting.setStyleSheet(
                f"QLabel#WelcomeGreeting {{ color: {COLOR_PARTY_CARD_GOLD_LIGHT}; }}"
            )
            self._greeting.setToolTip(plain_tooltip(f"原展示名：{self._raw_display_name}"))
            self._date.setStyleSheet(f"QLabel#WelcomeDate {{ color: {COLOR_PARTY_CARD_GOLD}; }}")
        else:
            self._greeting.setStyleSheet("")
            self._greeting.setToolTip("")
            self._date.setStyleSheet("")

    # ------------------------------------------------------------- 对外
    @property
    def display_name(self) -> str:
        """当前欢迎页展示的用户名称。"""
        return self._display_name

    @property
    def raw_display_name(self) -> str:
        """欢迎页底层的原展示名（未被称号替换前）。"""
        return self._raw_display_name

    @property
    def practice_summary(self) -> PracticeSummary:
        """欢迎页读取到的导师刷题等级与称号摘要。"""
        return self._practice_summary

    @property
    def is_title_glow_active(self) -> bool:
        """是否已开启 Lv.6 顶级称号金色流光特效。"""
        return self._gold_shimmer.is_active

    @property
    def gold_shimmer_overlay(self) -> _WelcomeGoldShimmerOverlay:
        """金色流光叠加层控件（自检与像素验证用）。"""
        return self._gold_shimmer

    def set_display_name(self, display_name: str, now: datetime | None = None) -> None:
        """刷新欢迎页问候语中的展示名称。"""
        cleaned = (display_name or "").strip() or self._username
        self._raw_display_name = cleaned
        self._display_name = (
            effective_display_name(self._raw_display_name, self._practice_summary)
            if self._raw_display_name
            else ""
        )
        self._greeting.setText(greeting_text(self._display_name, now or datetime.now()))
        self._apply_title_visuals()

    @property
    def greeting(self) -> str:
        """自检用：屏幕上那行问候语。"""
        return self._greeting.text()

    @property
    def version_text(self) -> str:
        """自检用：屏幕上那个版本号小字（必须是 ``v{CURRENT_VERSION}``）。"""
        return self._version.text()

    def greeting_hour(self) -> int:
        return datetime.now().hour

    def center_on_screen(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:  # pragma: no cover - 无显示器时
            return
        geo = screen.availableGeometry()
        self.move(
            geo.center().x() - self.width() // 2,
            geo.center().y() - self.height() // 2,
        )

    def run(self) -> None:
        """淡入 → 停留 → 淡出 → ``finished``。"""
        self.center_on_screen()
        self.show()
        window_fade(self, 0.0, 1.0, self._fade_ms, self._after_in)

    def _after_in(self) -> None:
        """淡入结束 —— 这一页已经在屏幕上了。

        ★ ``on_shown`` 必须在这里调，**不能**在 :meth:`run` 里紧接着
          ``show()`` 调。``run()`` 只是把动画 start 出去就返回了，
          那一刻窗口还是 opacity 0、一帧都没画；在那种时候跑一段
          600ms 的同步工作（建主窗），事件循环被占住，淡入动画会
          **冻在第一帧**上 —— 用户看到的是"点了一下，半天没反应"。

          等淡入跑完再建，这 600ms 就落在用户正看着问候语的时候。

        ★ 停留时间是**扣掉这段工作之后**的余量。

          一开始写成"干完活再开始计时"，结果这一页实际停留
          ``900 + 600 = 1500ms`` —— 问候语本身只要扫一眼，多出来的
          600ms 纯粹是站着等。改成先扣后等，用户看到的始终是
          ``HOLD_MS``，而工作藏在里面。
        """
        started = time.perf_counter()
        if self._on_shown is not None:
            hook, self._on_shown = self._on_shown, None
            hook()
        spent_ms = (time.perf_counter() - started) * 1000.0
        # 留一个下限：工作再慢也要让人看清是谁进来了
        remaining = max(_MIN_HOLD_MS, int(self._hold_ms - spent_ms))
        QTimer.singleShot(remaining, self._fade_out)

    def _fade_out(self) -> None:
        window_fade(self, self.windowOpacity(), 0.0, self._fade_ms, self._emit_finished)

    def _emit_finished(self) -> None:
        if self._done:  # 防重入：finished 只该发一次
            return
        self._done = True
        self.close()
        self.finished.emit()

    def skip_to_end(self) -> None:
        """跳过动画直接发 ``finished``（自检/截图脚本用，不进产品路径）。"""
        self._emit_finished()
