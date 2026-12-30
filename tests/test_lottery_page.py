"""v2.1.0 摇号选人页与课表管理联调测试。"""

from __future__ import annotations

import ast
import base64
import csv
import os
import re
import shutil
import time
import uuid
from datetime import date, datetime, time as dtime
from pathlib import Path

import pytest
from PySide6.QtCore import QDate, QPoint, Qt, QTime
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsOpacityEffect,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QWidget,
)

from core.crypto_store import CryptoError, CryptoStore, save_encrypted
from core.database import StudentStore
from core.lottery import LotteryService, StudentException, TimeSlot, TimetableEntry
from core.user_store import user_file
from core.workbench_journal import JOURNAL
from ui.main_window import LOTTERY_PAGE_INDEX, NAV_ITEMS, WORKBENCH_PAGE_INDEX, MainWindow
from ui.materials import (
    STATE_ENV,
    is_breathing_clock_suspended,
    reset_materials_runtime_for_tests,
    set_appearance_prefs,
)
from ui.pages.lottery_page import (
    CAND_ACTION_COL,
    CAND_STATUS_COL,
    CANDIDATE_COLUMNS,
    DEFAULT_COMMON_SLOTS,
    DIS_ACTION_COL,
    DISABLED_COLUMNS,
    DRAW_ANIM_DECEL_END_MS,
    DRAW_ANIM_DURATION_MS,
    DRAW_ANIM_FAST_END_MS,
    DRAW_ANIM_INTRO_END_MS,
    DRAW_ANIM_PEAK_END_MS,
    DRAW_ANIM_PULSE_START_MS,
    DRAW_CANVAS_MIN_HEIGHT,
    EVENT_ACTION_COL,
    EVENT_STATUS_COL,
    EVENT_TIME_COL,
    EXC_ACTION_COL,
    EXCEPTION_COLUMNS,
    ROUND_EVENT_COLUMNS,
    SLOT_ACTION_COL,
    SLOT_COLUMNS,
    TIMETABLE_COLUMNS,
    TT_ACTION_COL,
    LotteryPage,
    TimetableImportDialog,
    _RollCandidateItem,
    _StudentExceptionDialog,
    _build_roll_reel,
    _compute_roll_frame_state,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
_MARKDOWN_PATTERNS = ("**", "__", "`")
_EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")

USER = "lottery_ui_teacher"
PASSWORD = "Synthetic-lottery-ui-202!"
MONDAY = date(2026, 1, 5)
MONDAY_0915 = datetime.combine(MONDAY, dtime(9, 15))


@pytest.fixture(scope="module")
def qt_app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture()
def vault_dir() -> Path:
    base = REPO_ROOT / ".tl_tmp" / "lottery_page_tests"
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


@pytest.fixture()
def msg_spy(monkeypatch):
    calls: list[tuple[str, str, str]] = []

    def _warn(_p, title, text, *args, **kwargs):
        calls.append(("warning", str(title), str(text)))
        return QMessageBox.StandardButton.Ok

    def _info(_p, title, text, *args, **kwargs):
        calls.append(("info", str(title), str(text)))
        return QMessageBox.StandardButton.Ok

    def _quest(_p, title, text, *args, **kwargs):
        calls.append(("question", str(title), str(text)))
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "warning", _warn)
    monkeypatch.setattr(QMessageBox, "information", _info)
    monkeypatch.setattr(QMessageBox, "question", _quest)
    return calls


def _pump(app: QApplication, seconds: float = 0.05) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)


def _wait_draw_finish(app: QApplication, page: LotteryPage, timeout_s: float = 3.5) -> None:
    deadline = time.monotonic() + timeout_s
    while page.is_draw_animating() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.015)
    app.processEvents()


def _has_ancestor_with_reveal(widget: QWidget) -> bool:
    cur = widget.parentWidget()
    while cur is not None:
        if hasattr(cur, "_tl_reveal_filter"):
            return True
        cur = cur.parentWidget()
    return False


def _seed_account(vault_dir: Path) -> tuple[CryptoStore, StudentStore, LotteryService]:
    store = CryptoStore(vault_dir, iterations=2000)
    store.register(USER, PASSWORD)
    roster = StudentStore(store=store, username=USER)
    roster.add("2026001", "张同名", "软件2601")
    roster.add("2026002", "张同名", "软件2601")
    roster.add("2026003", "李四", "软件2602")
    return store, roster, LotteryService(store=store, username=USER)


def test_nav_items_and_main_window_switch_to_lottery_page(qt_app, vault_dir: Path) -> None:
    keys = [k for k, _ in NAV_ITEMS]
    assert "lottery" in keys
    assert LOTTERY_PAGE_INDEX == keys.index("lottery")
    label_text = dict(NAV_ITEMS)["lottery"]
    assert label_text == "◎  摇号选人"
    assert not _EMOJI_RE.search(label_text)

    store, _roster, _svc = _seed_account(vault_dir)
    win = MainWindow(store=store, root=str(vault_dir))
    win.resize(1280, 820)
    win.set_user(USER)
    win.show()
    _pump(qt_app, 0.08)

    try:
        assert win.nav_count == len(NAV_ITEMS)
        assert win._stack.widget(LOTTERY_PAGE_INDEX) is win.lottery_page  # noqa: SLF001

        QTest.mouseClick(win._nav_buttons[LOTTERY_PAGE_INDEX], Qt.MouseButton.LeftButton)  # noqa: SLF001
        deadline = time.monotonic() + 1.8
        while win.switching and time.monotonic() < deadline:
            qt_app.processEvents()
            time.sleep(0.01)
        qt_app.processEvents()
        assert win._stack.currentWidget() is win.lottery_page  # noqa: SLF001
        assert win._top_page_label.text() == "摇号选人"  # noqa: SLF001
        assert win._nav_buttons[LOTTERY_PAGE_INDEX].isChecked()  # noqa: SLF001
    finally:
        win.close()
        win.deleteLater()
        qt_app.processEvents()


def test_lottery_tables_pixel_geometry_no_clipping_with_qss(qt_app, vault_dir: Path) -> None:
    """在真实加载 styles.qss 与 1280x820 主窗尺寸下，断言抽签时间列不被压窄且所有 RowAction 零裁剪。"""
    qss_path = REPO_ROOT / "ui" / "styles.qss"
    prev_qss = qt_app.styleSheet()
    qt_app.setStyleSheet(qss_path.read_text(encoding="utf-8"))

    store, _roster, svc = _seed_account(vault_dir)
    svc.configure((TimeSlot("第1-2节", dtime(8, 0), dtime(9, 40)),), first_monday=MONDAY, lead_minutes=15)
    svc.set_timetable("class", "软件2601", (TimetableEntry(1, "第1-2节", "高等数学"),))
    svc.set_exceptions("2026001", (StudentException(MONDAY, "第1-2节", True),))
    svc.set_disabled("2026003", True)
    svc.draw(at=datetime.combine(MONDAY, dtime(8, 30, 0)))

    win = MainWindow(store=store, root=str(vault_dir))
    win.resize(1280, 820)
    win.set_user(USER)
    page = win.lottery_page
    page._clock_override = lambda: datetime.combine(MONDAY, dtime(8, 30, 0))  # noqa: SLF001
    page.reload()
    win.show()
    win._switcher.switch(LOTTERY_PAGE_INDEX, animate=False)  # noqa: SLF001
    _pump(qt_app, 0.08)

    try:
        # 1. 抽签记录表「抽签时间」列不得作为 Stretch 列被压窄，实测宽度需容纳完整时间戳与表头
        ev_tbl = page._events_table  # noqa: SLF001
        assert ev_tbl.rowCount() >= 1
        assert ev_tbl.horizontalHeader().sectionResizeMode(EVENT_TIME_COL) == QHeaderView.ResizeMode.ResizeToContents
        time_text = ev_tbl.item(0, EVENT_TIME_COL).text()
        need_w = max(
            ev_tbl.fontMetrics().horizontalAdvance(time_text),
            ev_tbl.horizontalHeader().fontMetrics().horizontalAdvance(ROUND_EVENT_COLUMNS[EVENT_TIME_COL]),
        ) + 12
        assert ev_tbl.columnWidth(EVENT_TIME_COL) >= need_w, (
            f"EVENT_TIME_COL 被压窄：actual={ev_tbl.columnWidth(EVENT_TIME_COL)} < need={need_w}"
        )

        # 2. 切换全部 3 个子页，检查全部 6 张表首行操作列 RowAction 按钮可见高度零裁剪
        subpage_tables = (
            (
                ("events", page._events_table, EVENT_ACTION_COL),  # noqa: SLF001
                ("candidates", page._candidates_table, CAND_ACTION_COL),  # noqa: SLF001
            ),
            (
                ("slots", page._slots_table, SLOT_ACTION_COL),  # noqa: SLF001
                ("timetable", page._timetable_table, TT_ACTION_COL),  # noqa: SLF001
            ),
            (
                ("exceptions", page._exceptions_table, EXC_ACTION_COL),  # noqa: SLF001
                ("disabled", page._disabled_table, DIS_ACTION_COL),  # noqa: SLF001
            ),
        )
        for sub_idx, tables in enumerate(subpage_tables):
            page._switch_subpage(sub_idx)  # noqa: SLF001
            _pump(qt_app, 0.04)
            sa = page._sub_stack.currentWidget()  # noqa: SLF001
            if sub_idx == 1:
                if isinstance(sa, QScrollArea):
                    sa.ensureWidgetVisible(page._first_monday_edit, 0, 20)  # noqa: SLF001
                    qt_app.processEvents()
                assert page._first_monday_edit.width() >= 150  # noqa: SLF001
                assert page._first_monday_edit.height() >= 32  # noqa: SLF001
            for tbl_name, tbl, action_col in tables:
                assert tbl.rowCount() >= 1, f"{tbl_name} 测试数据应至少有 1 行"
                if isinstance(sa, QScrollArea):
                    sa.ensureWidgetVisible(tbl, 0, 20)
                    qt_app.processEvents()
                holder = tbl.cellWidget(0, action_col)
                assert holder is not None, f"{tbl_name} 缺少操作列容器"
                btn = holder.findChild(QPushButton, "RowAction")
                assert btn is not None, f"{tbl_name} 缺少 RowAction 按钮"
                vis_h = btn.visibleRegion().boundingRect().height()
                assert btn.height() >= 26
                assert holder.height() >= btn.height() + 4
                assert vis_h == btn.height(), (
                    f"{tbl_name} RowAction 纵向被裁剪：vis_h={vis_h}, btn_h={btn.height()}, "
                    f"holder={holder.geometry().getRect()}, row_h={tbl.rowHeight(0)}"
                )

        # 3. 例外弹窗日期控件同样须满足最小宽高，避免末尾数字被日历下拉按钮裁切
        exc_dlg = _StudentExceptionDialog((TimeSlot("第1-2节", dtime(8, 0), dtime(9, 40)),), page)
        exc_dlg.show()
        qt_app.processEvents()
        try:
            assert exc_dlg._day.width() >= 150  # noqa: SLF001
            assert exc_dlg._day.height() >= 32  # noqa: SLF001
        finally:
            exc_dlg.close()
            exc_dlg.deleteLater()
            qt_app.processEvents()
    finally:
        win.close()
        win.deleteLater()
        qt_app.setStyleSheet(prev_qss)
        qt_app.processEvents()



def test_lottery_page_redlines_table_geometry_and_sid_identity(qt_app, vault_dir: Path) -> None:
    store, _roster, svc = _seed_account(vault_dir)
    svc.configure((TimeSlot("AM", dtime(9, 0), dtime(10, 0)),), first_monday=MONDAY, lead_minutes=15)

    page = LotteryPage(store=store)
    page.resize(1120, 760)
    page.set_user(USER)
    page.show()
    _pump(qt_app, 0.08)

    try:
        # 1. 无 QGraphicsOpacityEffect，无嵌套 reveal，所有 QLabel 无 Markdown/emoji/激活
        for w in [page, *page.findChildren(QWidget)]:
            assert not isinstance(w.graphicsEffect(), QGraphicsOpacityEffect)
            if hasattr(w, "_tl_reveal_filter"):
                assert not _has_ancestor_with_reveal(w)

        for lbl in page.findChildren(QLabel):
            txt = lbl.text()
            assert lbl.textFormat() == Qt.TextFormat.PlainText
            assert not _EMOJI_RE.search(txt), f"发现 emoji：{txt}"
            for mk in _MARKDOWN_PATTERNS:
                assert mk not in txt, f"发现 Markdown 记号：{txt}"
            assert "激活" not in txt

        # 2. 同名学生下拉框全部以 sid: 区分，不拿姓名当键
        personal_idx = page._tt_kind_combo.findData("personal")  # noqa: SLF001
        page._tt_kind_combo.setCurrentIndex(personal_idx)  # noqa: SLF001
        qt_app.processEvents()
        target_sids = [
            page._tt_target_combo.itemData(i)  # noqa: SLF001
            for i in range(page._tt_target_combo.count())  # noqa: SLF001
        ]
        assert target_sids == ["sid:2026001", "sid:2026002", "sid:2026003"]

        # 3. 表格操作列固定宽且行高充足（防 4c 裁切）
        for tbl, cols, action_col in (
            (page._events_table, ROUND_EVENT_COLUMNS, EVENT_ACTION_COL),  # noqa: SLF001
            (page._candidates_table, CANDIDATE_COLUMNS, CAND_ACTION_COL),  # noqa: SLF001
            (page._slots_table, SLOT_COLUMNS, SLOT_ACTION_COL),  # noqa: SLF001
            (page._timetable_table, TIMETABLE_COLUMNS, TT_ACTION_COL),  # noqa: SLF001
            (page._exceptions_table, EXCEPTION_COLUMNS, EXC_ACTION_COL),  # noqa: SLF001
            (page._disabled_table, DISABLED_COLUMNS, DIS_ACTION_COL),  # noqa: SLF001
        ):
            assert tbl.columnCount() == len(cols)
            assert not tbl.isSortingEnabled()
            assert tbl.horizontalHeader().sectionResizeMode(action_col) == QHeaderView.ResizeMode.Fixed
            assert tbl.columnWidth(action_col) >= 88
            assert tbl.verticalHeader().defaultSectionSize() >= 38
    finally:
        page.close()
        page.deleteLater()
        qt_app.processEvents()


def test_draw_withdraw_next_round_force_and_disabled_pool(qt_app, vault_dir: Path, msg_spy) -> None:
    store, _roster, svc = _seed_account(vault_dir)
    svc.configure((TimeSlot("AM", dtime(9, 0), dtime(10, 0)),), first_monday=None, lead_minutes=15)
    # 带周次限制且未设首周周一 → 触发保守提示横幅；软件2601 全体周一 AM 有课，002 个人明确无课
    svc.set_timetable("class", "软件2601", (TimetableEntry(1, "AM", "高等数学", weeks=(2,)),))
    svc.set_timetable("personal", "2026002", (TimetableEntry(1, "AM", no_class=True),))

    page = LotteryPage(store=store)
    page._clock_override = lambda: MONDAY_0915  # noqa: SLF001
    page.resize(1120, 760)
    page.set_user(USER)
    page.show()
    _pump(qt_app, 0.06)

    try:
        # 提示未设首周周一
        assert page._first_monday_banner.isVisible()  # noqa: SLF001
        # 候选表：001 上课中，002 明确无课可抽，003 可抽
        status_by_sid = {}
        for r in range(page._candidates_table.rowCount()):  # noqa: SLF001
            sid = page._candidates_table.item(r, 0).text()  # noqa: SLF001
            status = page._candidates_table.item(r, CAND_STATUS_COL).text()  # noqa: SLF001
            status_by_sid[sid] = status
        assert status_by_sid == {
            "2026001": "正在上课",
            "2026002": "可抽取",
            "2026003": "可抽取",
        }

        # 筛选软件2601，只能抽中 2026002（先播过渡动画，期间不得剧透且锁定交互）
        idx_2601 = page._draw_class_combo.findData("软件2601")  # noqa: SLF001
        page._draw_class_combo.setCurrentIndex(idx_2601)  # noqa: SLF001
        qt_app.processEvents()
        QTest.mouseClick(page._draw_btn, Qt.MouseButton.LeftButton)  # noqa: SLF001
        qt_app.processEvents()

        assert page.is_draw_animating()
        assert page._result_stack.currentWidget() is page._roll_canvas  # noqa: SLF001
        assert page._winner_name_label.text() == "正在抽取"  # noqa: SLF001
        assert page._events_table.rowCount() == 0  # noqa: SLF001
        assert not page._draw_btn.isEnabled()  # noqa: SLF001
        assert not page._draw_class_combo.isEnabled()  # noqa: SLF001
        assert not page._force_check.isEnabled()  # noqa: SLF001
        assert not hasattr(page, "_skip_anim_btn")
        assert page._roll_canvas.findChildren(QPushButton) == []  # noqa: SLF001
        assert not any("跳过" in b.text() for b in page.findChildren(QPushButton))

        _wait_draw_finish(qt_app, page)

        assert not page.is_draw_animating()
        assert "2026002" in page._winner_name_label.text()  # noqa: SLF001
        assert page._events_table.rowCount() == 1  # noqa: SLF001
        assert page._events_table.item(0, EVENT_STATUS_COL).text() == "有效"  # noqa: SLF001
        assert not page._draw_btn.isEnabled()  # 001 上课，002 已中签 -> 本班无可抽学生  # noqa: SLF001

        # 勾选强制抽取后，001 可被抽中（按 Esc 不跳过，等待自然落位）
        page._force_check.setChecked(True)  # noqa: SLF001
        qt_app.processEvents()
        assert page._draw_btn.isEnabled()  # noqa: SLF001
        QTest.mouseClick(page._draw_btn, Qt.MouseButton.LeftButton)  # noqa: SLF001
        qt_app.processEvents()
        assert page.is_draw_animating()
        QTest.keyClick(page._roll_canvas, Qt.Key.Key_Escape)  # noqa: SLF001
        qt_app.processEvents()
        assert page.is_draw_animating()
        _wait_draw_finish(qt_app, page)
        assert not page.is_draw_animating()
        assert "2026001" in page._winner_name_label.text()  # noqa: SLF001
        assert page._events_table.rowCount() == 2  # noqa: SLF001

        # 撤回最近一次（001）
        QTest.mouseClick(page._withdraw_last_btn, Qt.MouseButton.LeftButton)  # noqa: SLF001
        qt_app.processEvents()
        assert "已撤回" in page._events_table.item(0, EVENT_STATUS_COL).text()  # noqa: SLF001

        # 把 001 加入停用池，哪怕勾选强制抽取也不可抽（通过候选表行内「停用」按钮真实点击）
        row_001 = next(
            r for r in range(page._candidates_table.rowCount())  # noqa: SLF001
            if page._candidates_table.item(r, 0).text() == "2026001"  # noqa: SLF001
        )
        dis_holder = page._candidates_table.cellWidget(row_001, CAND_ACTION_COL)  # noqa: SLF001
        assert dis_holder is not None
        QTest.mouseClick(dis_holder.findChild(QPushButton, "RowAction"), Qt.MouseButton.LeftButton)
        qt_app.processEvents()
        assert page._disabled_table.rowCount() == 1  # noqa: SLF001
        assert not page._draw_btn.isEnabled()  # noqa: SLF001

        # 开启第 2 轮，第 1 轮归档，停用池仍保留 001
        QTest.mouseClick(page._next_round_btn, Qt.MouseButton.LeftButton)  # noqa: SLF001
        qt_app.processEvents()
        assert page._round_pill.text() == "第 2 轮"  # noqa: SLF001
        assert svc.snapshot().disabled_ids == frozenset({"sid:2026001"})
        assert len(svc.snapshot().history) == 1

        # 通过停用池表行内「恢复」按钮恢复 001
        res_holder = page._disabled_table.cellWidget(0, DIS_ACTION_COL)  # noqa: SLF001
        assert res_holder is not None
        QTest.mouseClick(res_holder.findChild(QPushButton, "RowAction"), Qt.MouseButton.LeftButton)
        qt_app.processEvents()
        assert page._disabled_table.rowCount() == 0  # noqa: SLF001
        assert page._draw_btn.isEnabled()  # noqa: SLF001

        # 第 2 轮再抽一次，自然落位后通过抽签记录表行内「撤回」按钮真实点击撤回
        QTest.mouseClick(page._draw_btn, Qt.MouseButton.LeftButton)  # noqa: SLF001
        qt_app.processEvents()
        assert page.is_draw_animating()
        _wait_draw_finish(qt_app, page)
        assert not page.is_draw_animating()
        ev_holder = page._events_table.cellWidget(0, EVENT_ACTION_COL)  # noqa: SLF001
        assert ev_holder is not None
        QTest.mouseClick(ev_holder.findChild(QPushButton, "RowAction"), Qt.MouseButton.LeftButton)
        qt_app.processEvents()
        assert "已撤回" in page._events_table.item(0, EVENT_STATUS_COL).text()  # noqa: SLF001
    finally:
        page.close()
        page.deleteLater()
        qt_app.processEvents()


def test_slot_config_validation_and_timetable_import_preview_dialog(
    qt_app, vault_dir: Path, tmp_path: Path, msg_spy
) -> None:
    store, _roster, svc = _seed_account(vault_dir)
    page = LotteryPage(store=store)
    page.resize(1120, 760)
    page.set_user(USER)
    page.show()
    _pump(qt_app, 0.06)

    try:
        # 1. 填入常见大课时段并保存
        QTest.mouseClick(page._preset_slots_btn, Qt.MouseButton.LeftButton)  # noqa: SLF001
        qt_app.processEvents()
        assert len(svc.snapshot().slots) == len(DEFAULT_COMMON_SLOTS)

        # 2. 添加新时段
        page._new_slot_key.setText("晚自习")  # noqa: SLF001
        page._new_slot_start.setTime(QTime(21, 0))  # noqa: SLF001
        page._new_slot_end.setTime(QTime(22, 0))  # noqa: SLF001
        QTest.mouseClick(page._add_slot_btn, Qt.MouseButton.LeftButton)  # noqa: SLF001
        qt_app.processEvents()
        assert any(s.key == "晚自习" for s in svc.snapshot().slots)

        # 3. 设非周一（2026-01-06 是周二）保存配置应触发友好警告且不写入
        page._first_monday_enabled.setChecked(True)  # noqa: SLF001
        page._first_monday_edit.setDate(QDate(2026, 1, 6))  # noqa: SLF001
        QTest.mouseClick(page._save_config_btn, Qt.MouseButton.LeftButton)  # noqa: SLF001
        qt_app.processEvents()
        assert any(kind == "warning" and "周一" in text for kind, _t, text in msg_spy)
        assert svc.snapshot().first_monday is None

        # 4. 改回合法周一（2026-01-05）保存成功
        page._first_monday_edit.setDate(QDate(2026, 1, 5))  # noqa: SLF001
        page._lead_minutes_spin.setValue(10)  # noqa: SLF001
        QTest.mouseClick(page._save_config_btn, Qt.MouseButton.LeftButton)  # noqa: SLF001
        qt_app.processEvents()
        assert svc.snapshot().first_monday == MONDAY
        assert svc.snapshot().lead_minutes == 10

        # 5. 导入预览：先测试有错误行的 CSV 被阻止导入
        bad_csv = tmp_path / "bad_schedule.csv"
        with bad_csv.open("w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerows([
                ("星期", "大课时段", "课程", "周次", "状态"),
                ("周一", "不存在时段", "物理", "1-3", "有课"),
            ])
        bad_dlg = TimetableImportDialog(
            svc, bad_csv, kind="class", target="软件2601", target_label="软件2601", parent=page
        )
        assert bad_dlg.preview is not None and bad_dlg.preview.issues
        assert not bad_dlg._apply_btn.isEnabled()  # noqa: SLF001
        bad_dlg.close()
        bad_dlg.deleteLater()

        # 6. 合法 xlsx 合并导入
        from openpyxl import Workbook

        good_xlsx = tmp_path / "good_schedule.xlsx"
        book = Workbook()
        book.active.append(["星期", "大课时段", "课程", "周次", "状态"])
        book.active.append(["周一", "第1-2节", "大学英语", "1-4", "有课"])
        book.save(good_xlsx)
        book.close()

        good_dlg = TimetableImportDialog(
            svc, good_xlsx, kind="class", target="软件2601", target_label="软件2601", parent=page
        )
        assert good_dlg.preview is not None and not good_dlg.preview.issues
        assert good_dlg._apply_btn.isEnabled()  # noqa: SLF001
        QTest.mouseClick(good_dlg._apply_btn, Qt.MouseButton.LeftButton)  # noqa: SLF001
        qt_app.processEvents()
        assert good_dlg.applied_entries == (TimetableEntry(1, "第1-2节", "大学英语", (1, 2, 3, 4)),)
        good_dlg.deleteLater()

        page.reload()
        assert len(svc.snapshot().class_timetables["软件2601"]) == 1

        # 7. 点击课表行内「删除」按钮，然后点击时段表「晚自习」行内「删除」按钮
        tt_holder = page._timetable_table.cellWidget(0, TT_ACTION_COL)  # noqa: SLF001
        assert tt_holder is not None
        QTest.mouseClick(tt_holder.findChild(QPushButton, "RowAction"), Qt.MouseButton.LeftButton)
        qt_app.processEvents()
        assert "软件2601" not in svc.snapshot().class_timetables

        slot_row = next(
            r for r in range(page._slots_table.rowCount())  # noqa: SLF001
            if page._slots_table.item(r, 0).text() == "晚自习"  # noqa: SLF001
        )
        slot_holder = page._slots_table.cellWidget(slot_row, SLOT_ACTION_COL)  # noqa: SLF001
        assert slot_holder is not None
        QTest.mouseClick(slot_holder.findChild(QPushButton, "RowAction"), Qt.MouseButton.LeftButton)
        qt_app.processEvents()
        assert not any(s.key == "晚自习" for s in svc.snapshot().slots)
    finally:
        page.close()
        page.deleteLater()
        qt_app.processEvents()


def test_student_exceptions_timetable_crud_and_no_duplicate_action_buttons(
    qt_app, vault_dir: Path, msg_spy
) -> None:
    store, roster, svc = _seed_account(vault_dir)
    svc.configure((TimeSlot("AM", dtime(9, 0), dtime(10, 0)),), first_monday=MONDAY, lead_minutes=15)
    svc.set_timetable("class", "软件2601", (TimetableEntry(1, "AM", "数据结构"),))

    win = MainWindow(store=store, root=str(vault_dir))
    win.resize(1160, 760)
    win.set_user(USER)
    page = win.lottery_page
    page._clock_override = lambda: MONDAY_0915  # noqa: SLF001
    win.show()
    _pump(qt_app, 0.08)

    try:
        win._switcher.switch(LOTTERY_PAGE_INDEX, animate=False)  # noqa: SLF001
        qt_app.processEvents()

        # 1. 给 2026001 设置单日明确无课例外 → 仅 2026001 变为可抽取
        exc_idx = page._exc_student_combo.findData("sid:2026001")  # noqa: SLF001
        page._exc_student_combo.setCurrentIndex(exc_idx)  # noqa: SLF001
        svc.set_exceptions("2026001", (StudentException(MONDAY, "AM", True),))
        page.reload()
        assert page._exceptions_table.rowCount() == 1  # noqa: SLF001
        status_map = {
            page._candidates_table.item(r, 0).text(): page._candidates_table.item(r, CAND_STATUS_COL).text()  # noqa: SLF001
            for r in range(page._candidates_table.rowCount())  # noqa: SLF001
        }
        assert status_map["2026001"] == "可抽取"
        assert status_map["2026002"] == "正在上课"

        # 2. 通过表格行内「删除」按钮移除例外
        exc_holder = page._exceptions_table.cellWidget(0, EXC_ACTION_COL)  # noqa: SLF001
        assert exc_holder is not None
        del_btn = exc_holder.findChild(QPushButton, "RowAction")
        assert del_btn is not None
        QTest.mouseClick(del_btn, Qt.MouseButton.LeftButton)
        qt_app.processEvents()
        assert page._exceptions_table.rowCount() == 0  # noqa: SLF001
        assert page._candidates_table.item(0, CAND_STATUS_COL).text() == "正在上课"  # noqa: SLF001

        # 3. 归档一名学生后经主窗 archives_changed 信号同步唯一名单源
        roster.archive("2026003")
        win.archive_page.archives_changed.emit()
        qt_app.processEvents()
        assert page._candidates_table.rowCount() == 2  # noqa: SLF001

        # 4. 连续重填并放大窗口，检查操作列无双列重影按钮
        page.reload()
        page.reload()
        win.resize(1680, 960)
        for _ in range(6):
            qt_app.processEvents()

        cand_buttons = [
            btn
            for btn in page._candidates_table.findChildren(QPushButton)  # noqa: SLF001
            if btn.objectName() == "RowAction" and btn.isVisible()
        ]
        assert len(cand_buttons) == 2
        expected_x = page._candidates_table.columnViewportPosition(CAND_ACTION_COL)  # noqa: SLF001
        for btn in cand_buttons:
            holder = btn.parentWidget()
            assert holder is not None
            assert abs(holder.geometry().x() - expected_x) <= 2
    finally:
        win.close()
        win.deleteLater()
        qt_app.processEvents()


def _image_rgb_stats(image: QImage) -> tuple[set[tuple[int, int, int]], float]:
    """统计离屏渲染图像的唯一颜色采样和相对纯白背景的差异像素比例。"""
    assert not image.isNull()
    w, h = image.width(), image.height()
    assert w > 0 and h > 0
    colors: set[tuple[int, int, int]] = set()
    non_white = 0
    total = 0
    step_x = max(1, w // 48)
    step_y = max(1, h // 24)
    for y in range(0, h, step_y):
        for x in range(0, w, step_x):
            c = image.pixelColor(x, y)
            rgb = (c.red(), c.green(), c.blue())
            colors.add(rgb)
            total += 1
            if c.red() < 250 or c.green() < 250 or c.blue() < 250:
                non_white += 1
    return colors, (non_white / max(1, total))


def test_lottery_roll_animation_timeline_natural_finish_and_offscreen_pixels(
    qt_app, vault_dir: Path
) -> None:
    """验证 1800ms 时间轴曲线、陪跑轨道补全、自然落位及离屏像素非白屏。"""
    # 1. 数学帧状态曲线检查（5 阶段与速度减速比）
    total_steps = 14
    s_intro = _compute_roll_frame_state(80.0, total_steps, single_candidate=False)
    s_fast_a = _compute_roll_frame_state(260.0, total_steps, single_candidate=False)
    s_fast_b = _compute_roll_frame_state(800.0, total_steps, single_candidate=False)
    s_decel_a = _compute_roll_frame_state(960.0, total_steps, single_candidate=False)
    s_decel_b = _compute_roll_frame_state(1440.0, total_steps, single_candidate=False)
    s_peak = _compute_roll_frame_state(float(DRAW_ANIM_PEAK_END_MS), total_steps, single_candidate=False)
    s_pulse = _compute_roll_frame_state(1680.0, total_steps, single_candidate=False)
    s_end = _compute_roll_frame_state(float(DRAW_ANIM_DURATION_MS), total_steps, single_candidate=False)

    assert s_intro.phase == "intro" and 0.0 < s_intro.box_alpha < 1.0
    assert s_fast_a.phase == "fast" and s_fast_b.phase == "fast"
    assert s_decel_a.phase == "decel" and s_decel_b.phase == "decel"
    assert s_peak.phase == "lock_peak" and abs(s_peak.center_scale - 1.08) < 1e-4
    assert s_pulse.phase == "settle" and s_pulse.pulse_progress is not None and s_pulse.pulse_spread_px > 0.0
    assert s_end.phase == "settle" and abs(s_end.center_scale - 1.0) < 1e-4
    assert s_end.track_position == float(total_steps)
    # 减速段末段单人步速明显慢于高速段（且不超过 1500ms 即落定）
    fast_rate = (s_fast_b.track_position - s_fast_a.track_position) / (800.0 - 260.0)
    decel_end_rate = (float(total_steps) - s_decel_b.track_position) / (float(DRAW_ANIM_DECEL_END_MS) - 1440.0)
    assert decel_end_rate < fast_rate * 0.45

    # 2. 陪跑轨道补全（单可抽多在册 vs 全池唯一人）
    winner = _RollCandidateItem("sid:2026002", "张同名", "软件2601")
    other = _RollCandidateItem("sid:2026001", "张同名", "软件2601")
    reel_multi, single_multi = _build_roll_reel(winner, [winner, other])
    assert not single_multi
    assert reel_multi[-1] == winner
    assert all(a.student_id != b.student_id for a, b in zip(reel_multi, reel_multi[1:]))

    reel_only, single_only = _build_roll_reel(winner, [winner])
    assert single_only and reel_only == [winner]

    # 3. 真实页面启动动画、离屏帧渲染采样、1800ms 自然落位与时钟配对恢复
    store, _roster, svc = _seed_account(vault_dir)
    svc.configure((TimeSlot("AM", dtime(9, 0), dtime(10, 0)),), first_monday=MONDAY, lead_minutes=15)

    page = LotteryPage(store=store)
    page.resize(1120, 760)
    page.set_user(USER)
    page.show()
    _pump(qt_app, 0.06)

    try:
        assert not is_breathing_clock_suspended()
        QTest.mouseClick(page._draw_btn, Qt.MouseButton.LeftButton)  # noqa: SLF001
        qt_app.processEvents()

        assert page.is_draw_animating()
        assert is_breathing_clock_suspended()
        assert page._roll_canvas.height() >= DRAW_CANVAS_MIN_HEIGHT  # noqa: SLF001
        assert not hasattr(page, "_skip_anim_btn")
        assert not hasattr(page, "skip_draw_animation")
        assert not hasattr(page._roll_canvas, "_skip_btn")  # noqa: SLF001
        assert page._roll_canvas.findChildren(QPushButton) == []  # noqa: SLF001
        assert not any("跳过" in btn.text() for btn in page.findChildren(QPushButton))

        # 采样两帧不同流逝时间的画布离屏图像，确认像素非纯白且确实随动画变化
        page._draw_anim_timer.stop()  # noqa: SLF001
        page._roll_canvas.set_elapsed(float(DRAW_ANIM_INTRO_END_MS + 180))  # noqa: SLF001
        qt_app.processEvents()
        img_roll = page._roll_canvas.grab().toImage()  # noqa: SLF001
        colors_roll, non_white_roll = _image_rgb_stats(img_roll)
        assert len(colors_roll) >= 4 and non_white_roll > 0.05

        page._roll_canvas.set_elapsed(float(DRAW_ANIM_PULSE_START_MS + 120))  # noqa: SLF001
        qt_app.processEvents()
        img_settle = page._roll_canvas.grab().toImage()  # noqa: SLF001
        colors_settle, non_white_settle = _image_rgb_stats(img_settle)
        assert len(colors_settle) >= 4 and non_white_settle > 0.05
        assert img_roll != img_settle

        # 恢复真实定时器，等待 1800ms 自然完成落位
        page._draw_anim_timer.start()  # noqa: SLF001
        deadline = time.monotonic() + 3.5
        while page.is_draw_animating() and time.monotonic() < deadline:
            qt_app.processEvents()
            time.sleep(0.015)
        qt_app.processEvents()

        assert not page.is_draw_animating()
        assert not is_breathing_clock_suspended()
        assert page._result_stack.currentWidget() is page._result_static_page  # noqa: SLF001
        events = svc.snapshot().current_round.events
        assert len(events) == 1
        bare_winner = events[0].student_id.removeprefix("sid:")
        assert bare_winner in page._winner_name_label.text()  # noqa: SLF001
        assert page._events_table.rowCount() == 1  # noqa: SLF001

        img_done = page._result_static_page.grab().toImage()  # noqa: SLF001
        colors_done, non_white_done = _image_rgb_stats(img_done)
        assert len(colors_done) >= 4 and non_white_done > 0.05
    finally:
        page.close()
        page.deleteLater()
        qt_app.processEvents()


def test_lottery_animation_no_manual_skip_guard_double_click_and_same_name_identity(
    qt_app, vault_dir: Path, msg_spy
) -> None:
    """验证移除跳过按钮与快捷键/点击跳过后，点击和按键均不提前终止动画，且防连点与同名学号不串号。"""
    store, _roster, svc = _seed_account(vault_dir)
    svc.configure((TimeSlot("AM", dtime(9, 0), dtime(10, 0)),), first_monday=MONDAY, lead_minutes=15)
    # 软件2601 全体上课，唯独 2026002（张同名）个人明确无课 -> 常规抽签必中 2026002，2026001（张同名）绝不可被抽中
    svc.set_timetable("class", "软件2601", (TimetableEntry(1, "AM", "数据结构"),))
    svc.set_timetable("personal", "2026002", (TimetableEntry(1, "AM", no_class=True),))

    page = LotteryPage(store=store)
    page._clock_override = lambda: MONDAY_0915  # noqa: SLF001
    page.resize(1120, 760)
    page.set_user(USER)
    page.show()
    _pump(qt_app, 0.06)

    try:
        idx_2601 = page._draw_class_combo.findData("软件2601")  # noqa: SLF001
        page._draw_class_combo.setCurrentIndex(idx_2601)  # noqa: SLF001
        qt_app.processEvents()

        # 1. 启动抽签并在动画进行中疯狂连点/调用 draw_once -> 仍只有唯一 1 条 DrawEvent
        QTest.mouseClick(page._draw_btn, Qt.MouseButton.LeftButton)  # noqa: SLF001
        qt_app.processEvents()
        assert page.is_draw_animating()
        for _ in range(4):
            QTest.mouseClick(page._draw_btn, Qt.MouseButton.LeftButton)  # noqa: SLF001
            assert page.draw_once(class_name="软件2601", force=False) is None
            qt_app.processEvents()
        assert len(svc.snapshot().current_round.events) == 1
        assert not msg_spy

        # 2. 点击画布与按 Esc/Space/Return/Enter 均不提前结束动画，须等待自然落位且严格为 2026002
        QTest.mouseClick(page._roll_canvas, Qt.MouseButton.LeftButton, pos=QPoint(16, 16))  # noqa: SLF001
        qt_app.processEvents()
        assert page.is_draw_animating()
        for key in (Qt.Key.Key_Escape, Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            QTest.keyClick(page._roll_canvas, key)  # noqa: SLF001
            qt_app.processEvents()
            assert page.is_draw_animating()

        _wait_draw_finish(qt_app, page)
        assert not page.is_draw_animating()
        assert svc.snapshot().current_round.events[0].student_id == "sid:2026002"
        assert "张同名（2026002）" == page._winner_name_label.text()  # noqa: SLF001

        # 3. 第 2 轮全部班级抽签中，按 Space/Return 也不提前跳过，且严格遵守课表避让不抽中 2026001
        QTest.mouseClick(page._next_round_btn, Qt.MouseButton.LeftButton)  # noqa: SLF001
        qt_app.processEvents()
        page._draw_class_combo.setCurrentIndex(0)  # 全部在册班级  # noqa: SLF001
        qt_app.processEvents()

        QTest.mouseClick(page._draw_btn, Qt.MouseButton.LeftButton)  # noqa: SLF001
        qt_app.processEvents()
        assert page.is_draw_animating()
        QTest.keyClick(page._roll_canvas, Qt.Key.Key_Space)  # noqa: SLF001
        QTest.keyClick(page._roll_canvas, Qt.Key.Key_Return)  # noqa: SLF001
        qt_app.processEvents()
        assert page.is_draw_animating()
        _wait_draw_finish(qt_app, page)
        assert not page.is_draw_animating()
        latest = svc.snapshot().current_round.events[-1]
        assert latest.student_id.removeprefix("sid:") in page._winner_name_label.text()  # noqa: SLF001
        assert latest.student_id != "sid:2026001"
    finally:
        page.close()
        page.deleteLater()
        qt_app.processEvents()


def test_lottery_animation_cleanup_on_hide_subpage_close_and_reduced_motion(
    qt_app, vault_dir: Path
) -> None:
    """验证切子页、主窗切页隐藏、关闭窗口安全清理与关闭动效时的降级直落。"""
    store, _roster, svc = _seed_account(vault_dir)
    svc.configure((TimeSlot("AM", dtime(9, 0), dtime(10, 0)),), first_monday=MONDAY, lead_minutes=15)

    win = MainWindow(store=store, root=str(vault_dir))
    win.resize(1280, 820)
    win.set_user(USER)
    page = win.lottery_page
    win.show()
    win._switcher.switch(LOTTERY_PAGE_INDEX, animate=False)  # noqa: SLF001
    _pump(qt_app, 0.06)

    try:
        # 1. 动画播放中切到第 2 个子页 -> 自动停表落位并释放时钟计数
        QTest.mouseClick(page._draw_btn, Qt.MouseButton.LeftButton)  # noqa: SLF001
        qt_app.processEvents()
        assert page.is_draw_animating()
        assert is_breathing_clock_suspended()
        page._switch_subpage(1)  # noqa: SLF001
        qt_app.processEvents()
        assert not page.is_draw_animating()
        assert not is_breathing_clock_suspended()
        assert not page._draw_anim_timer.isActive()  # noqa: SLF001
        assert len(svc.snapshot().current_round.events) == 1
        assert page._events_table.rowCount() == 1  # noqa: SLF001

        # 2. 切回第 0 子页再次抽签，动画播放中从主窗切去工作台触发 hideEvent -> 安全停表落位
        page._switch_subpage(0)  # noqa: SLF001
        qt_app.processEvents()
        changed_signals: list[int] = []
        page.lottery_changed.connect(lambda: changed_signals.append(1))
        QTest.mouseClick(page._draw_btn, Qt.MouseButton.LeftButton)  # noqa: SLF001
        qt_app.processEvents()
        assert page.is_draw_animating()
        win._switcher.switch(WORKBENCH_PAGE_INDEX, animate=False)  # noqa: SLF001
        qt_app.processEvents()
        assert not page.is_draw_animating()
        assert not is_breathing_clock_suspended()
        assert not page._draw_anim_timer.isActive()  # noqa: SLF001
        assert len(changed_signals) == 1
        assert len(svc.snapshot().current_round.events) == 2

        # 3. 切回摇号页后再抽第 3 人，播放中途直接关闭窗口 -> 无异常且时钟彻底归零
        win._switcher.switch(LOTTERY_PAGE_INDEX, animate=False)  # noqa: SLF001
        qt_app.processEvents()
        QTest.mouseClick(page._draw_btn, Qt.MouseButton.LeftButton)  # noqa: SLF001
        qt_app.processEvents()
        assert page.is_draw_animating()
        assert is_breathing_clock_suspended()
        win.close()
        qt_app.processEvents()
        assert not page.is_draw_animating()
        assert not is_breathing_clock_suspended()
        assert not page._draw_anim_timer.isActive()  # noqa: SLF001
        assert len(svc.snapshot().current_round.events) == 3
    finally:
        win.close()
        win.deleteLater()
        qt_app.processEvents()

    # 4. 减弱动效开关关闭轻呼吸动效时：抽签直接平稳文字落位，不启动滚动画布
    set_appearance_prefs(breathing_motion=False, persist=False)
    page2 = LotteryPage(store=store)
    page2.resize(1120, 760)
    page2.set_user(USER)
    page2.show()
    _pump(qt_app, 0.05)
    try:
        svc.next_round(expected_round=1, at=MONDAY_0915)
        page2.reload()
        QTest.mouseClick(page2._draw_btn, Qt.MouseButton.LeftButton)  # noqa: SLF001
        qt_app.processEvents()
        assert not page2.is_draw_animating()
        assert not is_breathing_clock_suspended()
        assert page2._result_stack.currentWidget() is page2._result_static_page  # noqa: SLF001
        assert len(svc.snapshot().current_round.events) == 1
        assert svc.snapshot().current_round.events[0].student_id.removeprefix("sid:") in page2._winner_name_label.text()  # noqa: SLF001
    finally:
        page2.close()
        page2.deleteLater()
        qt_app.processEvents()


def test_lottery_page_zero_hardcoded_hex_and_gate_compliance() -> None:
    """校验 ui/pages/lottery_page.py 零硬编码色值、零版本字面量与零激活门禁词根。"""
    source_path = REPO_ROOT / "ui" / "pages" / "lottery_page.py"
    source = source_path.read_text(encoding="utf-8")
    assert re.findall(r"#[0-9A-Fa-f]{3,8}\b", source) == [], (
        "lottery_page.py 必须全部复用 ui/tokens.py 色板，不得硬编码十六进制色值"
    )

    tree = ast.parse(source)
    version_re = re.compile(r"^v?\d+\.\d+(?:\.\d+)*$")
    stems = ("activation", "activate", "active_version", "activated_year")
    allow = frozenset({"activatewindow", "itemactivated", "activated"})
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
        names: list[str] = []
        if isinstance(node, ast.Name):
            names.append(node.id)
        elif isinstance(node, ast.Attribute):
            names.append(node.attr)
        elif isinstance(node, ast.arg):
            names.append(node.arg)
        elif isinstance(node, ast.keyword) and node.arg:
            names.append(node.arg)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.append(node.name)
        for name in names:
            low = name.lower()
            if low in allow:
                continue
            assert not any(stem in low for stem in stems), f"命中门禁词根: {name}"
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            assert not _EMOJI_RE.search(node.value), f"界面常量禁止 emoji: {node.value!r}"
            assert "激活" not in node.value
            assert not version_re.match(node.value.strip()), f"禁止版本号字面量: {node.value!r}"


def _write_pending_roster_journal(
    store: CryptoStore,
    roster: StudentStore,
    mutate: callable,
) -> Path:
    """在磁盘上留下真实有效的待恢复名单日志，且保持主档暂时处于恢复前旧状态。"""
    students_file = user_file(store, USER, StudentStore.filename)
    assert students_file is not None
    old_bytes = students_file.read_bytes()
    mutate(roster)
    updated_bytes = students_file.read_bytes()
    students_file.write_bytes(old_bytes)

    journal_path = user_file(store, USER, JOURNAL)
    assert journal_path is not None
    save_encrypted(
        {
            "entries": {
                StudentStore.filename: base64.b64encode(updated_bytes).decode("ascii"),
            }
        },
        journal_path,
        root=store.root,
    )
    return journal_path


def test_draw_once_recovers_pending_roster_journal_for_animated_and_plain_draws(
    qt_app, vault_dir: Path, msg_spy
) -> None:
    """存在有效 roster_pending.enc 时，draw_once(animate=False/True) 须走通 draw() 恢复路径并落盘唯一事件。"""
    store, roster, svc = _seed_account(vault_dir)
    svc.configure((TimeSlot("AM", dtime(9, 0), dtime(10, 0)),), first_monday=MONDAY, lead_minutes=15)
    # 先停用既有 3 人，确保唯有成功恢复待重放名单日志后才会出现唯一可抽学生
    for existing_sid in ("2026001", "2026002", "2026003"):
        svc.set_disabled(existing_sid, True)

    page = LotteryPage(store=store)
    page.resize(1120, 760)
    page.set_user(USER)
    page.show()
    _pump(qt_app, 0.05)

    try:
        # 1. animate=False：写入包含新增学生 2026004（赵五）的待恢复日志
        journal_a = _write_pending_roster_journal(
            store,
            roster,
            lambda r: r.add("2026004", "赵五", "软件2603"),
        )
        assert journal_a.is_file()
        with pytest.raises(CryptoError, match="等待恢复"):
            svc.preview_candidates(at=MONDAY_0915)

        ev1 = page.draw_once(animate=False)
        assert ev1 is not None
        assert ev1.student_id == "sid:2026004"
        assert not journal_a.exists()
        assert not msg_spy
        assert [ev.event_id for ev in svc.snapshot().current_round.events] == [ev1.event_id]
        recovered_row_1 = roster.get("2026004", strict=True, recover=False)
        assert recovered_row_1 is not None and recovered_row_1["name"] == "赵五"
        assert page._winner_name_label.text() == "赵五（2026004）"  # noqa: SLF001
        assert page._draw_status.text() == "已抽中：赵五（2026004）"  # noqa: SLF001
        assert page._events_table.rowCount() == 1  # noqa: SLF001

        # 2. animate=True：停用 2026004 后写入包含 2026005（钱六）的第二份待恢复日志
        svc.set_disabled("2026004", True)
        page.reload()
        journal_b = _write_pending_roster_journal(
            store,
            roster,
            lambda r: r.add("2026005", "钱六", "软件2603"),
        )
        assert journal_b.is_file()

        ev2 = page.draw_once(animate=True)
        qt_app.processEvents()
        assert ev2 is not None
        assert ev2.student_id == "sid:2026005"
        assert not journal_b.exists()
        assert page.is_draw_animating()
        assert not msg_spy
        assert [ev.event_id for ev in svc.snapshot().current_round.events] == [ev1.event_id, ev2.event_id]
        # 动画轨道同样拿到了恢复后的新学生姓名及陪跑池（已有停用在册学生共 5 人 -> 多卡滚动）
        assert page._roll_canvas._reel[-1].name == "钱六"  # noqa: SLF001
        assert not page._roll_canvas._single_candidate  # noqa: SLF001

        _wait_draw_finish(qt_app, page)
        assert not page.is_draw_animating()
        assert page._winner_name_label.text() == "钱六（2026005）"  # noqa: SLF001
        assert page._draw_status.text() == "已抽中：钱六（2026005）"  # noqa: SLF001
        assert page._events_table.rowCount() == 2  # noqa: SLF001
    finally:
        page.close()
        page.deleteLater()
        qt_app.processEvents()


def test_draw_once_degrades_gracefully_when_animation_preview_fails(
    qt_app, vault_dir: Path, monkeypatch, msg_spy
) -> None:
    """展示用候选预览及刷新异常时不得阻断 draw() 真源，且必须保留失败提示并清除旧候选计数。"""
    store = CryptoStore(vault_dir, iterations=2000)
    store.register(USER, PASSWORD)
    roster = StudentStore(store=store, username=USER)
    roster.add("2026101", "合成甲", "软件2601")
    roster.add("2026102", "合成乙", "软件2601")
    svc = LotteryService(store=store, username=USER)
    svc.configure((TimeSlot("AM", dtime(9, 0), dtime(10, 0)),), first_monday=MONDAY, lead_minutes=15)

    page = LotteryPage(store=store)
    page.resize(1120, 760)
    page.set_user(USER)
    page.show()
    _pump(qt_app, 0.05)

    try:
        assert page._eligible_pill.text() == "可抽 2 / 2 人"  # noqa: SLF001
        assert page._candidates_table.rowCount() == 2  # noqa: SLF001
        assert page._draw_btn.isEnabled()  # noqa: SLF001
        assert not page._withdraw_last_btn.isEnabled()  # noqa: SLF001

        def _broken_preview(*_args, **_kwargs):
            raise CryptoError("模拟只读展示预览失败")

        monkeypatch.setattr(page._service, "preview_candidates", _broken_preview)  # noqa: SLF001

        ev = page.draw_once(animate=True)
        qt_app.processEvents()

        assert ev is not None
        assert not msg_spy
        assert page.is_draw_animating()
        assert page._roll_canvas._single_candidate  # noqa: SLF001
        assert len(page._roll_canvas._reel) == 1  # noqa: SLF001
        assert page._roll_canvas._reel[0].student_id == ev.student_id  # noqa: SLF001
        assert [row.event_id for row in svc.snapshot().current_round.events] == [ev.event_id]

        _wait_draw_finish(qt_app, page)
        assert not page.is_draw_animating()
        assert not msg_spy
        # 1. 已落位的抽中卡片与记录表准确展示中签人
        assert ev.student_id.removeprefix("sid:") in page._winner_name_label.text()  # noqa: SLF001
        assert page._events_table.rowCount() == 1  # noqa: SLF001
        # 2. 候选预览失败提示保留，不被「已抽中」覆盖
        assert "候选预览失败" in page._draw_status.text()  # noqa: SLF001
        assert "模拟只读展示预览失败" in page._draw_status.text()  # noqa: SLF001
        assert not page._draw_status.text().startswith("已抽中：")  # noqa: SLF001
        # 3. 清除过时「可抽 2 / 2 人」与旧候选列表，且撤回按钮随新落盘事件启用
        assert page._eligible_pill.text() == "可抽人数待刷新"  # noqa: SLF001
        assert page._candidates_table.rowCount() == 0  # noqa: SLF001
        assert "候选状态刷新失败" in page._cand_summary_label.text()  # noqa: SLF001
        assert not page._draw_btn.isEnabled()  # noqa: SLF001
        assert page._withdraw_last_btn.isEnabled()  # noqa: SLF001

        # 4. 恢复预览后手动刷新可恢复准确计数与状态栏
        monkeypatch.undo()
        page.reload()
        assert page._eligible_pill.text() == "可抽 1 / 2 人"  # noqa: SLF001
        assert page._candidates_table.rowCount() == 2  # noqa: SLF001
        assert page._draw_btn.isEnabled()  # noqa: SLF001
        assert page._draw_status.text() == ""  # noqa: SLF001
    finally:
        page.close()
        page.deleteLater()
        qt_app.processEvents()



