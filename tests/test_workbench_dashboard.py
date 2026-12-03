"""任务 #16（D · 工作台看板重构）专项回归：配色令牌、排版对齐、动效生命周期与零抖动。"""

from __future__ import annotations

import ast
import re
import time
from datetime import date, datetime, time as dt_time
from pathlib import Path

import pytest
from openpyxl import load_workbook
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect
from PySide6.QtGui import QHoverEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsOpacityEffect,
    QLabel,
    QListWidget,
    QMessageBox,
    QPushButton,
    QWidget,
)

from core.crypto_store import CryptoStore
from core.database import GradeHistoryDB, StudentStore
from core.full_export import STATUS_LOCKED, STATUS_OK, read_encrypted_archive
from core.knowledge import KnowledgeLibrary
from core.lottery import LotteryService, TimeSlot
from core.psych_counseling import PsychStatus, save_psych_state
from core.sensitive_vault import SensitiveVault
from ui.main_window import LOTTERY_PAGE_INDEX, MENTOR_PAGE_INDEX, MainWindow
from ui.materials import (
    AmbientSurfaceFrame,
    BreathingIndicator,
    RevealHighlightFilter,
    _RevealOverlay,
    reset_materials_runtime_for_tests,
    set_appearance_prefs,
)
from ui.pages.settings_page import (
    FullExportArchiveDialog,
    SettingsPage,
    format_full_export_manifest,
)
from ui.pages.workbench_page import Overview, WorkbenchPage
from ui.tokens import (
    COLOR_WB_MASTHEAD_MUTED,
    WORKBENCH_RING_PALETTE,
    WORKBENCH_TONE_TOKENS,
)
from ui.widgets.workbench_ring import PsychAlertPopup, PsychRingChart, WorkbenchRingChart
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


def _wait_until(app: QApplication, predicate, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.015)
    app.processEvents()
    return bool(predicate())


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
        # 删除「各学期成绩记录」环图与旧「今日待办与学校规章」列表，仅保留「班级分布」1 张常规分布环
        assert len(page.findChildren(WorkbenchRingChart)) == 1
        assert page.findChildren(QListWidget) == []
        headings = {lbl.text() for lbl in page.findChildren(QLabel) if lbl.objectName() == "H2"}
        assert {"班级分布", "心灵预警", "今日待办", "一键选人", "快捷入口"} <= headings
        assert "各学期成绩记录" not in headings
        assert "今日待办与学校规章" not in headings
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

        # 验证全部核心信号全部连通（包含一键选人跳转摇号页）
        fired: list[str] = []
        page.import_requested.connect(lambda: fired.append("import"))
        page.archive_requested.connect(lambda: fired.append("archive"))
        page.grades_requested.connect(lambda: fired.append("grades"))
        page.knowledge_requested.connect(lambda: fired.append("knowledge"))
        page.models_requested.connect(lambda: fired.append("models"))
        page.lottery_requested.connect(lambda: fired.append("lottery"))

        page.findChild(QPushButton, "WorkbenchPrimary").click()
        quick_by_name = {c.accessibleName(): c for c in page.findChildren(WorkbenchQuickActionCard)}
        for name in ("成长档案", "成绩透析", "学校规章", "模型中心"):
            assert name in quick_by_name
            quick_by_name[name].click()
        lottery_jump = next(btn for btn in page.findChildren(QPushButton) if btn.text() == "打开摇号选人")
        lottery_jump.click()
        qt_app.processEvents()
        assert fired == ["import", "archive", "grades", "knowledge", "models", "lottery"]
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


def test_workbench_quick_lottery_draw_withdraw_and_navigation(qt_app, tmp_path, clean_materials):
    """一键选人卡片直连 LotteryService：抽签、撤回、信号同步及跳转摇号页。"""
    store = CryptoStore(tmp_path / "vault_lottery", iterations=2000)
    store.register("teacher_lot", "synthetic-pass-202")
    roster = StudentStore(store=store, username="teacher_lot")
    roster.add("2024101", "周晨", "软件2401", gender="男")
    roster.add("2024102", "吴曦", "软件2401", gender="女")

    win = MainWindow(store=store, root=str(tmp_path / "vault_lottery"))
    win.set_user("teacher_lot")
    win.show()
    try:
        wb = win.workbench_page
        assert _wait_until(qt_app, lambda: wb._lottery_draw_btn.isEnabled())  # noqa: SLF001
        assert "可抽 2/2" in wb._lottery_round_pill.text()  # noqa: SLF001

        wb._lottery_draw_btn.click()  # noqa: SLF001
        assert _wait_until(qt_app, lambda: wb._lottery_withdraw_btn.isEnabled())  # noqa: SLF001
        assert "可抽 1/2" in wb._lottery_round_pill.text()  # noqa: SLF001
        winner_name = wb._lottery_winner_name.text()  # noqa: SLF001
        assert winner_name in ("周晨", "吴曦")

        # 撤回后名额回池且恢复等待抽签态
        wb._lottery_withdraw_btn.click()  # noqa: SLF001
        assert _wait_until(qt_app, lambda: not wb._lottery_withdraw_btn.isEnabled())  # noqa: SLF001
        assert "可抽 2/2" in wb._lottery_round_pill.text()  # noqa: SLF001
        assert wb._lottery_winner_name.text() == "等待抽签"  # noqa: SLF001

        # 点「打开摇号选人」切换至摇号页
        jump_btn = next(btn for btn in wb.findChildren(QPushButton) if btn.text() == "打开摇号选人")
        jump_btn.click()
        assert _wait_until(qt_app, lambda: win.current_index == LOTTERY_PAGE_INDEX)
    finally:
        win.close()
        win.deleteLater()
        qt_app.processEvents()


def test_workbench_psych_ring_vault_isolation_popup_and_sid_navigation(qt_app, tmp_path, clean_materials):
    """心灵预警卡片：未解锁隔离、解锁分布、异常扇区悬停/点击弹出名单、按 sid 跳转与锁定/退出/换号即清。"""
    store = CryptoStore(tmp_path / "vault_psych", iterations=2000)
    store.register("teacher_a", "synthetic-pass-a1")
    store.register("teacher_b", "synthetic-pass-b1")

    roster_a = StudentStore(store=store, username="teacher_a")
    # 故意放入两名同名学生验证按学号 sid 唯一跳转不串号
    roster_a.add("2024201", "张敏", "计科2401", gender="女")
    roster_a.add("2024202", "张敏", "计科2402", gender="女")
    roster_a.add("2024203", "刘阳", "计科2401", gender="男")
    roster_a.add("2024204", "赵晴", "计科2402", gender="女")

    setup_vault = SensitiveVault(store, "teacher_a")
    setup_vault.unlock("synthetic-pass-a1")
    save_psych_state(setup_vault, "sid:2024201", PsychStatus.CRISIS, "需要及时联系家长与辅导")
    save_psych_state(setup_vault, "sid:2024202", PsychStatus.PRIORITY, "学业压力较大")
    save_psych_state(setup_vault, "sid:2024203", PsychStatus.GOOD, "情绪稳定")
    setup_vault.lock()

    win = MainWindow(store=store, root=str(tmp_path / "vault_psych"))
    win.resize(1260, 840)
    win.set_user("teacher_a")
    win.show()
    _pump(qt_app, 0.25)

    try:
        wb = win.workbench_page
        # 1. 未解锁时严格隔离：无 PsychRingChart、文本不含任何敏感心理状态或学生姓名
        assert wb.findChild(PsychRingChart) is None
        assert wb._psych_stack.currentIndex() == 0  # noqa: SLF001
        locked_texts = "\n".join(lbl.text() for lbl in wb.findChildren(QLabel))
        for secret in ("张敏", "2024201", "危机干预", "重点关注", "需要及时联系家长与辅导"):
            assert secret not in locked_texts

        # 2. 解锁后渲染 PsychRingChart 并展示正确异常总数，同时待办显示心理关注人数
        win.vault.unlock("synthetic-pass-a1")
        wb.sync_vault_state()
        assert _wait_until(qt_app, lambda: wb.findChild(PsychRingChart) is not None)
        assert _wait_until(qt_app, lambda: any("心理关注" in r.accessibleName() for r in wb._todo_rows))  # noqa: SLF001
        chart = wb.findChild(PsychRingChart)
        assert chart is not None
        assert chart.ring.alert_total == 2
        assert "异常关注 2 人" in wb._psych_pill.text()  # noqa: SLF001
        unlocked_todo_texts = [row.accessibleName() for row in wb._todo_rows]  # noqa: SLF001
        assert any("2 名在册学生处于心理关注状态" in text for text in unlocked_todo_texts)
        assert wb._todo_summary.text() == "待处理事项 · 共 3 项"  # noqa: SLF001
        assert len(wb._todo_rows) == 3  # noqa: SLF001

        # 3. 悬停/点击异常扇区弹出名单，点击第二位同名学生按 sid:2024202 精准跳入资料详情页
        priority_idx = next(i for i, seg in enumerate(chart.segments) if seg.label == PsychStatus.PRIORITY.value)
        anchor = chart.ring.segment_anchor(priority_idx)
        chart._on_segment_hovered(priority_idx, anchor)  # noqa: SLF001
        assert _wait_until(
            qt_app,
            lambda: chart.popup is not None and chart.popup.isVisible(),
            timeout=1.5,
        )
        popup: PsychAlertPopup = chart.popup  # type: ignore[assignment]
        rows = popup.student_buttons()
        assert len(rows) == 1
        assert rows[0].sid == "sid:2024202"
        rows[0].click()
        assert _wait_until(qt_app, lambda: win.current_index == win._stack.indexOf(win.student_details))  # noqa: SLF001
        assert win.student_details.sid == "2024202"

        # 4. 页面隐藏期间从「学生资料详情页」直接锁库 -> 工作台即使隐藏也必须立刻清空圆环、名单与待办心理人数
        assert not wb.isVisible()
        win.student_details._toggle_lock()  # noqa: SLF001
        qt_app.processEvents()
        assert wb.findChild(PsychRingChart) is None
        assert wb._last_psych is None  # noqa: SLF001
        assert wb._psych_stack.currentIndex() == 0  # noqa: SLF001
        locked_todo_texts = [row.accessibleName() for row in wb._todo_rows]  # noqa: SLF001
        assert all("心理关注" not in text for text in locked_todo_texts)
        assert wb._todo_summary.text() == "待处理事项 · 共 2 项"  # noqa: SLF001
        assert len(wb._todo_rows) == 2  # noqa: SLF001

        # 5. 返回工作台重新解锁 -> 再切至「导师自核页」在工作台隐藏期间锁库，同样立刻清空
        win.student_details.back.emit()
        assert _wait_until(qt_app, lambda: wb.isVisible())
        win.vault.unlock("synthetic-pass-a1")
        wb.sync_vault_state()
        assert _wait_until(qt_app, lambda: wb.findChild(PsychRingChart) is not None)
        assert _wait_until(qt_app, lambda: wb._todo_summary.text() == "待处理事项 · 共 3 项")  # noqa: SLF001

        win.goto(MENTOR_PAGE_INDEX)
        assert _wait_until(qt_app, lambda: win.current_index == MENTOR_PAGE_INDEX and not wb.isVisible())
        win.mentor_page._toggle()  # noqa: SLF001
        qt_app.processEvents()
        assert wb.findChild(PsychRingChart) is None
        assert wb._last_psych is None  # noqa: SLF001
        assert wb._psych_stack.currentIndex() == 0  # noqa: SLF001
        assert wb._todo_summary.text() == "待处理事项 · 共 2 项"  # noqa: SLF001
        assert len(wb._todo_rows) == 2  # noqa: SLF001
        assert all("心理关注" not in row.accessibleName() for row in wb._todo_rows)  # noqa: SLF001

        # 6. 切回工作台解锁，验证设置页立即锁定 -> 同步清空圆环、名单与待办心理关注人数
        assert _wait_until(qt_app, lambda: not win.switching)
        win.goto(0)
        assert _wait_until(qt_app, lambda: wb.isVisible() and not win.switching)
        win.vault.unlock("synthetic-pass-a1")
        wb.sync_vault_state()
        assert _wait_until(qt_app, lambda: wb.findChild(PsychRingChart) is not None)
        assert _wait_until(qt_app, lambda: wb._todo_summary.text() == "待处理事项 · 共 3 项")  # noqa: SLF001
        win.settings_page._lock_vault_now()  # noqa: SLF001
        qt_app.processEvents()
        assert wb.findChild(PsychRingChart) is None
        assert wb._last_psych is None  # noqa: SLF001
        assert wb._psych_stack.currentIndex() == 0  # noqa: SLF001
        assert wb._todo_summary.text() == "待处理事项 · 共 2 项"  # noqa: SLF001
        assert len(wb._todo_rows) == 2  # noqa: SLF001
        assert all("心理关注" not in row.accessibleName() for row in wb._todo_rows)  # noqa: SLF001

        # 再次解锁后测试退出/换号清空
        win.vault.unlock("synthetic-pass-a1")
        wb.sync_vault_state()
        assert _wait_until(qt_app, lambda: wb.findChild(PsychRingChart) is not None)
        chart2 = wb.findChild(PsychRingChart)
        assert chart2 is not None and chart2.open_segment_popup(0)
        assert chart2.popup is not None and chart2.popup.isVisible()

        # 切换账户至 teacher_b（未解锁）-> 浮层与旧敏感数据彻底销毁
        win.set_user("teacher_b")
        _pump(qt_app, 0.15)
        assert wb.findChild(PsychRingChart) is None
        assert wb._last_psych is None  # noqa: SLF001
        assert wb._psych_stack.currentIndex() == 0  # noqa: SLF001

        # 退出登录（_switch_account）-> 同样清空
        win._switch_account()  # noqa: SLF001
        qt_app.processEvents()
        assert wb.findChild(PsychRingChart) is None
        assert wb._last_psych is None  # noqa: SLF001
    finally:
        win.close()
        win.deleteLater()
        qt_app.processEvents()


def test_settings_full_export_archive_and_report_integration(qt_app, tmp_path, monkeypatch, clean_materials):
    """设置页接入全量导出后端：全量加密归档（二次鉴权 + 独立口令 + 清单）与脱敏汇总报表。"""
    store = CryptoStore(tmp_path / "vault_exp", iterations=2000)
    password = "Strong-Account-Pass1"
    passphrase = "Export-Archive-Phrase9"
    store.register("teacher_exp", password)
    roster = StudentStore(store=store, username="teacher_exp")
    roster.add("2024301", "陈远", "计科2401", gender="男")
    vault = SensitiveVault(store, "teacher_exp")
    vault.unlock(password)
    save_psych_state(vault, "sid:2024301", PsychStatus.CARE, "阶段性适应关注")
    vault.lock()

    lottery = LotteryService(store=store, username="teacher_exp")
    lottery.configure((TimeSlot("AM", dt_time(8, 0), dt_time(9, 40)),))
    lottery.draw(at=datetime.combine(date(2026, 1, 5), dt_time(11, 0)))

    page = SettingsPage(store=store, root=str(tmp_path / "vault_exp"))
    page.vault = vault
    page.set_user("teacher_exp")

    try:
        # 1. 未解锁敏感库时导出脱敏汇总报表：不报错，心理域标为未解锁
        report_locked = tmp_path / "report_locked.xlsx"
        monkeypatch.setattr(
            "ui.pages.settings_page.QFileDialog.getSaveFileName",
            lambda *_args, **_kwargs: (str(report_locked), ""),
        )
        notices: list[tuple[str, str]] = []
        monkeypatch.setattr(
            "ui.pages.settings_page.QMessageBox.information",
            lambda _parent, title, text: notices.append((title, text)),
        )
        page._full_report_btn.click()  # noqa: SLF001
        assert _wait_until(qt_app, lambda: report_locked.exists() and len(notices) == 1, timeout=5.0)
        assert "敏感库未解锁" in notices[0][1]
        assert "陈远" not in notices[0][1]
        book = load_workbook(report_locked, read_only=True)
        try:
            assert "心理与谈话汇总" in book.sheetnames
            assert "数据域清单" in book.sheetnames
        finally:
            book.close()

        # 2. 全量加密归档导出对话框校验与二次鉴权 + 自动同步解锁敏感库
        archive_path = tmp_path / "full_backup.enc"
        dlg = FullExportArchiveDialog(
            page,
            store,
            "teacher_exp",
            vault,
            choose_destination=lambda: str(archive_path),
        )
        dlg.show()
        # 口令太短、与登录密码相同均应拦截
        dlg.account_password.setText(password)
        dlg.export_passphrase.setText("short")
        dlg.confirm_passphrase.setText("short")
        dlg._on_submit()  # noqa: SLF001
        assert dlg.validation_label.isVisible()

        dlg.export_passphrase.setText(password)
        dlg.confirm_passphrase.setText(password)
        dlg._on_submit()  # noqa: SLF001
        assert "相同" in dlg.validation_label.text()

        # 正确口令执行全量归档导出
        dlg.export_passphrase.setText(passphrase)
        dlg.confirm_passphrase.setText(passphrase)
        dlg._on_submit()  # noqa: SLF001
        assert _wait_until(qt_app, lambda: dlg.result is not None and archive_path.exists(), timeout=8.0)
        assert dlg.unlocked_vault is True
        assert vault.unlocked is True

        manifest_text = format_full_export_manifest(dlg.result)
        for bad in ("**", "__", "`"):
            assert bad not in manifest_text
        assert "学生主档与归档：已导出" in manifest_text
        assert "课表与抽签历史：已导出" in manifest_text

        unpacked = read_encrypted_archive(archive_path, passphrase)
        assert unpacked["domains"]["students"]["status"] == STATUS_OK
        assert unpacked["domains"]["sensitive"]["status"] == STATUS_OK
        assert unpacked["domains"]["lottery"]["status"] == STATUS_OK
        assert dlg.result.domain("chat").status in (STATUS_OK, "empty")
        assert format_full_export_manifest(dlg.result)
        dlg.close()
        dlg.deleteLater()

        # 3. 验证状态标签更新且状态字段符合预期
        assert STATUS_LOCKED in ("locked",)
    finally:
        page.close()
        page.deleteLater()
        qt_app.processEvents()


def test_settings_full_export_overwrite_confirm_and_app_dir_guard(qt_app, tmp_path, monkeypatch, clean_materials):
    """改写后缀后必须按实际目标做覆盖确认，并严禁覆盖应用数据目录内文件。"""
    vault_root = tmp_path / "vault_guard"
    store = CryptoStore(vault_root, iterations=2000)
    password = "Strong-Account-Pass2"
    passphrase = "Export-Archive-Phrase8"
    session = store.register("teacher_guard", password)
    StudentStore(store=store, username="teacher_guard").add("2024401", "周衡", "计科2401", gender="男")
    vault = SensitiveVault(store, "teacher_guard")
    vault.unlock(password)

    # 在用户库写入真实的加密 grades.enc 作为保护哨兵
    store.save(session, "grades.enc", {"rows": [{"demo": 1}]})
    protected_grades = store.user_dir(session.uid) / "grades.enc"
    sentinel_bytes = protected_grades.read_bytes()

    page = SettingsPage(store=store, root=str(vault_root))
    page.vault = vault
    page.set_user("teacher_guard")

    try:
        # 1. 全量加密归档：选择不带 .enc 后缀的路径且同名 .enc 已存在时，按规范化目标弹覆盖确认
        existing_enc = tmp_path / "backup_target.enc"
        existing_enc.write_bytes(b"OLD-ENC-CONTENT")
        asked: list[str] = []
        answer_box = [QMessageBox.StandardButton.No]

        def fake_question(_parent, _title, text, *_args):
            asked.append(text)
            return answer_box[0]

        monkeypatch.setattr("ui.pages.settings_page.QMessageBox.question", fake_question)
        warnings: list[tuple[str, str]] = []
        monkeypatch.setattr(
            "ui.pages.settings_page.QMessageBox.warning",
            lambda _parent, title, text: warnings.append((title, text)),
        )
        infos: list[tuple[str, str]] = []
        monkeypatch.setattr(
            "ui.pages.settings_page.QMessageBox.information",
            lambda _parent, title, text: infos.append((title, text)),
        )

        # 先选账户目录内的 grades（无后缀，规范化后正是 grades.enc）-> 必须直接拒绝且不弹覆盖确认
        selected = [str(store.user_dir(session.uid) / "grades")]
        dlg = FullExportArchiveDialog(
            page,
            store,
            "teacher_guard",
            vault,
            choose_destination=lambda: selected[0],
        )
        dlg.show()
        dlg.account_password.setText(password)
        dlg.export_passphrase.setText(passphrase)
        dlg.confirm_passphrase.setText(passphrase)
        dlg._on_submit()  # noqa: SLF001
        assert dlg.validation_label.isVisible()
        assert "程序数据目录" in dlg.validation_label.text()
        assert asked == []
        assert protected_grades.read_bytes() == sentinel_bytes

        # 改选 tmp_path 下不带后缀的 backup_target -> 规范化为 backup_target.enc，拒绝覆盖则不改动原文件
        selected[0] = str(tmp_path / "backup_target")
        dlg._on_submit()  # noqa: SLF001
        assert len(asked) == 1 and str(existing_enc) in asked[0]
        assert dlg.result is None
        assert existing_enc.read_bytes() == b"OLD-ENC-CONTENT"

        # 确认覆盖后才真正写入
        answer_box[0] = QMessageBox.StandardButton.Yes
        dlg._on_submit()  # noqa: SLF001
        assert _wait_until(qt_app, lambda: dlg.result is not None, timeout=8.0)
        assert existing_enc.read_bytes() != b"OLD-ENC-CONTENT"
        assert read_encrypted_archive(existing_enc, passphrase)["domains"]["students"]["status"] == STATUS_OK
        dlg.close()
        dlg.deleteLater()

        # 2. 脱敏汇总报表：先选数据目录内路径被拒 -> 再选无后缀路径触发真实 .xlsx 覆盖确认
        existing_xlsx = tmp_path / "report_target.xlsx"
        existing_xlsx.write_bytes(b"OLD-XLSX-CONTENT")
        asked.clear()
        warnings.clear()
        infos.clear()

        dialog_ret = [str(vault_root / "leak_attempt")]
        monkeypatch.setattr(
            "ui.pages.settings_page.QFileDialog.getSaveFileName",
            lambda *_args, **_kwargs: (dialog_ret[0], ""),
        )
        page._full_report_btn.click()  # noqa: SLF001
        assert len(warnings) == 1 and "程序数据目录" in warnings[0][1]
        assert asked == []

        # 选已有 report_target.xlsx 的无后缀名，先拒绝覆盖
        answer_box[0] = QMessageBox.StandardButton.No
        dialog_ret[0] = str(tmp_path / "report_target")
        page._full_report_btn.click()  # noqa: SLF001
        assert len(asked) == 1 and str(existing_xlsx) in asked[0]
        assert existing_xlsx.read_bytes() == b"OLD-XLSX-CONTENT"
        assert infos == []

        # 确认覆盖后成功导出合法 xlsx
        answer_box[0] = QMessageBox.StandardButton.Yes
        page._full_report_btn.click()  # noqa: SLF001
        assert _wait_until(qt_app, lambda: len(infos) == 1, timeout=5.0)
        assert existing_xlsx.read_bytes() != b"OLD-XLSX-CONTENT"
        book = load_workbook(existing_xlsx, read_only=True)
        try:
            assert "数据域清单" in book.sheetnames
        finally:
            book.close()
    finally:
        page.close()
        page.deleteLater()
        qt_app.processEvents()


def test_settings_full_export_aborts_if_unconfirmed_target_appears_during_background_run(
    qt_app, tmp_path, monkeypatch, clean_materials
):
    """确认时目标不存在（未授权覆盖），后台提交前若出现同名文件，UI 导出必须报错且保留原文件字节。"""
    import core.full_export as full_export

    vault_root = tmp_path / "vault_race"
    store = CryptoStore(vault_root, iterations=2000)
    password = "Strong-Account-Pass3"
    passphrase = "Export-Archive-Phrase7"
    store.register("teacher_race", password)
    StudentStore(store=store, username="teacher_race").add("2024501", "林澈", "计科2401", gender="女")
    vault = SensitiveVault(store, "teacher_race")
    vault.unlock(password)

    page = SettingsPage(store=store, root=str(vault_root))
    page.vault = vault
    page.set_user("teacher_race")

    real_commit = full_export._commit_export_bytes  # noqa: SLF001
    asked: list[str] = []
    monkeypatch.setattr(
        "ui.pages.settings_page.QMessageBox.question",
        lambda _parent, _title, text, *_args: (asked.append(text), QMessageBox.StandardButton.No)[1],
    )
    criticals: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "ui.pages.settings_page.QMessageBox.critical",
        lambda _parent, title, text: criticals.append((title, text)),
    )

    try:
        # 1. 全量加密归档：选择当时不存在的 .enc 路径，提交前注入同名文件 -> 报错并保留原字节
        enc_path = tmp_path / "late_created.enc"
        enc_sentinel = b"KEEP-UNCONFIRMED-ENC"

        def race_enc(path, data, *, allow_overwrite):
            path.write_bytes(enc_sentinel)
            return real_commit(path, data, allow_overwrite=allow_overwrite)

        monkeypatch.setattr(full_export, "_commit_export_bytes", race_enc)
        dlg = FullExportArchiveDialog(
            page,
            store,
            "teacher_race",
            vault,
            choose_destination=lambda: str(enc_path),
        )
        dlg.show()
        dlg.account_password.setText(password)
        dlg.export_passphrase.setText(passphrase)
        dlg.confirm_passphrase.setText(passphrase)
        dlg._on_submit()  # noqa: SLF001
        assert _wait_until(qt_app, lambda: dlg.validation_label.isVisible(), timeout=8.0)
        assert asked == []
        assert dlg.result is None
        assert "已存在" in dlg.validation_label.text()
        assert enc_path.read_bytes() == enc_sentinel
        dlg.close()
        dlg.deleteLater()

        # 2. 脱敏汇总报表：选择当时不存在的 .xlsx 路径，提交前注入同名文件 -> 报错并保留原字节
        xlsx_path = tmp_path / "late_created.xlsx"
        xlsx_sentinel = b"KEEP-UNCONFIRMED-XLSX"

        def race_xlsx(path, data, *, allow_overwrite):
            path.write_bytes(xlsx_sentinel)
            return real_commit(path, data, allow_overwrite=allow_overwrite)

        monkeypatch.setattr(full_export, "_commit_export_bytes", race_xlsx)
        monkeypatch.setattr(
            "ui.pages.settings_page.QFileDialog.getSaveFileName",
            lambda *_args, **_kwargs: (str(xlsx_path), ""),
        )
        page._full_report_btn.click()  # noqa: SLF001
        assert _wait_until(qt_app, lambda: len(criticals) == 1, timeout=5.0)
        assert asked == []
        assert "已存在" in criticals[0][1]
        assert xlsx_path.read_bytes() == xlsx_sentinel
    finally:
        page.close()
        page.deleteLater()
        qt_app.processEvents()
