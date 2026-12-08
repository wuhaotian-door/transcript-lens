"""v2.2.0 前端 F2：党建批量粘贴组织解析与层级待确认弹窗测试。

覆盖：
* 静态红线：零 QGraphicsOpacityEffect / QGraphicsDropShadowEffect、零硬编码 hex、
  零 emoji / Markdown / 版本号 / 激活词残留；
* 标准解析预览（立即解析 + 防抖自动解析）、超长 org_path 省略与完整 toolTip、超限文本错误提示；
* 歧义项默认不勾选且禁用防误触、人工确认解锁并勾选、撤销确认、全选有效项 / 清空勾选；
* 历史迁入面板显隐条件、下拉选项联动（暂不迁入 + 已勾选草稿 temp_id + 已有 branch_id）、
  取消勾选后自动安全回退；
* 提交回调 on_submit 传参契约、空勾选拦截、回调抛异常时保留现场不关窗并支持直接重试；
* 150% DPI（QT_SCALE_FACTOR=1.5）子进程真实缩放几何与零裁切验证。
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
from PySide6.QtCore import Qt
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QWidget,
)

from core.party_branch_parser import ORG_PATH_SEPARATOR
from ui import dialogs as dialogs_pkg
from ui.dialogs import party_branch_import_dialog as dialog_module
from ui.dialogs.party_branch_import_dialog import (
    ACTION_COLUMN,
    COLUMN_TITLES,
    NAME_COLUMN,
    ORG_PATH_COLUMN,
    PartyBranchImportDialog,
    SELECT_COLUMN,
    STATUS_COLUMN,
)
from ui.materials import breathing_clock, reset_materials_runtime_for_tests

REPO_ROOT = Path(__file__).resolve().parents[1]
_MARKDOWN_PATTERNS = ("**", "__", "`")
_VERSION_LITERAL_RE = re.compile(r"^v?\d+\.\d+(?:\.\d+)*$")
_HEX_COLOR_RE = re.compile(r"#[0-9A-Fa-f]{6}\b")
_REVIVED_STEMS = ("activation", "activate", "active_version", "activated_year")


def _has_disallowed_emoji(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if code >= 0x1F000 or code in (0xFE0F, 0x200D) or (0x2600 <= code <= 0x27BF):
            return True
    return False


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def clean_runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("TL_UI_STATE", str(tmp_path / "ui_state.ini"))
    reset_materials_runtime_for_tests()
    yield
    reset_materials_runtime_for_tests()


# --------------------------------------------------------------------------- #
# 静态红线与导出检查
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("module", (dialogs_pkg, dialog_module))
def test_party_import_dialog_static_redlines(module) -> None:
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

    assert _HEX_COLOR_RE.findall(source) == [], f"{path.name} 不得硬编码 hex 色值，须读取 ui.tokens"

    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in (
            "QGraphicsOpacityEffect",
            "QGraphicsDropShadowEffect",
        ):
            raise AssertionError(f"{path.name} 禁止引用 {node.id}")
        if isinstance(node, ast.Attribute) and node.attr in ("graphicsEffect", "setGraphicsEffect"):
            raise AssertionError(f"{path.name} 禁止调用 {node.attr}")
        for attr in ("id", "attr", "arg", "name"):
            val = getattr(node, attr, None)
            if isinstance(val, str):
                low = val.lower()
                assert not any(stem in low for stem in _REVIVED_STEMS), f"{path.name} 禁止标识符 {val}"
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) in docstrings:
                continue
            text = node.value
            assert "激活" not in text, f"{path.name} 文案禁止出现激活字样: {text!r}"
            assert not _VERSION_LITERAL_RE.match(text.strip()), f"{path.name} 禁止硬编码版本号 {text!r}"
            assert not _has_disallowed_emoji(text), f"{path.name} 禁止 emoji: {text!r}"
            for mark in _MARKDOWN_PATTERNS:
                assert mark not in text, f"{path.name} 文案禁止 Markdown 记号 {mark!r}: {text!r}"


def test_party_import_dialog_import_zero_side_effect() -> None:
    reset_materials_runtime_for_tests()
    assert breathing_clock(create=False) is None
    assert dialogs_pkg.PartyBranchImportDialog is PartyBranchImportDialog
    assert breathing_clock(create=False) is None


def test_column_indices_derived_from_column_titles() -> None:
    assert COLUMN_TITLES == ("选择", "支部名称", "所属上级路径", "状态与说明", "操作")
    assert SELECT_COLUMN == COLUMN_TITLES.index("选择")
    assert NAME_COLUMN == COLUMN_TITLES.index("支部名称")
    assert ORG_PATH_COLUMN == COLUMN_TITLES.index("所属上级路径")
    assert STATUS_COLUMN == COLUMN_TITLES.index("状态与说明")
    assert ACTION_COLUMN == COLUMN_TITLES.index("操作")


# --------------------------------------------------------------------------- #
# 标准解析预览、防抖、长路径省略与错误防御
# --------------------------------------------------------------------------- #


def test_standard_parse_preview_debounce_and_long_org_path_elision(qapp) -> None:
    dialog = PartyBranchImportDialog(debounce_ms=40)
    dialog.show()
    qapp.processEvents()
    try:
        # 确认整个弹窗树中零 graphicsEffect
        for widget in [dialog, *dialog.findChildren(QWidget)]:
            eff = widget.graphicsEffect()
            assert eff is None
            assert not isinstance(eff, QGraphicsOpacityEffect)
            assert not isinstance(eff, QGraphicsDropShadowEffect)

        long_college = "人工智能与交叉科学学院教学科研综合改革试点委员会党委"
        long_general = "拔尖创新人才本研贯通培养联合实验班年级总支部党总支"
        raw = (
            f"{long_college}\n"
            f"├── {long_general}\n"
            "│   ├── 智算第一党支部\n"
            "│   └── 智算第二党支部\n"
            "└── 教工党支部\n"
        )
        # 测试防抖自动解析
        dialog.paste_edit.setPlainText(raw)
        assert dialog.drafts() == ()
        QTest.qWait(120)
        qapp.processEvents()

        drafts = dialog.drafts()
        assert [d.name for d in drafts] == ["智算第一党支部", "智算第二党支部", "教工党支部"]
        assert dialog.preview_table.rowCount() == 3

        # 全部正常项默认勾选，状态列显示「正常」，无「确认层级」按钮
        for row in range(3):
            cb = dialog.row_checkbox(row)
            assert cb is not None and cb.isEnabled() and cb.isChecked()
            assert dialog.row_confirm_button(row) is None

        # 验证超长 org_path 被省略显示且 toolTip 完整保留
        expected_long_path = f"{long_college}{ORG_PATH_SEPARATOR}{long_general}"
        path_item = dialog.preview_table.item(0, ORG_PATH_COLUMN)
        assert path_item is not None
        assert path_item.toolTip() == expected_long_path
        assert "…" in path_item.text()
        assert len(path_item.text()) < len(expected_long_path)

        # 超出 5000 行报错但弹窗不崩溃、原文保留
        too_many = "第一党支部\n" * 5001
        dialog.set_raw_text(too_many, parse_now=True)
        assert dialog.raw_text() == too_many
        assert dialog.error_banner.isVisible()
        assert "5000" in dialog.error_text()
        assert dialog.drafts() == ()

        # 点击「清空」与「填入示例」按钮后点击「解析」按钮均可正常联动
        QTest.mouseClick(dialog.clear_text_button, Qt.MouseButton.LeftButton)
        qapp.processEvents()
        assert dialog.raw_text() == ""
        assert dialog.drafts() == ()
        assert not dialog.error_banner.isVisible()

        QTest.mouseClick(dialog.sample_button, Qt.MouseButton.LeftButton)
        qapp.processEvents()
        assert len(dialog.drafts()) >= 3

        dialog.paste_edit.setPlainText("独立第一党支部\n独立第二党支部")
        QTest.mouseClick(dialog.parse_button, Qt.MouseButton.LeftButton)
        qapp.processEvents()
        assert [d.name for d in dialog.drafts()] == ["独立第一党支部", "独立第二党支部"]
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 歧义项默认不勾选、人工确认解锁、全选有效项 / 清空勾选
# --------------------------------------------------------------------------- #


def test_ambiguous_items_require_manual_confirm_and_bulk_selection(qapp) -> None:
    raw = (
        "理学院党委\n"
        "  物理党支部\n"
        "  化学党支部\n"
        "    化学第二党支部\n"
        "数学党支部\n"
        "  第一党小组\n"
        "体育学院党委\n"
    )
    dialog = PartyBranchImportDialog(initial_text=raw, debounce_ms=0)
    dialog.show()
    qapp.processEvents()
    try:
        drafts = dialog.drafts()
        names = [d.name for d in drafts]
        assert names == ["物理党支部", "化学党支部", "化学第二党支部", "数学党支部", "第一党小组", "体育学院党委"]

        # 物理(0)、化学(1)、数学(3) 为正常默认勾选；化学第二(2)、第一党小组(4)、体育学院党委(5) 为歧义默认不勾选
        expected_ambiguous = {2, 4, 5}
        for row, draft in enumerate(drafts):
            cb = dialog.row_checkbox(row)
            btn = dialog.row_confirm_button(row)
            assert cb is not None
            if row in expected_ambiguous:
                assert draft.ambiguous is True
                assert not cb.isChecked()
                assert not cb.isEnabled(), "未人工确认前歧义项勾选框必须禁用防误勾"
                assert btn is not None and btn.text() == "确认层级"
                assert not dialog.is_row_confirmed(row)
            else:
                assert draft.ambiguous is False
                assert cb.isEnabled() and cb.isChecked()
                assert btn is None
                assert dialog.is_row_confirmed(row)

        assert [d.name for d in dialog.checked_drafts()] == ["物理党支部", "化学党支部", "数学党支部"]

        # 尝试点击禁用中的歧义项勾选框或直接调用 setChecked(True)，均不可勾选
        cb_ambig = dialog.row_checkbox(5)
        assert cb_ambig is not None
        QTest.mouseClick(cb_ambig, Qt.MouseButton.LeftButton)
        qapp.processEvents()
        assert not cb_ambig.isChecked()
        cb_ambig.setChecked(True)
        qapp.processEvents()
        assert not cb_ambig.isChecked()
        assert all(d.name != "体育学院党委" for d in dialog.checked_drafts())

        # 清空勾选 -> 全不选
        QTest.mouseClick(dialog.clear_selection_button, Qt.MouseButton.LeftButton)
        qapp.processEvents()
        assert dialog.checked_drafts() == []

        # 全选有效项 -> 只勾正常项，未确认歧义项绝不被选中
        QTest.mouseClick(dialog.select_valid_button, Qt.MouseButton.LeftButton)
        qapp.processEvents()
        assert [d.name for d in dialog.checked_drafts()] == ["物理党支部", "化学党支部", "数学党支部"]
        for row in expected_ambiguous:
            assert not dialog.is_row_checked(row)

        # 点击第 4 行（第一党小组）的「确认层级」按钮 -> 人工确认并自动勾选，按钮变为「撤销确认」
        confirm_btn = dialog.row_confirm_button(4)
        assert confirm_btn is not None
        QTest.mouseClick(confirm_btn, Qt.MouseButton.LeftButton)
        qapp.processEvents()

        assert dialog.is_row_confirmed(4)
        assert dialog.is_row_checked(4)
        cb_group = dialog.row_checkbox(4)
        assert cb_group is not None and cb_group.isEnabled() and cb_group.isChecked()
        assert confirm_btn.text() == "撤销确认"
        assert [d.name for d in dialog.checked_drafts()] == [
            "物理党支部", "化学党支部", "数学党支部", "第一党小组"
        ]

        # 再次点击「撤销确认」 -> 退回未确认、取消勾选且禁用复选框
        QTest.mouseClick(confirm_btn, Qt.MouseButton.LeftButton)
        qapp.processEvents()
        assert not dialog.is_row_confirmed(4)
        assert not dialog.is_row_checked(4)
        assert not cb_group.isEnabled()
        assert confirm_btn.text() == "确认层级"
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 历史迁入选项显隐与动态联动
# --------------------------------------------------------------------------- #


def test_legacy_migration_panel_visibility_and_dynamic_options(qapp) -> None:
    # 无历史数据时隐藏迁入面板，返回空串
    no_legacy = PartyBranchImportDialog(
        has_legacy_data=False,
        legacy_count=0,
        existing_branches=[("b-1", "已有支部A")],
        initial_text="第一党支部",
    )
    no_legacy.show()
    qapp.processEvents()
    try:
        assert not no_legacy.legacy_panel.isVisible()
        assert no_legacy.migrate_target() == ""
    finally:
        no_legacy.close()
        no_legacy.deleteLater()
        qapp.processEvents()

    # 有历史数据时展示「将历史党建记录（N 条）迁入」+ 下拉联动
    raw = "信息学院党委\n  第一党支部\n  第二党支部\n"
    dialog = PartyBranchImportDialog(
        has_legacy_data=True,
        legacy_count=27,
        existing_branches=[("branch-exist-01", "信工教师党支部")],
        initial_text=raw,
    )
    dialog.show()
    qapp.processEvents()
    try:
        assert dialog.legacy_panel.isVisible()
        assert "将历史党建记录（27 条）迁入" in dialog.findChild(
            type(dialog._legacy_label), "LegacyMigrateLabel"
        ).text()

        combo = dialog.legacy_combo
        items_data = [combo.itemData(i) for i in range(combo.count())]
        assert items_data == ["", "draft-001", "draft-002", "branch-exist-01"]
        assert combo.itemText(0) == "暂不迁入"

        # 选择新建草稿 draft-001
        idx_d1 = combo.findData("draft-001")
        combo.setCurrentIndex(idx_d1)
        assert dialog.migrate_target() == "draft-001"

        # 取消勾选第 1 行（draft-002），选中的 draft-001 应继续保留
        cb_row1 = dialog.row_checkbox(1)
        assert cb_row1 is not None
        cb_row1.setChecked(False)
        qapp.processEvents()
        assert [combo.itemData(i) for i in range(combo.count())] == ["", "draft-001", "branch-exist-01"]
        assert dialog.migrate_target() == "draft-001"

        # 取消勾选第 0 行（draft-001），当前所选的 draft-001 不可再用，应自动回退到「暂不迁入」
        cb_row0 = dialog.row_checkbox(0)
        assert cb_row0 is not None
        cb_row0.setChecked(False)
        qapp.processEvents()
        assert [combo.itemData(i) for i in range(combo.count())] == ["", "branch-exist-01"]
        assert dialog.migrate_target() == ""

        # 重新勾选并选择已有支部 branch-exist-01
        cb_row0.setChecked(True)
        qapp.processEvents()
        combo.setCurrentIndex(combo.findData("branch-exist-01"))
        assert dialog.migrate_target() == "branch-exist-01"
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 提交回调、空勾拦截与异常保留现场重试
# --------------------------------------------------------------------------- #


def test_submit_callback_failure_preserves_state_and_allows_retry(qapp) -> None:
    calls: list[tuple[list[str], str]] = []
    should_fail = True

    def on_submit(drafts, migrate_to_branch_id):
        calls.append(([d.temp_id for d in drafts], migrate_to_branch_id))
        if should_fail:
            raise RuntimeError("加密库正忙，请稍后重试")

    raw = (
        "软件学院党委\n"
        "  软件一支部\n"
        "  软件二支部\n"
        "孤立体育党委\n"
    )
    dialog = PartyBranchImportDialog(
        has_legacy_data=True,
        legacy_count=12,
        existing_branches=[("branch-old", "软件教工党支部")],
        on_submit=on_submit,
        initial_text=raw,
    )
    dialog.show()
    qapp.processEvents()
    try:
        spy = QSignalSpy(dialog.submitted)

        # 先人工确认第 2 行（孤立体育党委）并取消第 1 行（软件二支部）
        dialog.confirm_row(2, checked=True)
        cb_row1 = dialog.row_checkbox(1)
        assert cb_row1 is not None
        cb_row1.setChecked(False)
        qapp.processEvents()

        # 选择将历史记录迁入第 0 行 draft-001
        dialog.legacy_combo.setCurrentIndex(dialog.legacy_combo.findData("draft-001"))

        # 第 1 次点击提交：回调抛异常 -> 不关窗、不丢失输入/勾选/确认态/下拉框、清晰提示错误
        QTest.mouseClick(dialog.submit_button, Qt.MouseButton.LeftButton)
        qapp.processEvents()

        assert calls == [(["draft-001", "draft-003"], "draft-001")]
        assert dialog.isVisible()
        assert dialog.result() != int(dialog.DialogCode.Accepted)
        assert dialog.error_banner.isVisible()
        assert "加密库正忙，请稍后重试" in dialog.error_text()
        assert dialog.raw_text() == raw
        assert dialog.is_row_checked(0) is True
        assert dialog.is_row_checked(1) is False
        assert dialog.is_row_confirmed(2) is True and dialog.is_row_checked(2) is True
        assert dialog.migrate_target() == "draft-001"
        assert spy.count() == 0

        # 第 2 次直接重试（恢复成功） -> 成功提交并关闭
        should_fail = False
        QTest.mouseClick(dialog.submit_button, Qt.MouseButton.LeftButton)
        qapp.processEvents()

        assert len(calls) == 2
        assert calls[1] == (["draft-001", "draft-003"], "draft-001")
        assert not dialog.error_banner.isVisible()
        assert dialog.result() == int(dialog.DialogCode.Accepted)
        assert [d.temp_id for d in dialog.confirmed_drafts] == ["draft-001", "draft-003"]
        assert dialog.migrate_to_branch_id == "draft-001"
        assert spy.count() == 1
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_submit_blocked_when_no_checked_drafts(qapp) -> None:
    submitted: list = []
    dialog = PartyBranchImportDialog(
        on_submit=lambda drafts, target: submitted.append((drafts, target)),
        initial_text="体育学院党委\n",
    )
    dialog.show()
    qapp.processEvents()
    try:
        # 只有孤立党委（未确认、未勾选），点击提交必须拦截
        QTest.mouseClick(dialog.submit_button, Qt.MouseButton.LeftButton)
        qapp.processEvents()
        assert submitted == []
        assert dialog.isVisible()
        assert dialog.error_banner.isVisible()
        assert "确认层级" in dialog.error_text()
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 150% DPI 真实缩放与零裁切验收（子进程 QT_SCALE_FACTOR=1.5）
# --------------------------------------------------------------------------- #


def test_party_import_dialog_150_dpi_zero_clipping_subprocess() -> None:
    script = """
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_SCALE_FACTOR"] = "1.5"

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QApplication, QPushButton
from ui.dialogs.party_branch_import_dialog import (
    ACTION_COLUMN,
    COLUMN_TITLES,
    PartyBranchImportDialog,
    SELECT_COLUMN,
)

app = QApplication([])
raw = (
    "信息科学与技术学院委员会党委\\n"
    "├── 本科生软件工程创新实验班党总支\\n"
    "│   ├── 计算机科学与技术本科生第一党支部\\n"
    "│   └── 计算机科学与技术本科生第二党支部\\n"
    "├── 孤立研究生党总支\\n"
    "└── 物理党支部\\n"
    "    └── 物理实验党支部\\n"
)

def fail_submit(_drafts, _target):
    raise RuntimeError("测试网络波动导致提交暂未完成，请确认后再次点击保存按钮。")

dialog = PartyBranchImportDialog(
    has_legacy_data=True,
    legacy_count=42,
    existing_branches=[("b-1", "学院教工第一党支部")],
    on_submit=fail_submit,
    initial_text=raw,
)
dialog.show()
for _ in range(5):
    app.processEvents()

# 触发错误横幅展示，校验完整状态下的布局无裁切
dialog.submit()
for _ in range(4):
    app.processEvents()

dpr = float(dialog.devicePixelRatioF())
assert abs(dpr - 1.5) < 0.05, f"期望 DPR=1.5，实际 {dpr}"

# 1. 弹窗整体尺寸不超出 1920x1080 @ 150% DPI（1280x720）逻辑视口
assert dialog.width() <= 1280 and dialog.height() <= 720, (
    f"弹窗尺寸 {dialog.size()} 超出 150% DPI 逻辑屏幕"
)

# 2. 抓图真实缩放校验，确保物理像素为 1.5 倍且可完整渲染
pix = dialog.grab()
assert not pix.isNull()
assert pix.width() == int(round(dialog.width() * dpr))
assert pix.height() == int(round(dialog.height() * dpr))

# 3. 全部可见按钮文字与尺寸无裁切
for btn in dialog.findChildren(QPushButton):
    if not btn.isVisible():
        continue
    fm = QFontMetrics(btn.font())
    text_w = fm.horizontalAdvance(btn.text())
    assert btn.width() >= text_w + 8, f"按钮 {btn.text()!r} 宽度 {btn.width()} 小于文本 {text_w}"
    assert btn.height() >= fm.height() + 4, f"按钮 {btn.text()!r} 高度 {btn.height()} 过矮"
    assert btn.rect().isValid()

# 4. 表头文字在 150% DPI 下不裁切
table = dialog.preview_table
header = table.horizontalHeader()
header_fm = QFontMetrics(header.font())
assert header.height() >= header_fm.height() + 8, (
    f"表头高度 {header.height()} 不足以容纳字体高度 {header_fm.height()}"
)
for col, title in enumerate(COLUMN_TITLES):
    sec_w = table.columnWidth(col)
    title_w = header_fm.horizontalAdvance(title)
    assert sec_w >= title_w + 10, f"列 {title!r} 宽度 {sec_w} 小于表头文字 {title_w}"

# 5. 表格行高 >= cellWidget minimumSizeHint 高度，且「确认层级」按钮与状态标签完整可见
from ui.dialogs.party_branch_import_dialog import STATUS_COLUMN
for row in range(table.rowCount()):
    row_h = table.rowHeight(row)
    for col in (SELECT_COLUMN, STATUS_COLUMN, ACTION_COLUMN):
        w = table.cellWidget(row, col)
        if w is not None:
            assert row_h >= w.minimumSizeHint().height() + 4, (
                f"第 {row} 行高度 {row_h} 小于列 {col} 控件最小高度 {w.minimumSizeHint().height()}"
            )
    btn = dialog.row_confirm_button(row)
    if btn is not None:
        assert btn.isVisible()
        assert btn.width() <= table.columnWidth(ACTION_COLUMN)
        assert btn.height() <= row_h
    tag_lbl = dialog._row_tag_labels[row]
    assert tag_lbl.isVisible()
    assert tag_lbl.width() >= QFontMetrics(tag_lbl.font()).horizontalAdvance(tag_lbl.text())
    assert tag_lbl.height() >= QFontMetrics(tag_lbl.font()).height()

# 6. 错误横幅与迁入下拉框均完整在弹窗客户区内且可见不越界
assert dialog.error_banner.isVisible()
assert dialog.rect().contains(dialog.error_banner.geometry())
assert dialog.legacy_panel.isVisible()
assert dialog.rect().contains(dialog.legacy_panel.geometry())

dialog.close()
print("IMPORT_DIALOG_DPI_150_OK")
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
    assert "IMPORT_DIALOG_DPI_150_OK" in proc.stdout
