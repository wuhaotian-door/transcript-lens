"""任务 #16（D · 工作台看板重构）专项回归：配色令牌、排版对齐、动效生命周期与零抖动。"""

from __future__ import annotations

import ast
import re
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect
from PySide6.QtGui import QHoverEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsOpacityEffect,
    QLabel,
    QPushButton,
    QWidget,
)

from core.crypto_store import CryptoStore
from core.database import GradeHistoryDB, StudentStore
from core.knowledge import KnowledgeLibrary
from ui.materials import (
    AmbientSurfaceFrame,
    BreathingIndicator,
    RevealHighlightFilter,
    _RevealOverlay,
    reset_materials_runtime_for_tests,
    set_appearance_prefs,
)
from ui.pages.workbench_page import Overview, WorkbenchPage
from ui.tokens import (
    COLOR_WB_MASTHEAD_MUTED,
    WORKBENCH_RING_PALETTE,
    WORKBENCH_TONE_TOKENS,
)
from ui.widgets.workbench_ring import WorkbenchRingChart
from ui.workbench_widgets import (
    WorkbenchMetricCard,
    WorkbenchQuickActionCard,
    WorkbenchSummaryPill,
    WorkbenchTodoRow,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
_HEX_COLOR_RE = re.compile(r"#[0-9A-Fa-f]{3,8}\b")
_VERSION_LITERAL_RE = re.compile(r"^v?\d+\.\d+\.\d+$")
_MARKDOWN_PATTERNS = ("**", "###", "```")


@pytest.fixture
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def clean_materials(tmp_path, monkeypatch):
    monkeypatch.setenv("TL_UI_STATE", str(tmp_path / "ui_state.ini"))
    reset_materials_runtime_for_tests()
    set_appearance_prefs(ambient_materials=True, breathing_motion=True, persist=False)
    yield
    reset_materials_runtime_for_tests()


def _pump(app: QApplication, seconds: float = 0.08) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)


def _sample_overview() -> Overview:
    return Overview(
        students=64,
        archived=4,
        classes=(("计科2401", 34), ("计科2402", 30)),
        grades=256,
        term_counts=(("大一上", 128), ("大一下", 128)),
        regulations=(("本科生奖学金评定办法", "演示学院 · 2025-2026"),),
        last_import="2026-11-29 18:30",
    )


def test_workbench_uses_tokens_only_and_four_color_groups():
    """页面、环图和看板组件内不得写死色值、不得引用 QGraphicsOpacityEffect，色板不超过 4 组。"""
    assert len(WORKBENCH_TONE_TOKENS) <= 4
    assert set(WORKBENCH_TONE_TOKENS.keys()) == {"primary", "secondary", "accent", "neutral"}
    assert len(WORKBENCH_RING_PALETTE) >= 4

    for rel in (
        "ui/pages/workbench_page.py",
        "ui/widgets/workbench_ring.py",
        "ui/workbench_widgets.py",
    ):
        src = (REPO_ROOT / rel).read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                assert node.id != "QGraphicsOpacityEffect", f"{rel} 禁止引用 QGraphicsOpacityEffect"
            elif isinstance(node, ast.Attribute):
                assert node.attr != "QGraphicsOpacityEffect", f"{rel} 禁止引用 QGraphicsOpacityEffect"
            elif isinstance(node, ast.alias):
                assert node.name != "QGraphicsOpacityEffect", f"{rel} 禁止引用 QGraphicsOpacityEffect"
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                text = node.value
                assert not _HEX_COLOR_RE.search(text), f"{rel} 禁止硬编码色值: {text!r}"
                assert not _VERSION_LITERAL_RE.match(text.strip()), f"{rel} 禁止写死版本号: {text!r}"


def test_workbench_layout_signals_and_responsive_alignment(qt_app, tmp_path, clean_materials):
    """核验三段式重排、全部 5 个业务信号、默认与最大化自适应栅格对齐及文案红线。"""
    store = CryptoStore(tmp_path / "vault", iterations=2000)
    store.register("teacher_wb", "synthetic-pass-202")
    sstore = StudentStore(store=store, username="teacher_wb")
    sstore.add("2024001", "林一", "计科2401", gender="女")
    sstore.add("2024002", "陈二", "计科2402", gender="男")
    gdb = GradeHistoryDB(store=store, username="teacher_wb")
    gdb.apply(
        [
            {"student_id": "2024001", "student_name": "林一", "class_name": "计科2401", "course_name": "高数", "credit": 4.0, "score": 92.0, "category": "必修"},
            {"student_id": "2024002", "student_name": "陈二", "class_name": "计科2402", "course_name": "线代", "credit": 3.0, "score": 86.0, "category": "必修"},
        ],
        semester="大一上",
        batch_id="b1",
    )
    policy = tmp_path / "policy.txt"
    policy.write_text("本科生综合奖学金每学年评定一次。", encoding="utf-8")
    KnowledgeLibrary(store, "teacher_wb").add(
        policy,
        {"title": "奖学金评定办法", "source": "学生处", "school": "演示大学", "year": "2025-2026"},
    )

    page = WorkbenchPage(store)
    page.resize(1120, 780)
    page.set_user("teacher_wb")
    page.show()
    _pump(qt_app, 0.35)

    try:
        assert page.graphicsEffect() is None
        assert page.findChild(AmbientSurfaceFrame, "WorkbenchMasthead") is not None
        assert page.findChildren(BreathingIndicator)
        assert len(page.findChildren(WorkbenchMetricCard)) == 4
        assert len(page.findChildren(WorkbenchSummaryPill)) == 2
        assert len(page.findChildren(WorkbenchQuickActionCard)) == 4
        assert len(page.findChildren(WorkbenchRingChart)) == 2
        assert len(page.findChildren(WorkbenchTodoRow)) >= 1

        for w in page.findChildren(QWidget):
            assert not isinstance(w.graphicsEffect(), QGraphicsOpacityEffect)

        # 文案红线：零 Markdown 记号、零「激活」字样
        for lbl in page.findChildren(QLabel):
            txt = lbl.text()
            for bad in _MARKDOWN_PATTERNS:
                assert bad not in txt, f"发现 Markdown 符号 {bad!r}: {txt!r}"
            assert "激活" not in txt, f"发现禁用词「激活」: {txt!r}"
        for btn in page.findChildren(QPushButton):
            txt = f"{btn.text()} {btn.accessibleName()} {btn.toolTip()}"
            for bad in _MARKDOWN_PATTERNS:
                assert bad not in txt
            assert "激活" not in txt

        # 核验 4 张指标卡片在同一行且近似等宽（允许 ±2px 舍入）
        cards = page.findChildren(WorkbenchMetricCard)
        ys = {c.y() for c in cards}
        assert len(ys) == 1
        widths = [c.width() for c in cards]
        assert max(widths) - min(widths) <= 2

        # 放大到最大化尺寸，指标卡片同步拉宽并仍保持对齐
        page.resize(1680, 960)
        _pump(qt_app, 0.06)
        wide_widths = [c.width() for c in cards]
        assert min(wide_widths) > max(widths)
        assert max(wide_widths) - min(wide_widths) <= 2

        # 验证 5 个核心信号全部连通（特别是 models_requested）
        fired: list[str] = []
        page.import_requested.connect(lambda: fired.append("import"))
        page.archive_requested.connect(lambda: fired.append("archive"))
        page.grades_requested.connect(lambda: fired.append("grades"))
        page.knowledge_requested.connect(lambda: fired.append("knowledge"))
        page.models_requested.connect(lambda: fired.append("models"))

        page.findChild(QPushButton, "WorkbenchPrimary").click()
        quick_by_name = {c.accessibleName(): c for c in page.findChildren(WorkbenchQuickActionCard)}
        for name in ("成长档案", "成绩透析", "学校规章", "模型中心"):
            assert name in quick_by_name
            quick_by_name[name].click()
        qt_app.processEvents()
        assert fired == ["import", "archive", "grades", "knowledge", "models"]
    finally:
        page.close()
        page.deleteLater()
        qt_app.processEvents()


def test_workbench_entrance_animations_and_stop_on_hide(qt_app, tmp_path, clean_materials):
    """核验数字递增与进度环扫描动效启动、推进、隐藏即停并落定终态，以及关闭动效开关行为。"""
    store = CryptoStore(tmp_path / "vault_anim", iterations=2000)
    store.register("teacher_anim", "synthetic-pass-202")
    page = WorkbenchPage(store)
    page.set_allow_offscreen_animations(True)
    page.resize(1120, 780)
    page.set_user("teacher_anim")
    page.show()
    _pump(qt_app, 0.15)

    try:
        page._generation += 1  # noqa: SLF001
        page._render(_sample_overview())  # noqa: SLF001
        qt_app.processEvents()

        # 刚触发渲染时，数字递增与进度环扫描应处于运行态
        assert page.has_running_animations
        assert any(card.value_label.is_animating for card in page._metric_cards)  # noqa: SLF001
        assert any(chart.is_sweeping for chart in page._ring_charts)  # noqa: SLF001

        # 页面隐藏后，全部动画必须立即停止并落定到准确终态
        page.hide()
        qt_app.processEvents()
        assert not page.has_running_animations
        assert [lbl.text() for lbl in page._metrics] == ["64", "2", "256", "2"]  # noqa: SLF001
        assert all(chart.ring.sweep_progress == pytest.approx(1.0) for chart in page._ring_charts)  # noqa: SLF001

        # 重新进入页面时再次触发进场动效（不让空库异步覆盖合成样例）
        page.show()
        page._generation += 1  # noqa: SLF001
        qt_app.processEvents()
        assert page.has_running_animations

        # 等待动效自然收敛
        _pump(qt_app, 0.72)
        assert not page.has_running_animations
        assert [lbl.text() for lbl in page._metrics] == ["64", "2", "256", "2"]  # noqa: SLF001
        assert all(chart.ring.sweep_progress == pytest.approx(1.0) for chart in page._ring_charts)  # noqa: SLF001

        # 关闭全局呼吸动效开关后，重播不再启动动画，直接静态展示终态
        set_appearance_prefs(breathing_motion=False, persist=False)
        page.replay_entrance_animations()
        qt_app.processEvents()
        assert not page.has_running_animations
        assert [lbl.text() for lbl in page._metrics] == ["64", "2", "256", "2"]  # noqa: SLF001
    finally:
        page.close()
        page.deleteLater()
        qt_app.processEvents()


def test_workbench_hover_sweep_zero_geometry_changes(qt_app, tmp_path, clean_materials):
    """鼠标扫描工作台全部可见卡片、环图、图例、待办行和快捷入口，geometry 变化严格为 0。"""
    qss = (REPO_ROOT / "ui" / "styles.qss").read_text(encoding="utf-8")
    prev_qss = qt_app.styleSheet()
    qt_app.setStyleSheet(qss)

    store = CryptoStore(tmp_path / "vault_hover", iterations=2000)
    store.register("teacher_hover", "synthetic-pass-202")
    page = WorkbenchPage(store)
    page.resize(1220, 820)
    page.set_user("teacher_hover")
    page.show()
    _pump(qt_app, 0.12)
    page._generation += 1  # noqa: SLF001
    page._render(_sample_overview())  # noqa: SLF001
    _pump(qt_app, 0.12)

    def _snapshot(root: QWidget) -> dict[int, tuple[str, QRect]]:
        return {
            id(w): (f"{type(w).__name__}#{w.objectName()}", QRect(w.geometry()))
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
        prev = _snapshot(page)
        changes: list[str] = []
        targets = [
            w
            for w in page.findChildren(QWidget)
            if w.isVisible()
            and w.width() >= 6
            and w.height() >= 6
            and not isinstance(w, _RevealOverlay)
            and (
                hasattr(w, "_tl_reveal_filter")
                or isinstance(w, (QPushButton, WorkbenchMetricCard, WorkbenchQuickActionCard, WorkbenchTodoRow))
                or w.objectName() in ("WorkbenchLegend", "WorkbenchMasthead")
            )
        ]
        assert len(targets) >= 12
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
                cur = _snapshot(page)
                for wid, (wlabel, geo) in cur.items():
                    if wid in prev and prev[wid][1] != geo:
                        changes.append(f"{type(target).__name__}: {wlabel} {prev[wid][1].getRect()} -> {geo.getRect()}")
                prev = cur
            QApplication.sendEvent(
                target,
                QHoverEvent(QEvent.Type.HoverLeave, QPointF(-1, -1), QPointF(-1, -1), prev_pt),
            )
            qt_app.processEvents()
            cur = _snapshot(page)
            for wid, (wlabel, geo) in cur.items():
                if wid in prev and prev[wid][1] != geo:
                    changes.append(f"leave: {wlabel} {prev[wid][1].getRect()} -> {geo.getRect()}")
            prev = cur

        assert sync_calls == 0, f"悬停扫描期间不应触发 _sync_geometry（实际 {sync_calls} 次）"
        assert changes == [], "检测到控件 geometry 抖动：\n" + "\n".join(changes[:10])
    finally:
        RevealHighlightFilter._sync_geometry = orig_sync  # type: ignore[method-assign,SLF001]
        page.close()
        page.deleteLater()
        qt_app.setStyleSheet(prev_qss)
        qt_app.processEvents()


def test_workbench_visual_contrast_greeting_and_quick_tooltips(qt_app, tmp_path, clean_materials):
    """核验 #16 退回小修三处视觉细节：今日概况浅色前景、待办胶囊浅色字、默认宽度完整账号名与快捷入口 tooltip。"""
    qss = (REPO_ROOT / "ui" / "styles.qss").read_text(encoding="utf-8")
    prev_qss = qt_app.styleSheet()
    qt_app.setStyleSheet(qss)

    store = CryptoStore(tmp_path / "vault_visual", iterations=2000)
    store.register("陈辅导员", "synthetic-pass-202")
    page = WorkbenchPage(store)
    # 模拟默认 1280x820 窗口下工作台内容区实际宽度（约 1080px）
    page.resize(1080, 760)
    page.set_user("陈辅导员")
    page.show()
    _pump(qt_app, 0.12)
    page._generation += 1  # noqa: SLF001
    page._render(_sample_overview())  # noqa: SLF001
    _pump(qt_app, 0.12)

    try:
        # ① 深色横幅第二行今日概况必须显式使用浅色前景（覆盖全局 QWidget 深色字）
        assert COLOR_WB_MASTHEAD_MUTED.lower() in page._today_brief.styleSheet().lower()  # noqa: SLF001

        # ② 待办行末胶囊按钮使用浅色前景字，悬停/按下尺寸保持恒定
        todo_rows = page.findChildren(WorkbenchTodoRow)
        assert len(todo_rows) >= 2
        row0 = todo_rows[0]
        base_geo = QRect(row0.geometry())
        img_normal = row0.grab().toImage()
        # 胶囊区域（右侧）应存在亮色浅字像素（接近 #F8FAFC）
        bright_pixels = 0
        for x in range(max(0, img_normal.width() - 95), img_normal.width() - 8):
            for y in range(10, img_normal.height() - 10):
                c = img_normal.pixelColor(x, y)
                if c.red() >= 230 and c.green() >= 235 and c.blue() >= 240:
                    bright_pixels += 1
        assert bright_pixels >= 20, f"待办胶囊按钮未检测到浅色前景字像素（仅 {bright_pixels} 个）"
        row0.setDown(True)
        row0.repaint()
        qt_app.processEvents()
        assert QRect(row0.geometry()) == base_geo
        row0.setDown(False)

        # ③ 默认宽度下账号名必须完整显示（不得截成「陈…」），且超长账号名同样优先压缩诗句段
        greeting_html = page._greeting_line.text()  # noqa: SLF001
        assert "陈辅导员" in greeting_html
        assert "陈…" not in greeting_html

        page._greeting_line.set_greeting("停车坐爱枫林晚", "现在11月", "计算机学院陈辅导员", "欢迎回来")  # noqa: SLF001
        qt_app.processEvents()
        assert "计算机学院陈辅导员" in page._greeting_line.text()  # noqa: SLF001

        # 快捷入口副标题 tooltip 显示全文
        expected_tooltips = {
            "成长档案": "名册管理、个人侧写与谈话",
            "成绩透析": "多口径加权与奖学金测算",
            "学校规章": "制度检索与政策依据管理",
            "模型中心": "本地模型下载与推理配置",
        }
        for card in page.findChildren(WorkbenchQuickActionCard):
            title = card.accessibleName()
            assert title in expected_tooltips
            assert expected_tooltips[title] in card.toolTip()
    finally:
        page.close()
        page.deleteLater()
        qt_app.setStyleSheet(prev_qss)
        qt_app.processEvents()
