"""v2.2.0 党建多支部工作区与跨页联动（F3）全量回归测试。

覆盖：
* 侧栏「党员发展」位置、纯单色符号及页面索引推导；
* 外层 ``QStackedWidget`` 页 0（无支部空态居中红底金字高光呼吸卡，隐藏导航/时间轴/名册）
  与旧版未迁入记录引导文案；
* 接入 F2 ``PartyBranchImportDialog`` 与 ``create_branches_and_migrate``：
  提交失败保留粘贴文本与勾选状态且不刷新导航，仅成功后切入页 1 并刷新；
* 页 1 多支部工作区：顶部自适应支部导航栏（``elidedText`` 超长省略 + 完整 ``org_path``
  toolTip + 切支部清跨支部选中与勾选）、五阶段 ``QPainter`` 交互时间轴（热区
  ``>= 44×56px``，点击直跳对应阶段名册与批量设立区）、实时本地搜索（含清空）；
* 表格列下标由 ``COLUMN_TITLES`` 推导、行首勾选列即点即选、蓝色呼吸描边、
  阶段列红底金字徽章、四道批量校验与单行回填；
* ``archive_page.py`` 悬浮提示与 ``student_overview.py`` 抬头接入
  ``student_party_memberships``（单/多支部与旧主档只读兼容 + ``roster_changed`` 联动）；
* 静态红线（零 ``QGraphicsOpacityEffect`` / ``QGraphicsDropShadowEffect``、
  零硬编码色值、零 Markdown / emoji / 激活 / 版本号字面量）、主窗切页/最大化/悬停
  零抖动，以及 150% DPI 子进程几何零裁切验收。
"""

from __future__ import annotations

import ast
import inspect
import os
import re
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QDate, QEvent, QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QFontMetrics, QMouseEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QLabel,
    QMessageBox,
    QPushButton,
    QStyledItemDelegate,
    QWidget,
)

from core.archival import Archive, StudentArchive, archive_key
from core.crypto_store import CryptoStore
from core.database import StudentStore
from core.party import (
    PARTY_STAGES,
    create_branches_and_migrate,
    create_party_branches,
    load_party_roster,
    party_counts,
    set_party_stage,
    set_party_stage_bulk,
    student_party_memberships,
)
from core.user_store import save_user_json
from ui.dialogs.party_branch_import_dialog import PartyBranchImportDialog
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
from ui.materials import RevealHighlightFilter, reset_materials_runtime_for_tests
from ui.pages import PartyPage
from ui.pages import archive_page as archive_module
from ui.pages import party_page as party_module
from ui.pages import student_overview as overview_module
from ui.pages.analysis_page import ARCHIVE_FILE
from ui.pages.archive_page import _ROLE_PARTY_STAGE, ArchivePage
from ui.pages.party_page import (
    ALL_STAGE_KEY,
    ALL_STAGE_LABEL,
    COLUMN_TITLES,
    PARTY_EMPTY_HINT,
    PARTY_SEARCH_EMPTY_HINT,
    PARTY_STAGE_EMPTY_HINT,
    SELECT_COLUMN,
    STAGE_COLUMN,
    _PartyStageCellDelegate,
)
from ui.pages.profile_shared import _ROLE_ID
from ui.pages.student_overview import StudentOverviewPage
from ui.tokens import COLOR_PARTY_BADGE_BG, COLOR_PARTY_BADGE_TEXT, PARTY_EMPTY_CARD_SIZE
from ui.widgets.date_input import ThemedDateEdit
from ui.widgets.party_timeline import (
    PARTY_TIMELINE_MIN_NODE_HEIGHT,
    PARTY_TIMELINE_MIN_NODE_WIDTH,
)

USER = "合成党员账号"
PASSWORD = "Synthetic-party-ui-202!"
REPO_ROOT = Path(__file__).resolve().parents[1]
_VERSION_LITERAL_RE = re.compile(r"^v?\d+\.\d+(?:\.\d+)*$")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _reset_materials(tmp_path, monkeypatch):
    monkeypatch.setenv("TL_UI_STATE", str(tmp_path / "ui_state.ini"))
    reset_materials_runtime_for_tests()
    yield
    reset_materials_runtime_for_tests()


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


_ALLOWED_SIDEBAR_SYMBOLS = frozenset({"☆"})


def _has_emoji(text: str, *, allow_sidebar_symbols: bool = False) -> bool:
    for ch in text:
        if allow_sidebar_symbols and ch in _ALLOWED_SIDEBAR_SYMBOLS:
            continue
        code = ord(ch)
        if code >= 0x1F000 or code in (0xFE0F, 0x200D) or (0x2600 <= code <= 0x27BF):
            return True
    return False


def _seed_students(store: CryptoStore) -> StudentStore:
    roster = StudentStore(store=store, username=USER)
    roster.add("30001", "团员甲", "软件2301")
    roster.add("30002", "积极乙", "软件2301")
    roster.add("30003", "党员丙", "软件2302")
    roster.add("30004", "未标记丁", "软件2302")
    return roster


def _seed_multi_branch_workspace(store: CryptoStore) -> tuple[str, str]:
    """创建两个党支部并在第一个支部标记三名学生（30004 留作未标记）。"""
    _seed_students(store)
    branch_ids = create_party_branches(
        store,
        USER,
        [
            {
                "name": "计算机科学与技术本科生第一超长名称党支部",
                "org_path": "人工智能与信息工程学院党委 / 本科生党总支",
                "parent_org": "本科生党总支",
            },
            {
                "name": "软件工程本科生党支部",
                "org_path": "人工智能与信息工程学院党委 / 本科生党总支",
                "parent_org": "本科生党总支",
            },
        ],
    )
    first_id, second_id = branch_ids
    set_party_stage_bulk(
        store,
        USER,
        ["30001"],
        "团员",
        year="2025-2026",
        branch_id=first_id,
    )
    set_party_stage_bulk(
        store,
        USER,
        ["30002"],
        "入党积极分子",
        year="2025-2026",
        since="2025-03-01",
        note="联系人王老师",
        branch_id=first_id,
    )
    set_party_stage_bulk(
        store,
        USER,
        ["30003"],
        "中共党员",
        year="2025-2026",
        since="2025-05-04",
        branch_id=first_id,
    )
    return first_id, second_id


def _open_page(qapp, store, size=(1200, 920)) -> PartyPage:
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
# 1. 侧栏导航、外层页 0 空态与旧记录引导
# --------------------------------------------------------------------------- #
def test_nav_items_party_position_symbol_and_derived_indices():
    keys = [key for key, _label in NAV_ITEMS]
    assert keys.index("party") == keys.index("archive") + 1
    party_label = dict(NAV_ITEMS)["party"]
    assert party_label == "☆  党员发展"
    assert not _has_emoji(party_label, allow_sidebar_symbols=True)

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


def test_party_page_empty_workspace_shows_hero_card_and_hides_workspace(qapp, store):
    """页 0：无支部时隐藏导航/时间轴/名册，居中展示红底金字高光呼吸悬浮卡。"""
    page = PartyPage(store)
    page.resize(1100, 800)
    page.show()
    qapp.processEvents()
    try:
        # 1. 未登录与无支部均直切页 0 空态
        assert page.is_empty_workspace
        assert page._outer_stack.currentIndex() == 0  # noqa: SLF001
        assert page.empty_card.isVisible()
        assert page.empty_card.sizeHint() == QSize(*PARTY_EMPTY_CARD_SIZE)
        assert not page._workspace_page.isVisibleTo(page)  # noqa: SLF001
        assert not page.timeline.isVisibleTo(page)
        assert not page._branch_nav_host.isVisibleTo(page)  # noqa: SLF001
        assert page.branches == ()

        # 2. 登录后无支部但有旧版数据：仍保持页 0，并提示可一并迁入旧记录
        _seed_students(store)
        set_party_stage(store, USER, "30001", "团员")
        page.set_user(USER)
        qapp.processEvents()
        assert page.is_empty_workspace
        assert page.empty_card.isVisible()
        assert not page._workspace_page.isVisibleTo(page)  # noqa: SLF001
        assert "1 条旧版党建记录" in page.empty_card.subtitle
        assert "迁入" in page.empty_card.action_text
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 2. 接入 F2 弹窗与原子建支部/迁入（失败保留可重试，仅成功后刷导航）
# --------------------------------------------------------------------------- #
def test_party_page_import_dialog_failure_preserves_state_and_success_switches_to_workspace(
    qapp, store, monkeypatch
):
    _seed_students(store)
    set_party_stage(store, USER, "30001", "团员", year="2025-2026")
    set_party_stage(store, USER, "30003", "中共党员", year="2024-2025", since="2024-06-01")

    page = _open_page(qapp, store)
    assert page.is_empty_workspace

    raw_text = (
        "计算机学院党委\n"
        "├── 本科生第一党支部\n"
        "└── 研究生党支部\n"
    )
    spy = QSignalSpy(page.roster_changed)
    try:
        # 1. 提交回调抛异常：弹窗不关闭、保留粘贴文本与勾选状态，页 0 导航不刷新
        def _failing_submit(*_args, **_kwargs):
            raise RuntimeError("模拟磁盘写入失败")

        monkeypatch.setattr(party_module, "create_branches_and_migrate", _failing_submit)
        dlg = page.create_import_dialog(initial_text=raw_text)
        dlg.show()
        qapp.processEvents()
        assert len(dlg.checked_drafts()) == 2
        assert dlg.submit() is False
        assert dlg.isVisible()
        assert dlg.raw_text() == raw_text
        assert len(dlg.checked_drafts()) == 2
        assert "模拟磁盘写入失败" in dlg._error_label.text()  # noqa: SLF001
        assert page.is_empty_workspace
        assert page.branches == ()
        dlg.close()
        dlg.deleteLater()
        qapp.processEvents()

        # 2. 恢复真实提交并从空态卡点击弹出对话框，完成建支部 + 历史迁入
        monkeypatch.setattr(
            party_module,
            "create_branches_and_migrate",
            create_branches_and_migrate,
        )

        def _drive_dialog(self_dlg):
            self_dlg.set_raw_text(raw_text, parse_now=True)
            target_draft = self_dlg.checked_drafts()[0]
            idx = self_dlg._legacy_combo.findData(target_draft.temp_id)  # noqa: SLF001
            assert idx >= 0
            self_dlg._legacy_combo.setCurrentIndex(idx)  # noqa: SLF001
            assert self_dlg.submit() is True
            return int(self_dlg.result())

        monkeypatch.setattr(PartyBranchImportDialog, "exec", _drive_dialog)
        QTest.mouseClick(page.empty_card, Qt.MouseButton.LeftButton)
        qapp.processEvents()

        assert not page.is_empty_workspace
        assert page._outer_stack.currentIndex() == 1  # noqa: SLF001
        assert len(page.branches) == 2
        assert [b.name for b in page.branches] == ["本科生第一党支部", "研究生党支部"]
        assert page.current_branch is not None
        assert page.current_branch.name == "本科生第一党支部"
        assert spy.count() == 1
        assert not page._legacy_banner.isVisible()  # noqa: SLF001
        assert page.timeline.counts["团员"] == 1
        assert page.timeline.counts["中共党员"] == 1
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 3. 多支部导航（elidedText + org_path tooltip + 切支部清选中）、时间轴与搜索
# --------------------------------------------------------------------------- #
def test_party_page_branch_navigation_elided_tooltip_and_cross_branch_isolation(qapp, store):
    first_id, second_id = _seed_multi_branch_workspace(store)
    page = _open_page(qapp, store, size=(1080, 880))
    try:
        assert not page.is_empty_workspace
        assert len(page.branch_buttons) == 2
        first_btn, second_btn = page.branch_buttons
        assert first_btn.isChecked()
        assert not second_btn.isChecked()

        # 超长支部名触发 elidedText，完整 org_path 与支部名落在 toolTip
        assert first_btn.shown_text != first_btn.full_name
        assert first_btn.shown_text.endswith("…")
        assert "人工智能与信息工程学院党委 / 本科生党总支" in first_btn.toolTip()
        assert first_btn.full_name in first_btn.toolTip()
        assert "人工智能与信息工程学院党委 / 本科生党总支" in page._branch_org_label.toolTip()  # noqa: SLF001

        # 第一个支部名册选中并勾选 30001
        row_30001 = _data_row_index(page, 0, "30001")
        table_0 = page.stage_pages[0].table
        rect = table_0.visualItemRect(table_0.item(row_30001, SELECT_COLUMN))
        QTest.mouseClick(table_0.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        qapp.processEvents()
        assert page.stage_pages[0].selected_sids() == ["30001"]
        assert page._selection_note.text() == "已选 1 人"  # noqa: SLF001

        # 切换到第二个支部：跨支部选中与勾选必须清空，且统计与名册严格隔离
        QTest.mouseClick(second_btn, Qt.MouseButton.LeftButton)
        qapp.processEvents()
        assert page.current_branch_id == second_id
        assert second_btn.isChecked()
        assert not first_btn.isChecked()
        assert page.stage_pages[0].selected_sids() == []
        assert page._selection_note.text() == "已选 0 人"  # noqa: SLF001
        for r in range(table_0.rowCount()):
            if page.stage_pages[0].row_sid(r):
                assert table_0.item(r, SELECT_COLUMN).checkState() == Qt.CheckState.Unchecked
        assert all(v == 0 for v in page.timeline.counts.values())
        assert all(m.stage == "" for m in page.members)

        # 在第二个支部设立 30004 为发展对象，绝不影响第一个支部
        page.stage_pages[0].select_sids({"30004"})
        qapp.processEvents()
        year_idx = page._year_select.findData("2025-2026")  # noqa: SLF001
        page._year_select.setCurrentIndex(year_idx)  # noqa: SLF001
        page._stage_select.setCurrentText("发展对象")  # noqa: SLF001
        page._since_edit.setDate(QDate(2025, 4, 2))  # noqa: SLF001
        page._save_button.click()  # noqa: SLF001
        qapp.processEvents()

        assert [m.student_id for m in load_party_roster(store, USER, branch_id=second_id)] == ["30004"]
        assert [m.student_id for m in load_party_roster(store, USER, branch_id=first_id)] == [
            "30001",
            "30002",
            "30003",
        ]
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_timeline_interaction_and_all_roster_switch(qapp, store):
    _seed_multi_branch_workspace(store)
    page = _open_page(qapp, store)
    try:
        # 1. 时间轴热区与计数
        rects = page.timeline.node_rects()
        assert tuple(rects.keys()) == PARTY_STAGES
        for rect in rects.values():
            assert rect.width() >= PARTY_TIMELINE_MIN_NODE_WIDTH
            assert rect.height() >= PARTY_TIMELINE_MIN_NODE_HEIGHT
        assert page.timeline.counts == {
            "团员": 1,
            "入党积极分子": 1,
            "发展对象": 0,
            "预备党员": 0,
            "中共党员": 1,
        }
        assert len(page.stage_pages) == 6
        assert page.active_stage == ALL_STAGE_KEY
        assert [row.sid for row in page.members] == ["30001", "30002", "30003", "30004"]

        # 2. 列头来自唯一真源 COLUMN_TITLES
        all_page = page.stage_pages[0]
        assert [
            all_page.table.horizontalHeaderItem(i).text()
            for i in range(len(COLUMN_TITLES))
        ] == list(COLUMN_TITLES)
        assert all_page.table.verticalHeader().defaultSectionSize() >= 34
        badge_font = all_page.table.font()
        badge_font.setBold(True)
        assert (
            all_page.table.columnWidth(STAGE_COLUMN)
            >= QFontMetrics(badge_font).horizontalAdvance("入党积极分子") + 30
        )

        # 3. 点击时间轴「团员」节点 → 直跳对应阶段表格并同步批量设立下拉框
        center_tuan = page.timeline.node_rect("团员").center().toPoint()
        QTest.mouseClick(page.timeline, Qt.MouseButton.LeftButton, pos=center_tuan)
        qapp.processEvents()
        assert page.timeline.selected_stage == "团员"
        assert page.active_stage == "团员"
        assert not page._all_roster_button.isChecked()  # noqa: SLF001
        assert [row.sid for row in page.members] == ["30001"]
        assert page._stage_select.currentText() == "团员"  # noqa: SLF001

        # 4. 点击空阶段「发展对象」→ 显示中文空状态
        center_dev = page.timeline.node_rect("发展对象").center().toPoint()
        QTest.mouseClick(page.timeline, Qt.MouseButton.LeftButton, pos=center_dev)
        qapp.processEvents()
        empty_page = page.stage_pages[3]
        assert page.active_stage == "发展对象"
        assert empty_page.empty.isVisible()
        assert empty_page.table.isHidden()
        assert PARTY_STAGE_EMPTY_HINT.format(stage="发展对象") in empty_page.empty.text()

        # 5. 再次点击同一节点（toggle off）或点「全部名册」按钮 → 回全部名册
        QTest.mouseClick(page.timeline, Qt.MouseButton.LeftButton, pos=center_dev)
        qapp.processEvents()
        assert page.active_stage == ALL_STAGE_KEY
        assert page.timeline.selected_stage == ""
        assert page._all_roster_button.isChecked()  # noqa: SLF001
        assert [row.sid for row in page.members] == ["30001", "30002", "30003", "30004"]
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_realtime_search_and_clear(qapp, store):
    _seed_multi_branch_workspace(store)
    page = _open_page(qapp, store)
    try:
        # 1. 按备注关键词实时搜索
        page._search_edit.setText("王老师")  # noqa: SLF001
        qapp.processEvents()
        assert [row.sid for row in page.members] == ["30002"]
        assert page._clear_search_button.isEnabled()  # noqa: SLF001
        assert "匹配 1 / 4 人" in page._roster_count.text()  # noqa: SLF001

        # 2. 按不存在关键词 → 显示搜索空态提示
        page._search_edit.setText("不存在的学生关键字")  # noqa: SLF001
        qapp.processEvents()
        assert page.members == ()
        assert page.stage_pages[0].empty.isVisible()
        assert PARTY_SEARCH_EMPTY_HINT.format(query="不存在的学生关键字") in page.stage_pages[0].empty.text()

        # 3. 点「清空搜索」按钮 → 恢复完整名册
        QTest.mouseClick(page._clear_search_button, Qt.MouseButton.LeftButton)  # noqa: SLF001
        qapp.processEvents()
        assert page._search_edit.text() == ""  # noqa: SLF001
        assert not page._clear_search_button.isEnabled()  # noqa: SLF001
        assert [row.sid for row in page.members] == ["30001", "30002", "30003", "30004"]
        assert page.stage_pages[0].table.isVisible()
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 4. 表格选择、蓝色呼吸描边、批量写回与校验
# --------------------------------------------------------------------------- #
def test_party_page_select_all_skips_group_headers(qapp, store):
    _seed_multi_branch_workspace(store)
    page = _open_page(qapp, store)
    try:
        all_page = page.stage_pages[0]
        assert all_page.table.rowCount() == 4 + 2, "两个班级各应有一个分组头行"
        assert all_page.row_sid(0) is None
        assert all_page.table.item(0, 0).text().endswith("2 人")
        assert not (all_page.table.item(0, 0).flags() & Qt.ItemFlag.ItemIsSelectable)

        page._select_all_button.click()  # noqa: SLF001
        qapp.processEvents()
        assert all_page.selected_sids() == ["30001", "30002", "30003", "30004"]
        assert page._selection_note.text() == "已选 4 人"  # noqa: SLF001

        page._clear_selection_button.click()  # noqa: SLF001
        qapp.processEvents()
        assert all_page.selected_sids() == []
        assert page._selection_note.text() == "已选 0 人"  # noqa: SLF001
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_checkbox_multiselect_sync_and_breathing_frame(qapp, store, monkeypatch):
    _seed_multi_branch_workspace(store)
    prev_qss = qapp.styleSheet()
    qss_path = REPO_ROOT / "ui" / "styles.qss"
    if qss_path.exists():
        qapp.setStyleSheet(qss_path.read_text(encoding="utf-8"))
    page = _open_page(qapp, store, size=(1200, 1020))
    roster = page.stage_pages[0]
    table = roster.table
    name_column = COLUMN_TITLES.index("姓名")
    try:
        for sid in ("30002", "30004"):
            row = _data_row_index(page, 0, sid)
            table.scrollToItem(table.item(row, SELECT_COLUMN))
            qapp.processEvents()
            rect = table.visualItemRect(table.item(row, SELECT_COLUMN))
            QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
            qapp.processEvents()
        assert set(roster.selected_sids()) == {"30002", "30004"}
        assert page._selection_note.text() == "已选 2 人"  # noqa: SLF001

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
        assert table.item(row_30001, SELECT_COLUMN).checkState() == Qt.CheckState.Checked

        selected_row = _data_row_index(page, 0, "30002")
        unselected_row = _data_row_index(page, 0, "30003")
        table.scrollToItem(table.item(selected_row, SELECT_COLUMN))
        qapp.processEvents()
        top = table.rowViewportPosition(selected_row)
        strip = QRect(6, top + 1, table.viewport().width() - 12, 5)
        image = table.viewport().grab().toImage()
        selected_hits = _count_blue_border(image, strip)
        control_top = table.rowViewportPosition(unselected_row)
        control_strip = QRect(6, control_top + 1, table.viewport().width() - 12, 5)
        control_hits = _count_blue_border(image, control_strip)
        assert selected_hits > 40
        assert control_hits == 0

        monkeypatch.setattr("ui.widgets.party_badge.is_breathing_enabled", lambda: True)

        def _border_color(phase: float):
            roster.ticker._phase = phase  # noqa: SLF001
            table.viewport().update()
            qapp.processEvents()
            shot = table.viewport().grab().toImage()
            dpr = shot.devicePixelRatio() or 1.0
            return shot.pixelColor(int(shot.width() * 0.5), int((top + 3) * dpr))

        assert _border_color(0.0) != _border_color(1.0)

        header = table.horizontalHeader()
        header_rect = QRect(
            header.sectionViewportPosition(SELECT_COLUMN),
            0,
            header.sectionSize(SELECT_COLUMN),
            header.height(),
        )
        QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=header_rect.center())
        qapp.processEvents()
        assert set(roster.selected_sids()) == {"30001", "30002", "30003", "30004"}
        QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=header_rect.center())
        qapp.processEvents()
        assert roster.selected_sids() == []
    finally:
        page.close()
        page.deleteLater()
        qapp.setStyleSheet(prev_qss)
        qapp.processEvents()


def test_party_page_select_column_double_click_toggles_without_swallowing(qapp, store):
    _seed_multi_branch_workspace(store)
    page = _open_page(qapp, store, size=(1200, 1000))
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

        rect_2 = table.visualItemRect(table.item(row_2, SELECT_COLUMN))
        spy = QSignalSpy(table.row_check_requested)
        dbl_spy = QSignalSpy(table.cellDoubleClicked)
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=rect_2.center())
        QTest.mouseDClick(table.viewport(), Qt.MouseButton.LeftButton, pos=rect_2.center())
        qapp.processEvents()
        assert spy.count() == 2
        assert dbl_spy.count() == 0
        assert set(roster.selected_sids()) == {"30001", "30002"}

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
        assert dbl_spy.count() == 0
        assert roster.selected_sids() == ["30001"]
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_batch_save_writes_branch_stage_year_date(qapp, store):
    first_id, second_id = _seed_multi_branch_workspace(store)
    page = _open_page(qapp, store)
    try:
        page._select_all_button.click()  # noqa: SLF001
        qapp.processEvents()
        year_index = page._year_select.findData("2025-2026")  # noqa: SLF001
        page._year_select.setCurrentIndex(year_index)  # noqa: SLF001
        page._stage_select.setCurrentText("预备党员")  # noqa: SLF001
        page._since_edit.setDate(QDate(2025, 5, 4))  # noqa: SLF001
        page._note_edit.setText("统一发展")  # noqa: SLF001

        spy = QSignalSpy(page.roster_changed)
        page._save_button.click()  # noqa: SLF001
        qapp.processEvents()

        assert spy.count() == 1
        members = load_party_roster(store, USER, branch_id=first_id)
        assert len(members) == 4
        for member in members:
            assert member.stage == "预备党员"
            assert member.year == "2025-2026"
            assert member.since == "2025-05-04"
            assert member.note == "统一发展"
        # 另一个支部完全不受影响
        assert load_party_roster(store, USER, branch_id=second_id) == []
        assert page.timeline.counts["预备党员"] == 4
        assert "已保存" in page._status.text()  # noqa: SLF001
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_batch_validation(qapp, store, message_spy):
    first_id, _second_id = _seed_multi_branch_workspace(store)
    page = _open_page(qapp, store)
    try:
        page._save_button.click()  # noqa: SLF001
        qapp.processEvents()
        assert any("请先在当前页选中" in text for _title, text in message_spy)

        page._select_all_button.click()  # noqa: SLF001
        qapp.processEvents()
        page._save_button.click()  # noqa: SLF001
        qapp.processEvents()
        assert any("请选择学年度" in text for _title, text in message_spy)
        assert dict((m.student_id, m.stage) for m in load_party_roster(store, USER, branch_id=first_id))["30001"] == "团员"

        year_index = page._year_select.findData("2025-2026")  # noqa: SLF001
        page._year_select.setCurrentIndex(year_index)  # noqa: SLF001
        page._stage_select.setCurrentText("发展对象")  # noqa: SLF001
        page._save_button.click()  # noqa: SLF001
        qapp.processEvents()
        assert any("请选择正式确立日期" in text for _title, text in message_spy)

        page._since_edit.setMaximumDate(QDate(2100, 1, 1))  # noqa: SLF001
        page._since_edit.setDate(QDate(2099, 1, 1))  # noqa: SLF001
        page._save_button.click()  # noqa: SLF001
        qapp.processEvents()
        assert any("不能晚于今天" in text for _title, text in message_spy)
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_batch_clear(qapp, store):
    first_id, second_id = _seed_multi_branch_workspace(store)
    set_party_stage_bulk(
        store,
        USER,
        ["30003"],
        "中共党员",
        year="2025-2026",
        since="2025-05-04",
        branch_id=second_id,
    )
    page = _open_page(qapp, store)
    try:
        page.stage_pages[0].select_sids({"30003"})
        qapp.processEvents()
        spy = QSignalSpy(page.roster_changed)
        page._clear_button.click()  # noqa: SLF001
        qapp.processEvents()

        assert spy.count() == 1
        assert [m.student_id for m in load_party_roster(store, USER, branch_id=first_id)] == ["30001", "30002"]
        # 第二个支部的同生记录不被清除
        assert [m.student_id for m in load_party_roster(store, USER, branch_id=second_id)] == ["30003"]
        assert page.timeline.counts["中共党员"] == 0
        assert "已清除" in page._status.text()  # noqa: SLF001
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_single_row_backfill_keeps_existing_note(qapp, store):
    first_id, _ = _seed_multi_branch_workspace(store)
    page = _open_page(qapp, store)
    try:
        row = _data_row_index(page, 0, "30002")
        table = page.stage_pages[0].table
        table.scrollToItem(table.item(row, 0))
        qapp.processEvents()
        rect = table.visualItemRect(table.item(row, 0))
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        qapp.processEvents()

        assert page.stage_pages[0].selected_sids() == ["30002"]
        assert page._stage_select.currentText() == "入党积极分子"  # noqa: SLF001
        assert page._year_select.currentData() == "2025-2026"  # noqa: SLF001
        assert page._since_edit.date() == QDate(2025, 3, 1)  # noqa: SLF001
        assert page._note_edit.text() == "联系人王老师"  # noqa: SLF001

        page._stage_select.setCurrentText("发展对象")  # noqa: SLF001
        page._save_button.click()  # noqa: SLF001
        qapp.processEvents()
        saved = {m.student_id: m for m in load_party_roster(store, USER, branch_id=first_id)}["30002"]
        assert saved.stage == "发展对象"
        assert saved.note == "联系人王老师"
        assert saved.year == "2025-2026"
        assert saved.since == "2025-03-01"

        page.switch_stage("发展对象")
        qapp.processEvents()
        page._select_all_button.click()  # noqa: SLF001
        qapp.processEvents()
        assert page.stage_pages[3].selected_sids() == ["30002"]
        assert page._note_edit.text() == "联系人王老师"  # noqa: SLF001
        assert isinstance(page._since_edit, ThemedDateEdit)  # noqa: SLF001
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_stage_column_paints_red_gold_pixels(qapp, store):
    _seed_multi_branch_workspace(store)
    prev_qss = qapp.styleSheet()
    qss_path = REPO_ROOT / "ui" / "styles.qss"
    qapp.setStyleSheet(qss_path.read_text(encoding="utf-8"))
    page = _open_page(qapp, store, size=(1200, 1000))
    roster = page.stage_pages[0]
    table = roster.table
    try:
        row = _data_row_index(page, 0, "30003")
        table.scrollToItem(table.item(row, STAGE_COLUMN))
        qapp.processEvents()
        rect = table.visualItemRect(table.item(row, STAGE_COLUMN))
        assert isinstance(table.itemDelegateForColumn(STAGE_COLUMN), _PartyStageCellDelegate)
        assert roster.ticker.bound

        table.setItemDelegateForColumn(STAGE_COLUMN, QStyledItemDelegate(table))
        qapp.processEvents()
        control = table.viewport().grab().toImage()
        control_counts, control_total = _count_near_colors(
            control, rect, {"bg": COLOR_PARTY_BADGE_BG, "white": "#FFFFFF"}
        )
        assert control_total > 100
        assert control_counts["bg"] == 0

        table.setItemDelegateForColumn(STAGE_COLUMN, roster._stage_delegate)  # noqa: SLF001
        qapp.processEvents()
        image = table.viewport().grab().toImage()
        counts, total = _count_near_colors(
            image,
            rect,
            {"bg": COLOR_PARTY_BADGE_BG, "text": COLOR_PARTY_BADGE_TEXT, "white": "#FFFFFF"},
        )
        assert total > 100
        assert counts["bg"] > 150
        assert counts["bg"] / total > 0.12
        assert counts["text"] > 0
        assert counts["white"] / total < 0.9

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


# --------------------------------------------------------------------------- #
# 5. 跨页联动：成长档案名单悬浮提示 & 个人专属侧写抬头接入 student_party_memberships
# --------------------------------------------------------------------------- #
def test_archive_roster_marks_party_stage_with_breathing_badge(qapp, store):
    """无支部时兼容旧版主档字段：成长档案名单显示红底金字徽章与共享呼吸时钟。"""
    _seed_students(store)
    set_party_stage(store, USER, "30001", "团员")
    set_party_stage(store, USER, "30002", "入党积极分子")
    set_party_stage(store, USER, "30003", "中共党员")

    key = archive_key("30003", "党员丙")
    archive = Archive(
        students={key: StudentArchive(key=key, student="党员丙", roster_id="30003")}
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
            if page._list.item(i).data(_ROLE_ID) == "30003"  # noqa: SLF001
        )
        assert item.text() == "党员丙（30003）"
        assert item.data(_ROLE_PARTY_STAGE) == "中共党员"
        assert page._party_ticker.bound  # noqa: SLF001

        image = page._list.viewport().grab().toImage()  # noqa: SLF001
        assert _count_color_in_image(image, COLOR_PARTY_BADGE_BG) > 0
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_archive_unmarked_student_has_zero_party_red(qapp, store):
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
        assert _count_color_in_image(image, COLOR_PARTY_BADGE_BG) == 0
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_archive_and_student_overview_multi_branch_memberships_and_tooltip(qapp, store):
    """archive_page 悬浮提示与 student_overview 抬头必须接入 student_party_memberships。"""
    first_id, second_id = _seed_multi_branch_workspace(store)
    # 给 30001 同时加入第二个支部，使其拥有跨支部双重归属（团员 + 中共党员）
    set_party_stage_bulk(
        store,
        USER,
        ["30001"],
        "中共党员",
        year="2025-2026",
        since="2025-10-01",
        branch_id=second_id,
    )
    memberships = student_party_memberships(store, USER, "30001")
    assert len(memberships) == 2

    key_1 = archive_key("30001", "团员甲")
    archive = Archive(
        students={key_1: StudentArchive(key=key_1, student="团员甲", roster_id="30001")}
    )
    save_user_json(store, USER, ARCHIVE_FILE, archive.to_dict())

    archive_page = ArchivePage(store)
    archive_page.resize(1100, 780)
    archive_page.show()
    archive_page.set_user(USER)
    qapp.processEvents()
    try:
        item_1 = next(
            archive_page._list.item(i)  # noqa: SLF001
            for i in range(archive_page._list.count())  # noqa: SLF001
            if archive_page._list.item(i).data(_ROLE_ID) == "30001"  # noqa: SLF001
        )
        item_4 = next(
            archive_page._list.item(i)  # noqa: SLF001
            for i in range(archive_page._list.count())  # noqa: SLF001
            if archive_page._list.item(i).data(_ROLE_ID) == "30004"  # noqa: SLF001
        )

        # 1. 多支部：列表中显示最高阶段徽章，toolTip 包含全部所属支部名称与上级路径
        assert item_1.data(_ROLE_PARTY_STAGE) == "中共党员"
        tip_1 = item_1.toolTip()
        assert "共 2 个支部" in tip_1
        assert "计算机科学与技术本科生第一超长名称党支部" in tip_1
        assert "软件工程本科生党支部" in tip_1
        assert "人工智能与信息工程学院党委 / 本科生党总支" in tip_1
        assert "2025-10-01" in tip_1

        # 刷新心理状态后，多支部悬停提示不得被覆盖丢失
        archive_page.refresh_psych_states()
        assert "软件工程本科生党支部" in item_1.toolTip()
        assert item_4.data(_ROLE_PARTY_STAGE) in (None, "")
        assert "党支部" not in item_4.toolTip()

        # 2. 打开 30001 的个人专属侧写：抬头接入 student_party_memberships
        archive_page.show_student(archive.students[key_1])
        archive_page.open_current_profile()
        qapp.processEvents()

        overview: StudentOverviewPage = archive_page._overview_page  # noqa: SLF001
        assert overview._party_badge.isVisible()  # noqa: SLF001
        assert overview._party_badge.stage == "中共党员"  # noqa: SLF001
        assert overview._party_meta.isVisible()  # noqa: SLF001
        assert "共 2 个支部" in overview._party_meta.text()  # noqa: SLF001
        assert "软件工程本科生党支部" in overview._party_meta.toolTip()  # noqa: SLF001
        assert "人工智能与信息工程学院党委 / 本科生党总支" in overview._party_badge.toolTip()  # noqa: SLF001

        # 3. 验证单支部抬头格式与跨页联动刷新
        party_page = PartyPage(store)
        party_page.set_user(USER)
        party_page.roster_changed.connect(archive_page.reload)
        party_page.switch_branch(second_id)
        party_page.stage_pages[0].select_sids({"30001"})
        party_page._clear_button.click()  # noqa: SLF001
        qapp.processEvents()

        # 只剩 first_id 一个支部（团员）
        assert overview._party_badge.stage == "团员"  # noqa: SLF001
        assert "计算机科学与技术本科生第一超长名称党支部" in overview._party_meta.text()  # noqa: SLF001
        assert "软件工程本科生党支部" not in overview._party_meta.text()  # noqa: SLF001
        party_page.close()
        party_page.deleteLater()
    finally:
        archive_page.close()
        archive_page.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 6. 红线、静态源码审查、零抖动与 150% DPI 子进程验证
# --------------------------------------------------------------------------- #
def test_party_page_has_no_graphics_effect_and_clean_text(qapp, store):
    # 页 0（空态）与页 1（多支部）均零 graphicsEffect、零禁词
    page = _open_page(qapp, store)
    try:
        for stage in ("empty", "active"):
            if stage == "active":
                _seed_multi_branch_workspace(store)
                page.reload()
                qapp.processEvents()
                assert not page.is_empty_workspace
            texts: list[str] = []
            for widget in [page, *page.findChildren(QWidget)]:
                if isinstance(widget, (QLabel, QPushButton)):
                    if widget.text():
                        texts.append(widget.text())
                tip = widget.toolTip()
                if tip:
                    texts.append(tip)
                assert not isinstance(widget.graphicsEffect(), QGraphicsOpacityEffect)
                assert not isinstance(widget.graphicsEffect(), QGraphicsDropShadowEffect)
            joined = "\n".join(texts)
            assert "激活" not in joined
            assert "**" not in joined and "__" not in joined and "`" not in joined
            assert not _has_emoji(joined)
            for line in texts:
                assert not _VERSION_LITERAL_RE.match(line.strip())
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_static_source_rules():
    source = Path(inspect.getsourcefile(party_module)).read_text(encoding="utf-8")
    tree = ast.parse(source)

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
        "load_party_workspace",
        "create_branches_and_migrate",
        "load_party_roster",
        "set_party_stage_bulk",
        "clear_party_stage_bulk",
        "party_counts",
        "party_year_options",
    ):
        assert symbol in source, f"党员发展页必须复用 core.party 的 {symbol}"
    assert "StudentStore" in source
    assert "PartyBranchImportDialog" in source
    assert "PartyEmptyHeroCard" in source
    assert "PartyStageTimeline" in source
    assert "PartyGlowTicker" in source

    for mod in (party_module, archive_module, overview_module):
        mod_path = Path(inspect.getsourcefile(mod))
        mod_src = mod_path.read_text(encoding="utf-8")
        mod_tree = ast.parse(mod_src)
        doc_ids: set[int] = set()
        for n in ast.walk(mod_tree):
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                body = getattr(n, "body", None)
                if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                    doc_ids.add(id(body[0].value))
        for n in ast.walk(mod_tree):
            if isinstance(n, ast.Name) and n.id in (
                "QGraphicsOpacityEffect",
                "QGraphicsDropShadowEffect",
            ):
                raise AssertionError(f"{mod_path.name} 禁止引用 {n.id}")
            if isinstance(n, ast.Attribute) and n.attr in ("graphicsEffect", "setGraphicsEffect"):
                raise AssertionError(f"{mod_path.name} 禁止调用 {n.attr}")
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in doc_ids:
                assert not _VERSION_LITERAL_RE.match(n.value.strip()), (
                    f"{mod_path.name} 禁止版本号字面量: {n.value!r}"
                )
    assert re.findall(r"#[0-9A-Fa-f]{6}\b", source) == [], "party_page.py 不应硬编码色值，请从 ui.tokens 读取"
    assert "student_party_memberships" in Path(inspect.getsourcefile(archive_module)).read_text(encoding="utf-8")
    assert "student_party_memberships" in Path(inspect.getsourcefile(overview_module)).read_text(encoding="utf-8")


def test_main_window_nav_party_page_switch_maximize_and_hover_zero_jitter(qapp, tmp_path):
    qss_path = REPO_ROOT / "ui" / "styles.qss"
    prev_qss = qapp.styleSheet()
    if qss_path.exists():
        qapp.setStyleSheet(qss_path.read_text(encoding="utf-8"))

    store = CryptoStore(tmp_path / "vault_win", iterations=2000)
    store.register(USER, PASSWORD)
    win = MainWindow(store=store, root=str(tmp_path / "vault_win"))
    win.set_user(USER)
    win.resize(1280, 820)
    win.show()
    for _ in range(6):
        qapp.processEvents()

    try:
        assert win.nav_count == len(NAV_ITEMS)
        assert win._stack.widget(PARTY_PAGE_INDEX) is win.party_page
        assert win._nav_buttons[PARTY_PAGE_INDEX].text() == "☆  党员发展"

        QTest.mouseClick(win._nav_buttons[PARTY_PAGE_INDEX], Qt.MouseButton.LeftButton)
        QTest.qWait(450)
        assert win._stack.currentWidget() is win.party_page
        assert win._nav_buttons[PARTY_PAGE_INDEX].isChecked()
        assert win._top_page_label.text() == "党员发展"
        assert not win.switching
        assert win.party_page.is_empty_workspace

        # 切换到页 1 多支部态并做最大化 + 悬停零抖动全扫描
        _seed_multi_branch_workspace(store)
        win.party_page.reload()
        qapp.processEvents()
        assert not win.party_page.is_empty_workspace

        assert win.root_frame.property("tlMaximized") in (None, False, "false")
        toggle_maximize(win)
        QTest.qWait(80)
        qapp.processEvents()
        assert win.root_frame.property("tlMaximized") == "true"

        toggle_maximize(win)
        QTest.qWait(80)
        qapp.processEvents()
        assert win.root_frame.property("tlMaximized") == "false"

        def _snapshot(root_w: QWidget) -> dict[int, tuple[str, tuple[int, int, int, int]]]:
            snap: dict[int, tuple[str, tuple[int, int, int, int]]] = {}
            for child in root_w.findChildren(QWidget):
                if child.isVisible() and child.width() > 0 and child.height() > 0:
                    snap[id(child)] = (
                        f"{type(child).__name__}#{child.objectName()}",
                        child.geometry().getRect(),
                    )
            return snap

        targets: list[QWidget] = [
            *win._nav_buttons,
            *win.party_page.branch_buttons,
            win.party_page.timeline,
            win.party_page._all_roster_button,  # noqa: SLF001
        ]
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


def test_party_page_renders_cleanly_at_150_dpi_subprocess(tmp_path):
    """在 150% DPI 子进程中验收页 0 空态与页 1 多支部工作区几何零裁切。"""
    code = f"""
import os, tempfile
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_SCALE_FACTOR"] = "1.5"
os.environ["TL_UI_STATE"] = {str(tmp_path / "dpi_state.ini")!r}

from PySide6.QtWidgets import QApplication
from core.crypto_store import CryptoStore
from core.database import StudentStore
from core.party import create_party_branches, set_party_stage_bulk
from ui.pages.party_page import PartyPage

app = QApplication([])
store = CryptoStore(Path({str(tmp_path / "dpi_vault")!r}), iterations=2000)
store.register("dpi_user", "Dpi-test-220!")

page = PartyPage(store)
page.resize(1040, 820)
page.show()
page.set_user("dpi_user")
app.processEvents()

assert page.is_empty_workspace
assert page.empty_card.width() >= 400 and page.empty_card.height() >= 220
shot0 = page.grab()
assert shot0.devicePixelRatio() >= 1.45

roster = StudentStore(store=store, username="dpi_user")
roster.add("40001", "学生甲", "计算机2301")
roster.add("40002", "学生乙", "计算机2301")
branches = create_party_branches(store, "dpi_user", [
    {{"name": "计算机科学与技术本科生第一超长名称党支部", "org_path": "学院党委 / 本科生党总支", "parent_org": "本科生党总支"}},
    {{"name": "计算机本科生第二党支部", "org_path": "学院党委 / 本科生党总支", "parent_org": "本科生党总支"}},
])
set_party_stage_bulk(store, "dpi_user", ["40001"], "预备党员", year="2025-2026", since="2025-05-04", branch_id=branches[0])
page.reload()
app.processEvents()

assert not page.is_empty_workspace
for btn in page.branch_buttons:
    assert btn.height() >= 34
    assert btn.width() >= 120
for rect in page.timeline.node_rects().values():
    assert rect.width() >= 44 and rect.height() >= 56
assert page._import_branches_button.width() >= page._import_branches_button.minimumSizeHint().width()
assert page._save_button.width() >= page._save_button.minimumSizeHint().width()
assert page._search_edit.height() >= 30
shot1 = page.grab()
assert shot1.devicePixelRatio() >= 1.45
page.close()
app.processEvents()
"""
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QT_SCALE_FACTOR"] = "1.5"
    proc = subprocess.run(
        [sys.executable, "-E", "-c", code],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"150% DPI 子进程失败：\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
