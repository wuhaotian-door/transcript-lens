"""v2.2.x 党建多支部工作区重塑与跨页联动（#165）全量回归测试。

覆盖：
* 侧栏「党员发展」位置、纯单色符号及页面索引推导；
* 外层 ``QStackedWidget`` 页 0（无支部空态居中红底金字高光呼吸卡，隐藏导航/时间轴/名册）
  与旧版未迁入记录引导文案；
* 接入 ``PartyBranchImportDialog`` 与 ``create_branches_and_migrate``：
  提交失败保留粘贴文本与勾选状态且不刷新导航，仅成功后切入页 1 并刷新；
* 对齐 #164 后端修复的旧版待迁入横幅与弹窗明细表（「提示条数 == 弹窗可见明细条数」，
  无有效待迁入记录时彻底隐藏提示横幅，已有支部支持直接迁入）；
* 移除「全部名册」按钮与视图：仅围绕五阶段（索引 0–4，初始索引 0）展开，
  时间轴禁用 toggle off，点击阶段直跳名册与批量设立区；
* 底部「+ 新增成员」按钮与 ``PartyAddMembersDialog``：全量非归档在册学生浏览、
  按学号/姓名/班级实时搜索与班级筛选、跨筛选保留勾选、全选仅作用于可见可加学生、
  已有当前支部身份禁选及其他支部状态提示、四项表单校验、提交前防覆盖复核与
  批量加入后即时刷新名册/计数/跳至目标阶段；
* 表格列下标由 ``COLUMN_TITLES`` / ``ADD_MEMBER_COLUMN_TITLES`` 推导、行首勾选列即点即选、
  蓝色呼吸描边、阶段列红底金字徽章、四道批量校验与单行回填；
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
from core.database import STUDENTS_FILE, StudentStore
from core.party import (
    PARTY_BRANCHES_FILE,
    PARTY_STAGES,
    PartyMemberConflictError,
    build_party_org_tree,
    create_branches_and_migrate,
    create_party_branches,
    flatten_party_org_tree,
    load_party_roster,
    party_counts,
    set_party_stage,
    set_party_stage_bulk,
    split_org_path,
    student_party_memberships,
)
from core.user_store import load_user_json, save_user_json, user_file
from ui.dialogs.party_branch_import_dialog import LEGACY_COLUMN_TITLES, PartyBranchImportDialog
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
    ADD_CLASS_COLUMN,
    ADD_ID_COLUMN,
    ADD_MEMBER_COLUMN_TITLES,
    ADD_NAME_COLUMN,
    ADD_OTHER_BRANCH_COLUMN,
    ADD_SELECT_COLUMN,
    ADD_STAGE_COLUMN,
    COLUMN_TITLES,
    PARTY_ORG_COMBO_HEIGHT,
    PARTY_ORG_INDENT_PX,
    PARTY_ORG_ROW_HEIGHT,
    PARTY_SEARCH_EMPTY_HINT,
    PARTY_STAGE_EMPTY_HINT,
    SELECT_COLUMN,
    STAGE_COLUMN,
    PartyAddMembersDialog,
    PartyOrgComboBox,
    _PartyOrgTreeDelegate,
    _PartyStageCellDelegate,
    _ROLE_BRANCH_ID,
    _ROLE_DEPTH,
    _ROLE_IS_BRANCH,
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
        assert not page.branch_selector.isVisibleTo(page)
        assert not page._import_branches_button.isVisibleTo(page)  # noqa: SLF001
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
        assert len(dlg.legacy_records()) == 2
        assert dlg.legacy_detail_table.rowCount() == 2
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
# 3. 多级党组织树形下拉（org_path 分组/父节点禁选/省略/切支部清选）、时间轴与搜索
# --------------------------------------------------------------------------- #
def test_build_party_org_tree_hierarchy_isolated_and_dual_role_nodes(store):
    """验证 build_party_org_tree 对多级嵌套、孤立节点、兼任上级与同名异上级的树构造。"""
    _seed_students(store)
    ids = create_party_branches(
        store,
        USER,
        [
            {"name": "孤立直属党支部", "org_path": ""},
            {"name": "第一党支部", "org_path": "合成党委 / 甲党总支"},
            {"name": "第一党支部", "org_path": "合成党委 / 乙党总支"},
            {"name": "第一党小组", "org_path": "合成党委 / 甲党总支 / 第一党支部"},
        ],
    )
    isolated_id, jia_id, yi_id, sub_id = ids
    set_party_stage_bulk(store, USER, ["30001"], "团员", branch_id=jia_id)

    workspace = party_module.load_party_workspace(store, USER)
    tree = build_party_org_tree(workspace.branches)
    flat = flatten_party_org_tree(tree)

    # 1. 空 org_path 孤立支部置顶层（depth=0）
    assert tree[0].name == "孤立直属党支部"
    assert tree[0].depth == 0
    assert tree[0].is_branch and not tree[0].has_children
    assert tree[0].branch_id == isolated_id

    # 2. 同级合并：只有一个「合成党委」纯上级分组节点（depth=0, is_group_only=True）
    college = tree[1]
    assert college.name == "合成党委"
    assert college.depth == 0
    assert college.is_group_only and not college.is_branch
    assert college.branch_count == 3
    assert [c.name for c in college.children] == ["甲党总支", "乙党总支"]
    assert all(c.depth == 1 and c.is_group_only for c in college.children)

    # 3. 兼任上级节点的真实支部：既可选（branch_id=jia_id）又挂载下级（第一党小组）
    jia_branch = college.children[0].children[0]
    assert jia_branch.name == "第一党支部"
    assert jia_branch.depth == 2
    assert jia_branch.is_branch and jia_branch.has_children
    assert jia_branch.branch_id == jia_id
    assert jia_branch.marked_count == 1
    assert jia_branch.children[0].name == "第一党小组"
    assert jia_branch.children[0].depth == 3
    assert jia_branch.children[0].branch_id == sub_id

    # 4. 不同上级下的同名支部独立隔离
    yi_branch = college.children[1].children[0]
    assert yi_branch.name == "第一党支部"
    assert yi_branch.depth == 2
    assert yi_branch.branch_id == yi_id
    assert yi_branch.branch_id != jia_branch.branch_id
    assert split_org_path(" 合成党委 /  甲党总支 / ") == ("合成党委", "甲党总支")
    assert len(flat) == 7


def test_party_org_combo_parent_non_selectable_dual_role_and_arrow_toggle(qapp, store):
    """验证树形下拉面板：纯分组节点禁选仅折叠、兼任上级支部箭头折叠与本体切换。"""
    _seed_students(store)
    parent_branch_id, leaf_branch_id, child_branch_id = create_party_branches(
        store,
        USER,
        [
            {"name": "直属核心党支部", "org_path": "学院党委 / 教师党总支"},
            {"name": "本科生党支部", "org_path": "学院党委 / 学生党总支"},
            {"name": "研究生先锋党小组", "org_path": "学院党委 / 教师党总支 / 直属核心党支部"},
        ],
    )
    page = _open_page(qapp, store, size=(1080, 880))
    combo = page.branch_selector
    selected_spy = QSignalSpy(combo.branch_selected)
    try:
        assert combo.height() == PARTY_ORG_COMBO_HEIGHT == 36
        assert combo.current_branch_id == parent_branch_id

        combo.showPopup()
        qapp.processEvents()
        view = combo.view()
        model = combo.model()
        assert view.isVisible()
        initial_popup_h = view.parentWidget().height() if view.parentWidget() else view.height()

        # 检查模型 ItemIsSelectable 标志：纯分组节点不可选，真实支部可选
        group_row = next(
            i for i, n in enumerate(combo.visible_nodes) if n.name == "学生党总支"
        )
        group_item = model.item(group_row)
        assert not (group_item.flags() & Qt.ItemFlag.ItemIsSelectable)
        assert group_item.data(_ROLE_IS_BRANCH) is False

        leaf_row = combo.find_row_by_branch_id(leaf_branch_id)
        leaf_item = model.item(leaf_row)
        assert bool(leaf_item.flags() & Qt.ItemFlag.ItemIsSelectable)
        assert leaf_item.data(_ROLE_IS_BRANCH) is True

        # 验证每级缩进严格递增 16px
        assert _PartyOrgTreeDelegate.indent_left_for_depth(1) - _PartyOrgTreeDelegate.indent_left_for_depth(0) == PARTY_ORG_INDENT_PX
        assert _PartyOrgTreeDelegate.indent_left_for_depth(2) - _PartyOrgTreeDelegate.indent_left_for_depth(1) == PARTY_ORG_INDENT_PX

        # 1. 点击纯分组节点「学生党总支」：仅折叠子节点，不关闭弹窗、不切换支部、不发信号
        group_rect = view.visualRect(model.index(group_row, 0))
        assert group_rect.height() == PARTY_ORG_ROW_HEIGHT == 36
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=group_rect.center())
        qapp.processEvents()
        assert view.isVisible()
        assert combo.current_branch_id == parent_branch_id
        assert combo.find_row_by_branch_id(leaf_branch_id) == -1
        assert selected_spy.count() == 0
        collapsed_popup_h = view.parentWidget().height() if view.parentWidget() else view.height()
        assert collapsed_popup_h < initial_popup_h

        # 再次点击「学生党总支」重新展开，弹窗容器高度应随之恢复
        group_rect = view.visualRect(model.index(group_row, 0))
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=group_rect.center())
        qapp.processEvents()
        assert combo.find_row_by_branch_id(leaf_branch_id) >= 0
        expanded_popup_h = view.parentWidget().height() if view.parentWidget() else view.height()
        assert expanded_popup_h > collapsed_popup_h
        assert selected_spy.count() == 0

        # 2. 兼任上级节点的「直属核心党支部」：点击左侧箭头热区仅折叠/展开子小组，不关面板
        parent_row = combo.find_row_by_branch_id(parent_branch_id)
        parent_rect = view.visualRect(model.index(parent_row, 0))
        arrow_rect = _PartyOrgTreeDelegate.arrow_hit_rect(
            parent_rect,
            int(model.index(parent_row, 0).data(_ROLE_DEPTH)),
        )
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=arrow_rect.center())
        qapp.processEvents()
        assert view.isVisible()
        assert combo.current_branch_id == parent_branch_id
        assert combo.find_row_by_branch_id(child_branch_id) == -1
        assert selected_spy.count() == 0

        # 验证收起态与弹出列表均正常自绘出非背景像素（纯 QPainter 箭头/文字/徽章，零白板）
        combo_img = combo.grab().toImage()
        popup_img = view.grab().toImage()
        combo_non_white = sum(
            1
            for y in range(0, combo_img.height(), 2)
            for x in range(0, combo_img.width(), 2)
            if combo_img.pixelColor(x, y).red() < 245
            or combo_img.pixelColor(x, y).green() < 245
            or combo_img.pixelColor(x, y).blue() < 245
        )
        popup_non_white = sum(
            1
            for y in range(0, popup_img.height(), 2)
            for x in range(0, popup_img.width(), 2)
            if popup_img.pixelColor(x, y).red() < 245
            or popup_img.pixelColor(x, y).green() < 245
            or popup_img.pixelColor(x, y).blue() < 245
        )
        assert combo_non_white > 40
        assert popup_non_white > 80

        # 再次点击「直属核心党支部」左侧箭头重新展开子小组
        parent_rect = view.visualRect(model.index(parent_row, 0))
        arrow_rect = _PartyOrgTreeDelegate.arrow_hit_rect(
            parent_rect,
            int(model.index(parent_row, 0).data(_ROLE_DEPTH)),
        )
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=arrow_rect.center())
        qapp.processEvents()

        # 2b. 拖拽防误触：按下真实支部行后滑出列表或移到另一行释放，不切换支部、不发出信号
        child_row = combo.find_row_by_branch_id(child_branch_id)
        leaf_row = combo.find_row_by_branch_id(leaf_branch_id)
        assert child_row >= 0 and leaf_row >= 0
        child_rect = view.visualRect(model.index(child_row, 0))
        leaf_rect = view.visualRect(model.index(leaf_row, 0))
        QTest.mousePress(
            view.viewport(),
            Qt.MouseButton.LeftButton,
            pos=QPoint(child_rect.center().x() + 20, child_rect.center().y()),
        )
        QTest.mouseRelease(
            view.viewport(),
            Qt.MouseButton.LeftButton,
            pos=QPoint(leaf_rect.center().x() + 20, leaf_rect.center().y()),
        )
        qapp.processEvents()
        assert view.isVisible()
        assert page.current_branch_id == parent_branch_id
        assert selected_spy.count() == 0

        # 3. 先点击「研究生先锋党小组」文本区域选中切换，再重新打开并点击「直属核心党支部」本体文本切换
        QTest.mouseClick(
            view.viewport(),
            Qt.MouseButton.LeftButton,
            pos=QPoint(child_rect.center().x() + 20, child_rect.center().y()),
        )
        qapp.processEvents()
        assert not view.isVisible()
        assert page.current_branch_id == child_branch_id
        assert selected_spy.count() == 1
        assert selected_spy.at(0)[0] == child_branch_id

        combo.showPopup()
        qapp.processEvents()
        parent_row = combo.find_row_by_branch_id(parent_branch_id)
        parent_rect = view.visualRect(model.index(parent_row, 0))
        parent_arrow = _PartyOrgTreeDelegate.arrow_hit_rect(
            parent_rect,
            int(model.index(parent_row, 0).data(_ROLE_DEPTH)),
        )
        QTest.mouseClick(
            view.viewport(),
            Qt.MouseButton.LeftButton,
            pos=QPoint(parent_arrow.right() + 24, parent_rect.center().y()),
        )
        qapp.processEvents()
        assert not view.isVisible()
        assert page.current_branch_id == parent_branch_id
        assert selected_spy.count() == 2
        assert selected_spy.at(1)[0] == parent_branch_id

        # 4. 收起态键盘 Down/Up/Home/End 跳过纯分组节点「学生党总支」，依次在真实支部间切换
        combo.setFocus()
        QTest.keyClick(combo, Qt.Key.Key_Down)
        qapp.processEvents()
        assert page.current_branch_id == child_branch_id
        QTest.keyClick(combo, Qt.Key.Key_Down)
        qapp.processEvents()
        assert page.current_branch_id == leaf_branch_id
        QTest.keyClick(combo, Qt.Key.Key_Up)
        qapp.processEvents()
        assert page.current_branch_id == child_branch_id
        QTest.keyClick(combo, Qt.Key.Key_Up)
        qapp.processEvents()
        assert page.current_branch_id == parent_branch_id
        QTest.keyClick(combo, Qt.Key.Key_End)
        qapp.processEvents()
        assert page.current_branch_id == leaf_branch_id
        QTest.keyClick(combo, Qt.Key.Key_Home)
        qapp.processEvents()
        assert page.current_branch_id == parent_branch_id
    finally:
        combo.hidePopup()
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_branch_navigation_elided_tooltip_and_cross_branch_isolation(qapp, store):
    first_id, second_id = _seed_multi_branch_workspace(store)
    page = _open_page(qapp, store, size=(780, 880))
    combo = page.branch_selector
    try:
        assert not page.is_empty_workspace
        assert isinstance(combo, PartyOrgComboBox)
        assert combo.height() == 36
        assert page._import_branches_button.height() == 36  # noqa: SLF001
        assert abs(
            page._import_branches_button.x() - (combo.x() + combo.width()) - 12  # noqa: SLF001
        ) <= 1
        assert combo.current_branch_id == first_id
        assert len(combo.org_tree) == 1
        assert combo.org_tree[0].name == "人工智能与信息工程学院党委"
        assert combo.org_tree[0].children[0].name == "本科生党总支"

        # 窄宽度下超长支部名触发 elidedText，完整 org_path 与支部名落在 toolTip 与底部路径栏
        assert combo.shown_text != "计算机科学与技术本科生第一超长名称党支部"
        assert combo.shown_text.endswith("…")
        assert "人工智能与信息工程学院党委 / 本科生党总支" in combo.toolTip()
        assert "计算机科学与技术本科生第一超长名称党支部" in combo.toolTip()
        assert "人工智能与信息工程学院党委 / 本科生党总支" in page._branch_org_label.toolTip()  # noqa: SLF001

        # 第一个支部名册选中并勾选 30001
        row_30001 = _data_row_index(page, 0, "30001")
        table_0 = page.stage_pages[0].table
        rect = table_0.visualItemRect(table_0.item(row_30001, SELECT_COLUMN))
        QTest.mouseClick(table_0.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        qapp.processEvents()
        assert page.stage_pages[0].selected_sids() == ["30001"]
        assert page._selection_note.text() == "已选 1 人"  # noqa: SLF001

        # 通过树形下拉面板切换到第二个支部：跨支部选中与勾选必须清空，且统计与名册严格隔离
        combo.showPopup()
        qapp.processEvents()
        second_row = combo.find_row_by_branch_id(second_id)
        assert second_row >= 0
        second_rect = combo.view().visualRect(combo.model().index(second_row, 0))
        QTest.mouseClick(
            combo.view().viewport(),
            Qt.MouseButton.LeftButton,
            pos=QPoint(second_rect.center().x() + 20, second_rect.center().y()),
        )
        qapp.processEvents()

        assert page.current_branch_id == second_id
        assert combo.current_branch_id == second_id
        assert page.stage_pages[0].selected_sids() == []
        assert page._selection_note.text() == "已选 0 人"  # noqa: SLF001
        for r in range(table_0.rowCount()):
            if page.stage_pages[0].row_sid(r):
                assert table_0.item(r, SELECT_COLUMN).checkState() == Qt.CheckState.Unchecked
        assert all(v == 0 for v in page.timeline.counts.values())
        assert page.members == ()

        # 在第二个支部通过「新增成员」弹窗将 30004 加入为发展对象，绝不影响第一个支部
        add_dlg = page.create_add_members_dialog(default_stage="发展对象")
        add_dlg.show()
        qapp.processEvents()
        assert add_dlg.set_sid_checked("30004", True) is True
        year_idx = add_dlg.year_combo.findData("2025-2026")
        add_dlg.year_combo.setCurrentIndex(year_idx)
        add_dlg.since_edit.setDate(QDate(2025, 4, 2))
        assert add_dlg.submit() is True
        add_dlg.deleteLater()
        page.reload()
        page.switch_stage("发展对象")
        qapp.processEvents()

        assert [m.student_id for m in load_party_roster(store, USER, branch_id=second_id)] == ["30004"]
        assert [m.student_id for m in load_party_roster(store, USER, branch_id=first_id)] == [
            "30001",
            "30002",
            "30003",
        ]
    finally:
        combo.hidePopup()
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_timeline_interaction_and_no_all_roster_view(qapp, store):
    _seed_multi_branch_workspace(store)
    page = _open_page(qapp, store)
    try:
        # 0. 已彻底移除「全部名册」按钮与对应视图，初始页默认选中阶段 0（团员）
        assert not hasattr(page, "_all_roster_button")
        assert not hasattr(party_module, "ALL_STAGE_KEY")
        assert not hasattr(party_module, "ALL_STAGE_LABEL")
        assert not any(
            "全部名册" in btn.text()
            for btn in page.findChildren(QPushButton)
        )
        assert page.timeline.allow_toggle_off is False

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
        assert len(page.stage_pages) == 5
        assert page.active_stage == "团员"
        assert page.timeline.selected_stage == "团员"
        assert [row.sid for row in page.members] == ["30001"]

        # 2. 列头来自唯一真源 COLUMN_TITLES
        first_page = page.stage_pages[0]
        assert [
            first_page.table.horizontalHeaderItem(i).text()
            for i in range(len(COLUMN_TITLES))
        ] == list(COLUMN_TITLES)
        assert first_page.table.verticalHeader().defaultSectionSize() >= 34
        badge_font = first_page.table.font()
        badge_font.setBold(True)
        assert (
            first_page.table.columnWidth(STAGE_COLUMN)
            >= QFontMetrics(badge_font).horizontalAdvance("入党积极分子") + 30
        )

        # 3. 点击时间轴「入党积极分子」节点 → 直跳对应阶段表格并同步批量设立下拉框
        center_active = page.timeline.node_rect("入党积极分子").center().toPoint()
        QTest.mouseClick(page.timeline, Qt.MouseButton.LeftButton, pos=center_active)
        qapp.processEvents()
        assert page.timeline.selected_stage == "入党积极分子"
        assert page.active_stage == "入党积极分子"
        assert [row.sid for row in page.members] == ["30002"]
        assert page._stage_select.currentText() == "入党积极分子"  # noqa: SLF001

        # 4. 点击空阶段「发展对象」→ 显示中文空状态 + 空阶段新增成员入口
        center_dev = page.timeline.node_rect("发展对象").center().toPoint()
        QTest.mouseClick(page.timeline, Qt.MouseButton.LeftButton, pos=center_dev)
        qapp.processEvents()
        empty_page = page.stage_pages[PARTY_STAGES.index("发展对象")]
        assert page.active_stage == "发展对象"
        assert empty_page.empty.isVisible()
        assert empty_page.empty_add_button.isVisible()
        assert empty_page.table.isHidden()
        assert PARTY_STAGE_EMPTY_HINT.format(stage="发展对象") in empty_page.empty.text()
        assert page.add_members_button.isEnabled()

        # 5. 再次点击同一阶段节点 → 停留在「发展对象」阶段（禁止退回全部名册）
        QTest.mouseClick(page.timeline, Qt.MouseButton.LeftButton, pos=center_dev)
        qapp.processEvents()
        assert page.active_stage == "发展对象"
        assert page.timeline.selected_stage == "发展对象"
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_realtime_search_and_clear(qapp, store):
    _seed_multi_branch_workspace(store)
    page = _open_page(qapp, store)
    try:
        page.switch_stage("入党积极分子")
        qapp.processEvents()
        stage_idx = PARTY_STAGES.index("入党积极分子")

        # 1. 按备注关键词实时搜索
        page._search_edit.setText("王老师")  # noqa: SLF001
        qapp.processEvents()
        assert [row.sid for row in page.members] == ["30002"]
        assert page._clear_search_button.isEnabled()  # noqa: SLF001
        assert "匹配 1 / 1 人" in page._roster_count.text()  # noqa: SLF001

        # 2. 按不存在关键词 → 显示搜索空态提示（不显示空阶段新增按钮）
        page._search_edit.setText("不存在的学生关键字")  # noqa: SLF001
        qapp.processEvents()
        assert page.members == ()
        assert page.stage_pages[stage_idx].empty.isVisible()
        assert not page.stage_pages[stage_idx].empty_add_button.isVisible()
        assert PARTY_SEARCH_EMPTY_HINT.format(query="不存在的学生关键字") in page.stage_pages[stage_idx].empty.text()

        # 3. 点「清空搜索」按钮 → 恢复当前阶段名册
        QTest.mouseClick(page._clear_search_button, Qt.MouseButton.LeftButton)  # noqa: SLF001
        qapp.processEvents()
        assert page._search_edit.text() == ""  # noqa: SLF001
        assert not page._clear_search_button.isEnabled()  # noqa: SLF001
        assert [row.sid for row in page.members] == ["30002"]
        assert page.stage_pages[stage_idx].table.isVisible()
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 4. 表格选择、蓝色呼吸描边、批量写回与校验
# --------------------------------------------------------------------------- #
def test_party_page_select_all_skips_group_headers(qapp, store):
    first_id, _ = _seed_multi_branch_workspace(store)
    # 在同一阶段（团员）放两名不同班级的成员，确保存在 2 个班级分组头行
    set_party_stage_bulk(store, USER, ["30004"], "团员", year="2025-2026", branch_id=first_id)
    page = _open_page(qapp, store)
    try:
        tuan_page = page.stage_pages[0]
        assert tuan_page.table.rowCount() == 2 + 2, "两个班级各应有一个分组头行"
        assert tuan_page.row_sid(0) is None
        assert tuan_page.table.item(0, 0).text().endswith("1 人")
        assert not (tuan_page.table.item(0, 0).flags() & Qt.ItemFlag.ItemIsSelectable)

        page._select_all_button.click()  # noqa: SLF001
        qapp.processEvents()
        assert tuan_page.selected_sids() == ["30001", "30004"]
        assert page._selection_note.text() == "已选 2 人"  # noqa: SLF001

        page._clear_selection_button.click()  # noqa: SLF001
        qapp.processEvents()
        assert tuan_page.selected_sids() == []
        assert page._selection_note.text() == "已选 0 人"  # noqa: SLF001
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_checkbox_multiselect_sync_and_breathing_frame(qapp, store, monkeypatch):
    first_id, _ = _seed_multi_branch_workspace(store)
    set_party_stage_bulk(
        store, USER, ["30002", "30003", "30004"], "团员", year="2025-2026", branch_id=first_id
    )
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
    first_id, _ = _seed_multi_branch_workspace(store)
    set_party_stage_bulk(store, USER, ["30002"], "团员", year="2025-2026", branch_id=first_id)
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
    set_party_stage_bulk(store, USER, ["30004"], "团员", year="2025-2026", branch_id=first_id)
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
        assert page.active_stage == "预备党员"
        assert set(page.stage_pages[PARTY_STAGES.index("预备党员")].selected_sids()) == {"30001", "30004"}
        members = {m.student_id: m for m in load_party_roster(store, USER, branch_id=first_id)}
        for sid in ("30001", "30004"):
            assert members[sid].stage == "预备党员"
            assert members[sid].year == "2025-2026"
            assert members[sid].since == "2025-05-04"
            assert members[sid].note == "统一发展"
        # 另一个支部完全不受影响
        assert load_party_roster(store, USER, branch_id=second_id) == []
        assert page.timeline.counts["预备党员"] == 2
        assert page.timeline.counts["团员"] == 0
        assert "已保存" in page._status.text()  # noqa: SLF001
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_batch_validation(qapp, store, message_spy):
    first_id, _second_id = _seed_multi_branch_workspace(store)
    set_party_stage_bulk(store, USER, ["30004"], "团员", branch_id=first_id)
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
        ccp_idx = PARTY_STAGES.index("中共党员")
        page.switch_stage("中共党员")
        page.stage_pages[ccp_idx].select_sids({"30003"})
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
        active_idx = PARTY_STAGES.index("入党积极分子")
        dev_idx = PARTY_STAGES.index("发展对象")
        page.switch_stage("入党积极分子")
        qapp.processEvents()
        row = _data_row_index(page, active_idx, "30002")
        table = page.stage_pages[active_idx].table
        table.scrollToItem(table.item(row, 0))
        qapp.processEvents()
        rect = table.visualItemRect(table.item(row, 0))
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        qapp.processEvents()

        assert page.stage_pages[active_idx].selected_sids() == ["30002"]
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

        assert page.active_stage == "发展对象"
        page._select_all_button.click()  # noqa: SLF001
        qapp.processEvents()
        assert page.stage_pages[dev_idx].selected_sids() == ["30002"]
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
    ccp_idx = PARTY_STAGES.index("中共党员")
    page.switch_stage("中共党员")
    qapp.processEvents()
    roster = page.stage_pages[ccp_idx]
    table = roster.table
    try:
        row = _data_row_index(page, ccp_idx, "30003")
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
    finally:
        page.close()
        page.deleteLater()
        qapp.setStyleSheet(prev_qss)
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 4b. 底部「新增成员」弹窗（搜索/班级筛选/跨筛选保选/防覆盖复核/批量加入）
# --------------------------------------------------------------------------- #
def test_party_add_members_dialog_search_filter_cross_selection_and_bulk_join(
    qapp, store, monkeypatch
):
    first_id, second_id = _seed_multi_branch_workspace(store)
    roster_store = StudentStore(store=store, username=USER)
    roster_store.add("30005", "待加戊", "软件2301")
    roster_store.add("30006", "待加己", "计科2303")
    roster_store.add("30007", "归档隐藏庚", "软件2301", archived=True)
    # 30005 在第二支部已有身份，但在第一支部未加入
    set_party_stage_bulk(
        store, USER, ["30005"], "入党积极分子", year="2025-2026", since="2025-03-01", branch_id=second_id
    )

    page = _open_page(qapp, store, size=(1160, 900))
    try:
        # 切到空阶段「发展对象」，验证底部「+ 新增成员」与空阶段按钮均可用
        page.switch_stage("发展对象")
        qapp.processEvents()
        assert page.add_members_button.isEnabled()
        assert page.add_members_button.text() == "+ 新增成员"

        # 弹窗列下标校验
        assert ADD_SELECT_COLUMN == ADD_MEMBER_COLUMN_TITLES.index("选择")
        assert ADD_NAME_COLUMN == ADD_MEMBER_COLUMN_TITLES.index("姓名")
        assert ADD_ID_COLUMN == ADD_MEMBER_COLUMN_TITLES.index("学号")
        assert ADD_CLASS_COLUMN == ADD_MEMBER_COLUMN_TITLES.index("班级")
        assert ADD_STAGE_COLUMN == ADD_MEMBER_COLUMN_TITLES.index("当前支部身份")
        assert ADD_OTHER_BRANCH_COLUMN == ADD_MEMBER_COLUMN_TITLES.index("其他支部状态")

        dlg = page.create_add_members_dialog()
        dlg.show()
        qapp.processEvents()
        try:
            # 1. 顶部路径、默认阶段、归档过滤与既有状态检查
            assert "人工智能与信息工程学院党委 / 本科生党总支" in dlg.branch_label.text()
            assert "计算机科学与技术本科生第一超长名称党支部" in dlg.branch_label.text()
            assert dlg.stage_combo.currentText() == "发展对象"

            visible_sids = [c.sid for c in dlg.visible_candidates()]
            assert "30007" not in visible_sids, "归档学生不应出现在新增成员候选列表"
            assert set(visible_sids) == {"30001", "30002", "30003", "30004", "30005", "30006"}

            row_30002 = dlg.find_row_by_sid("30002")
            cb_30002 = dlg.row_checkbox(row_30002)
            assert cb_30002 is not None and not cb_30002.isEnabled()
            assert dlg.table.item(row_30002, ADD_STAGE_COLUMN).text() == "入党积极分子"

            row_30005 = dlg.find_row_by_sid("30005")
            assert dlg.table.item(row_30005, ADD_STAGE_COLUMN).text() == "未加入"
            assert "软件工程本科生党支部（入党积极分子）" in dlg.table.item(row_30005, ADD_OTHER_BRANCH_COLUMN).text()

            # 点击禁用行不勾选且给清晰提示
            QTest.mouseClick(cb_30002, Qt.MouseButton.LeftButton)
            qapp.processEvents()
            assert "30002" not in dlg.selected_sids()

            # 2. 按学号/姓名搜索 + 班级筛选 + 跨筛选保留勾选
            dlg.search_edit.setText("30004")
            qapp.processEvents()
            assert [c.sid for c in dlg.visible_candidates()] == ["30004"]
            assert dlg.set_sid_checked("30004", True) is True

            # 切换到「软件2301」班（此时 30004 在「软件2302」被隐藏）并清空搜索词
            dlg.search_edit.clear()
            idx_2301 = dlg.class_combo.findData("软件2301")
            assert idx_2301 >= 0
            dlg.class_combo.setCurrentIndex(idx_2301)
            qapp.processEvents()
            assert "已选 1 人，其中 1 人因当前筛选条件隐藏" in dlg.selection_summary_label.text()

            # 全选可见：软件2301 只有 30005 未加入（30001/30002 已在当前支部），不应误勾已有成员
            QTest.mouseClick(dlg.select_visible_button, Qt.MouseButton.LeftButton)
            qapp.processEvents()
            assert set(dlg.selected_sids()) == {"30004", "30005"}
            assert "已选 2 人，其中 1 人因当前筛选条件隐藏" in dlg.selection_summary_label.text()
            assert "加入当前支部（2）" in dlg.submit_button.text()

            # 重置筛选后跨筛选勾选的 30004 和 30005 依然保留勾选
            QTest.mouseClick(dlg.clear_filter_button, Qt.MouseButton.LeftButton)
            qapp.processEvents()
            assert dlg.row_checkbox(dlg.find_row_by_sid("30004")).isChecked()
            assert dlg.row_checkbox(dlg.find_row_by_sid("30005")).isChecked()

            # 3. 校验拦截：缺学年度、非团员缺确立日期、未来日期
            assert dlg.submit() is False
            assert dlg.error_banner.isVisible() and "学年度" in dlg.error_label.text()
            assert set(dlg.selected_sids()) == {"30004", "30005"}

            dlg.year_combo.setCurrentIndex(dlg.year_combo.findData("2025-2026"))
            assert dlg.submit() is False
            assert "正式确立日期" in dlg.error_label.text()

            dlg.since_edit.setMaximumDate(QDate(2100, 1, 1))
            dlg.since_edit.setDate(QDate(2099, 1, 1))
            assert dlg.submit() is False
            assert "不能晚于今天" in dlg.error_label.text()
        finally:
            dlg.close()
            dlg.deleteLater()
            qapp.processEvents()

        # 4. 通过 open_add_members_dialog 真实批量提交并检查计数、阶段切换、选中态与信号联动
        spy = QSignalSpy(page.roster_changed)

        def _drive_add(self_dlg: PartyAddMembersDialog) -> int:
            self_dlg.set_sid_checked("30004", True)
            self_dlg.set_sid_checked("30006", True)
            self_dlg.stage_combo.setCurrentText("发展对象")
            self_dlg.year_combo.setCurrentIndex(self_dlg.year_combo.findData("2025-2026"))
            self_dlg.since_edit.setDate(QDate(2025, 4, 15))
            self_dlg.note_edit.setText("弹窗批量加入")
            assert self_dlg.submit() is True
            return int(self_dlg.result())

        monkeypatch.setattr(PartyAddMembersDialog, "exec", _drive_add)
        QTest.mouseClick(page.add_members_button, Qt.MouseButton.LeftButton)
        qapp.processEvents()

        assert spy.count() == 1
        assert page.active_stage == "发展对象"
        assert page.timeline.counts["发展对象"] == 2
        dev_idx = PARTY_STAGES.index("发展对象")
        assert set(page.stage_pages[dev_idx].selected_sids()) == {"30004", "30006"}
        roster_map = {m.student_id: m for m in load_party_roster(store, USER, branch_id=first_id)}
        assert roster_map["30004"].stage == "发展对象"
        assert roster_map["30006"].stage == "发展对象"
        assert roster_map["30006"].note == "弹窗批量加入"
        # 第二支部原本成员与阶段不受干扰
        second_map = {m.student_id: m for m in load_party_roster(store, USER, branch_id=second_id)}
        assert second_map["30005"].stage == "入党积极分子"
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_add_members_dialog_prevents_stale_overwrite_and_failure_preserves_state(
    qapp, store, monkeypatch
):
    first_id, _ = _seed_multi_branch_workspace(store)
    StudentStore(store=store, username=USER).add("30008", "后备辛", "软件2302")
    page = _open_page(qapp, store)
    try:
        dlg = page.create_add_members_dialog(default_stage="团员")
        dlg.show()
        qapp.processEvents()
        try:
            dlg.set_sid_checked("30004", True)
            dlg.set_sid_checked("30008", True)
            dlg.year_combo.setCurrentIndex(dlg.year_combo.findData("2025-2026"))
            dlg.note_edit.setText("防覆盖测试")

            # 模拟打开弹窗期间，30004 在外部已被加入当前支部
            set_party_stage_bulk(
                store, USER, ["30004"], "中共党员", year="2025-2026", since="2025-05-01", branch_id=first_id
            )
            assert dlg.submit() is False
            assert dlg.isVisible()
            assert dlg.error_banner.isVisible()
            assert "状态已变化" in dlg.error_label.text()
            assert "30004" not in dlg.selected_sids()
            assert dlg.selected_sids() == ["30008"]
            assert dlg.note_edit.text() == "防覆盖测试"
            assert {m.student_id: m.stage for m in load_party_roster(store, USER, branch_id=first_id)}["30004"] == "中共党员"

            # 模拟写入抛异常：保留当前勾选与表单输入允许重试
            def _boom(*_args, **_kwargs):
                raise RuntimeError("模拟写入异常")

            monkeypatch.setattr(party_module, "set_party_stage_bulk", _boom)
            assert dlg.submit() is False
            assert dlg.isVisible()
            assert "模拟写入异常" in dlg.error_label.text()
            assert dlg.selected_sids() == ["30008"]
            assert dlg.note_edit.text() == "防覆盖测试"
        finally:
            dlg.close()
            dlg.deleteLater()
            qapp.processEvents()
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_add_members_dialog_lock_intercepts_race_between_recheck_and_write(
    qapp, store, monkeypatch
):
    """P1 竞态回归：状态复核通过后、批量写入进锁前发生外部并发写入/归档时必须原子拦截，
    保证原党员身份与备注零丢失、同批未冲突学生零部分落盘，并刷新弹窗剔除冲突勾选。
    """
    first_id, _ = _seed_multi_branch_workspace(store)
    roster_store = StudentStore(store=store, username=USER)
    roster_store.add("30008", "后备辛", "软件2302")
    roster_store.add("30009", "归档壬", "软件2301")
    roster_store.add("30010", "后备癸", "软件2301")
    page = _open_page(qapp, store)
    try:
        # 1. 复核后至写入前外部将 30004 写入「中共党员 + 原备注」
        dlg = page.create_add_members_dialog(default_stage="团员")
        dlg.show()
        qapp.processEvents()
        try:
            dlg.set_sid_checked("30004", True)
            dlg.set_sid_checked("30008", True)
            dlg.year_combo.setCurrentIndex(dlg.year_combo.findData("2025-2026"))
            dlg.note_edit.setText("新加团员备注")

            orig_bulk = party_module.set_party_stage_bulk
            branch_path = user_file(store, USER, PARTY_BRANCHES_FILE)
            race_injected = {"done": False}
            seen_flags: list[tuple[bool, bool]] = []

            def _raced_existing_bulk(*args, **kwargs):
                seen_flags.append(
                    (bool(kwargs.get("reject_existing")), bool(kwargs.get("require_active")))
                )
                if not race_injected["done"]:
                    race_injected["done"] = True
                    # 模拟在 dialog.submit() 完成 _reload_candidates 预检之后、
                    # 真正调用 set_party_stage_bulk 进入 ROSTER_WRITE_LOCK 之前插入的外部写入
                    orig_bulk(
                        store,
                        USER,
                        ["30004"],
                        "中共党员",
                        note="原党员核心备注",
                        year="2024-2025",
                        since="2024-09-01",
                        branch_id=first_id,
                    )
                return orig_bulk(*args, **kwargs)

            monkeypatch.setattr(party_module, "set_party_stage_bulk", _raced_existing_bulk)
            assert dlg.submit() is False
            assert race_injected["done"] is True
            assert seen_flags == [(True, True)]
            assert dlg.isVisible()
            assert dlg.error_banner.isVisible()
            assert "已在当前支部" in dlg.error_label.text()
            assert "30004" in dlg.error_label.text()

            # 原党员身份与备注毫发无损，且同批 30008 也未部分写入
            roster_map = {m.student_id: m for m in load_party_roster(store, USER, branch_id=first_id)}
            assert roster_map["30004"].stage == "中共党员"
            assert roster_map["30004"].note == "原党员核心备注"
            assert roster_map["30004"].year == "2024-2025"
            assert roster_map["30004"].since == "2024-09-01"
            assert "30008" not in roster_map

            # 列表已刷新：30004 变更为当前支部成员禁选且勾选被剔除，30008 与表单输入完整保留
            row_30004 = dlg.find_row_by_sid("30004")
            assert row_30004 >= 0
            assert not dlg.row_checkbox(row_30004).isEnabled()
            assert dlg.table.item(row_30004, ADD_STAGE_COLUMN).text() == "中共党员"
            assert dlg.selected_sids() == ["30008"]
            assert "加入当前支部（1）" in dlg.submit_button.text()
            assert dlg.note_edit.text() == "新加团员备注"
            assert dlg.year_combo.currentData() == "2025-2026"

            # 直接重试剩余勾选 30008 可正常写入，且不会覆盖 30004
            assert dlg.submit() is True
            roster_after = {m.student_id: m for m in load_party_roster(store, USER, branch_id=first_id)}
            assert roster_after["30004"].stage == "中共党员"
            assert roster_after["30004"].note == "原党员核心备注"
            assert roster_after["30008"].stage == "团员"
            assert roster_after["30008"].note == "新加团员备注"
        finally:
            dlg.close()
            dlg.deleteLater()
            qapp.processEvents()

        # 2. 复核后至写入前外部将 30009 设为归档：原子拒绝、零落盘、移除归档候选且保留 30010 勾选
        dlg2 = page.create_add_members_dialog(default_stage="团员")
        dlg2.show()
        qapp.processEvents()
        try:
            dlg2.set_sid_checked("30009", True)
            dlg2.set_sid_checked("30010", True)
            dlg2.year_combo.setCurrentIndex(dlg2.year_combo.findData("2025-2026"))
            dlg2.note_edit.setText("归档竞态备注")

            orig_bulk2 = set_party_stage_bulk
            before_bytes = branch_path.read_bytes()
            archive_injected = {"done": False}

            def _raced_archived_bulk(*args, **kwargs):
                if not archive_injected["done"]:
                    archive_injected["done"] = True
                    roster_store.update("30009", archived=True)
                return orig_bulk2(*args, **kwargs)

            monkeypatch.setattr(party_module, "set_party_stage_bulk", _raced_archived_bulk)
            assert dlg2.submit() is False
            assert archive_injected["done"] is True
            assert branch_path.read_bytes() == before_bytes, "归档冲突时整个支部载荷应零落盘"
            assert dlg2.isVisible()
            assert dlg2.error_banner.isVisible()
            assert "已归档" in dlg2.error_label.text()
            assert "30009" in dlg2.error_label.text()
            assert dlg2.find_row_by_sid("30009") == -1
            assert dlg2.selected_sids() == ["30010"]
            assert dlg2.note_edit.text() == "归档竞态备注"

            # 3. 模拟预检通过、写入报冲突后，二次刷新拉取候选列表发生异常：
            #    仍需剔除异常携带的冲突学号并保持弹窗打开
            orig_reload = dlg2._reload_candidates  # noqa: SLF001
            reload_calls = {"n": 0}

            def _direct_conflict(*_args, **_kwargs):
                raise PartyMemberConflictError(
                    ["30010"],
                    existing_student_ids=["30010"],
                    branch_id=first_id,
                )

            def _reload_fail_on_second():
                reload_calls["n"] += 1
                if reload_calls["n"] == 1:
                    return orig_reload()
                raise RuntimeError("刷新临时异常")

            monkeypatch.setattr(party_module, "set_party_stage_bulk", _direct_conflict)
            monkeypatch.setattr(dlg2, "_reload_candidates", _reload_fail_on_second)
            assert dlg2.submit() is False
            assert reload_calls["n"] == 2
            assert dlg2.isVisible()
            assert dlg2.selected_sids() == []
            assert "已在当前支部" in dlg2.error_label.text()
            assert dlg2.note_edit.text() == "归档竞态备注"
        finally:
            dlg2.close()
            dlg2.deleteLater()
            qapp.processEvents()
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 4c. 旧版党建待迁入提示横幅与弹窗明细精确对齐（#164 + #165）
# --------------------------------------------------------------------------- #
def test_legacy_pending_banner_and_import_dialog_exact_alignment(qapp, store):
    first_id, _ = _seed_multi_branch_workspace(store)
    roster = StudentStore(store=store, username=USER)
    # 先验证无旧版数据时彻底隐藏横幅与历史面板
    page = _open_page(qapp, store)
    try:
        assert not page._legacy_banner.isVisible()  # noqa: SLF001
        assert page.legacy_records == ()
        clean_dlg = page.create_import_dialog()
        clean_dlg.show()
        qapp.processEvents()
        try:
            assert not clean_dlg.legacy_panel.isVisible()
            assert not clean_dlg.legacy_detail_table.isVisible()
            assert clean_dlg.legacy_records() == ()
        finally:
            clean_dlg.close()
            clean_dlg.deleteLater()
            qapp.processEvents()

        # 构造混合旧版待迁入数据：1 条归档待迁 + 1 条在册待迁 + 1 条缺少学号不可迁
        roster.add("30009", "归档旧员", "软件2301", archived=True)
        set_party_stage(store, USER, "30009", "预备党员", note="归档备注", year="2024-2025")
        set_party_stage(store, USER, "30004", "团员", year="2025-2026")
        raw = load_user_json(store, USER, STUDENTS_FILE, strict=True)
        raw["rows"]["name:缺学号旧人"] = {
            "student_id": "name:缺学号旧人",
            "name": "缺学号旧人",
            "class_name": "软件2302",
            "archived": False,
            "party_stage": "入党积极分子",
            "party_note": "",
            "party_year": "2024-2025",
            "party_since": "2024-06-01",
            "updated_at": "2025-01-01T00:00:00",
        }
        save_user_json(store, USER, STUDENTS_FILE, raw)

        page.reload()
        qapp.processEvents()
        assert page._legacy_banner.isVisible()  # noqa: SLF001
        assert len(page.legacy_records) == 3
        banner_text = page._legacy_banner_label.text()  # noqa: SLF001
        assert "2 条可迁入旧版党建记录" in banner_text
        assert "1 条缺少学号" in banner_text

        # 点开弹窗：可见明细条数 == 3（含 2 条可迁入 + 1 条缺学号不可迁原因）
        dlg = page.create_import_dialog()
        dlg.show()
        qapp.processEvents()
        try:
            assert dlg.legacy_panel.isVisible()
            assert dlg.legacy_detail_table.isVisible()
            assert [
                dlg.legacy_detail_table.horizontalHeaderItem(i).text()
                for i in range(len(LEGACY_COLUMN_TITLES))
            ] == list(LEGACY_COLUMN_TITLES)
            assert dlg.legacy_detail_table.rowCount() == len(page.legacy_records) == 3

            table_rows = [
                [dlg.legacy_detail_table.item(r, c).text() for c in range(len(LEGACY_COLUMN_TITLES))]
                for r in range(dlg.legacy_detail_table.rowCount())
            ]
            assert any("30004" in row[1] and "可迁入" in row[4] for row in table_rows)
            assert any("30009" in row[1] and "归档学生" in row[4] for row in table_rows)
            assert any("缺学号旧人" in row[0] and "不可迁入" in row[4] and "缺少学号" in row[4] for row in table_rows)

            # 已有支部下无需重新粘贴组织架构文本，可直接选择已有支部迁入可迁入的 2 条记录
            idx = dlg.legacy_combo.findData(first_id)
            assert idx >= 0
            dlg.legacy_combo.setCurrentIndex(idx)
            assert dlg.submit_button.text() == "确认迁入旧记录"
            assert dlg.submit() is True
        finally:
            dlg.close()
            dlg.deleteLater()
            qapp.processEvents()

        # 迁入前 2 条有效记录后，工作区仅剩第 3 条缺学号记录（可迁入 0 条）：
        # 页 1 提示横幅必须彻底隐藏；点开导入弹窗仍可查看该缺学号不可迁明细
        page.reload()
        qapp.processEvents()
        assert len(page.legacy_records) == 1
        assert page.legacy_records[0].missing_sid is True
        assert not page._legacy_banner.isVisible()  # noqa: SLF001

        mid_dlg = page.create_import_dialog()
        mid_dlg.show()
        qapp.processEvents()
        try:
            assert mid_dlg.legacy_panel.isVisible()
            assert mid_dlg.legacy_detail_table.rowCount() == 1
            assert not mid_dlg.legacy_combo.isEnabled()
            assert mid_dlg.submit() is False
        finally:
            mid_dlg.close()
            mid_dlg.deleteLater()
            qapp.processEvents()

        # 补齐第 3 条缺少学号记录并再次迁入完成后，横幅恢复并在迁入后彻底隐藏
        raw = load_user_json(store, USER, STUDENTS_FILE, strict=True)
        rec = raw["rows"].pop("name:缺学号旧人")
        rec["student_id"] = "sid:30010"
        raw["rows"]["sid:30010"] = rec
        save_user_json(store, USER, STUDENTS_FILE, raw)

        page.reload()
        qapp.processEvents()
        assert page._legacy_banner.isVisible()  # noqa: SLF001
        assert len(page.legacy_records) == 1
        assert "1 条旧版党建记录" in page._legacy_banner_label.text()  # noqa: SLF001

        final_dlg = page.create_import_dialog()
        final_dlg.show()
        qapp.processEvents()
        try:
            assert final_dlg.legacy_detail_table.rowCount() == 1
            final_dlg.legacy_combo.setCurrentIndex(final_dlg.legacy_combo.findData(first_id))
            assert final_dlg.submit() is True
        finally:
            final_dlg.close()
            final_dlg.deleteLater()
            qapp.processEvents()

        page.reload()
        qapp.processEvents()
        assert page.legacy_records == ()
        assert not page._legacy_banner.isVisible()  # noqa: SLF001
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_legacy_only_missing_sid_hides_banner_and_empty_card_migration_prompt(qapp, tmp_path):
    """P2 缺学号独占回归：仅剩缺学号记录（可迁入 0 条）时页 0 空态恢复常规导入且页 1 彻底隐藏横幅，
    补齐学号后两处引导自动恢复并在迁入完成后再次隐藏。
    """
    solo_store = CryptoStore(tmp_path / "solo_missing_sid", iterations=2000)
    solo_store.register(USER, PASSWORD)
    raw = load_user_json(solo_store, USER, STUDENTS_FILE, default=None)
    if not isinstance(raw, dict):
        raw = {"schema": 1, "rows": {}}
    raw.setdefault("rows", {})["name:独占无学号"] = {
        "student_id": "name:独占无学号",
        "name": "独占无学号",
        "class_name": "计科2301",
        "archived": False,
        "party_stage": "入党积极分子",
        "party_note": "独占缺学号备注",
        "party_year": "2024-2025",
        "party_since": "2024-06-15",
        "updated_at": "2025-01-01T00:00:00",
    }
    save_user_json(solo_store, USER, STUDENTS_FILE, raw)

    # 1. 页 0 无支部下仅有缺学号旧记录（可迁入 0 条）：不展示「待迁入」引导，恢复常规空态卡
    page0 = _open_page(qapp, solo_store)
    try:
        assert page0.is_empty_workspace
        assert len(page0.legacy_records) == 1
        assert page0.legacy_records[0].missing_sid is True
        assert page0.empty_card.action_text == "批量导入党支部"
        assert "迁入" not in page0.empty_card.subtitle
        assert not page0._legacy_banner.isVisible()  # noqa: SLF001

        # 补齐学号后页 0 恢复「导入党支部并迁入」引导
        raw_fixed = load_user_json(solo_store, USER, STUDENTS_FILE, strict=True)
        fixed_rec = raw_fixed["rows"].pop("name:独占无学号")
        fixed_rec["student_id"] = "sid:30098"
        raw_fixed["rows"]["sid:30098"] = fixed_rec
        save_user_json(solo_store, USER, STUDENTS_FILE, raw_fixed)

        page0.reload()
        qapp.processEvents()
        assert page0.is_empty_workspace
        assert page0.empty_card.action_text == "导入党支部并迁入"
        assert "1 条旧版党建记录" in page0.empty_card.subtitle
    finally:
        page0.close()
        page0.deleteLater()
        qapp.processEvents()

    # 2. 页 1 已有支部下仅有缺学号旧记录（可迁入 0 条）：横幅彻底隐藏；补齐学号后恢复并可迁入
    ws_store = CryptoStore(tmp_path / "ws_missing_sid", iterations=2000)
    ws_store.register(USER, PASSWORD)
    branch_id = create_party_branches(
        ws_store,
        USER,
        [{"name": "计科第一党支部", "org_path": "学院党委", "parent_org": "学院党委"}],
    )[0]
    raw_ws = {"schema": 1, "rows": {
        "name:工作区无学号": {
            "student_id": "name:工作区无学号",
            "name": "工作区无学号",
            "class_name": "计科2301",
            "archived": False,
            "party_stage": "团员",
            "party_note": "",
            "party_year": "2024-2025",
            "party_since": "",
            "updated_at": "2025-01-01T00:00:00",
        }
    }}
    save_user_json(ws_store, USER, STUDENTS_FILE, raw_ws)

    page1 = _open_page(qapp, ws_store)
    try:
        assert not page1.is_empty_workspace
        assert len(page1.legacy_records) == 1
        assert page1.legacy_records[0].missing_sid is True
        assert not page1._legacy_banner.isVisible()  # noqa: SLF001

        raw_ws2 = load_user_json(ws_store, USER, STUDENTS_FILE, strict=True)
        rec_ws2 = raw_ws2["rows"].pop("name:工作区无学号")
        rec_ws2["student_id"] = "sid:30099"
        raw_ws2["rows"]["sid:30099"] = rec_ws2
        save_user_json(ws_store, USER, STUDENTS_FILE, raw_ws2)

        page1.reload()
        qapp.processEvents()
        assert page1._legacy_banner.isVisible()  # noqa: SLF001
        assert "1 条旧版党建记录" in page1._legacy_banner_label.text()  # noqa: SLF001

        dlg = page1.create_import_dialog()
        dlg.show()
        qapp.processEvents()
        try:
            assert dlg.legacy_detail_table.rowCount() == 1
            dlg.legacy_combo.setCurrentIndex(dlg.legacy_combo.findData(branch_id))
            assert dlg.submit() is True
        finally:
            dlg.close()
            dlg.deleteLater()
            qapp.processEvents()

        page1.reload()
        qapp.processEvents()
        assert page1.legacy_records == ()
        assert not page1._legacy_banner.isVisible()  # noqa: SLF001
        assert [m.student_id for m in load_party_roster(ws_store, USER, branch_id=branch_id)] == ["30099"]
    finally:
        page1.close()
        page1.deleteLater()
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
        party_page.switch_stage("中共党员")
        ccp_idx = PARTY_STAGES.index("中共党员")
        party_page.stage_pages[ccp_idx].select_sids({"30001"})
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
            combo = page.branch_selector
            for r in range(combo.model().rowCount()):
                item = combo.model().item(r)
                if item is not None:
                    if item.text():
                        texts.append(item.text())
                    if item.toolTip():
                        texts.append(item.toolTip())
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
        "PartyMemberConflictError",
        "PartyOrgNode",
        "build_party_org_tree",
        "flatten_party_org_tree",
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
                if mod is party_module:
                    assert not _has_emoji(n.value), (
                        f"{mod_path.name} 禁止任何 emoji 或非矢量符号字符: {n.value!r}"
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
            win.party_page.branch_selector,
            win.party_page._import_branches_button,  # noqa: SLF001
            win.party_page._branch_org_label,  # noqa: SLF001
            win.party_page.timeline,
            win.party_page.add_members_button,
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

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QApplication, QPushButton
from core.crypto_store import CryptoStore
from core.database import StudentStore
from core.party import create_party_branches, set_party_stage, set_party_stage_bulk
from ui.pages.party_page import PartyPage, _PartyOrgTreeDelegate, _ROLE_IS_BRANCH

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
set_party_stage(store, "dpi_user", "40002", "团员", year="2025-2026")
branches = create_party_branches(store, "dpi_user", [
    {{"name": "计算机科学与技术本科生第一超长名称党支部", "org_path": "学院党委 / 本科生党总支", "parent_org": "本科生党总支"}},
    {{"name": "计算机本科生第二党支部", "org_path": "学院党委 / 本科生党总支", "parent_org": "本科生党总支"}},
])
set_party_stage_bulk(store, "dpi_user", ["40001"], "预备党员", year="2025-2026", since="2025-05-04", branch_id=branches[0])
page.reload()
app.processEvents()

assert not page.is_empty_workspace
assert len(page.stage_pages) == 5
combo = page.branch_selector
assert combo.height() == 36
assert combo.width() >= 220
assert page._import_branches_button.height() == 36
assert abs(page._import_branches_button.x() - (combo.x() + combo.width()) - 12) <= 2

combo.showPopup()
app.processEvents()
view = combo.view()
assert view.isVisible()
assert 360 <= view.width() <= 520
assert view.height() <= 360
for r in range(combo.model().rowCount()):
    idx = combo.model().index(r, 0)
    row_rect = view.visualRect(idx)
    assert row_rect.height() == 36
    is_branch = bool(idx.data(_ROLE_IS_BRANCH))
    if not is_branch:
        assert not (combo.model().item(r).flags() & Qt.ItemFlag.ItemIsSelectable)
assert _PartyOrgTreeDelegate.indent_left_for_depth(1) - _PartyOrgTreeDelegate.indent_left_for_depth(0) == 16
assert _PartyOrgTreeDelegate.indent_left_for_depth(2) - _PartyOrgTreeDelegate.indent_left_for_depth(1) == 16
popup_shot = view.grab()
assert popup_shot.devicePixelRatio() >= 1.45
combo.hidePopup()
app.processEvents()

for rect in page.timeline.node_rects().values():
    assert rect.width() >= 44 and rect.height() >= 56
assert page._import_branches_button.width() >= page._import_branches_button.minimumSizeHint().width()
assert page._save_button.width() >= page._save_button.minimumSizeHint().width()
assert page.add_members_button.isVisible()
assert page.add_members_button.width() >= QFontMetrics(page.add_members_button.font()).horizontalAdvance(page.add_members_button.text()) + 8
assert page._search_edit.height() >= 30
shot1 = page.grab()
assert shot1.devicePixelRatio() >= 1.45

# 验证「新增成员」弹窗在 150% DPI 下按钮与表格零裁切
add_dlg = page.create_add_members_dialog()
add_dlg.show()
for _ in range(4):
    app.processEvents()
assert add_dlg.width() <= 1280 and add_dlg.height() <= 720
for btn in add_dlg.findChildren(QPushButton):
    if btn.isVisible():
        fm = QFontMetrics(btn.font())
        assert btn.width() >= fm.horizontalAdvance(btn.text()) + 8
        assert btn.height() >= fm.height() + 4
add_shot = add_dlg.grab()
assert add_shot.devicePixelRatio() >= 1.45
add_dlg.close()

# 验证带旧版明细表的「批量导入党支部」弹窗在 150% DPI 下零裁切
imp_dlg = page.create_import_dialog()
imp_dlg.show()
for _ in range(4):
    app.processEvents()
assert imp_dlg.legacy_detail_table.isVisible()
assert imp_dlg.legacy_detail_table.rowCount() == 1
assert imp_dlg.rect().contains(imp_dlg.legacy_panel.geometry())
for btn in imp_dlg.findChildren(QPushButton):
    if btn.isVisible():
        fm = QFontMetrics(btn.font())
        assert btn.width() >= fm.horizontalAdvance(btn.text()) + 8
imp_dlg.close()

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
