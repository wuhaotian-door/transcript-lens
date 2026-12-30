"""党员发展页：无支部空态悬浮卡 + 多支部树形组织下拉工作区。

★ **外层两页互斥（``QStackedWidget``）**：
  * 页 0（无支部空状态）：隐藏组织下拉框、时间轴与名册，居中展示红底金字
    高光呼吸悬浮卡（:class:`ui.widgets.party_badge.PartyEmptyHeroCard`）。
  * 页 1（多支部工作区）：顶部 36px 多级党组织树形下拉框（依据 ``org_path``
    解析上下级包含关系、逐级缩进 16px、纯分组节点仅展开不可选、超长省略 +
    完整 ``org_path`` 工具提示 + 切支部清跨支部选中与勾选）+ 五阶段
    ``QPainter`` 交互时间轴（:class:`ui.widgets.party_timeline.PartyStageTimeline`）
    + 实时本地搜索（含清空） + 按班级分组的阶段名册表与批量设立区 +
    底部「新增成员」弹窗（浏览全量在册学生、搜索筛选、单/多选批量加入当前支部）。

★ **名单与数据真源**：
  * 支部定义、迁入状态与名册读写只走 :mod:`core.party`；
  * 在册学生基础信息只读 :class:`core.database.StudentStore`，写回只经
    :func:`core.party.set_party_stage_bulk` / :func:`core.party.clear_party_stage_bulk`
    并显式传入 ``branch_id``；
  * 严禁直接导入加密存储或网络模块。

★ **界面红线**：
  * 全程零 ``QGraphicsOpacityEffect`` / ``QGraphicsDropShadowEffect``；
  * 动效只走 ``QPainter`` 与共享低频时钟；
  * 树形下拉展开箭头与当前选中对勾全部采用纯 ``QPainter`` 矢量路径自绘，零 emoji；
  * 列下标统一由 ``COLUMN_TITLES`` / ``ADD_MEMBER_COLUMN_TITLES`` 推导；
  * 零硬编码十六进制色值、零 Markdown 记号、零 emoji、零版本号字面量。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from typing import Any, Callable, Iterable, Sequence

from PySide6.QtCore import (
    QDate,
    QEvent,
    QItemSelectionModel,
    QModelIndex,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSignalBlocker,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QStandardItem,
    QStandardItemModel,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListView,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QStyleOptionViewItem,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.database import StudentStore, _bare_student_id
from core.party import (
    PARTY_STAGES,
    PARTY_UNMARKED,
    LegacyPartyRecord,
    PartyBranch,
    PartyBranchMigrationResult,
    PartyBranchNotFoundError,
    PartyMemberConflictError,
    PartyOrgNode,
    PartyWorkspace,
    build_party_org_tree,
    clear_party_stage_bulk,
    create_branches_and_migrate,
    flatten_party_org_tree,
    load_party_roster,
    load_party_workspace,
    party_counts,
    party_year_options,
    set_party_stage_bulk,
)
from ui.dialogs.party_branch_import_dialog import PartyBranchImportDialog
from ui.materials import (
    DEFAULT_STATIC_PHASE,
    BreathingIndicator,
    make_glass_card,
    make_page_hero,
)
from ui.tokens import (
    CARD_GAP,
    CARD_INNER_GAP,
    COLOR_DANGER_TEXT,
    COLOR_GLASS_BORDER,
    COLOR_INK,
    COLOR_INK_HEADING,
    COLOR_INK_MUTED,
    COLOR_LINE,
    COLOR_LINE_DARK,
    COLOR_PAGE_BG,
    COLOR_PARTY_TIMELINE_BADGE_BG,
    COLOR_PARTY_TIMELINE_BADGE_BORDER,
    COLOR_PARTY_TIMELINE_BADGE_TEXT,
    COLOR_PRIMARY,
    COLOR_PRIMARY_BORDER,
    COLOR_PRIMARY_HOVER,
    COLOR_PRIMARY_LIGHT,
    COLOR_PRIMARY_PRESSED,
    COLOR_SURFACE,
    COLOR_SURFACE_ALT,
    COLOR_WB_ACCENT_BG,
    COLOR_WB_ACCENT_BORDER,
    COLOR_WB_ACCENT_DARK,
    COLOR_WB_NEUTRAL_BORDER,
    COLOR_WB_NEUTRAL_MUTED,
    COLOR_WB_NEUTRAL_SURFACE_ALT,
    COLOR_WB_PRIMARY_DARK,
    CONTROL_H_SM,
    FONT_BASE,
    FONT_LG,
    FONT_MD,
    FONT_SM,
    FONT_XS,
    PAGE_PAD,
    RADIUS_CARD,
    RADIUS_CTRL,
)
from ui.widgets.date_input import ThemedDateEdit, style_calendar_popup
from ui.widgets.party_badge import (
    PARTY_BADGE_HEIGHT,
    PartyEmptyHeroCard,
    PartyGlowTicker,
    paint_party_badge,
)
from ui.widgets.party_timeline import PartyStageTimeline
from ui.widgets.profile_reading import profile_scroll
from ui.workbench_widgets import label

logger = logging.getLogger(__name__)

__all__ = [
    "ADD_CLASS_COLUMN",
    "ADD_ID_COLUMN",
    "ADD_MEMBER_COLUMN_TITLES",
    "ADD_NAME_COLUMN",
    "ADD_OTHER_BRANCH_COLUMN",
    "ADD_SELECT_COLUMN",
    "ADD_STAGE_COLUMN",
    "COLUMN_TITLES",
    "PARTY_ORG_COMBO_HEIGHT",
    "PARTY_ORG_INDENT_PX",
    "PARTY_ORG_ROW_HEIGHT",
    "PARTY_SEARCH_EMPTY_HINT",
    "PARTY_STAGE_EMPTY_HINT",
    "PartyAddMembersDialog",
    "PartyOrgComboBox",
    "PartyPage",
    "SELECT_COLUMN",
    "STAGE_COLUMN",
]

#: 某个阶段页为空时的提示（``{stage}`` 由页面填充）。
PARTY_STAGE_EMPTY_HINT = "「{stage}」阶段下还没有成员。点击下方「+ 新增成员」加入学生，或在其他阶段批量调整到此阶段。"

#: 搜索过滤后无匹配学生的提示。
PARTY_SEARCH_EMPTY_HINT = "未找到匹配「{query}」的成员，清空搜索词后可查看当前阶段全部成员。"

#: 表格列（唯一来源；禁止在别处手写下标）。
COLUMN_TITLES: tuple[str, ...] = (
    "选择",
    "学号",
    "姓名",
    "班级",
    "阶段",
    "学年度",
    "确立日期",
    "备注",
    "更新时间",
)
SELECT_COLUMN = COLUMN_TITLES.index("选择")
_ID_COLUMN = COLUMN_TITLES.index("学号")
_NAME_COLUMN = COLUMN_TITLES.index("姓名")
_CLASS_COLUMN = COLUMN_TITLES.index("班级")
STAGE_COLUMN = COLUMN_TITLES.index("阶段")
_YEAR_COLUMN = COLUMN_TITLES.index("学年度")
_SINCE_COLUMN = COLUMN_TITLES.index("确立日期")
_REMARK_COLUMN = COLUMN_TITLES.index("备注")
_UPDATED_COLUMN = COLUMN_TITLES.index("更新时间")

#: 新增成员弹窗表格列（唯一来源；禁止手写下标）。
ADD_MEMBER_COLUMN_TITLES: tuple[str, ...] = (
    "选择",
    "姓名",
    "学号",
    "班级",
    "当前支部身份",
    "其他支部状态",
)
ADD_SELECT_COLUMN = ADD_MEMBER_COLUMN_TITLES.index("选择")
ADD_NAME_COLUMN = ADD_MEMBER_COLUMN_TITLES.index("姓名")
ADD_ID_COLUMN = ADD_MEMBER_COLUMN_TITLES.index("学号")
ADD_CLASS_COLUMN = ADD_MEMBER_COLUMN_TITLES.index("班级")
ADD_STAGE_COLUMN = ADD_MEMBER_COLUMN_TITLES.index("当前支部身份")
ADD_OTHER_BRANCH_COLUMN = ADD_MEMBER_COLUMN_TITLES.index("其他支部状态")

#: 各列宽度（备注列拉伸，其余固定，避免表头与单元格漂移）。
_COLUMN_WIDTHS: tuple[int, ...] = (48, 112, 96, 128, 148, 104, 108, 200, 136)

#: 日期控件用最小日期当「未填写」哨兵（与资料页 birth_date 同一做法）。
_DATE_EMPTY = QDate(1900, 1, 1)

#: 表格行高（>= 34，保证阶段列的光晕徽章不被裁切）。
_ROW_HEIGHT = 36
_HEADER_ROW_HEIGHT = 32

#: 多级党组织树形下拉框统一度量（36px 框高与行高，每级缩进 16px）
PARTY_ORG_COMBO_HEIGHT = 36
PARTY_ORG_ROW_HEIGHT = 36
PARTY_ORG_INDENT_PX = 16
_ORG_BASE_LEFT_PAD = 10
_ORG_ARROW_W = 20
_ORG_CHECK_W = 20
_ORG_RIGHT_PAD = 10
_ORG_COMBO_MIN_W = 220
_ORG_COMBO_IDEAL_W = 360
_ORG_COMBO_MAX_W = 520
_ORG_POPUP_MIN_W = 360
_ORG_POPUP_MAX_W = 520
_ORG_POPUP_MAX_H = 360

#: 树形下拉模型数据角色
_ROLE_NODE_KEY = Qt.ItemDataRole.UserRole + 1
_ROLE_BRANCH_ID = Qt.ItemDataRole.UserRole + 2
_ROLE_DEPTH = Qt.ItemDataRole.UserRole + 3
_ROLE_IS_BRANCH = Qt.ItemDataRole.UserRole + 4
_ROLE_HAS_CHILDREN = Qt.ItemDataRole.UserRole + 5
_ROLE_EXPANDED = Qt.ItemDataRole.UserRole + 6
_ROLE_MARKED_COUNT = Qt.ItemDataRole.UserRole + 7
_ROLE_BRANCH_COUNT = Qt.ItemDataRole.UserRole + 8
_ROLE_FULL_PATH = Qt.ItemDataRole.UserRole + 9
_ROLE_IS_CURRENT = Qt.ItemDataRole.UserRole + 10


@dataclass(frozen=True)
class _StudentRow:
    """一个支部视角下的一行名册记录（学生基本信息 + 当前支部阶段字段）。"""

    sid: str
    name: str
    class_name: str
    stage: str
    year: str
    since: str
    note: str
    updated_at: str

    @property
    def group(self) -> str:
        return self.class_name.strip() or "未分班"

    def matches_query(self, folded_query: str) -> bool:
        if not folded_query:
            return True
        haystack = " ".join(
            (
                self.sid,
                self.name,
                self.class_name,
                self.stage,
                self.year,
                self.since,
                self.note,
            )
        ).casefold()
        return folded_query in haystack


def _format_stamp(value: str) -> str:
    """把 ``2026-11-30T13:20:00`` 显示成 ``2026-11-30 13:20``。"""
    text = (value or "").strip()
    if not text:
        return "—"
    return text.replace("T", " ")[:16]


def _page_stylesheet() -> str:
    """局部控件样式（全部色值来自 ui.tokens，零硬编码十六进制）。"""
    return (
        f"QLineEdit#PartySearchEdit {{"
        f"  background: {COLOR_SURFACE};"
        f"  color: {COLOR_INK};"
        f"  border: 1px solid {COLOR_LINE_DARK};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"  padding: 4px 10px;"
        f"  font-size: {FONT_SM}px;"
        f"}}"
        f"QLineEdit#PartySearchEdit:focus {{"
        f"  border-color: {COLOR_PRIMARY};"
        f"}}"
        f"QPushButton#PartyAddMembersBtn, QPushButton#PartyEmptyStageAddBtn {{"
        f"  background: {COLOR_PRIMARY};"
        f"  color: {COLOR_SURFACE};"
        f"  border: 1px solid {COLOR_PRIMARY};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"  padding: 6px 16px;"
        f"  font-size: {FONT_SM}px;"
        f"  font-weight: 700;"
        f"}}"
        f"QPushButton#PartyAddMembersBtn:hover, QPushButton#PartyEmptyStageAddBtn:hover {{"
        f"  background: {COLOR_PRIMARY_HOVER};"
        f"  border-color: {COLOR_PRIMARY_HOVER};"
        f"}}"
        f"QPushButton#PartyAddMembersBtn:pressed, QPushButton#PartyEmptyStageAddBtn:pressed {{"
        f"  background: {COLOR_PRIMARY_PRESSED};"
        f"  border-color: {COLOR_PRIMARY_PRESSED};"
        f"}}"
        f"QPushButton#PartyAddMembersBtn:disabled, QPushButton#PartyEmptyStageAddBtn:disabled {{"
        f"  background: {COLOR_SURFACE_ALT};"
        f"  color: {COLOR_INK_MUTED};"
        f"  border-color: {COLOR_LINE};"
        f"}}"
        f"QFrame#PartyLegacyBanner {{"
        f"  background: {COLOR_WB_ACCENT_BG};"
        f"  border: 1px solid {COLOR_WB_ACCENT_BORDER};"
        f"  border-radius: {RADIUS_CARD}px;"
        f"}}"
        f"QLabel#PartyLegacyText {{"
        f"  color: {COLOR_WB_ACCENT_DARK};"
        f"  font-size: {FONT_SM}px;"
        f"  font-weight: 600;"
        f"  background: transparent;"
        f"}}"
        f"QPushButton#PartyLegacyActionBtn {{"
        f"  background: {COLOR_SURFACE};"
        f"  color: {COLOR_WB_ACCENT_DARK};"
        f"  border: 1px solid {COLOR_WB_ACCENT_BORDER};"
        f"  border-radius: 6px;"
        f"  padding: 4px 12px;"
        f"  font-size: {FONT_SM}px;"
        f"  font-weight: 700;"
        f"}}"
        f"QPushButton#PartyLegacyActionBtn:hover {{"
        f"  background: {COLOR_WB_ACCENT_BORDER};"
        f"}}"
        f"QPushButton#PartyImportBranchBtn {{"
        f"  background: {COLOR_SURFACE};"
        f"  color: {COLOR_WB_PRIMARY_DARK};"
        f"  border: 1px solid {COLOR_PRIMARY_BORDER};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"  padding: 0px 14px;"
        f"  font-size: {FONT_SM}px;"
        f"  font-weight: 700;"
        f"}}"
        f"QPushButton#PartyImportBranchBtn:hover {{"
        f"  background: {COLOR_PRIMARY_LIGHT};"
        f"  border-color: {COLOR_PRIMARY};"
        f"}}"
        f"QComboBox#PartyOrgComboBox,"
        f"QComboBox#PartyOrgComboBox:hover,"
        f"QComboBox#PartyOrgComboBox:focus,"
        f"QComboBox#PartyOrgComboBox:disabled,"
        f"QComboBox#PartyOrgComboBox:on {{"
        f"  background: transparent;"
        f"  border: none;"
        f"  padding: 0px;"
        f"}}"
        f"QComboBox#PartyOrgComboBox::drop-down {{"
        f"  border: none;"
        f"  background: transparent;"
        f"}}"
        f"QListView#PartyOrgComboPopup {{"
        f"  background: {COLOR_SURFACE};"
        f"  border: 1px solid {COLOR_LINE_DARK};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"  padding: 4px;"
        f"  outline: none;"
        f"}}"
        f"QListView#PartyOrgComboPopup::item {{"
        f"  padding: 0px;"
        f"  border: none;"
        f"}}"
        f"QLabel#PartyBranchOrgPath {{"
        f"  color: {COLOR_INK_MUTED};"
        f"  font-size: {FONT_SM}px;"
        f"  background: transparent;"
        f"}}"
        f"QLabel#PartyEmptyStatusLabel {{"
        f"  color: {COLOR_DANGER_TEXT};"
        f"  font-size: {FONT_SM}px;"
        f"  font-weight: 600;"
        f"  background: transparent;"
        f"}}"
    )


class _PartyOrgTreeDelegate(QStyledItemDelegate):
    """多级党组织树形下拉面板行自绘委托。

    ★ 统一 36px 行高、每级 16px 缩进、纯 ``QPainter`` 矢量展开箭头与当前选中对勾；
      纯上级分组节点不可选（仅展示展开状态与下属支部总数），真实支部节点展示已标记人数。
    """

    @staticmethod
    def indent_left_for_depth(depth: int) -> int:
        return _ORG_BASE_LEFT_PAD + max(0, int(depth)) * PARTY_ORG_INDENT_PX

    @classmethod
    def text_left_for_depth(cls, depth: int) -> int:
        return cls.indent_left_for_depth(depth) + _ORG_ARROW_W

    @classmethod
    def arrow_hit_rect(cls, row_rect: QRect, depth: int) -> QRect:
        left = row_rect.left() + cls.indent_left_for_depth(depth) - 4
        return QRect(left, row_rect.top(), _ORG_ARROW_W + 6, row_rect.height())

    @staticmethod
    def _paint_chevron_arrow(
        painter: QPainter,
        rect: QRectF,
        *,
        expanded: bool,
        color: QColor,
    ) -> None:
        cx = rect.center().x()
        cy = rect.center().y()
        if expanded:
            poly = QPolygonF(
                [
                    QPointF(cx - 4.0, cy - 2.0),
                    QPointF(cx + 4.0, cy - 2.0),
                    QPointF(cx, cy + 3.0),
                ]
            )
        else:
            poly = QPolygonF(
                [
                    QPointF(cx - 2.0, cy - 4.0),
                    QPointF(cx + 3.0, cy),
                    QPointF(cx - 2.0, cy + 4.0),
                ]
            )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPolygon(poly)

    @staticmethod
    def _paint_checkmark(painter: QPainter, rect: QRectF, color: QColor) -> None:
        cx = rect.center().x()
        cy = rect.center().y()
        path = QPainterPath()
        path.moveTo(cx - 4.5, cy + 0.5)
        path.lineTo(cx - 1.2, cy + 3.8)
        path.lineTo(cx + 4.8, cy - 3.2)
        pen = QPen(color, 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

    def sizeHint(  # noqa: N802 - Qt API
        self,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> QSize:
        base = super().sizeHint(option, index)
        return QSize(max(240, base.width()), PARTY_ORG_ROW_HEIGHT)

    def paint(  # noqa: N802 - Qt API
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> None:
        name = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        depth = int(index.data(_ROLE_DEPTH) or 0)
        is_branch = bool(index.data(_ROLE_IS_BRANCH))
        has_children = bool(index.data(_ROLE_HAS_CHILDREN))
        expanded = bool(index.data(_ROLE_EXPANDED))
        marked_count = int(index.data(_ROLE_MARKED_COUNT) or 0)
        branch_count = int(index.data(_ROLE_BRANCH_COUNT) or 0)
        is_current = bool(index.data(_ROLE_IS_CURRENT))

        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        row_rect = QRectF(option.rect).adjusted(2.0, 1.0, -2.0, -1.0)
        if is_branch and (is_current or selected):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(COLOR_PRIMARY_LIGHT))
            painter.drawRoundedRect(row_rect, 6.0, 6.0)
        elif hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(COLOR_SURFACE_ALT))
            painter.drawRoundedRect(row_rect, 6.0, 6.0)

        indent_left = float(option.rect.left() + self.indent_left_for_depth(depth))
        if has_children:
            arrow_rect = QRectF(
                indent_left,
                float(option.rect.top()),
                float(_ORG_ARROW_W),
                float(option.rect.height()),
            )
            arrow_color = QColor(
                COLOR_INK_HEADING if hovered else COLOR_INK_MUTED
            )
            self._paint_chevron_arrow(
                painter,
                arrow_rect,
                expanded=expanded,
                color=arrow_color,
            )

        right_cursor = float(option.rect.right() - _ORG_RIGHT_PAD)
        if is_branch:
            check_rect = QRectF(
                right_cursor - float(_ORG_CHECK_W),
                float(option.rect.top()),
                float(_ORG_CHECK_W),
                float(option.rect.height()),
            )
            if is_current:
                self._paint_checkmark(
                    painter,
                    check_rect,
                    QColor(COLOR_WB_PRIMARY_DARK),
                )
            right_cursor = check_rect.left() - 6.0

            pill_text = f"{marked_count} 人"
            pill_font = QFont(option.font)
            pill_font.setPixelSize(FONT_XS)
            pill_font.setWeight(QFont.Weight.DemiBold)
            pill_metrics = QFontMetrics(pill_font)
            pill_w = float(max(38, pill_metrics.horizontalAdvance(pill_text) + 14))
            pill_rect = QRectF(
                right_cursor - pill_w,
                float(option.rect.center().y()) - 10.0,
                pill_w,
                20.0,
            )
            if marked_count > 0:
                pill_bg = QColor(COLOR_PARTY_TIMELINE_BADGE_BG)
                pill_fg = QColor(COLOR_PARTY_TIMELINE_BADGE_TEXT)
            else:
                pill_bg = QColor(COLOR_SURFACE_ALT)
                pill_fg = QColor(COLOR_WB_NEUTRAL_MUTED)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(pill_bg)
            painter.drawRoundedRect(pill_rect, pill_rect.height() / 2.0, pill_rect.height() / 2.0)
            painter.setFont(pill_font)
            painter.setPen(pill_fg)
            painter.drawText(pill_rect, int(Qt.AlignmentFlag.AlignCenter), pill_text)
            right_cursor = pill_rect.left() - 8.0
        else:
            count_text = f"{branch_count} 个支部"
            count_font = QFont(option.font)
            count_font.setPixelSize(FONT_XS)
            count_metrics = QFontMetrics(count_font)
            count_w = float(count_metrics.horizontalAdvance(count_text) + 4)
            count_rect = QRectF(
                right_cursor - count_w,
                float(option.rect.top()),
                count_w,
                float(option.rect.height()),
            )
            painter.setFont(count_font)
            painter.setPen(QColor(COLOR_INK_MUTED))
            painter.drawText(
                count_rect,
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                count_text,
            )
            right_cursor = count_rect.left() - 8.0

        text_left = float(option.rect.left() + self.text_left_for_depth(depth))
        text_w = max(24.0, right_cursor - text_left)
        text_font = QFont(option.font)
        if not is_branch:
            text_font.setPixelSize(FONT_BASE)
            text_font.setWeight(QFont.Weight.DemiBold)
            text_color = QColor(COLOR_INK_HEADING)
        else:
            text_font.setPixelSize(FONT_BASE)
            text_font.setWeight(
                QFont.Weight.DemiBold if is_current else QFont.Weight.Normal
            )
            text_color = QColor(COLOR_WB_PRIMARY_DARK if is_current else COLOR_INK)

        painter.setFont(text_font)
        painter.setPen(text_color)
        elided_name = QFontMetrics(text_font).elidedText(
            name,
            Qt.TextElideMode.ElideRight,
            int(text_w),
        )
        painter.drawText(
            QRectF(
                text_left,
                float(option.rect.top()),
                text_w,
                float(option.rect.height()),
            ),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            elided_name,
        )
        painter.restore()


class PartyOrgComboBox(QComboBox):
    """36px 高的多级党组织树形下拉选择器。

    ★ 特性：
      * 基于 :func:`core.party.build_party_org_tree` 输出的 :class:`PartyOrgNode` 树
        构造单列 ``QStandardItemModel``；
      * 纯上级分组节点仅 ``ItemIsEnabled``（不可选），点击仅切换展开/收起；
      * 真实支部节点（含兼任上级节点的支部）可点击选中，箭头区控制折叠；
      * 收起态采用纯 ``QPainter`` 绘制：``ElideRight`` 省略名称 + 已标记人数徽章 +
        矢量折线箭头，悬停绝不改动控件几何。
    """

    branch_selected = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._org_tree: tuple[PartyOrgNode, ...] = ()
        self._node_by_key: dict[str, PartyOrgNode] = {}
        self._node_by_branch_id: dict[str, PartyOrgNode] = {}
        self._expanded_keys: set[str] = set()
        self._known_expandable_keys: set[str] = set()
        self._visible_nodes: list[PartyOrgNode] = []
        self._current_branch_id: str = ""
        self._hovered = False
        self._popup_open = False
        self._pending_press_row = -1
        self._pending_press_is_arrow = False
        self._shown_text = ""

        self.setObjectName("PartyOrgComboBox")
        self.setFixedHeight(PARTY_ORG_COMBO_HEIGHT)
        self.setMinimumWidth(_ORG_COMBO_MIN_W)
        self.setMaximumWidth(_ORG_COMBO_MAX_W)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._tree_model = QStandardItemModel(self)
        self._popup_view = QListView(self)
        self._popup_view.setObjectName("PartyOrgComboPopup")
        self._popup_view.setMouseTracking(True)
        self._popup_view.setUniformItemSizes(True)
        self._popup_view.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self._popup_view.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self._popup_view.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self._delegate = _PartyOrgTreeDelegate(self._popup_view)
        self._popup_view.setItemDelegate(self._delegate)

        self.setModel(self._tree_model)
        self.setView(self._popup_view)
        self._popup_view.installEventFilter(self)
        self._popup_view.viewport().installEventFilter(self)
        self.activated.connect(self._on_row_selected)

    @property
    def org_tree(self) -> tuple[PartyOrgNode, ...]:
        return self._org_tree

    @property
    def visible_nodes(self) -> tuple[PartyOrgNode, ...]:
        return tuple(self._visible_nodes)

    @property
    def current_branch_id(self) -> str:
        return self._current_branch_id

    @property
    def shown_text(self) -> str:
        return self._shown_text

    def reset_state(self) -> None:
        self._org_tree = ()
        self._node_by_key = {}
        self._node_by_branch_id = {}
        self._expanded_keys = set()
        self._known_expandable_keys = set()
        self._visible_nodes = []
        self._current_branch_id = ""
        self._shown_text = ""
        self._tree_model.clear()
        self._sync_tooltip()
        self.update()

    def is_node_expanded(self, node_key: str) -> bool:
        return node_key in self._expanded_keys

    def find_row_by_key(self, node_key: str) -> int:
        for row, node in enumerate(self._visible_nodes):
            if node.key == node_key:
                return row
        return -1

    def find_row_by_branch_id(self, branch_id: str) -> int:
        for row, node in enumerate(self._visible_nodes):
            if node.branch_id == branch_id:
                return row
        return -1

    def set_org_tree(
        self,
        nodes: Iterable[PartyOrgNode],
        *,
        current_branch_id: str = "",
    ) -> None:
        self._org_tree = tuple(nodes)
        all_nodes = flatten_party_org_tree(self._org_tree)
        self._node_by_key = {node.key: node for node in all_nodes}
        self._node_by_branch_id = {
            node.branch_id: node for node in all_nodes if node.branch_id
        }

        expandable = {node.key for node in all_nodes if node.has_children}
        # 新出现的上级节点默认展开，既有节点的折叠记忆保持不变
        new_expandable = expandable - self._known_expandable_keys
        self._expanded_keys = (self._expanded_keys & expandable) | new_expandable
        self._known_expandable_keys = expandable

        if current_branch_id:
            self._current_branch_id = (
                current_branch_id if current_branch_id in self._node_by_branch_id else ""
            )
        elif self._current_branch_id not in self._node_by_branch_id:
            self._current_branch_id = ""

        if self._current_branch_id:
            self._expand_ancestors_of_branch(self._current_branch_id)
        self._rebuild_visible_model()
        self._sync_tooltip()
        self.update()

    def set_current_branch(self, branch_id: str) -> None:
        clean = str(branch_id or "").strip()
        if clean and clean not in self._node_by_branch_id:
            return
        if clean == self._current_branch_id:
            return
        self._current_branch_id = clean
        if clean:
            self._expand_ancestors_of_branch(clean)
        self._rebuild_visible_model()
        self._sync_tooltip()
        self.update()

    def toggle_node_expanded(self, node_key: str) -> bool:
        node = self._node_by_key.get(node_key)
        if node is None or not node.has_children:
            return False
        if node_key in self._expanded_keys:
            self._expanded_keys.remove(node_key)
        else:
            self._expanded_keys.add(node_key)
        self._rebuild_visible_model()
        if self._popup_open:
            popup_w, popup_h = self._sync_popup_geometry()
            container = self._popup_view.parentWidget()
            if container is not None and container is not self:
                container.resize(max(popup_w, container.width()), popup_h + 4)
            self._popup_view.updateGeometry()
        return True

    def _expand_ancestors_of_branch(self, branch_id: str) -> None:
        node = self._node_by_branch_id.get(branch_id)
        while node is not None and node.parent_key:
            self._expanded_keys.add(node.parent_key)
            node = self._node_by_key.get(node.parent_key)

    def _current_node(self) -> PartyOrgNode | None:
        return self._node_by_branch_id.get(self._current_branch_id)

    def _sync_tooltip(self) -> None:
        node = self._current_node()
        if node is None or node.branch is None:
            self.setToolTip("暂无可选党支部")
            self.setAccessibleName("党组织选择框，暂无可选党支部")
            return
        branch = node.branch
        if branch.org_path:
            tip = f"{branch.org_path} / {branch.name}（已标记 {node.marked_count} 人）"
            acc = f"当前党支部 {branch.name}，上级路径 {branch.org_path}，已标记 {node.marked_count} 人"
        else:
            tip = f"{branch.name}（已标记 {node.marked_count} 人）"
            acc = f"当前党支部 {branch.name}，已标记 {node.marked_count} 人"
        self.setToolTip(tip)
        self.setAccessibleName(acc)

    def _collect_visible_nodes(self) -> list[PartyOrgNode]:
        visible: list[PartyOrgNode] = []

        def _walk(items: tuple[PartyOrgNode, ...]) -> None:
            for item in items:
                visible.append(item)
                if item.has_children and item.key in self._expanded_keys:
                    _walk(item.children)

        _walk(self._org_tree)
        return visible

    def _rebuild_visible_model(self) -> None:
        visible = self._collect_visible_nodes()
        blocker = QSignalBlocker(self)
        try:
            self._tree_model.clear()
            self._visible_nodes = visible
            target_row = -1
            for row, node in enumerate(visible):
                item = QStandardItem(node.name)
                if node.is_branch:
                    item.setFlags(
                        Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                    )
                else:
                    # 纯上级分组节点明确移除 ItemIsSelectable，只保留展开/收起交互
                    item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                is_current = bool(
                    node.branch_id and node.branch_id == self._current_branch_id
                )
                if is_current:
                    target_row = row
                item.setData(node.key, _ROLE_NODE_KEY)
                item.setData(node.branch_id, _ROLE_BRANCH_ID)
                item.setData(node.depth, _ROLE_DEPTH)
                item.setData(node.is_branch, _ROLE_IS_BRANCH)
                item.setData(node.has_children, _ROLE_HAS_CHILDREN)
                item.setData(node.key in self._expanded_keys, _ROLE_EXPANDED)
                item.setData(node.marked_count, _ROLE_MARKED_COUNT)
                item.setData(node.branch_count, _ROLE_BRANCH_COUNT)
                item.setData(node.full_path, _ROLE_FULL_PATH)
                item.setData(is_current, _ROLE_IS_CURRENT)
                if node.is_branch:
                    item.setData(
                        f"{node.full_path}（已标记 {node.marked_count} 人）",
                        Qt.ItemDataRole.ToolTipRole,
                    )
                else:
                    item.setData(
                        f"{node.full_path}（组织分组 · 含 {node.branch_count} 个党支部，不可直接选中）",
                        Qt.ItemDataRole.ToolTipRole,
                    )
                self._tree_model.appendRow(item)
            self.setCurrentIndex(target_row)
            if target_row >= 0:
                model_index = self._tree_model.index(target_row, 0)
                self._popup_view.setCurrentIndex(model_index)
            else:
                self._popup_view.clearSelection()
        finally:
            blocker.unblock()
        self._sync_popup_geometry()

    def _ideal_popup_width(self) -> int:
        font = QFont(self._popup_view.font())
        font.setPixelSize(FONT_BASE)
        font.setWeight(QFont.Weight.DemiBold)
        metrics = QFontMetrics(font)
        pill_font = QFont(font)
        pill_font.setPixelSize(FONT_XS)
        pill_metrics = QFontMetrics(pill_font)

        max_w = max(_ORG_POPUP_MIN_W, self.width())
        for node in self._visible_nodes:
            left_w = self._delegate.text_left_for_depth(node.depth)
            name_w = metrics.horizontalAdvance(node.name)
            if node.is_branch:
                tail_w = (
                    max(38, pill_metrics.horizontalAdvance(f"{node.marked_count} 人") + 14)
                    + _ORG_CHECK_W
                    + 14
                )
            else:
                tail_w = pill_metrics.horizontalAdvance(f"{node.branch_count} 个支部") + 12
            row_need = left_w + name_w + tail_w + _ORG_RIGHT_PAD + 28
            if row_need > max_w:
                max_w = row_need
        return max(_ORG_POPUP_MIN_W, min(_ORG_POPUP_MAX_W, max_w))

    def _sync_popup_geometry(self) -> tuple[int, int]:
        if not self._visible_nodes:
            return (_ORG_POPUP_MIN_W, PARTY_ORG_ROW_HEIGHT + 10)
        popup_w = self._ideal_popup_width()
        row_total = len(self._visible_nodes) * PARTY_ORG_ROW_HEIGHT + 10
        popup_h = max(PARTY_ORG_ROW_HEIGHT + 10, min(_ORG_POPUP_MAX_H, row_total))
        self._popup_view.setMinimumWidth(popup_w)
        self._popup_view.setMaximumHeight(popup_h)
        container = self._popup_view.parentWidget()
        if container is not None and container is not self:
            container.setMinimumWidth(popup_w)
            container.setMaximumHeight(popup_h + 4)
        return (popup_w, popup_h)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(_ORG_COMBO_IDEAL_W, PARTY_ORG_COMBO_HEIGHT)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(_ORG_COMBO_MIN_W, PARTY_ORG_COMBO_HEIGHT)

    def showPopup(self) -> None:  # noqa: N802 - Qt API
        if not self._node_by_branch_id:
            return
        if self._current_branch_id:
            self._expand_ancestors_of_branch(self._current_branch_id)
        self._rebuild_visible_model()
        self._popup_open = True
        popup_w, popup_h = self._sync_popup_geometry()
        super().showPopup()
        container = self._popup_view.parentWidget()
        if container is not None and container is not self:
            if container.width() < popup_w or container.height() > popup_h + 8:
                container.resize(
                    max(popup_w, container.width()),
                    min(popup_h + 4, container.height()),
                )
        row = self.find_row_by_branch_id(self._current_branch_id)
        if row >= 0:
            idx = self._tree_model.index(row, 0)
            self._popup_view.setCurrentIndex(idx)
            self._popup_view.scrollTo(
                idx,
                QAbstractItemView.ScrollHint.PositionAtCenter,
            )
        self.update()

    def hidePopup(self) -> None:  # noqa: N802 - Qt API
        self._popup_open = False
        self._pending_press_row = -1
        self._pending_press_is_arrow = False
        super().hidePopup()
        self.update()

    def _select_row(self, row: int) -> None:
        if not 0 <= row < len(self._visible_nodes):
            return
        node = self._visible_nodes[row]
        if not node.is_branch or not node.branch_id:
            self._restore_current_combo_index()
            return
        changed = node.branch_id != self._current_branch_id
        self._current_branch_id = node.branch_id
        self._rebuild_visible_model()
        self._sync_tooltip()
        self.hidePopup()
        self.update()
        if changed:
            self.branch_selected.emit(node.branch_id)

    def _restore_current_combo_index(self) -> None:
        blocker = QSignalBlocker(self)
        try:
            row = self.find_row_by_branch_id(self._current_branch_id)
            self.setCurrentIndex(row)
        finally:
            blocker.unblock()

    def _on_row_selected(self, row: int) -> None:
        self._select_row(row)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt API
        if watched is self._popup_view and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
                idx = self._popup_view.currentIndex()
                if idx.isValid():
                    row = idx.row()
                    node = self._visible_nodes[row] if 0 <= row < len(self._visible_nodes) else None
                    if node is not None and not node.is_branch:
                        if node.has_children:
                            self.toggle_node_expanded(node.key)
                        return True
        if watched is self._popup_view.viewport():
            etype = event.type()
            if etype == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                idx = self._popup_view.indexAt(event.position().toPoint())
                if not idx.isValid():
                    return True
                row = idx.row()
                node = self._visible_nodes[row] if 0 <= row < len(self._visible_nodes) else None
                if node is None:
                    return True
                self._pending_press_row = row
                arrow_rect = self._delegate.arrow_hit_rect(
                    self._popup_view.visualRect(idx),
                    node.depth,
                )
                self._pending_press_is_arrow = bool(
                    node.has_children and arrow_rect.contains(event.position().toPoint())
                )
                # 纯分组节点或命中箭头热区：彻底拦截 Press，阻止关闭弹窗或误触发选择
                if not node.is_branch or self._pending_press_is_arrow:
                    return True
                self._popup_view.setCurrentIndex(idx)
                return True

            if etype == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                idx = self._popup_view.indexAt(event.position().toPoint())
                press_row = self._pending_press_row
                is_arrow = self._pending_press_is_arrow
                self._pending_press_row = -1
                self._pending_press_is_arrow = False
                if not idx.isValid():
                    return True
                row = idx.row()
                if press_row >= 0 and row != press_row:
                    return True
                if not 0 <= row < len(self._visible_nodes):
                    return True
                node = self._visible_nodes[row]
                if not node.is_branch:
                    if node.has_children:
                        self.toggle_node_expanded(node.key)
                    return True
                if is_arrow and node.has_children:
                    self.toggle_node_expanded(node.key)
                    return True
                self._select_row(row)
                return True

            if etype == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton:
                idx = self._popup_view.indexAt(event.position().toPoint())
                if idx.isValid():
                    row = idx.row()
                    node = self._visible_nodes[row] if 0 <= row < len(self._visible_nodes) else None
                    if node is not None and not node.is_branch:
                        return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt API
        key = event.key()
        if (
            key in (Qt.Key.Key_Down, Qt.Key.Key_Up, Qt.Key.Key_Home, Qt.Key.Key_End)
            and not self._popup_open
        ):
            selectable_rows = [
                idx for idx, node in enumerate(self._visible_nodes) if node.is_branch
            ]
            if not selectable_rows:
                event.accept()
                return
            cur_row = self.find_row_by_branch_id(self._current_branch_id)
            if key == Qt.Key.Key_Home:
                next_row = selectable_rows[0]
            elif key == Qt.Key.Key_End:
                next_row = selectable_rows[-1]
            elif cur_row not in selectable_rows:
                next_row = selectable_rows[0]
            else:
                pos = selectable_rows.index(cur_row)
                step = 1 if key == Qt.Key.Key_Down else -1
                next_pos = max(0, min(len(selectable_rows) - 1, pos + step))
                next_row = selectable_rows[next_pos]
            if next_row != cur_row:
                self._select_row(next_row)
            event.accept()
            return
        super().keyPressEvent(event)

    def wheelEvent(self, event) -> None:  # noqa: N802 - Qt API
        # 收起态禁用滚轮误切分支；弹窗内滚动交由 QListView 处理
        if not self._popup_open:
            event.ignore()
            return
        super().wheelEvent(event)

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

            rect = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
            enabled = self.isEnabled()
            active_border = self._popup_open or self._hovered or self.hasFocus()
            border_color = QColor(
                COLOR_LINE
                if not enabled
                else (COLOR_PRIMARY if active_border else COLOR_LINE_DARK)
            )
            bg_color = QColor(COLOR_SURFACE if enabled else COLOR_SURFACE_ALT)
            painter.setPen(QPen(border_color, 1.3 if active_border else 1.0))
            painter.setBrush(bg_color)
            painter.drawRoundedRect(rect, RADIUS_CTRL, RADIUS_CTRL)

            node = self._current_node()
            arrow_zone_w = 24.0
            right_cursor = rect.right() - arrow_zone_w

            # 右侧自绘矢量下拉折线箭头
            cx = rect.right() - arrow_zone_w / 2.0 - 2.0
            cy = rect.center().y()
            chevron = QPainterPath()
            if self._popup_open:
                chevron.moveTo(cx - 4.0, cy + 2.0)
                chevron.lineTo(cx, cy - 2.5)
                chevron.lineTo(cx + 4.0, cy + 2.0)
            else:
                chevron.moveTo(cx - 4.0, cy - 2.0)
                chevron.lineTo(cx, cy + 2.5)
                chevron.lineTo(cx + 4.0, cy - 2.0)
            arrow_pen = QPen(
                QColor(COLOR_PRIMARY if active_border else COLOR_INK_MUTED),
                1.7,
            )
            arrow_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            arrow_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(arrow_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(chevron)

            if node is None or node.branch is None:
                placeholder = "暂无党组织"
                self._shown_text = placeholder
                font = QFont(self.font())
                font.setPixelSize(FONT_BASE)
                painter.setFont(font)
                painter.setPen(QColor(COLOR_INK_MUTED))
                painter.drawText(
                    QRectF(rect.left() + 12.0, rect.top(), right_cursor - rect.left() - 16.0, rect.height()),
                    int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                    placeholder,
                )
                return

            # 当前选中支部人数徽章
            pill_text = f"{node.marked_count} 人"
            pill_font = QFont(self.font())
            pill_font.setPixelSize(FONT_XS)
            pill_font.setWeight(QFont.Weight.DemiBold)
            pill_metrics = QFontMetrics(pill_font)
            pill_w = float(max(38, pill_metrics.horizontalAdvance(pill_text) + 14))
            pill_rect = QRectF(
                right_cursor - pill_w - 4.0,
                rect.center().y() - 10.5,
                pill_w,
                21.0,
            )
            if node.marked_count > 0:
                pill_bg = QColor(COLOR_PARTY_TIMELINE_BADGE_BG)
                pill_fg = QColor(COLOR_PARTY_TIMELINE_BADGE_TEXT)
            else:
                pill_bg = QColor(COLOR_SURFACE_ALT)
                pill_fg = QColor(COLOR_WB_NEUTRAL_MUTED)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(pill_bg)
            painter.drawRoundedRect(pill_rect, pill_rect.height() / 2.0, pill_rect.height() / 2.0)
            painter.setFont(pill_font)
            painter.setPen(pill_fg)
            painter.drawText(pill_rect, int(Qt.AlignmentFlag.AlignCenter), pill_text)

            text_left = rect.left() + 12.0
            text_w = max(24.0, pill_rect.left() - 8.0 - text_left)
            title_font = QFont(self.font())
            title_font.setPixelSize(FONT_BASE)
            title_font.setWeight(QFont.Weight.DemiBold)
            elided = QFontMetrics(title_font).elidedText(
                node.name,
                Qt.TextElideMode.ElideRight,
                int(text_w),
            )
            self._shown_text = elided
            painter.setFont(title_font)
            painter.setPen(QColor(COLOR_INK_HEADING))
            painter.drawText(
                QRectF(text_left, rect.top(), text_w, rect.height()),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                elided,
            )
        finally:
            painter.end()


class _PartyStageCellDelegate(QStyledItemDelegate):
    """阶段列自绘：圆角胶囊 + 红底金字 + 金色呼吸光晕。"""

    def __init__(self, ticker: PartyGlowTicker, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ticker = ticker

    def paint(self, painter: QPainter, option, index) -> None:  # noqa: N802 - Qt API
        stage = str(index.data(Qt.ItemDataRole.DisplayRole) or "").strip()
        if not stage:
            super().paint(painter, option, index)
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setClipRect(option.rect)
        font = QFont(option.font)
        font.setBold(True)
        metrics = QFontMetrics(font)
        width = min(
            float(option.rect.width() - 6),
            float(max(PARTY_BADGE_HEIGHT, metrics.horizontalAdvance(stage) + 16)),
        )
        height = float(min(option.rect.height() - 8, PARTY_BADGE_HEIGHT + 6))
        badge = QRectF(0.0, 0.0, width, height)
        badge.moveCenter(QRectF(option.rect).center())
        paint_party_badge(painter, badge, stage, phase=self._ticker.phase, font=font)
        painter.restore()


class _PartyRosterTable(QTableWidget):
    """名册表格：行首勾选列即点即选，选中行画蓝色呼吸圆角描边。"""

    row_check_requested = Signal(int)

    _FRAME_RADIUS = 9.0

    def __init__(self, rows: int, columns: int, parent: QWidget | None = None) -> None:
        super().__init__(rows, columns, parent)
        self._glow_ticker: PartyGlowTicker | None = None

    def attach_glow_ticker(self, ticker: PartyGlowTicker) -> None:
        self._glow_ticker = ticker

    def _breath_phase(self) -> float:
        ticker = self._glow_ticker
        return ticker.phase if ticker is not None else DEFAULT_STATIC_PHASE

    def _handle_select_column_click(self, event) -> bool:
        """左键点击或双击行首勾选列时拦截事件并请求切换勾选。"""
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        index = self.indexAt(event.position().toPoint())
        if not index.isValid() or index.column() != SELECT_COLUMN:
            return False
        item = self.item(index.row(), SELECT_COLUMN)
        if item is not None and (item.flags() & Qt.ItemFlag.ItemIsEnabled):
            self.row_check_requested.emit(index.row())
            event.accept()
            return True
        return False

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._handle_select_column_click(event):
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._handle_select_column_click(event):
            return
        super().mouseDoubleClickEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().paintEvent(event)
        model = self.selectionModel()
        if model is None:
            return
        selected_rows = sorted({index.row() for index in model.selectedRows()})
        if not selected_rows:
            return

        viewport = self.viewport()
        first = last = -1
        for column in range(self.columnCount()):
            if self.isColumnHidden(column):
                continue
            if first < 0:
                first = column
            last = column
        if first < 0:
            return
        left = float(self.columnViewportPosition(first)) + 2.0
        right = float(self.columnViewportPosition(last) + self.columnWidth(last)) - 2.0
        right = min(right, float(viewport.width()) - 2.0)
        if right <= left:
            return

        phase = max(0.0, min(1.0, self._breath_phase()))
        fill = QColor(COLOR_PRIMARY)
        fill.setAlpha(int(14 + 20 * phase))
        glow = QColor(COLOR_PRIMARY)
        glow.setAlpha(int(26 + 40 * phase))
        border = QColor(COLOR_PRIMARY)
        border.setAlpha(int(150 + 90 * phase))

        painter = QPainter(viewport)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for row in selected_rows:
            top = float(self.rowViewportPosition(row))
            row_height = float(self.rowHeight(row))
            if top + row_height <= 0.0 or top >= float(viewport.height()):
                continue
            rect = QRectF(left, top + 2.0, right - left, row_height - 4.0)
            if rect.width() <= 0 or rect.height() <= 0:
                continue
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(rect, self._FRAME_RADIUS, self._FRAME_RADIUS)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(glow, 4.0 + 1.6 * phase))
            painter.drawRoundedRect(
                rect.adjusted(-0.5, -0.5, 0.5, 0.5), self._FRAME_RADIUS, self._FRAME_RADIUS
            )
            painter.setPen(QPen(border, 1.4 + 0.6 * phase))
            painter.drawRoundedRect(rect, self._FRAME_RADIUS, self._FRAME_RADIUS)
        painter.end()


class _RosterPage(QWidget):
    """一个阶段页：一张分组名册表 + 空状态提示 + 共享呼吸时钟。"""

    selection_changed = Signal()
    add_member_requested = Signal(str)

    def __init__(
        self, stage: str, empty_hint: str, *, object_suffix: str, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.stage = stage
        self._default_empty_hint = empty_hint
        self._rows: list[_StudentRow] = []
        self._row_sids: list[str | None] = []
        self._syncing_checks = False
        self.setObjectName(f"PartyRosterPage{object_suffix}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._empty_host = QWidget(self)
        self._empty_host.setObjectName(f"PartyEmptyHost{object_suffix}")
        empty_box = QVBoxLayout(self._empty_host)
        empty_box.setContentsMargins(16, 20, 16, 20)
        empty_box.setSpacing(10)
        empty_box.addStretch(1)

        self.empty = QLabel(empty_hint)
        self.empty.setObjectName("PartyEmptyHint")
        self.empty.setTextFormat(Qt.TextFormat.PlainText)
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setStyleSheet(
            f"color: {COLOR_WB_NEUTRAL_MUTED};"
            f"font-size: {FONT_BASE}px;"
            "padding: 6px 24px;"
            "background: transparent;"
        )
        empty_box.addWidget(self.empty)

        self.empty_add_button = QPushButton("+ 新增成员")
        self.empty_add_button.setObjectName("PartyEmptyStageAddBtn")
        self.empty_add_button.setMinimumHeight(34)
        self.empty_add_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.empty_add_button.setToolTip("打开全量在册学生浏览弹窗，批量加入当前党支部")
        self.empty_add_button.clicked.connect(lambda: self.add_member_requested.emit(self.stage))
        empty_box.addWidget(self.empty_add_button, 0, Qt.AlignmentFlag.AlignCenter)
        empty_box.addStretch(1)

        self.table = _PartyRosterTable(0, len(COLUMN_TITLES))
        self.table.setObjectName(f"PartyRosterTable{object_suffix}")
        self.table.setHorizontalHeaderLabels(COLUMN_TITLES)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setAlternatingRowColors(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(_ROW_HEIGHT)
        self.table.setMinimumHeight(280)
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        for column, width in enumerate(_COLUMN_WIDTHS):
            self.table.setColumnWidth(column, width)
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(_REMARK_COLUMN, QHeaderView.ResizeMode.Stretch)
        select_header = self.table.horizontalHeaderItem(SELECT_COLUMN)
        if select_header is not None:
            select_header.setToolTip("点击「选择」表头可全选 / 取消全选本页")

        self.ticker = PartyGlowTicker(self.table.viewport(), self)
        self.table.attach_glow_ticker(self.ticker)
        self._stage_delegate = _PartyStageCellDelegate(self.ticker, self.table)
        self.table.setItemDelegateForColumn(STAGE_COLUMN, self._stage_delegate)

        self.table.itemChanged.connect(self._on_check_item_changed)
        self.table.row_check_requested.connect(self._toggle_row_check)
        header.sectionClicked.connect(self._on_header_clicked)

        layout.addWidget(self._empty_host, 1)
        layout.addWidget(self.table, 1)
        self.table.setVisible(False)

    # ------------------------------------------------------------- 生命周期
    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        self.ticker.attach()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt API
        self.ticker.detach()
        super().hideEvent(event)

    # ------------------------------------------------------------- 数据
    @property
    def rows(self) -> tuple[_StudentRow, ...]:
        return tuple(self._rows)

    def populate(
        self,
        rows: list[_StudentRow],
        *,
        selected: set[str] | None = None,
        search_query: str = "",
    ) -> None:
        """按班级分组重建表格；``selected`` 里的学号重建后保持选中。"""
        ordered = sorted(rows, key=lambda row: (row.group, row.sid))
        groups: dict[str, list[_StudentRow]] = {}
        for row in ordered:
            groups.setdefault(row.group, []).append(row)

        blocker = QSignalBlocker(self.table)
        try:
            self.table.clearSelection()
            self.table.setRowCount(0)
            self._row_sids = []
            for group, members in groups.items():
                header_row = self.table.rowCount()
                self.table.insertRow(header_row)
                self.table.setSpan(header_row, 0, 1, len(COLUMN_TITLES))
                header_item = QTableWidgetItem(f"{group} · {len(members)} 人")
                header_item.setFlags(Qt.ItemFlag.NoItemFlags)
                header_item.setTextAlignment(
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                )
                header_font = QFont(self.table.font())
                header_font.setBold(True)
                header_item.setFont(header_font)
                header_item.setForeground(QBrush(QColor(COLOR_WB_NEUTRAL_MUTED)))
                header_item.setBackground(QBrush(QColor(COLOR_WB_NEUTRAL_SURFACE_ALT)))
                self.table.setItem(header_row, 0, header_item)
                self.table.setRowHeight(header_row, _HEADER_ROW_HEIGHT)
                self._row_sids.append(None)

                for member in members:
                    table_row = self.table.rowCount()
                    self.table.insertRow(table_row)
                    checked = bool(selected) and member.sid in selected
                    check_item = QTableWidgetItem("")
                    check_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                    check_item.setData(
                        Qt.ItemDataRole.CheckStateRole,
                        Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked,
                    )
                    check_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    check_item.setToolTip("勾选后参与当前支部批量标记")
                    self.table.setItem(table_row, SELECT_COLUMN, check_item)

                    values = {
                        _ID_COLUMN: member.sid,
                        _NAME_COLUMN: member.name or "—",
                        _CLASS_COLUMN: member.class_name or "—",
                        STAGE_COLUMN: member.stage,
                        _YEAR_COLUMN: member.year or "—",
                        _SINCE_COLUMN: member.since or "—",
                        _REMARK_COLUMN: member.note or "",
                        _UPDATED_COLUMN: _format_stamp(member.updated_at),
                    }
                    for column, value in values.items():
                        cell = QTableWidgetItem(value)
                        cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                        if column == _REMARK_COLUMN:
                            cell.setTextAlignment(
                                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                            )
                        self.table.setItem(table_row, column, cell)
                    self._row_sids.append(member.sid)
        finally:
            blocker.unblock()

        self._rows = list(ordered)
        has_rows = bool(self._rows)
        searching = bool(search_query.strip())
        if not has_rows and searching:
            self.empty.setText(PARTY_SEARCH_EMPTY_HINT.format(query=search_query.strip()))
            self.empty_add_button.setVisible(False)
        else:
            self.empty.setText(self._default_empty_hint)
            self.empty_add_button.setVisible(not has_rows)
        self.table.setVisible(has_rows)
        self._empty_host.setVisible(not has_rows)
        if selected and has_rows:
            visible_sids = {row.sid for row in ordered}
            kept = set(selected) & visible_sids
            if kept:
                self.select_sids(kept)

    def row_sid(self, row: int) -> str | None:
        if 0 <= row < len(self._row_sids):
            return self._row_sids[row]
        return None

    def find_row(self, sid: str) -> _StudentRow | None:
        for row in self._rows:
            if row.sid == sid:
                return row
        return None

    def selected_sids(self) -> list[str]:
        model = self.table.selectionModel()
        if model is None:
            return []
        seen: dict[str, None] = {}
        for index in model.selectedRows():
            sid = self.row_sid(index.row())
            if sid:
                seen.setdefault(sid, None)
        return list(seen)

    def _select_rows(self, rows: list[int]) -> None:
        model = self.table.selectionModel()
        if model is None:
            return
        flags = (
            QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
        )
        for row in rows:
            model.select(self.table.model().index(row, 0), flags)

    def _on_check_item_changed(self, item: QTableWidgetItem) -> None:
        if self._syncing_checks or item.column() != SELECT_COLUMN:
            return
        row = item.row()
        if not self.row_sid(row):
            return
        model = self.table.selectionModel()
        if model is None:
            return
        checked = item.checkState() == Qt.CheckState.Checked
        flags = QItemSelectionModel.SelectionFlag.Rows
        if checked:
            flags |= QItemSelectionModel.SelectionFlag.Select
        else:
            flags |= QItemSelectionModel.SelectionFlag.Deselect
        self._syncing_checks = True
        try:
            model.select(self.table.model().index(row, 0), flags)
        finally:
            self._syncing_checks = False

    def _toggle_row_check(self, row: int) -> None:
        item = self.table.item(row, SELECT_COLUMN)
        if item is None or not self.row_sid(row):
            return
        checked = item.checkState() == Qt.CheckState.Checked
        item.setCheckState(
            Qt.CheckState.Unchecked if checked else Qt.CheckState.Checked
        )

    def _on_header_clicked(self, column: int) -> None:
        if column != SELECT_COLUMN:
            return
        data_rows = [row for row, sid in enumerate(self._row_sids) if sid]
        if not data_rows:
            return
        if len(self.selected_sids()) >= len(data_rows):
            self.clear_selection()
        else:
            self.select_all()
        self.selection_changed.emit()

    def sync_selection_checks(self) -> None:
        model = self.table.selectionModel()
        if model is None:
            return
        selected = {index.row() for index in model.selectedRows()}
        self._syncing_checks = True
        try:
            for row in range(self.table.rowCount()):
                if not self.row_sid(row):
                    continue
                item = self.table.item(row, SELECT_COLUMN)
                if item is None:
                    continue
                wanted = (
                    Qt.CheckState.Checked if row in selected else Qt.CheckState.Unchecked
                )
                if item.checkState() != wanted:
                    item.setCheckState(wanted)
        finally:
            self._syncing_checks = False

    def select_sids(self, sids: set[str] | list[str]) -> None:
        wanted = set(sids)
        blocker = QSignalBlocker(self.table)
        try:
            if not wanted:
                self.table.clearSelection()
            else:
                self._select_rows(
                    [row for row, sid in enumerate(self._row_sids) if sid in wanted]
                )
        finally:
            blocker.unblock()
        self.sync_selection_checks()

    def select_all(self) -> None:
        blocker = QSignalBlocker(self.table)
        try:
            self.table.clearSelection()
            self._select_rows([row for row, sid in enumerate(self._row_sids) if sid])
        finally:
            blocker.unblock()
        self.sync_selection_checks()

    def clear_selection(self) -> None:
        blocker = QSignalBlocker(self.table)
        try:
            self.table.clearSelection()
        finally:
            blocker.unblock()
        self.sync_selection_checks()


@dataclass(frozen=True)
class _AddMemberCandidate:
    """新增支部成员弹窗中的一名在册学生候选项。"""

    sid: str
    name: str
    class_name: str
    current_stage: str = ""
    other_memberships: tuple[tuple[str, str], ...] = ()
    missing_sid: bool = False

    @property
    def group(self) -> str:
        return self.class_name.strip() or "未分班"

    @property
    def selectable(self) -> bool:
        return (not self.missing_sid) and (not self.current_stage)

    @property
    def other_summary(self) -> str:
        if not self.other_memberships:
            return "—"
        return "、".join(f"{bname}（{stage}）" for bname, stage in self.other_memberships)

    def matches(self, folded_query: str, class_filter: str) -> bool:
        if class_filter and self.group != class_filter:
            return False
        if not folded_query:
            return True
        haystack = " ".join(
            (
                self.sid,
                self.name,
                self.class_name,
                self.current_stage,
                self.other_summary,
            )
        ).casefold()
        return folded_query in haystack


def _add_dialog_stylesheet() -> str:
    return (
        f"QDialog#PartyAddMembersDialog {{"
        f"  background: {COLOR_PAGE_BG};"
        f"  color: {COLOR_INK};"
        f"}}"
        f"QLabel#AddMemberHeroTitle {{"
        f"  color: {COLOR_INK_HEADING};"
        f"  font-size: {FONT_LG}px;"
        f"  font-weight: 700;"
        f"}}"
        f"QLabel#AddMemberBranchPath {{"
        f"  color: {COLOR_INK_MUTED};"
        f"  font-size: {FONT_SM}px;"
        f"}}"
        f"QLabel#AddMemberSelectedPill {{"
        f"  color: {COLOR_WB_PRIMARY_DARK};"
        f"  background: {COLOR_PRIMARY_LIGHT};"
        f"  border: 1px solid {COLOR_PRIMARY_BORDER};"
        f"  border-radius: {RADIUS_CARD}px;"
        f"  padding: 4px 12px;"
        f"  font-size: {FONT_SM}px;"
        f"  font-weight: 700;"
        f"}}"
        f"QLabel#AddMemberSectionTitle {{"
        f"  color: {COLOR_INK_HEADING};"
        f"  font-size: {FONT_MD}px;"
        f"  font-weight: 700;"
        f"}}"
        f"QLabel#AddMemberHintLabel {{"
        f"  color: {COLOR_INK_MUTED};"
        f"  font-size: {FONT_SM}px;"
        f"}}"
        f"QLabel#AddMemberSummaryBar {{"
        f"  color: {COLOR_WB_PRIMARY_DARK};"
        f"  font-size: {FONT_SM}px;"
        f"  font-weight: 600;"
        f"}}"
        f"QLineEdit#AddMemberSearchEdit, QLineEdit#AddMemberNoteEdit {{"
        f"  background: {COLOR_SURFACE};"
        f"  color: {COLOR_INK};"
        f"  border: 1px solid {COLOR_LINE_DARK};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"  padding: 5px 10px;"
        f"  font-size: {FONT_SM}px;"
        f"}}"
        f"QLineEdit#AddMemberSearchEdit:focus, QLineEdit#AddMemberNoteEdit:focus {{"
        f"  border-color: {COLOR_PRIMARY};"
        f"}}"
        f"QComboBox#AddMemberClassCombo, QComboBox#AddMemberStageCombo, QComboBox#AddMemberYearCombo {{"
        f"  background: {COLOR_SURFACE};"
        f"  color: {COLOR_INK};"
        f"  border: 1px solid {COLOR_LINE_DARK};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"  padding: 4px 10px;"
        f"  font-size: {FONT_SM}px;"
        f"}}"
        f"QComboBox#AddMemberClassCombo:focus, QComboBox#AddMemberStageCombo:focus, QComboBox#AddMemberYearCombo:focus {{"
        f"  border-color: {COLOR_PRIMARY};"
        f"}}"
        f"QTableWidget#AddMemberTable {{"
        f"  background: {COLOR_SURFACE};"
        f"  alternate-background-color: {COLOR_SURFACE_ALT};"
        f"  border: 1px solid {COLOR_GLASS_BORDER};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"  gridline-color: {COLOR_LINE};"
        f"  selection-background-color: {COLOR_PRIMARY_LIGHT};"
        f"  selection-color: {COLOR_INK_HEADING};"
        f"  outline: none;"
        f"}}"
        f"QTableWidget#AddMemberTable QHeaderView::section {{"
        f"  background: {COLOR_SURFACE_ALT};"
        f"  color: {COLOR_INK_HEADING};"
        f"  border: none;"
        f"  border-right: 1px solid {COLOR_LINE};"
        f"  border-bottom: 1px solid {COLOR_LINE_DARK};"
        f"  padding: 6px 8px;"
        f"  font-size: {FONT_SM}px;"
        f"  font-weight: 700;"
        f"}}"
        f"QFrame#AddMemberConfigPanel {{"
        f"  background: {COLOR_SURFACE_ALT};"
        f"  border: 1px solid {COLOR_GLASS_BORDER};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"}}"
        f"QFrame#AddMemberErrorBanner {{"
        f"  background: {COLOR_PARTY_TIMELINE_BADGE_BG};"
        f"  border: 1px solid {COLOR_PARTY_TIMELINE_BADGE_BORDER};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"}}"
        f"QLabel#AddMemberErrorText {{"
        f"  color: {COLOR_DANGER_TEXT};"
        f"  font-size: {FONT_SM}px;"
        f"  font-weight: 600;"
        f"}}"
        f"QPushButton#AddMemberSubmitBtn {{"
        f"  background: {COLOR_PRIMARY};"
        f"  color: {COLOR_SURFACE};"
        f"  border: 1px solid {COLOR_PRIMARY};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"  padding: 6px 18px;"
        f"  font-size: {FONT_BASE}px;"
        f"  font-weight: 700;"
        f"}}"
        f"QPushButton#AddMemberSubmitBtn:hover {{"
        f"  background: {COLOR_PRIMARY_HOVER};"
        f"}}"
        f"QPushButton#AddMemberSubmitBtn:pressed {{"
        f"  background: {COLOR_PRIMARY_PRESSED};"
        f"}}"
        f"QPushButton#AddMemberSubmitBtn:disabled {{"
        f"  background: {COLOR_SURFACE_ALT};"
        f"  color: {COLOR_INK_MUTED};"
        f"  border-color: {COLOR_LINE};"
        f"}}"
        f"QPushButton#AddMemberGhostBtn {{"
        f"  background: {COLOR_SURFACE};"
        f"  color: {COLOR_INK};"
        f"  border: 1px solid {COLOR_LINE_DARK};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"  padding: 5px 12px;"
        f"  font-size: {FONT_SM}px;"
        f"}}"
        f"QPushButton#AddMemberGhostBtn:hover {{"
        f"  background: {COLOR_PRIMARY_LIGHT};"
        f"  border-color: {COLOR_PRIMARY};"
        f"  color: {COLOR_WB_PRIMARY_DARK};"
        f"}}"
        f"QPushButton#AddMemberGhostBtn:disabled {{"
        f"  color: {COLOR_INK_MUTED};"
        f"  border-color: {COLOR_LINE};"
        f"}}"
    )


def _initial_add_dialog_size(parent: QWidget | None) -> QSize:
    default_w, default_h = (820, 620)
    min_w, min_h = (700, 500)
    screen = None
    try:
        if parent is not None:
            screen = parent.screen()
    except Exception:  # noqa: BLE001
        screen = None
    if screen is None:
        try:
            screen = QGuiApplication.primaryScreen()
        except Exception:  # noqa: BLE001
            screen = None
    if screen is not None:
        try:
            avail = screen.availableGeometry()
            max_w = max(min_w, int(avail.width() * 0.90))
            max_h = max(min_h, int(avail.height() * 0.90))
            default_w = min(default_w, max_w)
            default_h = min(default_h, max_h)
        except Exception:  # noqa: BLE001
            pass
    return QSize(default_w, default_h)


class PartyAddMembersDialog(QDialog):
    """新增支部成员弹窗：浏览全量非归档在册学生、搜索筛选、单/多选批量加入当前支部。"""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        branch: PartyBranch,
        candidates: Sequence[_AddMemberCandidate],
        default_stage: str = PARTY_STAGES[0],
        on_submit: Callable[[list[str], str, str, str, str], Any] | None = None,
        reload_candidates: Callable[[], Sequence[_AddMemberCandidate]] | None = None,
    ) -> None:
        super().__init__(parent)
        self._branch = branch
        self._candidates: list[_AddMemberCandidate] = list(candidates)
        self._visible_candidates: list[_AddMemberCandidate] = []
        self._selected_sids: set[str] = set()
        self._row_checkboxes: list[QCheckBox] = []
        self._on_submit = on_submit
        self._reload_candidates = reload_candidates
        self._submitting = False
        self._added_sids: list[str] = []
        self._target_stage: str = default_stage if default_stage in PARTY_STAGES else PARTY_STAGES[0]

        self.setObjectName("PartyAddMembersDialog")
        self.setWindowTitle("新增支部成员")
        self.setModal(True)
        self.setMinimumSize(700, 500)
        self.resize(_initial_add_dialog_size(parent))
        self.setStyleSheet(_add_dialog_stylesheet())

        self._build_ui(default_stage=self._target_stage)
        self._rebuild_class_options()
        self._apply_filter()

    @staticmethod
    def _plain_label(text: str = "", object_name: str = "", *, word_wrap: bool = False) -> QLabel:
        lbl = QLabel(text)
        lbl.setTextFormat(Qt.TextFormat.PlainText)
        lbl.setWordWrap(word_wrap)
        if object_name:
            lbl.setObjectName(object_name)
        return lbl

    def _build_ui(self, *, default_stage: str) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        # 1. 顶部说明区：当前支部完整路径 + 已选数量胶囊
        hero = make_page_hero(object_name="AddMemberHero")
        hero_row = QHBoxLayout(hero)
        hero_row.setContentsMargins(16, 12, 16, 12)
        hero_row.setSpacing(10)

        hero_col = QVBoxLayout()
        hero_col.setSpacing(3)
        title_line = QHBoxLayout()
        title_line.setSpacing(8)
        self._hero_dot = BreathingIndicator("primary", size=10, parent=hero)
        title_line.addWidget(self._hero_dot)
        title_line.addWidget(self._plain_label("新增支部成员", "AddMemberHeroTitle"))
        title_line.addStretch(1)
        hero_col.addLayout(title_line)

        full_path = (
            f"{self._branch.org_path} / {self._branch.name}"
            if self._branch.org_path
            else self._branch.name
        )
        self._branch_label = self._plain_label(
            f"当前目标支部：{full_path}",
            "AddMemberBranchPath",
            word_wrap=True,
        )
        self._branch_label.setToolTip(full_path)
        hero_col.addWidget(self._branch_label)
        hero_row.addLayout(hero_col, 1)

        self._selected_pill = self._plain_label("已选 0 人", "AddMemberSelectedPill")
        self._selected_pill.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        hero_row.addWidget(self._selected_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(hero)

        # 2. 中部：搜索与班级筛选 + 全选/清空工具栏
        card = make_glass_card(object_name="AddMemberTableCard", reveal=False)
        card_box = QVBoxLayout(card)
        card_box.setContentsMargins(14, 12, 14, 12)
        card_box.setSpacing(10)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)

        self._search_edit = QLineEdit()
        self._search_edit.setObjectName("AddMemberSearchEdit")
        self._search_edit.setAccessibleName("在册学生实时搜索")
        self._search_edit.setPlaceholderText("搜索学号、姓名或班级...")
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.setMinimumHeight(32)
        self._search_edit.textChanged.connect(self._on_filter_changed)
        filter_row.addWidget(self._search_edit, 2)

        self._class_combo = QComboBox()
        self._class_combo.setObjectName("AddMemberClassCombo")
        self._class_combo.setAccessibleName("班级筛选")
        self._class_combo.setMinimumHeight(32)
        self._class_combo.setMinimumWidth(148)
        self._class_combo.currentIndexChanged.connect(self._on_filter_changed)
        filter_row.addWidget(self._class_combo, 1)

        self._clear_filter_button = QPushButton("重置筛选")
        self._clear_filter_button.setObjectName("AddMemberGhostBtn")
        self._clear_filter_button.setAutoDefault(False)
        self._clear_filter_button.setDefault(False)
        self._clear_filter_button.setMinimumHeight(32)
        self._clear_filter_button.clicked.connect(self.clear_filters)
        filter_row.addWidget(self._clear_filter_button)

        self._select_visible_button = QPushButton("全选可见")
        self._select_visible_button.setObjectName("AddMemberGhostBtn")
        self._select_visible_button.setAutoDefault(False)
        self._select_visible_button.setDefault(False)
        self._select_visible_button.setMinimumHeight(32)
        self._select_visible_button.setToolTip("仅勾选当前筛选结果中尚未加入当前支部的学生")
        self._select_visible_button.clicked.connect(self.select_visible)
        filter_row.addWidget(self._select_visible_button)

        self._clear_selection_button = QPushButton("清空选择")
        self._clear_selection_button.setObjectName("AddMemberGhostBtn")
        self._clear_selection_button.setAutoDefault(False)
        self._clear_selection_button.setDefault(False)
        self._clear_selection_button.setMinimumHeight(32)
        self._clear_selection_button.clicked.connect(self.clear_selection)
        filter_row.addWidget(self._clear_selection_button)
        card_box.addLayout(filter_row)

        self._selection_summary = self._plain_label("", "AddMemberSummaryBar", word_wrap=True)
        card_box.addWidget(self._selection_summary)

        table = QTableWidget(0, len(ADD_MEMBER_COLUMN_TITLES))
        table.setObjectName("AddMemberTable")
        table.setHorizontalHeaderLabels(list(ADD_MEMBER_COLUMN_TITLES))
        table.setAlternatingRowColors(True)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(36)
        table.setMinimumHeight(210)
        header = table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setMinimumHeight(34)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        table.setColumnWidth(ADD_SELECT_COLUMN, 54)
        table.setColumnWidth(ADD_NAME_COLUMN, 96)
        table.setColumnWidth(ADD_ID_COLUMN, 114)
        table.setColumnWidth(ADD_CLASS_COLUMN, 120)
        table.setColumnWidth(ADD_STAGE_COLUMN, 124)
        header.setSectionResizeMode(ADD_SELECT_COLUMN, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(ADD_NAME_COLUMN, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(ADD_ID_COLUMN, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(ADD_CLASS_COLUMN, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(ADD_STAGE_COLUMN, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(ADD_OTHER_BRANCH_COLUMN, QHeaderView.ResizeMode.Stretch)
        select_header = table.horizontalHeaderItem(ADD_SELECT_COLUMN)
        if select_header is not None:
            select_header.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        table.cellClicked.connect(self._on_table_cell_clicked)

        self._table = table
        card_box.addWidget(table, 1)

        self._empty_hint_label = self._plain_label("", "AddMemberHintLabel", word_wrap=True)
        self._empty_hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_hint_label.setVisible(False)
        card_box.addWidget(self._empty_hint_label)
        root.addWidget(card, 1)

        # 3. 底部固定目标身份与校验区
        config_panel = QFrame(self)
        config_panel.setObjectName("AddMemberConfigPanel")
        config_box = QVBoxLayout(config_panel)
        config_box.setContentsMargins(14, 10, 14, 10)
        config_box.setSpacing(8)

        cfg_row = QHBoxLayout()
        cfg_row.setSpacing(8)
        cfg_row.addWidget(self._plain_label("目标身份", "AddMemberHintLabel"))
        self._stage_combo = QComboBox()
        self._stage_combo.setObjectName("AddMemberStageCombo")
        self._stage_combo.setMinimumHeight(32)
        self._stage_combo.setMinimumWidth(132)
        for stage in PARTY_STAGES:
            self._stage_combo.addItem(stage)
        stage_idx = self._stage_combo.findText(default_stage)
        if stage_idx >= 0:
            self._stage_combo.setCurrentIndex(stage_idx)
        cfg_row.addWidget(self._stage_combo)

        cfg_row.addWidget(self._plain_label("学年度", "AddMemberHintLabel"))
        self._year_combo = QComboBox()
        self._year_combo.setObjectName("AddMemberYearCombo")
        self._year_combo.setMinimumHeight(32)
        self._year_combo.setMinimumWidth(116)
        self._year_combo.addItem("未填写", "")
        for year in party_year_options():
            self._year_combo.addItem(year, year)
        cfg_row.addWidget(self._year_combo)

        cfg_row.addWidget(self._plain_label("确立日期", "AddMemberHintLabel"))
        self._since_edit = ThemedDateEdit()
        self._since_edit.setObjectName("AddMemberSinceEdit")
        self._since_edit.setMinimumHeight(32)
        self._since_edit.setMinimumWidth(144)
        self._since_edit.setCalendarPopup(True)
        self._since_edit.setDisplayFormat("yyyy-MM-dd")
        self._since_edit.setMinimumDate(_DATE_EMPTY)
        self._since_edit.setMaximumDate(QDate.currentDate())
        self._since_edit.setSpecialValueText("未填写")
        self._since_edit.setDate(_DATE_EMPTY)
        self._since_edit.setToolTip("非团员阶段必须选择正式确立日期，且不能晚于今天")
        style_calendar_popup(self._since_edit)
        cfg_row.addWidget(self._since_edit)

        self._note_edit = QLineEdit()
        self._note_edit.setObjectName("AddMemberNoteEdit")
        self._note_edit.setMinimumHeight(32)
        self._note_edit.setMaxLength(200)
        self._note_edit.setPlaceholderText("备注（选填）")
        cfg_row.addWidget(self._note_edit, 1)
        config_box.addLayout(cfg_row)
        root.addWidget(config_panel)

        # 4. 错误横幅（默认隐藏；校验失败或并发冲突时清晰展示）
        self._error_banner = QFrame(self)
        self._error_banner.setObjectName("AddMemberErrorBanner")
        error_layout = QHBoxLayout(self._error_banner)
        error_layout.setContentsMargins(12, 8, 12, 8)
        self._error_label = self._plain_label("", "AddMemberErrorText", word_wrap=True)
        error_layout.addWidget(self._error_label, 1)
        self._error_banner.setVisible(False)
        root.addWidget(self._error_banner)

        # 5. 底部按钮行
        footer = QHBoxLayout()
        footer.setSpacing(10)
        footer_hint = self._plain_label(
            "已在当前支部标记身份的学生不可在此重复添加；如需修改阶段请在主页面批量保存。",
            "AddMemberHintLabel",
            word_wrap=True,
        )
        footer.addWidget(footer_hint, 1)

        self._cancel_button = QPushButton("取消")
        self._cancel_button.setObjectName("AddMemberGhostBtn")
        self._cancel_button.setAutoDefault(False)
        self._cancel_button.setDefault(False)
        self._cancel_button.setMinimumHeight(CONTROL_H_SM)
        self._cancel_button.clicked.connect(self.reject)
        footer.addWidget(self._cancel_button)

        self._submit_button = QPushButton("加入当前支部（0）")
        self._submit_button.setObjectName("AddMemberSubmitBtn")
        self._submit_button.setAutoDefault(False)
        self._submit_button.setDefault(False)
        self._submit_button.setMinimumHeight(CONTROL_H_SM)
        self._submit_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._submit_button.clicked.connect(self._on_submit_clicked)
        footer.addWidget(self._submit_button)
        root.addLayout(footer)

    # ------------------------------------------------------------------ 对外访问器
    @property
    def search_edit(self) -> QLineEdit:
        return self._search_edit

    @property
    def class_combo(self) -> QComboBox:
        return self._class_combo

    @property
    def table(self) -> QTableWidget:
        return self._table

    @property
    def stage_combo(self) -> QComboBox:
        return self._stage_combo

    @property
    def year_combo(self) -> QComboBox:
        return self._year_combo

    @property
    def since_edit(self) -> ThemedDateEdit:
        return self._since_edit

    @property
    def note_edit(self) -> QLineEdit:
        return self._note_edit

    @property
    def submit_button(self) -> QPushButton:
        return self._submit_button

    @property
    def cancel_button(self) -> QPushButton:
        return self._cancel_button

    @property
    def select_visible_button(self) -> QPushButton:
        return self._select_visible_button

    @property
    def clear_selection_button(self) -> QPushButton:
        return self._clear_selection_button

    @property
    def clear_filter_button(self) -> QPushButton:
        return self._clear_filter_button

    @property
    def selection_summary_label(self) -> QLabel:
        return self._selection_summary

    @property
    def error_banner(self) -> QWidget:
        return self._error_banner

    @property
    def error_label(self) -> QLabel:
        return self._error_label

    @property
    def branch_label(self) -> QLabel:
        return self._branch_label

    @property
    def added_sids(self) -> list[str]:
        return list(self._added_sids)

    @property
    def target_stage(self) -> str:
        return self._target_stage

    def visible_candidates(self) -> tuple[_AddMemberCandidate, ...]:
        return tuple(self._visible_candidates)

    def selected_sids(self) -> list[str]:
        return [c.sid for c in self._candidates if c.selectable and c.sid in self._selected_sids]

    def row_checkbox(self, row: int) -> QCheckBox | None:
        if 0 <= row < len(self._row_checkboxes):
            return self._row_checkboxes[row]
        return None

    def find_row_by_sid(self, sid: str) -> int:
        for row, cand in enumerate(self._visible_candidates):
            if cand.sid == sid:
                return row
        return -1

    def set_sid_checked(self, sid: str, checked: bool) -> bool:
        target = next((c for c in self._candidates if c.sid == sid), None)
        if target is None or not target.selectable:
            return False
        if checked:
            self._selected_sids.add(sid)
        else:
            self._selected_sids.discard(sid)
        row = self.find_row_by_sid(sid)
        if row >= 0 and row < len(self._row_checkboxes):
            cb = self._row_checkboxes[row]
            blocker = QSignalBlocker(cb)
            try:
                cb.setChecked(checked)
            finally:
                blocker.unblock()
        self._clear_error()
        self._sync_selection_summary()
        return True

    def select_visible(self) -> None:
        self._clear_error()
        for row, cand in enumerate(self._visible_candidates):
            if cand.selectable:
                self._selected_sids.add(cand.sid)
                if row < len(self._row_checkboxes):
                    cb = self._row_checkboxes[row]
                    blocker = QSignalBlocker(cb)
                    try:
                        cb.setChecked(True)
                    finally:
                        blocker.unblock()
        self._sync_selection_summary()

    def clear_selection(self) -> None:
        self._clear_error()
        self._selected_sids.clear()
        for cb in self._row_checkboxes:
            blocker = QSignalBlocker(cb)
            try:
                cb.setChecked(False)
            finally:
                blocker.unblock()
        self._sync_selection_summary()

    def clear_filters(self) -> None:
        b1 = QSignalBlocker(self._search_edit)
        b2 = QSignalBlocker(self._class_combo)
        try:
            self._search_edit.clear()
            self._class_combo.setCurrentIndex(0)
        finally:
            b1.unblock()
            b2.unblock()
        self._apply_filter()

    # ------------------------------------------------------------------ 内部渲染与交互
    def _rebuild_class_options(self) -> None:
        prev = str(self._class_combo.currentData() or "")
        groups = sorted({cand.group for cand in self._candidates})
        blocker = QSignalBlocker(self._class_combo)
        try:
            self._class_combo.clear()
            self._class_combo.addItem("全部班级", "")
            for group in groups:
                self._class_combo.addItem(group, group)
            idx = self._class_combo.findData(prev)
            self._class_combo.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            blocker.unblock()

    def _on_filter_changed(self, *_args) -> None:
        self._clear_error()
        self._apply_filter()

    def _apply_filter(self) -> None:
        raw_query = self._search_edit.text().strip()
        folded = raw_query.casefold()
        class_filter = str(self._class_combo.currentData() or "")
        self._clear_filter_button.setEnabled(bool(raw_query or class_filter))

        self._visible_candidates = [
            cand for cand in self._candidates if cand.matches(folded, class_filter)
        ]
        self._populate_table()
        self._sync_selection_summary()

    def _populate_table(self) -> None:
        rows = self._visible_candidates
        self._row_checkboxes = []
        self._table.setRowCount(len(rows))
        has_rows = bool(rows)
        self._table.setVisible(has_rows)
        self._empty_hint_label.setVisible(not has_rows)
        if not has_rows:
            if not self._candidates:
                self._empty_hint_label.setText(
                    "暂无在册非归档学生，请先在成绩分析页或学生资料中录入学生信息。"
                )
            else:
                self._empty_hint_label.setText(
                    "没有符合当前搜索或班级筛选条件的学生，清空筛选条件后可查看全部在册学生。"
                )
            return

        for row, cand in enumerate(rows):
            host = QWidget()
            host.setAutoFillBackground(False)
            hbox = QHBoxLayout(host)
            hbox.setContentsMargins(0, 0, 0, 0)
            hbox.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cb = QCheckBox()
            cb.setAccessibleName(f"勾选 {cand.name or cand.sid}")
            cb.setEnabled(cand.selectable)
            cb.setChecked(cand.selectable and cand.sid in self._selected_sids)
            if cand.missing_sid:
                cb.setToolTip("该学生缺少学号，不可加入党支部")
            elif cand.current_stage:
                cb.setToolTip(
                    f"已在当前支部标记为「{cand.current_stage}」，如需调整请使用主页面批量标记"
                )
            else:
                cb.setToolTip("勾选后批量加入当前党支部")
            cb.stateChanged.connect(
                lambda state, sid=cand.sid, r=row: self._on_checkbox_changed(r, sid, state)
            )
            hbox.addWidget(cb)
            self._table.setCellWidget(row, ADD_SELECT_COLUMN, host)
            self._row_checkboxes.append(cb)

            sid_display = "缺少学号" if cand.missing_sid else cand.sid
            stage_display = (
                "缺少学号"
                if cand.missing_sid
                else (cand.current_stage if cand.current_stage else "未加入")
            )
            other_display = cand.other_summary
            cells = (
                (ADD_NAME_COLUMN, cand.name or "—", cand.name or "—"),
                (ADD_ID_COLUMN, sid_display, sid_display),
                (ADD_CLASS_COLUMN, cand.class_name or "—", cand.class_name or "—"),
                (ADD_STAGE_COLUMN, stage_display, stage_display),
                (ADD_OTHER_BRANCH_COLUMN, other_display, other_display),
            )
            muted_brush = QBrush(QColor(COLOR_INK_MUTED))
            for col, text, tip in cells:
                item = QTableWidgetItem(text)
                item.setToolTip(tip)
                item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                if not cand.selectable:
                    item.setForeground(muted_brush)
                elif col == ADD_STAGE_COLUMN:
                    item.setForeground(QBrush(QColor(COLOR_WB_PRIMARY_DARK)))
                if col == ADD_STAGE_COLUMN and cand.current_stage:
                    f = QFont(self._table.font())
                    f.setBold(True)
                    item.setFont(f)
                self._table.setItem(row, col, item)
            row_h = max(36, host.minimumSizeHint().height() + 8)
            self._table.setRowHeight(row, row_h)

    def _on_checkbox_changed(self, row: int, sid: str, state: int) -> None:
        if not 0 <= row < len(self._visible_candidates):
            return
        cand = self._visible_candidates[row]
        wanted = state == Qt.CheckState.Checked.value
        if wanted and not cand.selectable:
            cb = self._row_checkboxes[row]
            blocker = QSignalBlocker(cb)
            try:
                cb.setChecked(False)
            finally:
                blocker.unblock()
            return
        if wanted:
            self._selected_sids.add(sid)
        else:
            self._selected_sids.discard(sid)
        self._clear_error()
        self._sync_selection_summary()

    def _on_table_cell_clicked(self, row: int, column: int) -> None:
        if column == ADD_SELECT_COLUMN or not 0 <= row < len(self._visible_candidates):
            return
        cand = self._visible_candidates[row]
        if not cand.selectable:
            if cand.missing_sid:
                self._show_error("该记录缺少学号，请先在学生档案中补齐学号后再加入支部。")
            else:
                self._show_error(
                    f"「{cand.name or cand.sid}」已在当前支部担任「{cand.current_stage}」，"
                    "如需修改请关闭弹窗后在主页面批量调整。"
                )
            return
        self.set_sid_checked(cand.sid, cand.sid not in self._selected_sids)

    def _sync_selection_summary(self) -> None:
        selectable_sids = {c.sid for c in self._candidates if c.selectable}
        self._selected_sids &= selectable_sids
        total = len(self._selected_sids)
        visible_selectable = {c.sid for c in self._visible_candidates if c.selectable}
        hidden = len(self._selected_sids - visible_selectable)

        self._selected_pill.setText(f"已选 {total} 人")
        self._submit_button.setText(f"加入当前支部（{total}）")

        if hidden > 0:
            self._selection_summary.setText(
                f"已选 {total} 人，其中 {hidden} 人因当前筛选条件隐藏（提交时仍会一并加入）"
            )
        else:
            self._selection_summary.setText(
                f"已选 {total} 人 · 当前可见 {len(self._visible_candidates)} 人 · 可新加入 {len(selectable_sids)} 人"
            )

        self._select_visible_button.setEnabled(bool(visible_selectable))
        self._clear_selection_button.setEnabled(total > 0)

    def _show_error(self, message: str) -> None:
        self._error_label.setText(str(message).strip())
        self._error_banner.setVisible(True)

    def _clear_error(self) -> None:
        self._error_label.clear()
        self._error_banner.setVisible(False)

    def _since_value(self) -> str:
        if self._since_edit.date() == _DATE_EMPTY:
            return ""
        return self._since_edit.date().toString("yyyy-MM-dd")

    def _validated_target(self) -> tuple[str, str, str, str] | None:
        stage = self._stage_combo.currentText()
        year = str(self._year_combo.currentData() or "")
        since = self._since_value()
        note = self._note_edit.text().strip()
        if not year:
            self._show_error("请选择学年度。")
            return None
        if stage != "团员" and not since:
            self._show_error("请选择正式确立日期（仅团员可留空）。")
            return None
        if since:
            chosen = QDate.fromString(since, "yyyy-MM-dd")
            if not chosen.isValid() or chosen > QDate.currentDate():
                self._show_error("正式确立日期不能晚于今天。")
                return None
        return stage, year, since, note

    def _format_conflict_names(
        self,
        conflict_sids: Sequence[str],
        candidates_by_sid: dict[str, _AddMemberCandidate] | None = None,
    ) -> str:
        lookup = (
            candidates_by_sid
            if candidates_by_sid is not None
            else {c.sid: c for c in self._candidates}
        )
        labels: list[str] = []
        for sid in conflict_sids:
            cand = lookup.get(sid)
            if cand is not None and cand.name:
                labels.append(f"{cand.name}（{sid}）")
            else:
                labels.append(sid)
        return "、".join(labels[:4]) + (" 等" if len(labels) > 4 else "")

    def _apply_conflict_refresh(
        self,
        conflict_sids: Sequence[str],
        *,
        latest_candidates: list[_AddMemberCandidate] | None = None,
    ) -> dict[str, _AddMemberCandidate]:
        conflict_set = {str(sid) for sid in conflict_sids}
        if latest_candidates is not None:
            latest_by_sid = {c.sid: c for c in latest_candidates}
            self._candidates = latest_candidates
            self._selected_sids = {
                sid
                for sid in self._selected_sids
                if sid not in conflict_set
                and sid in latest_by_sid
                and latest_by_sid[sid].selectable
            }
            self._rebuild_class_options()
            self._apply_filter()
            return latest_by_sid
        self._selected_sids -= conflict_set
        self._apply_filter()
        return {c.sid: c for c in self._candidates}

    def _on_submit_clicked(self) -> None:
        self.submit()

    def submit(self) -> bool:
        if self._submitting:
            return False
        self._clear_error()
        sids = self.selected_sids()
        if not sids:
            self._show_error("请先勾选至少一名要加入当前支部的学生。")
            return False
        target = self._validated_target()
        if target is None:
            return False
        stage, year, since, note = target

        # 提交前实时复核支部与成员状态，防止打开弹窗期间数据变化引起静默覆盖
        if self._reload_candidates is not None:
            try:
                latest_candidates = list(self._reload_candidates())
            except Exception as exc:  # noqa: BLE001
                detail = str(exc).strip() or exc.__class__.__name__
                self._show_error(f"提交前核验失败：{detail}")
                return False

            latest_by_sid = {c.sid: c for c in latest_candidates}
            conflicts: list[str] = []
            for sid in sids:
                cand = latest_by_sid.get(sid)
                if cand is None or not cand.selectable:
                    conflicts.append(sid)
            if conflicts:
                self._apply_conflict_refresh(conflicts, latest_candidates=latest_candidates)
                preview = self._format_conflict_names(conflicts, latest_by_sid)
                self._show_error(
                    f"检测到以下学生状态已变化（可能已加入当前支部或已归档）：{preview}。"
                    "已更新列表并取消冲突勾选，请核对后重新提交。"
                )
                return False

        self._submitting = True
        self._submit_button.setEnabled(False)
        try:
            if self._on_submit is not None:
                self._on_submit(list(sids), stage, year, since, note)
        except PartyMemberConflictError as exc:
            latest_candidates: list[_AddMemberCandidate] | None = None
            if self._reload_candidates is not None:
                try:
                    latest_candidates = list(self._reload_candidates())
                except Exception:  # noqa: BLE001 - 刷新失败时仍剔除异常携带的冲突勾选
                    latest_candidates = None
            conflict_sids = list(exc.conflict_student_ids) or [
                sid
                for sid in sids
                if sid in (set(exc.existing_student_ids) | set(exc.archived_student_ids))
            ]
            lookup = self._apply_conflict_refresh(
                conflict_sids,
                latest_candidates=latest_candidates,
            )
            reasons: list[str] = []
            if exc.existing_student_ids:
                reasons.append(
                    f"已在当前支部：{self._format_conflict_names(exc.existing_student_ids, lookup)}"
                )
            if exc.archived_student_ids:
                reasons.append(
                    f"已归档：{self._format_conflict_names(exc.archived_student_ids, lookup)}"
                )
            reason = "；".join(reasons) if reasons else (str(exc).strip() or "目标学生状态已变化")
            self._show_error(
                f"提交未写入（{reason}）。"
                "已更新列表并取消冲突勾选，其余勾选与填写内容已保留，请核对后重试。"
            )
            return False
        except Exception as exc:  # noqa: BLE001
            detail = str(exc).strip() or exc.__class__.__name__
            self._show_error(f"加入失败：{detail}（已保留所选成员与填写内容，请核对后重试）")
            return False
        finally:
            self._submitting = False
            self._submit_button.setEnabled(True)

        self._added_sids = list(sids)
        self._target_stage = stage
        self.accept()
        return True


class PartyPage(QWidget):
    """党员发展页：无支部空态卡 + 多支部树形下拉工作区。"""

    roster_changed = Signal()

    def __init__(self, store=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._store = store
        self._username = ""
        self._branches: tuple[PartyBranch, ...] = ()
        self._org_tree: tuple[PartyOrgNode, ...] = ()
        self._current_branch_id: str = ""
        self._has_legacy_data: bool = False
        self._legacy_count: int = 0
        self._legacy_missing_sid_count: int = 0
        self._legacy_records: tuple[LegacyPartyRecord, ...] = ()
        self._load_error: str = ""

        self._rows: list[_StudentRow] = []
        self._counts: dict[str, int] = {}
        self._keys: tuple[str, ...] = PARTY_STAGES

        self.setObjectName("PartyPage")
        self.setStyleSheet(_page_stylesheet())

        self._outer_stack = QStackedWidget(self)
        self._outer_stack.setObjectName("PartyWorkspaceStack")

        # ------------------------------------------------------------ 页 0：无支部空态
        self._empty_workspace_page = QWidget()
        self._empty_workspace_page.setObjectName("PartyEmptyWorkspacePage")
        empty_layout = QVBoxLayout(self._empty_workspace_page)
        left, top, right, bottom = PAGE_PAD
        empty_layout.setContentsMargins(left, top, right, bottom)
        empty_layout.setSpacing(CARD_INNER_GAP)
        empty_layout.addStretch(1)

        card_row = QHBoxLayout()
        card_row.addStretch(1)
        self._empty_card = PartyEmptyHeroCard(parent=self._empty_workspace_page)
        self._empty_card.create_requested.connect(self._on_empty_card_clicked)
        card_row.addWidget(self._empty_card)
        card_row.addStretch(1)
        empty_layout.addLayout(card_row)

        self._empty_status_label = QLabel("")
        self._empty_status_label.setObjectName("PartyEmptyStatusLabel")
        self._empty_status_label.setTextFormat(Qt.TextFormat.PlainText)
        self._empty_status_label.setWordWrap(True)
        self._empty_status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_status_label.setVisible(False)
        empty_layout.addWidget(self._empty_status_label)
        empty_layout.addStretch(1)

        self._outer_stack.addWidget(self._empty_workspace_page)

        # ------------------------------------------------------------ 页 1：多支部工作区
        self._workspace_page = QWidget()
        self._workspace_page.setObjectName("PartyActiveWorkspacePage")
        surface = QWidget()
        surface.setObjectName("PartySurface")
        root = QVBoxLayout(surface)
        root.setContentsMargins(left, top, right, bottom)
        root.setSpacing(CARD_GAP)

        # 1. 顶部说明区
        hero = make_page_hero()
        hero_row = QHBoxLayout(hero)
        hero_row.setContentsMargins(20, 14, 20, 14)
        hero_row.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setSpacing(4)
        title_line = QHBoxLayout()
        title_line.setSpacing(8)
        self._hero_dot = BreathingIndicator("primary", size=11)
        title_line.addWidget(self._hero_dot)
        title_line.addWidget(label("党员发展", "PageHeroTitle"))
        title_line.addStretch(1)
        title_col.addLayout(title_line)

        self._hero_sub = label(
            "按党支部隔离统筹团员、入党积极分子、发展对象、预备党员、中共党员五个发展阶段，"
            "在册学生以学生主档为唯一真源。",
            "PageHeroSub",
        )
        self._hero_sub.setWordWrap(True)
        title_col.addWidget(self._hero_sub)
        hero_row.addLayout(title_col, 1)

        hero_right = QHBoxLayout()
        hero_right.setSpacing(10)
        self._total_note = label("", "HeroBadge")
        self._total_note.setToolTip("统计范围：当前支部在册学生（已归档学生不计入）")
        hero_right.addWidget(self._total_note, 0, Qt.AlignmentFlag.AlignVCenter)
        hero_row.addLayout(hero_right)
        root.addWidget(hero)

        # 2. 顶部多级党组织树形下拉框与管理入口
        branch_panel = make_glass_card()
        branch_panel.setObjectName("PartyBranchNavPanel")
        branch_box = QVBoxLayout(branch_panel)
        branch_box.setContentsMargins(20, 14, 20, 14)
        branch_box.setSpacing(0)

        branch_header = QHBoxLayout()
        branch_header.setSpacing(10)
        branch_header.addWidget(label("党组织", "H3"))
        self._branch_count_label = QLabel("共 0 个支部")
        self._branch_count_label.setObjectName("PartyBranchCount")
        self._branch_count_label.setTextFormat(Qt.TextFormat.PlainText)
        self._branch_count_label.setStyleSheet(
            f"color: {COLOR_WB_NEUTRAL_MUTED};"
            f"font-size: {FONT_SM}px;"
            "font-weight: 600;"
            "background: transparent;"
        )
        branch_header.addWidget(self._branch_count_label)
        branch_header.addStretch(1)
        branch_box.addLayout(branch_header)
        branch_box.addSpacing(8)

        branch_controls_row = QHBoxLayout()
        branch_controls_row.setContentsMargins(0, 0, 0, 0)
        branch_controls_row.setSpacing(12)

        self._branch_combo = PartyOrgComboBox(branch_panel)
        self._branch_combo.branch_selected.connect(self.switch_branch)
        branch_controls_row.addWidget(self._branch_combo, 1)

        self._import_branches_button = QPushButton("批量导入党支部")
        self._import_branches_button.setObjectName("PartyImportBranchBtn")
        self._import_branches_button.setFixedHeight(PARTY_ORG_COMBO_HEIGHT)
        self._import_branches_button.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        self._import_branches_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._import_branches_button.setToolTip("粘贴组织架构文本批量新增党支部或迁入旧版记录")
        self._import_branches_button.clicked.connect(self.open_import_dialog)
        branch_controls_row.addWidget(self._import_branches_button)
        branch_controls_row.addStretch(1)
        branch_box.addLayout(branch_controls_row)
        branch_box.addSpacing(6)

        self._branch_org_label = QLabel("")
        self._branch_org_label.setObjectName("PartyBranchOrgPath")
        self._branch_org_label.setTextFormat(Qt.TextFormat.PlainText)
        self._branch_org_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self._branch_org_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
        )
        self._branch_org_label.setMinimumWidth(140)
        branch_box.addWidget(self._branch_org_label)

        # 已有支部但尚有未迁入旧记录时的快捷提醒条
        self._legacy_banner = QFrame()
        self._legacy_banner.setObjectName("PartyLegacyBanner")
        legacy_row = QHBoxLayout(self._legacy_banner)
        legacy_row.setContentsMargins(12, 8, 12, 8)
        legacy_row.setSpacing(10)
        self._legacy_banner_label = QLabel("")
        self._legacy_banner_label.setObjectName("PartyLegacyText")
        self._legacy_banner_label.setTextFormat(Qt.TextFormat.PlainText)
        self._legacy_banner_label.setWordWrap(True)
        legacy_row.addWidget(self._legacy_banner_label, 1)

        self._legacy_migrate_button = QPushButton("导入并迁入旧记录")
        self._legacy_migrate_button.setObjectName("PartyLegacyActionBtn")
        self._legacy_migrate_button.setMinimumHeight(28)
        self._legacy_migrate_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._legacy_migrate_button.clicked.connect(self.open_import_dialog)
        legacy_row.addWidget(self._legacy_migrate_button)
        self._legacy_banner.setVisible(False)
        branch_box.addSpacing(8)
        branch_box.addWidget(self._legacy_banner)
        root.addWidget(branch_panel)

        # 3. 五阶段 QPainter 交互时间轴（热区 >= 44×56px）
        timeline_panel = make_glass_card()
        timeline_panel.setObjectName("PartyNavPanel")
        timeline_box = QVBoxLayout(timeline_panel)
        timeline_box.setContentsMargins(20, 14, 20, 14)
        timeline_box.setSpacing(10)

        timeline_header = QHBoxLayout()
        timeline_header.setSpacing(8)
        timeline_header.addWidget(label("五阶段发展时间轴", "H3"))
        timeline_hint = QLabel("点击任意阶段节点查看对应名册并定位批量设立区")
        timeline_hint.setObjectName("PartyNavHint")
        timeline_hint.setTextFormat(Qt.TextFormat.PlainText)
        timeline_hint.setWordWrap(True)
        timeline_hint.setStyleSheet(
            f"color: {COLOR_WB_NEUTRAL_MUTED};"
            f"font-size: {FONT_SM}px;"
            "background: transparent;"
        )
        timeline_header.addWidget(timeline_hint, 1)
        timeline_box.addLayout(timeline_header)

        self._timeline = PartyStageTimeline(timeline_panel, allow_toggle_off=False)
        self._timeline.stage_selected.connect(self._on_timeline_stage_selected)
        timeline_box.addWidget(self._timeline)
        root.addWidget(timeline_panel)

        # 4. 名册页 + 实时本地搜索 + 批量维护
        roster_panel = make_glass_card()
        roster_panel.setObjectName("PartyRosterPanel")
        roster_box = QVBoxLayout(roster_panel)
        roster_box.setContentsMargins(20, 16, 20, 18)
        roster_box.setSpacing(12)

        roster_header = QHBoxLayout()
        roster_header.setSpacing(8)
        self._roster_title = label("阶段名册", "H3")
        roster_header.addWidget(self._roster_title)

        self._search_edit = QLineEdit()
        self._search_edit.setObjectName("PartySearchEdit")
        self._search_edit.setAccessibleName("名册本地搜索")
        self._search_edit.setPlaceholderText("搜索学号、姓名、班级或备注...")
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.setMinimumHeight(32)
        self._search_edit.setMaximumWidth(320)
        self._search_edit.textChanged.connect(self._on_search_changed)
        roster_header.addWidget(self._search_edit, 1)

        self._clear_search_button = QPushButton("清空搜索")
        self._clear_search_button.setObjectName("Ghost")
        self._clear_search_button.setMinimumHeight(30)
        self._clear_search_button.setEnabled(False)
        self._clear_search_button.clicked.connect(self.clear_search)
        roster_header.addWidget(self._clear_search_button)

        roster_header.addStretch(1)
        self._roster_count = QLabel("0 人")
        self._roster_count.setObjectName("PartyRosterCount")
        self._roster_count.setTextFormat(Qt.TextFormat.PlainText)
        self._roster_count.setStyleSheet(
            f"color: {COLOR_WB_NEUTRAL_MUTED};"
            f"font-size: {FONT_SM}px;"
            "font-weight: 600;"
            "background: transparent;"
        )
        roster_header.addWidget(self._roster_count)
        roster_box.addLayout(roster_header)

        self._stack = QStackedWidget()
        self._stack.setObjectName("PartyRosterStack")
        self._pages: list[_RosterPage] = []
        for index, key in enumerate(self._keys):
            hint = PARTY_STAGE_EMPTY_HINT.format(stage=key)
            page = _RosterPage(key, hint, object_suffix=f"_{index}")
            page.table.itemSelectionChanged.connect(self._on_selection_changed)
            page.table.cellDoubleClicked.connect(self._on_row_double_clicked)
            page.selection_changed.connect(self._on_selection_changed)
            page.add_member_requested.connect(
                lambda target_stage: self.open_add_members_dialog(default_stage=target_stage)
            )
            self._pages.append(page)
            self._stack.addWidget(page)
        roster_box.addWidget(self._stack)

        # 批量栏（单行也走同一入口，作用域限于当前支部）
        batch = QFrame()
        batch.setObjectName("PartyBatchPanel")
        batch.setStyleSheet(
            f"QFrame#PartyBatchPanel {{"
            f"background: {COLOR_WB_NEUTRAL_SURFACE_ALT};"
            f"border: 1px solid {COLOR_WB_NEUTRAL_BORDER};"
            f"border-radius: {RADIUS_CARD}px;"
            "}"
        )
        batch_box = QVBoxLayout(batch)
        batch_box.setContentsMargins(14, 12, 14, 12)
        batch_box.setSpacing(10)

        selection_row = QHBoxLayout()
        selection_row.setSpacing(8)
        self._selection_note = QLabel("已选 0 人")
        self._selection_note.setObjectName("PartySelectionNote")
        self._selection_note.setTextFormat(Qt.TextFormat.PlainText)
        self._selection_note.setStyleSheet(
            f"color: {COLOR_WB_PRIMARY_DARK};"
            f"font-size: {FONT_SM}px;"
            "font-weight: 700;"
            "background: transparent;"
        )
        selection_row.addWidget(self._selection_note)

        self._select_hint = QLabel("勾选行首方框即可多选，也可按 Ctrl 或 Shift 点击整行（仅限当前支部）")
        self._select_hint.setObjectName("PartySelectionHint")
        self._select_hint.setTextFormat(Qt.TextFormat.PlainText)
        self._select_hint.setWordWrap(True)
        self._select_hint.setStyleSheet(
            f"color: {COLOR_WB_NEUTRAL_MUTED};"
            f"font-size: {FONT_SM}px;"
            "background: transparent;"
        )
        selection_row.addWidget(self._select_hint, 1)

        self._select_all_button = QPushButton("全选本页")
        self._select_all_button.setObjectName("Ghost")
        self._select_all_button.setMinimumHeight(30)
        self._select_all_button.clicked.connect(self._select_all_rows)
        selection_row.addWidget(self._select_all_button)

        self._clear_selection_button = QPushButton("清空选择")
        self._clear_selection_button.setObjectName("Ghost")
        self._clear_selection_button.setMinimumHeight(30)
        self._clear_selection_button.clicked.connect(self._clear_rows)
        selection_row.addWidget(self._clear_selection_button)
        batch_box.addLayout(selection_row)

        fields_row = QHBoxLayout()
        fields_row.setSpacing(8)
        fields_row.addWidget(self._captioned("批量设立为", "PartyStageCaption"))
        self._stage_select = QComboBox()
        self._stage_select.setObjectName("PartyStageSelect")
        self._stage_select.setMinimumHeight(32)
        self._stage_select.setMinimumWidth(136)
        for stage in PARTY_STAGES:
            self._stage_select.addItem(stage)
        fields_row.addWidget(self._stage_select)

        fields_row.addWidget(self._captioned("学年度", "PartyYearCaption"))
        self._year_select = QComboBox()
        self._year_select.setObjectName("PartyYearSelect")
        self._year_select.setMinimumHeight(32)
        self._year_select.setMinimumWidth(118)
        self._reset_year_options()
        fields_row.addWidget(self._year_select)

        fields_row.addWidget(self._captioned("确立日期", "PartySinceCaption"))
        self._since_edit = ThemedDateEdit()
        self._since_edit.setObjectName("PartySinceEdit")
        self._since_edit.setMinimumHeight(32)
        self._since_edit.setMinimumWidth(150)
        self._since_edit.setCalendarPopup(True)
        self._since_edit.setDisplayFormat("yyyy-MM-dd")
        self._since_edit.setMinimumDate(_DATE_EMPTY)
        self._since_edit.setMaximumDate(QDate.currentDate())
        self._since_edit.setSpecialValueText("未填写")
        self._since_edit.setDate(_DATE_EMPTY)
        self._since_edit.setToolTip("点击右侧日历选择正式确立日期；团员可留空")
        style_calendar_popup(self._since_edit)
        fields_row.addWidget(self._since_edit)

        self._note_edit = QLineEdit()
        self._note_edit.setObjectName("PartyNoteEdit")
        self._note_edit.setMinimumHeight(32)
        self._note_edit.setMaxLength(200)
        self._note_edit.setPlaceholderText("备注（选填）")
        fields_row.addWidget(self._note_edit, 1)
        batch_box.addLayout(fields_row)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self._save_button = QPushButton("批量保存")
        self._save_button.setObjectName("Primary")
        self._save_button.setMinimumHeight(34)
        self._save_button.setEnabled(False)
        self._save_button.clicked.connect(self._batch_save)
        action_row.addWidget(self._save_button)

        self._clear_button = QPushButton("批量清除")
        self._clear_button.setObjectName("Ghost")
        self._clear_button.setMinimumHeight(34)
        self._clear_button.setEnabled(False)
        self._clear_button.clicked.connect(self._batch_clear)
        action_row.addWidget(self._clear_button)
        action_row.addStretch(1)

        self._add_members_button = QPushButton("+ 新增成员")
        self._add_members_button.setObjectName("PartyAddMembersBtn")
        self._add_members_button.setMinimumHeight(34)
        self._add_members_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_members_button.setEnabled(False)
        self._add_members_button.setToolTip("浏览全量在册学生，支持单选或多选批量加入当前党支部")
        self._add_members_button.clicked.connect(lambda: self.open_add_members_dialog())
        action_row.addWidget(self._add_members_button)
        batch_box.addLayout(action_row)

        self._status = QLabel("")
        self._status.setObjectName("PartyStatus")
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setWordWrap(True)
        self._status.setStyleSheet(
            f"color: {COLOR_WB_PRIMARY_DARK};"
            f"font-size: {FONT_SM}px;"
            "font-weight: 600;"
            "background: transparent;"
        )
        batch_box.addWidget(self._status)
        self._batch_panel = batch
        roster_box.addWidget(batch)
        root.addWidget(roster_panel)

        workspace_outer = QVBoxLayout(self._workspace_page)
        workspace_outer.setContentsMargins(0, 0, 0, 0)
        workspace_outer.setSpacing(0)
        self._workspace_scroll = profile_scroll(surface)
        workspace_outer.addWidget(self._workspace_scroll)
        self._outer_stack.addWidget(self._workspace_page)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._outer_stack)

        self._switch_to(0)
        self.reload()

    # ---------------------------------------------------------------- 构造辅助
    @staticmethod
    def _captioned(text: str, object_name: str) -> QLabel:
        caption = QLabel(text)
        caption.setObjectName(object_name)
        caption.setTextFormat(Qt.TextFormat.PlainText)
        caption.setStyleSheet(
            f"color: {COLOR_WB_NEUTRAL_MUTED};"
            f"font-size: {FONT_SM}px;"
            "font-weight: 600;"
            "background: transparent;"
        )
        return caption

    def _reset_year_options(self) -> None:
        blocker = QSignalBlocker(self._year_select)
        try:
            self._year_select.clear()
            self._year_select.addItem("未填写", "")
            for year in party_year_options():
                self._year_select.addItem(year, year)
        finally:
            blocker.unblock()

    # ---------------------------------------------------------------- 对外属性与接口
    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        if self._username:
            self.reload()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._sync_branch_org_label()

    @property
    def is_empty_workspace(self) -> bool:
        """当前是否处于页 0（无支部空态）。"""
        return self._outer_stack.currentIndex() == 0

    @property
    def empty_card(self) -> PartyEmptyHeroCard:
        return self._empty_card

    @property
    def timeline(self) -> PartyStageTimeline:
        return self._timeline

    @property
    def branches(self) -> tuple[PartyBranch, ...]:
        return self._branches

    @property
    def current_branch_id(self) -> str:
        return self._current_branch_id

    @property
    def current_branch(self) -> PartyBranch | None:
        for branch in self._branches:
            if branch.branch_id == self._current_branch_id:
                return branch
        return None

    @property
    def branch_selector(self) -> PartyOrgComboBox:
        return self._branch_combo

    @property
    def org_tree(self) -> tuple[PartyOrgNode, ...]:
        return self._org_tree

    @property
    def stage_pages(self) -> tuple[_RosterPage, ...]:
        return tuple(self._pages)

    @property
    def members(self) -> tuple[_StudentRow, ...]:
        """当前支部当前阶段页展示的学生。"""
        return self._current_page().rows

    @property
    def active_stage(self) -> str:
        """当前页的阶段（五阶段之一）。"""
        return self._current_page().stage

    @property
    def add_members_button(self) -> QPushButton:
        return self._add_members_button

    @property
    def legacy_records(self) -> tuple[LegacyPartyRecord, ...]:
        return self._legacy_records

    def table_for_stage(self, stage: str | None = None) -> QTableWidget:
        if stage is None:
            return self._current_page().table
        for page in self._pages:
            if page.stage == stage:
                return page.table
        raise KeyError(stage)

    def set_user(self, username: str) -> None:
        self._username = username or ""
        self._current_branch_id = ""
        self._branch_combo.reset_state()
        self._clear_all_selections()
        self.clear_search()
        self._switch_to(0)
        self._status.setText("")
        self.reload()

    def clear_search(self) -> None:
        if self._search_edit.text():
            self._search_edit.clear()

    def switch_branch(self, branch_id: str) -> None:
        """切换到指定党支部：清跨支部选中与勾选，并重载当前支部统计与名册。"""
        clean = str(branch_id or "").strip()
        if not clean or all(b.branch_id != clean for b in self._branches):
            raise PartyBranchNotFoundError(branch_id)
        if clean == self._current_branch_id:
            return
        self._current_branch_id = clean
        # 切支部强制清理跨支部选中、勾选与临时表单输入，杜绝跨支部误提交
        self._clear_all_selections()
        self._reset_batch_inputs()
        self._status.setText("")
        self._branch_combo.set_current_branch(clean)
        self._sync_branch_org_label()
        self._refresh_counts()
        self._refresh_roster()

    def switch_stage(self, stage: str) -> None:
        clean = str(stage or "").strip()
        if clean not in self._keys:
            raise KeyError(stage)
        self._switch_to(self._keys.index(clean))

    # ---------------------------------------------------------------- 批量导入弹窗接入
    def _on_empty_card_clicked(self) -> None:
        self.open_import_dialog()

    def create_import_dialog(self, *, initial_text: str = "") -> PartyBranchImportDialog:
        """构造批量导入党支部弹窗（接入 ``create_branches_and_migrate``）。"""
        existing_pairs = [
            (
                b.branch_id,
                f"{b.name}（{b.org_path}）" if b.org_path else b.name,
            )
            for b in self._branches
        ]
        result_holder: list[PartyBranchMigrationResult] = []

        def _handle_submit(confirmed_drafts, migrate_to_branch_id: str) -> None:
            result = create_branches_and_migrate(
                self._store,
                self._username,
                confirmed_drafts,
                migrate_to_branch_id=migrate_to_branch_id,
            )
            result_holder.append(result)

        dialog = PartyBranchImportDialog(
            self,
            has_legacy_data=self._has_legacy_data,
            legacy_count=self._legacy_count,
            legacy_records=self._legacy_records,
            existing_branches=existing_pairs,
            on_submit=_handle_submit,
            initial_text=initial_text,
        )
        dialog._last_migration_result_holder = result_holder  # noqa: SLF001 - 供提交后读取摘要
        return dialog

    # ---------------------------------------------------------------- 新增成员弹窗接入
    def _collect_add_member_candidates(
        self,
        branch_id: str,
    ) -> tuple[PartyBranch, list[_AddMemberCandidate]]:
        workspace = load_party_workspace(self._store, self._username)
        target_branch = next((b for b in workspace.branches if b.branch_id == branch_id), None)
        if target_branch is None:
            raise PartyBranchNotFoundError(branch_id)

        name_counts: dict[str, int] = {}
        for b in workspace.branches:
            name_counts[b.name] = name_counts.get(b.name, 0) + 1

        current_stage_by_sid: dict[str, str] = {}
        other_by_sid: dict[str, list[tuple[str, str]]] = {}
        for b in workspace.branches:
            roster_members = load_party_roster(self._store, self._username, branch_id=b.branch_id)
            if b.branch_id == branch_id:
                for member in roster_members:
                    current_stage_by_sid[member.student_id] = member.stage
            else:
                b_label = (
                    f"{b.name}（{b.org_path}）"
                    if (name_counts.get(b.name, 0) > 1 and b.org_path)
                    else b.name
                )
                for member in roster_members:
                    other_by_sid.setdefault(member.student_id, []).append((b_label, member.stage))

        records = StudentStore(store=self._store, username=self._username).rows(
            include_archived=False
        )
        candidates: list[_AddMemberCandidate] = []
        for record in records:
            raw_key = str(record.get("student_id") or "").strip()
            bare_sid = _bare_student_id(raw_key)
            has_valid_sid = raw_key.startswith("sid:") and bool(bare_sid)
            sid = bare_sid if has_valid_sid else ""
            name = str(record.get("name") or "").strip()
            class_name = str(record.get("class_name") or "").strip()
            candidates.append(
                _AddMemberCandidate(
                    sid=sid if has_valid_sid else raw_key,
                    name=name,
                    class_name=class_name,
                    current_stage=current_stage_by_sid.get(sid, "") if has_valid_sid else "",
                    other_memberships=tuple(other_by_sid.get(sid, ())) if has_valid_sid else (),
                    missing_sid=not has_valid_sid,
                )
            )
        candidates.sort(key=lambda c: (c.group, c.sid, c.name))
        return target_branch, candidates

    def create_add_members_dialog(
        self,
        *,
        default_stage: str | None = None,
    ) -> PartyAddMembersDialog:
        """构造「新增支部成员」弹窗（浏览全量在册学生并批量加入当前支部）。"""
        branch_id = self._current_branch_id
        branch, candidates = self._collect_add_member_candidates(branch_id)
        chosen_stage = (
            default_stage
            if (default_stage and default_stage in PARTY_STAGES)
            else self.active_stage
        )

        def _reload_latest() -> list[_AddMemberCandidate]:
            _, fresh = self._collect_add_member_candidates(branch_id)
            return fresh

        def _handle_submit(
            sids: list[str],
            stage: str,
            year: str,
            since: str,
            note: str,
        ) -> None:
            set_party_stage_bulk(
                self._store,
                self._username,
                sids,
                stage,
                note=note,
                year=year,
                since=since,
                branch_id=branch_id,
                reject_existing=True,
                require_active=True,
            )

        return PartyAddMembersDialog(
            self,
            branch=branch,
            candidates=candidates,
            default_stage=chosen_stage,
            on_submit=_handle_submit,
            reload_candidates=_reload_latest,
        )

    def open_add_members_dialog(
        self,
        *,
        default_stage: str | None = None,
    ) -> list[str]:
        if not self._username or not self._current_branch_id:
            self._warn(self, "新增支部成员", "请先登录并选择一个党支部。")
            return []
        try:
            dialog = self.create_add_members_dialog(default_stage=default_stage)
        except Exception as exc:  # noqa: BLE001
            logger.warning("打开新增支部成员弹窗失败", exc_info=True)
            self._warn(self, "新增支部成员", str(exc).strip() or "读取在册学生数据失败，请稍后重试。")
            return []

        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return []
            added_sids = dialog.added_sids
            target_stage = dialog.target_stage
        finally:
            dialog.deleteLater()

        if added_sids:
            branch = self.current_branch
            branch_label = f"「{branch.name}」" if branch is not None else "当前支部"
            self.reload()
            if target_stage in self._keys:
                self.switch_stage(target_stage)
            self._reselect(added_sids)
            self._set_status(
                f"已将 {len(added_sids)} 名学生加入{branch_label}（{target_stage}）。"
            )
            self.roster_changed.emit()
        return added_sids

    def open_import_dialog(self) -> PartyBranchMigrationResult | None:
        if not self._username:
            self._warn(self, "批量导入党支部", "请先登录账户后再导入党支部。")
            return None

        dialog = self.create_import_dialog()
        try:
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
            if not accepted:
                return None
            holder = getattr(dialog, "_last_migration_result_holder", [])
            result: PartyBranchMigrationResult | None = holder[-1] if holder else None
            if result is not None:
                self._apply_migration_success(result)
            else:
                self.reload()
            return result
        finally:
            dialog.deleteLater()

    def _apply_migration_success(self, result: PartyBranchMigrationResult) -> None:
        """仅在 ``create_branches_and_migrate`` 成功后刷新导航与名册。"""
        preferred = (
            result.migrated_branch_id
            or (result.created_branch_ids[0] if result.created_branch_ids else "")
            or (result.branch_ids[0] if result.branch_ids else "")
        )
        if preferred:
            self._current_branch_id = preferred
        self._clear_all_selections()
        self.reload()

        parts: list[str] = []
        if result.created_branch_ids:
            parts.append(f"已新建 {len(result.created_branch_ids)} 个党支部")
        elif result.branch_ids:
            parts.append("所选党支部已存在并保持同步")
        if result.migrated_count > 0:
            parts.append(f"已迁入 {result.migrated_count} 条历史党建记录")
        if result.notice:
            parts.append(result.notice)
        if parts:
            self._set_status("；".join(parts))
        if result.migrated_count > 0:
            self.roster_changed.emit()

    # ---------------------------------------------------------------- 读与渲染
    def reload(self) -> None:
        self._load_error = ""
        if not self._username:
            self._branches = ()
            self._current_branch_id = ""
            self._has_legacy_data = False
            self._legacy_count = 0
            self._legacy_missing_sid_count = 0
            self._legacy_records = ()
            self._sync_branch_navigation()
            self._show_empty_workspace("请先登录账户", "登录后即可导入党组织架构并按支部管理名册。")
            return

        try:
            workspace = load_party_workspace(self._store, self._username)
        except Exception as exc:  # noqa: BLE001 - 损坏密文或读取异常须给出明确提示
            logger.warning("读取党建工作区失败", exc_info=True)
            self._load_error = str(exc).strip() or "读取党支部数据失败，请稍后重试。"
            self._branches = ()
            self._current_branch_id = ""
            self._has_legacy_data = False
            self._legacy_count = 0
            self._legacy_missing_sid_count = 0
            self._legacy_records = ()
            self._sync_branch_navigation()
            self._show_empty_workspace(
                "读取党支部数据失败",
                "已停止写入以免覆盖原有数据，请核查本地加密数据。",
                error_text=self._load_error,
            )
            return

        self._apply_workspace(workspace)

    def _apply_workspace(self, workspace: PartyWorkspace) -> None:
        self._branches = tuple(workspace.branches)
        self._legacy_records = tuple(workspace.legacy_records)
        self._legacy_count = len(self._legacy_records)
        self._legacy_missing_sid_count = sum(1 for r in self._legacy_records if r.missing_sid)
        self._has_legacy_data = bool(self._legacy_records)
        migratable_count = max(0, self._legacy_count - self._legacy_missing_sid_count)

        if not self._branches:
            self._current_branch_id = ""
            self._clear_all_selections()
            self._sync_branch_navigation()
            self._sync_legacy_banner()
            if migratable_count > 0:
                if self._legacy_missing_sid_count > 0:
                    subtitle = (
                        f"检测到 {migratable_count} 条可迁入旧版党建记录"
                        f"（另有 {self._legacy_missing_sid_count} 条缺少学号）\n"
                        "点击导入党支部，建好组织后即可查看明细并迁入"
                    )
                else:
                    subtitle = (
                        f"检测到 {migratable_count} 条旧版党建记录可一并迁入\n"
                        "导入组织架构后即可查看明细并按党支部接续管理"
                    )
                self._show_empty_workspace(
                    "暂无党支部",
                    subtitle,
                    action_text="导入党支部并迁入",
                )
            else:
                self._show_empty_workspace(
                    "暂无党支部",
                    "导入学校或学院组织架构，自动识别各级党支部\n分支部管理发展名册与五阶段进度",
                    action_text="批量导入党支部",
                )
            return

        valid_ids = {branch.branch_id for branch in self._branches}
        if self._current_branch_id not in valid_ids:
            self._current_branch_id = self._branches[0].branch_id
            self._clear_all_selections()
            self._reset_batch_inputs()

        self._outer_stack.setCurrentIndex(1)
        self._empty_status_label.setVisible(False)
        self._sync_branch_navigation()
        self._sync_legacy_banner()
        self._refresh_counts()
        self._refresh_roster()

    def _show_empty_workspace(
        self,
        title: str,
        subtitle: str,
        *,
        action_text: str = "批量导入党支部",
        error_text: str = "",
    ) -> None:
        self._empty_card.set_texts(
            title=title,
            subtitle=subtitle,
            action_text=action_text,
        )
        if error_text:
            self._empty_status_label.setText(error_text)
            self._empty_status_label.setVisible(True)
        else:
            self._empty_status_label.clear()
            self._empty_status_label.setVisible(False)
        self._outer_stack.setCurrentIndex(0)

    def _sync_branch_navigation(self) -> None:
        self._org_tree = build_party_org_tree(self._branches)
        self._branch_combo.set_org_tree(
            self._org_tree,
            current_branch_id=self._current_branch_id,
        )
        self._branch_count_label.setText(f"共 {len(self._branches)} 个支部")
        self._sync_branch_org_label()

    def _sync_branch_org_label(self) -> None:
        branch = self.current_branch
        if branch is None:
            self._branch_org_label.setText("")
            self._branch_org_label.setToolTip("")
            return
        full_text = f"{branch.org_path} / {branch.name}" if branch.org_path else branch.name
        panel = self._branch_org_label.parentWidget()
        fallback_w = max(320, panel.width() - 40) if panel is not None and panel.width() > 80 else 480
        raw_w = self._branch_org_label.width() if self._branch_org_label.width() > 140 else fallback_w
        avail_w = max(180, raw_w)
        elided = QFontMetrics(self._branch_org_label.font()).elidedText(
            full_text,
            Qt.TextElideMode.ElideMiddle,
            avail_w,
        )
        self._branch_org_label.setText(elided)
        self._branch_org_label.setToolTip(full_text)

    def _sync_legacy_banner(self) -> None:
        migratable_count = max(0, self._legacy_count - self._legacy_missing_sid_count)
        if not self._has_legacy_data or not self._legacy_records or migratable_count <= 0:
            self._legacy_banner_label.clear()
            self._legacy_banner.setVisible(False)
            return
        if self._legacy_missing_sid_count > 0:
            text = (
                f"检测到 {migratable_count} 条可迁入旧版党建记录"
                f"（另有 {self._legacy_missing_sid_count} 条缺少学号，补齐学号后可续迁）。"
            )
        else:
            text = (
                f"检测到 {migratable_count} 条旧版党建记录未迁入任何党支部，"
                "点击右侧按钮可查看明细并选择目标支部一键迁入。"
            )
        self._legacy_banner_label.setText(text)
        self._legacy_banner.setVisible(True)

    def _current_page(self) -> _RosterPage:
        index = max(0, self._stack.currentIndex())
        return self._pages[index]

    def _refresh_counts(self) -> None:
        counts: dict[str, int] = dict.fromkeys((*PARTY_STAGES, PARTY_UNMARKED), 0)
        if self._username and self._current_branch_id:
            try:
                counts = party_counts(
                    self._store,
                    self._username,
                    branch_id=self._current_branch_id,
                )
            except Exception:  # noqa: BLE001
                logger.warning("读取党支部阶段统计失败", exc_info=True)
                self._total_note.setText("统计读取失败")
                self._set_status("读取当前支部统计失败，请稍后重试。")
                return
        self._counts = counts
        marked = sum(int(counts.get(stage, 0)) for stage in PARTY_STAGES)
        unmarked = int(counts.get(PARTY_UNMARKED, 0))
        total_active = marked + unmarked

        self._timeline.set_counts({stage: counts.get(stage, 0) for stage in PARTY_STAGES})
        updated_branches = tuple(
            replace(branch, stage_counts=dict(counts))
            if branch.branch_id == self._current_branch_id
            else branch
            for branch in self._branches
        )
        if updated_branches != self._branches:
            self._branches = updated_branches
            self._org_tree = build_party_org_tree(self._branches)
            self._branch_combo.set_org_tree(
                self._org_tree,
                current_branch_id=self._current_branch_id,
            )
        branch = self.current_branch
        branch_prefix = f"{branch.name} · " if branch is not None else ""
        if self._username:
            self._total_note.setText(
                f"{branch_prefix}在册 {total_active} 人 · 已标记 {marked} 人 · 未标记 {unmarked} 人"
            )
        else:
            self._total_note.setText("未登录")

    def _refresh_roster(self) -> None:
        rows: list[_StudentRow] = []
        if self._username and self._current_branch_id:
            try:
                branch_members = load_party_roster(
                    self._store,
                    self._username,
                    branch_id=self._current_branch_id,
                )
            except Exception:  # noqa: BLE001
                logger.warning("读取党支部名册失败", exc_info=True)
                self._set_status("读取名册数据失败，请稍后重试。")
                branch_members = []

            for member in branch_members:
                rows.append(
                    _StudentRow(
                        sid=member.student_id,
                        name=member.name,
                        class_name=member.class_name,
                        stage=member.stage,
                        year=member.year,
                        since=member.since,
                        note=member.note,
                        updated_at=member.updated_at,
                    )
                )
        self._rows = rows
        self._apply_search_filter()

    def _apply_search_filter(self) -> None:
        raw_query = self._search_edit.text().strip()
        folded_query = raw_query.casefold()
        self._clear_search_button.setEnabled(bool(raw_query))

        filtered = (
            [row for row in self._rows if row.matches_query(folded_query)]
            if folded_query
            else list(self._rows)
        )
        current = self._current_page()
        kept = set(current.selected_sids())

        for page in self._pages:
            subset = [row for row in filtered if row.stage == page.stage]
            page.populate(
                subset,
                selected=kept if page is current else None,
                search_query=raw_query,
            )
        self._update_page_state()

    # ---------------------------------------------------------------- 页状态与搜索
    def _on_search_changed(self, _text: str) -> None:
        self._apply_search_filter()

    def _on_timeline_stage_selected(self, stage: str) -> None:
        if stage in self._keys:
            self._switch_to(self._keys.index(stage))
            # 点击时间轴直跳阶段后，若当前没有单行锁定回填，则同步预选批量设立阶段并聚焦可见区
            if len(self._current_page().selected_sids()) != 1:
                idx = self._stage_select.findText(stage)
                if idx >= 0:
                    self._stage_select.setCurrentIndex(idx)
            self._scroll_to_roster_and_batch()

    def _scroll_to_roster_and_batch(self) -> None:
        scroll = getattr(self, "_workspace_scroll", None)
        if scroll is not None and hasattr(self, "_batch_panel"):
            scroll.ensureWidgetVisible(self._batch_panel, 16, 16)

    def _switch_to(self, index: int) -> None:
        if not 0 <= index < len(self._pages):
            return
        if index != self._stack.currentIndex():
            self._stack.setCurrentIndex(index)
        target_key = self._keys[index]
        blocker_tl = QSignalBlocker(self._timeline)
        try:
            self._timeline.set_selected_stage(target_key)
        finally:
            blocker_tl.unblock()
        if len(self._current_page().selected_sids()) != 1:
            idx = self._stage_select.findText(target_key)
            if idx >= 0:
                self._stage_select.setCurrentIndex(idx)
        self._status.setText("")
        self._update_page_state()

    def _update_page_state(self) -> None:
        page = self._current_page()
        shown_count = len(page.rows)
        total_in_scope = sum(1 for row in self._rows if row.stage == page.stage)
        title_text = f"{page.stage}名册"

        branch = self.current_branch
        if branch is not None:
            self._roster_title.setText(f"{branch.name} · {title_text}")
        else:
            self._roster_title.setText(title_text)

        if self._search_edit.text().strip():
            self._roster_count.setText(f"匹配 {shown_count} / {total_in_scope} 人")
        else:
            self._roster_count.setText(f"{shown_count} 人")

        self._update_selection_state()
        has_rows = shown_count > 0
        has_branch = bool(self._current_branch_id)
        self._save_button.setEnabled(has_rows and has_branch)
        self._clear_button.setEnabled(has_rows and has_branch)
        self._select_all_button.setEnabled(has_rows)
        self._clear_selection_button.setEnabled(has_rows)
        self._add_members_button.setEnabled(bool(self._username) and has_branch)
        for roster_page in self._pages:
            roster_page.empty_add_button.setEnabled(bool(self._username) and has_branch)

    def _update_selection_state(self) -> None:
        count = len(self._current_page().selected_sids())
        self._selection_note.setText(f"已选 {count} 人")

    # ---------------------------------------------------------------- 选择与回填
    def _clear_all_selections(self) -> None:
        for page in self._pages:
            page.clear_selection()
        self._update_selection_state()

    def _reset_batch_inputs(self) -> None:
        self._year_select.setCurrentIndex(max(0, self._year_select.findData("")))
        self._since_edit.setDate(_DATE_EMPTY)
        self._note_edit.clear()

    def _on_selection_changed(self) -> None:
        self._current_page().sync_selection_checks()
        self._update_selection_state()
        sids = self._current_page().selected_sids()
        if len(sids) == 1:
            member = self._current_page().find_row(sids[0])
            if member is not None:
                self._backfill_member(member)

    def _select_all_rows(self) -> None:
        self._current_page().select_all()
        self._on_selection_changed()

    def _clear_rows(self) -> None:
        self._current_page().clear_selection()
        self._update_selection_state()

    def _on_row_double_clicked(self, row: int, column: int) -> None:
        if column == SELECT_COLUMN:
            return
        page = self._current_page()
        sid = page.row_sid(row)
        if not sid:
            return
        member = page.find_row(sid)
        if member is None:
            return
        self._backfill_member(member)
        self._set_status(f"已把 {member.name or member.sid} 的现有信息回填到批量栏。")

    def _backfill_member(self, member: _StudentRow) -> None:
        if member.stage:
            index = self._stage_select.findText(member.stage)
            if index >= 0:
                self._stage_select.setCurrentIndex(index)
        if member.year:
            index = self._year_select.findData(member.year)
            if index < 0:
                self._year_select.insertItem(1, member.year, member.year)
                index = self._year_select.findData(member.year)
            self._year_select.setCurrentIndex(max(0, index))
        else:
            self._year_select.setCurrentIndex(max(0, self._year_select.findData("")))
        since = QDate.fromString(member.since, "yyyy-MM-dd") if member.since else QDate()
        self._since_edit.setDate(since if since.isValid() else _DATE_EMPTY)
        self._note_edit.setText(member.note)

    # ---------------------------------------------------------------- 校验与写回
    @staticmethod
    def _warn(parent: QWidget, title: str, message: str) -> None:
        QMessageBox.warning(parent, title, message)

    def _require_selection(self) -> list[str]:
        sids = self._current_page().selected_sids()
        if not sids:
            self._warn(self, "批量标记", "请先在当前页选中至少一名学生。")
        return sids

    def _since_value(self) -> str:
        if self._since_edit.date() == _DATE_EMPTY:
            return ""
        return self._since_edit.date().toString("yyyy-MM-dd")

    def _batch_target(self) -> tuple[str, str, str, str] | None:
        stage = self._stage_select.currentText()
        year = str(self._year_select.currentData() or "")
        since = self._since_value()
        note = self._note_edit.text().strip()
        if not year:
            self._warn(self, "批量标记", "请选择学年度。")
            return None
        if stage != "团员" and not since:
            self._warn(self, "批量标记", "请选择正式确立日期（仅团员可留空）。")
            return None
        if since:
            chosen = QDate.fromString(since, "yyyy-MM-dd")
            if not chosen.isValid() or chosen > QDate.currentDate():
                self._warn(self, "批量标记", "正式确立日期不能晚于今天。")
                return None
        return stage, year, since, note

    def _reselect(self, sids: Iterable[str]) -> None:
        page = self._current_page()
        page.select_sids(set(sids))
        self._update_selection_state()

    def _batch_save(self) -> None:
        if not self._username or not self._current_branch_id:
            return
        sids = self._require_selection()
        if not sids:
            return
        target = self._batch_target()
        if target is None:
            return
        stage, year, since, note = target
        page = self._current_page()
        before = {
            row.sid: (row.stage, row.year, row.since, row.note) for row in page.rows
        }
        changed = sum(1 for sid in sids if before.get(sid) != (stage, year, since, note))
        branch = self.current_branch
        branch_label = f"「{branch.name}」" if branch is not None else "当前支部"
        answer = QMessageBox.question(
            self,
            "批量标记",
            f"在{branch_label}中将 {len(sids)} 名学生设为{stage}（学年度 {year}，"
            f"确立日期 {since or '未填写'}）？",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            set_party_stage_bulk(
                self._store,
                self._username,
                sids,
                stage,
                note=note,
                year=year,
                since=since,
                branch_id=self._current_branch_id,
            )
        except ValueError as error:
            self._warn(self, "批量标记", str(error))
            return
        except Exception:  # noqa: BLE001
            logger.exception("批量保存党员发展阶段失败")
            self._warn(self, "批量标记", "保存失败，请稍后重试。")
            return
        self.reload()
        if stage in self._keys and stage != self.active_stage:
            self.switch_stage(stage)
        self._reselect(sids)
        self._set_status(
            f"已保存：{branch_label}内 {len(sids)} 名学生设为{stage}，其中 {changed} 人的信息有变化。"
        )
        self.roster_changed.emit()

    def _batch_clear(self) -> None:
        if not self._username or not self._current_branch_id:
            return
        sids = self._require_selection()
        if not sids:
            return
        branch = self.current_branch
        branch_label = f"「{branch.name}」" if branch is not None else "当前支部"
        answer = QMessageBox.question(
            self,
            "批量清除",
            f"确定清除{branch_label}中 {len(sids)} 名学生的发展阶段标记吗？\n"
            "仅清除当前支部记录，其他支部与学生主档成绩不受影响。",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            cleared = clear_party_stage_bulk(
                self._store,
                self._username,
                sids,
                branch_id=self._current_branch_id,
            )
        except Exception:  # noqa: BLE001
            logger.exception("批量清除党员发展阶段失败")
            self._warn(self, "批量清除", "清除失败，请稍后重试。")
            return
        self.reload()
        self._set_status(
            f"已清除{branch_label}内 {cleared} 名学生的阶段标记（所选 {len(sids)} 人）。"
        )
        self.roster_changed.emit()

    def _set_status(self, text: str) -> None:
        self._status.setText(text)
