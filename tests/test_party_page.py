"""任务 L · 党员发展页：阶段分页导航、班级分组批量表格与光晕徽章回归测试。

覆盖：
* 六个导航 Tab（``全部名册`` + 五阶段）顺序、人数徽标与分页切换；
* 全部名册包含未标记学生；阶段页只显示该阶段学生，空阶段给中文空状态；
* 表格按班级分组、分组头行不可选且不参与批量；
* 批量保存 / 批量清除写回学生主档，发出 ``roster_changed``，计数刷新；
* 未选学生 / 未选学年 / 非团员未选日期 / 未来日期四道界面校验；
* 单行选中回填批量栏，改阶段不清空已有备注；
* 阶段列红底金字徽章（真实 QSS 像素级对照）、共享低频时钟、零 QGraphicsOpacityEffect；
* 界面文案无 Markdown / emoji /「激活」；``party_page.py`` 不硬编码色值、不直连存储实现；
* 主窗切页 / 最大化 / 悬停零抖动。

★ 全部 offscreen 运行，临时加密库只落在 ``tmp_path``；所有模态框被桩掉。
"""

from __future__ import annotations

import ast
import inspect
import os
import re
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QDate, QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QFontMetrics, QMouseEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsOpacityEffect,
    QLabel,
    QMessageBox,
    QPushButton,
    QStyledItemDelegate,
    QTableWidget,
    QWidget,
)

from core.crypto_store import CryptoStore
from core.database import StudentStore
from core.party import PARTY_STAGES, set_party_stage
from ui.frameless import toggle_maximize
from ui.main_window import (
    ACCOUNT_PAGE_INDEX,
    ARCHIVE_PAGE_INDEX,
    DEFAULT_PAGE,
    GRADES_PAGE_INDEX,
    MENTOR_PAGE_INDEX,
    MODELS_PAGE_INDEX,
    NAV_ITEMS,
    PARTY_PAGE_INDEX,
    PROFILE_PAGE_INDEX,
    SETTINGS_PAGE_INDEX,
    WORKBENCH_PAGE_INDEX,
    MainWindow,
)
from ui.materials import RevealHighlightFilter
from ui.pages import PartyPage
from ui.pages import party_page as party_module
from ui.pages.party_page import (
    ALL_STAGE_KEY,
    ALL_STAGE_LABEL,
    COLUMN_TITLES,
    PARTY_EMPTY_HINT,
    PARTY_STAGE_EMPTY_HINT,
    SELECT_COLUMN,
    STAGE_COLUMN,
    _PartyStageCellDelegate,
)
from ui.tokens import COLOR_PARTY_BADGE_BG, COLOR_PARTY_BADGE_TEXT, COLOR_PRIMARY
from ui.widgets.date_input import ThemedDateEdit

USER = "合成党员账号"
PASSWORD = "Synthetic-party-ui-202!"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def store(tmp_path):
    vault = CryptoStore(tmp_path / "vault", iterations=2000)
    vault.register(USER, PASSWORD)
    return vault


@pytest.fixture(autouse=True)
def message_spy(monkeypatch):
    calls: list[tuple[str, str]] = []

    def question(_parent, title, text, *args, **kwargs):
        calls.append((str(title), str(text)))
        return QMessageBox.StandardButton.Yes

    def warning(_parent, title, text, *args, **kwargs):
        calls.append((str(title), str(text)))

    monkeypatch.setattr(QMessageBox, "question", question)
    monkeypatch.setattr(QMessageBox, "warning", warning)
    return calls


def _has_emoji(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if code >= 0x1F000 or code == 0xFE0F:
            return True
    return False


def _seed_roster(store: CryptoStore) -> StudentStore:
    roster = StudentStore(store=store, username=USER)
    roster.add("30001", "团员甲", "软件2301")
    roster.add("30002", "积极乙", "软件2301")
    roster.add("30003", "党员丙", "软件2302")
    roster.add("30004", "未标记丁", "软件2302")
    set_party_stage(store, USER, "30001", "团员")
    set_party_stage(store, USER, "30002", "入党积极分子")
    set_party_stage(store, USER, "30003", "中共党员")
    return roster


def _open_page(qapp, store, size=(1180, 900)) -> PartyPage:
    page = PartyPage(store)
    page.resize(*size)
    page.show()
    page.set_user(USER)
    qapp.processEvents()
    return page


def _data_row_index(page: PartyPage, page_index: int, sid: str) -> int:
    table = page.stage_pages[page_index].table
    roster = page.stage_pages[page_index]
    for row in range(table.rowCount()):
        if roster.row_sid(row) == sid:
            return row
    raise AssertionError(f"第 {page_index} 页表格里没有学号 {sid}")


def _data_rows(roster) -> int:
    return sum(1 for row in range(roster.table.rowCount()) if roster.row_sid(row))


def _count_near_colors(
    image, rect, colors: dict[str, str], *, tolerance: int = 18
) -> tuple[dict[str, int], int]:
    """统计 ``rect``（逻辑坐标）内每类颜色（±tolerance）的像素数。

    ★ 必须按 devicePixelRatio 换算：``grab()`` 出来的 QImage 是物理像素。
    """
    dpr = image.devicePixelRatio() or 1.0
    left = max(0, int(rect.left() * dpr))
    top = max(0, int(rect.top() * dpr))
    right = min(image.width(), int((rect.left() + rect.width()) * dpr))
    bottom = min(image.height(), int((rect.top() + rect.height()) * dpr))
    targets = {
        name: (
            int(hex_color[1:3], 16),
            int(hex_color[3:5], 16),
            int(hex_color[5:7], 16),
        )
        for name, hex_color in colors.items()
    }
    counts = {name: 0 for name in targets}
    for y in range(top, bottom):
        for x in range(left, right):
            pixel = image.pixelColor(x, y)
            for name, (red, green, blue) in targets.items():
                if (
                    abs(pixel.red() - red) <= tolerance
                    and abs(pixel.green() - green) <= tolerance
                    and abs(pixel.blue() - blue) <= tolerance
                ):
                    counts[name] += 1
                    break
    total = max(0, right - left) * max(0, bottom - top)
    return counts, total


def _count_blue_border(image, rect, *, tolerance: int = 45) -> int:
    """统计 ``rect`` 里「蓝色明显压过红/绿」的像素数（描边抗锯齿后仍是蓝调）。"""
    dpr = image.devicePixelRatio() or 1.0
    left = max(0, int(rect.left() * dpr))
    top = max(0, int(rect.top() * dpr))
    right = min(image.width(), int((rect.left() + rect.width()) * dpr))
    bottom = min(image.height(), int((rect.top() + rect.height()) * dpr))
    hits = 0
    for y in range(top, bottom):
        for x in range(left, right):
            pixel = image.pixelColor(x, y)
            if (
                pixel.blue() - pixel.red() >= tolerance
                and pixel.blue() - pixel.green() >= tolerance
            ):
                hits += 1
    return hits


def _count_color_in_image(image, hex_color: str, *, tolerance: int = 18) -> int:
    red = int(hex_color[1:3], 16)
    green = int(hex_color[3:5], 16)
    blue = int(hex_color[5:7], 16)
    hits = 0
    for y in range(0, image.height(), 2):
        for x in range(0, image.width(), 2):
            pixel = image.pixelColor(x, y)
            if (
                abs(pixel.red() - red) <= tolerance
                and abs(pixel.green() - green) <= tolerance
                and abs(pixel.blue() - blue) <= tolerance
            ):
                hits += 1
    return hits


# --------------------------------------------------------------------------- #
# 基础导航与分页
# --------------------------------------------------------------------------- #
def test_nav_items_party_position_symbol_and_derived_indices():
    keys = [key for key, _label in NAV_ITEMS]
    assert keys.index("party") == keys.index("archive") + 1
    party_label = dict(NAV_ITEMS)["party"]
    assert party_label == "☆  党员发展"
    assert not _has_emoji(party_label)

    assert WORKBENCH_PAGE_INDEX == keys.index("workbench")
    assert DEFAULT_PAGE == WORKBENCH_PAGE_INDEX
    assert GRADES_PAGE_INDEX == keys.index("analysis")
    assert ARCHIVE_PAGE_INDEX == keys.index("archive")
    assert PROFILE_PAGE_INDEX == ARCHIVE_PAGE_INDEX
    assert PARTY_PAGE_INDEX == keys.index("party")
    assert MENTOR_PAGE_INDEX == keys.index("mentor")
    assert MODELS_PAGE_INDEX == keys.index("models")
    assert SETTINGS_PAGE_INDEX == keys.index("settings")
    assert ACCOUNT_PAGE_INDEX == keys.index("account")


def test_party_page_stage_tabs_pages_and_counts(qapp, store):
    _seed_roster(store)
    page = _open_page(qapp, store)
    try:
        # 1. 六个 Tab：全部名册 + 五阶段，顺序与 core.party 一致
        assert tuple(tab.text() for tab in page.stage_tabs) == (ALL_STAGE_LABEL, *PARTY_STAGES)
        assert len(page.stage_pages) == 6
        assert [tab.count for tab in page.stage_tabs] == [4, 1, 1, 0, 0, 1]
        assert page.active_stage == ALL_STAGE_KEY
        assert page._stack.currentWidget() is page.stage_pages[0]  # noqa: SLF001

        # 2. 全部名册：四人都在（含未标记），表格按班级分组
        all_page = page.stage_pages[0]
        assert [row.sid for row in all_page.rows] == ["30001", "30002", "30003", "30004"]
        assert _data_rows(all_page) == 4
        assert all_page.table.rowCount() == 4 + 2, "两个班级各应有一个分组头行"
        assert all_page.row_sid(0) is None, "第一行应是分组头"
        assert all_page.table.item(0, 0).text().endswith("2 人")
        header_flags = all_page.table.item(0, 0).flags()
        assert not (header_flags & Qt.ItemFlag.ItemIsSelectable)
        assert _data_rows(all_page) == len(page.members)
        assert page._since_edit.minimumWidth() >= 150, (  # noqa: SLF001
            "确立日期控件太窄会把 2025-04-18 的末位数字压到日历按钮下面"
        )
        # 与生日共用同一个主题日期控件（QSS 清空下拉区 + 自绘箭头）
        assert isinstance(page._since_edit, ThemedDateEdit)  # noqa: SLF001
        assert page._since_edit.calendarPopup() is True  # noqa: SLF001

        # 3. 列头来自唯一真源 COLUMN_TITLES
        assert [all_page.table.horizontalHeaderItem(i).text() for i in range(len(COLUMN_TITLES))] == list(
            COLUMN_TITLES
        )
        assert all_page.table.verticalHeader().defaultSectionSize() >= 34
        badge_font = all_page.table.font()
        badge_font.setBold(True)
        assert (
            all_page.table.columnWidth(STAGE_COLUMN)
            >= QFontMetrics(badge_font).horizontalAdvance("入党积极分子") + 30
        ), "阶段列宽不足以容纳最长阶段名"

        # 4. 点击「团员」Tab：只显示该阶段学生，独占一页
        QTest.mouseClick(page.stage_tabs[1], Qt.MouseButton.LeftButton)
        qapp.processEvents()
        assert page.active_stage == "团员"
        assert page.stage_tabs[1].isChecked()
        assert page._stack.currentWidget() is page.stage_pages[1]  # noqa: SLF001
        assert [row.sid for row in page.stage_pages[1].rows] == ["30001"]
        assert _data_rows(page.stage_pages[1]) == 1

        # 5. 空阶段页：中文空状态，表格隐藏
        QTest.mouseClick(page.stage_tabs[3], Qt.MouseButton.LeftButton)
        qapp.processEvents()
        empty_page = page.stage_pages[3]
        assert page.active_stage == PARTY_STAGES[2]
        assert empty_page.empty.isVisible()
        assert empty_page.table.isHidden()
        assert PARTY_STAGE_EMPTY_HINT.format(stage=PARTY_STAGES[2]) in empty_page.empty.text()

        # 6. 回到全部名册
        QTest.mouseClick(page.stage_tabs[0], Qt.MouseButton.LeftButton)
        qapp.processEvents()
        assert page.active_stage == ALL_STAGE_KEY
        assert [row.sid for row in page.members] == ["30001", "30002", "30003", "30004"]
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_empty_state_and_unauthenticated(qapp, store):
    page = PartyPage(store)
    page.resize(900, 700)
    page.show()
    qapp.processEvents()
    try:
        empty = page.stage_pages[0].empty
        assert PARTY_EMPTY_HINT in empty.text()
        assert not empty.isHidden()
        assert all(tab.count == 0 for tab in page.stage_tabs)
        assert page.members == ()

        page.set_user("")
        assert page.members == ()
        assert page.stage_pages[0].table.rowCount() == 0
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 批量选择与写回
# --------------------------------------------------------------------------- #
def test_party_page_select_all_skips_group_headers(qapp, store):
    _seed_roster(store)
    page = _open_page(qapp, store)
    try:
        page._select_all_button.click()  # noqa: SLF001
        qapp.processEvents()
        selected = page.stage_pages[0].selected_sids()
        assert selected == ["30001", "30002", "30003", "30004"]
        assert page._selection_note.text() == "已选 4 人"  # noqa: SLF001

        page._clear_selection_button.click()  # noqa: SLF001
        qapp.processEvents()
        assert page.stage_pages[0].selected_sids() == []
        assert page._selection_note.text() == "已选 0 人"  # noqa: SLF001
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_checkbox_multiselect_sync_and_breathing_frame(qapp, store, monkeypatch):
    """human #753：行首勾选即可多选；选中行必须画出蓝色呼吸描边。

    对照组：未选中行的同一横向条带里蓝色描边像素应为 0，证明量到的不是
    选中底色或阶段徽章。
    """
    _seed_roster(store)
    prev_qss = qapp.styleSheet()
    qss_path = Path("ui/styles.qss")
    if qss_path.exists():
        qapp.setStyleSheet(qss_path.read_text(encoding="utf-8"))
    page = _open_page(qapp, store, size=(1180, 1000))
    roster = page.stage_pages[0]
    table = roster.table
    name_column = COLUMN_TITLES.index("姓名")
    try:
        assert table.horizontalHeaderItem(SELECT_COLUMN).text() == "选择"

        # 1. 不按 Ctrl，逐行点勾选列 → 两行同时选中，互不清除
        for sid in ("30002", "30004"):
            row = _data_row_index(page, 0, sid)
            table.scrollToItem(table.item(row, SELECT_COLUMN))
            qapp.processEvents()
            rect = table.visualItemRect(table.item(row, SELECT_COLUMN))
            QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
            qapp.processEvents()
        assert set(roster.selected_sids()) == {"30002", "30004"}
        assert page._selection_note.text() == "已选 2 人"  # noqa: SLF001
        for sid in ("30002", "30004"):
            row = _data_row_index(page, 0, sid)
            assert (
                table.item(row, SELECT_COLUMN).checkState()
                == Qt.CheckState.Checked
            )

        # 2. Ctrl 点击整行 → 勾选框同步打勾（两套状态不许漂移）
        row_30001 = _data_row_index(page, 0, "30001")
        rect = table.visualItemRect(table.item(row_30001, name_column))
        QTest.mouseClick(
            table.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.ControlModifier,
            pos=rect.center(),
        )
        qapp.processEvents()
        assert set(roster.selected_sids()) == {"30001", "30002", "30004"}
        assert (
            table.item(row_30001, SELECT_COLUMN).checkState()
            == Qt.CheckState.Checked
        )

        # 3. 选中行整行蓝色呼吸描边（顶边条带），未选中行同条带为 0
        selected_row = _data_row_index(page, 0, "30002")
        unselected_row = _data_row_index(page, 0, "30003")
        table.scrollToItem(table.item(selected_row, SELECT_COLUMN))
        qapp.processEvents()
        top = table.rowViewportPosition(selected_row)
        height = table.rowHeight(selected_row)
        strip = QRect(6, top + 1, table.viewport().width() - 12, 5)
        image = table.viewport().grab().toImage()
        selected_hits = _count_blue_border(image, strip)
        control_top = table.rowViewportPosition(unselected_row)
        control_strip = QRect(6, control_top + 1, table.viewport().width() - 12, 5)
        control_hits = _count_blue_border(image, control_strip)
        assert selected_hits > 40, f"选中行没有蓝色呼吸描边：{selected_hits} 像素"
        assert control_hits == 0, f"未选中行不该有蓝色描边：{control_hits} 像素"

        # 4. 描边透明度必须随共享呼吸相位变化（缓慢呼吸，不是一条死框）
        monkeypatch.setattr(
            "ui.widgets.party_badge.is_breathing_enabled", lambda: True
        )

        def _border_color(phase: float):
            roster.ticker._phase = phase  # noqa: SLF001 - 直接拨相位测绘制
            table.viewport().update()
            qapp.processEvents()
            shot = table.viewport().grab().toImage()
            dpr = shot.devicePixelRatio() or 1.0
            return shot.pixelColor(
                int(shot.width() * 0.5), int((top + 3) * dpr)
            )

        low_phase = _border_color(0.0)
        high_phase = _border_color(1.0)
        assert low_phase != high_phase, "描边没有随呼吸相位变化，成了静态框"

        # 5. 「选择」表头点一下 = 全选本页，再点一下 = 清空
        header = table.horizontalHeader()
        header_rect = QRect(
            header.sectionViewportPosition(SELECT_COLUMN),
            0,
            header.sectionSize(SELECT_COLUMN),
            header.height(),
        )
        QTest.mouseClick(
            header.viewport(), Qt.MouseButton.LeftButton, pos=header_rect.center()
        )
        qapp.processEvents()
        assert set(roster.selected_sids()) == {"30001", "30002", "30003", "30004"}
        QTest.mouseClick(
            header.viewport(), Qt.MouseButton.LeftButton, pos=header_rect.center()
        )
        qapp.processEvents()
        assert roster.selected_sids() == []
        assert page._selection_note.text() == "已选 0 人"  # noqa: SLF001
    finally:
        page.close()
        page.deleteLater()
        qapp.setStyleSheet(prev_qss)
        qapp.processEvents()


def test_party_page_select_column_double_click_toggles_without_swallowing(qapp, store):
    """快速连点（触发双击事件）勾选列时第 2 击不得被吞，也不得清空其他行选中。"""
    _seed_roster(store)
    page = _open_page(qapp, store, size=(1180, 1000))
    roster = page.stage_pages[0]
    table = roster.table
    try:
        row_1 = _data_row_index(page, 0, "30001")
        row_2 = _data_row_index(page, 0, "30002")
        for row in (row_1, row_2):
            table.scrollToItem(table.item(row, SELECT_COLUMN))
            qapp.processEvents()
            rect = table.visualItemRect(table.item(row, SELECT_COLUMN))
            QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
            qapp.processEvents()
        assert set(roster.selected_sids()) == {"30001", "30002"}

        # 1. 快速连点两次（第 1 击 mouseClick + 第 2 击 mouseDClick 模拟 ~400ms 内双击），
        #    Qt6 的 QTest.mouseDClick 仅发送 MouseButtonDblClick，故与 mouseClick 组合模拟真实双击序列；
        #    两击均应触发切换，保持两行选中，且不误触发整行双击回填。
        rect_2 = table.visualItemRect(table.item(row_2, SELECT_COLUMN))
        spy = QSignalSpy(table.row_check_requested)
        dbl_spy = QSignalSpy(table.cellDoubleClicked)
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=rect_2.center())
        QTest.mouseDClick(table.viewport(), Qt.MouseButton.LeftButton, pos=rect_2.center())
        qapp.processEvents()
        assert spy.count() == 2, f"勾选列双击第 2 击被吞：仅触发 {spy.count()} 次"
        assert dbl_spy.count() == 0, "勾选列双击不应穿透触发 cellDoubleClicked"
        assert set(roster.selected_sids()) == {"30001", "30002"}
        assert table.item(row_2, SELECT_COLUMN).checkState() == Qt.CheckState.Checked
        assert page._selection_note.text() == "已选 2 人"  # noqa: SLF001

        # 2. 单独派发 MouseButtonDblClick 应准确取消 row_2 勾选，且保留 row_1
        pos_f = QPointF(rect_2.center())
        dbl_event = QMouseEvent(
            QEvent.Type.MouseButtonDblClick,
            pos_f,
            pos_f,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(table.viewport(), dbl_event)
        qapp.processEvents()
        assert dbl_spy.count() == 0, "勾选列双击不应穿透触发 cellDoubleClicked"
        assert roster.selected_sids() == ["30001"]
        assert table.item(row_2, SELECT_COLUMN).checkState() == Qt.CheckState.Unchecked
        assert page._selection_note.text() == "已选 1 人"  # noqa: SLF001
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_batch_save_writes_stage_year_date(qapp, store):
    _seed_roster(store)
    page = _open_page(qapp, store)
    try:
        page._select_all_button.click()  # noqa: SLF001
        qapp.processEvents()
        year_index = page._year_select.findData("2025-2026")  # noqa: SLF001
        assert year_index >= 0
        page._year_select.setCurrentIndex(year_index)  # noqa: SLF001
        page._stage_select.setCurrentText("预备党员")  # noqa: SLF001
        page._since_edit.setDate(QDate(2025, 5, 4))  # noqa: SLF001
        page._note_edit.setText("统一发展")  # noqa: SLF001

        spy = QSignalSpy(page.roster_changed)
        page._save_button.click()  # noqa: SLF001
        qapp.processEvents()

        assert spy.count() == 1
        roster = StudentStore(store=store, username=USER)
        for sid in ("30001", "30002", "30003", "30004"):
            record = roster.get(sid)
            assert record["party_stage"] == "预备党员"
            assert record["party_year"] == "2025-2026"
            assert record["party_since"] == "2025-05-04"
            assert record["party_note"] == "统一发展"
        counts = {tab.text(): tab.count for tab in page.stage_tabs}
        assert counts["预备党员"] == 4
        assert counts[ALL_STAGE_LABEL] == 4
        assert "已保存" in page._status.text()  # noqa: SLF001
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_batch_validation(qapp, store, message_spy):
    _seed_roster(store)
    page = _open_page(qapp, store)
    roster = StudentStore(store=store, username=USER)
    try:
        # 未选学生 → 中文提示，不写库
        page._save_button.click()  # noqa: SLF001
        qapp.processEvents()
        assert any("请先在当前页选中" in text for _title, text in message_spy)

        # 选了学生但没选学年
        page._select_all_button.click()  # noqa: SLF001
        qapp.processEvents()
        page._save_button.click()  # noqa: SLF001
        qapp.processEvents()
        assert any("请选择学年度" in text for _title, text in message_spy)
        assert roster.get("30001")["party_stage"] == "团员"

        # 选了学年，非团员没选日期
        year_index = page._year_select.findData("2025-2026")  # noqa: SLF001
        page._year_select.setCurrentIndex(year_index)  # noqa: SLF001
        page._stage_select.setCurrentText("发展对象")  # noqa: SLF001
        page._save_button.click()  # noqa: SLF001
        qapp.processEvents()
        assert any("请选择正式确立日期" in text for _title, text in message_spy)
        assert roster.get("30001")["party_stage"] == "团员"

        # 未来日期：控件上限被放宽时，界面防线仍拦住
        page._since_edit.setMaximumDate(QDate(2100, 1, 1))  # noqa: SLF001
        page._since_edit.setDate(QDate(2099, 1, 1))  # noqa: SLF001
        page._save_button.click()  # noqa: SLF001
        qapp.processEvents()
        assert any("不能晚于今天" in text for _title, text in message_spy)
        assert roster.get("30001")["party_stage"] == "团员"
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_batch_clear(qapp, store):
    _seed_roster(store)
    page = _open_page(qapp, store)
    try:
        page.stage_pages[0].select_sids({"30003"})
        qapp.processEvents()
        spy = QSignalSpy(page.roster_changed)
        page._clear_button.click()  # noqa: SLF001
        qapp.processEvents()

        assert spy.count() == 1
        record = StudentStore(store=store, username=USER).get("30003")
        assert record["party_stage"] == ""
        assert record["party_year"] == ""
        assert record["party_since"] == ""
        assert record["party_note"] == ""
        counts = {tab.text(): tab.count for tab in page.stage_tabs}
        assert counts["中共党员"] == 0
        assert counts[ALL_STAGE_LABEL] == 4
        assert "已清除" in page._status.text()  # noqa: SLF001
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_single_row_backfill_keeps_existing_note(qapp, store):
    """单行选中要把现有阶段信息回填批量栏；改阶段不得静默清空备注 / 学年 / 日期。"""
    _seed_roster(store)
    StudentStore(store=store, username=USER).update(
        "30001", party_note="联系人王老师", party_year="2025-2026", party_since="2025-03-01"
    )
    page = _open_page(qapp, store)
    try:
        row = _data_row_index(page, 0, "30001")
        table = page.stage_pages[0].table
        table.scrollToItem(table.item(row, 0))
        qapp.processEvents()
        rect = table.visualItemRect(table.item(row, 0))
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        qapp.processEvents()

        assert page.stage_pages[0].selected_sids() == ["30001"]
        assert page._stage_select.currentText() == "团员"  # noqa: SLF001
        assert page._year_select.currentData() == "2025-2026"  # noqa: SLF001
        assert page._since_edit.date() == QDate(2025, 3, 1)  # noqa: SLF001
        assert page._note_edit.text() == "联系人王老师"  # noqa: SLF001

        page._stage_select.setCurrentText("发展对象")  # noqa: SLF001
        page._save_button.click()  # noqa: SLF001
        qapp.processEvents()
        record = StudentStore(store=store, username=USER).get("30001")
        assert record["party_stage"] == "发展对象"
        assert record["party_note"] == "联系人王老师"
        assert record["party_year"] == "2025-2026"
        assert record["party_since"] == "2025-03-01"

        # 单页只有 1 人时「全选本页」也要回填，否则空字段会静默覆盖
        page.stage_tabs[3].click()  # 发展对象
        qapp.processEvents()
        page._select_all_button.click()  # noqa: SLF001
        qapp.processEvents()
        assert page.stage_pages[3].selected_sids() == ["30001"]
        assert page._note_edit.text() == "联系人王老师"  # noqa: SLF001
        assert page._year_select.currentData() == "2025-2026"  # noqa: SLF001
        assert page._since_edit.date() == QDate(2025, 3, 1)  # noqa: SLF001
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 徽章像素与动效
# --------------------------------------------------------------------------- #
def test_party_stage_column_paints_red_gold_pixels(qapp, store):
    """真实 QSS 下阶段列必须是深红底 + 浅金字胶囊徽章（D1 像素级回归）。

    对照组先卸掉本列 delegate —— 那正是 D1 的现场（QSS 的 QTableWidget::item
    吞掉 item 背景刷子），断言红底像素为 0，证明本用例真的能测到该缺陷。
    """
    _seed_roster(store)
    prev_qss = qapp.styleSheet()
    qss_path = Path("ui/styles.qss")
    qapp.setStyleSheet(qss_path.read_text(encoding="utf-8"))
    page = _open_page(qapp, store, size=(1180, 1000))
    roster = page.stage_pages[0]
    table = roster.table
    try:
        row = _data_row_index(page, 0, "30003")  # 中共党员
        table.scrollToItem(table.item(row, STAGE_COLUMN))
        qapp.processEvents()
        rect = table.visualItemRect(table.item(row, STAGE_COLUMN))
        assert rect.width() > 0 and rect.height() > 0

        # delegate 接线 + 共享呼吸时钟已订阅
        assert isinstance(table.itemDelegateForColumn(STAGE_COLUMN), _PartyStageCellDelegate)
        assert roster.ticker.bound

        # 1. 对照组：无 delegate → 无红底（D1 复现）
        table.setItemDelegateForColumn(STAGE_COLUMN, QStyledItemDelegate(table))
        qapp.processEvents()
        control = table.viewport().grab().toImage()
        control_counts, control_total = _count_near_colors(
            control, rect, {"bg": COLOR_PARTY_BADGE_BG, "white": "#FFFFFF"}
        )
        assert control_total > 100
        assert control_counts["bg"] == 0, (
            "对照组（无阶段列 delegate）不应出现红底，否则用例测不到 D1"
        )

        # 2. 恢复 delegate → 红底胶囊 + 金字存在
        table.setItemDelegateForColumn(STAGE_COLUMN, roster._stage_delegate)  # noqa: SLF001
        qapp.processEvents()
        image = table.viewport().grab().toImage()
        counts, total = _count_near_colors(
            image,
            rect,
            {
                "bg": COLOR_PARTY_BADGE_BG,
                "text": COLOR_PARTY_BADGE_TEXT,
                "white": "#FFFFFF",
            },
        )
        assert total > 100
        assert counts["bg"] > 150, f"阶段列没有画出红底胶囊：{counts} / {total}"
        assert counts["bg"] / total > 0.12, f"阶段列红底占比不足：{counts} / {total}"
        assert counts["text"] > 0, f"阶段列没有浅金字：{counts}"
        assert counts["white"] / total < 0.9, f"阶段列仍是白底主导：{counts} / {total}"

        # 3. 未标记学生（阶段列为空）不得出现党员红底
        unmarked_row = _data_row_index(page, 0, "30004")
        table.scrollToItem(table.item(unmarked_row, STAGE_COLUMN))
        qapp.processEvents()
        unmarked_rect = table.visualItemRect(table.item(unmarked_row, STAGE_COLUMN))
        counts_unmarked, _ = _count_near_colors(
            table.viewport().grab().toImage(), unmarked_rect, {"bg": COLOR_PARTY_BADGE_BG}
        )
        assert counts_unmarked["bg"] == 0
    finally:
        page.close()
        page.deleteLater()
        qapp.setStyleSheet(prev_qss)
        qapp.processEvents()


def test_party_page_has_no_graphics_effect_and_clean_text(qapp, store):
    _seed_roster(store)
    page = _open_page(qapp, store)
    try:
        texts: list[str] = []
        for widget in [page, *page.findChildren(QWidget)]:
            if isinstance(widget, (QLabel, QPushButton)):
                if widget.text():
                    texts.append(widget.text())
            tip = widget.toolTip()
            if tip:
                texts.append(tip)
        joined = "\n".join(texts)
        assert "激活" not in joined
        assert "**" not in joined and "__" not in joined and "`" not in joined
        assert not _has_emoji(joined)

        assert all(
            not isinstance(w.graphicsEffect(), QGraphicsOpacityEffect)
            for w in [page, *page.findChildren(QWidget)]
        )
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 成长档案名单的党员徽章（真实名单联动）
# --------------------------------------------------------------------------- #
def test_archive_roster_marks_party_stage_with_breathing_badge(qapp, store, tmp_path):
    """成长档案名单：名单内学生显示党员阶段徽章并订阅共享呼吸时钟。"""
    from core.archival import Archive, StudentArchive, archive_key
    from core.user_store import save_user_json
    from ui.pages.analysis_page import ARCHIVE_FILE
    from ui.pages.archive_page import _ROLE_PARTY_STAGE, ArchivePage
    from ui.pages.profile_shared import _ROLE_ID

    _seed_roster(store)
    key = archive_key("30003", "党员丙")
    archive = Archive(students={
        key: StudentArchive(key=key, student="党员丙", roster_id="30003"),
    })
    save_user_json(store, USER, ARCHIVE_FILE, archive.to_dict())

    page = ArchivePage(store)
    page.resize(900, 700)
    page.show()
    page.set_user(USER)
    qapp.processEvents()
    try:
        # ★ 档案页本来就会把学生主档并入名单（AGENTS §37），因此按学号取行，
        #   不能用「第一个有阶段的行」——那会先命中 30001（团员）。
        item = next(
            page._list.item(i)  # noqa: SLF001
            for i in range(page._list.count())  # noqa: SLF001
            if page._list.item(i).data(_ROLE_ID) == "30003"  # noqa: SLF001
        )
        assert item.text() == "党员丙（30003）"
        assert item.data(_ROLE_PARTY_STAGE) == "中共党员"
        assert page._party_ticker.bound  # noqa: SLF001 - 共享低频时钟已订阅

        # 主档并入后名单共 4 名学生，其中已标记阶段的是 30001 / 30002 / 30003；
        # 班级分组标题与未标记的 30004 不带阶段标识。
        marked = []
        for i in range(page._list.count()):  # noqa: SLF001
            row_item = page._list.item(i)  # noqa: SLF001
            if row_item.data(Qt.ItemDataRole.UserRole + 40):  # 班级分组标题
                continue
            stage = row_item.data(_ROLE_PARTY_STAGE)
            if stage:
                marked.append((row_item.text(), stage))
        assert marked == [
            ("团员甲（30001）", "团员"),
            ("积极乙（30002）", "入党积极分子"),
            ("党员丙（30003）", "中共党员"),
        ]

        # 量像素：列表 viewport 里必须出现红底金字徽章的红底
        pixmap = page._list.viewport().grab()  # noqa: SLF001
        image = pixmap.toImage()
        assert _count_color_in_image(image, COLOR_PARTY_BADGE_BG) > 0, (
            "档案名单没有画出红底金字阶段徽章"
        )
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_archive_unmarked_student_has_zero_party_red(qapp, store):
    """未标记学生零标识：档案名单里不得出现党员红底徽章像素。"""
    from core.archival import Archive, StudentArchive, archive_key
    from core.user_store import save_user_json
    from ui.pages.analysis_page import ARCHIVE_FILE
    from ui.pages.archive_page import _ROLE_PARTY_STAGE, ArchivePage
    from ui.pages.profile_shared import _ROLE_ID

    StudentStore(store=store, username=USER).add("30004", "未标记丁", "软件2302")
    key = archive_key("30004", "未标记丁")
    archive = Archive(
        students={key: StudentArchive(key=key, student="未标记丁", roster_id="30004")}
    )
    save_user_json(store, USER, ARCHIVE_FILE, archive.to_dict())

    page = ArchivePage(store)
    page.resize(900, 700)
    page.show()
    page.set_user(USER)
    qapp.processEvents()
    try:
        item = next(
            page._list.item(i)  # noqa: SLF001
            for i in range(page._list.count())  # noqa: SLF001
            if page._list.item(i).data(_ROLE_ID) == "30004"  # noqa: SLF001
        )
        assert item.data(_ROLE_PARTY_STAGE) in (None, "")
        image = page._list.viewport().grab().toImage()  # noqa: SLF001
        assert image.width() > 0 and image.height() > 0
        assert _count_color_in_image(image, COLOR_PARTY_BADGE_BG) == 0, (
            "未标记学生不应出现党员红底徽章"
        )
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 静态规则
# --------------------------------------------------------------------------- #
def test_party_page_static_source_rules():
    source = Path(inspect.getsourcefile(party_module)).read_text(encoding="utf-8")
    tree = ast.parse(source)

    # 阶段名单只允许经 core.party 读写；学生主档仅可经 core.database.StudentStore
    # 读取（否则未标记学生永远进不了名单）。存储实现 / 网络一律禁止。
    forbidden_prefixes = (
        "core.crypto_store",
        "core.user_store",
        "core.sensitive_vault",
        "sqlite3",
        "urllib",
        "requests",
        "httpx",
    )
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith(forbidden_prefixes), f"党员发展页禁止导入 {alias.name}"
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith(forbidden_prefixes), f"党员发展页禁止导入 {node.module}"

    assert "from core.party import" in source
    for symbol in (
        "set_party_stage_bulk",
        "clear_party_stage_bulk",
        "party_counts",
        "party_year_options",
    ):
        assert symbol in source, f"党员发展页必须复用 core.party 的 {symbol}"
    assert "StudentStore" in source, "未标记学生必须能从学生主档选出来"
    assert "from ui.widgets.party_badge import" in source
    assert "PartyGlowTicker" in source
    # 文档字符串里会提到「不挂 QGraphicsOpacityEffect」是规矩，不算违规；
    # 这里只看真实代码引用（Name / Attribute），命中即 FAIL。
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "QGraphicsOpacityEffect":
            raise AssertionError("党员发展页不许引用 QGraphicsOpacityEffect")
        if isinstance(node, ast.Attribute) and node.attr in (
            "graphicsEffect",
            "setGraphicsEffect",
        ):
            raise AssertionError(f"党员发展页不许调用 {node.attr}")
    assert re.findall(r"#[0-9A-Fa-f]{6}\b", source) == [], "party_page.py 不应硬编码色值，请从 ui.tokens 读取"


# --------------------------------------------------------------------------- #
# 主窗联动：切页 / 最大化 / 悬停零抖动
# --------------------------------------------------------------------------- #
def test_main_window_nav_party_page_switch_maximize_and_hover_zero_jitter(qapp, tmp_path):
    qss_path = Path("ui/styles.qss")
    prev_qss = qapp.styleSheet()
    if qss_path.exists():
        qapp.setStyleSheet(qss_path.read_text(encoding="utf-8"))

    win = MainWindow(root=str(tmp_path))
    win.resize(1280, 820)
    win.show()
    for _ in range(6):
        qapp.processEvents()

    try:
        assert win.nav_count == len(NAV_ITEMS)
        assert win._stack.widget(WORKBENCH_PAGE_INDEX) is win.workbench_page
        assert win._stack.widget(ARCHIVE_PAGE_INDEX) is win.archive_page
        assert win._stack.widget(PARTY_PAGE_INDEX) is win.party_page
        assert win._stack.widget(MENTOR_PAGE_INDEX) is win.mentor_page
        assert win._stack.widget(MODELS_PAGE_INDEX) is win.model_center_page
        assert win._stack.widget(SETTINGS_PAGE_INDEX) is win.settings_page
        assert win._stack.widget(ACCOUNT_PAGE_INDEX) is win.account_page
        assert win._nav_buttons[PARTY_PAGE_INDEX].text() == "☆  党员发展"

        QTest.mouseClick(win._nav_buttons[PARTY_PAGE_INDEX], Qt.MouseButton.LeftButton)
        QTest.qWait(450)
        assert win._stack.currentWidget() is win.party_page
        assert win._nav_buttons[PARTY_PAGE_INDEX].isChecked()
        assert win._top_page_label.text() == "党员发展"
        assert not win.switching

        assert win.root_frame.property("tlMaximized") in (None, False, "false")
        toggle_maximize(win)
        QTest.qWait(80)
        qapp.processEvents()
        assert win.root_frame.property("tlMaximized") == "true"
        assert win._sidebar.property("tlMaximized") == "true"
        assert win._topbar.property("tlMaximized") == "true"

        toggle_maximize(win)
        QTest.qWait(80)
        qapp.processEvents()
        assert win.root_frame.property("tlMaximized") == "false"
        assert win._sidebar.property("tlMaximized") == "false"
        assert win._topbar.property("tlMaximized") == "false"

        def _snapshot(root_w: QWidget) -> dict[int, tuple[str, tuple[int, int, int, int]]]:
            snap: dict[int, tuple[str, tuple[int, int, int, int]]] = {}
            for child in root_w.findChildren(QWidget):
                if child.isVisible() and child.width() > 0 and child.height() > 0:
                    snap[id(child)] = (
                        f"{type(child).__name__}#{child.objectName()}",
                        child.geometry().getRect(),
                    )
            return snap

        targets: list[QWidget] = [*win._nav_buttons, *win.party_page.stage_tabs]
        roster_panel = win.party_page.findChild(QWidget, "PartyRosterPanel")
        if roster_panel is not None:
            targets.append(roster_panel)

        sync_calls = 0
        orig_sync = RevealHighlightFilter._sync_geometry

        def _counted_sync(self_filter):
            nonlocal sync_calls
            sync_calls += 1
            return orig_sync(self_filter)

        RevealHighlightFilter._sync_geometry = _counted_sync  # type: ignore[method-assign]
        try:
            baseline = _snapshot(win)
            changes: list[str] = []
            for target in targets:
                if not target.isVisible():
                    continue
                center = target.rect().center()
                for offset in (QPoint(-12, -6), QPoint(0, 0), QPoint(12, 6)):
                    pt = center + offset
                    if target.rect().contains(pt):
                        QTest.mouseMove(target, pt)
                        qapp.processEvents()
                        cur = _snapshot(win)
                        for wid, (name, rect) in cur.items():
                            if wid in baseline and baseline[wid][1] != rect:
                                changes.append(f"{name}: {baseline[wid][1]} -> {rect}")
                        baseline = cur
        finally:
            RevealHighlightFilter._sync_geometry = orig_sync  # type: ignore[method-assign]

        assert sync_calls == 0, f"党员发展页悬停扫描触发了 _sync_geometry ({sync_calls} 次)"
        assert changes == [], "党员发展页悬停扫描检测到控件抖动：\n" + "\n".join(changes[:10])
    finally:
        win.close()
        win.deleteLater()
        qapp.setStyleSheet(prev_qss)
        qapp.processEvents()
