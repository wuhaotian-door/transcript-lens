"""v2.0.2 前端晨雾高级材质与低频呼吸动效体系测试。"""

from __future__ import annotations

import ast
import os
import re
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QEnterEvent, QFontMetrics, QHoverEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QLabel,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.crypto_store import CryptoStore
from ui.anim import LOCK_TIMEOUT_MS, StackSwitcher, apply_shadow, make_card
from ui.login_window import LoginWindow
from ui.main_window import MainWindow
from ui.materials import (
    DEFAULT_STATIC_PHASE,
    REVEAL_FRAME_INTERVAL_MS,
    AmbientSurfaceFrame,
    AppearancePrefs,
    BreathingIndicator,
    RevealHighlightFilter,
    STATE_ENV,
    StreamingClarityController,
    _RevealOverlay,
    appearance_prefs,
    breathing_clock,
    install_reveal,
    is_breathing_clock_suspended,
    load_appearance_prefs,
    make_glass_card,
    reset_materials_runtime_for_tests,
    save_appearance_prefs,
    set_appearance_prefs,
)
from ui.pages.settings_page import SettingsPage
from ui.splash import SplashScreen
from ui.welcome import WelcomeWindow
from ui.widgets.workbench_ring import WorkbenchRingChart

REPO_ROOT = Path(__file__).resolve().parents[1]
_MARKDOWN_PATTERNS = ("**", "__", "`")
_VERSION_LITERAL_RE = re.compile(r"^v?\d+\.\d+(\.\d+)*$")
_ALLOWED_CHROME_SYMBOLS = frozenset({"✕", "❐", "☆", "✓", "★"})


def _find_disallowed_emoji(
    text: str,
    *,
    allowed_bmp: frozenset[str] = frozenset(),
) -> list[str]:
    """检查字符串中是否包含彩色 emoji、变体选择符或未授权杂项符号。"""
    hits: list[str] = []
    for ch in text:
        if ch in allowed_bmp:
            continue
        code = ord(ch)
        if code >= 0x1F000 or code in (0xFE0F, 0x200D) or (0x2600 <= code <= 0x27BF):
            hits.append(f"{ch!r}(U+{code:04X})")
    return hits


@pytest.fixture(scope="module")
def qt_app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture(autouse=True)
def clean_materials_state(tmp_path, monkeypatch):
    ini_file = tmp_path / "ui_state.ini"
    monkeypatch.setenv(STATE_ENV, str(ini_file))
    reset_materials_runtime_for_tests()
    yield ini_file
    reset_materials_runtime_for_tests()


def _collect_ui_texts(root: QWidget) -> list[str]:
    texts: list[str] = []
    for widget in [root, *root.findChildren(QWidget)]:
        if isinstance(widget, (QLabel, QPushButton, QCheckBox, QToolButton)):
            if widget.text():
                texts.append(widget.text())
        tip = widget.toolTip()
        if tip:
            texts.append(tip)
    return texts


def test_materials_import_has_no_timer_or_disk_side_effect(clean_materials_state):
    assert breathing_clock(create=False) is None
    assert not clean_materials_state.exists()
    assert appearance_prefs() == AppearancePrefs(True, True)


def test_appearance_prefs_roundtrip_ini(clean_materials_state):
    assert load_appearance_prefs() == AppearancePrefs(True, True)
    saved = save_appearance_prefs(AppearancePrefs(ambient_materials=False, breathing_motion=True))
    assert saved == clean_materials_state
    assert clean_materials_state.exists()
    assert load_appearance_prefs() == AppearancePrefs(ambient_materials=False, breathing_motion=True)

    updated = set_appearance_prefs(ambient_materials=True, breathing_motion=False, persist=True)
    assert updated == AppearancePrefs(ambient_materials=True, breathing_motion=False)
    assert load_appearance_prefs() == updated


def test_breathing_clock_offscreen_static_and_auto_pause_resume(qt_app):
    dot = BreathingIndicator("primary")
    dot.show()
    qt_app.processEvents()

    clock = breathing_clock(create=False)
    assert clock is not None
    assert clock.subscriber_count >= 1
    assert clock.visible_subscriber_count >= 1
    # offscreen / headless 平台默认静止，避免离屏测试白耗时钟
    if (qt_app.platformName() or "").lower() in {"offscreen", "minimal", "minimalegl"}:
        assert not clock.is_running

    # 显式放开 offscreen 后，可见即启、隐藏即停、关闭总开关即停
    clock.allow_offscreen = True
    assert clock.is_running

    seen_phases: list[float] = []
    clock.ticked.connect(seen_phases.append)
    p1 = clock.step_for_test(1600)
    assert 0.0 <= p1 <= 1.0
    assert seen_phases

    dot.hide()
    qt_app.processEvents()
    assert not clock.is_running

    dot.show()
    qt_app.processEvents()
    assert clock.is_running

    set_appearance_prefs(breathing_motion=False, persist=False)
    assert not clock.is_running
    assert clock.phase == pytest.approx(DEFAULT_STATIC_PHASE)

    dot.close()
    dot.deleteLater()
    qt_app.processEvents()


@pytest.mark.parametrize(
    "variant",
    ("sidebar", "masthead", "login_brand", "welcome", "page_hero", "glass_card", "ai_banner"),
)
def test_ambient_surface_offscreen_render_and_maximized_corners(qt_app, variant):
    frame = AmbientSurfaceFrame(variant)
    frame.resize(260, 180)
    # 挂载外部阴影验证与材质层零 graphicsEffect 冲突
    apply_shadow(frame)
    assert isinstance(frame.graphicsEffect(), QGraphicsDropShadowEffect)
    assert not isinstance(frame.graphicsEffect(), QGraphicsOpacityEffect)

    frame.show()
    qt_app.processEvents()
    pix = frame.grab()
    assert not pix.isNull()
    assert pix.width() == 260 and pix.height() == 180

    if variant in ("sidebar", "login_brand"):
        assert any(r > 0 for r in frame.current_corners)
        frame.setProperty("tlMaximized", "true")
        qt_app.processEvents()
        assert frame.current_corners == (0.0, 0.0, 0.0, 0.0)
        frame.setProperty("tlMaximized", "false")
        qt_app.processEvents()
        assert any(r > 0 for r in frame.current_corners)

    # 关闭材质开关后仍能正常退化渲染
    set_appearance_prefs(ambient_materials=False, persist=False)
    pix_plain = frame.grab()
    assert not pix_plain.isNull()

    frame.close()
    frame.deleteLater()
    qt_app.processEvents()


def test_reveal_highlight_real_mouse_move_and_no_effect_conflict(qt_app):
    card = make_card(shadow=True)
    card.resize(240, 120)
    reveal = install_reveal(card, radius=12, tone="primary")
    assert isinstance(reveal, RevealHighlightFilter)
    assert isinstance(card.graphicsEffect(), QGraphicsDropShadowEffect)

    card.show()
    qt_app.processEvents()

    # 遵循 AGENTS §4h：用真实鼠标移动事件验证 eventFilter
    QTest.mouseMove(card, QPoint(90, 50))
    qt_app.processEvents()
    assert reveal.active_position is not None
    assert reveal.active_position.x() == pytest.approx(90.0, abs=2.0)

    pix = card.grab()
    assert not pix.isNull()

    # 禁用卡片或鼠标离开后自动清除微光
    card.setEnabled(False)
    qt_app.processEvents()
    assert reveal.active_position is None

    card.setEnabled(True)
    enter = QEnterEvent(QPointF(40, 30), QPointF(40, 30), QPointF(40, 30))
    QApplication.sendEvent(card, enter)
    QTest.mouseMove(card, QPoint(40, 30))
    qt_app.processEvents()
    assert reveal.active_position is not None

    QApplication.sendEvent(card, QEvent(QEvent.Type.Leave))
    qt_app.processEvents()
    assert reveal.active_position is None

    card.close()
    card.deleteLater()
    qt_app.processEvents()


def test_workbench_ring_and_splash_welcome_offscreen_render(qt_app):
    ring = WorkbenchRingChart([("一班", 32), ("二班", 28), ("三班", 19)], "人")
    ring.resize(320, 160)
    ring.show()
    qt_app.processEvents()
    assert ring.ring.graphicsEffect() is None
    assert not ring.grab().isNull()

    splash = SplashScreen()
    assert not splash._pixmap.isNull()  # noqa: SLF001

    welcome = WelcomeWindow("张老师")
    welcome.show()
    qt_app.processEvents()
    welcome_card = welcome.findChild(AmbientSurfaceFrame, "WelcomeCard")
    assert welcome_card is not None
    assert isinstance(welcome_card.graphicsEffect(), QGraphicsDropShadowEffect)
    assert not welcome.grab().isNull()

    for w in (ring, splash, welcome):
        w.close()
        w.deleteLater()
    qt_app.processEvents()


def test_main_login_settings_integration_and_redlines(qt_app, tmp_path, clean_materials_state):
    store = CryptoStore(tmp_path / "vault", iterations=2000)
    store.register("teacher_mat", "synthetic-pass-202")

    login = LoginWindow(store=store, root=str(tmp_path / "vault"))
    brand = login.findChild(AmbientSurfaceFrame, "LoginBrand")
    assert brand is not None
    assert not isinstance(brand.graphicsEffect(), QGraphicsOpacityEffect)

    window = MainWindow(store=store, root=str(tmp_path / "vault"))
    window.set_user("teacher_mat")
    sidebar = window.findChild(AmbientSurfaceFrame, "Sidebar")
    assert sidebar is not None
    masthead = window.workbench_page.findChild(AmbientSurfaceFrame, "WorkbenchMasthead")
    assert masthead is not None

    # 确认页面容器均未挂 QGraphicsOpacityEffect
    for idx in range(window._stack.count()):  # noqa: SLF001
        page = window._stack.widget(idx)  # noqa: SLF001
        assert not isinstance(page.graphicsEffect(), QGraphicsOpacityEffect)

    # 设置页外观开关联动持久化到 ui_state.ini
    settings: SettingsPage = window.settings_page
    assert settings._ambient_box.isChecked() is True  # noqa: SLF001
    assert settings._breathing_box.isChecked() is True  # noqa: SLF001
    settings._breathing_box.setChecked(False)  # noqa: SLF001
    qt_app.processEvents()
    assert load_appearance_prefs() == AppearancePrefs(ambient_materials=True, breathing_motion=False)
    assert appearance_prefs() == AppearancePrefs(ambient_materials=True, breathing_motion=False)

    # 文案红线：零 Markdown 记号，零「激活」字样，零 emoji
    for host in (login, window, settings):
        for text in _collect_ui_texts(host):
            for bad in _MARKDOWN_PATTERNS:
                assert bad not in text, f"界面文案包含 Markdown 符号 {bad!r}: {text!r}"
            assert "激活" not in text, f"界面文案包含禁用词「激活」: {text!r}"
            bad_emoji = _find_disallowed_emoji(text, allowed_bmp=_ALLOWED_CHROME_SYMBOLS)
            assert not bad_emoji, f"界面文案包含未授权 emoji/符号 {bad_emoji}: {text!r}"

    for host in (login, window):
        host.close()
        host.deleteLater()
    qt_app.processEvents()


def test_main_window_shared_sidebar_and_topbar_redlines(qt_app, tmp_path, clean_materials_state):
    """共享侧栏与顶栏守卫：零 emoji、字体可渲染、不截断、零透明度效果且切页标题同步。"""
    from ui.main_window import NAV_ITEMS, SIDEBAR_WIDTH

    qss = (REPO_ROOT / "ui" / "styles.qss").read_text(encoding="utf-8")
    prev_qss = qt_app.styleSheet()
    qt_app.setStyleSheet(qss)

    store = CryptoStore(tmp_path / "vault_nav_guard", iterations=2000)
    store.register("teacher_nav_guard", "synthetic-pass-202")

    window = MainWindow(store=store, root=str(tmp_path / "vault_nav_guard"))
    window.set_user("teacher_nav_guard")
    window.resize(1240, 780)
    window.show()
    qt_app.processEvents()

    try:
        assert window.nav_count == len(NAV_ITEMS)
        assert len(window._nav_buttons) == len(NAV_ITEMS)  # noqa: SLF001

        for region_name, region in (
            ("Sidebar", window._sidebar),  # noqa: SLF001
            ("TopBar", window._topbar),  # noqa: SLF001
        ):
            assert region is not None
            assert not isinstance(region.graphicsEffect(), QGraphicsOpacityEffect)
            for child in region.findChildren(QWidget):
                assert not isinstance(child.graphicsEffect(), QGraphicsOpacityEffect), (
                    f"{region_name} 子控件 {type(child).__name__}#{child.objectName()} 禁止挂 QGraphicsOpacityEffect"
                )
            for text in _collect_ui_texts(region):
                for bad in _MARKDOWN_PATTERNS:
                    assert bad not in text, f"{region_name} 含 Markdown 符号 {bad!r}: {text!r}"
                assert "激活" not in text, f"{region_name} 含禁用词「激活」: {text!r}"
                assert not _VERSION_LITERAL_RE.match(text.strip()), f"{region_name} 含版本号字面量: {text!r}"
                bad_emoji = _find_disallowed_emoji(text, allowed_bmp=_ALLOWED_CHROME_SYMBOLS)
                assert not bad_emoji, f"{region_name} 含未授权 emoji/符号 {bad_emoji}: {text!r}"

        for idx, ((key, item_text), btn) in enumerate(zip(NAV_ITEMS, window._nav_buttons)):  # noqa: SLF001
            assert btn.isVisible(), f"侧栏按钮 {key} 不可见"
            assert btn.text() == item_text
            if key == "party":
                assert item_text == "☆  党员发展"
                allowed = frozenset({"☆"})
            else:
                allowed = frozenset()
            for field_text in (item_text, btn.text(), btn.toolTip(), btn.accessibleName()):
                bad_emoji = _find_disallowed_emoji(field_text, allowed_bmp=allowed)
                assert not bad_emoji, f"侧栏导航项 {key} 含 emoji/禁用符号 {bad_emoji}: {field_text!r}"
                for bad in _MARKDOWN_PATTERNS:
                    assert bad not in field_text
                assert "激活" not in field_text
                assert not _VERSION_LITERAL_RE.match(field_text.strip())

            prefix = item_text[0]
            fm = QFontMetrics(btn.font())
            if (qt_app.platformName() or "").lower() not in {"offscreen", "minimal", "minimalegl"}:
                assert fm.inFont(prefix), f"侧栏符号 {prefix!r} (U+{ord(prefix):04X}) 在当前字体中缺字"
            assert not btn.grab().isNull()
            # NavButton 左 border 4px + 左右 padding (16 + 14) = 34px，须保证不水平裁切
            assert btn.width() <= SIDEBAR_WIDTH
            assert fm.horizontalAdvance(btn.text()) + 34 <= btn.width(), (
                f"侧栏按钮 {item_text!r} 文字宽度超出可用宽度: text_w={fm.horizontalAdvance(btn.text())}, btn_w={btn.width()}"
            )

            window._switcher.switch(idx, animate=False)  # noqa: SLF001
            qt_app.processEvents()
            expected_title = item_text.split()[-1]
            assert window._top_page_label.text() == expected_title  # noqa: SLF001
            assert not _find_disallowed_emoji(window._top_page_label.text())  # noqa: SLF001
    finally:
        window.close()
        window.deleteLater()
        qt_app.setStyleSheet(prev_qss)
        qt_app.processEvents()


def test_window_shadow_is_painted_and_decoupled_from_content(qt_app, tmp_path, clean_materials_state):
    """窗口阴影必须自绘在 ``WindowShadowHost`` 上，根容器不得挂 graphicsEffect。

    整窗 ``QGraphicsDropShadowEffect`` 会把内容（含所有子控件）重定向进离屏
    pixmap：鼠标微光 / 呼吸光斑每重绘一次，整窗就重新光栅化一遍，且离屏路径
    没有 ClearType —— 现场表现是"鼠标一动，窗口和字一起发颤"。几何断言全绿
    也发现不了（与 AGENTS §17 同类根因）。
    """
    from ui.frameless import SHADOW_MARGIN, WindowShadowHost

    store = CryptoStore(tmp_path / "vault_shadow", iterations=2000)
    store.register("teacher_shadow", "synthetic-pass-202")

    window = MainWindow(store=store, root=str(tmp_path / "vault_shadow"))
    window.set_user("teacher_shadow")
    window.resize(1200, 760)
    window.setWindowOpacity(1.0)
    window.show()
    import time

    deadline = time.monotonic() + 0.8
    while time.monotonic() < deadline:
        qt_app.processEvents()
        time.sleep(0.01)

    host = window._root.parentWidget()  # noqa: SLF001
    assert isinstance(host, WindowShadowHost)
    assert window._root.graphicsEffect() is None  # noqa: SLF001
    assert host.graphicsEffect() is None
    assert window._root.mapTo(host, QPoint(0, 0)) == QPoint(SHADOW_MARGIN, SHADOW_MARGIN)  # noqa: SLF001

    # 阴影真的画在留白区（不是一片空白）
    image = host.grab().toImage()
    assert not image.isNull()
    alpha_max = 0
    probe_y = max(0, SHADOW_MARGIN // 2)
    for x in range(0, image.width(), 5):
        alpha_max = max(alpha_max, image.pixelColor(x, probe_y).alpha())
    assert alpha_max > 0, "窗口留白区没有画出阴影"

    # 内容区重绘（悬停微光）不得重建阴影缓存 —— 阴影与内容解耦。
    # 宿主本身可能因窗口合成被重绘，但只允许复用缓存 pixmap。
    stats = {"rebuilds": 0}
    orig_shadow_pixmap = WindowShadowHost._shadow_pixmap  # noqa: SLF001

    def _counting_shadow_pixmap(self, frame_rect):
        if self._cache_key is None or self._cache is None:
            stats["rebuilds"] += 1
        return orig_shadow_pixmap(self, frame_rect)

    WindowShadowHost._shadow_pixmap = _counting_shadow_pixmap  # type: ignore[method-assign,SLF001]
    try:
        qt_app.processEvents()
        stats["rebuilds"] = 0
        cards = [
            w
            for w in window.findChildren(QWidget)
            if w.isVisible() and hasattr(w, "_tl_reveal_filter")
        ]
        assert cards, "工作台未找到启用微光的卡片"
        for i in range(12):
            card = cards[i % len(cards)]
            pt = QPoint(card.width() // 2, card.height() // 2)
            QTest.mouseMove(card, pt)
            QApplication.sendEvent(
                card,
                QHoverEvent(
                    QEvent.Type.HoverMove,
                    QPointF(pt),
                    QPointF(card.mapToGlobal(pt)),
                    QPointF(pt),
                ),
            )
            qt_app.processEvents()
        assert stats["rebuilds"] == 0, f"悬停重绘重建了阴影缓存（{stats['rebuilds']} 次）"
    finally:
        WindowShadowHost._shadow_pixmap = orig_shadow_pixmap  # type: ignore[method-assign,SLF001]

    # 登录窗同源：同一个 build_root_frame
    login = LoginWindow(store=store, root=str(tmp_path / "vault_shadow"))
    assert isinstance(login._card.parentWidget(), WindowShadowHost)  # noqa: SLF001
    assert login._card.graphicsEffect() is None  # noqa: SLF001

    login.close()
    login.deleteLater()
    window.close()
    window.deleteLater()
    qt_app.processEvents()


def test_styles_qss_and_materials_source_invariants():
    qss = (REPO_ROOT / "ui" / "styles.qss").read_text(encoding="utf-8")
    assert "#3B82F6" in qss
    root_match = re.search(r"QFrame#WindowRoot\s*\{[^}]*background:\s*(#[0-9A-Fa-f]{6})", qss)
    cover_match = re.search(r"QWidget#PageCover\s*\{[^}]*background:\s*(#[0-9A-Fa-f]{6})", qss)
    assert root_match is not None and cover_match is not None
    assert root_match.group(1).upper() == cover_match.group(1).upper()

    materials_src = (REPO_ROOT / "ui" / "materials.py").read_text(encoding="utf-8")
    tree = ast.parse(materials_src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            assert node.id != "QGraphicsOpacityEffect"
        elif isinstance(node, ast.Attribute):
            assert node.attr != "QGraphicsOpacityEffect"
        elif isinstance(node, ast.alias):
            assert node.name != "QGraphicsOpacityEffect"
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            val = node.value.strip()
            assert not _VERSION_LITERAL_RE.match(val), f"ui/materials.py 禁止出现版本号字面量: {val!r}"


def test_streaming_clarity_blur_to_clear_lifecycle(qt_app, clean_materials_state):
    from ui.widgets.profile_reading import ProfileDocument

    doc = ProfileDocument(conversation=True)
    doc.resize(420, 180)
    doc.show()
    qt_app.processEvents()

    clarity = doc.clarity_controller
    assert clarity is not None
    assert doc.graphicsEffect() is None
    assert doc.viewport().graphicsEffect() is None

    # offscreen 下默认静默，开启 allow_offscreen 验证完整渐显聚焦状态机
    clarity.allow_offscreen = True
    doc.stream_chunk("结合学校学业预警制度，", start_entry=True, prefix="朝夕助手：", tone="assistant")
    doc.stream_chunk("建议优先稳住高学分必修课。", start_entry=False)
    qt_app.processEvents()

    assert clarity.active_span_count >= 1
    assert clarity.is_running
    assert len(doc.extraSelections()) >= 1
    assert "朝夕助手：结合学校学业预警制度，建议优先稳住高学分必修课。" in doc.toPlainText()
    assert not doc.grab().isNull()

    # 推进时间超过聚焦时长后，全部文字完全清晰、ExtraSelections 清空且定时器自动停转
    remaining = clarity.step_for_test(900)
    assert remaining == 0
    assert not clarity.is_running
    assert doc.extraSelections() == []

    # 关闭呼吸动效开关后不再触发过渡选区与定时器
    set_appearance_prefs(breathing_motion=False, persist=False)
    doc.stream_chunk("关闭动效后直接清晰显示。", start_entry=False)
    assert clarity.active_span_count == 0
    assert not clarity.is_running

    doc.close()
    doc.deleteLater()
    qt_app.processEvents()


def test_streaming_clarity_hide_then_show_settles_to_clear(qt_app, clean_materials_state):
    """流式视口隐藏停表后再次显示，已到达的文本必须直接落到完全清晰态，不得停留在模糊态。"""
    from ui.widgets.profile_reading import ProfileDocument

    doc = ProfileDocument(conversation=True)
    doc.resize(420, 180)
    doc.show()
    qt_app.processEvents()

    clarity = doc.clarity_controller
    clarity.allow_offscreen = True

    doc.stream_chunk("第一段正在渐显的建议。", start_entry=True, prefix="朝夕助手：", tone="assistant")
    qt_app.processEvents()
    assert clarity.active_span_count >= 1
    assert clarity.is_running
    assert len(doc.extraSelections()) >= 1

    # 场景 A：单纯隐藏停表后直接再次显示，旧文本必须直接落到完全清晰态（绝不停留在模糊态）
    doc.hide()
    qt_app.processEvents()
    assert not clarity.is_running

    doc.show()
    qt_app.processEvents()
    assert clarity.active_span_count == 0
    assert not clarity.is_running
    assert doc.extraSelections() == []
    assert not clarity._overlay.isVisible()  # noqa: SLF001

    # 场景 B：再次显示后新片段可恢复动画；隐藏期间到达新片段不重启动画，再次显示后同样完全清晰
    doc.stream_chunk("第二段过渡建议。", start_entry=False)
    qt_app.processEvents()
    assert clarity.active_span_count >= 1
    assert clarity.is_running

    doc.hide()
    qt_app.processEvents()
    assert not clarity.is_running

    doc.stream_chunk("隐藏期间到达的新内容。", start_entry=False)
    qt_app.processEvents()
    assert not clarity.is_running

    doc.show()
    qt_app.processEvents()
    assert clarity.active_span_count == 0
    assert not clarity.is_running
    assert doc.extraSelections() == []
    assert not clarity._overlay.isVisible()  # noqa: SLF001
    plain = doc.toPlainText()
    assert "第一段正在渐显的建议。" in plain
    assert "第二段过渡建议。" in plain
    assert "隐藏期间到达的新内容。" in plain

    # 再次显示后，新流式片段仍可正常触发从模糊到清晰过渡并自然收敛
    doc.stream_chunk("显示后的后续片段。", start_entry=False)
    qt_app.processEvents()
    assert clarity.active_span_count >= 1
    assert clarity.is_running
    assert clarity.step_for_test(900) == 0
    assert doc.extraSelections() == []

    doc.close()
    doc.deleteLater()
    qt_app.processEvents()


def test_all_workbench_pages_use_premium_materials_and_breathing_indicators(
    qt_app, tmp_path, clean_materials_state
):
    store = CryptoStore(tmp_path / "vault_all", iterations=2000)
    store.register("teacher_all", "synthetic-pass-202")
    window = MainWindow(store=store, root=str(tmp_path / "vault_all"))
    window.set_user("teacher_all")

    checked_pages = [
        ("workbench", window.workbench_page),
        ("analysis", window.analysis_page),
        ("scholarship", window.scholarship_page),
        ("archive", window.archive_page),
        ("student_overview", window.archive_page._overview_page),  # noqa: SLF001
        ("mentor", window.mentor_page),
        ("lottery", window.lottery_page),
        ("model_center", window.model_center_page),
        ("settings", window.settings_page),
        ("account", window.account_page),
        ("student_details", window.student_details),
    ]
    for name, page in checked_pages:
        assert not isinstance(page.graphicsEffect(), QGraphicsOpacityEffect), f"{name} 禁止挂 QGraphicsOpacityEffect"
        surfaces = page.findChildren(AmbientSurfaceFrame)
        assert surfaces, f"{name} 未接入高级材质 AmbientSurfaceFrame"
        indicators = page.findChildren(BreathingIndicator)
        assert indicators, f"{name} 未配置呼吸动效指示元素"

    # 单学期侧写页同样接入高级材质、呼吸光点与流式清晰化控制器
    from ui.pages.semester_side_profile import SemesterSideProfilePage

    sem_page = SemesterSideProfilePage()
    assert sem_page.findChildren(AmbientSurfaceFrame)
    assert sem_page.findChildren(BreathingIndicator)
    assert sem_page._ai_text.clarity_controller is not None  # noqa: SLF001

    for host in (sem_page, window):
        host.close()
        host.deleteLater()
    qt_app.processEvents()


def test_ai_dialogs_remove_policy_buttons_and_enable_streaming_clarity(
    qt_app, tmp_path, clean_materials_state
):
    from core.sensitive_vault import SensitiveVault
    from ui.chat_dialog import ChatDialog
    from ui.grounded_chat_dialog import GroundedChatDialog

    store = CryptoStore(tmp_path / "vault_ai", iterations=2000)
    store.register("teacher_ai", "synthetic-pass-202")
    vault = SensitiveVault(store, "teacher_ai")

    grounded = GroundedChatDialog(None, vault, "")
    chat = ChatDialog(None, store=store, username="teacher_ai", models=[])
    try:
        for dlg in (grounded, chat):
            assert dlg.findChild(AmbientSurfaceFrame, "AiBanner") is not None
            assert dlg.findChildren(BreathingIndicator)
            btn_texts = [btn.text() for btn in dlg.findChildren(QPushButton)]
            for text in btn_texts:
                assert "查看制度" not in text and "制度依据" not in text, f"AI 界面残留制度直列按钮：{text!r}"
            for text in _collect_ui_texts(dlg):
                for bad in _MARKDOWN_PATTERNS:
                    assert bad not in text, f"AI 界面文案含 Markdown 记号 {bad!r}: {text!r}"
        assert grounded.result.clarity_controller is not None
        assert chat.history_view.clarity_controller is not None
    finally:
        grounded.close()
        chat.close()
        grounded.deleteLater()
        chat.deleteLater()
        qt_app.processEvents()


def test_stack_switcher_suspends_and_resumes_breathing_clock(qt_app, clean_materials_state):
    """切页期间必须暂停共享呼吸时钟，正常落位与看门狗强行落位均须恢复。"""
    import time

    assert LOCK_TIMEOUT_MS == 1500
    assert not hasattr(StreamingClarityController, "suspend")
    assert not hasattr(StreamingClarityController, "resume")
    assert not hasattr(StreamingClarityController, "is_suspended")

    host = QWidget()
    host.resize(480, 320)
    layout = QVBoxLayout(host)
    stack = QStackedWidget(host)
    layout.addWidget(stack)

    page0 = QWidget()
    p0_box = QVBoxLayout(page0)
    dot0 = BreathingIndicator("primary", parent=page0)
    p0_box.addWidget(dot0)

    page1 = QWidget()
    p1_box = QVBoxLayout(page1)
    dot1 = BreathingIndicator("success", parent=page1)
    p1_box.addWidget(dot1)

    stack.addWidget(page0)
    stack.addWidget(page1)
    switcher = StackSwitcher(stack, host)

    host.show()
    qt_app.processEvents()

    clock = breathing_clock(create=False)
    assert clock is not None
    clock.allow_offscreen = True
    assert clock.is_running
    assert not is_breathing_clock_suspended()

    try:
        # 1. 正常带动画切页：期间暂停时钟，落位后自动恢复
        assert switcher.switch(1, animate=True) is True
        assert switcher.busy is True
        assert is_breathing_clock_suspended() is True
        assert clock.is_running is False
        assert switcher._cover is not None  # noqa: SLF001
        assert switcher._cover.graphicsEffect() is None  # noqa: SLF001

        deadline = time.monotonic() + 2.0
        while switcher.busy and time.monotonic() < deadline:
            qt_app.processEvents()
            time.sleep(0.005)
        qt_app.processEvents()

        assert switcher.busy is False
        assert stack.currentIndex() == 1
        assert is_breathing_clock_suspended() is False
        assert clock.is_running is True

        # 2. 看门狗强行落位路径：落位后同样必须恢复时钟且不泄漏暂停计数
        assert switcher.switch(0, animate=True) is True
        assert is_breathing_clock_suspended() is True
        assert clock.is_running is False

        switcher._force_finish()  # noqa: SLF001
        qt_app.processEvents()

        assert switcher.busy is False
        assert stack.currentIndex() == 0
        assert is_breathing_clock_suspended() is False
        assert clock.is_running is True
    finally:
        host.close()
        host.deleteLater()
        qt_app.processEvents()


def test_breathing_clock_skips_hidden_offscreen_and_minimized_subscribers(qt_app, clean_materials_state):
    """隐藏页、滚动区离屏项与最小化窗口中的订阅者重绘计数必须严格为 0。"""
    host = QWidget()
    host.resize(520, 360)
    root_layout = QVBoxLayout(host)

    stack = QStackedWidget(host)
    root_layout.addWidget(stack)

    # 可见页：包含可见页头、可见光点，以及滚出可视区外的离屏光点
    page_visible = QWidget()
    vis_layout = QVBoxLayout(page_visible)
    vis_hero = AmbientSurfaceFrame("page_hero", parent=page_visible)
    vis_hero.setFixedHeight(64)
    vis_dot = BreathingIndicator("primary", parent=page_visible)
    vis_layout.addWidget(vis_hero)
    vis_layout.addWidget(vis_dot)

    scroll = QScrollArea(page_visible)
    scroll.setFixedHeight(100)
    scroll.setWidgetResizable(False)
    content = QWidget()
    content.setFixedSize(360, 800)
    offscreen_dot = BreathingIndicator("amber", parent=content)
    offscreen_dot.move(20, 720)
    scroll.setWidget(content)
    vis_layout.addWidget(scroll)

    # 隐藏页：整页处于 QStackedWidget 非活动索引
    page_hidden = QWidget()
    hid_layout = QVBoxLayout(page_hidden)
    hid_hero = AmbientSurfaceFrame("page_hero", parent=page_hidden)
    hid_hero.setFixedHeight(64)
    hid_dot = BreathingIndicator("danger", parent=page_hidden)
    hid_layout.addWidget(hid_hero)
    hid_layout.addWidget(hid_dot)

    stack.addWidget(page_visible)
    stack.addWidget(page_hidden)
    stack.setCurrentIndex(0)

    host.show()
    qt_app.processEvents()

    clock = breathing_clock(create=False)
    assert clock is not None
    # 确保隐藏页订阅者已注册（模拟曾经切过去再切回来的真实场景）
    stack.setCurrentIndex(1)
    qt_app.processEvents()
    stack.setCurrentIndex(0)
    qt_app.processEvents()

    clock.allow_offscreen = True
    assert clock.is_running

    counts = {
        "vis_hero": 0,
        "vis_dot": 0,
        "hid_hero": 0,
        "hid_dot": 0,
        "offscreen_dot": 0,
    }

    def _wrap_update(widget: QWidget, key: str) -> None:
        orig = widget.update

        def _counted(*args, **kwargs):
            counts[key] += 1
            return orig(*args, **kwargs)

        widget.update = _counted  # type: ignore[method-assign]

    _wrap_update(vis_hero, "vis_hero")
    _wrap_update(vis_dot, "vis_dot")
    _wrap_update(hid_hero, "hid_hero")
    _wrap_update(hid_dot, "hid_dot")
    _wrap_update(offscreen_dot, "offscreen_dot")

    try:
        for _ in range(5):
            clock.step_for_test(200)
        qt_app.processEvents()

        assert counts["vis_hero"] == 5
        assert counts["vis_dot"] == 5
        assert counts["hid_hero"] == 0
        assert counts["hid_dot"] == 0
        assert counts["offscreen_dot"] == 0

        # 顶层窗口最小化时：自动停表，且即使推进相位也不触发任何重绘
        host.setWindowState(host.windowState() | Qt.WindowState.WindowMinimized)
        qt_app.processEvents()
        assert clock.visible_subscriber_count == 0
        assert clock.is_running is False

        before_min = dict(counts)
        for _ in range(3):
            clock.step_for_test(200)
        qt_app.processEvents()
        assert counts == before_min

        # 恢复窗口后：可见订阅者恢复重绘且时钟自动恢复运行
        host.setWindowState(host.windowState() & ~Qt.WindowState.WindowMinimized)
        qt_app.processEvents()
        assert clock.visible_subscriber_count >= 2
        assert clock.is_running is True
    finally:
        host.close()
        host.deleteLater()
        qt_app.processEvents()


def test_reveal_geometry_sync_dirty_rect_throttle_and_visual_glow(qt_app):
    """验证微光层：仅在 Resize/Show/ChildAdded 同步几何；HoverMove 零 setGeometry/raise_；
    局部脏矩形刷新 + 60fps 节流，并保留真实微光像素效果。"""
    import time

    card = make_glass_card(object_name="GlassCard", reveal=True, tone="primary", radius=12)
    card.resize(760, 420)
    reveal = card._tl_reveal_filter  # noqa: SLF001
    overlay = reveal.overlay

    # 初始未悬停时隐藏，不占合成开销
    assert overlay.isHidden()
    card.show()
    qt_app.processEvents()
    # 排除前序测试残留鼠标位置恰好落在 (0,0) 附近触发的初始 HoverEnter
    if reveal.active_position is not None:
        QApplication.sendEvent(
            card,
            QHoverEvent(QEvent.Type.HoverLeave, QPointF(-1, -1), QPointF(-1, -1), QPointF(0, 0)),
        )
        qt_app.processEvents()
    assert overlay.isHidden()
    assert overlay.geometry() == card.rect()

    # 捕获未悬停态基线截图（用于像素级验证微光仍可见）
    base_img = card.grab().toImage()

    # 子控件新增时应保持 overlay 在最顶层；Resize 时同步几何
    child_btn = QPushButton("示例按钮", card)
    child_btn.setGeometry(20, 20, 120, 34)
    child_btn.show()
    qt_app.processEvents()
    widget_children = [c for c in card.children() if isinstance(c, QWidget)]
    assert widget_children[-1] is overlay

    card.resize(800, 460)
    qt_app.processEvents()
    assert overlay.geometry() == card.rect()

    # 挂钩统计 HoverMove 期间的 setGeometry / raise_ / update 脏矩形 / commit 次数
    counters = {"set_geo": 0, "raise": 0, "commits": 0}
    dirty_rects: list[QRect] = []
    orig_set_geo = overlay.setGeometry
    orig_raise = overlay.raise_
    orig_update = overlay.update
    orig_commit = overlay._commit_cursor  # noqa: SLF001

    def _counted_set_geo(*args, **kwargs):
        counters["set_geo"] += 1
        return orig_set_geo(*args, **kwargs)

    def _counted_raise():
        counters["raise"] += 1
        return orig_raise()

    def _counted_update(*args, **kwargs):
        if args and isinstance(args[0], QRect):
            dirty_rects.append(QRect(args[0]))
        return orig_update(*args, **kwargs)

    def _counted_commit(pos):
        counters["commits"] += 1
        return orig_commit(pos)

    overlay.setGeometry = _counted_set_geo  # type: ignore[method-assign]
    overlay.raise_ = _counted_raise  # type: ignore[method-assign]
    overlay.update = _counted_update  # type: ignore[method-assign]
    overlay._commit_cursor = _counted_commit  # type: ignore[method-assign,SLF001]

    try:
        # 1. 首次悬停立即渲染微光，且与基线图像存在明显像素差异（保留鼠标跟随微光）
        p1 = QPoint(180, 150)
        QTest.mouseMove(card, p1)
        QApplication.sendEvent(
            card,
            QHoverEvent(QEvent.Type.HoverEnter, QPointF(p1), QPointF(card.mapToGlobal(p1)), QPointF(p1)),
        )
        qt_app.processEvents()
        assert not overlay.isHidden()
        assert reveal.active_position is not None
        assert counters["set_geo"] == 0
        assert counters["raise"] == 0

        glow_img = card.grab().toImage()
        dpr = max(1.0, float(card.devicePixelRatioF()))
        cx = int(round(p1.x() * dpr))
        cy = int(round(p1.y() * dpr))
        diff_pixels = 0
        for dx in range(-40, 41, 8):
            for dy in range(-40, 41, 8):
                x, y = cx + dx, cy + dy
                if 0 <= x < glow_img.width() and 0 <= y < glow_img.height():
                    if base_img.pixel(x, y) != glow_img.pixel(x, y):
                        diff_pixels += 1
        assert diff_pixels > 0, "鼠标悬停卡片后光标附近应出现柔和微光"

        # 2. 等待超过 1 帧间隔后移动至另一点，验证仅局部刷新新旧光斑外接矩形（严格小于整卡）
        time.sleep((REVEAL_FRAME_INTERVAL_MS + 6) / 1000.0)
        dirty_rects.clear()
        p2 = QPoint(230, 180)
        QTest.mouseMove(card, p2)
        QApplication.sendEvent(
            card,
            QHoverEvent(QEvent.Type.HoverMove, QPointF(p2), QPointF(card.mapToGlobal(p2)), QPointF(p1)),
        )
        qt_app.processEvents()
        assert dirty_rects, "卡片内移动微光应提交局部脏矩形 update(QRect)"
        full_area = card.width() * card.height()
        assert dirty_rects[-1].width() * dirty_rects[-1].height() < full_area

        # 3. 10ms 内高速连续发 20 次 HoverMove，验证 60fps 节流生效，最终位置仍准确落位
        commits_before = counters["commits"]
        last_pt = p2
        for step in range(1, 21):
            nxt = QPoint(240 + step * 12, 180 + step * 4)
            QTest.mouseMove(card, nxt)
            QApplication.sendEvent(
                card,
                QHoverEvent(QEvent.Type.HoverMove, QPointF(nxt), QPointF(card.mapToGlobal(nxt)), QPointF(last_pt)),
            )
            last_pt = nxt
        qt_app.processEvents()
        assert counters["commits"] - commits_before <= 2
        assert counters["set_geo"] == 0
        assert counters["raise"] == 0
        assert reveal.active_position is not None
        assert reveal.active_position.x() == pytest.approx(float(last_pt.x()), abs=2.0)

        # 等待单次节流定时器冲刷后，最终渲染坐标与最后一次鼠标坐标一致
        deadline = time.monotonic() + 0.25
        while time.monotonic() < deadline:
            qt_app.processEvents()
            if (
                overlay.rendered_cursor_pos is not None
                and abs(overlay.rendered_cursor_pos.x() - last_pt.x()) <= 2.0
            ):
                break
            time.sleep(0.005)
        assert overlay.rendered_cursor_pos is not None
        assert overlay.rendered_cursor_pos.x() == pytest.approx(float(last_pt.x()), abs=2.0)

        # 4. 离开卡片后清空微光并隐藏遮罩
        QApplication.sendEvent(
            card,
            QHoverEvent(QEvent.Type.HoverLeave, QPointF(-1, -1), QPointF(-1, -1), QPointF(last_pt)),
        )
        qt_app.processEvents()
        assert reveal.active_position is None
        assert overlay.isHidden()
        assert counters["set_geo"] == 0
        assert counters["raise"] == 0
    finally:
        card.close()
        card.deleteLater()
        qt_app.processEvents()


def test_nested_reveal_cards_do_not_stack_overlays(qt_app):
    """嵌套微光卡片：光标落入内层卡片时外层自动让位，不同时亮起多层遮罩。"""
    outer = make_glass_card(object_name="GlassCard", reveal=True, tone="primary", radius=12)
    outer.resize(420, 260)
    inner = make_glass_card(object_name="GlassCard", reveal=True, tone="verification", radius=10, parent=outer)
    inner.setGeometry(140, 80, 220, 140)
    outer.show()
    qt_app.processEvents()

    outer_reveal = outer._tl_reveal_filter  # noqa: SLF001
    inner_reveal = inner._tl_reveal_filter  # noqa: SLF001

    try:
        # 悬停外层空白区：外层亮，内层暗
        p_outer = QPoint(40, 40)
        QApplication.sendEvent(
            outer,
            QHoverEvent(QEvent.Type.HoverMove, QPointF(p_outer), QPointF(outer.mapToGlobal(p_outer)), QPointF(p_outer)),
        )
        qt_app.processEvents()
        assert outer_reveal.active_position is not None
        assert inner_reveal.active_position is None

        # 悬停内层区域：内层亮，外层自动让位隐藏
        p_in_outer = QPoint(200, 140)
        p_in_inner = inner.mapFrom(outer, p_in_outer)
        QApplication.sendEvent(
            inner,
            QHoverEvent(QEvent.Type.HoverMove, QPointF(p_in_inner), QPointF(inner.mapToGlobal(p_in_inner)), QPointF(p_in_inner)),
        )
        QApplication.sendEvent(
            outer,
            QHoverEvent(QEvent.Type.HoverMove, QPointF(p_in_outer), QPointF(outer.mapToGlobal(p_in_outer)), QPointF(p_outer)),
        )
        qt_app.processEvents()
        assert inner_reveal.active_position is not None
        assert outer_reveal.active_position is None
        assert outer_reveal.overlay.isHidden()
    finally:
        outer.close()
        outer.deleteLater()
        qt_app.processEvents()


def test_qss_hover_pressed_focus_keep_box_model_invariant(qt_app):
    """QSS 的 :hover / :pressed / :focus 规则不得改变控件盒模型尺寸（边框宽、内边距、外边距与字号）。"""
    qss = (REPO_ROOT / "ui" / "styles.qss").read_text(encoding="utf-8")
    qss_clean = re.sub(r"/\*.*?\*/", "", qss, flags=re.S)
    forbidden_props = re.compile(
        r"\b(padding(?:-(?:top|right|bottom|left))?|margin(?:-(?:top|right|bottom|left))?|"
        r"min-width|max-width|min-height|max-height|width|height|font-size|font-weight)\s*:",
        re.I,
    )
    border_width_change = re.compile(r"\bborder(?:-(?:top|right|bottom|left))?\s*:\s*([^;]+);", re.I)

    for block in re.finditer(r"([^{}]+)\{([^{}]*)\}", qss_clean):
        sel = " ".join(block.group(1).split())
        body = block.group(2)
        if any(state in sel for state in (":hover", ":pressed", ":focus")):
            assert not forbidden_props.search(body), f"伪状态规则改动了尺寸/字重属性: {sel} -> {body}"
            for bm in border_width_change.finditer(body):
                val = bm.group(1).strip().lower()
                # 允许 1px 恒定边框（与基态一致），禁止 2px 或 none 等宽度变化
                assert val.startswith("1px "), f"伪状态规则改动了边框宽度: {sel} -> border: {val}"

    # 动态校验关键按钮在 focus 切换前后几何尺寸恒定为 0 变化
    prev_qss = qt_app.styleSheet()
    qt_app.setStyleSheet(qss)
    host = QWidget()
    host.resize(420, 260)
    box = QVBoxLayout(host)
    buttons = []
    for name in ("WorkbenchPrimary", "SegmentButton", "Primary", "Ghost", "FilterToggle", "RowAction"):
        btn = QPushButton(f"按钮-{name}", host)
        btn.setObjectName(name)
        box.addWidget(btn)
        buttons.append(btn)
    host.show()
    qt_app.processEvents()
    try:
        baseline = {id(b): QRect(b.geometry()) for b in buttons}
        for btn in buttons:
            btn.setFocus()
            QTest.mouseMove(btn, btn.rect().center())
            qt_app.processEvents()
            for check_btn in buttons:
                assert check_btn.geometry() == baseline[id(check_btn)], (
                    f"按钮 {check_btn.objectName()} 在悬停/聚焦时发生尺寸抖动: "
                    f"{baseline[id(check_btn)].getRect()} -> {check_btn.geometry().getRect()}"
                )
    finally:
        host.close()
        host.deleteLater()
        qt_app.setStyleSheet(prev_qss)
        qt_app.processEvents()


def test_hover_sweep_zero_geometry_changes_across_core_views(qt_app, tmp_path, clean_materials_state):
    """用 QTest.mouseMove 扫过工作台、成绩透析、成长档案与 AI 对话框，
    期间所有可见控件的 geometry 变化次数必须严格为 0，且 HoverMove 零几何同步/置顶。"""
    from core.database import GradeHistoryDB, StudentStore
    from core.sensitive_vault import SensitiveVault
    from ui.chat_dialog import ChatDialog
    from ui.grounded_chat_dialog import GroundedChatDialog

    qss = (REPO_ROOT / "ui" / "styles.qss").read_text(encoding="utf-8")
    prev_qss = qt_app.styleSheet()
    qt_app.setStyleSheet(qss)

    root = tmp_path / "vault_sweep"
    store = CryptoStore(root, iterations=2000)
    store.register("teacher_sweep", "synthetic-pass-202")
    sstore = StudentStore(store=store, username="teacher_sweep")
    sstore.add("2024001", "张明", "计科2401", gender="男")
    sstore.add("2024002", "李华", "计科2402", gender="女")
    gdb = GradeHistoryDB(store=store, username="teacher_sweep")
    gdb.apply(
        [
            {"student_id": "2024001", "student_name": "张明", "class_name": "计科2401", "course": "高数", "credit": 4.0, "score": 88.0, "category": "必修"},
            {"student_id": "2024002", "student_name": "李华", "class_name": "计科2402", "course": "线代", "credit": 3.0, "score": 91.0, "category": "必修"},
        ],
        semester="2024-2025-1",
        batch_id="b1",
    )
    vault = SensitiveVault(store, "teacher_sweep")

    def _snapshot(root_widget: QWidget) -> dict[int, tuple[str, QRect]]:
        return {
            id(w): (f"{type(w).__name__}#{w.objectName()}", QRect(w.geometry()))
            for w in [root_widget, *root_widget.findChildren(QWidget)]
            if w.isVisible()
        }

    def _sweep_and_assert(host: QWidget, label: str) -> None:
        for _ in range(6):
            qt_app.processEvents()
        prev = _snapshot(host)
        changes: list[str] = []
        sync_calls = 0

        orig_sync = RevealHighlightFilter._sync_geometry  # noqa: SLF001

        def _watch_sync(self, *args, **kwargs):
            nonlocal sync_calls
            sync_calls += 1
            return orig_sync(self, *args, **kwargs)

        RevealHighlightFilter._sync_geometry = _watch_sync  # type: ignore[method-assign,SLF001]
        try:
            targets = [
                w
                for w in host.findChildren(QWidget)
                if w.isVisible()
                and w.width() >= 6
                and w.height() >= 6
                and not isinstance(w, _RevealOverlay)
                and (
                    hasattr(w, "_tl_reveal_filter")
                    or isinstance(w, QPushButton)
                    or w.objectName() in ("WorkbenchLegend", "ModelPicker", "ClassShortcuts", "WorkbenchMasthead")
                )
            ]
            assert targets, f"{label} 未找到可扫描的可见交互控件"
            for target in targets:
                pts = [
                    QPoint(max(2, target.width() // 4), max(2, target.height() // 3)),
                    QPoint(max(2, target.width() // 2), max(2, target.height() // 2)),
                    QPoint(max(2, (target.width() * 3) // 4), max(2, (target.height() * 2) // 3)),
                ]
                prev_pt = QPointF(pts[0])
                for idx, pt in enumerate(pts):
                    QTest.mouseMove(target, pt)
                    etype = QEvent.Type.HoverEnter if idx == 0 else QEvent.Type.HoverMove
                    QApplication.sendEvent(
                        target,
                        QHoverEvent(etype, QPointF(pt), QPointF(target.mapToGlobal(pt)), prev_pt),
                    )
                    prev_pt = QPointF(pt)
                    qt_app.processEvents()
                    cur = _snapshot(host)
                    for wid, (wlabel, geo) in cur.items():
                        if wid in prev and prev[wid][1] != geo:
                            changes.append(
                                f"{label}@{type(target).__name__}#{target.objectName()}: "
                                f"{wlabel} {prev[wid][1].getRect()} -> {geo.getRect()}"
                            )
                    prev = cur
                QApplication.sendEvent(
                    target,
                    QHoverEvent(QEvent.Type.HoverLeave, QPointF(-1, -1), QPointF(-1, -1), prev_pt),
                )
                qt_app.processEvents()
                cur = _snapshot(host)
                for wid, (wlabel, geo) in cur.items():
                    if wid in prev and prev[wid][1] != geo:
                        changes.append(f"{label}@leave: {wlabel} {prev[wid][1].getRect()} -> {geo.getRect()}")
                prev = cur
        finally:
            RevealHighlightFilter._sync_geometry = orig_sync  # type: ignore[method-assign,SLF001]

        assert sync_calls == 0, f"{label} 悬停扫描期间不应触发 _sync_geometry（实际 {sync_calls} 次）"
        assert changes == [], f"{label} 悬停扫描期间检测到控件 geometry 抖动：\n" + "\n".join(changes[:10])

    win = MainWindow(store=store, root=str(root))
    win.set_user("teacher_sweep")
    win.resize(1280, 820)
    win.show()
    # 等待工作台异步加载完成
    import time

    t0 = time.monotonic()
    while time.monotonic() - t0 < 0.8:
        qt_app.processEvents()
        time.sleep(0.01)

    chat = ChatDialog(None, store=store, username="teacher_sweep", models=[])
    chat.resize(900, 680)
    grounded = GroundedChatDialog(None, vault, "")
    grounded.resize(900, 680)

    from ui.main_window import NAV_ITEMS

    nav_index = {key: idx for idx, (key, _label) in enumerate(NAV_ITEMS)}
    try:
        for label, idx in (
            ("工作台", nav_index["workbench"]),
            ("成绩透析", nav_index["analysis"]),
            ("成长档案", nav_index["archive"]),
            ("导师自核", nav_index["mentor"]),
        ):
            win._switcher.switch(idx, animate=False)  # noqa: SLF001
            for _ in range(8):
                qt_app.processEvents()
            _sweep_and_assert(win, label)

        chat.show()
        _sweep_and_assert(chat, "ChatDialog")

        grounded.show()
        _sweep_and_assert(grounded, "GroundedChatDialog")
    finally:
        grounded.close()
        chat.close()
        win.close()
        grounded.deleteLater()
        chat.deleteLater()
        win.deleteLater()
        qt_app.setStyleSheet(prev_qss)
        qt_app.processEvents()
