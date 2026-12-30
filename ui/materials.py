"""朝夕工作台 · 晨雾高级材质与低开销呼吸动效引擎。

设计原则
--------
1. **import 零副作用**：导入本模块不会创建 QTimer、不会访问注册表、
   也不会在登录前同步读写磁盘配置。
2. **零 graphicsEffect 占用**：所有材质高光、呼吸光斑、光点与鼠标跟随微光
   全部采用 QPainter 自绘或透明无交互覆盖层实现，严禁使用
   ``QGraphicsOpacityEffect``，与卡片阴影（``QGraphicsDropShadowEffect``）
   及 ``StackSwitcher`` 切页幕布完全共存、零冲突。
3. **低开销共享时钟**：全局最多存在一个低频 ``QTimer``（约 20fps），
   仅在 ``QApplication`` 就绪且至少有一个可见订阅者时才启动；
   切页隐藏、窗口失焦、设置关闭或 ``offscreen`` 离屏测试环境自动停转。
4. **贴边圆角同步**：无边框贴边容器实时响应 ``tlMaximized="true"`` 属性，
   最大化时自动取消圆角，与 :mod:`ui.frameless` 保持一致。
"""

from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import QAbstractScrollArea, QApplication, QFrame, QPlainTextEdit, QTextEdit, QWidget

from ui.tokens import (
    BREATHING_INTERVAL_MS,
    BREATHING_PERIOD_MS,
    COLOR_AMBIENT_DAWN_GOLD,
    COLOR_AMBIENT_MIST_BLUE,
    COLOR_AMBIENT_NAVY_DEEP,
    COLOR_AMBIENT_NAVY_MID,
    COLOR_DANGER,
    COLOR_GLASS_BORDER,
    COLOR_GLASS_SURFACE,
    COLOR_GLASS_TINT,
    COLOR_INK,
    COLOR_INK_SUBTLE,
    COLOR_PRIMARY,
    COLOR_STREAM_FOG,
    COLOR_SUCCESS,
    COLOR_WARNING,
    STREAM_CLARITY_DURATION_MS,
    STREAM_CLARITY_INTERVAL_MS,
)

__all__ = [
    "AMBIENT_KEY",
    "AppearancePrefs",
    "AmbientSurfaceFrame",
    "BREATHING_KEY",
    "BreathingClock",
    "BreathingIndicator",
    "DEFAULT_STATIC_PHASE",
    "REVEAL_FRAME_INTERVAL_MS",
    "RevealHighlightFilter",
    "STATE_ENV",
    "StreamingClarityController",
    "appearance_prefs",
    "attach_streaming_clarity",
    "breathing_clock",
    "install_reveal",
    "is_ambient_enabled",
    "is_breathing_clock_suspended",
    "is_breathing_enabled",
    "load_appearance_prefs",
    "make_glass_card",
    "make_page_hero",
    "plain_tooltip",
    "reset_materials_runtime_for_tests",
    "resume_breathing_clock",
    "save_appearance_prefs",
    "set_appearance_prefs",
    "suspend_breathing_clock",
    "sync_appearance_from_disk",
    "ui_state_path",
]

#: 与 ui/review_dialog.py 共享同一个本地 INI 文件（绝不写注册表）
_STATE_FILE_NAME = "ui_state.ini"
STATE_ENV = "TL_UI_STATE"

#: QSettings 键名（显式 IniFormat）
AMBIENT_KEY = "appearance/ambient_materials"
INTRO_KEY = "appearance/startup_animation"
BREATHING_KEY = "appearance/breathing_motion"

#: 静止态默认相位（在关闭动效、失焦、隐藏或离屏时保持柔和层次）
DEFAULT_STATIC_PHASE: float = 0.38

#: 离屏/无头测试平台名
_HEADLESS_PLATFORMS = frozenset({"offscreen", "minimal", "minimalegl"})


def _is_alive(obj: object) -> bool:
    """检查 PySide6 对象底层 C++ 实例是否仍有效。"""
    try:
        import shiboken6

        return bool(shiboken6.isValid(obj))
    except Exception:  # noqa: BLE001
        return True


def _is_widget_effectively_visible(widget: QWidget) -> bool:
    """判断订阅控件是否真正处于可见、非最小化且未完全离屏状态。"""
    if not _is_alive(widget):
        return False
    if not widget.isVisible():
        return False
    if widget.width() <= 0 or widget.height() <= 0:
        return False
    top = widget.window()
    if top is not None and _is_alive(top):
        if not top.isVisible() or top.isMinimized():
            return False
        if bool(top.windowState() & Qt.WindowState.WindowMinimized):
            return False
    # 若控件位于滚动区域内且已完全滚出可视视口，视为离屏不再触发重绘
    parent = widget.parentWidget()
    while parent is not None and _is_alive(parent):
        if isinstance(parent, QAbstractScrollArea):
            vp = parent.viewport()
            if vp is not None and _is_alive(vp):
                if not vp.isVisible() or vp.width() <= 0 or vp.height() <= 0:
                    return False
                tl = widget.mapTo(vp, widget.rect().topLeft())
                mapped = widget.rect().translated(tl - widget.rect().topLeft())
                if not vp.rect().intersects(mapped):
                    return False
        parent = parent.parentWidget()
    return True


def _parse_bool(value: object, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return default


@dataclass(frozen=True)
class AppearancePrefs:
    """前端材质与动效外观偏好。"""

    ambient_materials: bool = True
    breathing_motion: bool = True
    startup_animation: bool = True


_current_prefs: AppearancePrefs = AppearancePrefs()
_clock_singleton: BreathingClock | None = None
_clock_suspend_depth: int = 0
_surface_registry: list[QWidget] = []


def ui_state_path(root: str | Path | None = None) -> Path:
    """返回本地外观状态文件路径：``<数据根>/ui_state.ini``。

    优先尊重 ``TL_UI_STATE`` 环境变量（便于测试隔离），其次使用显式 ``root``，
    最后回退至 :func:`core.crypto_store.default_root`。只返回路径，不写磁盘。
    """
    override = os.environ.get(STATE_ENV)
    if override:
        return Path(override)
    if root is not None:
        return Path(root) / _STATE_FILE_NAME
    try:
        from core.crypto_store import default_root

        base = Path(default_root())
    except Exception:  # noqa: BLE001
        base = Path.home() / "AppData" / "Local" / "SGMS"
    return base / _STATE_FILE_NAME


def _ini_settings(root: str | Path | None = None) -> QSettings:
    """显式 IniFormat 的 QSettings，绝不触碰 Windows 注册表。"""
    return QSettings(str(ui_state_path(root)), QSettings.Format.IniFormat)


def load_appearance_prefs(root: str | Path | None = None) -> AppearancePrefs:
    """从 ``ui_state.ini`` 读取外观开关；文件不存在时返回默认值。"""
    path = ui_state_path(root)
    if not path.exists():
        return AppearancePrefs()
    try:
        settings = _ini_settings(root)
        ambient = _parse_bool(settings.value(AMBIENT_KEY, True), default=True)
        breathing = _parse_bool(settings.value(BREATHING_KEY, True), default=True)
        intro = _parse_bool(settings.value(INTRO_KEY, True), default=True)
        return AppearancePrefs(ambient, breathing, intro)
    except Exception:  # noqa: BLE001
        return AppearancePrefs()


def save_appearance_prefs(
    prefs: AppearancePrefs,
    root: str | Path | None = None,
) -> Path:
    """将外观开关持久化到 ``ui_state.ini``（显式 IniFormat）。"""
    path = ui_state_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    settings = _ini_settings(root)
    settings.setValue(AMBIENT_KEY, "true" if prefs.ambient_materials else "false")
    settings.setValue(INTRO_KEY, "true" if prefs.startup_animation else "false")
    settings.setValue(BREATHING_KEY, "true" if prefs.breathing_motion else "false")
    settings.sync()
    return path


def appearance_prefs() -> AppearancePrefs:
    """返回当前内存态的外观开关（不触发磁盘 IO）。"""
    return _current_prefs


def is_ambient_enabled() -> bool:
    """当前是否启用晨雾材质与微光高光。"""
    return _current_prefs.ambient_materials


def is_breathing_enabled() -> bool:
    """当前是否启用轻呼吸动效。"""
    return _current_prefs.breathing_motion


def _notify_surfaces() -> None:
    """广播偏好变化，触发已注册材质容器和共享时钟同步刷新。"""
    alive: list[QWidget] = []
    for widget in _surface_registry:
        if _is_alive(widget):
            alive.append(widget)
            if _is_widget_effectively_visible(widget):
                widget.update()
    _surface_registry[:] = alive

    if _clock_singleton is not None and _is_alive(_clock_singleton):
        _clock_singleton.set_enabled(_current_prefs.breathing_motion)


def _register_surface(widget: QWidget) -> None:
    if widget not in _surface_registry:
        _surface_registry.append(widget)
        widget.destroyed.connect(lambda _obj=None, w=widget: _unregister_surface(w))


def _unregister_surface(widget: QWidget) -> None:
    try:
        _surface_registry.remove(widget)
    except ValueError:
        pass


def sync_appearance_from_disk(root: str | Path | None = None) -> AppearancePrefs:
    """从 ``ui_state.ini`` 同步外观开关到运行时并刷新界面。"""
    global _current_prefs
    _current_prefs = load_appearance_prefs(root)
    _notify_surfaces()
    return _current_prefs


def set_appearance_prefs(
    *,
    ambient_materials: bool | None = None,
    breathing_motion: bool | None = None,
    startup_animation: bool | None = None,
    root: str | Path | None = None,
    persist: bool = True,
) -> AppearancePrefs:
    """更新外观开关，按需持久化，并即时通知全局时钟与材质表面。"""
    global _current_prefs
    next_ambient = (
        _current_prefs.ambient_materials
        if ambient_materials is None
        else bool(ambient_materials)
    )
    next_breathing = (
        _current_prefs.breathing_motion
        if breathing_motion is None
        else bool(breathing_motion)
    )
    _current_prefs = AppearancePrefs(
        ambient_materials=next_ambient,
        breathing_motion=next_breathing,
        startup_animation=(_current_prefs.startup_animation if startup_animation is None
                           else bool(startup_animation)),
    )
    if persist:
        save_appearance_prefs(_current_prefs, root)
    _notify_surfaces()
    return _current_prefs


def reset_materials_runtime_for_tests() -> None:
    """重置模块内运行态（仅用于自动化测试清理，不进产品路径）。"""
    global _current_prefs, _clock_singleton, _clock_suspend_depth
    if _clock_singleton is not None and _is_alive(_clock_singleton):
        _clock_singleton.stop()
        _clock_singleton.deleteLater()
    _clock_singleton = None
    _clock_suspend_depth = 0
    _surface_registry.clear()
    _current_prefs = AppearancePrefs()


# ---------------------------------------------------------------------------
# 全局共享低频呼吸时钟
# ---------------------------------------------------------------------------


class BreathingClock(QObject):
    """全局共享低频呼吸时钟。

    - 单一 ``QTimer``（默认 48ms 间隔，6.4s 完整正弦周期）。
    - 自动监听订阅控件的 ``Show`` / ``Hide`` / ``Destroy`` 以及
      ``QApplication.applicationStateChanged``。
    - 以下任意条件成立时自动停转：
      1. 动效开关关闭；
      2. 无任何可见订阅者；
      3. 应用失焦或最小化；
      4. 运行在 ``offscreen`` / ``minimal`` 离屏平台（除非显式放行）。
    """

    ticked = Signal(float)

    def __init__(
        self,
        *,
        interval_ms: int = BREATHING_INTERVAL_MS,
        period_ms: int = BREATHING_PERIOD_MS,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._interval_ms = max(24, int(interval_ms))
        self._period_s = max(1.0, float(period_ms) / 1000.0)
        self._enabled: bool = _current_prefs.breathing_motion
        self._allow_offscreen: bool = False
        self._pause_depth: int = 0
        self._phase: float = DEFAULT_STATIC_PHASE
        self._elapsed_s: float = 0.0
        self._last_mono: float | None = None
        self._subscribers: dict[int, tuple[QWidget, Callable[[float], None]]] = {}
        self._watched_windows: dict[int, QWidget] = {}
        self._timer: QTimer | None = None

        app = QApplication.instance()
        if app is not None:
            app.applicationStateChanged.connect(self._on_app_state_changed)
            app.aboutToQuit.connect(self.stop)

    # ------------------------------------------------------------ 属性与状态
    @property
    def phase(self) -> float:
        """当前平滑呼吸相位，范围 ``[0.0, 1.0]``。"""
        return self._phase

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def allow_offscreen(self) -> bool:
        return self._allow_offscreen

    @allow_offscreen.setter
    def allow_offscreen(self, value: bool) -> None:
        self._allow_offscreen = bool(value)
        self.reconcile()

    @property
    def is_running(self) -> bool:
        return bool(self._timer is not None and _is_alive(self._timer) and self._timer.isActive())

    @property
    def is_suspended(self) -> bool:
        return self._pause_depth > 0 or _clock_suspend_depth > 0

    def suspend(self) -> None:
        """临时暂停呼吸时钟（支持引用计数嵌套，用于切页转场期间避让重绘）。"""
        self._pause_depth += 1
        self.reconcile()

    def resume(self) -> None:
        """配对恢复呼吸时钟，并在条件满足时重新启动定时器。"""
        if self._pause_depth > 0:
            self._pause_depth -= 1
        self.reconcile()

    @property
    def subscriber_count(self) -> int:
        self._prune_dead()
        return len(self._subscribers)

    @property
    def visible_subscriber_count(self) -> int:
        self._prune_dead()
        return sum(1 for widget, _ in self._subscribers.values() if _is_widget_effectively_visible(widget))

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if not self._enabled:
            self._phase = DEFAULT_STATIC_PHASE
        self.reconcile()
        self._broadcast(force=True)

    def stop(self) -> None:
        """强制停止内部定时器。"""
        if self._timer is not None and _is_alive(self._timer) and self._timer.isActive():
            self._timer.stop()
        self._last_mono = None

    # ------------------------------------------------------------ 订阅管理
    def _watch_top_window(self, widget: QWidget) -> None:
        top = widget.window()
        if top is None or top is widget or not _is_alive(top):
            return
        wkey = id(top)
        if wkey not in self._watched_windows:
            top.installEventFilter(self)
            top.destroyed.connect(lambda _obj=None, k=wkey: self._watched_windows.pop(k, None))
            self._watched_windows[wkey] = top

    def register(self, widget: QWidget, callback: Callable[[float], None]) -> None:
        """注册一个随呼吸相位重绘的控件。"""
        if not _is_alive(widget):
            return
        key = id(widget)
        if key not in self._subscribers:
            widget.installEventFilter(self)
            widget.destroyed.connect(lambda _obj=None, k=key: self._remove_key(k))
        self._subscribers[key] = (widget, callback)
        self._watch_top_window(widget)
        self.reconcile()

    def unregister(self, widget: QWidget) -> None:
        """注销订阅控件。"""
        key = id(widget)
        if _is_alive(widget):
            try:
                widget.removeEventFilter(self)
            except RuntimeError:
                pass
        self._remove_key(key)

    def _remove_key(self, key: int) -> None:
        if key in self._subscribers:
            self._subscribers.pop(key, None)
            self.reconcile()

    def _prune_dead(self) -> None:
        dead = [k for k, (w, _) in self._subscribers.items() if not _is_alive(w)]
        for key in dead:
            self._subscribers.pop(key, None)
        dead_win = [k for k, w in self._watched_windows.items() if not _is_alive(w)]
        for key in dead_win:
            self._watched_windows.pop(key, None)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        etype = event.type()
        if etype in (
            QEvent.Type.Show,
            QEvent.Type.Hide,
            QEvent.Type.ShowToParent,
            QEvent.Type.HideToParent,
            QEvent.Type.WindowStateChange,
        ):
            if isinstance(obj, QWidget) and id(obj) in self._subscribers:
                self._watch_top_window(obj)
            self.reconcile()
        return False

    def _on_app_state_changed(self, _state: Qt.ApplicationState) -> None:
        self.reconcile()

    # ------------------------------------------------------------ 启停判定
    def _should_run(self) -> bool:
        if not self._enabled or self.is_suspended:
            return False
        app = QApplication.instance()
        if app is None:
            return False
        platform = (app.platformName() or "").strip().lower()
        if platform in _HEADLESS_PLATFORMS and not self._allow_offscreen:
            return False
        if not self._allow_offscreen and app.applicationState() != Qt.ApplicationState.ApplicationActive:
            return False
        return self.visible_subscriber_count > 0

    def reconcile(self) -> None:
        """根据当前可见性、焦点状态与平台环境决定启停计时器。"""
        if self._should_run():
            if self._timer is None or not _is_alive(self._timer):
                self._timer = QTimer(self)
                self._timer.setInterval(self._interval_ms)
                self._timer.setTimerType(Qt.TimerType.CoarseTimer)
                self._timer.timeout.connect(self._on_tick)
            if not self._timer.isActive():
                self._last_mono = time.monotonic()
                self._timer.start()
        else:
            self.stop()

    def _on_tick(self) -> None:
        if not self._should_run():
            self.stop()
            return
        now = time.monotonic()
        delta = 0.0 if self._last_mono is None else max(0.0, min(0.25, now - self._last_mono))
        self._last_mono = now
        self._advance(delta)

    def step_for_test(self, delta_ms: float) -> float:
        """仅用于单元测试推进相位，不依赖墙钟等待。"""
        self._advance(max(0.0, float(delta_ms)) / 1000.0)
        return self._phase

    def _advance(self, delta_s: float) -> None:
        self._elapsed_s = (self._elapsed_s + delta_s) % self._period_s
        angle = 2.0 * math.pi * (self._elapsed_s / self._period_s)
        self._phase = 0.5 - 0.5 * math.cos(angle)
        self._broadcast()

    def _broadcast(self, *, force: bool = False) -> None:
        self._prune_dead()
        if self.is_suspended and not force:
            return
        phase = self._phase
        self.ticked.emit(phase)
        for widget, callback in list(self._subscribers.values()):
            if _is_widget_effectively_visible(widget):
                callback(phase)


def breathing_clock(*, create: bool = True) -> BreathingClock | None:
    """获取全局共享呼吸时钟。

    只有在 ``QApplication`` 已经存在且 ``create=True`` 时才会懒创建实例，
    确保模块 import 阶段绝对零副作用。
    """
    global _clock_singleton
    if _clock_singleton is not None and _is_alive(_clock_singleton):
        return _clock_singleton
    _clock_singleton = None
    if not create or QApplication.instance() is None:
        return None
    _clock_singleton = BreathingClock(parent=QApplication.instance())
    return _clock_singleton


def suspend_breathing_clock() -> None:
    """在切页转场等高敏感窗口期暂停全局共享呼吸时钟。

    采用引用计数，支持嵌套调用；不会主动创建 QTimer（保持 import 零副作用）。
    """
    global _clock_suspend_depth
    _clock_suspend_depth += 1
    clock = breathing_clock(create=False)
    if clock is not None:
        clock.reconcile()


def resume_breathing_clock() -> None:
    """配对恢复全局共享呼吸时钟，计数归零后按当前可见状态恢复运行。"""
    global _clock_suspend_depth
    if _clock_suspend_depth > 0:
        _clock_suspend_depth -= 1
    clock = breathing_clock(create=False)
    if clock is not None:
        clock.reconcile()


def is_breathing_clock_suspended() -> bool:
    """返回全局共享呼吸时钟当前是否处于临时暂停态。"""
    clock = breathing_clock(create=False)
    if clock is not None:
        return clock.is_suspended
    return _clock_suspend_depth > 0


# ---------------------------------------------------------------------------
# 几何辅助：四角独立圆角路径
# ---------------------------------------------------------------------------


def _rounded_rect_path(
    rect: QRectF,
    tl: float,
    tr: float,
    br: float,
    bl: float,
) -> QPainterPath:
    """构造支持四角独立半径的平滑圆角矩形路径。"""
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    max_r = min(w, h) / 2.0
    tl = max(0.0, min(tl, max_r))
    tr = max(0.0, min(tr, max_r))
    br = max(0.0, min(br, max_r))
    bl = max(0.0, min(bl, max_r))

    path = QPainterPath()
    if tl == tr == br == bl == 0.0:
        path.addRect(rect)
        return path

    path.moveTo(x + tl, y)
    path.lineTo(x + w - tr, y)
    if tr > 0:
        path.arcTo(QRectF(x + w - 2 * tr, y, 2 * tr, 2 * tr), 90.0, -90.0)
    path.lineTo(x + w, y + h - br)
    if br > 0:
        path.arcTo(QRectF(x + w - 2 * br, y + h - 2 * br, 2 * br, 2 * br), 0.0, -90.0)
    path.lineTo(x + bl, y + h)
    if bl > 0:
        path.arcTo(QRectF(x, y + h - 2 * bl, 2 * bl, 2 * bl), 270.0, -90.0)
    path.lineTo(x, y + tl)
    if tl > 0:
        path.arcTo(QRectF(x, y, 2 * tl, 2 * tl), 180.0, -90.0)
    path.closeSubpath()
    return path


# ---------------------------------------------------------------------------
# 高级材质容器：深色晨曦 / 霁蓝双核呼吸光斑 + 1px 琉璃高光边
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _SurfaceSpec:
    base_top: str
    base_bottom: str
    primary_glow: str
    primary_alpha: tuple[int, int]
    primary_anchor: tuple[float, float]
    secondary_glow: str
    secondary_alpha: tuple[int, int]
    secondary_anchor: tuple[float, float]
    corners: tuple[float, float, float, float]  # tl, tr, br, bl
    sync_maximized: bool
    right_hairline: bool = False
    top_hairline: bool = True
    is_light: bool = False
    border_color: str = ""
    subscribe_clock: bool = True


_SURFACE_VARIANTS: dict[str, _SurfaceSpec] = {
    "sidebar": _SurfaceSpec(
        base_top=COLOR_AMBIENT_NAVY_DEEP,
        base_bottom=COLOR_AMBIENT_NAVY_MID,
        primary_glow=COLOR_PRIMARY,
        primary_alpha=(28, 52),
        primary_anchor=(0.18, 0.14),
        secondary_glow=COLOR_AMBIENT_DAWN_GOLD,
        secondary_alpha=(10, 26),
        secondary_anchor=(0.86, 0.88),
        corners=(11.0, 0.0, 0.0, 11.0),
        sync_maximized=True,
        right_hairline=True,
        top_hairline=False,
    ),
    "masthead": _SurfaceSpec(
        base_top="#0E2038",
        base_bottom="#193858",
        primary_glow=COLOR_AMBIENT_MIST_BLUE,
        primary_alpha=(26, 52),
        primary_anchor=(0.14, 0.18),
        secondary_glow=COLOR_AMBIENT_DAWN_GOLD,
        secondary_alpha=(24, 54),
        secondary_anchor=(0.88, 0.82),
        corners=(14.0, 14.0, 14.0, 14.0),
        sync_maximized=False,
        right_hairline=False,
        top_hairline=True,
    ),
    "ai_banner": _SurfaceSpec(
        base_top="#0F213B",
        base_bottom="#1B3B62",
        primary_glow=COLOR_AMBIENT_MIST_BLUE,
        primary_alpha=(32, 64),
        primary_anchor=(0.15, 0.20),
        secondary_glow=COLOR_AMBIENT_DAWN_GOLD,
        secondary_alpha=(24, 56),
        secondary_anchor=(0.88, 0.82),
        corners=(14.0, 14.0, 14.0, 14.0),
        sync_maximized=False,
        right_hairline=False,
        top_hairline=True,
    ),
    "login_brand": _SurfaceSpec(
        base_top="#15243A",
        base_bottom=COLOR_AMBIENT_NAVY_MID,
        primary_glow=COLOR_PRIMARY,
        primary_alpha=(30, 58),
        primary_anchor=(0.20, 0.16),
        secondary_glow=COLOR_AMBIENT_DAWN_GOLD,
        secondary_alpha=(14, 34),
        secondary_anchor=(0.84, 0.86),
        corners=(0.0, 0.0, 0.0, 11.0),
        sync_maximized=True,
        right_hairline=True,
        top_hairline=False,
    ),
    "welcome": _SurfaceSpec(
        base_top="#132238",
        base_bottom="#1E2D45",
        primary_glow=COLOR_AMBIENT_MIST_BLUE,
        primary_alpha=(28, 54),
        primary_anchor=(0.16, 0.16),
        secondary_glow=COLOR_AMBIENT_DAWN_GOLD,
        secondary_alpha=(20, 44),
        secondary_anchor=(0.88, 0.84),
        corners=(16.0, 16.0, 16.0, 16.0),
        sync_maximized=False,
        right_hairline=False,
        top_hairline=True,
    ),
    "page_hero": _SurfaceSpec(
        base_top="#FFFFFF",
        base_bottom=COLOR_GLASS_TINT,
        primary_glow="#60A5FA",
        primary_alpha=(16, 36),
        primary_anchor=(0.10, 0.18),
        secondary_glow=COLOR_AMBIENT_DAWN_GOLD,
        secondary_alpha=(14, 32),
        secondary_anchor=(0.92, 0.84),
        corners=(14.0, 14.0, 14.0, 14.0),
        sync_maximized=False,
        right_hairline=False,
        top_hairline=True,
        is_light=True,
        border_color="#D7E4F3",
        subscribe_clock=True,
    ),
    "glass_card": _SurfaceSpec(
        base_top="#FFFFFF",
        base_bottom=COLOR_GLASS_SURFACE,
        primary_glow="#93C5FD",
        primary_alpha=(10, 18),
        primary_anchor=(0.12, 0.08),
        secondary_glow="#FDE68A",
        secondary_alpha=(6, 12),
        secondary_anchor=(0.90, 0.92),
        corners=(12.0, 12.0, 12.0, 12.0),
        sync_maximized=False,
        right_hairline=False,
        top_hairline=True,
        is_light=True,
        border_color=COLOR_GLASS_BORDER,
        subscribe_clock=False,
    ),
}


class AmbientSurfaceFrame(QFrame):
    """朝夕晨雾高级材质容器。

    纯 ``QPainter`` 自绘深色渐变底色、晨曦/霁蓝双核呼吸光斑与 1px 琉璃高光边：
    - 不占 ``graphicsEffect`` 槽位（外部可安全叠加 ``apply_shadow``）。
    - 自动响应 ``tlMaximized="true"`` 取消贴边圆角。
    - 当材质关闭时优雅退化为静默深色渐变底面。
    """

    def __init__(
        self,
        variant: str = "sidebar",
        *,
        object_name: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if variant not in _SURFACE_VARIANTS:
            raise ValueError(f"未知材质变体：{variant}")
        self._variant = variant
        self._spec = _SURFACE_VARIANTS[variant]
        self._phase: float = DEFAULT_STATIC_PHASE
        self._clock_bound = False
        self._cache_key: tuple | None = None
        self._cache_pixmap: QPixmap | None = None
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        if object_name:
            self.setObjectName(object_name)
        _register_surface(self)

    @property
    def variant(self) -> str:
        return self._variant

    @property
    def current_corners(self) -> tuple[float, float, float, float]:
        """返回当前生效的四角圆角半径 ``(tl, tr, br, bl)``。"""
        if self._spec.sync_maximized and self._is_maximized_prop():
            return (0.0, 0.0, 0.0, 0.0)
        return self._spec.corners

    def _is_maximized_prop(self) -> bool:
        return str(self.property("tlMaximized") or "").strip().lower() == "true"

    def _ensure_clock(self) -> None:
        if self._clock_bound or not self._spec.subscribe_clock:
            return
        clock = breathing_clock(create=True)
        if clock is not None:
            self._phase = clock.phase
            clock.register(self, self._on_phase)
            self._clock_bound = True

    def _on_phase(self, phase: float) -> None:
        if not is_ambient_enabled() or not _is_widget_effectively_visible(self):
            return
        self._phase = phase
        self.update()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._ensure_clock()
        if self._spec.subscribe_clock:
            clock = breathing_clock(create=False)
            if clock is not None:
                clock.reconcile()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        if self._spec.subscribe_clock:
            clock = breathing_clock(create=False)
            if clock is not None:
                clock.reconcile()

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.DynamicPropertyChange:
            self._cache_key = None
            self.update()
        return super().event(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        w, h = self.width(), self.height()
        if w <= 1 or h <= 1:
            return

        spec = self._spec
        ambient = is_ambient_enabled()
        breathing = bool(ambient and spec.subscribe_clock and is_breathing_enabled())
        phase = self._phase if breathing else DEFAULT_STATIC_PHASE
        corners = self.current_corners
        dpr = max(1.0, float(self.devicePixelRatioF()))
        phase_bucket = round(phase, 3) if breathing else None
        key = (w, h, round(dpr, 3), corners, ambient, phase_bucket)

        if self._cache_key != key or self._cache_pixmap is None or self._cache_pixmap.isNull():
            pw = max(1, int(round(w * dpr)))
            ph = max(1, int(round(h * dpr)))
            pix = QPixmap(pw, ph)
            pix.setDevicePixelRatio(dpr)
            pix.fill(Qt.GlobalColor.transparent)
            buf = QPainter(pix)
            self._paint_surface(buf, QRectF(0.0, 0.0, float(w), float(h)), corners, ambient, phase)
            buf.end()
            self._cache_key = key
            self._cache_pixmap = pix

        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._cache_pixmap)
        painter.end()

    def _paint_surface(
        self,
        painter: QPainter,
        rect: QRectF,
        corners: tuple[float, float, float, float],
        ambient: bool,
        phase: float,
    ) -> None:
        spec = self._spec
        tl, tr, br, bl = corners
        clip_path = _rounded_rect_path(rect, tl, tr, br, bl)

        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setClipPath(clip_path)

        # 1. 底色渐变（材质关闭时退化为沉稳纯底色）
        if ambient:
            bg = QLinearGradient(rect.topLeft(), rect.bottomRight())
            bg.setColorAt(0.0, QColor(spec.base_top))
            bg.setColorAt(1.0, QColor(spec.base_bottom))
            painter.fillPath(clip_path, bg)
        else:
            painter.fillPath(clip_path, QColor("#FFFFFF" if spec.is_light else spec.base_top))

        if ambient:
            w, h = rect.width(), rect.height()

            # 2. 主核霁蓝光斑（轻微呼吸漂移 + 透明度脉动）
            dx1 = (phase - 0.5) * min(26.0, w * 0.06)
            dy1 = (0.5 - phase) * min(18.0, h * 0.05)
            cx1 = rect.left() + w * spec.primary_anchor[0] + dx1
            cy1 = rect.top() + h * spec.primary_anchor[1] + dy1
            r1 = max(w, h) * (0.62 + 0.08 * phase)
            a1 = int(spec.primary_alpha[0] + (spec.primary_alpha[1] - spec.primary_alpha[0]) * phase)
            g1 = QRadialGradient(QPointF(cx1, cy1), max(24.0, r1))
            c1 = QColor(spec.primary_glow)
            c1.setAlpha(a1)
            c1_mid = QColor(spec.primary_glow)
            c1_mid.setAlpha(a1 // 3)
            c1_end = QColor(spec.primary_glow)
            c1_end.setAlpha(0)
            g1.setColorAt(0.0, c1)
            g1.setColorAt(0.55, c1_mid)
            g1.setColorAt(1.0, c1_end)
            painter.fillRect(rect, g1)

            # 3. 副核晨曦暖金光斑（反相位呼应，营造朝夕交汇感）
            inv_phase = 1.0 - phase
            dx2 = (inv_phase - 0.5) * min(22.0, w * 0.05)
            dy2 = (phase - 0.5) * min(16.0, h * 0.04)
            cx2 = rect.left() + w * spec.secondary_anchor[0] + dx2
            cy2 = rect.top() + h * spec.secondary_anchor[1] + dy2
            r2 = max(w, h) * (0.52 + 0.07 * inv_phase)
            a2 = int(spec.secondary_alpha[0] + (spec.secondary_alpha[1] - spec.secondary_alpha[0]) * inv_phase)
            g2 = QRadialGradient(QPointF(cx2, cy2), max(24.0, r2))
            c2 = QColor(spec.secondary_glow)
            c2.setAlpha(a2)
            c2_end = QColor(spec.secondary_glow)
            c2_end.setAlpha(0)
            g2.setColorAt(0.0, c2)
            g2.setColorAt(1.0, c2_end)
            painter.fillRect(rect, g2)

            # 4. 晨雾微尘玻璃感：顶部极淡清透反光层
            sheen = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.top() + min(120.0, h * 0.42)))
            sheen.setColorAt(0.0, QColor(255, 255, 255, 115 if spec.is_light else 16))
            sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.fillRect(rect, sheen)

            # 5. 1px 琉璃内高光描边
            inner_rect = rect.adjusted(0.5, 0.5, -0.5, -0.5)
            inner_path = _rounded_rect_path(
                inner_rect,
                max(0.0, tl - 0.5),
                max(0.0, tr - 0.5),
                max(0.0, br - 0.5),
                max(0.0, bl - 0.5),
            )
            if spec.top_hairline and not spec.is_light:
                edge_grad = QLinearGradient(inner_rect.topLeft(), inner_rect.bottomRight())
                edge_grad.setColorAt(0.0, QColor(255, 255, 255, 42))
                edge_grad.setColorAt(0.5, QColor(147, 197, 253, 24))
                edge_grad.setColorAt(1.0, QColor(255, 191, 112, 32))
                painter.setPen(QPen(edge_grad, 1.0))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(inner_path)
            elif spec.top_hairline and spec.is_light:
                # 浅色琉璃卡片：顶部 1px 晨曦亮线 + 细腻冷蓝外框
                top_line = QLinearGradient(inner_rect.topLeft(), inner_rect.topRight())
                top_line.setColorAt(0.0, QColor(255, 255, 255, 210))
                top_line.setColorAt(0.5, QColor(219, 234, 254, 150))
                top_line.setColorAt(1.0, QColor(255, 244, 224, 180))
                painter.setPen(QPen(top_line, 1.0))
                painter.drawLine(
                    QPointF(inner_rect.left() + tl, inner_rect.top() + 0.5),
                    QPointF(inner_rect.right() - tr, inner_rect.top() + 0.5),
                )

            if spec.right_hairline:
                hair = QLinearGradient(rect.topRight(), rect.bottomRight())
                hair.setColorAt(0.0, QColor(148, 163, 184, 18))
                hair.setColorAt(0.35, QColor(191, 219, 254, 48))
                hair.setColorAt(0.85, QColor(255, 191, 112, 30))
                hair.setColorAt(1.0, QColor(148, 163, 184, 14))
                painter.setPen(QPen(hair, 1.0))
                painter.drawLine(
                    QPointF(rect.right() - 0.5, rect.top() + 8.0),
                    QPointF(rect.right() - 0.5, rect.bottom() - 8.0),
                )

        # 浅色玻璃卡片与页头始终绘制 1px 边框，确保在浅灰底上轮廓清晰
        if spec.border_color:
            border_rect = rect.adjusted(0.5, 0.5, -0.5, -0.5)
            border_path = _rounded_rect_path(
                border_rect,
                max(0.0, tl - 0.5),
                max(0.0, tr - 0.5),
                max(0.0, br - 0.5),
                max(0.0, bl - 0.5),
            )
            painter.setPen(QPen(QColor(spec.border_color), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(border_path)


def make_glass_card(
    *,
    object_name: str = "GlassCard",
    reveal: bool = True,
    tone: str = "primary",
    radius: float = 12.0,
    parent: QWidget | None = None,
) -> AmbientSurfaceFrame:
    """构建晨雾琉璃高级材质卡片，可选挂载鼠标微光跟随。"""
    card = AmbientSurfaceFrame("glass_card", object_name=object_name, parent=parent)
    if reveal:
        install_reveal(card, radius=radius, tone=tone)
    return card


def make_page_hero(
    *,
    object_name: str = "PageHero",
    parent: QWidget | None = None,
) -> AmbientSurfaceFrame:
    """构建工作台通用浅色晨雾呼吸页头横幅。"""
    return AmbientSurfaceFrame("page_hero", object_name=object_name, parent=parent)


# ---------------------------------------------------------------------------
# 卡片鼠标微光跟随（Fluent Reveal Highlight，零 graphicsEffect 占用）
# ---------------------------------------------------------------------------


#: 鼠标微光跟随帧率上限（16ms ≈ 60fps），避免高回报率鼠标引发高频重绘
REVEAL_FRAME_INTERVAL_MS: int = 16

#: 鼠标微光径向光斑最大扩散半径（像素），在大卡片上保证局部脏矩形远小于整块面积
REVEAL_MAX_SPREAD: float = 180.0

#: 忽略小于该距离（像素）的微颤位移，避免亚像素抖动反复触发局部重绘
_REVEAL_MIN_MOVE_PX: float = 0.75


_REVEAL_TONES: dict[str, tuple[str, str]] = {
    "primary": (COLOR_PRIMARY, "#93C5FD"),
    "verification": ("#10B981", "#6EE7B7"),
    "amber": (COLOR_AMBIENT_DAWN_GOLD, "#FDE68A"),
}


class _RevealOverlay(QWidget):
    """覆盖在卡片之上的零交互透明绘制层（局部脏矩形 + 60fps 节流 + 空闲隐藏）。"""

    def __init__(self, host: QWidget, *, radius: float, tone: str) -> None:
        super().__init__(host)
        self._radius = float(radius)
        self._accent, self._halo = _REVEAL_TONES.get(tone, _REVEAL_TONES["primary"])
        self._cursor: QPointF | None = None
        self._pending_pos: QPointF | None = None
        self._has_pending: bool = False
        self._last_commit_mono: float = 0.0
        self._throttle_timer: QTimer | None = None
        self.setObjectName("RevealOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setGeometry(host.rect())
        # 默认隐藏：无鼠标悬停时不进入合成树，避免兄弟控件或时钟重绘时拖带整块空重绘
        self.hide()

    @property
    def cursor_pos(self) -> QPointF | None:
        return self._pending_pos if self._has_pending else self._cursor

    @property
    def rendered_cursor_pos(self) -> QPointF | None:
        return self._cursor

    def _spread_radius(self) -> float:
        w = float(self.width())
        h = float(self.height())
        return min(REVEAL_MAX_SPREAD, max(110.0, min(w, h) * 0.85))

    def _spot_rect(self, pos: QPointF | None) -> QRect:
        """返回以 ``pos`` 为中心的微光与边框流光完整外接矩形（已裁剪至控件边界）。"""
        if pos is None:
            return QRect()
        bounds = self.rect()
        if bounds.isEmpty():
            return QRect()
        pad = int(math.ceil(self._spread_radius())) + 4
        left = int(math.floor(pos.x())) - pad
        top = int(math.floor(pos.y())) - pad
        span = pad * 2 + 2
        return QRect(left, top, span, span).intersected(bounds)

    def _stop_throttle(self) -> None:
        self._has_pending = False
        self._pending_pos = None
        if self._throttle_timer is not None and _is_alive(self._throttle_timer) and self._throttle_timer.isActive():
            self._throttle_timer.stop()

    def _ensure_throttle_timer(self) -> QTimer:
        if self._throttle_timer is None or not _is_alive(self._throttle_timer):
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._flush_pending)
            self._throttle_timer = timer
        return self._throttle_timer

    def _flush_pending(self) -> None:
        if not self._has_pending:
            return
        pos = self._pending_pos
        self._has_pending = False
        self._pending_pos = None
        self._commit_cursor(pos)

    def _commit_cursor(self, pos: QPointF | None) -> None:
        old_pos = self._cursor
        if pos is None:
            if old_pos is None:
                if not self.isHidden():
                    self.hide()
                return
            dirty = self._spot_rect(old_pos)
            self._cursor = None
            self._last_commit_mono = time.monotonic()
            if not self.isHidden():
                if not dirty.isEmpty():
                    self.update(dirty)
                self.hide()
            return

        if old_pos is not None:
            if math.hypot(pos.x() - old_pos.x(), pos.y() - old_pos.y()) < _REVEAL_MIN_MOVE_PX:
                return

        old_rect = self._spot_rect(old_pos)
        new_rect = self._spot_rect(pos)
        dirty = old_rect.united(new_rect) if not old_rect.isEmpty() else new_rect

        self._cursor = pos
        self._last_commit_mono = time.monotonic()
        if self.isHidden():
            self.show()
        elif not dirty.isEmpty():
            self.update(dirty)

    def set_cursor_pos(self, pos: QPointF | None, *, immediate: bool = False) -> None:
        if pos is None:
            self._stop_throttle()
            self._commit_cursor(None)
            return

        # 若与已排队的最新位置几乎重合，直接跳过
        ref = self._pending_pos if self._has_pending else self._cursor
        if ref is not None and math.hypot(pos.x() - ref.x(), pos.y() - ref.y()) < _REVEAL_MIN_MOVE_PX:
            return

        now = time.monotonic()
        elapsed_ms = (now - self._last_commit_mono) * 1000.0
        # 首次进入卡片、显式 immediate 或超过 60fps 节流间隔时立即提交
        if immediate or self._cursor is None or elapsed_ms >= REVEAL_FRAME_INTERVAL_MS:
            self._stop_throttle()
            self._commit_cursor(pos)
            return

        self._pending_pos = pos
        self._has_pending = True
        timer = self._ensure_throttle_timer()
        if not timer.isActive():
            wait_ms = max(1, int(math.ceil(REVEAL_FRAME_INTERVAL_MS - elapsed_ms)))
            timer.start(wait_ms)

    def paintEvent(self, event) -> None:  # noqa: N802
        if self._cursor is None or not is_ambient_enabled():
            return
        host = self.parentWidget()
        if host is None or not host.isEnabled():
            return
        rect = QRectF(self.rect())
        if rect.width() <= 2.0 or rect.height() <= 2.0:
            return

        paint_rect = event.rect()
        spot_rect = self._spot_rect(self._cursor)
        if paint_rect.isEmpty() or spot_rect.isEmpty() or not paint_rect.intersects(spot_rect):
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setClipRect(paint_rect)
        clip = _rounded_rect_path(rect, self._radius, self._radius, self._radius, self._radius)
        painter.setClipPath(clip, Qt.ClipOperation.IntersectClip)

        # 柔和表面径向光晕（极低不透明度，不降低文字对比度）
        spread = self._spread_radius()
        fill_grad = QRadialGradient(self._cursor, spread)
        c_center = QColor(self._halo)
        c_center.setAlpha(28)
        c_edge = QColor(self._halo)
        c_edge.setAlpha(0)
        fill_grad.setColorAt(0.0, c_center)
        fill_grad.setColorAt(1.0, c_edge)
        fill_target = QRectF(paint_rect.intersected(spot_rect))
        painter.fillRect(fill_target, fill_grad)

        # 1.2px 跟随边框流光（仅当光斑外接矩形接触边缘时才描边）
        inner = rect.adjusted(0.6, 0.6, -0.6, -0.6)
        border_spread = max(96.0, spread * 0.78)
        border_grad = QRadialGradient(self._cursor, border_spread)
        b_center = QColor(self._accent)
        b_center.setAlpha(135)
        b_mid = QColor(self._halo)
        b_mid.setAlpha(45)
        b_edge = QColor(self._accent)
        b_edge.setAlpha(0)
        border_grad.setColorAt(0.0, b_center)
        border_grad.setColorAt(0.55, b_mid)
        border_grad.setColorAt(1.0, b_edge)

        inner_path = _rounded_rect_path(
            inner,
            max(0.0, self._radius - 0.6),
            max(0.0, self._radius - 0.6),
            max(0.0, self._radius - 0.6),
            max(0.0, self._radius - 0.6),
        )
        painter.setPen(QPen(border_grad, 1.2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(inner_path)
        painter.end()


class RevealHighlightFilter(QObject):
    """给卡片挂载鼠标微光跟随的事件过滤器，完全不占用 ``graphicsEffect``。

    关键约束：
    - 几何与层级同步仅在 ``Resize`` / ``Show`` / ``ChildAdded`` 时触发，
      **绝不在 ``HoverEnter`` / ``HoverMove`` / ``MouseMove`` 中调用
      ``setGeometry`` 或 ``raise_()``**，杜绝悬停抖动；
    - 嵌套卡片场景下，光标落入内层已启用微光的子卡片时外层自动让位，
      同一时刻不叠加多层遮罩重绘。
    """

    def __init__(
        self,
        target: QWidget,
        *,
        radius: float = 10.0,
        tone: str = "primary",
    ) -> None:
        super().__init__(target)
        self._target = target
        self._overlay = _RevealOverlay(target, radius=radius, tone=tone)
        target.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        target.setMouseTracking(True)
        target.installEventFilter(self)
        self._sync_geometry(ensure_top=True)
        _register_surface(self._overlay)

    @property
    def overlay(self) -> QWidget:
        return self._overlay

    @property
    def active_position(self) -> QPointF | None:
        return self._overlay.cursor_pos

    def _is_overlay_on_top(self) -> bool:
        if not (_is_alive(self._overlay) and _is_alive(self._target)):
            return True
        last_widget: QWidget | None = None
        for child in self._target.children():
            if isinstance(child, QWidget):
                last_widget = child
        return last_widget is None or last_widget is self._overlay

    def _ensure_on_top(self) -> None:
        if _is_alive(self._overlay) and _is_alive(self._target) and not self._is_overlay_on_top():
            self._overlay.raise_()

    def _sync_geometry(self, *, ensure_top: bool = False) -> None:
        if not (_is_alive(self._overlay) and _is_alive(self._target)):
            return
        rect = self._target.rect()
        if self._overlay.geometry() != rect:
            self._overlay.setGeometry(rect)
        if ensure_top:
            self._ensure_on_top()

    def _has_nested_reveal_at(self, pos: QPointF) -> bool:
        """若光标命中内部更深层已启用微光的子卡片，则当前外层卡片让位。"""
        if not _is_alive(self._target):
            return False
        hit = self._target.childAt(pos.toPoint())
        while hit is not None and hit is not self._target and _is_alive(hit):
            nested = getattr(hit, "_tl_reveal_filter", None)
            if (
                isinstance(nested, RevealHighlightFilter)
                and nested is not self
                and _is_alive(nested)
                and hit.isVisible()
                and hit.isEnabled()
            ):
                return True
            hit = hit.parentWidget()
        return False

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        target = getattr(self, "_target", None)
        overlay = getattr(self, "_overlay", None)
        if target is None or overlay is None or obj is not target or not _is_alive(target) or not _is_alive(overlay):
            return False
        etype = event.type()
        if etype == QEvent.Type.Resize:
            self._sync_geometry(ensure_top=False)
        elif etype == QEvent.Type.Show:
            self._sync_geometry(ensure_top=True)
        elif etype == QEvent.Type.ChildAdded:
            child = event.child() if hasattr(event, "child") else None
            if isinstance(child, QWidget) and child is not overlay:
                self._ensure_on_top()
        elif etype == QEvent.Type.EnabledChange:
            if not target.isEnabled():
                overlay.set_cursor_pos(None)
        elif etype in (QEvent.Type.HoverEnter, QEvent.Type.HoverMove, QEvent.Type.MouseMove):
            if target.isEnabled() and is_ambient_enabled():
                pos = event.position()
                pt = QPointF(pos.x(), pos.y())
                if self._has_nested_reveal_at(pt):
                    overlay.set_cursor_pos(None)
                else:
                    overlay.set_cursor_pos(pt)
            else:
                overlay.set_cursor_pos(None)
        elif etype in (QEvent.Type.HoverLeave, QEvent.Type.Leave, QEvent.Type.Hide):
            overlay.set_cursor_pos(None)
        return False


def install_reveal(
    widget: QWidget,
    *,
    radius: float = 10.0,
    tone: str = "primary",
) -> RevealHighlightFilter:
    """为卡片安装鼠标微光跟随效果，并自动挂载引用防止被回收。"""
    existing = getattr(widget, "_tl_reveal_filter", None)
    if isinstance(existing, RevealHighlightFilter) and _is_alive(existing):
        return existing
    flt = RevealHighlightFilter(widget, radius=radius, tone=tone)
    widget._tl_reveal_filter = flt  # noqa: SLF001
    return flt


# ---------------------------------------------------------------------------
# 状态 / 导航轻呼吸光点
# ---------------------------------------------------------------------------


_INDICATOR_COLORS: dict[str, str] = {
    "primary": COLOR_PRIMARY,
    "success": COLOR_SUCCESS,
    "warning": COLOR_WARNING,
    "danger": COLOR_DANGER,
    "amber": COLOR_AMBIENT_DAWN_GOLD,
    "muted": COLOR_INK_SUBTLE,
}


class BreathingIndicator(QWidget):
    """极简呼吸状态光点（纯 QPainter 自绘，订阅共享低频时钟）。"""

    def __init__(
        self,
        tone: str = "primary",
        *,
        size: int = 12,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._tone = tone if tone in _INDICATOR_COLORS else "primary"
        self._phase: float = DEFAULT_STATIC_PHASE
        self._clock_bound = False
        self.setObjectName("BreathingIndicator")
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        _register_surface(self)

    @property
    def tone(self) -> str:
        return self._tone

    def set_tone(self, tone: str) -> None:
        resolved = tone if tone in _INDICATOR_COLORS else "primary"
        if resolved != self._tone:
            self._tone = resolved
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
        if not _is_widget_effectively_visible(self):
            return
        self._phase = phase
        self.update()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._ensure_clock()
        clock = breathing_clock(create=False)
        if clock is not None:
            clock.reconcile()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        clock = breathing_clock(create=False)
        if clock is not None:
            clock.reconcile()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        base = QColor(_INDICATOR_COLORS[self._tone])
        phase = self._phase if is_breathing_enabled() else DEFAULT_STATIC_PHASE

        # 外圈柔和呼吸光晕
        if is_ambient_enabled():
            halo_r = min(cx, cy) * (0.68 + 0.30 * phase)
            halo = QRadialGradient(QPointF(cx, cy), max(2.0, halo_r))
            h_inner = QColor(base)
            h_inner.setAlpha(int(65 + 75 * phase))
            h_outer = QColor(base)
            h_outer.setAlpha(0)
            halo.setColorAt(0.0, h_inner)
            halo.setColorAt(1.0, h_outer)
            painter.setBrush(halo)
            painter.drawEllipse(QPointF(cx, cy), halo_r, halo_r)

        # 实心内核圆点
        core_r = max(2.4, min(cx, cy) * 0.44)
        painter.setBrush(base)
        painter.drawEllipse(QPointF(cx, cy), core_r, core_r)

        # 中心微小晶莹高光
        if is_ambient_enabled():
            sparkle = QColor(255, 255, 255, int(115 + 60 * phase))
            painter.setBrush(sparkle)
            painter.drawEllipse(
                QPointF(cx - core_r * 0.25, cy - core_r * 0.25),
                max(0.8, core_r * 0.28),
                max(0.8, core_r * 0.28),
            )
        painter.end()


# ---------------------------------------------------------------------------
# AI 流式输出「从模糊到清晰」渐显聚焦引擎（零 graphicsEffect 占用）
# ---------------------------------------------------------------------------


@dataclass
class _ClaritySpan:
    start: int
    length: int
    born_s: float
    progress: float = 0.0


def _ease_out_cubic(t: float) -> float:
    clamped = max(0.0, min(1.0, t))
    inv = 1.0 - clamped
    return 1.0 - inv * inv * inv


def _blend_color(start: QColor, end: QColor, ratio: float, *, alpha: int) -> QColor:
    t = max(0.0, min(1.0, ratio))
    return QColor(
        int(start.red() + (end.red() - start.red()) * t),
        int(start.green() + (end.green() - start.green()) * t),
        int(start.blue() + (end.blue() - start.blue()) * t),
        max(0, min(255, int(alpha))),
    )


class _StreamingFocusOverlay(QWidget):
    """覆盖在文本视口之上的零交互柔焦晨雾层。

    对刚落笔、尚处于聚焦过渡期（progress < 1.0）的流式文字片段，
    绘制随进度收束的柔白雾纱与极光青蓝微光前沿，与 ExtraSelections 字符
    聚焦显影共同形成“从模糊到清晰”的视觉质感，且完全不阻塞选中/复制/滚动。
    """

    def __init__(self, viewport: QWidget) -> None:
        super().__init__(viewport)
        self._bands: list[tuple[QRectF, float]] = []
        self.setObjectName("StreamingFocusOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setGeometry(viewport.rect())
        self.hide()

    def set_bands(self, bands: list[tuple[QRectF, float]]) -> None:
        self._bands = bands
        if bands:
            parent = self.parentWidget()
            if parent is not None and self.geometry() != parent.rect():
                self.setGeometry(parent.rect())
            self.raise_()
            if not self.isVisible():
                self.show()
            self.update()
        else:
            if not self.isHidden():
                self.hide()

    def paintEvent(self, _event) -> None:  # noqa: N802
        if not self._bands or not is_ambient_enabled():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)

        for rect, progress in self._bands:
            fog = (1.0 - max(0.0, min(1.0, progress))) ** 1.35
            if fog <= 0.02:
                continue
            expand = 1.5 + 3.2 * fog
            halo_rect = rect.adjusted(-expand, -1.5 * fog, expand + 4.0 * fog, 1.5 * fog)
            radius = min(8.0, halo_rect.height() * 0.45)

            # 1. 柔白晨雾磨砂覆层（模拟字迹初现时的微失焦雾感，迅速消散至锐利清晰）
            veil = QLinearGradient(halo_rect.topLeft(), halo_rect.topRight())
            veil.setColorAt(0.0, QColor(244, 249, 255, int(112 * fog)))
            veil.setColorAt(0.65, QColor(248, 251, 255, int(146 * fog)))
            veil.setColorAt(1.0, QColor(232, 242, 255, int(72 * fog)))
            painter.setBrush(veil)
            painter.drawRoundedRect(halo_rect, radius, radius)

            # 2. 前沿极光青蓝对焦微光（强化逐字落笔的呼吸流畅感）
            glow_center = QPointF(halo_rect.right() - min(18.0, halo_rect.width() * 0.3), halo_rect.center().y())
            glow = QRadialGradient(glow_center, max(18.0, halo_rect.height() * 1.4))
            glow.setColorAt(0.0, QColor(96, 165, 250, int(68 * fog)))
            glow.setColorAt(0.6, QColor(147, 197, 253, int(28 * fog)))
            glow.setColorAt(1.0, QColor(147, 197, 253, 0))
            painter.setBrush(glow)
            painter.drawRoundedRect(halo_rect, radius, radius)

        painter.end()


class StreamingClarityController(QObject):
    """AI 流式输出「从模糊到清晰」渐显聚焦控制器。

    特点：
    - 仅作用于 ``QTextEdit`` / ``QPlainTextEdit``，零 ``graphicsEffect`` 占用；
    - 通过 ``ExtraSelection`` 调整字符聚焦色 + 视口零交互晨雾层渲染柔焦，
      **不修改文档内容**（``toPlainText()`` 随时返回完整纯文本，复制与搜索零干扰）；
    - 仅在有活跃过渡片段时运行定时器，所有片段变清晰后自动停转零后台开销；
    - 遵循呼吸动效开关与 ``offscreen`` 离屏环境静默规范。
    """

    def __init__(
        self,
        editor: QTextEdit | QPlainTextEdit,
        *,
        duration_ms: int = STREAM_CLARITY_DURATION_MS,
        interval_ms: int = STREAM_CLARITY_INTERVAL_MS,
    ) -> None:
        super().__init__(editor)
        self._editor = editor
        self._duration_s = max(0.12, float(duration_ms) / 1000.0)
        self._interval_ms = max(16, int(interval_ms))
        self._spans: list[_ClaritySpan] = []
        self._clock_s: float = 0.0
        self._last_mono: float | None = None
        self._allow_offscreen: bool = False
        self._timer: QTimer | None = None
        self._fog_color = QColor(COLOR_STREAM_FOG)
        self._ink_color = QColor(COLOR_INK)
        self._overlay = _StreamingFocusOverlay(editor.viewport())
        editor.installEventFilter(self)
        editor.viewport().installEventFilter(self)
        vbar = editor.verticalScrollBar()
        if vbar is not None:
            vbar.valueChanged.connect(self._repaint_overlay)

    @property
    def allow_offscreen(self) -> bool:
        return self._allow_offscreen

    @allow_offscreen.setter
    def allow_offscreen(self, value: bool) -> None:
        self._allow_offscreen = bool(value)
        if not self._can_animate() and (self._spans or self.is_running):
            self.reset()

    @property
    def active_span_count(self) -> int:
        return len(self._spans)

    @property
    def is_running(self) -> bool:
        return bool(self._timer is not None and _is_alive(self._timer) and self._timer.isActive())

    def _can_animate(self) -> bool:
        if not is_breathing_enabled():
            return False
        if not _is_alive(self._editor):
            return False
        viewport = self._editor.viewport()
        if viewport is None or not viewport.isVisible():
            return False
        app = QApplication.instance()
        if app is None:
            return False
        platform = (app.platformName() or "").strip().lower()
        if platform in _HEADLESS_PLATFORMS and not self._allow_offscreen:
            return False
        return True

    def mark_range(self, start: int, length: int) -> None:
        """标记刚插入的新文本区间，触发从模糊到清晰的渐显聚焦。"""
        if length <= 0 or not _is_alive(self._editor):
            return
        if not self._can_animate():
            if self._spans or self.is_running or self._editor.extraSelections():
                self.reset()
            return
        now = time.monotonic()
        if self._last_mono is None:
            self._last_mono = now
        # 合并极短时间窗口内紧邻的小片段，避免高频单字符吐字产生过多选区
        if (
            self._spans
            and self._spans[-1].start + self._spans[-1].length == start
            and (self._clock_s - self._spans[-1].born_s) <= 0.055
        ):
            self._spans[-1].length += length
        else:
            self._spans.append(_ClaritySpan(start=start, length=length, born_s=self._clock_s))
            if len(self._spans) > 64:
                self._spans.pop(0)
        self._apply_visuals()
        self._ensure_timer()

    def finish(self) -> None:
        """通知流式输出已结束（残留片段在完成最后聚焦后自动停转）。"""
        if not self._spans:
            self._stop_timer()

    def reset(self) -> None:
        """清空所有聚焦状态并停止定时器（清屏或切换上下文时调用）。"""
        self._spans.clear()
        self._stop_timer()
        if _is_alive(self._editor):
            self._editor.setExtraSelections([])
        if _is_alive(self._overlay):
            self._overlay.set_bands([])

    def step_for_test(self, delta_ms: float) -> int:
        """仅用于测试：推进聚焦时钟并立即刷新，返回剩余活跃片段数。"""
        self._advance(max(0.0, float(delta_ms)) / 1000.0)
        return len(self._spans)

    def _ensure_timer(self) -> None:
        if self._timer is None or not _is_alive(self._timer):
            self._timer = QTimer(self)
            self._timer.setInterval(self._interval_ms)
            self._timer.timeout.connect(self._on_tick)
        if not self._timer.isActive():
            self._last_mono = time.monotonic()
            self._timer.start()

    def _stop_timer(self) -> None:
        if self._timer is not None and _is_alive(self._timer) and self._timer.isActive():
            self._timer.stop()
        self._last_mono = None

    def _on_tick(self) -> None:
        if not _is_alive(self._editor) or not self._spans or not is_breathing_enabled():
            self.reset()
            return
        now = time.monotonic()
        delta = 0.0 if self._last_mono is None else max(0.0, min(0.12, now - self._last_mono))
        self._last_mono = now
        self._advance(delta)

    def _advance(self, delta_s: float) -> None:
        self._clock_s += delta_s
        remaining: list[_ClaritySpan] = []
        for span in self._spans:
            raw = (self._clock_s - span.born_s) / self._duration_s
            if raw < 1.0:
                span.progress = _ease_out_cubic(raw)
                remaining.append(span)
        self._spans = remaining
        self._apply_visuals()
        if not self._spans:
            self._stop_timer()

    def _apply_visuals(self) -> None:
        if not _is_alive(self._editor):
            return
        doc = self._editor.document()
        max_pos = max(0, doc.characterCount() - 1)
        selections: list[QTextEdit.ExtraSelection] = []
        for span in self._spans:
            if span.start >= max_pos:
                continue
            end_pos = min(max_pos, span.start + span.length)
            if end_pos <= span.start:
                continue
            cursor = QTextCursor(doc)
            cursor.setPosition(span.start)
            cursor.setPosition(end_pos, QTextCursor.MoveMode.KeepAnchor)
            fmt = QTextCharFormat()
            p = span.progress
            fg_alpha = int(58 + 197 * p)
            fmt.setForeground(_blend_color(self._fog_color, self._ink_color, p, alpha=fg_alpha))
            if p < 0.72:
                fmt.setBackground(QColor(224, 238, 255, int(74 * (1.0 - p / 0.72))))
            sel = QTextEdit.ExtraSelection()
            sel.cursor = cursor
            sel.format = fmt
            selections.append(sel)
        self._editor.setExtraSelections(selections)
        self._repaint_overlay()

    def _repaint_overlay(self) -> None:
        if not _is_alive(self._editor) or not _is_alive(self._overlay):
            return
        if not self._spans or not is_ambient_enabled():
            self._overlay.set_bands([])
            return
        viewport = self._editor.viewport()
        vp_rect = QRectF(viewport.rect())
        doc = self._editor.document()
        max_pos = max(0, doc.characterCount() - 1)
        bands: list[tuple[QRectF, float]] = []
        for span in self._spans:
            if span.progress >= 0.96 or span.start >= max_pos:
                continue
            end_pos = min(max_pos, span.start + span.length)
            if end_pos <= span.start:
                continue
            c_start = QTextCursor(doc)
            c_start.setPosition(span.start)
            c_end = QTextCursor(doc)
            c_end.setPosition(end_pos)
            r_start = QRectF(self._editor.cursorRect(c_start))
            r_end = QRectF(self._editor.cursorRect(c_end))
            if abs(r_start.y() - r_end.y()) <= max(4.0, r_start.height() * 0.5):
                box = r_start.united(r_end)
                if box.width() < 14.0:
                    box.setWidth(18.0)
                if box.intersects(vp_rect):
                    bands.append((box, span.progress))
            else:
                # 跨行片段：对首行后半段与末行前半段各自绘柔焦雾带
                first_band = QRectF(r_start.left(), r_start.top(), max(24.0, vp_rect.right() - r_start.left() - 12.0), r_start.height())
                last_band = QRectF(14.0, r_end.top(), max(24.0, r_end.right() - 14.0), r_end.height())
                if first_band.intersects(vp_rect):
                    bands.append((first_band, span.progress))
                if last_band.intersects(vp_rect):
                    bands.append((last_band, span.progress))
        self._overlay.set_bands(bands)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        editor = getattr(self, "_editor", None)
        if editor is None or not _is_alive(editor):
            return False
        viewport = editor.viewport()
        etype = event.type()
        if obj is viewport and etype == QEvent.Type.Resize:
            overlay = getattr(self, "_overlay", None)
            if overlay is not None and _is_alive(overlay):
                overlay.setGeometry(viewport.rect())
                self._repaint_overlay()
        elif obj in (editor, viewport):
            if etype in (QEvent.Type.Hide, QEvent.Type.HideToParent):
                # 隐藏时即刻停表并清除未收敛的模糊选区与晨雾层，避免切回首帧或抓图残留模糊态
                if self._spans or self.is_running or editor.extraSelections():
                    self.reset()
                else:
                    self._stop_timer()
            elif etype in (QEvent.Type.Show, QEvent.Type.ShowToParent):
                # 视口隐藏停表后再次显示时，已到达的文本直接落到完全清晰态，避免停留在模糊态
                if self._spans or self.is_running or editor.extraSelections():
                    self.reset()
                overlay = getattr(self, "_overlay", None)
                if overlay is not None and _is_alive(overlay) and viewport is not None:
                    overlay.setGeometry(viewport.rect())
        return False


def attach_streaming_clarity(
    editor: QTextEdit | QPlainTextEdit,
    *,
    duration_ms: int = STREAM_CLARITY_DURATION_MS,
) -> StreamingClarityController:
    """为文本控件挂载流式「从模糊到清晰」渐显聚焦控制器（幂等）。"""
    existing = getattr(editor, "_tl_streaming_clarity", None)
    if isinstance(existing, StreamingClarityController) and _is_alive(existing):
        return existing
    controller = StreamingClarityController(editor, duration_ms=duration_ms)
    editor._tl_streaming_clarity = controller  # noqa: SLF001
    return controller


def plain_tooltip(text: str) -> str:
    """将动态纯文本转义并包入 ``<qt>``，防止尖括号或 ``&`` 在悬停提示中被解析为富文本，同时保留连续空格与换行。"""
    if not text:
        return ""
    escaped = escape(text).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")
    return f'<qt><span style="white-space: pre-wrap;">{escaped}</span></qt>'
