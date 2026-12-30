"""登录转场、落锤、一次性退出、切页双快照过渡与外观偏好回归。"""
import os
import time
import pytest
from PySide6.QtCore import QEvent, QSize, QThreadPool, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from core.crypto_store import CryptoStore
from core.session_token import save_token
from main import AppFlow
from ui.anim import (
    LOCK_TIMEOUT_MS,
    SWITCH_DURATION_MS,
    SWITCH_NEW_SHIFT_PX,
    SWITCH_OLD_SHIFT_PX,
    StackSwitcher,
    _KEEP,
    _PageCover,
    is_alive,
)
from ui.main_window import DEFAULT_PAGE, GRADES_PAGE_INDEX, MainWindow
from ui.materials import (
    STATE_ENV,
    breathing_clock,
    is_breathing_clock_suspended,
    is_breathing_enabled,
    load_appearance_prefs,
    reset_materials_runtime_for_tests,
    set_appearance_prefs,
)
from ui.startup_intro import strike
from ui.tokens import COLOR_PRIMARY, COLOR_WB_ACCENT


def _cleanup_widgets(app: QApplication, *widgets: QWidget | None) -> None:
    """统一关闭顶层窗口、触发延迟析构并等待后台线程池安全退出。"""
    for w in widgets:
        if w is not None and is_alive(w):
            w.close()
            w.deleteLater()
    app.processEvents()
    QThreadPool.globalInstance().waitForDone(2000)
    app.processEvents()


def _wait_for_switcher(switcher: StackSwitcher, timeout_s: float = 1.5) -> None:
    deadline = time.monotonic() + timeout_s
    while switcher.busy and time.monotonic() < deadline:
        QTest.qWait(10)


def test_impact():
    assert strike(-10) == strike(196) == (0, 0)
    assert strike(29)[1] == 15
    assert strike(76)[1] < 0 < strike(117)[1] < 3


@pytest.mark.parametrize("skip", ["click", "escape", "finish"])
def test_intro_login_and_restart(tmp_path, monkeypatch, skip):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    root = str(tmp_path)
    monkeypatch.setenv(STATE_ENV, str(tmp_path / "ui_state.ini"))
    monkeypatch.setattr(MainWindow, "_guide_new_user", lambda *args: None)
    CryptoStore(root).register("体验用户", "localtest123")
    save_token("体验用户", root=root)
    flow = AppFlow(app, root=root)
    flow._on_logged_in("体验用户")
    intro = flow.welcome
    win = flow.main
    assert intro.isVisible()
    events = []
    intro.finished.connect(lambda: events.append(1))
    if skip == "click":
        QTest.mouseClick(intro, Qt.MouseButton.LeftButton)
    elif skip == "escape":
        QTest.keyClick(intro, Qt.Key.Key_Escape)
    else:
        QTest.qWait(4500)
    assert events == [1]
    assert flow.welcome is None and win.isVisible()
    assert win._stack.currentIndex() == DEFAULT_PAGE
    assert win.windowOpacity() > .99
    win.settings_page._intro_box.click()
    win.settings_page._breathing_box.click()
    assert not load_appearance_prefs(root).startup_animation
    _cleanup_widgets(app, win)
    other = AppFlow(app, root=root)
    other.start()
    assert other.login is None and other.welcome is None
    assert other.main.isVisible()
    assert not other.main.settings_page._intro_box.isChecked()
    other.main.settings_page._intro_box.click()
    assert load_appearance_prefs(root).startup_animation
    _cleanup_widgets(app, other.main)
    reset_materials_runtime_for_tests()


@pytest.mark.parametrize("mode", ["unchecked", "remember", "expired", "disabled"])
def test_login_route(tmp_path, monkeypatch, mode):
    from datetime import datetime, timedelta
    from ui.materials import set_appearance_prefs
    from ui.splash import SplashScreen
    from ui.startup_intro import LoginIntro, StartupIntro

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    root = str(tmp_path)
    monkeypatch.setenv(STATE_ENV, str(tmp_path / "ui_state.ini"))
    monkeypatch.setattr(MainWindow, "_guide_new_user", lambda *args: None)
    monkeypatch.setattr(SplashScreen, "run", lambda *_: pytest.fail("旧开屏被启动"))
    reset_materials_runtime_for_tests()
    CryptoStore(root).register("体验用户", "localtest123")
    if mode == "expired":
        save_token("体验用户", root=root, now=datetime.now()-timedelta(days=8))
    if mode == "disabled":
        set_appearance_prefs(startup_animation=False, root=root)
    flow = AppFlow(app, root=root)
    flow.start()
    login = flow.login
    assert flow.main is None and login.isVisible()
    if mode != "disabled":
        assert isinstance(login.intro, LoginIntro)
        if mode == "expired":
            QTest.qWait(1700)
        else:
            QTest.mouseClick(login.intro, Qt.MouseButton.LeftButton)
    assert login.intro is None
    login._goto_page(1)
    assert login._new_user.isVisible()
    login._goto_page(0)
    login._user_box.setCurrentText("体验用户")
    login._pass_edit.setText("localtest123")
    login._remember.setChecked(mode == "remember")
    login._do_login()
    for _ in range(100):
        if flow.main is not None:
            break
        QTest.qWait(30)
    assert flow.main is not None and flow.login is None
    if mode != "disabled":
        assert isinstance(flow.welcome, StartupIntro)
        flow.welcome.skip_to_end()
    assert flow.welcome is None
    _cleanup_widgets(app, flow.main)
    again = AppFlow(app, root=root)
    again.start()
    if mode == "remember":
        assert again.login is None and again.main.isVisible()
        assert type(again.welcome) is StartupIntro
        again.welcome.skip_to_end()
        win = again.main
    else:
        assert again.main is None and again.login.isVisible()
        win = again.login
        if mode == "disabled":
            assert win.intro is None
        else:
            QTest.keyClick(win.intro, Qt.Key.Key_Escape)
            assert win.intro is None
    _cleanup_widgets(app, win)
    reset_materials_runtime_for_tests()


def test_soft_page_transitions(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QPushButton
    from ui.login_window import LoginWindow
    from ui.main_window import GRADES_PAGE_INDEX

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv(STATE_ENV, str(tmp_path / "ui_state.ini"))
    login = LoginWindow(root=str(tmp_path))
    login.show()
    login.setWindowOpacity(1)
    app.processEvents()
    for label in ["去注册", "返回登录"]*4:
        button = next(b for b in login.findChildren(QPushButton) if b.text() == label)
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        cover = login._stack._transition_cover
        assert cover.origin is not None
        assert cover.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        assert login._stack.currentIndex() == int(label == "去注册")
        assert login._stack.currentWidget().graphicsEffect() is None
    QTest.keyClicks(login._pass_edit, "abc123")
    QTest.qWait(500)
    assert login._pass_edit.text() == "abc123"
    assert login._stack._transition_cover is None
    _cleanup_widgets(app, login)
    window = MainWindow(root=str(tmp_path))
    try:
        window.resize(1240, 780)
        window.show()
        window.setWindowOpacity(1)
        app.processEvents()
        QThreadPool.globalInstance().waitForDone(2000)
        app.processEvents()
        for index in (GRADES_PAGE_INDEX, DEFAULT_PAGE):
            window.goto(index)
            cov = window._switcher._cover
            assert cov is not None and cov.reverse == (index == DEFAULT_PAGE)
            window.goto(index)
            _wait_for_switcher(window._switcher)
            assert not window._switcher.busy
            assert window._stack.currentIndex() == index
            assert window._nav_buttons[index].isChecked()
            assert window._switcher._cover is None
            if index == GRADES_PAGE_INDEX:
                for label in ("奖学金测算", "智育分析"):
                    tab = next(b for b in window.findChildren(QPushButton)
                               if b.accessibleName() == label and b.isVisible())
                    tab.click()
                    assert tab.isChecked()
                    QTest.qWait(180)
    finally:
        _cleanup_widgets(app, window)
        reset_materials_runtime_for_tests()


def test_single_brand_logo_anchor_and_size(tmp_path, monkeypatch):
    from ui.startup_intro import StartupIntro

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    prev_icon = app.windowIcon()
    pix = QPixmap(64, 64)
    pix.fill(QColor("#3B82F6"))
    app.setWindowIcon(QIcon(pix))
    monkeypatch.setenv(STATE_ENV, str(tmp_path / "ui_state.ini"))
    reset_materials_runtime_for_tests()

    window = MainWindow(root=str(tmp_path))
    try:
        window.show()
        window.setWindowOpacity(1.0)
        app.processEvents()

        # 单 Logo 复用侧栏 34x34 brand_icon，顶栏不再保留独立占位图标
        assert window.intro_anchor is window.brand_icon
        assert window.brand_icon.size() == QSize(34, 34)
        assert window._sidebar.isAncestorOf(window.brand_icon)
        assert not window._topbar.isAncestorOf(window.intro_anchor)
        assert all(
            lbl.pixmap().isNull() and lbl.size() != QSize(36, 36)
            for lbl in window._topbar.findChildren(QLabel)
        )
        assert window.brand_icon.graphicsEffect() is None
        assert window.brand_icon.pixmap().deviceIndependentSize().toSize() == QSize(34, 34)

        intro = StartupIntro(window, window.intro_anchor)
        assert intro.graphicsEffect() is None
        intro.run()
        assert window.brand_icon.pixmap().isNull()
        # 验证终点帧绘制不会产生 2px 尺寸跳变
        intro.draw(3.5)
        intro.skip_to_end()
        app.processEvents()

        assert not window.brand_icon.pixmap().isNull()
        assert window.brand_icon.pixmap().deviceIndependentSize().toSize() == QSize(34, 34)
    finally:
        _cleanup_widgets(app, window)
        app.setWindowIcon(prev_icon)
        reset_materials_runtime_for_tests()


def test_reveal_page_export_and_event_filter_cleanup():
    import ui.anim as anim_mod
    from ui.anim import reveal_page

    assert "reveal_page" in anim_mod.__all__

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    stack = QStackedWidget()
    stack.addWidget(QWidget())
    stack.addWidget(QWidget())
    stack.resize(300, 200)
    stack.show()
    app.processEvents()

    installed = []
    removed = []
    orig_install = stack.installEventFilter
    orig_remove = stack.removeEventFilter

    def spy_install(obj):
        installed.append(obj)
        return orig_install(obj)

    def spy_remove(obj):
        removed.append(obj)
        return orig_remove(obj)

    stack.installEventFilter = spy_install
    stack.removeEventFilter = spy_remove
    try:
        reveal_page(stack)
        cover1 = stack._transition_cover
        assert cover1 is not None
        assert cover1.graphicsEffect() is None
        assert installed == [cover1]

        # 连续触发时旧覆盖层立即解除事件过滤器
        reveal_page(stack, reverse=True)
        cover2 = stack._transition_cover
        assert cover2 is not None and cover2 is not cover1
        assert cover1 in removed
        assert installed == [cover1, cover2]

        QTest.qWait(220)
        app.processEvents()
        assert stack._transition_cover is None
        assert cover2 in removed

        # 结束后再缩放栈窗口不应异常或再触发已销毁覆盖层
        stack.resize(360, 240)
        app.processEvents()
    finally:
        stack.hide()
        stack.deleteLater()
        app.processEvents()


def test_paint_event_fallback_without_data_root(monkeypatch):
    from ui.anim import is_alive
    from ui.startup_intro import StartupIntro

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    host = QWidget()
    assert not hasattr(host, "_data_root")
    host.resize(400, 300)
    host.show()
    app.processEvents()

    intro = StartupIntro(host, None)
    events = []
    intro.finished.connect(lambda: events.append((intro.done, intro.timer.isActive())))
    logged = []
    monkeypatch.setattr(
        "core.applog.write",
        lambda tag, text, root=None: logged.append((tag, text, root)),
    )
    monkeypatch.setattr(
        intro,
        "draw",
        lambda _t: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    try:
        intro.show()
        intro.repaint()
        assert not intro.timer.isActive()
        QTest.qWait(50)
        app.processEvents()
        assert logged
        assert logged[0][0] == "intro"
        assert "RuntimeError: boom" in logged[0][1]
        assert logged[0][2] is None
        assert events == [(True, False)]
        assert not is_alive(intro)
    finally:
        host.hide()
        host.deleteLater()
        app.processEvents()


def test_startup_intro_registered_and_bootcheck_helper_detects_overlay():
    import main as main_mod
    from ui.anim import is_alive
    from ui.startup_intro import StartupIntro

    assert "ui.startup_intro" in main_mod.CHECK_MODULES

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    host = QWidget()
    host.resize(320, 200)
    host.show()
    app.processEvents()
    try:
        intro = StartupIntro(host, None)
        intro.run()
        assert main_mod._live_startup_intro(host)
        intro.skip_to_end()
        QTest.qWait(20)
        app.processEvents()
        assert not is_alive(intro)
        assert not main_mod._live_startup_intro(host)
        assert not main_mod._live_startup_intro(None)
    finally:
        host.hide()
        host.deleteLater()
        app.processEvents()


def test_stack_switcher_double_snapshot_pixels_and_direction(tmp_path, monkeypatch):
    """验证 200ms OutCubic 纯 QPainter 双快照叠化滑入、方向位移、高 DPI 与 1 秒静止一致。"""
    assert 180 <= SWITCH_DURATION_MS <= 220
    assert LOCK_TIMEOUT_MS == 1500
    assert SWITCH_OLD_SHIFT_PX == 4.0
    assert SWITCH_NEW_SHIFT_PX == 12.0

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv(STATE_ENV, str(tmp_path / "ui_state.ini"))
    reset_materials_runtime_for_tests()

    # 1. 隔离双页色块栈：精确验证前进（右进左退）与后退（左进右退）位移符号和像素合成
    host = QWidget()
    host.resize(320, 180)
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    stack = QStackedWidget(host)
    layout.addWidget(stack)

    class _StripPage(QWidget):
        def __init__(self, x_start: int, width_px: int, color_token: str) -> None:
            super().__init__()
            self._x = x_start
            self._w = width_px
            self._color = QColor(color_token)

        def paintEvent(self, _event) -> None:  # noqa: N802
            with QPainter(self) as p:
                p.fillRect(self._x, 20, self._w, self.height() - 40, self._color)

    stack.addWidget(_StripPage(80, 40, COLOR_PRIMARY))
    stack.addWidget(_StripPage(180, 40, COLOR_WB_ACCENT))
    switcher = StackSwitcher(stack, host)
    host.show()
    app.processEvents()

    try:
        # 前进 0 -> 1：旧条在 x=80 左移 -4p；新条在 x=180 从 +12(1-p) 左滑入
        assert switcher.switch(1, animate=True) is True
        cov = switcher._cover  # noqa: SLF001
        assert cov is not None and cov.reverse is False
        assert cov.graphicsEffect() is None
        assert cov._old_snapshot is not None and cov._new_snapshot is not None  # noqa: SLF001
        cov._cleanup_anim()  # noqa: SLF001
        cov.transitionProgress = 0.0
        cov.repaint()
        img_fwd_0 = cov.grab().toImage()
        cov.transitionProgress = 0.5
        cov.repaint()
        img_fwd_mid = cov.grab().toImage()
        cov.transitionProgress = 1.0
        cov.repaint()
        img_fwd_1 = cov.grab().toImage()
        switcher.conclude("检查前进快照帧")
        app.processEvents()

        # p=0 首帧仅显示旧页色块，p=1 末帧仅显示新页色块
        dpr = max(1.0, float(stack.devicePixelRatioF()))
        y_mid = int(round(90 * dpr))
        old_color = QColor(COLOR_PRIMARY).rgb()
        new_color = QColor(COLOR_WB_ACCENT).rgb()
        assert img_fwd_0.pixel(int(round(100 * dpr)), y_mid) == old_color
        assert img_fwd_1.pixel(int(round(200 * dpr)), y_mid) == new_color
        # 前进 p=0.5：旧条左移 -2px（x=79 进入像素，x=119 退出），新条右偏 +6px（x=182 仍在边缘外，x=222 已有像素）
        assert img_fwd_mid.pixel(int(round(79 * dpr)), y_mid) != img_fwd_0.pixel(int(round(79 * dpr)), y_mid)
        assert img_fwd_mid.pixel(int(round(119 * dpr)), y_mid) != img_fwd_0.pixel(int(round(119 * dpr)), y_mid)
        assert img_fwd_mid.pixel(int(round(222 * dpr)), y_mid) != img_fwd_0.pixel(int(round(222 * dpr)), y_mid)
        assert img_fwd_mid.pixel(int(round(182 * dpr)), y_mid) == img_fwd_0.pixel(int(round(182 * dpr)), y_mid)

        # 后退 1 -> 0：旧条右移 +2px（x=221 进入像素），新条从左侧 -6px 滑入（x=76 已有像素，x=121 仍在边缘外）
        assert switcher.switch(0, animate=True) is True
        cov_back = switcher._cover  # noqa: SLF001
        assert cov_back is not None and cov_back.reverse is True
        cov_back._cleanup_anim()  # noqa: SLF001
        cov_back.transitionProgress = 0.5
        cov_back.repaint()
        img_back_mid = cov_back.grab().toImage()
        switcher.conclude("检查后退快照帧")
        app.processEvents()

        assert img_back_mid.pixel(int(round(221 * dpr)), y_mid) != img_fwd_1.pixel(int(round(221 * dpr)), y_mid)
        assert img_back_mid.pixel(int(round(76 * dpr)), y_mid) != img_fwd_1.pixel(int(round(76 * dpr)), y_mid)
        assert img_back_mid.pixel(int(round(121 * dpr)), y_mid) == img_fwd_1.pixel(int(round(121 * dpr)), y_mid)
    finally:
        _cleanup_widgets(app, host)

    # 2. 真实主窗：双快照 DPR 保持、页面/覆盖层零 graphicsEffect、以及落定 1 秒后逐像素一致
    window = MainWindow(root=str(tmp_path))
    try:
        window.resize(1240, 780)
        window.show()
        window.setWindowOpacity(1.0)
        app.processEvents()
        QThreadPool.globalInstance().waitForDone(2000)
        app.processEvents()

        window.goto(3)  # party_page（轻量静态页面，验证准备与过渡耗时远离超时门槛）
        _wait_for_switcher(window._switcher)
        assert not window.switching
        assert 0.0 < window._switcher.last_prepare_ms <= 200.0  # noqa: SLF001
        assert window._switcher.last_transition_ms <= 450.0  # noqa: SLF001
        assert window._switcher._cover is None  # noqa: SLF001
        assert window.party_page.graphicsEffect() is None

        # 切到 settings_page 时检查双快照 DPR、准备与过渡耗时（兼容 150% DPI 与并发负载）
        window.goto(7)
        cov_win = window._switcher._cover  # noqa: SLF001
        assert cov_win is not None and cov_win.graphicsEffect() is None
        assert cov_win._old_snapshot is not None and cov_win._new_snapshot is not None  # noqa: SLF001
        expected_dpr = max(1.0, float(window._stack.devicePixelRatioF()))  # noqa: SLF001
        assert cov_win._old_snapshot.devicePixelRatio() == pytest.approx(expected_dpr)  # noqa: SLF001
        assert cov_win._new_snapshot.devicePixelRatio() == pytest.approx(expected_dpr)  # noqa: SLF001
        assert 0.0 < window._switcher.last_prepare_ms <= 250.0  # noqa: SLF001

        _wait_for_switcher(window._switcher)
        assert not window.switching
        assert window._switcher.last_transition_ms <= 450.0  # noqa: SLF001
        assert window._switcher._cover is None  # noqa: SLF001
        assert window.settings_page.graphicsEffect() is None

        # 切回已预热的静态页 party_page 验证稳态准备与落定 1 秒逐像素一致
        window.goto(3)
        _wait_for_switcher(window._switcher)
        assert not window.switching
        assert 0.0 < window._switcher.last_prepare_ms <= 120.0  # noqa: SLF001

        QThreadPool.globalInstance().waitForDone(2000)
        app.processEvents()
        clk = breathing_clock(create=False)
        if clk is not None:
            clk.suspend()
        try:
            settled_now = window._stack.grab().toImage()  # noqa: SLF001
            QTest.qWait(1000)
            settled_later = window._stack.grab().toImage()  # noqa: SLF001
            assert settled_now == settled_later
        finally:
            if clk is not None:
                clk.resume()
    finally:
        _cleanup_widgets(app, window)
        reset_materials_runtime_for_tests()


def test_stack_switcher_rapid_clicks_and_sequential_navigation(tmp_path, monkeypatch):
    """验证防连点（不串页、通知仅一次、回拨导航状态）与多页连续往返切换不卡锁。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv(STATE_ENV, str(tmp_path / "ui_state.ini"))
    reset_materials_runtime_for_tests()

    window = MainWindow(root=str(tmp_path))
    notified: list[int] = []
    orig_sync = window._sync_nav  # noqa: SLF001

    def _spy_sync(idx: int) -> None:
        notified.append(idx)
        orig_sync(idx)

    window._switcher.on_switched(_spy_sync)  # noqa: SLF001
    try:
        window.resize(1240, 780)
        window.show()
        window.setWindowOpacity(1.0)
        app.processEvents()
        QThreadPool.globalInstance().waitForDone(2000)
        app.processEvents()

        # 动画期间连点其他页必须被锁拦截且恢复当前目标页导航高亮
        window.goto(2)
        assert window.switching
        window._nav_buttons[4].setChecked(True)  # noqa: SLF001
        window.goto(4)
        window.goto(5)
        assert window.current_index == 2
        assert window._nav_buttons[2].isChecked()  # noqa: SLF001
        assert not window._nav_buttons[4].isChecked()  # noqa: SLF001

        _wait_for_switcher(window._switcher)
        assert not window.switching
        assert notified == [2]

        # 快速连续往返切换多页（0 -> 1 -> 3 -> 7 -> 8 -> 0）均顺利完成不卡锁
        notified.clear()
        route = [0, 1, 3, 7, 8, 0]
        for target in route:
            window.goto(target)
            assert window.switching
            _wait_for_switcher(window._switcher)
            assert not window.switching
            assert window.current_index == target
            assert window._nav_buttons[target].isChecked()  # noqa: SLF001
            assert window._switcher._cover is None  # noqa: SLF001
            assert window._switcher.last_transition_ms <= 450.0  # noqa: SLF001
        assert notified == route
    finally:
        _cleanup_widgets(app, window)
        reset_materials_runtime_for_tests()


def test_stack_switcher_convergence_on_watchdog_resize_lock_and_snapshot_error(tmp_path, monkeypatch):
    """验证 1500ms 看门狗、Resize、锁库与快照异常均能统一收敛且仅通知一次。"""
    import ui.anim as anim_mod

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv(STATE_ENV, str(tmp_path / "ui_state.ini"))
    reset_materials_runtime_for_tests()

    window = MainWindow(root=str(tmp_path))
    notified: list[int] = []
    orig_sync = window._sync_nav  # noqa: SLF001

    def _spy_sync(idx: int) -> None:
        notified.append(idx)
        orig_sync(idx)

    window._switcher.on_switched(_spy_sync)  # noqa: SLF001
    try:
        window.resize(1240, 780)
        window.show()
        window.setWindowOpacity(1.0)
        app.processEvents()

        # 启用共享时钟验证每次异常/外部收敛均配对恢复时钟
        clk = breathing_clock(create=True)
        assert clk is not None
        clk.allow_offscreen = True

        # 1. Resize 收敛：窗口缩放立即销毁快照并落位，仅通知一次
        notified.clear()
        window.goto(3)
        cov = window._switcher._cover  # noqa: SLF001
        assert cov is not None and cov._old_snapshot is not None  # noqa: SLF001
        assert is_breathing_clock_suspended()
        window.resize(1120, 720)
        app.processEvents()
        assert not window.switching
        assert window.current_index == 3
        assert window._switcher._cover is None  # noqa: SLF001
        assert cov._old_snapshot is None and cov._new_snapshot is None  # noqa: SLF001
        assert not is_breathing_clock_suspended()
        assert notified == [3]

        # 1b. 切页激活布局期间若发生重入 Resize，也必须干净收敛且不残留覆盖层
        notified.clear()
        window._stack.resize(900, 620)  # noqa: SLF001 - 制造待处理的布局尺寸回弹
        window.goto(2)
        assert not window.switching
        assert window.current_index == 2
        assert window._switcher._cover is None  # noqa: SLF001
        assert not is_breathing_clock_suspended()
        assert notified == [2]

        # 2. 锁库收敛（_on_vault_state_changed）：立即撤罩毁快照、恢复时钟并落位
        notified.clear()
        window.goto(4)
        cov_lock = window._switcher._cover  # noqa: SLF001
        assert cov_lock is not None and is_breathing_clock_suspended()
        window._on_vault_state_changed()  # noqa: SLF001
        app.processEvents()
        assert not window.switching
        assert window.current_index == 4
        assert window._switcher._cover is None  # noqa: SLF001
        assert cov_lock._old_snapshot is None and cov_lock._new_snapshot is None  # noqa: SLF001
        assert not is_breathing_clock_suspended()
        assert notified == [4]

        # 3. 1500ms 看门狗真实超时落位（阻止动画自身完成，等待看门狗兜底并验证仅通知一次）
        notified.clear()
        orig_play = anim_mod._PageCover.play_transition  # noqa: SLF001
        monkeypatch.setattr(anim_mod._PageCover, "play_transition", lambda *_a, **_k: None)  # noqa: SLF001
        window.goto(7)
        cov_wd = window._switcher._cover  # noqa: SLF001
        assert window.switching and cov_wd is not None
        assert is_breathing_clock_suspended()
        QTest.qWait(LOCK_TIMEOUT_MS + 120)
        assert not window.switching
        assert window.current_index == 7
        assert window._switcher._cover is None  # noqa: SLF001
        assert cov_wd._old_snapshot is None and cov_wd._new_snapshot is None  # noqa: SLF001
        assert not is_breathing_clock_suspended()
        assert notified == [7]
        monkeypatch.setattr(anim_mod._PageCover, "play_transition", orig_play)  # noqa: SLF001

        # 4. 快照采集异常/失败：自动降级落位、不卡锁、仅通知一次
        notified.clear()
        monkeypatch.setattr(
            anim_mod,
            "_capture_snapshot",
            lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("snapshot boom")),
        )
        window.goto(0)
        assert not window.switching
        assert window.current_index == 0
        assert window._switcher._cover is None  # noqa: SLF001
        assert not is_breathing_clock_suspended()
        assert notified == [0]
    finally:
        _cleanup_widgets(app, window)
        reset_materials_runtime_for_tests()


def test_stack_switcher_reduced_motion_linkage(tmp_path, monkeypatch):
    """联动设置页「减弱动效」（关闭轻呼吸动效）：免抓图瞬切无位移，重新开启后恢复动画。"""
    import ui.anim as anim_mod

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv(STATE_ENV, str(tmp_path / "ui_state.ini"))
    reset_materials_runtime_for_tests()

    window = MainWindow(root=str(tmp_path))
    snap_calls = 0
    orig_snap = anim_mod._capture_snapshot  # noqa: SLF001

    def _counting_snap(*args, **kwargs):
        nonlocal snap_calls
        snap_calls += 1
        return orig_snap(*args, **kwargs)

    monkeypatch.setattr(anim_mod, "_capture_snapshot", _counting_snap)
    try:
        window.resize(1240, 780)
        window.show()
        window.setWindowOpacity(1.0)
        app.processEvents()

        # 通过设置页复选框切换至减弱动效（breathing_motion=False）
        assert is_breathing_enabled() is True
        window.settings_page._breathing_box.setChecked(False)  # noqa: SLF001
        assert is_breathing_enabled() is False

        snap_calls = 0
        window.goto(GRADES_PAGE_INDEX)
        assert snap_calls == 0
        assert not window.switching
        assert window._switcher._cover is None  # noqa: SLF001
        assert window.current_index == GRADES_PAGE_INDEX
        assert window._nav_buttons[GRADES_PAGE_INDEX].isChecked()  # noqa: SLF001

        # 减弱动效下子页切换亦不生成覆盖层
        tab = next(
            b for b in window.findChildren(QPushButton)
            if b.accessibleName() == "奖学金测算" and b.isVisible()
        )
        tab.click()
        assert window._grade_views is not None  # noqa: SLF001
        assert getattr(window._grade_views, "_transition_cover", None) is None  # noqa: SLF001

        # 恢复开启动效后，切页恢复双快照 200ms 过渡
        window.settings_page._breathing_box.setChecked(True)  # noqa: SLF001
        assert is_breathing_enabled() is True
        snap_calls = 0
        window.goto(DEFAULT_PAGE)
        assert snap_calls == 2
        assert window.switching
        assert window._switcher._cover is not None and window._switcher._cover.reverse is True  # noqa: SLF001
        _wait_for_switcher(window._switcher)
        assert not window.switching
        assert window.current_index == DEFAULT_PAGE
        assert window._switcher._cover is None  # noqa: SLF001
    finally:
        set_appearance_prefs(breathing_motion=True, persist=False)
        _cleanup_widgets(app, window)
        reset_materials_runtime_for_tests()


def test_stack_switcher_finish_now_reentrancy_and_order(tmp_path, monkeypatch):
    """验证 _finish_now 严格按“取消旧回调 → 落目标页 → 销毁快照与覆盖层 → 恢复呼吸时钟 → 置 _busy=False → 仅通知一次 _land”收敛，且 _finishing 拦住同步 Resize 重入。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv(STATE_ENV, str(tmp_path / "ui_state.ini"))
    reset_materials_runtime_for_tests()

    host = QWidget()
    host.resize(360, 220)
    layout = QVBoxLayout(host)
    stack = QStackedWidget(host)
    layout.addWidget(stack)
    page0 = QWidget()
    page1 = QWidget()
    stack.addWidget(page0)
    stack.addWidget(page1)

    switcher = StackSwitcher(stack, host)
    host.show()
    app.processEvents()

    clk = breathing_clock(create=True)
    assert clk is not None
    clk.allow_offscreen = True

    events: list[tuple[str, object]] = []
    switched_calls: list[int] = []

    def _on_switched(idx: int) -> None:
        switched_calls.append(idx)
        events.append(("land", (idx, switcher.busy, is_breathing_clock_suspended())))

    switcher.on_switched(_on_switched)

    try:
        assert switcher.switch(1, animate=True) is True
        cov = switcher._cover  # noqa: SLF001
        assert cov is not None and switcher.busy is True
        assert is_breathing_clock_suspended() is True

        # 把当前页故意拨回 0，以模拟外部强制收敛时 _finish_now 需要落到目标页 1 并在落页时触发同步 Resize
        stack.setCurrentIndex(0)

        orig_cancel_callbacks = switcher._cancel_active_callbacks  # noqa: SLF001
        orig_drop_cover = switcher._drop_cover  # noqa: SLF001
        orig_set_index = stack.setCurrentIndex
        orig_resume_clock = switcher._resume_clock  # noqa: SLF001

        def _spy_cancel_callbacks() -> None:
            events.append(("cancel_callbacks", switcher._busy))  # noqa: SLF001
            orig_cancel_callbacks()

        def _spy_set_index(idx: int) -> None:
            events.append(("setCurrentIndex", idx))
            orig_set_index(idx)
            # 在落目标页期间同步派发 Resize 事件，验证 _finishing 护栏阻断重入
            QApplication.sendEvent(stack, QEvent(QEvent.Type.Resize))

        def _spy_drop_cover() -> None:
            events.append(("drop_cover", switcher._busy))  # noqa: SLF001
            orig_drop_cover()

        def _spy_resume_clock() -> None:
            events.append(("resume_clock", switcher._busy))  # noqa: SLF001
            orig_resume_clock()

        switcher._cancel_active_callbacks = _spy_cancel_callbacks  # type: ignore[method-assign,SLF001]
        switcher._drop_cover = _spy_drop_cover  # type: ignore[method-assign,SLF001]
        stack.setCurrentIndex = _spy_set_index  # type: ignore[method-assign]
        switcher._resume_clock = _spy_resume_clock  # type: ignore[method-assign,SLF001]

        assert switcher.conclude("验证重入与收敛顺序", log=False) is True
        app.processEvents()

        assert not switcher.busy
        assert not switcher._finishing  # noqa: SLF001
        assert stack.currentIndex() == 1
        assert switcher._cover is None  # noqa: SLF001
        assert cov._old_snapshot is None and cov._new_snapshot is None  # noqa: SLF001
        assert not is_breathing_clock_suspended()
        assert switched_calls == [1]

        step_names = [name for name, _ in events]
        assert step_names == [
            "cancel_callbacks",
            "setCurrentIndex",
            "drop_cover",
            "resume_clock",
            "land",
        ]
        # 验证取消回调、销毁覆盖层与恢复时钟时 _busy 仍为 True，到了 _land 时 _busy 已置为 False 且时钟已恢复
        assert events[0][1] is True
        assert events[2][1] is True
        assert events[3][1] is True
        assert events[4][1] == (1, False, False)
    finally:
        _cleanup_widgets(app, host)
        reset_materials_runtime_for_tests()


def test_page_cover_start_property_anim_boundaries():
    """验证 _PageCover._start_property_anim 在时长耗尽、取消竞态与中途快进边界下零残留收尾。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])

    host = QWidget()
    host.resize(240, 160)
    host.show()
    app.processEvents()

    try:
        # 1. elapsed_ms >= ms：不创建未启动的 QPropertyAnimation 进 _KEEP，异步回调一次即完成
        cov_expired = _PageCover(host)
        cov_expired.show()
        done_expired: list[int] = []
        cov_expired.play_transition(
            ms=80,
            on_done=lambda: done_expired.append(1),
            started_at=time.monotonic() - 1.0,
        )
        assert id(cov_expired) not in _KEEP
        assert cov_expired.transitionProgress == pytest.approx(1.0)
        QTest.qWait(30)
        app.processEvents()
        assert done_expired == [1]
        cov_expired.hide()
        cov_expired.deleteLater()
        app.processEvents()

        # 2. 时长耗尽但尚未进入事件循环前被 cancel()：不再触发延迟回调
        cov_cancelled = _PageCover(host)
        cov_cancelled.show()
        done_cancelled: list[int] = []
        cov_cancelled.play_transition(
            ms=0,
            on_done=lambda: done_cancelled.append(1),
        )
        cov_cancelled.cancel()
        QTest.qWait(30)
        app.processEvents()
        assert done_cancelled == []
        cov_cancelled.hide()
        cov_cancelled.deleteLater()
        app.processEvents()

        # 3. 16 <= elapsed_ms < ms：start() 后快进时间轴，按剩余时间正常完成并清理 _KEEP
        cov_mid = _PageCover(host)
        cov_mid.show()
        done_mid: list[int] = []
        cov_mid.play_transition(
            ms=140,
            on_done=lambda: done_mid.append(1),
            started_at=time.monotonic() - 0.06,
        )
        assert id(cov_mid) in _KEEP
        deadline = time.monotonic() + 1.0
        while not done_mid and time.monotonic() < deadline:
            QTest.qWait(10)
        app.processEvents()
        assert done_mid == [1]
        assert cov_mid.transitionProgress == pytest.approx(1.0)
        assert id(cov_mid) not in _KEEP
        cov_mid.hide()
        cov_mid.deleteLater()
        app.processEvents()
    finally:
        _cleanup_widgets(app, host)


@pytest.mark.parametrize("trigger_phase", ["old_snapshot", "new_snapshot"])
def test_stack_switcher_convergence_during_snapshot_capture(tmp_path, monkeypatch, trigger_phase):
    """验证旧页或目标页快照采集期间同步触发容器 Resize 收敛后，绝不创建残留覆盖层遮挡真实页面。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv(STATE_ENV, str(tmp_path / "ui_state.ini"))
    reset_materials_runtime_for_tests()

    host = QWidget()
    host.resize(340, 220)
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    stack = QStackedWidget(host)
    layout.addWidget(stack)

    triggered: list[str] = []

    class _DynamicPage(QWidget):
        def __init__(self, color: QColor, *, resize_on_capture: bool = False) -> None:
            super().__init__()
            self._color = color
            self._resize_on_capture = resize_on_capture

        def set_color(self, color: QColor) -> None:
            self._color = color

        def paintEvent(self, _event) -> None:  # noqa: N802
            if self._resize_on_capture and switcher.busy:
                self._resize_on_capture = False
                triggered.append(trigger_phase)
                stack.resize(stack.width() - 20, stack.height() - 10)
            with QPainter(self) as p:
                p.fillRect(self.rect(), self._color)

    page0 = _DynamicPage(QColor(255, 0, 0), resize_on_capture=(trigger_phase == "old_snapshot"))
    page1 = _DynamicPage(QColor(0, 0, 255), resize_on_capture=(trigger_phase == "new_snapshot"))
    stack.addWidget(page0)
    stack.addWidget(page1)

    switcher = StackSwitcher(stack, host)
    switched_calls: list[int] = []
    switcher.on_switched(switched_calls.append)

    clk = breathing_clock(create=True)
    assert clk is not None
    clk.allow_offscreen = True

    host.show()
    app.processEvents()
    # 确保 page0 在初始显示后处于已武装状态，不会在初次 show 时误触发
    page0._resize_on_capture = trigger_phase == "old_snapshot"  # noqa: SLF001

    try:
        assert switcher.switch(1, animate=True) is True
        assert triggered == [trigger_phase]
        assert not switcher.busy
        assert switcher._cover is None  # noqa: SLF001
        assert stack.currentIndex() == 1
        assert not is_breathing_clock_suspended()
        assert switched_calls == [1]

        # 等待超过原动画周期，核验没有孤儿覆盖层且仅通知一次
        QTest.qWait(350)
        app.processEvents()
        assert not switcher.busy
        assert switcher._cover is None  # noqa: SLF001
        assert switched_calls == [1]
        covers = stack.findChildren(_PageCover)
        assert all(not c.isVisible() for c in covers)
        assert all(
            c._old_snapshot is None and c._new_snapshot is None and c._layer_buf is None  # noqa: SLF001
            for c in covers
        )

        # 修改目标页颜色并重绘，确认真实页面像素更新未被残留覆盖层遮挡
        expected_green = QColor(0, 255, 0)
        page1.set_color(expected_green)
        page1.repaint()
        app.processEvents()
        img = stack.grab().toImage()
        dpr = max(1.0, float(stack.devicePixelRatioF()))
        cx = int(round((stack.width() / 2.0) * dpr))
        cy = int(round((stack.height() / 2.0) * dpr))
        assert img.pixelColor(cx, cy) == expected_green
    finally:
        _cleanup_widgets(app, host)
        reset_materials_runtime_for_tests()


def test_stack_switcher_crossfade_overlap_weights_no_backdrop_bleed(tmp_path, monkeypatch):
    """验证纯红/纯蓝不透明快照在纯白底色下的双层叠化重叠区权重严格为 (1 - p) * old + p * new，零底色泄漏。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv(STATE_ENV, str(tmp_path / "ui_state.ini"))
    reset_materials_runtime_for_tests()

    host = QWidget()
    host.resize(320, 180)
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    stack = QStackedWidget(host)
    pal = stack.palette()
    pal.setColor(stack.backgroundRole(), QColor(255, 255, 255))
    stack.setPalette(pal)
    stack.setAutoFillBackground(True)
    layout.addWidget(stack)

    class _SolidPage(QWidget):
        def __init__(self, color: QColor) -> None:
            super().__init__()
            self._color = color

        def paintEvent(self, _event) -> None:  # noqa: N802
            with QPainter(self) as p:
                p.fillRect(self.rect(), self._color)

    stack.addWidget(_SolidPage(QColor(255, 0, 0)))
    stack.addWidget(_SolidPage(QColor(0, 0, 255)))

    switcher = StackSwitcher(stack, host)
    host.show()
    app.processEvents()

    dpr = max(1.0, float(stack.devicePixelRatioF()))
    cx = int(round((stack.width() / 2.0) * dpr))
    cy = int(round((stack.height() / 2.0) * dpr))

    try:
        # 1. 正向 0(红) -> 1(蓝) 多进度中间帧重叠区混合权重核验
        assert switcher.switch(1, animate=True) is True
        cov_fwd = switcher._cover  # noqa: SLF001
        assert cov_fwd is not None and cov_fwd.reverse is False
        cov_fwd._cleanup_anim()  # noqa: SLF001
        for p in (0.0, 0.25, 0.5, 0.75, 1.0):
            cov_fwd.transitionProgress = p
            cov_fwd.repaint()
            col = cov_fwd.grab().toImage().pixelColor(cx, cy)
            exp_r = round(255 * (1.0 - p))
            exp_b = round(255 * p)
            assert col.green() <= 2
            assert abs(col.red() - exp_r) <= 3
            assert abs(col.blue() - exp_b) <= 3
        switcher.conclude("核验正向叠化混合权重")
        app.processEvents()
        assert cov_fwd._old_snapshot is None  # noqa: SLF001
        assert cov_fwd._new_snapshot is None  # noqa: SLF001
        assert cov_fwd._layer_buf is None  # noqa: SLF001

        # 2. 反向 1(蓝) -> 0(红) 多进度中间帧重叠区混合权重核验
        assert switcher.switch(0, animate=True) is True
        cov_back = switcher._cover  # noqa: SLF001
        assert cov_back is not None and cov_back.reverse is True
        cov_back._cleanup_anim()  # noqa: SLF001
        for p in (0.0, 0.25, 0.5, 0.75, 1.0):
            cov_back.transitionProgress = p
            cov_back.repaint()
            col = cov_back.grab().toImage().pixelColor(cx, cy)
            exp_r = round(255 * p)
            exp_b = round(255 * (1.0 - p))
            assert col.green() <= 2
            assert abs(col.red() - exp_r) <= 3
            assert abs(col.blue() - exp_b) <= 3
        switcher.conclude("核验反向叠化混合权重")
        app.processEvents()
        assert cov_back._old_snapshot is None  # noqa: SLF001
        assert cov_back._new_snapshot is None  # noqa: SLF001
        assert cov_back._layer_buf is None  # noqa: SLF001
    finally:
        _cleanup_widgets(app, host)
        reset_materials_runtime_for_tests()


@pytest.mark.parametrize("trigger_phase", ["old_snapshot", "new_snapshot"])
def test_stack_switcher_reentrant_same_target_no_orphan_cover(tmp_path, monkeypatch, trigger_phase):
    """复现 0→1 抓图期间 Resize 落位后，on_switched 同步瞬切 0 再切 1 时旧请求绝不覆盖新 _cover 或残留遮挡实时页。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv(STATE_ENV, str(tmp_path / "ui_state.ini"))
    reset_materials_runtime_for_tests()

    host = QWidget()
    host.resize(340, 220)
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    stack = QStackedWidget(host)
    layout.addWidget(stack)

    triggered: list[str] = []

    class _DynamicPage(QWidget):
        def __init__(self, color: QColor, *, resize_on_capture: bool = False) -> None:
            super().__init__()
            self._color = color
            self._resize_on_capture = resize_on_capture

        def set_color(self, color: QColor) -> None:
            self._color = color

        def paintEvent(self, _event) -> None:  # noqa: N802
            if self._resize_on_capture and switcher.busy:
                self._resize_on_capture = False
                triggered.append(trigger_phase)
                stack.resize(stack.width() - 20, stack.height() - 10)
            with QPainter(self) as p:
                p.fillRect(self.rect(), self._color)

    page0 = _DynamicPage(QColor(255, 0, 0), resize_on_capture=(trigger_phase == "old_snapshot"))
    page1 = _DynamicPage(QColor(0, 0, 255), resize_on_capture=(trigger_phase == "new_snapshot"))
    stack.addWidget(page0)
    stack.addWidget(page1)

    switcher = StackSwitcher(stack, host)
    switched_calls: list[int] = []
    reentrant_covers: list[_PageCover | None] = []
    reentered = False

    def _on_switched(idx: int) -> None:
        nonlocal reentered
        switched_calls.append(idx)
        if not reentered and idx == 1:
            reentered = True
            assert not switcher.busy
            assert switcher.switch(0, animate=False) is True
            assert switcher.switch(1, animate=True) is True
            reentrant_covers.append(switcher._cover)  # noqa: SLF001

    switcher.on_switched(_on_switched)

    clk = breathing_clock(create=True)
    assert clk is not None
    clk.allow_offscreen = True

    host.show()
    app.processEvents()
    # 确保 page0 在初始显示后处于已武装状态，仅在 switch() 期间触发
    page0._resize_on_capture = trigger_phase == "old_snapshot"  # noqa: SLF001

    try:
        assert switcher.switch(1, animate=True) is True
        assert triggered == [trigger_phase]
        assert reentered is True
        assert len(reentrant_covers) == 1
        cov_reentered = reentrant_covers[0]
        assert cov_reentered is not None
        assert cov_reentered.req_id >= 2
        # 外层旧抓图返回后，绝不能覆写重入新请求的 _cover，也不允许存在双份可见覆盖层
        assert switcher._cover is cov_reentered  # noqa: SLF001
        visible_covers = [c for c in stack.findChildren(_PageCover) if c.isVisible()]
        assert visible_covers == [cov_reentered]

        _wait_for_switcher(switcher)
        QTest.qWait(350)
        app.processEvents()

        assert switched_calls == [1, 0, 1]
        assert not switcher.busy
        assert switcher._cover is None  # noqa: SLF001
        assert stack.currentIndex() == 1
        assert not is_breathing_clock_suspended()
        covers = stack.findChildren(_PageCover)
        assert all(not c.isVisible() for c in covers)
        assert all(
            c._old_snapshot is None and c._new_snapshot is None and c._layer_buf is None  # noqa: SLF001
            for c in covers
        )

        # 修改实时页颜色并重绘，验证真实页面未被任何残留快照遮挡、可正常刷新
        expected_green = QColor(0, 255, 0)
        page1.set_color(expected_green)
        page1.repaint()
        app.processEvents()
        img = stack.grab().toImage()
        dpr = max(1.0, float(stack.devicePixelRatioF()))
        cx = int(round((stack.width() / 2.0) * dpr))
        cy = int(round((stack.height() / 2.0) * dpr))
        assert img.pixelColor(cx, cy) == expected_green
    finally:
        _cleanup_widgets(app, host)
        reset_materials_runtime_for_tests()


def test_stack_switcher_stale_callback_and_cover_rejected(tmp_path, monkeypatch):
    """验证过期 req_id 的回调（_run/_after_out/_after_in）及过期 _PageCover 均被拦截且自动退场。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv(STATE_ENV, str(tmp_path / "ui_state.ini"))
    reset_materials_runtime_for_tests()

    host = QWidget()
    host.resize(320, 180)
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    stack = QStackedWidget(host)
    layout.addWidget(stack)

    class _SolidPage(QWidget):
        def __init__(self, color: QColor) -> None:
            super().__init__()
            self._color = color

        def set_color(self, color: QColor) -> None:
            self._color = color

        def paintEvent(self, _event) -> None:  # noqa: N802
            with QPainter(self) as p:
                p.fillRect(self.rect(), self._color)

    page0 = _SolidPage(QColor(255, 0, 0))
    page1 = _SolidPage(QColor(0, 0, 255))
    stack.addWidget(page0)
    stack.addWidget(page1)

    switcher = StackSwitcher(stack, host)
    switched_calls: list[int] = []
    switcher.on_switched(switched_calls.append)

    host.show()
    app.processEvents()

    try:
        assert switcher.switch(1, animate=True) is True
        active_cover = switcher._cover  # noqa: SLF001
        assert active_cover is not None and active_cover.req_id >= 1
        stale_req_id = active_cover.req_id + 100

        # 1. 过期 req_id 尝试执行 _run / _after_out / _after_in 均被拒，不干扰当前请求
        ran_stale: list[int] = []
        switcher._run("过期回调", lambda: ran_stale.append(1), req_id=stale_req_id)  # noqa: SLF001
        switcher._after_out(1, stale_req_id)  # noqa: SLF001
        switcher._after_in(1, stale_req_id)  # noqa: SLF001
        assert ran_stale == []
        assert switcher.busy is True
        assert switcher._cover is active_cover  # noqa: SLF001
        assert switched_calls == []

        # 2. 过期 _PageCover 即使被错误保留并尝试绘制或播放过渡，也会立即清快照自退且不触发回调
        stale_cover = _PageCover(
            stack,
            req_id=stale_req_id,
            is_request_valid=lambda: switcher._is_cover_request_valid(stale_req_id),  # noqa: SLF001
        )
        snap_a = QPixmap(stack.size())
        snap_a.fill(QColor(255, 0, 0))
        snap_b = QPixmap(stack.size())
        snap_b.fill(QColor(0, 0, 255))
        stale_cover.set_snapshots(snap_a, snap_b)
        stale_done: list[int] = []
        stale_cover.show()
        stale_cover.repaint()
        stale_cover.play_transition(ms=40, on_done=lambda: stale_done.append(1))
        assert id(stale_cover) not in _KEEP
        assert stale_cover._old_snapshot is None and stale_cover._new_snapshot is None  # noqa: SLF001

        _wait_for_switcher(switcher)
        QTest.qWait(100)
        app.processEvents()

        assert stale_done == []
        assert not is_alive(stale_cover) or not stale_cover.isVisible()
        assert switched_calls == [1]
        assert not switcher.busy
        assert switcher._cover is None  # noqa: SLF001

        expected_green = QColor(0, 255, 0)
        page1.set_color(expected_green)
        page1.repaint()
        app.processEvents()
        img = stack.grab().toImage()
        dpr = max(1.0, float(stack.devicePixelRatioF()))
        cx = int(round((stack.width() / 2.0) * dpr))
        cy = int(round((stack.height() / 2.0) * dpr))
        assert img.pixelColor(cx, cy) == expected_green
    finally:
        _cleanup_widgets(app, host)
        reset_materials_runtime_for_tests()
