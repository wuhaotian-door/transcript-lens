"""v2.1.0 个人中心悬浮卡片重构与展示名全链路联调测试。"""

from __future__ import annotations

import os
import re
import time
import uuid
import shutil
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QHoverEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsOpacityEffect,
    QLabel,
    QPushButton,
    QScrollArea,
    QWidget,
)

from core.crypto_store import DISPLAY_NAME_MAX_LEN, CryptoStore
from core.recovery import check_recovery_code, enable_recovery
from core.version import CURRENT_VERSION
from ui.main_window import ACCOUNT_PAGE_INDEX, MainWindow
from ui.materials import (
    AmbientSurfaceFrame,
    BreathingIndicator,
    RevealHighlightFilter,
    STATE_ENV,
    _RevealOverlay,
    reset_materials_runtime_for_tests,
)
from ui.pages.account_page import _ABOUT, AccountPage, password_length_consistent
from ui.welcome import WelcomeWindow

REPO_ROOT = Path(__file__).resolve().parents[1]
_MARKDOWN_PATTERNS = ("**", "__", "`")
_EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")


@pytest.fixture(scope="module")
def qt_app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture()
def vault_dir() -> Path:
    base = REPO_ROOT / ".tl_tmp" / "account_page_tests"
    base.mkdir(parents=True, exist_ok=True)
    root = base / f"case_{uuid.uuid4().hex[:10]}"
    root.mkdir()
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


@pytest.fixture(autouse=True)
def clean_materials(vault_dir, monkeypatch):
    monkeypatch.setenv(STATE_ENV, str(vault_dir / "ui_state.ini"))
    reset_materials_runtime_for_tests()
    yield
    reset_materials_runtime_for_tests()


def _pump(app: QApplication, seconds: float = 0.05) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)


def _has_ancestor_with_reveal(widget: QWidget) -> bool:
    cur = widget.parentWidget()
    while cur is not None:
        if hasattr(cur, "_tl_reveal_filter"):
            return True
        cur = cur.parentWidget()
    return False


def test_account_page_asymmetric_cards_materials_and_redlines(qt_app, vault_dir: Path) -> None:
    store = CryptoStore(vault_dir, iterations=2000)
    store.register("counselor_1", "pass-123456")

    page = AccountPage(store=store, root=str(vault_dir))
    page.resize(1060, 740)
    page.set_user("counselor_1")
    page.show()
    _pump(qt_app, 0.08)

    try:
        assert password_length_consistent() is True
        assert dict(_ABOUT).get("版本") == f"v{CURRENT_VERSION}"

        # 7:5 非对称栅格验证
        assert page._grid.columnStretch(0) == 7  # noqa: SLF001
        assert page._grid.columnStretch(1) == 5  # noqa: SLF001
        cards = [
            page._profile_card,  # noqa: SLF001
            page._ops_card,  # noqa: SLF001
            page._security_card,  # noqa: SLF001
            page._about_card,  # noqa: SLF001
        ]
        assert all(isinstance(c, AmbientSurfaceFrame) for c in cards)
        assert page.findChildren(BreathingIndicator)

        # 严禁挂 QGraphicsOpacityEffect，严禁嵌套 reveal=True
        for w in [page, *page.findChildren(QWidget)]:
            assert not isinstance(w.graphicsEffect(), QGraphicsOpacityEffect)
            if hasattr(w, "_tl_reveal_filter"):
                assert not _has_ancestor_with_reveal(w), f"检测到嵌套 reveal：{w!r}"

        # 4 张卡片几何互不重叠，且左列宽度 > 右列宽度（7:5）
        rects = [
            QRect(c.mapTo(page, QPoint(0, 0)), c.size())
            for c in cards
        ]
        assert rects[0].width() > rects[1].width()
        assert rects[2].width() > rects[3].width()
        for i in range(len(rects)):
            for j in range(i + 1, len(rects)):
                assert not rects[i].intersects(rects[j]), f"卡片 {i} 与 {j} 重叠"

        # 文案红线：无 emoji、无 Markdown 记号、无「激活」
        for lbl in page.findChildren(QLabel):
            txt = lbl.text()
            for bad in _MARKDOWN_PATTERNS:
                assert bad not in txt, f"发现 Markdown 记号 {bad!r}: {txt!r}"
            assert "激活" not in txt
            assert not _EMOJI_RE.search(txt), f"发现 emoji: {txt!r}"
        for btn in page.findChildren(QPushButton):
            txt = f"{btn.text()} {btn.accessibleName()} {btn.toolTip()}"
            for bad in _MARKDOWN_PATTERNS:
                assert bad not in txt
            assert "激活" not in txt
            assert not _EMOJI_RE.search(txt), f"按钮发现 emoji: {txt!r}"
    finally:
        page.close()
        page.deleteLater()
        qt_app.processEvents()


def test_account_display_name_validation_and_full_sync(qt_app, vault_dir: Path) -> None:
    qss = (REPO_ROOT / "ui" / "styles.qss").read_text(encoding="utf-8")
    prev_qss = qt_app.styleSheet()
    qt_app.setStyleSheet(qss)

    store = CryptoStore(vault_dir, iterations=2000)
    session = store.register("counselor_alpha", "pass-123456")
    code = enable_recovery(session, "", store=store)
    store.register("counselor_beta", "pass-654321")

    win = MainWindow(store=store, root=str(vault_dir))
    win.resize(1160, 760)
    win.set_user("counselor_alpha")
    win.show()
    win._switcher.switch(ACCOUNT_PAGE_INDEX, animate=False)  # noqa: SLF001
    _pump(qt_app, 0.12)

    try:
        acct = win.account_page
        assert win._user_label.text() == "counselor_alpha"  # noqa: SLF001
        assert "counselor_alpha" in win.workbench_page._greeting_line.text()  # noqa: SLF001
        assert acct._user_label.text() == "counselor_alpha"  # noqa: SLF001

        base_scroll_max = acct.findChild(QScrollArea).horizontalScrollBar().maximum()
        assert base_scroll_max == 0

        # 表单校验：空白、控制字符、超长均被拦截
        for bad_name, expected_fragment in (
            ("   ", "不能为空"),
            ("张\n老师", "控制字符"),
            ("师" * (DISPLAY_NAME_MAX_LEN + 1), "不能超过"),
        ):
            acct._name_input.setText(bad_name)  # noqa: SLF001
            acct._rename_btn.click()  # noqa: SLF001
            qt_app.processEvents()
            assert expected_fragment in acct._name_status.text()  # noqa: SLF001
            assert store.get_display_name("counselor_alpha") == "counselor_alpha"
            assert win._user_label.text() == "counselor_alpha"  # noqa: SLF001
            assert acct.findChild(QScrollArea).horizontalScrollBar().maximum() == 0

        # 合法展示名保存后：个人中心、顶栏、工作台、欢迎页即时同步，登录名与找回码不受影响
        acct._name_input.setText("  张辅导员  ")  # noqa: SLF001
        acct._rename_btn.click()  # noqa: SLF001
        qt_app.processEvents()

        assert acct.display_name == "张辅导员"
        assert acct._user_label.text() == "张辅导员"  # noqa: SLF001
        assert "counselor_alpha" in acct._login_name_label.text()  # noqa: SLF001
        assert win._user_label.text() == "张辅导员"  # noqa: SLF001
        assert "counselor_alpha" in win._user_label.toolTip()  # noqa: SLF001
        assert "张辅导员" in win.workbench_page._greeting_line.text()  # noqa: SLF001
        assert store.get_display_name("counselor_alpha") == "张辅导员"
        assert check_recovery_code(store, "counselor_alpha", code) is True

        welcome = WelcomeWindow("counselor_alpha", root=str(vault_dir))
        try:
            assert welcome.display_name == "张辅导员"
            assert "张辅导员" in welcome.greeting
            assert "counselor_alpha" not in welcome.greeting
        finally:
            welcome.close()
            welcome.deleteLater()

        # 切换账号不串号
        win.set_user("counselor_beta")
        qt_app.processEvents()
        assert win._user_label.text() == "counselor_beta"  # noqa: SLF001
        assert acct.display_name == "counselor_beta"
        assert "counselor_beta" in win.workbench_page._greeting_line.text()  # noqa: SLF001
    finally:
        win.close()
        win.deleteLater()
        qt_app.setStyleSheet(prev_qss)
        qt_app.processEvents()


def test_account_page_hover_sweep_and_narrow_zero_clip(qt_app, vault_dir: Path) -> None:
    qss = (REPO_ROOT / "ui" / "styles.qss").read_text(encoding="utf-8")
    prev_qss = qt_app.styleSheet()
    qt_app.setStyleSheet(qss)

    store = CryptoStore(vault_dir, iterations=2000)
    store.register("counselor_narrow", "pass-123456")
    store.set_display_name("counselor_narrow", "计算机学院李辅导员")

    page = AccountPage(store=store, root=str(vault_dir))
    page.set_user("counselor_narrow")
    page.resize(1060, 740)
    page.show()
    _pump(qt_app, 0.1)

    def _snapshot(root: QWidget) -> dict[int, QRect]:
        return {
            id(w): QRect(w.geometry())
            for w in [root, *root.findChildren(QWidget)]
            if w.isVisible()
        }

    orig_sync = RevealHighlightFilter._sync_geometry  # noqa: SLF001
    sync_calls = 0

    def _watch_sync(self, *args, **kwargs):
        nonlocal sync_calls
        sync_calls += 1
        return orig_sync(self, *args, **kwargs)

    RevealHighlightFilter._sync_geometry = _watch_sync  # type: ignore[method-assign,SLF001]
    try:
        # 1. 悬停扫描期间控件 geometry 零变化
        prev = _snapshot(page)
        targets = [
            w
            for w in page.findChildren(QWidget)
            if w.isVisible()
            and w.width() >= 8
            and w.height() >= 8
            and not isinstance(w, _RevealOverlay)
            and (hasattr(w, "_tl_reveal_filter") or isinstance(w, QPushButton))
        ]
        assert len(targets) >= 8
        for target in targets:
            pt = QPoint(target.width() // 2, target.height() // 2)
            QTest.mouseMove(target, pt)
            QApplication.sendEvent(
                target,
                QHoverEvent(QEvent.Type.HoverEnter, QPointF(pt), QPointF(target.mapToGlobal(pt)), QPointF(pt)),
            )
            qt_app.processEvents()
            cur = _snapshot(page)
            for wid, geo in cur.items():
                if wid in prev:
                    assert prev[wid] == geo
            prev = cur
            QApplication.sendEvent(
                target,
                QHoverEvent(QEvent.Type.HoverLeave, QPointF(-1, -1), QPointF(-1, -1), QPointF(pt)),
            )
            qt_app.processEvents()
            prev = _snapshot(page)

        assert sync_calls == 0

        # 2. 窄屏 720px 下零横向滚动条、零按钮裁切
        page.resize(720, 680)
        _pump(qt_app, 0.08)
        scroll = page.findChild(QScrollArea)
        assert scroll is not None
        assert scroll.horizontalScrollBar().maximum() == 0
        for btn in page.findChildren(QPushButton):
            if btn.isVisible():
                assert btn.width() >= btn.minimumSizeHint().width()
                assert btn.height() >= btn.minimumSizeHint().height()
    finally:
        RevealHighlightFilter._sync_geometry = orig_sync  # type: ignore[method-assign,SLF001]
        page.close()
        page.deleteLater()
        qt_app.setStyleSheet(prev_qss)
        qt_app.processEvents()
