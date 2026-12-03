"""智育分析页表头一键点击排序与索引映射回归测试（任务 #58）。"""

from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QPushButton

from core.calculator import CalculationScope
from ui.flags import LEVEL_DANGER, LEVEL_WARNING, StudentFlag
from ui.pages.analysis_page import (
    ACTION_COLUMN,
    COLUMN_TITLES,
    FIRST_SCOPE_COLUMN,
    FLAG_COLUMN,
    ID_COLUMN,
    NAME_COLUMN,
    SCOPE_COLUMNS,
    AnalysisPage,
    TableRow,
)


def _app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _scope_col(scope: CalculationScope) -> int:
    for offset, (_key, _title, item_scope) in enumerate(SCOPE_COLUMNS):
        if item_scope is scope:
            return FIRST_SCOPE_COLUMN + offset
    raise KeyError(scope)


def _make_sample_page() -> AnalysisPage:
    _app()
    page = AnalysisPage()
    page._parsed = SimpleNamespace(
        courses=[], valid_rows=[], invalid_rows=[], total_credit=10.0
    )
    page._source = "test_scores.xlsx"
    # 故意设置乱序、同分、空学号、空均分以及跨口径排名反转数据
    page._rows = [
        TableRow(index=0, student="周敏", student_id="2023010"),
        TableRow(index=1, student="张伟", student_id="2023002"),
        TableRow(index=2, student="李四", student_id=""),
        TableRow(index=3, student="王芳", student_id="2023001"),
        TableRow(index=4, student="陈晨", student_id="2023005"),
    ]
    req_lim_scores = [85.0, 92.0, None, 92.0, 76.0]
    all_scores = [91.0, 80.0, None, 88.0, 95.0]
    req_scores = [84.0, 90.0, None, 93.0, 74.0]
    page._results = {
        CalculationScope.REQUIRED_LIMITED: [
            SimpleNamespace(weighted_average=s, total_credit=8.0, weighted_sum=(s or 0.0) * 8.0)
            for s in req_lim_scores
        ],
        CalculationScope.ALL: [
            SimpleNamespace(weighted_average=s, total_credit=10.0, weighted_sum=(s or 0.0) * 10.0)
            for s in all_scores
        ],
        CalculationScope.REQUIRED_ONLY: [
            SimpleNamespace(weighted_average=s, total_credit=6.0, weighted_sum=(s or 0.0) * 6.0)
            for s in req_scores
        ],
    }
    page._flags = {
        CalculationScope.REQUIRED_LIMITED: [
            StudentFlag(student="周敏", level="", reasons=[]),
            StudentFlag(student="张伟", level=LEVEL_WARNING, reasons=["需核对课程类别"]),
            StudentFlag(student="李四", level="", reasons=[]),
            StudentFlag(student="王芳", level=LEVEL_DANGER, reasons=["挂科 1 门"]),
            StudentFlag(student="陈晨", level="", reasons=[]),
        ],
        CalculationScope.ALL: [
            StudentFlag(student="周敏", level=LEVEL_DANGER, reasons=["选修缺考 1 门"]),
            StudentFlag(student="张伟", level=LEVEL_WARNING, reasons=["需核对课程类别"]),
            StudentFlag(student="李四", level="", reasons=[]),
            StudentFlag(student="王芳", level="", reasons=[]),
            StudentFlag(student="陈晨", level="", reasons=[]),
        ],
        CalculationScope.REQUIRED_ONLY: [
            StudentFlag(student=r.student, level="", reasons=[]) for r in page._rows
        ],
    }
    page._reset_sort_state()
    page._fill_table()
    return page


def _click_header(page: AnalysisPage, column: int) -> None:
    page._table.horizontalHeader().sectionClicked.emit(column)
    _app().processEvents()


def test_sorting_disabled_and_three_state_cycle_on_columns() -> None:
    page = _make_sample_page()
    try:
        header = page._table.horizontalHeader()
        assert not page._table.isSortingEnabled()
        assert page.view_order() == [0, 1, 2, 3, 4]
        assert not header.isSortIndicatorShown()
        assert [
            page._table.horizontalHeaderItem(c).text()
            for c in range(len(COLUMN_TITLES))
        ] == list(COLUMN_TITLES)

        # 1. 点击「姓名」：升序 -> 降序 -> 默认序
        _click_header(page, NAME_COLUMN)
        assert not page._table.isSortingEnabled()
        assert not header.isSortIndicatorShown()
        assert page.sort_state() == ("name", Qt.SortOrder.AscendingOrder)
        assert page._table.horizontalHeaderItem(NAME_COLUMN).text() == f"{COLUMN_TITLES[NAME_COLUMN]} ↑"
        names_asc = [page._table.item(r, NAME_COLUMN).text() for r in range(5)]
        assert names_asc == sorted(["周敏", "张伟", "李四", "王芳", "陈晨"], key=lambda s: (s.casefold(), s))

        _click_header(page, NAME_COLUMN)
        assert not header.isSortIndicatorShown()
        assert page.sort_state() == ("name", Qt.SortOrder.DescendingOrder)
        assert page._table.horizontalHeaderItem(NAME_COLUMN).text() == f"{COLUMN_TITLES[NAME_COLUMN]} ↓"
        names_desc = [page._table.item(r, NAME_COLUMN).text() for r in range(5)]
        assert names_desc == sorted(["周敏", "张伟", "李四", "王芳", "陈晨"], key=lambda s: (s.casefold(), s), reverse=True)

        _click_header(page, NAME_COLUMN)
        assert not header.isSortIndicatorShown()
        assert page.sort_state() == (None, None)
        assert page.view_order() == [0, 1, 2, 3, 4]
        assert page._table.horizontalHeaderItem(NAME_COLUMN).text() == COLUMN_TITLES[NAME_COLUMN]

        # 2. 点击「操作」列不触发排序
        _click_header(page, ACTION_COLUMN)
        assert page.sort_state() == (None, None)
        assert page.view_order() == [0, 1, 2, 3, 4]
        assert not header.isSortIndicatorShown()
    finally:
        page.close()


def test_empty_values_stay_at_bottom_and_ties_preserve_orig_idx() -> None:
    page = _make_sample_page()
    try:
        # 学号列：李四(index=2) 学号为空，升/降序都必须排底
        _click_header(page, ID_COLUMN)
        assert page.view_order() == [3, 1, 4, 0, 2]
        assert page._table.item(4, ID_COLUMN).text() == "—"

        _click_header(page, ID_COLUMN)
        assert page.view_order() == [0, 4, 1, 3, 2]
        assert page._table.item(4, ID_COLUMN).text() == "—"

        # 当前口径（必修+限选）加权均分列：
        # index 1(张伟)=92.0, index 3(王芳)=92.0, index 0(周敏)=85.0, index 4(陈晨)=76.0, index 2(李四)=None
        score_col = _scope_col(CalculationScope.REQUIRED_LIMITED)
        _click_header(page, score_col)
        # 升序：76.0(4), 85.0(0), 92.0(1, 3 保持原序), None(2 排底)
        assert page.view_order() == [4, 0, 1, 3, 2]
        assert page._table.item(4, score_col).text() == "—"

        _click_header(page, score_col)
        # 降序：92.0(1, 3 仍保持原序), 85.0(0), 76.0(4), None(2 排底)
        assert page.view_order() == [1, 3, 0, 4, 2]
        assert page._table.item(4, score_col).text() == "—"

        # 红标原因（状态）列：无预警(0, 2, 4) 升/降序均排底且维持原序
        _click_header(page, FLAG_COLUMN)
        # 升序：黄标(1) -> 红标(3) -> 无预警(0, 2, 4)
        assert page.view_order() == [1, 3, 0, 2, 4]

        _click_header(page, FLAG_COLUMN)
        # 降序：红标(3) -> 黄标(1) -> 无预警(0, 2, 4)
        assert page.view_order() == [3, 1, 0, 2, 4]
    finally:
        page.close()


def test_scope_switch_reorders_score_and_flag_and_keeps_selection_and_export() -> None:
    page = _make_sample_page()
    try:
        before_export = page.export_records()
        before_roster = [r.key for r in page.roster()]

        # 在默认口径（必修+限选）按均分升序 -> 降序
        req_lim_col = _scope_col(CalculationScope.REQUIRED_LIMITED)
        _click_header(page, req_lim_col)
        _click_header(page, req_lim_col)
        assert page.view_order() == [1, 3, 0, 4, 2]

        # 选中当前视觉第 3 行（陈晨，orig_idx=4）
        page._table.selectRow(3)
        _app().processEvents()
        assert page.current_payload()["student_id"] == "2023005"
        assert "陈晨" in page._detail.text()

        # 切换到「全部」口径：陈晨 95.0 跃居第 1，周敏 91.0，王芳 88.0，张伟 80.0，李四 None
        page._filter_buttons[CalculationScope.ALL].click()
        _app().processEvents()

        all_col = _scope_col(CalculationScope.ALL)
        header = page._table.horizontalHeader()
        assert page.view_order() == [4, 0, 3, 1, 2]
        assert not header.isSortIndicatorShown()
        assert page.sort_state() == ("score", Qt.SortOrder.DescendingOrder)
        assert page._table.horizontalHeaderItem(all_col).text() == f"{COLUMN_TITLES[all_col]} ↓"
        assert page._table.horizontalHeaderItem(req_lim_col).text() == COLUMN_TITLES[req_lim_col]
        # 选中状态仍牢牢跟着陈晨（新视觉第 0 行）
        assert page.current_payload()["student_id"] == "2023005"
        assert "陈晨" in page._detail.text()

        # 再点击一次当前可见口径表头应回到默认序
        _click_header(page, all_col)
        assert page.view_order() == [0, 1, 2, 3, 4]
        assert page.sort_state() == (None, None)
        assert not header.isSortIndicatorShown()
        assert page._table.horizontalHeaderItem(all_col).text() == COLUMN_TITLES[all_col]

        # 切换到按状态排序后再切回必修+限选，红标和顺序同步更新
        _click_header(page, FLAG_COLUMN)  # 升序：ALL 下为 张伟(1,黄) -> 周敏(0,红) -> 2,3,4
        assert page.view_order() == [1, 0, 2, 3, 4]
        page._filter_buttons[CalculationScope.REQUIRED_LIMITED].click()
        _app().processEvents()
        assert page.view_order() == [1, 3, 0, 2, 4]

        # 原有导出顺序与 roster 顺序绝不受页面排序影响
        assert page.export_records() == before_export
        assert [r.key for r in page.roster()] == before_roster
    finally:
        page.close()


def test_sorted_row_buttons_double_click_and_detail_stay_aligned() -> None:
    page = _make_sample_page()
    try:
        # 按姓名升序：[周敏(0), 张伟(1), 李四(2), 王芳(3), 陈晨(4)]
        # 按学号升序：[王芳(3), 张伟(1), 陈晨(4), 周敏(0), 李四(2)]
        _click_header(page, ID_COLUMN)
        expected_orig = [3, 1, 4, 0, 2]
        assert page.view_order() == expected_orig

        emitted: list[dict] = []
        page.student_selected.connect(emitted.append)

        for view_row, orig_idx in enumerate(expected_orig):
            row_obj = page._rows[orig_idx]
            # 行选中 -> 详情联动
            page._table.selectRow(view_row)
            _app().processEvents()
            assert f"【{row_obj.label}】" in page._detail.text()
            assert page.current_payload()["index"] == orig_idx

            # 操作列按钮点击 -> 信号载荷准确命中 orig_idx
            holder = page._table.cellWidget(view_row, ACTION_COLUMN)
            assert holder is not None
            btn = holder.findChild(QPushButton)
            assert btn is not None
            btn.click()
            assert emitted[-1]["index"] == orig_idx
            assert emitted[-1]["student"] == row_obj.student
            assert emitted[-1]["student_id"] == row_obj.student_id

            # 双击该视觉行 -> 信号载荷准确命中 orig_idx
            model_index = page._table.model().index(view_row, NAME_COLUMN)
            page._table.doubleClicked.emit(model_index)
            assert emitted[-1]["index"] == orig_idx
            assert emitted[-1]["student"] == row_obj.student
    finally:
        page.close()
