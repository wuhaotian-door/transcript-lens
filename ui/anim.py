"""动画与视觉工具 —— 全部走 QPropertyAnimation，**一处 time.sleep 都没有**。

Spec 八：``fade_in`` / ``fade_out`` / ``switch_stack``。

为什么要单独一个模块
--------------------

1. **动画对象必须留引用**。``QPropertyAnimation`` 一旦被垃圾回收，动画会
   在下一帧静默停住 —— 表现是"偶尔不淡入"，最难查的那种。这里用
   ``_KEEP`` 按 widget 存住，动画结束后再摘掉。
2. **切页要防连点**。用户狂点侧栏时，如果上一段动画还没跑完就再起一段，
   两个动画会同时改同一个 widget 的 opacity，视觉上就是闪黑。
   :class:`StackSwitcher` 用一个 ``_busy`` 锁把这件事挡在门口。
3. **透明度效果的生命周期**。给一个 widget 设 ``QGraphicsOpacityEffect``
   之后再撤掉，有概率把子控件的绘制弄脏；所以这里**只设一次、长期复用**，
   不反复 setGraphicsEffect(None)。

本模块不 import core，也不碰业务。
"""

from __future__ import annotations

from math import hypot
import sys
import time
import traceback
from typing import Callable
import weakref

from PySide6.QtCore import (
    Property,
    QAbstractAnimation,
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    Qt,
    QTimer,
)
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap, QRadialGradient, QRegion
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QWidget,
)

from ui.tokens import COLOR_INK_HEADING, COLOR_PAGE_BG

__all__ = [
    "FADE_IN_MS",
    "FADE_OUT_MS",
    "LOCK_TIMEOUT_MS",
    "SHADOW_BLUR",
    "SHADOW_OFFSET",
    "SWITCH_DURATION_MS",
    "SWITCH_NEW_SHIFT_PX",
    "SWITCH_OLD_SHIFT_PX",
    "StackSwitcher",
    "apply_shadow",
    "cancel_reveal",
    "clear_effect",
    "effect_of",
    "fade_in",
    "fade_out",
    "is_alive",
    "make_card",
    "reveal_page",
    "set_opacity",
    "window_fade",
    "window_fade_in",
    "window_fade_out",
]

#: 淡入时长。
#:
#: ★ 240ms 实测一次切页要 **439ms**（中位，见下表），用户明确反馈"明显的卡顿"。
#:   130ms 是一次切页 **~137ms** —— 落到「100ms 以内算瞬时、200ms 以上能感到迟滞」
#:   这条感知线的下面。数字是量出来的，不是拍的：
#:
#:   淡出 + 淡入      实测切页中位
#:   ------------    ------------
#:   180 + 240         439 ms   ← 改之前
#:    90 + 150         260 ms
#:     0 + 150         166 ms
#:     0 + 130        ~137 ms   ← 现在
FADE_IN_MS = 130

#: 淡出时长。**0 = 不淡出，直接换页**（见 :meth:`StackSwitcher.switch`）。
#:
#: 为什么砍掉淡出：淡出那一段是纯粹的等待 —— 旧页在变淡的过程中，新页还没开始
#: 出现，用户盯着一个越来越空的屏幕。上表里 180→0 一项就省掉近 300ms，
#: 是整条链上最划算的一刀。换来的是"点哪页立刻到哪页"，这正是桌面软件该有的手感
#: （浏览器标签页、VS Code 都是瞬切）。
#:
#: 想要回淡出：把这里设回 180 即可，``switch()`` 会自动走回淡出分支，
#: 两条路径都有测试覆盖。
FADE_OUT_MS = 0

#: 卡片阴影参数（Spec 一：blurRadius=18，offset=(0, 2)）
SHADOW_BLUR = 18
SHADOW_OFFSET = 2

#: 切页双快照过渡时长（ms，OutCubic 缓动，180–220ms 丝滑区间）。
SWITCH_DURATION_MS = 200

#: 切页过渡中旧页反向位移上限与新页滑入位移（逻辑像素）。
SWITCH_OLD_SHIFT_PX = 4.0
SWITCH_NEW_SHIFT_PX = 12.0

#: 切页锁的最长持有时间。超过就把这一页**直接落到位**（见 :meth:`StackSwitcher._force_finish`）。
#:
#: 1500ms —— `docs/DEV_SUMMARY.md` §10.3 指定的值（旧 charter v1.6 第 5.2 节）。
#:
#: 中途调高过一阵（2500ms）：当时一次切页中位 ~520ms，机器忙时见过一次 1513ms，
#: 1500 会误砍一次本来能正常结束的动画。但那两个数都是**旧的 420ms 动画 +
#: 首次绘制一个重页面**造成的。现在一次切页中位 **~137ms**，
#: 1500ms 是 10 倍余量，够宽了，所以回落到了 charter 的值。
#:
#: ★ 它的职责**不是**"卡住多久算卡住"，而是"绝不能把一个本来会正常结束的
#:   动画砍掉"。哪天动画又变长了，**先重量再决定**要不要放宽，
#:   不要因为"感觉不够快"就往下调。
LOCK_TIMEOUT_MS = 1500

#: 正在跑的动画，按 widget 持有 —— 见模块开头第 1 条
_KEEP: dict[int, list[QPropertyAnimation]] = {}


def is_alive(obj: object) -> bool:
    """这个 PySide 包装对象背后的 C++ 对象还在不在。

    ★★ 为什么必须有它 ★★

    动画的 parent 就是它作用的那个 widget（``QPropertyAnimation(target,
    b"...", widget)``）。**widget 被销毁时动画跟着一起没**，而 Qt 的信号发射
    并不会因此停下 —— 连接表是引用计数的，发送者死了它照样把剩下的槽逐个调完。

    于是"排在后面的槽碰到一个已经释放的包装对象"就成立，**表现是整个进程
    直接消失（``0xC0000409``），stdout/stderr 一个字都不打** —— 打包成
    ``--windowed`` 的 exe 之后，用户看到的就是"打完招呼就没了，点任务栏也没反应"。

    实测：登录成功 → 欢迎页淡出 → ``finished`` 里把欢迎页引用丢掉 →
    欢迎页当场析构 → 紧接着 ``_drop`` 碰了一下已经没了的动画 → 进程消失。
    """
    try:
        import shiboken6

        return bool(shiboken6.isValid(obj))
    except Exception:  # noqa: BLE001 - 查不了就当它还活着，别把正常路径拦死
        return True


def _retain(widget: QWidget, anim: QPropertyAnimation) -> None:
    """保住动画对象，并在跑完之后把它摘干净。

    ★ **连接顺序是命门**：``_drop`` 必须是 ``finished`` 上的**第一个**槽。

    ``on_done`` 回调里常常会把触发动画的那个窗口丢掉（欢迎页淡出 → 起主窗、
    登录窗淡出 → 起主窗），窗口一析构，parent 在它上面的动画也就没了。
    要是 ``_drop`` 排在 ``on_done`` **后面**，它就会在一个已经释放的对象上
    调 ``deleteLater()`` —— 直接段错误，而且什么都不打印。
    """
    key = id(widget)
    _KEEP.setdefault(key, []).append(anim)

    def _drop() -> None:
        bucket = _KEEP.get(key)
        if bucket is not None and not is_alive(anim):
            # 动画已经跟着它的 parent 一起没了，直接清账，绝不碰它
            _KEEP.pop(key, None)
            return
        if bucket and anim in bucket:
            bucket.remove(anim)
        if bucket is not None and not bucket:
            _KEEP.pop(key, None)
        # 动画跑完就没用了。留着它反而危险：下面 _schedule_clear() 会把
        # 它的 target（effect）删掉，留一个悬空指针没有好处。
        anim.deleteLater()

    anim.finished.connect(_drop)


def clear_effect(widget: QWidget) -> None:
    """把透明度效果撤掉。

    ★ **这个函数是整个模块最容易漏掉、后果又最严重的一步。**

    ``QGraphicsOpacityEffect`` 会**缓存**它要绘制的源 pixmap。当页面**内部**
    增删控件之后（例如侧写辅导页重算"可抢救项"列表时 deleteLater 掉旧标签），
    那份缓存不会自动失效 —— 效果照旧去画那张已经作废的 pixmap，屏幕上就是
    **整整一页空白**，而且切走再切回来（重新跑一次淡入）才会恢复正常。

    实测复现：跳到侧写辅导页 → 点「考研」触发重建 → 整页变白。

    所以动画一结束就把效果摘掉：页面回到"没有 effect"的普通状态，
    之后无论内部怎么改控件都能正常重绘。下次要淡入时
    :func:`effect_of` 会重新挂一个新的。

    控件已经销毁时**直接返回**：这个函数在 ``deleteLater`` 路径上会被延后调用，
    那一刻控件可能已经没了（见 :func:`is_alive`）。
    """
    if not is_alive(widget):
        return
    if isinstance(widget.graphicsEffect(), QGraphicsOpacityEffect):
        widget.setGraphicsEffect(None)


def _schedule_clear(widget: QWidget) -> None:
    """延到下一轮事件循环再摘效果。

    不在 ``finished`` 里直接摘：那一刻动画对象还活着（虽然已经停了），
    而摘效果会把它指向的对象删掉。等一拍，让 ``deleteLater`` 先落地。
    """
    QTimer.singleShot(0, lambda: clear_effect(widget) if is_alive(widget) else None)


def apply_shadow(
    widget: QWidget,
    *,
    blur: int = SHADOW_BLUR,
    dy: int = SHADOW_OFFSET,
    color: str = COLOR_INK_HEADING,
    alpha: int = 26,
) -> QGraphicsDropShadowEffect:
    """给卡片挂一层**真阴影**。

    QSS 没有 ``box-shadow``，所以 Spec 要求的卡片阴影只能这么做。
    """
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(blur)
    effect.setOffset(0, dy)
    tint = QColor(color)
    tint.setAlpha(alpha)
    effect.setColor(tint)
    widget.setGraphicsEffect(effect)
    return effect


def effect_of(widget: QWidget) -> QGraphicsOpacityEffect:
    """拿到（必要时创建）widget 的透明度效果。

    ★ 已经挂了**阴影**效果的控件不能再挂透明度效果 —— 一个 widget 只有一个
      ``graphicsEffect``。这种情况会抛 TypeError，让调用方早点发现，
      而不是悄悄把阴影顶掉。
    """
    existing = widget.graphicsEffect()
    if isinstance(existing, QGraphicsOpacityEffect):
        return existing
    if existing is not None:
        raise TypeError(
            f"{widget.objectName() or type(widget).__name__} 已经挂了"
            f"{type(existing).__name__}，一个 widget 只能有一个 graphicsEffect；"
            "需要淡入淡出的容器不要再挂阴影"
        )
    effect = QGraphicsOpacityEffect(widget)
    effect.setOpacity(1.0)
    widget.setGraphicsEffect(effect)
    return effect


def set_opacity(widget: QWidget, value: float) -> None:
    """直接设透明度（不起动画）。"""
    effect_of(widget).setOpacity(max(0.0, min(1.0, value)))


def fade_in(widget: QWidget, ms: int = FADE_IN_MS, on_done: Callable[[], None] | None = None) -> None:
    """0 → 1 淡入。动画结束后**摘掉效果**（见 :func:`clear_effect`）。"""
    effect = effect_of(widget)
    effect.setOpacity(0.0)
    widget.setVisible(True)
    anim = QPropertyAnimation(effect, b"opacity", widget)
    anim.setDuration(ms)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _finish() -> None:
        if on_done is not None:
            on_done()
        _schedule_clear(widget)

    # ★ _retain 必须在 connect(_finish) **之前**：它连的 _drop 要当
    #   finished 上的第一个槽，否则 on_done 里销毁了 widget 之后，
    #   _drop 会去碰一个已经释放的动画对象（见 _retain / is_alive）。
    _retain(widget, anim)
    anim.finished.connect(_finish)
    anim.start(QAbstractAnimation.DeletionPolicy.KeepWhenStopped)


def fade_out(
    widget: QWidget,
    ms: int = FADE_OUT_MS,
    on_done: Callable[[], None] | None = None,
) -> None:
    """1 → 0 淡出，``finished`` 里调 ``on_done``，之后摘掉效果。

    ``on_done`` 里的异常不吞：它是转场的关键一步（切换 index / hide），
    出错必须让人看见，而不是停在一个半透明的页面上。
    """
    effect = effect_of(widget)
    anim = QPropertyAnimation(effect, b"opacity", widget)
    anim.setDuration(ms)
    anim.setStartValue(effect.opacity())
    anim.setEndValue(0.0)
    anim.setEasingCurve(QEasingCurve.Type.InCubic)

    def _finish() -> None:
        if on_done is not None:
            on_done()
        _schedule_clear(widget)

    _retain(widget, anim)
    anim.finished.connect(_finish)
    anim.start(QAbstractAnimation.DeletionPolicy.KeepWhenStopped)


def _suspend_breathing_clock_safe() -> None:
    """惰性暂停全局共享呼吸时钟，避免切页转场期间叠加额外重绘。"""
    try:
        from ui.materials import suspend_breathing_clock

        suspend_breathing_clock()
    except Exception:  # noqa: BLE001 - 转场不因材质模块异常阻塞
        pass


def _resume_breathing_clock_safe() -> None:
    """惰性恢复全局共享呼吸时钟。"""
    try:
        from ui.materials import resume_breathing_clock

        resume_breathing_clock()
    except Exception:  # noqa: BLE001 - 转场不因材质模块异常阻塞
        pass


def _cleanup_clock_guard(guard: list[bool]) -> None:
    """StackSwitcher 析构时仅按布尔标记恢复未配对的呼吸时钟，不捕获实例强引用。"""
    if guard[0]:
        guard[0] = False
        _resume_breathing_clock_safe()


def _is_motion_enabled() -> bool:
    """读取「减弱动效」开关状态（未关闭轻呼吸动效时返回 True）。"""
    try:
        from ui.materials import is_breathing_enabled

        return bool(is_breathing_enabled())
    except Exception:  # noqa: BLE001 - 材质模块异常时不阻断切页
        return True


def _resolve_stack_backdrop(stack: QWidget) -> QColor:
    """解析内容区底色：显式自填底色的控件沿用调色板，其余统一使用令牌页面底色。"""
    if stack.autoFillBackground():
        col = stack.palette().color(stack.backgroundRole())
        if col.isValid() and col.alpha() > 0:
            return QColor(col.red(), col.green(), col.blue(), 255)
    return QColor(COLOR_PAGE_BG)


def _sync_layout(widget: QWidget) -> None:
    """在抓取新页快照前同步刷新布局，避免首次切入时捕获未排版的控件几何。"""
    widget.ensurePolished()
    layout = widget.layout()
    if layout is not None:
        layout.update()
    if QApplication.instance() is not None:
        QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)


def _capture_snapshot(widget: QWidget, backdrop: QColor) -> QPixmap | None:
    """按设备像素比采集内容区离屏快照（全程零 QGraphicsOpacityEffect）。"""
    if not is_alive(widget):
        return None
    size = widget.size()
    if size.width() <= 0 or size.height() <= 0:
        return None
    dpr = max(1.0, float(widget.devicePixelRatioF()))
    phys_w = max(1, int(round(size.width() * dpr)))
    phys_h = max(1, int(round(size.height() * dpr)))
    pix = QPixmap(phys_w, phys_h)
    pix.setDevicePixelRatio(dpr)
    pix.fill(backdrop)
    try:
        widget.render(
            pix,
            QPoint(),
            QRegion(),
            QWidget.RenderFlag.DrawChildren,
        )
    except Exception:  # noqa: BLE001 - 快照失败交由上层退回瞬切落位
        traceback.print_exc()
        return None
    return pix if not pix.isNull() else None


class _PageCover(QWidget):
    """切页时盖住内容区的纯 QPainter 过渡覆盖层。

    ★★ 为什么要有这个东西（这是"切页后界面略微抖动"的正解）★★

    原来是给**新页**挂 ``QGraphicsOpacityEffect`` 做 0→1 淡入。问题在于：
    一旦挂了效果，Qt 就把整页渲染进**一张离屏 pixmap**，而那条路径上
    **文字的光栅化方式不一样**（没有 ClearType，字形的次像素取整也不同）。
    动画跑完、效果一摘，整页**重新光栅化一遍** —— 所有字都换了个画法。

    现行双方案均 **严禁给页面或幕布挂 QGraphicsOpacityEffect**：
    1. ``StackSwitcher`` 主导航切页：切页前采集旧页快照、``setCurrentIndex`` 后
       在原位采集新页快照，在覆盖层内以纯 ``QPainter`` 完成 ``200ms OutCubic``
       双快照叠化与轻微方向位移（旧页反向 ≤4px、新页滑入 ≤12px），末帧原位撤罩，
       真实控件始终静止于最终位置；
    2. ``reveal_page()`` 子页/表单切换：无快照时沿用方向光带或点击水波自绘。
    """

    def __init__(
        self,
        parent: QWidget,
        *,
        req_id: int = 0,
        is_request_valid: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__(parent)
        self.req_id: int = int(req_id)
        self._is_request_valid: Callable[[], bool] | None = is_request_valid
        self.origin = None
        self.reverse = False
        self._cover_opacity: float = 1.0
        self._progress: float = 0.0
        self._old_snapshot: QPixmap | None = None
        self._new_snapshot: QPixmap | None = None
        self._layer_buf: QPixmap | None = None
        self._backdrop: QColor = QColor(COLOR_PAGE_BG)
        self._anim: QPropertyAnimation | None = None
        self._deadline: QTimer | None = None
        self._on_done_cb: Callable[[], None] | None = None
        self._done = False
        self._anim_gen: int = 0
        self._stale_cleanup_queued: bool = False
        self.setObjectName("PageCover")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setGeometry(parent.rect())

    def _has_valid_request(self) -> bool:
        """校验当前覆盖层是否仍归属于有效切页请求。"""
        if self._is_request_valid is None:
            return True
        try:
            return bool(self._is_request_valid())
        except Exception:  # noqa: BLE001 - 校验异常视作过期，防止遮罩滞留
            return False

    def _dispose_if_stale(self) -> None:
        self._stale_cleanup_queued = False
        if is_alive(self) and not self._has_valid_request():
            self.hide()
            self.deleteLater()

    def _retire_stale(self) -> None:
        """过期覆盖层立即清空快照与动画，并在下一事件循环安全隐藏销毁。"""
        self.cancel()
        if not self._stale_cleanup_queued:
            self._stale_cleanup_queued = True
            QTimer.singleShot(0, self, self._dispose_if_stale)

    def set_snapshots(
        self,
        old_snapshot: QPixmap,
        new_snapshot: QPixmap,
        *,
        reverse: bool = False,
        backdrop: QColor | None = None,
    ) -> None:
        """注入起止两帧离屏快照，切换为纯 QPainter 双快照叠化滑入模式。"""
        self._old_snapshot = old_snapshot
        self._new_snapshot = new_snapshot
        self._layer_buf = None
        self.reverse = bool(reverse)
        if backdrop is not None:
            self._backdrop = QColor(backdrop.red(), backdrop.green(), backdrop.blue(), 255)
        self._progress = 0.0
        self._cover_opacity = 1.0

    def clear_snapshots(self) -> None:
        """立即释放持有的页面离屏快照与复用缓冲引用。"""
        self._old_snapshot = None
        self._new_snapshot = None
        self._layer_buf = None

    def _ensure_layer_buf(self, template: QPixmap) -> QPixmap:
        """按模板物理尺寸与设备像素比复用顶层合成缓冲。"""
        buf = self._layer_buf
        target_size = template.size()
        target_dpr = template.devicePixelRatio()
        if (
            buf is None
            or buf.isNull()
            or buf.size() != target_size
            or abs(buf.devicePixelRatio() - target_dpr) > 1e-6
        ):
            buf = QPixmap(target_size)
            buf.setDevicePixelRatio(target_dpr)
            self._layer_buf = buf
        return buf

    @staticmethod
    def _draw_snapshot(painter: QPainter, pix: QPixmap | None, offset_x: float) -> None:
        if pix is None or pix.isNull():
            return
        painter.save()
        if abs(offset_x) > 1e-3:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawPixmap(QPointF(offset_x, 0.0), pix)
        painter.restore()

    def eventFilter(self, obj, event):
        if not self._done and is_alive(self) and event.type() == QEvent.Type.Resize:
            if self._old_snapshot is None and self._new_snapshot is None:
                self.setGeometry(obj.rect())
        return False

    def _get_cover_opacity(self) -> float:
        return self._cover_opacity

    def _set_cover_opacity(self, value: float) -> None:
        clamped = max(0.0, min(1.0, float(value)))
        if clamped != self._cover_opacity:
            self._cover_opacity = clamped
            self.update()

    coverOpacity = Property(float, _get_cover_opacity, _set_cover_opacity)

    def _get_progress(self) -> float:
        return self._progress

    def _set_progress(self, value: float) -> None:
        clamped = max(0.0, min(1.0, float(value)))
        if clamped != self._progress:
            self._progress = clamped
            self._cover_opacity = 1.0 - clamped
            self.update()

    transitionProgress = Property(float, _get_progress, _set_progress)

    def _paint_snapshots(self, painter: QPainter, dirty_rect: QRect) -> None:
        p = max(0.0, min(1.0, float(self._progress)))
        direction = -1.0 if self.reverse else 1.0
        old_x = -direction * SWITCH_OLD_SHIFT_PX * p
        new_x = direction * SWITCH_NEW_SHIFT_PX * (1.0 - p)
        old_alpha = max(0.0, min(1.0, 1.0 - p))
        new_alpha = max(0.0, min(1.0, p))

        painter.fillRect(dirty_rect, self._backdrop)
        if new_alpha <= 0.0:
            self._draw_snapshot(painter, self._old_snapshot, old_x)
            return
        if old_alpha <= 0.0:
            self._draw_snapshot(painter, self._new_snapshot, new_x)
            return

        # 底层全不透明绘制旧页快照，再将全不透明的“底色 + 新页快照”顶层缓冲按 opacity=p 叠画，
        # 使双页重叠区严格保持 (1 - p) * old + p * new，避免半透明两层叠加混入底色。
        self._draw_snapshot(painter, self._old_snapshot, old_x)
        new_snap = self._new_snapshot
        if new_snap is not None and not new_snap.isNull():
            buf = self._ensure_layer_buf(new_snap)
            buf.fill(self._backdrop)
            with QPainter(buf) as layer_painter:
                self._draw_snapshot(layer_painter, new_snap, new_x)
            painter.save()
            painter.setOpacity(new_alpha)
            painter.drawPixmap(QPointF(0.0, 0.0), buf)
            painter.restore()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        if self._done or not self.width() or not self.height():
            return
        if not self._has_valid_request():
            self._retire_stale()
            return
        if self._old_snapshot is not None and self._new_snapshot is not None:
            with QPainter(self) as painter:
                self._paint_snapshots(painter, event.rect())
            return
        remaining = self._cover_opacity
        if remaining <= 0:
            return
        with QPainter(self) as painter:
            if self.origin is not None:
                self._water(painter, 1.0 - remaining)
                return
            # 光带随导航方向掠过，控件、滚动条和鼠标命中区始终在最终位置。
            w, h = self.width(), self.height()
            forward = -1 if self.reverse else 1
            edge = (1 - remaining) * 1.8 - .4
            x = w * (edge if forward > 0 else 1 - edge)
            band = QLinearGradient(x - forward * w * .45, h * .4, x + forward * w * .45, h * .6)
            bg = self._backdrop
            band.setColorAt(0, QColor(bg.red(), bg.green(), bg.blue(), 0))
            band.setColorAt(.45, QColor(217, 236, 249, 94))
            band.setColorAt(.62, QColor(255, 248, 227, 130))
            band.setColorAt(1, QColor(bg.red(), bg.green(), bg.blue(), 222))
            painter.setOpacity(min(1., remaining * 3))
            painter.fillRect(event.rect(), band)

    def _water(self, painter, progress):
        w, h = self.width(), self.height()
        center = QPointF(self.origin.x()*w, self.origin.y()*h)
        far = hypot(max(center.x(), w-center.x()), max(center.y(), h-center.y()))
        radius = (far+55)*progress
        wave = QRadialGradient(center, radius+45)
        wave.setColorAt(max(0., (radius-50)/(radius+45)), QColor(235, 247, 255, 0))
        wave.setColorAt(radius/(radius+45), QColor(157, 203, 231, 126))
        wave.setColorAt((radius+5)/(radius+45), QColor(255, 238, 196, 198))
        wave.setColorAt(1, QColor(255, 255, 255, 248))
        painter.setOpacity(min(1., (1-progress)*5))
        painter.fillRect(self.rect(), wave)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QColor(111, 176, 209, 88))
        painter.drawEllipse(center, radius*.79, radius*.79)

    def _cleanup_anim(self) -> None:
        deadline = self._deadline
        self._deadline = None
        if deadline is not None and is_alive(deadline):
            if deadline.isActive():
                deadline.stop()
            deadline.deleteLater()
        anim = self._anim
        self._anim = None
        if anim is not None and is_alive(anim):
            if anim.state() == QAbstractAnimation.State.Running:
                anim.stop()
            bucket = _KEEP.get(id(self))
            if bucket and anim in bucket:
                bucket.remove(anim)
            if bucket is not None and not bucket:
                _KEEP.pop(id(self), None)
            anim.deleteLater()

    def cancel_callbacks(self) -> None:
        """取消在途过渡动画与完成回调，保留快照直到目标页落位后再销毁。"""
        self._anim_gen += 1
        self._done = True
        self._on_done_cb = None
        self._cleanup_anim()

    def cancel(self) -> None:
        """中止正在进行的过渡动画，清理回调并释放离屏快照。"""
        self.cancel_callbacks()
        self.clear_snapshots()

    def _start_property_anim(
        self,
        prop_name: bytes,
        start_val: float,
        end_val: float,
        ms: int,
        easing: QEasingCurve.Type,
        on_done: Callable[[], None] | None,
        *,
        started_at: float | None = None,
    ) -> None:
        self._cleanup_anim()
        self._anim_gen += 1
        gen = self._anim_gen
        if not self._has_valid_request():
            self._retire_stale()
            return
        t0 = time.monotonic() if started_at is None else started_at
        self._done = False
        self._on_done_cb = on_done

        def _apply_end_value() -> None:
            if not is_alive(self):
                return
            if prop_name == b"transitionProgress":
                self._progress = float(end_val)
                self._cover_opacity = 1.0 - self._progress
            else:
                self._cover_opacity = float(end_val)

        def _finish() -> None:
            if self._done or gen != self._anim_gen:
                return
            if not self._has_valid_request():
                self._retire_stale()
                return
            self._done = True
            cb = self._on_done_cb
            self._on_done_cb = None
            self._cleanup_anim()
            _apply_end_value()
            if cb is not None:
                cb()

        elapsed_ms = max(0, int((time.monotonic() - t0) * 1000.0))
        if ms <= 0 or elapsed_ms >= ms:
            # 时长已耗尽时不再创建未启动的 QPropertyAnimation，避免在 _KEEP 中残留僵尸引用
            _apply_end_value()
            self.update()
            deadline = QTimer(self)
            deadline.setSingleShot(True)
            deadline.setTimerType(Qt.TimerType.PreciseTimer)
            self._deadline = deadline
            deadline.timeout.connect(_finish)
            deadline.start(0)
            return

        anim = QPropertyAnimation(self, prop_name, self)
        anim.setDuration(ms)
        anim.setStartValue(start_val)
        anim.setEndValue(end_val)
        anim.setEasingCurve(easing)
        self._anim = anim

        deadline = QTimer(self)
        deadline.setSingleShot(True)
        deadline.setTimerType(Qt.TimerType.PreciseTimer)
        self._deadline = deadline

        syncing = False
        finish_scheduled = False

        def _sync(_value=None) -> None:
            nonlocal syncing, finish_scheduled
            if (
                self._done
                or gen != self._anim_gen
                or syncing
                or finish_scheduled
                or not is_alive(anim)
            ):
                return
            if not self._has_valid_request():
                self._retire_stale()
                return
            if anim.state() != QAbstractAnimation.State.Running:
                return
            elapsed = int((time.monotonic() - t0) * 1000.0)
            if elapsed >= ms:
                # 延后一拍收尾，避开 QAbstractAnimationPrivate::setCurrentTime 栈帧内停表风险
                finish_scheduled = True
                QTimer.singleShot(0, self, _finish)
                return
            if elapsed > anim.currentTime() + 2:
                syncing = True
                try:
                    anim.setCurrentTime(elapsed)
                finally:
                    syncing = False

        anim.valueChanged.connect(_sync)
        _retain(self, anim)
        anim.finished.connect(_finish)
        deadline.timeout.connect(_finish)

        deadline.start(max(1, ms - elapsed_ms))
        anim.start(QAbstractAnimation.DeletionPolicy.KeepWhenStopped)
        if elapsed_ms >= 16 and not self._done and gen == self._anim_gen and is_alive(anim):
            syncing = True
            try:
                anim.setCurrentTime(elapsed_ms)
            finally:
                syncing = False

    def play_transition(
        self,
        ms: int = SWITCH_DURATION_MS,
        on_done: Callable[[], None] | None = None,
        *,
        started_at: float | None = None,
    ) -> None:
        """播放 200ms OutCubic 双快照叠化位移过渡。"""
        self._start_property_anim(
            b"transitionProgress",
            self._progress,
            1.0,
            ms,
            QEasingCurve.Type.OutCubic,
            on_done,
            started_at=started_at,
        )

    def fade_out(
        self,
        ms: int,
        on_done: Callable[[], None] | None = None,
        *,
        started_at: float | None = None,
    ) -> None:
        """播放无快照光带/水波覆盖层淡出（供 reveal_page 使用）。"""
        self._start_property_anim(
            b"coverOpacity",
            self._cover_opacity,
            0.0,
            ms,
            QEasingCurve.Type.OutQuad if self.origin is not None else QEasingCurve.Type.InOutSine,
            on_done,
            started_at=started_at,
        )


def cancel_reveal(stack: QWidget | None) -> None:
    """取消并清理 ``reveal_page()`` 留在容器上的覆盖层与事件过滤器。"""
    if stack is None or not is_alive(stack):
        return
    previous = getattr(stack, "_transition_cover", None)
    if previous is not None and is_alive(previous):
        stack.removeEventFilter(previous)
        previous.cancel()
        previous.hide()
        previous.deleteLater()
    stack._transition_cover = None


def reveal_page(stack, *, origin=None, reverse=False):
    """供同步切换的表单、子页使用。重复切换时只保留最后一道幕布。"""
    cancel_reveal(stack)
    if not stack.isVisible() or not _is_motion_enabled():
        return
    if stack.width() <= 0 or stack.height() <= 0:
        return
    cover = _PageCover(stack)
    cover.origin = origin
    cover.reverse = reverse
    stack._transition_cover = cover
    stack.installEventFilter(cover)

    def finish():
        if is_alive(stack):
            if is_alive(cover):
                stack.removeEventFilter(cover)
            if getattr(stack, "_transition_cover", None) is cover:
                stack._transition_cover = None
        if is_alive(cover):
            cover.cancel()
            cover.hide()
            cover.deleteLater()

    cover.show()
    cover.raise_()
    cover.fade_out(420 if origin is not None else FADE_IN_MS, finish)


class StackSwitcher(QObject):
    """纯 QPainter 双快照叠化滑入的 QStackedWidget 切换器。

    用法::

        self.switcher = StackSwitcher(self.stack)
        self.switcher.switch(2)      # 抓旧快照 → 换页抓新快照 → 覆盖层 200ms OutCubic 过渡

    ★ 转场做法见 :class:`_PageCover`：**不动真实页面的任何 graphicsEffect 或几何**，
      全部叠化与微位移（旧页反向 ≤4px、新页滑入 ≤12px）仅在覆盖层 ``_PageCover``
      上通过纯 ``QPainter`` 绘制；目标页始终原地渲染，末帧原位撤罩，消除重光栅化抖动。

    ``_busy`` 锁防止动画中连点抢占，并保留 ``LOCK_TIMEOUT_MS=1500`` 看门狗与
    缩放/锁库/异常统一收敛接口 :meth:`conclude`。
    """

    def __init__(self, stack, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._stack = stack
        self._busy = False
        self._finishing = False
        self._clock_suspended = False
        # 用独立布尔箱体承接 destroyed 清理，避免信号槽捕获 self 形成强引用环
        self._clock_guard: list[bool] = [False]
        self._started_at: float | None = None
        self.last_prepare_ms: float = 0.0
        self.last_transition_ms: float = 0.0
        #: 这一趟要切到哪一页。看门狗与外部收敛靠它把转场直接做完。
        self._pending: int | None = None
        #: 单调递增切页请求 ID，防止同步/异步重入切往同目标时旧请求冒充新请求
        self._req_seq: int = 0
        self._current_req_id: int | None = None
        #: 正在绘制的过渡覆盖层（同时最多一块）
        self._cover: _PageCover | None = None
        #: 切换完成后回调（主窗口用来同步侧栏选中态，每次成功切换仅通知一次）
        self._on_switched: Callable[[int], None] | None = None
        #: 看门狗：锁忘了放开时兜底
        self._watchdog = QTimer(self)
        self._watchdog.setSingleShot(True)
        self._watchdog.timeout.connect(self._force_finish)
        # 窗口/内容区缩放时立即落位并销毁旧尺寸快照
        stack.installEventFilter(self)
        clock_guard = self._clock_guard
        self.destroyed.connect(lambda _obj=None, guard=clock_guard: _cleanup_clock_guard(guard))

    # ------------------------------------------------------------------ 覆盖层
    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt 命名
        if obj is self._stack and event.type() == QEvent.Type.Resize:
            if self._busy:
                if not self._finishing:
                    self._finish_now("内容区尺寸变化", log=False)
            elif self._cover is not None and is_alive(self._cover):
                self._cover.setGeometry(self._stack.rect())
        return False

    def _cancel_active_callbacks(self) -> None:
        """取消覆盖层与子页过渡在途动画/回调，等待落页后再销毁覆盖层。"""
        cover = self._cover
        if cover is not None and is_alive(cover):
            cover.cancel_callbacks()
        if is_alive(self._stack):
            reveal = getattr(self._stack, "_transition_cover", None)
            if reveal is not None and is_alive(reveal):
                reveal.cancel_callbacks()

    def _drop_cover(self) -> None:
        """收掉过渡覆盖层并销毁其离屏快照。

        ★ 用 ``deleteLater`` 延迟销毁，避开在动画信号栈帧内同步析构。
        """
        cover = self._cover
        self._cover = None
        if cover is not None and is_alive(cover):
            cover.cancel()
            cover.hide()
            cover.deleteLater()
        if is_alive(self._stack):
            for child in self._stack.children():
                if (
                    isinstance(child, _PageCover)
                    and child is not cover
                    and child.req_id > 0
                    and child.req_id != self._current_req_id
                    and is_alive(child)
                ):
                    child.cancel()
                    child.hide()
                    child.deleteLater()

    def _next_req_id(self) -> int:
        self._req_seq += 1
        return self._req_seq

    def _is_cover_request_valid(self, req_id: int) -> bool:
        """校验过渡覆盖层是否仍归属于当前有效切页请求。"""
        if req_id <= 0:
            return False
        return (
            self._busy
            and not self._finishing
            and self._current_req_id == req_id
            and is_alive(self._stack)
            and self._cover is not None
            and is_alive(self._cover)
            and self._cover.req_id == req_id
        )

    def _can_animate(self) -> bool:
        return (
            is_alive(self._stack)
            and self._stack.isVisible()
            and self._stack.width() > 0
            and self._stack.height() > 0
        )

    @property
    def busy(self) -> bool:
        return self._busy

    @property
    def current(self) -> int:
        return self._stack.currentIndex()

    def on_switched(self, callback: Callable[[int], None]) -> None:
        self._on_switched = callback

    def conclude(self, reason: str = "切页外部收敛", *, log: bool = False) -> bool:
        """统一收敛在途切页（锁库/退出/异常等）：取消旧回调、落目标、毁快照、恢复时钟并解锁，仅通知一次。"""
        if not self._busy:
            self._cancel_active_callbacks()
            self._drop_cover()
            cancel_reveal(self._stack)
            self._resume_clock()
            return False
        self._finish_now(reason, log=log)
        return True

    # ------------------------------------------------------------------ 内部
    def _suspend_clock(self) -> None:
        if not self._clock_suspended:
            self._clock_suspended = True
            self._clock_guard[0] = True
            _suspend_breathing_clock_safe()

    def _resume_clock(self) -> None:
        if self._clock_suspended:
            self._clock_suspended = False
            self._clock_guard[0] = False
            _resume_breathing_clock_safe()

    def _acquire(self) -> None:
        self._busy = True
        self._suspend_clock()
        self._watchdog.start(LOCK_TIMEOUT_MS)

    def _release(self) -> None:
        self._watchdog.stop()
        self._busy = False
        self._pending = None
        self._current_req_id = None
        self._started_at = None
        self._resume_clock()

    def _force_finish(self) -> None:
        """看门狗到点：把这一次转场直接做完。"""
        self._finish_now("切页超时未完成", log=True)

    def _finish_now(self, reason: str, *, log: bool = True) -> None:
        """**把这一次转场直接做完**，而不是只把锁放开。"""
        if self._finishing:
            return
        self._finishing = True
        valid_index = False
        index: int | None = None
        try:
            self._watchdog.stop()
            index = self._pending
            if not self._busy:  # pragma: no cover - _release 已经停了定时器
                self._current_req_id = None
                self._cancel_active_callbacks()
                self._drop_cover()
                cancel_reveal(self._stack)
                self._resume_clock()
                return
            if log:
                print(
                    f"[StackSwitcher] {reason}，已直接把这一页落到位"
                    f"（跳过剩余动画，index={index}）。",
                    file=sys.stderr,
                )
            self._pending = None
            self._current_req_id = None
            # 1. 取消旧回调
            self._cancel_active_callbacks()
            # 2. 落目标页
            if is_alive(self._stack):
                valid_index = index is not None and 0 <= index < self._stack.count()
                if valid_index and index is not None:
                    self._stack.setCurrentIndex(index)
                for i in range(self._stack.count()):
                    clear_effect(self._stack.widget(i))
            # 3. 销毁快照与覆盖层
            self._drop_cover()
            cancel_reveal(self._stack)
            if self._started_at is not None:
                self.last_transition_ms = (time.monotonic() - self._started_at) * 1000.0
            self._started_at = None
            # 4. 恢复呼吸时钟
            self._resume_clock()
            # 5. 置 _busy=False
            self._busy = False
        finally:
            self._finishing = False
        # 6. 仅通知一次 _land
        if valid_index and index is not None:
            self._land(index)

    def _run(self, what: str, fn: Callable[[], None], *, req_id: int | None = None) -> None:
        """跑一步转场；出错就打 traceback 并把这一页落到位，绝不静默卡死。"""
        if req_id is not None and self._current_req_id != req_id:
            return
        try:
            fn()
        except BaseException:  # noqa: BLE001 - 转场失败不能让界面卡死
            traceback.print_exc()
            if req_id is None or self._current_req_id == req_id:
                self._finish_now(f"转场步骤「{what}」失败", log=True)

    # ------------------------------------------------------------------ 切换
    def switch(self, index: int, *, animate: bool = True) -> bool:
        """切到 ``index``。返回是否真的执行了切换。

        正在动画中、或目标就是当前页 → 返回 ``False``（连点被吃掉）。
        ``animate=False`` 或关闭轻呼吸动效（减弱动效）时免抓图直接落位，仅通知一次。
        """
        if self._busy or index == self._stack.currentIndex():
            return False
        if not (0 <= index < self._stack.count()):
            return False

        old = self._stack.currentWidget()
        motion_on = animate and _is_motion_enabled() and self._can_animate()
        if not motion_on or old is None:
            self._current_req_id = None
            self._drop_cover()
            cancel_reveal(self._stack)
            self._stack.setCurrentIndex(index)
            for i in range(self._stack.count()):
                clear_effect(self._stack.widget(i))
            self._land(index)
            return True

        # ★ 受理点击即开始计时，记 pending 与唯一 req_id、加锁、暂停呼吸时钟。
        started_at = time.monotonic()
        req_id = self._next_req_id()
        self._started_at = started_at
        self._pending = index
        self._current_req_id = req_id
        self._acquire()
        try:
            if FADE_OUT_MS <= 0:
                self._run(
                    "双快照切页",
                    lambda rid=req_id: self._after_out(index, rid, started_at=started_at),
                    req_id=req_id,
                )
            else:
                fade_out(
                    old,
                    FADE_OUT_MS,
                    lambda rid=req_id: self._run(
                        "淡出旧页",
                        lambda: self._after_out(index, rid, started_at=started_at),
                        req_id=rid,
                    ),
                )
        except BaseException:  # noqa: BLE001
            traceback.print_exc()
            if self._current_req_id == req_id:
                self._finish_now("切页启动失败", log=True)
            raise
        return True

    def _is_transition_valid(self, index: int, req_id: int) -> bool:
        """核验当前切换请求是否仍在有效在途状态（未被新请求取代或 Resize/外部收敛）。"""
        return (
            req_id > 0
            and self._busy
            and not self._finishing
            and self._pending == index
            and self._current_req_id == req_id
            and is_alive(self._stack)
        )

    def _after_out(
        self,
        index: int,
        req_id: int,
        *,
        started_at: float | None = None,
    ) -> None:
        """采集旧页/新页双快照并在纯 QPainter 覆盖层内做 200ms OutCubic 过渡。"""
        if not self._is_transition_valid(index, req_id):
            return
        reverse = index < self._stack.currentIndex()
        cancel_reveal(self._stack)
        self._drop_cover()
        if not self._is_transition_valid(index, req_id):
            return

        backdrop = _resolve_stack_backdrop(self._stack)
        old_snapshot = _capture_snapshot(self._stack, backdrop)
        # 旧页快照采集（render）期间可能同步触发容器 Resize、外部收敛或同目标重入，必须核验 req_id
        if not self._is_transition_valid(index, req_id):
            return

        self._stack.setCurrentIndex(index)
        if not self._is_transition_valid(index, req_id):
            return

        target = self._stack.currentWidget()
        if target is None:  # pragma: no cover - 理论上不可达
            self._finish_now("目标页为空", log=False)
            return
        _sync_layout(target)
        # LayoutRequest 可能同步触发容器 Resize 并经 eventFilter 完成落位收尾或触发重入切页
        if not self._is_transition_valid(index, req_id):
            return

        new_snapshot = _capture_snapshot(self._stack, backdrop)
        # 目标快照采集（render）期间也可能同步触发容器 Resize 或重入，必须核验 req_id
        if not self._is_transition_valid(index, req_id):
            return

        self.last_prepare_ms = (
            (time.monotonic() - started_at) * 1000.0 if started_at is not None else 0.0
        )
        if (
            old_snapshot is None
            or new_snapshot is None
            or old_snapshot.size() != new_snapshot.size()
        ):
            self._finish_now("切页快照采集失败", log=False)
            return

        self_ref = weakref.ref(self)
        cover = _PageCover(
            self._stack,
            req_id=req_id,
            is_request_valid=lambda rid=req_id, ref=self_ref: (
                (sw := ref()) is not None and sw._is_cover_request_valid(rid)
            ),
        )
        cover.set_snapshots(old_snapshot, new_snapshot, reverse=reverse, backdrop=backdrop)
        if not self._is_transition_valid(index, req_id):
            if is_alive(cover):
                cover.cancel()
                cover.hide()
                cover.deleteLater()
            return
        self._cover = cover
        cover.show()
        cover.raise_()
        if (
            not self._is_transition_valid(index, req_id)
            or self._cover is not cover
            or not is_alive(cover)
        ):
            if self._cover is cover:
                self._drop_cover()
            elif is_alive(cover):
                cover.cancel()
                cover.hide()
                cover.deleteLater()
            return
        cover.play_transition(
            SWITCH_DURATION_MS,
            lambda rid=req_id: self._run(
                "切页过渡",
                lambda: self._after_in(index, rid),
                req_id=rid,
            ),
            started_at=started_at,
        )

    def _after_in(self, index: int, req_id: int) -> None:
        if not self._is_transition_valid(index, req_id):
            return
        self._finishing = True
        try:
            if self._started_at is not None:
                self.last_transition_ms = (time.monotonic() - self._started_at) * 1000.0
            self._drop_cover()
            self._release()
        finally:
            self._finishing = False
        self._land(index)

    def _land(self, index: int) -> None:
        if self._on_switched is not None:
            self._on_switched(index)


def make_card(parent: QWidget | None = None, *, shadow: bool = True, name: str = "Card") -> QFrame:
    """造一张标准卡片：白底 + 圆角 + 细边 +（可选）真阴影。

    ★ 挂了阴影的卡片**不要再淡入淡出** —— 一个 widget 只有一个
      ``graphicsEffect``（见 :func:`effect_of`）。要淡入淡出的是**页面容器**，
      卡片挂在它下面即可。
    """
    card = QFrame(parent)
    card.setObjectName(name)
    card.setFrameShape(QFrame.Shape.NoFrame)
    if shadow:
        apply_shadow(card)
    return card


# ---------------------------------------------------------------------------
# 顶层窗口的淡入淡出
# ---------------------------------------------------------------------------
#
# ★ 顶层窗口**不要**用 QGraphicsOpacityEffect —— 那作用于控件自身的绘制，
#   对一个独立窗口来说合成结果依平台而定（Windows 上经常整个窗口不刷新）。
#   窗口级的淡入淡出要用 windowOpacity，它直接改窗口的图层透明度。


def window_fade(
    window: QWidget,
    start: float,
    end: float,
    ms: int,
    on_done: Callable[[], None] | None = None,
) -> None:
    """改 ``windowOpacity`` 做窗口级淡入淡出。

    ★★ **连接顺序是这一个函数的命门，改动前先读这段** ★★

    ``_retain`` 必须**先调**，``anim.finished.connect(...)`` 必须**后接**。
    因为 ``_retain`` 连进去的 ``_drop`` 要当第一个槽：

    ``on_done`` 的典型工作就是"这个窗口没用了，起下一个" ——
    欢迎页淡出 → ``AppFlow._after_welcome`` 把欢迎页引用丢掉 → 窗口当场析构。
    而动画的 parent 就是这个窗口，**窗口一没动画也跟着没**。
    要是 ``_drop`` 排在 ``on_done`` 后面，Qt 走完 ``on_done`` 接着就会在
    一个已经释放的对象上调 ``deleteLater()``：

        **整个进程 0xC0000409 直接消失，stdout/stderr 一个字都不打。**

    打包成 ``--windowed`` 的 exe 之后，用户看到的就是
    「开屏 → 打个招呼 → 没了，点任务栏也没反应」。
    实测复现并靠逐层 trace 定位到这一行（见 `%TEMP%\\tl_boot_trace.py`）。

    ⚠️ **光把 `_drop` 排到前面还不够**（试过，照样崩）：Qt 发完 ``finished``
    之后 ``QAbstractAnimationPrivate::setState`` **还要继续用这个动画对象**
    （注销统一计时器、按 deleteWhenStopped 决定删不删）。窗口一析构、
    parent 在它上面的动画跟着没，栈上那句话就踩空了。

    所以 ``on_done`` 一律**延后一拍**再调：等这一轮事件循环走完，
    动画彻底收工，谁来销毁窗口都安全。

    ★ 用 ``QTimer.singleShot(0, window, on_done)`` 的 **context 重载**：
    窗口先一步没了的话，这一次回调会被自动跳过，不会去碰一个死对象。
    """
    window.setWindowOpacity(start)
    anim = QPropertyAnimation(window, b"windowOpacity", window)
    anim.setDuration(ms)
    anim.setStartValue(start)
    anim.setEndValue(end)
    anim.setEasingCurve(
        QEasingCurve.Type.OutCubic if end > start else QEasingCurve.Type.InCubic
    )
    # ★ _retain 必须在 connect 之前 —— 它连的 _drop 要当 finished 上的第一个槽
    _retain(window, anim)
    if on_done is not None:
        anim.finished.connect(
            lambda: QTimer.singleShot(0, window, on_done)
        )
    anim.start(QAbstractAnimation.DeletionPolicy.KeepWhenStopped)


def window_fade_in(window: QWidget, ms: int = FADE_IN_MS, on_done: Callable[[], None] | None = None) -> None:
    """窗口 0 → 1 淡入（先 show 再淡入由调用方负责）。"""
    window_fade(window, 0.0, 1.0, ms, on_done)


def window_fade_out(window: QWidget, ms: int = FADE_OUT_MS, on_done: Callable[[], None] | None = None) -> None:
    """窗口 1 → 0 淡出，``finished`` 里调 ``on_done``（通常在里面 hide + 起下一个窗）。"""
    window_fade(window, window.windowOpacity(), 0.0, ms, on_done)
