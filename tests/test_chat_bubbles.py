"""任务 C（#15）专项回归测试：AI 对话左右双边气泡 + 磨砂玻璃底 + 双方 QPainter 头像。

覆盖范围：
1. 源码与材质红线：零 QGraphicsOpacityEffect、零版本号字面量、零图片资源/emoji、零 Markdown。
2. 头像自绘：辅导员账号名首字主色渐变圆、AI 晨曦星徽渐变圆像素级验证。
3. 几何对齐与外侧头像：ChatDialog / GroundedChatDialog / ProfilePage 辅导员气泡靠右（头像在右）、
   AI 气泡靠左（头像在左），气泡旁显示时间，辅导员与 AI 磨砂底色调显著区分。
4. 流式逐字增长、自动滚底、隐藏重显清晰化，以及流式与鼠标悬停期间外层与可见控件零抖动。
5. 按天分组日期分割胶囊与右键导出/复制菜单契约。
"""

from __future__ import annotations

import ast
import os
from pathlib import Path
import re
import threading
import time
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt  # noqa: E402
from PySide6.QtGui import QHoverEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QGraphicsOpacityEffect,
    QPushButton,
    QWidget,
)

from core.archival import archive_key  # noqa: E402
from core.crypto_store import CryptoStore  # noqa: E402
from core.sensitive_vault import SensitiveVault  # noqa: E402
from ui import chat_dialog as chat  # noqa: E402
from ui import grounded_chat_dialog as grounded  # noqa: E402
from ui.materials import (  # noqa: E402
    AmbientSurfaceFrame,
    _RevealOverlay,
    reset_materials_runtime_for_tests,
    set_appearance_prefs,
)
from ui.pages.profile_page import ProfilePage  # noqa: E402
from ui.widgets.chat_bubbles import (  # noqa: E402
    THINKING_TEXT,
    ChatAvatarWidget,
    ChatBubbleCard,
    ChatBubbleRow,
    ChatBubbleView,
    extract_avatar_initial,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
_VERSION_LITERAL_RE = re.compile(r"^v?\d+\.\d+\.\d+$")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _reset_materials(tmp_path, monkeypatch):
    monkeypatch.setenv("SGMS_UI_STATE_PATH", str(tmp_path / "ui_state.ini"))
    reset_materials_runtime_for_tests()
    yield
    reset_materials_runtime_for_tests()


def _pump_until(app: QApplication, predicate, timeout: float = 4.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    app.processEvents()
    return bool(predicate())


def _fake_model(tmp_path: Path, name: str = "demo-q4") -> SimpleNamespace:
    path = tmp_path / f"{name}.gguf"
    if not path.exists():
        path.write_bytes(b"GGUF")
    return SimpleNamespace(name=name, label=name, display=name, path=path, usable=True)


class _ChunkEngine:
    n_ctx = 4096
    count_tokens = staticmethod(len)

    def __init__(self, chunks: tuple[str, ...]) -> None:
        self._chunks = chunks

    def load(self) -> None:
        return None

    def stream(self, _prompt: str, *_args, **_kwargs):
        for piece in self._chunks:
            yield piece


def test_chat_bubbles_source_redlines():
    """源码静态检查：无 QGraphicsOpacityEffect、无版本号字面量、无图片资源或 emoji。"""
    src = (REPO_ROOT / "ui" / "widgets" / "chat_bubbles.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            assert node.id != "QGraphicsOpacityEffect"
            assert node.id != "QPixmap"
        elif isinstance(node, ast.Attribute):
            assert node.attr != "QGraphicsOpacityEffect"
        elif isinstance(node, ast.alias):
            assert node.name != "QGraphicsOpacityEffect"
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            val = node.value.strip()
            assert not _VERSION_LITERAL_RE.match(val), f"禁止版本号字面量: {val!r}"
            for ch in val:
                assert ord(ch) < 0x1F300, f"禁止使用 emoji 字符: {ch!r}"


def test_avatar_initial_and_painter_rendering(qapp):
    """辅导员首字提取与双方 QPainter 圆形头像像素验证。"""
    assert extract_avatar_initial("张老师") == "张"
    assert extract_avatar_initial("teacher_a") == "T"
    assert extract_avatar_initial("   ") == "辅"

    user_avatar = ChatAvatarWidget("user", user_name="张老师")
    ai_avatar = ChatAvatarWidget("assistant")
    user_avatar.show()
    ai_avatar.show()
    qapp.processEvents()
    try:
        assert user_avatar.graphicsEffect() is None
        assert ai_avatar.graphicsEffect() is None
        assert user_avatar.glyph == "张"
        assert ai_avatar.glyph == "AI"

        img_u = user_avatar.grab().toImage()
        img_a = ai_avatar.grab().toImage()
        assert not img_u.isNull() and not img_a.isNull()
        assert int(round(img_u.width() / img_u.devicePixelRatio())) == user_avatar.width()
        assert int(round(img_a.width() / img_a.devicePixelRatio())) == ai_avatar.width()

        # 双方头像像素应有显著差异且各自包含多种色彩（非纯色块）
        diff = 0
        u_colors = set()
        a_colors = set()
        for x in range(4, img_u.width() - 4, 2):
            for y in range(4, img_u.height() - 4, 2):
                cu = img_u.pixel(x, y)
                ca = img_a.pixel(x, y)
                u_colors.add(cu)
                a_colors.add(ca)
                if cu != ca:
                    diff += 1
        assert diff > 20
        assert len(u_colors) > 3
        assert len(a_colors) > 3
    finally:
        user_avatar.close()
        ai_avatar.close()


def test_dual_side_bubble_layout_glass_tones_and_stream_clarity(qapp):
    """验证左右对齐、外侧头像、磨砂色差、流式逐字增长、自动滚底与隐藏重显立清。"""
    view = ChatBubbleView(user_name="张老师")
    view.resize(760, 360)
    view.show()
    qapp.processEvents()
    try:
        assert view.graphicsEffect() is None
        view.append_day_divider("2026-11-30")
        u_row = view.append_message("user", "请帮我梳理该生下学期重点学业帮扶思路。", time_text="12:30")
        view.clarity_controller.allow_offscreen = True

        # 流式分片逐字增长并触发清晰化过渡
        view.stream_chunk("一、优先稳住高等数学与线性代数等高学分核心必修课。", start_entry=True, prefix="朝夕助手：", tone="assistant", time_text="12:31")
        qapp.processEvents()
        assert view.clarity_controller.active_span_count >= 1
        assert view.clarity_controller.is_running
        a_row = view.bubble_rows()[-1]
        h1 = a_row.bubble.height()

        view.stream_chunk(
            "\n二、每周安排一次十五分钟的阶段复盘，拆解作业与随堂测验薄弱点，逐步建立正向反馈。\n"
            "三、结合班级学习小组形成同伴互助，考前两周完成真题错题清零。",
            start_entry=False,
        )
        qapp.processEvents()
        h2 = a_row.bubble.height()
        assert h2 > h1, f"流式续写后 AI 气泡高度应自然增长（{h1} -> {h2}）"

        # 隐藏再显示：必须立刻收敛至清晰态（不得停留在模糊态）
        view.hide()
        qapp.processEvents()
        assert not view.clarity_controller.is_running
        view.show()
        qapp.processEvents()
        assert view.clarity_controller.active_span_count == 0
        assert not view.clarity_controller.is_running

        # 几何断言：辅导员靠右、头像在气泡外侧（右侧）；AI 靠左、头像在气泡外侧（左侧）
        assert u_row.bubble.graphicsEffect() is None
        assert a_row.bubble.graphicsEffect() is None
        vp_mid = view.viewport().width() / 2.0
        u_bubble_center = u_row.bubble.geometry().center().x()
        a_bubble_center = a_row.bubble.geometry().center().x()
        assert u_bubble_center > vp_mid, f"辅导员气泡应靠右（center={u_bubble_center}, mid={vp_mid}）"
        assert a_bubble_center < vp_mid, f"AI 气泡应靠左（center={a_bubble_center}, mid={vp_mid}）"
        assert u_row.avatar.geometry().left() >= u_row.bubble.geometry().right(), "辅导员头像应在气泡右侧外侧"
        assert a_row.avatar.geometry().right() <= a_row.bubble.geometry().left(), "AI 头像应在气泡左侧外侧"

        # 时间元信息显示
        assert "12:30" in u_row.meta_label.text()
        assert "12:31" in a_row.meta_label.text()
        assert view.day_dividers() == ["2026-11-30"]

        # 磨砂主色 vs 中性色像素差异验证（辅导员气泡更偏蓝）
        u_img = u_row.bubble.grab().toImage()
        a_img = a_row.bubble.grab().toImage()
        cu = u_img.pixelColor(6, 6)
        ca = a_img.pixelColor(6, 6)
        assert (cu.blue() - cu.red()) > (ca.blue() - ca.red()), (
            f"辅导员气泡应带主色调（user={cu.name()}, ai={ca.name()}）"
        )

        # 多轮撑出滚动条后自动滚到底部
        for idx in range(8):
            view.append_message("user", f"第 {idx + 2} 轮补充提问，检查多轮自动滚动到底部。", time_text=f"12:3{idx % 6}")
            view.append_message("assistant", f"第 {idx + 2} 轮回答内容，保持磨砂玻璃视觉与稳定排版。", time_text=f"12:3{idx % 6}")
        for _ in range(5):
            qapp.processEvents()
        vbar = view.verticalScrollBar()
        assert vbar.maximum() > 0
        assert vbar.value() == vbar.maximum()

        # 关闭材质开关后仍能正常降级渲染
        set_appearance_prefs(ambient_materials=False, persist=False)
        assert not view.grab().isNull()
    finally:
        view.close()


def test_dialogs_and_profile_page_zero_jitter_on_stream_and_hover(qapp, tmp_path, monkeypatch):
    """验证 ChatDialog / GroundedChatDialog / ProfilePage：
    1) 流式生成期间外层兄弟控件零 geometry 抖动；
    2) 有气泡后 QTest.mouseMove 扫过气泡、头像与按钮时所有可见控件 geometry 变化严格为 0；
    3) 右键导出与按天分组均保留。
    """
    store = CryptoStore(tmp_path / "vault_c", iterations=2000)
    store.register("张老师", "Strong-Pass-2026!")
    vault = SensitiveVault(store, "张老师")
    model = _fake_model(tmp_path, "qwen-local")

    long_chunks = (
        "先稳定高学分核心课，",
        "每周安排一次阶段沟通，",
        "并记录复习进度与模拟测验变化，",
        "帮助学生逐步建立信心。",
    )
    monkeypatch.setattr(chat, "engine_available", lambda: (True, ""))
    monkeypatch.setattr(grounded, "engine_available", lambda: (True, ""))
    monkeypatch.setattr(grounded, "list_local_models", lambda *_: [model])
    monkeypatch.setattr(grounded, "LocalModelEngine", lambda _p: _ChunkEngine(long_chunks))
    monkeypatch.setattr("ui.pages.profile_page.engine_available", lambda: (True, ""))
    monkeypatch.setattr(
        ProfilePage,
        "_start_worker",
        staticmethod(lambda worker, *a, **kw: worker.run()),
    )

    def _snapshot(root_w: QWidget) -> dict[int, tuple[str, QRect]]:
        return {
            id(w): (f"{type(w).__name__}#{w.objectName()}", QRect(w.geometry()))
            for w in [root_w, *root_w.findChildren(QWidget)]
            if w.isVisible()
        }

    def _hover_sweep_assert(host: QWidget, label: str) -> None:
        for _ in range(6):
            qapp.processEvents()
        prev = _snapshot(host)
        changes: list[str] = []
        targets = [
            w
            for w in host.findChildren(QWidget)
            if w.isVisible()
            and w.width() >= 6
            and w.height() >= 6
            and not isinstance(w, _RevealOverlay)
            and (
                isinstance(w, (ChatBubbleCard, ChatAvatarWidget, QPushButton))
                or hasattr(w, "_tl_reveal_filter")
            )
        ]
        assert targets, f"{label} 缺少可扫描的可见气泡/按钮控件"
        for target in targets:
            pts = [
                QPoint(max(2, target.width() // 3), max(2, target.height() // 2)),
                QPoint(max(2, (target.width() * 2) // 3), max(2, target.height() // 2)),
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
                qapp.processEvents()
                cur = _snapshot(host)
                for wid, (wlabel, geo) in cur.items():
                    if wid in prev and prev[wid][1] != geo:
                        changes.append(f"{label}@{type(target).__name__}: {wlabel} {prev[wid][1].getRect()} -> {geo.getRect()}")
                prev = cur
            QApplication.sendEvent(
                target,
                QHoverEvent(QEvent.Type.HoverLeave, QPointF(-1, -1), QPointF(-1, -1), prev_pt),
            )
            qapp.processEvents()
        assert changes == [], f"{label} 悬停扫动期间发生抖动：\n" + "\n".join(changes[:8])

    # 1. ChatDialog
    dlg = chat.ChatDialog(None, store=store, username="张老师", engine=_ChunkEngine(long_chunks), models=[model])
    dlg.resize(980, 640)
    dlg.show()
    qapp.processEvents()
    try:
        banner = dlg.findChild(AmbientSurfaceFrame, "AiBanner")
        assert banner is not None
        outer_before = {
            "banner": QRect(banner.geometry()),
            "input": QRect(dlg.input_edit.geometry()),
            "send": QRect(dlg.send_button.geometry()),
            "picker": QRect(dlg._model_picker.geometry()),
        }
        assert dlg.submit("请给出该生学业帮扶方案") is True
        assert _pump_until(qapp, lambda: dlg._worker is None)
        qapp.processEvents()
        # 流式增长不能引起外层控件位移
        assert QRect(banner.geometry()) == outer_before["banner"]
        assert QRect(dlg.input_edit.geometry()) == outer_before["input"]
        assert QRect(dlg.send_button.geometry()) == outer_before["send"]
        assert QRect(dlg._model_picker.geometry()) == outer_before["picker"]

        rows = dlg.history_view.bubble_rows()
        assert len(rows) == 2
        assert rows[0].role == "user" and rows[0].avatar.glyph == "张"
        assert rows[1].role == "assistant" and rows[1].avatar.glyph == "AI"
        assert dlg.history_view.createStandardContextMenu().actions()
        _hover_sweep_assert(dlg, "ChatDialog")
    finally:
        dlg.close()

    # 2. GroundedChatDialog
    gdlg = grounded.GroundedChatDialog(None, vault, "")
    gdlg.resize(900, 660)
    gdlg.show()
    qapp.processEvents()
    try:
        g_banner = gdlg.findChild(AmbientSurfaceFrame, "AiBanner")
        assert g_banner is not None
        g_before = {
            "banner": QRect(g_banner.geometry()),
            "question": QRect(gdlg.question.geometry()),
            "ask_btn": QRect(gdlg._ask_btn.geometry()),
        }
        gdlg.question.setText("奖学金评定有哪些注意事项？")
        gdlg._ask()  # noqa: SLF001
        assert _pump_until(qapp, lambda: gdlg._worker is None)
        qapp.processEvents()
        assert QRect(g_banner.geometry()) == g_before["banner"]
        assert QRect(gdlg.question.geometry()) == g_before["question"]
        assert QRect(gdlg._ask_btn.geometry()) == g_before["ask_btn"]

        g_rows = gdlg.result.bubble_rows()
        assert len(g_rows) == 2
        assert g_rows[0].role == "user" and g_rows[0].avatar.glyph == "张"
        assert g_rows[1].role == "assistant"
        _hover_sweep_assert(gdlg, "GroundedChatDialog")
    finally:
        gdlg.close()

    # 3. ProfilePage 页内谈话区
    page = ProfilePage(store, chat_models=[model], chat_engine=_ChunkEngine(long_chunks))
    page.resize(1120, 720)
    page.set_user("张老师")
    page.show_student(
        {
            "key": archive_key("2024001", "李明"),
            "student_id": "2024001",
            "student": "李明",
            "results": {},
            "archive": None,
        }
    )
    page._tabs.setCurrentIndex(2)  # noqa: SLF001
    page.show()
    qapp.processEvents()
    try:
        assert isinstance(page._chat_view, ChatBubbleView)  # noqa: SLF001
        assert page.send_chat("梳理该生下阶段谈心重点") is True
        qapp.processEvents()
        p_rows = page._chat_view.bubble_rows()  # noqa: SLF001
        assert len(p_rows) == 2
        assert p_rows[0].role == "user" and p_rows[0].avatar.glyph == "张"
        assert p_rows[1].role == "assistant"
        _hover_sweep_assert(page, "ProfilePage-AI谈话")
    finally:
        page.close()


def test_streaming_growth_and_autoscroll_zero_geometry_jitter(qapp, tmp_path, monkeypatch):
    """B 判据流式专测：AI 气泡逐字增长并撑出滚动条自动滚底过程中，其他可见控件 geometry 变化严格为 0。"""
    store = CryptoStore(tmp_path / "vault_stream_jitter", iterations=2000)
    store.register("张老师", "Strong-Pass-2026!")
    vault = SensitiveVault(store, "张老师")
    model = _fake_model(tmp_path, "stream-q4")

    monkeypatch.setattr(chat, "engine_available", lambda: (True, ""))
    monkeypatch.setattr(grounded, "engine_available", lambda: (True, ""))
    monkeypatch.setattr(grounded, "list_local_models", lambda *_: [model])
    monkeypatch.setattr("ui.pages.profile_page.engine_available", lambda: (True, ""))

    def _snapshot_others(root: QWidget, exclude_roots: list[QWidget]) -> dict[int, tuple[str, QRect]]:
        excluded: set[int] = set()
        for er in exclude_roots:
            excluded.add(id(er))
            for child in er.findChildren(QWidget):
                excluded.add(id(child))
        return {
            id(w): (f"{type(w).__name__}#{w.objectName()}", QRect(w.geometry()))
            for w in [root, *root.findChildren(QWidget)]
            if w.isVisible() and id(w) not in excluded
        }

    chunks = [
        f"第 {idx:02d} 条建议：保持每周阶段复盘并重点巩固核心必修课作业与错题整理。\n"
        for idx in range(1, 25)
    ]

    def _verify_streaming(label: str, host: QWidget, view: ChatBubbleView) -> None:
        view.append_message("user", "请给我详细梳理这位学生的学业帮扶规划。", time_text="12:30")
        qapp.processEvents()
        view.stream_chunk(chunks[0], start_entry=True, prefix="朝夕助手：", tone="assistant", time_text="12:31")
        qapp.processEvents()

        rows = view.bubble_rows()
        user_row = rows[0]
        ai_row = rows[-1]
        h_start = ai_row.bubble.height()

        # 排除正在增长的当前 AI 气泡行与内部画布，监测其余全部可见控件（含 viewport、按钮、输入框、横幅）
        # 同时单独监测前序已渲染的用户气泡行与用户气泡卡片
        prev = _snapshot_others(host, [ai_row, view._canvas])  # noqa: SLF001
        prev_user_row = QRect(user_row.geometry())
        prev_user_bubble = QRect(user_row.bubble.geometry())
        changes: list[str] = []

        for step, piece in enumerate(chunks[1:], start=2):
            view.stream_chunk(piece, start_entry=False)
            qapp.processEvents()
            cur = _snapshot_others(host, [ai_row, view._canvas])  # noqa: SLF001
            for wid, (wlabel, geo) in cur.items():
                if wid in prev and prev[wid][1] != geo:
                    changes.append(
                        f"{label}#step{step}: {wlabel} {prev[wid][1].getRect()} -> {geo.getRect()}"
                    )
            prev = cur
            if QRect(user_row.geometry()) != prev_user_row:
                changes.append(
                    f"{label}#step{step}: user_row {prev_user_row.getRect()} -> {user_row.geometry().getRect()}"
                )
                prev_user_row = QRect(user_row.geometry())
            if QRect(user_row.bubble.geometry()) != prev_user_bubble:
                changes.append(
                    f"{label}#step{step}: user_bubble {prev_user_bubble.getRect()} -> {user_row.bubble.geometry().getRect()}"
                )
                prev_user_bubble = QRect(user_row.bubble.geometry())

        view.finish_stream()
        for _ in range(4):
            qapp.processEvents()

        h_end = ai_row.bubble.height()
        vbar = view.verticalScrollBar()
        assert h_end > h_start, f"{label} 流式输出后 AI 气泡高度未增长（{h_start} -> {h_end}）"
        assert vbar.maximum() > 0, f"{label} 流式内容应撑出滚动条"
        assert vbar.value() == vbar.maximum(), f"{label} 流式输出结束应自动滚到底部"
        assert changes == [], f"{label} 流式输出期间发生其他控件抖动：\n" + "\n".join(changes[:8])

    dlg = chat.ChatDialog(None, store=store, username="张老师", models=[model])
    dlg.resize(980, 640)
    dlg.show()
    qapp.processEvents()
    try:
        _verify_streaming("ChatDialog", dlg, dlg.history_view)
    finally:
        dlg.close()

    gdlg = grounded.GroundedChatDialog(None, vault, "")
    gdlg.resize(900, 660)
    gdlg.show()
    qapp.processEvents()
    try:
        _verify_streaming("GroundedChatDialog", gdlg, gdlg.result)
    finally:
        gdlg.close()

    page = ProfilePage(store, chat_models=[model])
    page.resize(1120, 720)
    page.set_user("张老师")
    page.show_student(
        {
            "key": archive_key("2024001", "李明"),
            "student_id": "2024001",
            "student": "李明",
            "results": {},
            "archive": None,
        }
    )
    page._tabs.setCurrentIndex(2)  # noqa: SLF001
    page.show()
    qapp.processEvents()
    try:
        _verify_streaming("ProfilePage", page, page._chat_view)  # noqa: SLF001
    finally:
        page.close()


def test_security_and_history_contracts_with_bubbles(qapp, tmp_path, monkeypatch):
    """显式验证 #7 五项安全与交互行为在双边磨砂气泡视图上完整保留：
    1) 跨片段脱敏；2) 锁库后清屏（气泡行清空）；3) 重显立清；4) 按天分组多日渲染；5) 右键导出谈话文本。
    """
    from core.user_store import save_user_json
    from PySide6.QtWidgets import QMenu

    store = CryptoStore(tmp_path / "vault_sec_c", iterations=2000)
    store.register("张老师", "Strong-Pass-2026!")
    vault = SensitiveVault(store, "张老师")
    vault.unlock("Strong-Pass-2026!")
    model = _fake_model(tmp_path, "sec-q4")

    # 1 & 2. GroundedChatDialog：跨片段脱敏 + 锁库后彻底清空可见气泡行
    split_chunks = ("建议校内沟通。手机 ", "139", "1234", "5678", "，邮箱 ", "demo", "@", "campus.edu.cn", "。")
    monkeypatch.setattr(grounded, "engine_available", lambda: (True, ""))
    monkeypatch.setattr(grounded, "list_local_models", lambda *_: [model])
    monkeypatch.setattr(grounded, "LocalModelEngine", lambda _p: _ChunkEngine(split_chunks))

    gdlg = grounded.GroundedChatDialog(None, vault, "2024001")
    gdlg.show()
    qapp.processEvents()
    try:
        gdlg.talk.setChecked(True)
        gdlg.question.setText("结合谈话给出联系建议")
        gdlg._ask()  # noqa: SLF001
        assert _pump_until(qapp, lambda: gdlg._worker is None)
        qapp.processEvents()
        ai_text = gdlg.result.bubble_rows()[-1].text_edit.toPlainText()
        assert "13912345678" not in ai_text
        assert "demo@campus.edu.cn" not in ai_text
        assert "[号码已隐去]" in ai_text
        assert "[邮箱已隐去]" in ai_text
        assert len(gdlg.result.bubble_rows()) == 2

        # 锁库清屏：文本与气泡控件必须同步清空
        vault.lock()
        gdlg._erase_if_locked()  # noqa: SLF001
        assert gdlg.result.toPlainText() == ""
        assert gdlg.result.bubble_rows() == []
        assert gdlg.status.text() == "敏感资料已锁定。"
    finally:
        gdlg.close()

    # 3, 4 & 5. ChatDialog：多日按天分组渲染 + 流式重显立清 + 右键菜单触发导出谈话文本
    save_user_json(
        store,
        "张老师",
        chat.CHAT_HISTORY_FILE,
        {
            "schema": chat.HISTORY_SCHEMA,
            "days": {
                "2026-11-29": [
                    {"role": "user", "text": "昨天的问题", "time": "09:15", "model": "sec-q4"},
                    {"role": "assistant", "text": "昨天的答复", "time": "09:16", "model": "sec-q4"},
                ],
                "2026-11-30": [
                    {"role": "user", "text": "今天的问题", "time": "10:20", "model": "sec-q4"},
                    {"role": "assistant", "text": "今天的答复", "time": "10:21", "model": "sec-q4"},
                ],
            },
        },
    )
    monkeypatch.setattr(chat, "engine_available", lambda: (True, ""))
    dlg = chat.ChatDialog(None, store=store, username="张老师", engine=_ChunkEngine(("新回复",)), models=[model])
    dlg.resize(980, 640)
    dlg.show()
    qapp.processEvents()
    try:
        # 按天分组：两天各有一条日期分割胶囊，4 条气泡分列左右
        assert dlg.history_view.day_dividers() == ["2026-11-29", "2026-11-30"]
        rows = dlg.history_view.bubble_rows()
        assert len(rows) == 4
        assert [r.role for r in rows] == ["user", "assistant", "user", "assistant"]
        assert "09:15" in rows[0].meta_label.text()
        assert "10:21" in rows[3].meta_label.text()

        # 重显时清晰化：流式中间隐藏再显示，模糊过渡立刻归零
        dlg.history_view.clarity_controller.allow_offscreen = True
        dlg.history_view.stream_chunk("正在流式输出的建议片段", start_entry=True, prefix="朝夕助手：", tone="assistant")
        qapp.processEvents()
        assert dlg.history_view.clarity_controller.active_span_count >= 1
        dlg.hide()
        qapp.processEvents()
        assert not dlg.history_view.clarity_controller.is_running
        dlg.show()
        qapp.processEvents()
        assert dlg.history_view.clarity_controller.active_span_count == 0
        assert not dlg.history_view.clarity_controller.is_running

        # 右键气泡菜单：真实触发「导出谈话文本…」Action 写出 UTF-8 文件
        export_target = tmp_path / "exported_chat.txt"
        monkeypatch.setattr(
            chat.QFileDialog,
            "getSaveFileName",
            staticmethod(lambda *_a, **_kw: (str(export_target), "文本文件 (*.txt)")),
        )
        captured_actions: list[str] = []
        orig_create_menu = dlg.history_view.createStandardContextMenu

        def _intercept_menu():
            menu = orig_create_menu()

            def _fake_exec(*_a, **_kw):
                for act in menu.actions():
                    if act.text():
                        captured_actions.append(act.text())
                    if "导出谈话文本" in act.text():
                        act.trigger()
                return None

            menu.exec = _fake_exec
            return menu

        monkeypatch.setattr(dlg.history_view, "createStandardContextMenu", _intercept_menu)
        rows[0].text_edit.context_requested.emit(QPoint(8, 8))
        qapp.processEvents()
        assert any("复制选中内容" in t for t in captured_actions)
        assert any("复制全部谈话" in t for t in captured_actions)
        assert any("导出谈话文本" in t for t in captured_actions)
        assert export_target.exists()
        exported = export_target.read_text(encoding="utf-8")
        assert "== 2026-11-29 ==" in exported
        assert "== 2026-11-30 ==" in exported
        assert "昨天的问题" in exported and "今天的答复" in exported
    finally:
        dlg.close()


class _BlockingEngine:
    """首 token 前一直等放行 —— 用来观察「思考中」占位是否立即出现。"""

    n_ctx = 4096
    count_tokens = staticmethod(len)

    def __init__(self, release: threading.Event) -> None:
        self._release = release

    def load(self) -> None:
        return None

    def stream(self, _prompt: str, *_args, **_kwargs):
        self._release.wait(3.0)
        yield "已收到你的问题，"


def test_thinking_placeholder_appears_immediately_and_never_jitters(qapp, tmp_path, monkeypatch):
    """B 判据：开始生成前 AI 头像与「思考中」立即出现；动画不动几何。

    覆盖：占位气泡 / 头像立即插入、动画仅换文字不改几何、首块 chunk 接管同一
    气泡、失败改中文提示、取消整行移除；ChatDialog.submit 与 ProfilePage.send_chat
    两个入口都在第一块 chunk 之前就能看到占位。
    """
    view = ChatBubbleView(user_name="张老师")
    view.resize(640, 440)
    view.show()
    qapp.processEvents()
    try:
        row = view.begin_thinking()
        qapp.processEvents()
        assert view.thinking_row is row
        assert len(view.bubble_rows()) == 1
        assert row.role == "assistant"
        assert row.avatar.glyph == "AI"
        assert row.bubble.thinking_active is True
        assert row.bubble.thinking_label.isVisible()
        assert row.bubble.thinking_label.width() == 86
        assert row.bubble.thinking_label.height() == 22
        assert row.bubble.thinking_label.text().startswith(THINKING_TEXT)

        def _geos() -> tuple[QRect, ...]:
            return (
                QRect(view.geometry()),
                QRect(row.geometry()),
                QRect(row.bubble.geometry()),
                QRect(row.avatar.geometry()),
                QRect(row.bubble.thinking_label.geometry()),
                QRect(row.bubble.text_edit.geometry()),
            )

        before = _geos()
        seen_text: set[str] = set()
        for _ in range(8):
            row.bubble._advance_thinking()  # noqa: SLF001 - 直接驱动帧，避免等待真实定时器
            qapp.processEvents()
            seen_text.add(row.bubble.thinking_label.text())
            assert _geos() == before, "「思考中」动画改变了控件几何"
        assert len(seen_text) >= 2, "「思考中」动画没有任何可见变化"

        # 首块 chunk 接管同一个气泡（不新增第二行）
        view.stream_chunk("第一段回答", start_entry=True, prefix="你：", tone="assistant")
        qapp.processEvents()
        assert len(view.bubble_rows()) == 1
        assert view.thinking_row is None
        assert row.bubble.thinking_active is False
        assert not row.bubble.thinking_label.isVisible()
        assert row.text_edit.isVisible()
        assert "第一段回答" in row.text_edit.toPlainText()

        # 失败：占位改成中文失败提示，不留「思考中」
        fail_row = view.begin_thinking()
        qapp.processEvents()
        view.fail_thinking("生成失败了，请再试一次。")
        qapp.processEvents()
        assert view.thinking_row is None
        assert fail_row.bubble.thinking_active is False
        assert "生成失败了" in fail_row.text_edit.toPlainText()
        assert THINKING_TEXT not in fail_row.text_edit.toPlainText()

        # 取消：整行移除
        rows_before = len(view.bubble_rows())
        view.begin_thinking()
        qapp.processEvents()
        view.cancel_thinking()
        qapp.processEvents()
        assert view.thinking_row is None
        assert len(view.bubble_rows()) == rows_before
    finally:
        view.close()

    store = CryptoStore(tmp_path / "vault_thinking", iterations=2000)
    store.register("张老师", "Strong-Pass-2026!")
    model = _fake_model(tmp_path, "thinking-q4")
    monkeypatch.setattr(chat, "engine_available", lambda: (True, ""))
    monkeypatch.setattr("ui.pages.profile_page.engine_available", lambda: (True, ""))

    # 1) ChatDialog.submit：后台线程卡在首 token 前，占位必须已经可见
    release = threading.Event()
    dlg = chat.ChatDialog(
        None,
        store=store,
        username="张老师",
        engine=_BlockingEngine(release),
        models=[model],
    )
    dlg.resize(960, 620)
    dlg.show()
    qapp.processEvents()
    try:
        assert dlg.submit("请给我一句鼓励") is True
        qapp.processEvents()
        assert dlg.history_view.thinking_row is not None
        d_rows = dlg.history_view.bubble_rows()
        assert len(d_rows) == 2
        assert d_rows[-1].role == "assistant" and d_rows[-1].avatar.glyph == "AI"
        assert d_rows[-1].bubble.thinking_active is True

        release.set()
        assert _pump_until(qapp, lambda: dlg._worker is None)  # noqa: SLF001
        qapp.processEvents()
        assert dlg.history_view.thinking_row is None
        final_rows = dlg.history_view.bubble_rows()
        assert len(final_rows) == 2
        assert not final_rows[-1].bubble.thinking_active
        assert "已收到" in final_rows[-1].text_edit.toPlainText()
    finally:
        release.set()
        dlg.close()

    # 2) ProfilePage.send_chat：worker 尚未启动时占位同样已就位
    monkeypatch.setattr(
        ProfilePage,
        "_start_worker",
        staticmethod(lambda worker, *a, **kw: None),  # 不跑线程，专门观察占位
    )
    page = ProfilePage(store, chat_models=[model], chat_engine=_ChunkEngine(("好的",)))
    page.resize(1120, 720)
    page.set_user("张老师")
    page.show_student(
        {
            "key": archive_key("2024001", "李明"),
            "student_id": "2024001",
            "student": "李明",
            "results": {},
            "archive": None,
        }
    )
    page._tabs.setCurrentIndex(2)  # noqa: SLF001
    page.show()
    qapp.processEvents()
    try:
        assert page.send_chat("先聊聊这周的安排") is True
        qapp.processEvents()
        assert page._chat_view.thinking_row is not None  # noqa: SLF001
        p_rows = page._chat_view.bubble_rows()  # noqa: SLF001
        assert len(p_rows) == 2 and p_rows[-1].role == "assistant"
        assert p_rows[-1].bubble.thinking_active is True

        page._stop_chat_worker()  # noqa: SLF001
        qapp.processEvents()
        assert page._chat_view.thinking_row is None  # noqa: SLF001
        assert len(page._chat_view.bubble_rows()) == 1  # noqa: SLF001
    finally:
        page.close()


# ---------------------------------------------------------------------------
# #379 返修回归：隐藏停表 + 跨分片复述清洗（三处对话入口）
# ---------------------------------------------------------------------------

#: 模型把用户问题拆成多块、连续重复；重复的第二遍跨了两个分片，
#: 只清洗单块是抓不到的，必须在累计原文上清洗。
_REPEAT_CHUNKS = (
    "我先说明。",
    "辅导员：请给我一句鼓励？",
    "\n用户: 请给我一句鼓励？",
    "\n收尾内容。",
)
_REPEAT_QUESTION = "请给我一句鼓励"
_REPEAT_EXPECTED = "我先说明。辅导员：请给我一句鼓励？"


def test_thinking_placeholder_stops_while_hidden(qapp):
    """#379 ③：气泡区隐藏时「思考中」计时器必须停表，重显后按需恢复。"""
    view = ChatBubbleView(user_name="张老师")
    view.resize(640, 440)
    view.show()
    qapp.processEvents()
    try:
        row = view.begin_thinking()
        qapp.processEvents()
        timer = row.bubble._thinking_timer  # noqa: SLF001
        assert timer.isActive()
        text_visible = row.bubble.thinking_label.text()

        view.hide()
        qapp.processEvents()
        assert not timer.isActive(), "气泡区隐藏后「思考中」计时器仍在跑"
        text_hidden = row.bubble.thinking_label.text()
        row.bubble._advance_thinking()  # noqa: SLF001 - 即使被手动驱动也不许改字
        assert row.bubble.thinking_label.text() == text_hidden
        assert not timer.isActive()

        view.show()
        qapp.processEvents()
        assert timer.isActive(), "重显后「思考中」计时器没有恢复"

        geo = QRect(row.bubble.geometry())
        seen: set[str] = set()
        for _ in range(3):
            row.bubble._advance_thinking()  # noqa: SLF001
            qapp.processEvents()
            seen.add(row.bubble.thinking_label.text())
            assert QRect(row.bubble.geometry()) == geo, "「思考中」动画改变了几何"
        assert any(text != text_hidden for text in seen), "重显后「思考中」动画没有恢复变化"
    finally:
        view.cancel_thinking()
        view.close()


def test_replace_stream_text_rebuilds_same_bubble(qapp):
    """清洗结果比已显示文本短时，整段重建**同一个**气泡，不新增一行。"""
    view = ChatBubbleView(user_name="张老师")
    view.resize(640, 360)
    view.show()
    qapp.processEvents()
    try:
        view.stream_chunk("[说明]", start_entry=True, prefix="你：", tone="assistant")
        qapp.processEvents()
        row = view.bubble_rows()[-1]
        assert row.text_edit.toPlainText() == "[说明]"
        view.replace_stream_text("说明")
        qapp.processEvents()
        assert view.bubble_rows() == [row]
        assert row.text_edit.toPlainText() == "说明"
        assert view.toPlainText().endswith("：说明")
    finally:
        view.close()


def test_chat_dialog_sanitizes_cross_chunk_repetition(qapp, tmp_path, monkeypatch):
    """#379 ②：ChatDialog 实际气泡与完成后历史都必须去掉跨分片复述。"""
    store = CryptoStore(tmp_path / "vault_sanitize_chat", iterations=2000)
    store.register("张老师", "Strong-Pass-2026!")
    model = _fake_model(tmp_path, "sanitize-chat-q4")
    monkeypatch.setattr(chat, "engine_available", lambda: (True, ""))

    dlg = chat.ChatDialog(
        None,
        store=store,
        username="张老师",
        engine=_ChunkEngine(_REPEAT_CHUNKS),
        models=[model],
    )
    dlg.resize(960, 620)
    dlg.show()
    qapp.processEvents()
    try:
        assert dlg.submit(_REPEAT_QUESTION) is True
        assert _pump_until(qapp, lambda: dlg._worker is None)  # noqa: SLF001
        qapp.processEvents()
        rows = dlg.history_view.bubble_rows()
        assert len(rows) == 2
        bubble_text = rows[-1].text_edit.toPlainText()
        assert bubble_text == _REPEAT_EXPECTED, f"气泡仍含复述：{bubble_text!r}"
        turns = dlg.messages()
        assert turns[-1]["role"] == "assistant"
        assert turns[-1]["text"] == _REPEAT_EXPECTED, "完成后历史仍含复述"
    finally:
        dlg.close()


def test_grounded_dialog_sanitizes_cross_chunk_repetition(qapp, tmp_path, monkeypatch):
    """#379 ②：GroundedChatDialog 的气泡同样按累计原文清洗。"""
    store = CryptoStore(tmp_path / "vault_sanitize_grounded", iterations=2000)
    store.register("张老师", "Strong-Pass-2026!")
    vault = SensitiveVault(store, "张老师")
    model = _fake_model(tmp_path, "sanitize-grounded-q4")
    chunks = (
        "建议先沟通。",
        "问题：奖学金评定有哪些注意事项？",
        "\n用户: 奖学金评定有哪些注意事项？",
        "\n附加内容。",
    )
    monkeypatch.setattr(grounded, "engine_available", lambda: (True, ""))
    monkeypatch.setattr(grounded, "list_local_models", lambda *_: [model])
    monkeypatch.setattr(grounded, "LocalModelEngine", lambda _p: _ChunkEngine(chunks))

    gdlg = grounded.GroundedChatDialog(None, vault, "")
    gdlg.resize(900, 660)
    gdlg.show()
    qapp.processEvents()
    try:
        gdlg.question.setText("奖学金评定有哪些注意事项？")
        gdlg._ask()  # noqa: SLF001
        assert _pump_until(qapp, lambda: gdlg._worker is None)  # noqa: SLF001
        qapp.processEvents()
        ai_text = gdlg.result.bubble_rows()[-1].text_edit.toPlainText()
        assert ai_text == "建议先沟通。问题：奖学金评定有哪些注意事项？"
        assert "附加内容" not in ai_text
    finally:
        gdlg.close()


def test_profile_chat_sanitizes_cross_chunk_repetition(qapp, tmp_path, monkeypatch):
    """#379 ②：侧写页 AI 谈话的气泡与历史同样按累计原文清洗。"""
    store = CryptoStore(tmp_path / "vault_sanitize_profile", iterations=2000)
    store.register("张老师", "Strong-Pass-2026!")
    model = _fake_model(tmp_path, "sanitize-profile-q4")
    monkeypatch.setattr("ui.pages.profile_page.engine_available", lambda: (True, ""))
    monkeypatch.setattr(
        ProfilePage,
        "_start_worker",
        staticmethod(lambda worker, *a, **kw: worker.run()),
    )

    page = ProfilePage(store, chat_models=[model], chat_engine=_ChunkEngine(_REPEAT_CHUNKS))
    page.resize(1120, 720)
    page.set_user("张老师")
    page.show_student(
        {
            "key": archive_key("2024001", "李明"),
            "student_id": "2024001",
            "student": "李明",
            "results": {},
            "archive": None,
        }
    )
    page._tabs.setCurrentIndex(2)  # noqa: SLF001
    page.show()
    qapp.processEvents()
    try:
        assert page.send_chat(_REPEAT_QUESTION) is True
        qapp.processEvents()
        ai_text = page._chat_view.bubble_rows()[-1].text_edit.toPlainText()  # noqa: SLF001
        assert ai_text == _REPEAT_EXPECTED, f"侧写页气泡仍含复述：{ai_text!r}"
        assert page._chat_history[-1]["role"] == "assistant"  # noqa: SLF001
        assert page._chat_history[-1]["text"] == _REPEAT_EXPECTED  # noqa: SLF001
    finally:
        page.close()
