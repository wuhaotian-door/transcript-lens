"""v2.2.0 前端 F5：Lv.6 桃李满园称呼替换、欢迎页金色流光、个人中心开关与 150% DPI 验收。"""

from __future__ import annotations

import ast
import base64
import inspect
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QBuffer, QIODevice, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QImage, QTextDocument, Qt as GuiQt
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QLabel,
    QPushButton,
    QScrollArea,
    QToolTip,
    QWidget,
)

from core.crypto_store import CryptoStore, app_salt_path
from core.database import StudentStore
from core.mentor_points import (
    PRACTICE_LEDGER_FILE,
    default_practice_summary,
    get_practice_summary,
    set_title_display_enabled,
)
from core.mentor_practice import (
    MODE_NAMES,
    new_round,
    score_practice_round,
    settlement_result_to_dict,
)
from core.sensitive_vault import SensitiveVault
from core.user_store import save_user_json, user_file
from ui import main_window as main_win_mod
from ui import welcome as welcome_mod
from ui.frameless import SHADOW_MARGIN
from ui.main_window import ACCOUNT_PAGE_INDEX, WORKBENCH_PAGE_INDEX, MainWindow
from ui.materials import (
    STATE_ENV,
    AmbientSurfaceFrame,
    breathing_clock,
    plain_tooltip,
    reset_materials_runtime_for_tests,
)
from ui.pages import account_page as account_page_mod
from ui.pages import mentor_page as mentor_page_mod
from ui.pages import workbench_page as workbench_page_mod
from ui.welcome import HOLD_MS, WelcomeWindow, _CARD_H, _CARD_W

REPO_ROOT = Path(__file__).resolve().parents[1]
_MARKDOWN_PATTERNS = ("**", "__", "`")
_VERSION_LITERAL_RE = re.compile(r"^v?\d+\.\d+(?:\.\d+)*$")
_HEX_COLOR_RE = re.compile(r"#[0-9A-Fa-f]{6}\b")
_REVIVED_STEMS = ("activation", "activate", "active_version", "activated_year")
_QT_API_IDENTIFIER_ALLOWLIST = frozenset({"activatewindow", "itemactivated", "activated"})


_ALLOWED_CHROME_SYMBOLS = frozenset({"☆"})


def _has_disallowed_emoji(text: str, *, allowed_bmp: frozenset[str] = frozenset()) -> bool:
    for ch in text:
        if ch in allowed_bmp:
            continue
        code = ord(ch)
        if code >= 0x1F000 or code in (0xFE0F, 0x200D) or (0x2600 <= code <= 0x27BF):
            return True
    return False


def _pump(app: QApplication, seconds: float = 0.06) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()


def _pump_until(app: QApplication, predicate, timeout_s: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    app.processEvents()
    return bool(predicate())


def _seed_ledger_rounds(
    store: CryptoStore,
    username: str,
    rounds_count: int,
    *,
    title_replace_enabled: bool = False,
) -> int:
    """按真实计分规则写入指定轮数全对记录（每轮 100 分，按不同自然日防折算）。"""
    settled: dict[str, dict] = {}
    before = 0
    for idx in range(rounds_count):
        rid = uuid4().hex
        res = score_practice_round(
            session_id=rid,
            kind=MODE_NAMES,
            correct=3,
            wrong=0,
            total=3,
            before_points=before,
            prior_regular_rounds=0,
        )
        month = 1 + (idx // 28)
        day = 1 + (idx % 28)
        settled[rid] = {
            "session_id": rid,
            "day": f"2026-{month:02d}-{day:02d}",
            "kind": MODE_NAMES,
            "awarded_points": res.awarded_points,
            "consumes_quota": True,
            "result": settlement_result_to_dict(res),
        }
        before = res.after_points

    from core.mentor_practice import resolve_level

    info = resolve_level(before)
    save_user_json(
        store,
        username,
        PRACTICE_LEDGER_FILE,
        {
            "version": 1,
            "total_points": before,
            "level": info.level,
            "title": info.title,
            "title_replace_enabled": title_replace_enabled,
            "settled": settled,
        },
    )
    return before


def _make_photo_bytes(rgb: tuple[int, int, int]) -> bytes:
    img = QImage(96, 120, QImage.Format.Format_RGB32)
    img.fill(QColor(*rgb))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    assert img.save(buf, "PNG")
    return bytes(buf.data())


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    prev_qss = app.styleSheet()
    qss = (REPO_ROOT / "ui" / "styles.qss").read_text(encoding="utf-8")
    app.setStyleSheet(qss)
    yield app
    app.setStyleSheet(prev_qss)


@pytest.fixture(autouse=True)
def clean_materials(tmp_path, monkeypatch):
    monkeypatch.setenv(STATE_ENV, str(tmp_path / "ui_state.ini"))
    reset_materials_runtime_for_tests()
    yield
    reset_materials_runtime_for_tests()


# --------------------------------------------------------------------------- #
# 静态红线、import 零副作用与硬编码色值守卫
# --------------------------------------------------------------------------- #


def test_title_ui_static_redlines_and_zero_import_side_effect():
    reset_materials_runtime_for_tests()
    assert breathing_clock(create=False) is None

    for module in (welcome_mod, main_win_mod, workbench_page_mod, account_page_mod, mentor_page_mod):
        path = Path(inspect.getsourcefile(module))
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)

        docstrings: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                body = getattr(node, "body", None)
                if (
                    body
                    and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)
                ):
                    docstrings.add(id(body[0].value))

        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == "QGraphicsOpacityEffect":
                raise AssertionError(f"{path.name} 禁止引用 QGraphicsOpacityEffect")
            if isinstance(node, ast.Attribute) and node.attr in ("graphicsEffect", "setGraphicsEffect"):
                raise AssertionError(f"{path.name} 禁止调用 {node.attr}")
            for attr in ("id", "attr", "arg", "name"):
                val = getattr(node, attr, None)
                if isinstance(val, str):
                    low = val.lower()
                    if low in _QT_API_IDENTIFIER_ALLOWLIST:
                        continue
                    assert not any(stem in low for stem in _REVIVED_STEMS), f"{path.name} 禁止标识符 {val}"
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                text = node.value
                if id(node) not in docstrings:
                    assert "激活" not in text, f"{path.name} 文案禁止出现激活字样"
                    assert not _VERSION_LITERAL_RE.match(text.strip()), f"{path.name} 禁止硬编码版本号 {text!r}"
                    allowed = _ALLOWED_CHROME_SYMBOLS if module is main_win_mod else frozenset()
                    assert not _has_disallowed_emoji(text, allowed_bmp=allowed), f"{path.name} 禁止 emoji: {text!r}"
                    for mark in _MARKDOWN_PATTERNS:
                        if text == "***@":
                            continue
                        assert mark not in text, f"{path.name} 界面文案禁止 Markdown 记号 {mark!r}: {text!r}"

    # 欢迎页、工作台全模块禁止硬编码 hex 色值；F5 新增控件/方法同样必须全部走 ui.tokens
    assert _HEX_COLOR_RE.findall(Path(inspect.getsourcefile(welcome_mod)).read_text(encoding="utf-8")) == []
    assert _HEX_COLOR_RE.findall(Path(inspect.getsourcefile(workbench_page_mod)).read_text(encoding="utf-8")) == []
    for obj in (
        main_win_mod._TopbarTitleBadge,
        main_win_mod.MainWindow._refresh_topbar_user_label,
        account_page_mod.AccountPage._apply_title_badge_style,
        account_page_mod.AccountPage._render_practice_summary,
        account_page_mod.AccountPage._on_title_replace_toggled,
        account_page_mod.AccountPage._build_profile_card,
    ):
        assert _HEX_COLOR_RE.findall(inspect.getsource(obj)) == [], (
            f"{obj.__qualname__} 不得硬编码 hex 色值，必须从 ui.tokens 导入"
        )


# --------------------------------------------------------------------------- #
# Lv.1 ~ Lv.5 不替换；欢迎页尺寸与 HOLD_MS=1500 红线
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("rounds_count", "expected_level", "expected_title"),
    [
        (0, 1, "初识杏坛"),
        (2, 2, "青衿识面"),
        (18, 5, "春风化雨"),
    ],
)
def test_levels_below_lv6_never_replace_display_name_even_when_enabled(
    qapp,
    tmp_path,
    rounds_count: int,
    expected_level: int,
    expected_title: str,
):
    assert HOLD_MS == 1500
    assert _CARD_W == 520
    assert _CARD_H == 280

    store = CryptoStore(tmp_path / "vault", iterations=2000)
    user, password = "teacher_mid", "Only-for-tests!1"
    store.register(user, password)
    store.set_display_name(user, "王辅导员")
    if rounds_count > 0:
        _seed_ledger_rounds(store, user, rounds_count, title_replace_enabled=True)
    else:
        set_title_display_enabled(store, user, True)

    summary = get_practice_summary(store, user)
    assert summary.level == expected_level
    assert summary.title == expected_title
    assert summary.is_max_level is False
    assert summary.title_replace_enabled is True

    welcome = WelcomeWindow(user, root=str(tmp_path / "vault"), store=store)
    win = MainWindow(store=store, root=str(tmp_path / "vault"))
    win.resize(1200, 760)
    win.set_user(user)
    win.show()
    _pump(qapp, 0.08)

    try:
        assert welcome.display_name == "王辅导员"
        assert "王辅导员" in welcome.greeting
        assert "桃李满园" not in welcome.greeting
        assert welcome.is_title_glow_active is False
        assert welcome.gold_shimmer_overlay.isVisible() is False

        assert win._user_label.text() == "王辅导员"  # noqa: SLF001
        assert win._honor_badge.isVisible() is False  # noqa: SLF001
        assert "王辅导员" in win.workbench_page._greeting_line.text()  # noqa: SLF001
        assert "桃李满园" not in win.workbench_page._greeting_line.text()  # noqa: SLF001
        assert win.account_page._title_badge.text() == f"Lv.{expected_level} {expected_title}"  # noqa: SLF001
        assert win.account_page._title_replace_check.isChecked() is True  # noqa: SLF001
    finally:
        welcome.close()
        welcome.deleteLater()
        win.close()
        win.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# Lv.6 开启/关闭、金色流光、toolTip 原名保留、工作台与个人中心实时联动
# --------------------------------------------------------------------------- #


def test_lv6_title_replacement_shimmer_tooltip_and_toggle_sync(qapp, tmp_path):
    store = CryptoStore(tmp_path / "vault", iterations=2000)
    user, password = "teacher_lv6", "Only-for-tests!1"
    store.register(user, password)
    store.set_display_name(user, "王辅导员")
    pts = _seed_ledger_rounds(store, user, 30, title_replace_enabled=False)
    assert pts == 3000

    win = MainWindow(store=store, root=str(tmp_path / "vault"))
    win.resize(1200, 760)
    win.set_user(user)
    win.show()
    _pump(qapp, 0.1)

    try:
        # 1. Lv.6 默认未开启开关：保持原展示名、无金色徽章
        assert win._user_label.text() == "王辅导员"  # noqa: SLF001
        assert win._honor_badge.isVisible() is False  # noqa: SLF001
        assert "王辅导员" in win.workbench_page._greeting_line.text()  # noqa: SLF001
        assert win.account_page._title_badge.text() == "Lv.6 桃李满园"  # noqa: SLF001
        assert win.account_page._title_replace_check.isChecked() is False  # noqa: SLF001

        # 2. 切到个人中心并勾选「顶级称号（桃李满园）称呼替换」
        win._switcher.switch(ACCOUNT_PAGE_INDEX, animate=False)  # noqa: SLF001
        _pump(qapp, 0.06)
        win.account_page._title_replace_check.click()  # noqa: SLF001
        _pump(qapp, 0.06)

        assert get_practice_summary(store, user).title_replace_enabled is True
        assert win.account_page._title_replace_status.objectName() == "Success"  # noqa: SLF001
        assert "已开启顶级称号替换" in win.account_page._title_replace_status.text()  # noqa: SLF001
        assert win._user_label.text() == "桃李满园"  # noqa: SLF001
        assert "王辅导员" in win._user_label.toolTip()  # noqa: SLF001
        assert user in win._user_label.toolTip()  # noqa: SLF001
        assert win._honor_badge.isVisible() is True  # noqa: SLF001
        assert "王辅导员" in win._honor_badge.toolTip()  # noqa: SLF001

        # 切回工作台检查欢迎语替换与窄屏 toolTip 保留原展示名
        win._switcher.switch(WORKBENCH_PAGE_INDEX, animate=False)  # noqa: SLF001
        _pump(qapp, 0.06)
        assert "桃李满园" in win.workbench_page._greeting_line.text()  # noqa: SLF001
        assert "王辅导员" not in win.workbench_page._greeting_line.text()  # noqa: SLF001
        assert "王辅导员" in win.workbench_page._greeting_line.toolTip()  # noqa: SLF001

        # 缩窄工作台触发省略后，toolTip 依然保留原展示名
        win.workbench_page._greeting_line.resize(220, 32)  # noqa: SLF001
        _pump(qapp, 0.04)
        assert "王辅导员" in win.workbench_page._greeting_line.toolTip()  # noqa: SLF001

        # 3. 修改原展示名为「林辅导员」时，称号展示不变但 toolTip 即时跟随更新
        win._switcher.switch(ACCOUNT_PAGE_INDEX, animate=False)  # noqa: SLF001
        _pump(qapp, 0.04)
        win.account_page._name_input.setText("林辅导员")  # noqa: SLF001
        win.account_page._rename_btn.click()  # noqa: SLF001
        _pump(qapp, 0.06)
        assert win._user_label.text() == "桃李满园"  # noqa: SLF001
        assert "林辅导员" in win._user_label.toolTip()  # noqa: SLF001
        assert "林辅导员" in win.workbench_page._greeting_line.toolTip()  # noqa: SLF001

    # 4. 欢迎页 Lv.6 开启态：问候替换为「桃李满园」、纯 QPainter 金色流光与尺寸红线
        welcome = WelcomeWindow(user, root=str(tmp_path / "vault"), store=store)
        try:
            assert welcome.width() == _CARD_W + 2 * SHADOW_MARGIN
            assert welcome.height() == _CARD_H + 2 * SHADOW_MARGIN
            assert welcome.display_name == "桃李满园"
            assert welcome.raw_display_name == "林辅导员"
            assert "桃李满园" in welcome.greeting
            assert "林辅导员" not in welcome.greeting
            assert "林辅导员" in welcome._greeting.toolTip()  # noqa: SLF001
            assert welcome.is_title_glow_active is True

            welcome.setWindowOpacity(1.0)
            welcome.show()
            _pump(qapp, 0.06)

            card = welcome.findChild(AmbientSurfaceFrame, "WelcomeCard")
            assert card is not None
            assert isinstance(card.graphicsEffect(), QGraphicsDropShadowEffect)
            shimmer = welcome.gold_shimmer_overlay
            assert shimmer.isVisible() is True
            assert shimmer.graphicsEffect() is None
            for child in welcome.findChildren(QWidget):
                assert not isinstance(child.graphicsEffect(), QGraphicsOpacityEffect)
                if isinstance(child, QLabel):
                    for text in (child.text(), child.toolTip()):
                        if not text:
                            continue
                        assert "激活" not in text
                        assert not _has_disallowed_emoji(text)
                        for mark in _MARKDOWN_PATTERNS:
                            assert mark not in text

            shimmer.step_for_test(0.05)
            _pump(qapp, 0.03)
            img_a = shimmer.grab().toImage()
            shimmer.step_for_test(0.65)
            _pump(qapp, 0.03)
            img_b = shimmer.grab().toImage()
            assert img_a != img_b, "纯 QPainter 金色流光在相位推进后画面应发生变化"

            clock = breathing_clock(create=False)
            assert clock is not None
            before_phase = shimmer.phase
            clock.step_for_test(2000)
            _pump(qapp, 0.03)
            assert shimmer.phase != before_phase
        finally:
            welcome.close()
            welcome.deleteLater()
            qapp.processEvents()

        # 5. 关闭展示开关：顶栏、工作台与新欢迎页立即恢复原展示名，个人中心保留「已关闭」成功提示，积分保留
        win.account_page._title_replace_check.click()  # noqa: SLF001
        _pump(qapp, 0.06)
        assert get_practice_summary(store, user).title_replace_enabled is False
        assert get_practice_summary(store, user).points == 3000
        assert win.account_page._title_replace_status.objectName() == "Success"  # noqa: SLF001
        assert "已关闭顶级称号替换" in win.account_page._title_replace_status.text()  # noqa: SLF001
        assert win._user_label.text() == "林辅导员"  # noqa: SLF001
        assert win._honor_badge.isVisible() is False  # noqa: SLF001
        assert "林辅导员" in win.workbench_page._greeting_line.text()  # noqa: SLF001
        assert "桃李满园" not in win.workbench_page._greeting_line.text()  # noqa: SLF001

        welcome_off = WelcomeWindow(user, root=str(tmp_path / "vault"), store=store)
        try:
            assert welcome_off.display_name == "林辅导员"
            assert "林辅导员" in welcome_off.greeting
            assert welcome_off.is_title_glow_active is False
            assert welcome_off.gold_shimmer_overlay.isVisible() is False
        finally:
            welcome_off.close()
            welcome_off.deleteLater()
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()


def _render_qt_tooltip_plain(text: str) -> str:
    """按 Qt ToolTip 的 AutoText 规则解析并返回用户实际看到的纯文本。"""
    doc = QTextDocument()
    if GuiQt.mightBeRichText(text):
        doc.setHtml(text)
    else:
        doc.setPlainText(text)
    return doc.toPlainText()


def _assert_live_tooltip_renders(app: QApplication, widget: QWidget, expected_substring: str) -> str:
    """触发实际 Qt QToolTip 弹窗并校验 QTipLabel 解析后的渲染纯文本。"""
    tip_text = widget.toolTip()
    QToolTip.hideText()
    _pump(app, 0.02)
    QToolTip.showText(QPoint(24, 24), tip_text, widget)
    _pump(app, 0.04)
    tip_lbl = next(
        (
            w
            for w in QApplication.topLevelWidgets()
            if isinstance(w, QLabel) and w.metaObject().className() == "QTipLabel" and w.isVisible()
        ),
        None,
    )
    assert tip_lbl is not None, f"{widget.objectName() or type(widget).__name__} 未弹出 QTipLabel"
    rendered = _render_qt_tooltip_plain(tip_lbl.text())
    QToolTip.hideText()
    _pump(app, 0.02)
    assert expected_substring in rendered
    assert "&amp;" not in rendered
    return rendered


def test_angle_bracket_display_name_escapes_tooltips_and_preserves_toggle_feedback(qapp, tmp_path):
    assert plain_tooltip("") == ""
    assert _render_qt_tooltip_plain(plain_tooltip("第一行\n<b>第二行</b>")) == "第一行\n<b>第二行</b>"

    store = CryptoStore(tmp_path / "vault", iterations=2000)
    user, password = "teacher_html", "Only-for-tests!1"
    raw_name = "<b>陈老师</b> & 教研"
    store.register(user, password)
    store.set_display_name(user, raw_name)
    assert _seed_ledger_rounds(store, user, 30, title_replace_enabled=True) == 3000

    welcome = WelcomeWindow(user, root=str(tmp_path / "vault"), store=store)
    win = MainWindow(store=store, root=str(tmp_path / "vault"))
    win.resize(1200, 760)
    win.set_user(user)
    win.show()
    _pump(qapp, 0.08)

    try:
        # 1. Lv.6 开启态：欢迎页、顶栏、金色徽章与工作台（常规与窄屏省略）悬停提示均按纯文本完整保留尖括号与 &
        for widget in (
            welcome._greeting,  # noqa: SLF001
            win._user_label,  # noqa: SLF001
            win._honor_badge,  # noqa: SLF001
            win.workbench_page._greeting_line,  # noqa: SLF001
        ):
            rendered = _render_qt_tooltip_plain(widget.toolTip())
            assert f"原展示名：{raw_name}" in rendered
            assert "&amp;" not in rendered
            _assert_live_tooltip_renders(qapp, widget, f"原展示名：{raw_name}")

        win.workbench_page._greeting_line.resize(220, 32)  # noqa: SLF001
        _pump(qapp, 0.04)
        wb_elided_tip = _render_qt_tooltip_plain(win.workbench_page._greeting_line.toolTip())  # noqa: SLF001
        assert raw_name in wb_elided_tip
        assert f"原展示名：{raw_name}" in wb_elided_tip
        _assert_live_tooltip_renders(qapp, win.workbench_page._greeting_line, f"原展示名：{raw_name}")  # noqa: SLF001

        # 2. 在个人中心关闭开关后，状态栏保留「已关闭」成功反馈，且关闭后各处正文与省略提示仍完整显示原名标签字符
        win._switcher.switch(ACCOUNT_PAGE_INDEX, animate=False)  # noqa: SLF001
        _pump(qapp, 0.06)
        win.account_page._title_replace_check.click()  # noqa: SLF001
        _pump(qapp, 0.06)

        assert win.account_page._title_replace_status.objectName() == "Success"  # noqa: SLF001
        assert "已关闭顶级称号替换" in win.account_page._title_replace_status.text()  # noqa: SLF001

        assert win._user_label.textFormat() == Qt.TextFormat.PlainText  # noqa: SLF001
        assert win._user_label.text() == raw_name  # noqa: SLF001
        assert _render_qt_tooltip_plain(win._user_label.toolTip()) == f"登录账号：{user}"  # noqa: SLF001

        win._switcher.switch(WORKBENCH_PAGE_INDEX, animate=False)  # noqa: SLF001
        _pump(qapp, 0.06)
        wb_doc = QTextDocument()
        wb_doc.setHtml(win.workbench_page._greeting_line.text())  # noqa: SLF001
        assert raw_name in wb_doc.toPlainText()
        win.workbench_page._greeting_line.resize(220, 32)  # noqa: SLF001
        _pump(qapp, 0.04)
        assert raw_name in _render_qt_tooltip_plain(win.workbench_page._greeting_line.toolTip())  # noqa: SLF001

        # 3. 开关关闭后的欢迎页同样保持纯文本展示原名，且未达 Lv.6 切换开关时同样保留「已保存偏好 / 已关闭...偏好」反馈
        welcome_off = WelcomeWindow(user, root=str(tmp_path / "vault"), store=store)
        try:
            assert welcome_off._greeting.textFormat() == Qt.TextFormat.PlainText  # noqa: SLF001
            assert raw_name in welcome_off.greeting
        finally:
            welcome_off.close()
            welcome_off.deleteLater()

        low_user = "teacher_html_low"
        store.register(low_user, password)
        store.set_display_name(low_user, raw_name)
        win.set_user(low_user)
        win._switcher.switch(ACCOUNT_PAGE_INDEX, animate=False)  # noqa: SLF001
        _pump(qapp, 0.06)
        win.account_page._title_replace_check.click()  # noqa: SLF001
        _pump(qapp, 0.06)
        assert win.account_page._title_replace_status.objectName() == "Success"  # noqa: SLF001
        assert "已保存偏好" in win.account_page._title_replace_status.text()  # noqa: SLF001
        win.account_page._title_replace_check.click()  # noqa: SLF001
        _pump(qapp, 0.06)
        assert win.account_page._title_replace_status.objectName() == "Success"  # noqa: SLF001
        assert "已关闭顶级称号替换偏好" in win.account_page._title_replace_status.text()  # noqa: SLF001
    finally:
        welcome.close()
        welcome.deleteLater()
        win.close()
        win.deleteLater()
        qapp.processEvents()


def test_double_space_angle_bracket_and_ampersand_tooltip_rendering(qapp, tmp_path):
    """同时覆盖双空格、尖括号与 &：校验 QTextDocument 排版宽度、四处实际 QTipLabel 提示及工作台正文渲染。"""
    raw_name = "<b>Chen  Li</b> & 教研"
    single_space_name = "<b>Chen Li</b> & 教研"

    # 1. plain_tooltip：同时保留双空格、尖括号、& 与换行，且真实排版宽度大于单空格版本
    double_doc = QTextDocument()
    double_doc.setHtml(plain_tooltip(f"原展示名：{raw_name}"))
    single_doc = QTextDocument()
    single_doc.setHtml(plain_tooltip(f"原展示名：{single_space_name}"))
    assert double_doc.toPlainText() == f"原展示名：{raw_name}"
    assert double_doc.idealWidth() > single_doc.idealWidth()

    multiline = "第一行  带双空格\n<b>Chen  Li</b> & 教研"
    assert _render_qt_tooltip_plain(plain_tooltip(multiline)) == multiline

    store = CryptoStore(tmp_path / "vault", iterations=2000)
    user, password = "teacher_space_html", "Only-for-tests!1"
    store.register(user, password)
    saved = store.set_display_name(user, raw_name)
    assert saved == raw_name
    assert store.get_display_name(user) == raw_name
    assert _seed_ledger_rounds(store, user, 30, title_replace_enabled=True) == 3000

    welcome = WelcomeWindow(user, root=str(tmp_path / "vault"), store=store)
    win = MainWindow(store=store, root=str(tmp_path / "vault"))
    win.resize(1200, 760)
    win.set_user(user)
    win.show()
    _pump(qapp, 0.08)

    try:
        # 2. Lv.6 开启态：欢迎页、顶栏、金色徽章、工作台宽屏与窄屏省略全部触发真实 QTipLabel 渲染并保留双空格/尖括号/&
        for widget in (
            welcome._greeting,  # noqa: SLF001
            win._user_label,  # noqa: SLF001
            win._honor_badge,  # noqa: SLF001
            win.workbench_page._greeting_line,  # noqa: SLF001
        ):
            _assert_live_tooltip_renders(qapp, widget, f"原展示名：{raw_name}")

        win.workbench_page._greeting_line.resize(220, 32)  # noqa: SLF001
        _pump(qapp, 0.04)
        elided_rendered = _assert_live_tooltip_renders(
            qapp,
            win.workbench_page._greeting_line,  # noqa: SLF001
            f"原展示名：{raw_name}",
        )
        assert "桃李满园" in elided_rendered

        # 3. 关闭开关后：顶栏、欢迎页及工作台宽屏 RichText 正文与窄屏省略提示均完整保留双空格、尖括号与 &
        win._switcher.switch(ACCOUNT_PAGE_INDEX, animate=False)  # noqa: SLF001
        _pump(qapp, 0.06)
        win.account_page._title_replace_check.click()  # noqa: SLF001
        _pump(qapp, 0.06)
        assert "已关闭顶级称号替换" in win.account_page._title_replace_status.text()  # noqa: SLF001
        assert win._user_label.text() == raw_name  # noqa: SLF001

        win.resize(1500, 760)
        win._switcher.switch(WORKBENCH_PAGE_INDEX, animate=False)  # noqa: SLF001
        _pump(qapp, 0.06)
        wb_html = win.workbench_page._greeting_line.text()  # noqa: SLF001
        wb_doc = QTextDocument()
        wb_doc.setHtml(wb_html)
        assert raw_name in wb_doc.toPlainText()
        wb_single_doc = QTextDocument()
        wb_single_doc.setHtml(wb_html.replace("Chen  Li", "Chen Li"))
        assert wb_doc.idealWidth() > wb_single_doc.idealWidth()

        win.workbench_page._greeting_line.resize(220, 32)  # noqa: SLF001
        _pump(qapp, 0.04)
        _assert_live_tooltip_renders(qapp, win.workbench_page._greeting_line, raw_name)  # noqa: SLF001

        welcome_off = WelcomeWindow(user, root=str(tmp_path / "vault"), store=store)
        try:
            assert raw_name in welcome_off.greeting
        finally:
            welcome_off.close()
            welcome_off.deleteLater()
    finally:
        welcome.close()
        welcome.deleteLater()
        win.close()
        win.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 导师页结算完成（含自动续结与跨级结算）实时同步顶栏与工作台
# --------------------------------------------------------------------------- #


def test_mentor_page_settlement_signal_syncs_topbar_and_workbench(qapp, tmp_path):
    store = CryptoStore(tmp_path / "vault", iterations=2000)
    user, password = "teacher_settle", "Only-for-tests!1"
    store.register(user, password)
    store.set_display_name(user, "陈辅导员")
    roster = StudentStore(store=store, username=user)
    for idx in range(1, 4):
        roster.add(f"S{idx:03d}", f"学生{idx}", "软工2401")

    # 预置 2900 分并提前开启开关，待第 30 轮在导师页结算晋升 Lv.6
    assert _seed_ledger_rounds(store, user, 29, title_replace_enabled=True) == 2900

    vault = SensitiveVault(store, user)
    vault.unlock(password)
    for idx in range(1, 4):
        ph = base64.b64encode(_make_photo_bytes((40 * idx, 100, 180))).decode("ascii")
        vault.update(f"S{idx:03d}", lambda data, enc=ph: data.update(photo=enc))

    # 制造一轮已完成作答、等待解锁自动续结的记录（总分 2900 -> 3000）
    pending_round = new_round("软工2401", MODE_NAMES, 2)
    vault.record_practice_answer(pending_round, 1, MODE_NAMES, "S001", "S001")
    vault.record_practice_answer(pending_round, 2, MODE_NAMES, "S002", "S002")
    vault.lock()

    win = MainWindow(store=store, root=str(tmp_path / "vault"))
    win.resize(1200, 760)
    win.set_user(user)
    win.show()
    _pump(qapp, 0.08)

    try:
        # 尚未达 Lv.6 时仍显示原展示名
        assert win._user_label.text() == "陈辅导员"  # noqa: SLF001
        assert win._honor_badge.isVisible() is False  # noqa: SLF001
        assert "陈辅导员" in win.workbench_page._greeting_line.text()  # noqa: SLF001

        # 在主窗关联敏感库解锁后，导师页自动续结待结算积分并触发 practice_settled
        win.vault.unlock(password)
        win.mentor_page.sync_vault_state()
        _pump(qapp, 0.06)

        assert get_practice_summary(store, user).points == 3000
        assert win._user_label.text() == "桃李满园"  # noqa: SLF001
        assert "陈辅导员" in win._user_label.toolTip()  # noqa: SLF001
        assert win._honor_badge.isVisible() is True  # noqa: SLF001
        assert "桃李满园" in win.workbench_page._greeting_line.text()  # noqa: SLF001
        assert "陈辅导员" in win.workbench_page._greeting_line.toolTip()  # noqa: SLF001
        assert win.account_page._title_badge.text() == "Lv.6 桃李满园"  # noqa: SLF001
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()


def test_mentor_page_quiz_dialog_settlement_syncs_topbar_and_workbench(qapp, tmp_path):
    """在解锁状态下通过 MentorPage 刷完最后一题跨级到 Lv.6，顶栏与工作台即时刷新。"""
    from PySide6.QtCore import QTimer
    from ui.mentor_practice_dialog import PracticeDialog

    store = CryptoStore(tmp_path / "vault", iterations=2000)
    user, password = "teacher_quiz", "Only-for-tests!1"
    store.register(user, password)
    store.set_display_name(user, "周辅导员")
    roster = StudentStore(store=store, username=user)
    for idx in range(1, 5):
        roster.add(f"Q{idx:03d}", f"练习生{idx}", "软工2402")

    assert _seed_ledger_rounds(store, user, 29, title_replace_enabled=True) == 2900

    win = MainWindow(store=store, root=str(tmp_path / "vault"))
    win.resize(1200, 760)
    win.set_user(user)
    win.show()
    _pump(qapp, 0.06)

    try:
        win.vault.unlock(password)
        for idx in range(1, 5):
            ph = base64.b64encode(_make_photo_bytes((30 * idx, 140, 200))).decode("ascii")
            win.vault.update(f"Q{idx:03d}", lambda data, enc=ph: data.update(photo=enc))
        win.mentor_page.reload()
        win.mentor_page.sync_vault_state()
        _pump(qapp, 0.05)

        assert win._user_label.text() == "周辅导员"  # noqa: SLF001
        assert "周辅导员" in win.workbench_page._greeting_line.text()  # noqa: SLF001

        def _drive_quiz() -> None:
            dlg = next(
                (w for w in QApplication.topLevelWidgets() if isinstance(w, PracticeDialog) and w.isVisible()),
                None,
            )
            if dlg is None:
                QTimer.singleShot(25, _drive_quiz)
                return
            dlg.countdown_widget.skip()
            qapp.processEvents()
            total = len(dlg.targets)
            for step in range(total):
                idx = next(i for i, sid in enumerate(dlg.choices) if sid == dlg.target)
                dlg.options[idx].click()
                _pump_until(qapp, lambda d=dlg: (not d._busy) and d.next.isEnabled(), timeout_s=3.0)
                if step < total - 1:
                    dlg.next.click()
                    qapp.processEvents()
            dlg.next.click()
            qapp.processEvents()
            dlg.settlement_view.finish_button.click()

        QTimer.singleShot(40, _drive_quiz)
        win.mentor_page._quiz(MODE_NAMES, skip_countdown=True)  # noqa: SLF001
        _pump(qapp, 0.08)

        assert get_practice_summary(store, user).points == 3000
        assert win._user_label.text() == "桃李满园"  # noqa: SLF001
        assert "周辅导员" in win._user_label.toolTip()  # noqa: SLF001
        assert win._honor_badge.isVisible() is True  # noqa: SLF001
        assert "桃李满园" in win.workbench_page._greeting_line.text()  # noqa: SLF001
        assert "周辅导员" in win.workbench_page._greeting_line.toolTip()  # noqa: SLF001
        assert win.account_page._title_badge.text() == "Lv.6 桃李满园"  # noqa: SLF001
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 损坏账本与盐缺失：静默回退 Lv.1 与原名，绝不阻断自动登录与欢迎页
# --------------------------------------------------------------------------- #


def test_corrupt_ledger_and_missing_salt_silent_fallback_without_blocking_welcome(qapp, tmp_path):
    store = CryptoStore(tmp_path / "vault", iterations=2000)
    user, password = "teacher_corrupt", "Only-for-tests!1"
    store.register(user, password)
    store.set_display_name(user, "赵老师")
    _seed_ledger_rounds(store, user, 30, title_replace_enabled=True)

    ledger_path = user_file(store, user, PRACTICE_LEDGER_FILE)
    assert ledger_path is not None
    corrupt_bytes = ledger_path.read_bytes()[:-8] + b"corrupt!"
    ledger_path.write_bytes(corrupt_bytes)

    assert get_practice_summary(store, user) == default_practice_summary()

    finished_hits: list[bool] = []
    welcome = WelcomeWindow(
        user,
        root=str(tmp_path / "vault"),
        store=store,
        hold_ms=40,
        fade_ms=20,
    )
    welcome.finished.connect(lambda: finished_hits.append(True))
    win = MainWindow(store=store, root=str(tmp_path / "vault"))
    win.resize(1160, 740)
    win.set_user(user)
    win.show()

    try:
        assert welcome.display_name == "赵老师"
        assert "赵老师" in welcome.greeting
        assert welcome.is_title_glow_active is False
        welcome.run()
        assert _pump_until(qapp, lambda: bool(finished_hits), timeout_s=2.0)

        assert win._user_label.text() == "赵老师"  # noqa: SLF001
        assert win._honor_badge.isVisible() is False  # noqa: SLF001
        assert "赵老师" in win.workbench_page._greeting_line.text()  # noqa: SLF001
        assert win.account_page._title_badge.text() == "Lv.1 初识杏坛"  # noqa: SLF001

        # 损坏账本在个人中心点击开关时应安全报错并回滚复选框，且绝不覆写原密文
        win._switcher.switch(ACCOUNT_PAGE_INDEX, animate=False)  # noqa: SLF001
        _pump(qapp, 0.05)
        win.account_page._title_replace_check.click()  # noqa: SLF001
        _pump(qapp, 0.05)
        assert win.account_page._title_replace_check.isChecked() is False  # noqa: SLF001
        assert "失败" in win.account_page._title_replace_status.text()  # noqa: SLF001
        assert ledger_path.read_bytes() == corrupt_bytes

        # 应用盐缺失场景同样静默回退、绝不阻断欢迎页（同时涵盖自动读名回退与显式传名回退）
        salt = app_salt_path(store.root)
        salt.unlink()
        welcome_no_salt = WelcomeWindow(user, root=str(tmp_path / "vault"), store=store)
        welcome_explicit = WelcomeWindow(
            user,
            display_name="赵老师",
            root=str(tmp_path / "vault"),
            store=store,
        )
        try:
            assert welcome_no_salt.display_name == user
            assert user in welcome_no_salt.greeting
            assert welcome_no_salt.is_title_glow_active is False
            assert welcome_explicit.display_name == "赵老师"
            assert "赵老师" in welcome_explicit.greeting
            assert welcome_explicit.is_title_glow_active is False
        finally:
            welcome_no_salt.close()
            welcome_no_salt.deleteLater()
            welcome_explicit.close()
            welcome_explicit.deleteLater()
    finally:
        welcome.close()
        welcome.deleteLater()
        win.close()
        win.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 150% DPI 真实缩放像素渲染校验（独立子进程设定 QT_SCALE_FACTOR=1.5）
# --------------------------------------------------------------------------- #


def test_mentor_title_ui_150_dpi_subprocess(tmp_path):
    script = f"""
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_SCALE_FACTOR"] = "1.5"

from pathlib import Path
from uuid import uuid4
import time
from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QTextDocument, Qt as GuiQt
from PySide6.QtWidgets import QApplication, QGraphicsOpacityEffect, QLabel, QPushButton, QScrollArea, QToolTip, QWidget

from core.crypto_store import CryptoStore
from core.mentor_points import PRACTICE_LEDGER_FILE
from core.mentor_practice import MODE_NAMES, score_practice_round, settlement_result_to_dict
from core.user_store import save_user_json
from ui.frameless import SHADOW_MARGIN
from ui.main_window import ACCOUNT_PAGE_INDEX, WORKBENCH_PAGE_INDEX, MainWindow
from ui.welcome import HOLD_MS, WelcomeWindow, _CARD_H, _CARD_W

app = QApplication([])
app.setStyleSheet(Path("ui/styles.qss").read_text(encoding="utf-8"))

root = Path({str(tmp_path / "dpi150_vault")!r})
store = CryptoStore(root, iterations=2000)
user = "dpi_lv6_teacher"
store.register(user, "Only-for-tests!1")
store.set_display_name(user, "李辅导员")

settled = {{}}
before = 0
for idx in range(30):
    rid = uuid4().hex
    res = score_practice_round(
        session_id=rid,
        kind=MODE_NAMES,
        correct=3,
        wrong=0,
        total=3,
        before_points=before,
        prior_regular_rounds=0,
    )
    settled[rid] = {{
        "session_id": rid,
        "day": f"2026-{{1 + idx // 28:02d}}-{{1 + idx % 28:02d}}",
        "kind": MODE_NAMES,
        "awarded_points": res.awarded_points,
        "consumes_quota": True,
        "result": settlement_result_to_dict(res),
    }}
    before = res.after_points

save_user_json(
    store,
    user,
    PRACTICE_LEDGER_FILE,
    {{
        "version": 1,
        "total_points": 3000,
        "level": 6,
        "title": "桃李满园",
        "title_replace_enabled": True,
        "settled": settled,
    }},
)

assert HOLD_MS == 1500 and _CARD_W == 520 and _CARD_H == 280
welcome = WelcomeWindow(user, root=str(root), store=store)
welcome.setWindowOpacity(1.0)
welcome.show()
for _ in range(4):
    app.processEvents()

dpr = float(welcome.devicePixelRatioF())
assert abs(dpr - 1.5) < 0.05, f"期望 DPR=1.5，实际 {{dpr}}"
assert welcome.width() == _CARD_W + 2 * SHADOW_MARGIN
assert welcome.height() == _CARD_H + 2 * SHADOW_MARGIN
assert welcome.display_name == "桃李满园"
assert welcome.is_title_glow_active is True

shimmer = welcome.gold_shimmer_overlay
assert shimmer.isVisible()
shimmer.step_for_test(0.1)
for _ in range(3):
    app.processEvents()
pix1 = welcome.grab()
assert not pix1.isNull()
assert pix1.width() == int(round(welcome.width() * dpr))

shimmer.step_for_test(0.7)
for _ in range(3):
    app.processEvents()
pix2 = welcome.grab()
assert pix1.toImage() != pix2.toImage()
for w in [welcome, *welcome.findChildren(QWidget)]:
    assert not isinstance(w.graphicsEffect(), QGraphicsOpacityEffect)
welcome.close()

win = MainWindow(store=store, root=str(root))
win.setWindowOpacity(1.0)
win.resize(1240, 780)
win.set_user(user)
win.show()
for _ in range(5):
    app.processEvents()

assert win._user_label.text() == "桃李满园"
assert "李辅导员" in win._user_label.toolTip()
assert win._honor_badge.isVisible()
badge_rect = QRect(win._honor_badge.mapTo(win._topbar, QPoint(0, 0)), win._honor_badge.size())
label_rect = QRect(win._user_label.mapTo(win._topbar, QPoint(0, 0)), win._user_label.size())
assert win._topbar.rect().contains(badge_rect)
assert win._topbar.rect().contains(label_rect)
assert not badge_rect.intersects(label_rect)
assert "桃李满园" in win.workbench_page._greeting_line.text()
assert "李辅导员" in win.workbench_page._greeting_line.toolTip()
wb_pix = win.grab()
assert not wb_pix.isNull()
assert wb_pix.width() == int(round(win.width() * dpr))

win._switcher.switch(ACCOUNT_PAGE_INDEX, animate=False)
for _ in range(5):
    app.processEvents()

acct = win.account_page
assert acct._title_badge.text() == "Lv.6 桃李满园"
assert acct._title_replace_check.isChecked() is True
scroll = acct.findChild(QScrollArea)
assert scroll is not None and scroll.horizontalScrollBar().maximum() == 0
cards = [acct._profile_card, acct._ops_card, acct._security_card, acct._about_card]
rects = [QRect(c.mapTo(acct, QPoint(0, 0)), c.size()) for c in cards]
for i in range(len(rects)):
    for j in range(i + 1, len(rects)):
        assert not rects[i].intersects(rects[j])
for btn in acct.findChildren(QPushButton):
    if btn.isVisible():
        assert btn.width() >= btn.minimumSizeHint().width()

for w in [win, *win.findChildren(QWidget)]:
    assert not isinstance(w.graphicsEffect(), QGraphicsOpacityEffect)

acct_pix = win.grab()
assert not acct_pix.isNull()
win.close()

# 150% DPI 下同时验证含双空格、尖括号与 & 展示名在四处实际 QTipLabel 中的真实渲染
dpi_raw = "<b>Chen  Li</b> & 教研"
dpi_user2 = "dpi_lv6_special"
store.register(dpi_user2, "Only-for-tests!1")
assert store.set_display_name(dpi_user2, dpi_raw) == dpi_raw
save_user_json(
    store,
    dpi_user2,
    PRACTICE_LEDGER_FILE,
    {{
        "version": 1,
        "total_points": 3000,
        "level": 6,
        "title": "桃李满园",
        "title_replace_enabled": True,
        "settled": settled,
    }},
)

def _render_tip(text):
    d = QTextDocument()
    if GuiQt.mightBeRichText(text):
        d.setHtml(text)
    else:
        d.setPlainText(text)
    return d.toPlainText()

def _verify_live_tip(widget, expected):
    QToolTip.hideText()
    app.processEvents()
    QToolTip.showText(QPoint(24, 24), widget.toolTip(), widget)
    for _ in range(4):
        app.processEvents()
        time.sleep(0.01)
    lbl = next(
        (w for w in QApplication.topLevelWidgets() if isinstance(w, QLabel) and w.metaObject().className() == "QTipLabel" and w.isVisible()),
        None,
    )
    assert lbl is not None
    rendered = _render_tip(lbl.text())
    QToolTip.hideText()
    app.processEvents()
    assert expected in rendered
    assert "&amp;" not in rendered

welcome_sp = WelcomeWindow(dpi_user2, root=str(root), store=store)
welcome_sp.setWindowOpacity(1.0)
welcome_sp.show()
for _ in range(4):
    app.processEvents()
_verify_live_tip(welcome_sp._greeting, f"原展示名：{{dpi_raw}}")
welcome_sp.close()

win_sp = MainWindow(store=store, root=str(root))
win_sp.setWindowOpacity(1.0)
win_sp.resize(1240, 780)
win_sp.set_user(dpi_user2)
win_sp.show()
for _ in range(5):
    app.processEvents()
_verify_live_tip(win_sp._user_label, f"原展示名：{{dpi_raw}}")
_verify_live_tip(win_sp._honor_badge, f"原展示名：{{dpi_raw}}")
_verify_live_tip(win_sp.workbench_page._greeting_line, f"原展示名：{{dpi_raw}}")
win_sp.workbench_page._greeting_line.resize(220, 32)
for _ in range(4):
    app.processEvents()
_verify_live_tip(win_sp.workbench_page._greeting_line, f"原展示名：{{dpi_raw}}")
win_sp.close()
print("TITLE_DPI_150_OK")
"""
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QT_SCALE_FACTOR"] = "1.5"
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run(
        [sys.executable, "-E", "-X", "utf8", "-c", script],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"150% DPI 子进程失败：\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "TITLE_DPI_150_OK" in proc.stdout
