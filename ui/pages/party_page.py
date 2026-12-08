"""党员发展页：无支部空态悬浮卡 + 多支部自适应工作区。

★ **外层两页互斥（``QStackedWidget``）**：
  * 页 0（无支部空状态）：隐藏支部导航、时间轴与名册，居中展示红底金字
    高光呼吸悬浮卡（:class:`ui.widgets.party_badge.PartyEmptyHeroCard`）。
  * 页 1（多支部工作区）：顶部自适应支部导航栏（``elidedText`` 超长省略 +
    完整 ``org_path`` 工具提示 + 切支部清跨支部选中与勾选） + 五阶段
    ``QPainter`` 交互时间轴（:class:`ui.widgets.party_timeline.PartyStageTimeline`）
    + 实时本地搜索（含清空） + 按班级分组的名册表与批量设立区。

★ **名单与数据真源**：
  * 支部定义、迁入状态与名册读写只走 :mod:`core.party`；
  * 在册学生基础信息只读 :class:`core.database.StudentStore`（含当前支部尚未
    标记的在册学生），写回只经 :func:`core.party.set_party_stage_bulk` /
    :func:`core.party.clear_party_stage_bulk` 并显式传入 ``branch_id``；
  * 严禁直接导入加密存储或网络模块。

★ **界面红线**：
  * 全程零 ``QGraphicsOpacityEffect`` / ``QGraphicsDropShadowEffect``；
  * 动效只走 ``QPainter`` 与共享低频时钟；
  * 列下标统一由 ``COLUMN_TITLES`` 推导；
  * 零硬编码十六进制色值、零 Markdown 记号、零 emoji、零版本号字面量。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Iterable

from PySide6.QtCore import (
    QDate,
    QItemSelectionModel,
    QPoint,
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
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QLayoutItem,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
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
    PartyBranch,
    PartyBranchMigrationResult,
    PartyBranchNotFoundError,
    PartyWorkspace,
    clear_party_stage_bulk,
    create_branches_and_migrate,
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
    COLOR_PARTY_BADGE_BG,
    COLOR_PARTY_BADGE_TEXT,
    COLOR_PARTY_CARD_GOLD_BORDER,
    COLOR_PARTY_TIMELINE_BADGE_BG,
    COLOR_PARTY_TIMELINE_BADGE_BORDER,
    COLOR_PARTY_TIMELINE_BADGE_TEXT,
    COLOR_PRIMARY,
    COLOR_PRIMARY_BORDER,
    COLOR_PRIMARY_HOVER,
    COLOR_PRIMARY_LIGHT,
    COLOR_SURFACE,
    COLOR_SURFACE_ALT,
    COLOR_WB_ACCENT_BG,
    COLOR_WB_ACCENT_BORDER,
    COLOR_WB_ACCENT_DARK,
    COLOR_WB_NEUTRAL_BORDER,
    COLOR_WB_NEUTRAL_DARK,
    COLOR_WB_NEUTRAL_MUTED,
    COLOR_WB_NEUTRAL_SURFACE_ALT,
    COLOR_WB_PRIMARY_DARK,
    CONTROL_H_SM,
    FONT_BASE,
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
    "ALL_STAGE_KEY",
    "ALL_STAGE_LABEL",
    "COLUMN_TITLES",
    "PARTY_EMPTY_HINT",
    "PARTY_SEARCH_EMPTY_HINT",
    "PARTY_STAGE_EMPTY_HINT",
    "PartyPage",
    "SELECT_COLUMN",
    "STAGE_COLUMN",
]

#: 「全部名册」页的键（``""`` = 不按阶段筛选）。
ALL_STAGE_KEY = ""
ALL_STAGE_LABEL = "全部名册"

#: 没有在册学生时的空状态提示（全部名册页）。
PARTY_EMPTY_HINT = "还没有在册学生。先在成绩分析页导入成绩，或在学生主档中添加学生后再来标记。"

#: 某个阶段页为空时的提示（``{stage}`` 由页面填充）。
PARTY_STAGE_EMPTY_HINT = "「{stage}」阶段下还没有学生。切换到「全部名册」页选中学生并批量标记。"

#: 搜索过滤后无匹配学生的提示。
PARTY_SEARCH_EMPTY_HINT = "未找到匹配「{query}」的学生，清空搜索词后可查看全部名册。"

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

#: 各列宽度（备注列拉伸，其余固定，避免表头与单元格漂移）。
_COLUMN_WIDTHS: tuple[int, ...] = (48, 112, 96, 128, 148, 104, 108, 200, 136)

#: 日期控件用最小日期当「未填写」哨兵（与资料页 birth_date 同一做法）。
_DATE_EMPTY = QDate(1900, 1, 1)

#: 表格行高（>= 34，保证阶段列的光晕徽章不被裁切）。
_ROW_HEIGHT = 36
_HEADER_ROW_HEIGHT = 32

#: 支部导航按钮尺寸边界（保证 150% DPI 下稳固不抖动、不撑宽窗口）。
_BRANCH_BTN_HEIGHT = 36
_BRANCH_BTN_MIN_W = 128
_BRANCH_BTN_MAX_W = 248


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
        f"QPushButton#PartyAllRosterBtn {{"
        f"  background: {COLOR_SURFACE};"
        f"  color: {COLOR_INK_HEADING};"
        f"  border: 1px solid {COLOR_LINE_DARK};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"  padding: 5px 12px;"
        f"  font-size: {FONT_SM}px;"
        f"  font-weight: 700;"
        f"}}"
        f"QPushButton#PartyAllRosterBtn:hover {{"
        f"  background: {COLOR_PRIMARY_LIGHT};"
        f"  border-color: {COLOR_PRIMARY};"
        f"  color: {COLOR_WB_PRIMARY_DARK};"
        f"}}"
        f"QPushButton#PartyAllRosterBtn:checked {{"
        f"  background: {COLOR_PRIMARY};"
        f"  border-color: {COLOR_PRIMARY};"
        f"  color: {COLOR_SURFACE};"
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
        f"  padding: 5px 14px;"
        f"  font-size: {FONT_SM}px;"
        f"  font-weight: 700;"
        f"}}"
        f"QPushButton#PartyImportBranchBtn:hover {{"
        f"  background: {COLOR_PRIMARY_LIGHT};"
        f"  border-color: {COLOR_PRIMARY};"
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


class _FlowLayout(QLayout):
    """自适应折行流式布局：按可用宽度换行安置支部导航按钮，悬停零几何抖动。"""

    def __init__(self, parent: QWidget | None = None, *, spacing: int = 8) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._spacing = spacing

    def addItem(self, item: QLayoutItem) -> None:  # noqa: N802 - Qt API
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:  # noqa: N802 - Qt API
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> QLayoutItem | None:  # noqa: N802 - Qt API
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientation:  # noqa: N802 - Qt API
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt API
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt API
        return self._do_layout(QRect(0, 0, max(1, width), 0), apply_geometry=False)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802 - Qt API
        super().setGeometry(rect)
        self._do_layout(rect, apply_geometry=True)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802 - Qt API
        size = QSize(0, 0)
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        left, top, right, bottom = self.getContentsMargins()
        return size + QSize(left + right, top + bottom)

    def _do_layout(self, rect: QRect, *, apply_geometry: bool) -> int:
        left, top, right, bottom = self.getContentsMargins()
        effective = rect.adjusted(left, top, -right, -bottom)
        x = effective.x()
        y = effective.y()
        line_height = 0
        avail_w = max(_BRANCH_BTN_MIN_W, effective.width())

        for item in self._items:
            widget = item.widget()
            hint = item.sizeHint()
            item_w = min(avail_w, max(_BRANCH_BTN_MIN_W, hint.width()))
            item_h = hint.height()
            next_x = x + item_w + self._spacing
            if next_x - self._spacing > effective.right() + 1 and line_height > 0:
                x = effective.x()
                y = y + line_height + self._spacing
                next_x = x + item_w + self._spacing
                line_height = 0
            if apply_geometry:
                if widget is not None and hasattr(widget, "set_display_width"):
                    widget.set_display_width(item_w)
                item.setGeometry(QRect(QPoint(x, y), QSize(item_w, item_h)))
            x = next_x
            line_height = max(line_height, item_h)

        return (y + line_height - rect.y()) + bottom


class _BranchTabButton(QPushButton):
    """自适应支部导航按钮：超长文本 ``elidedText`` 省略 + 完整 ``org_path`` tooltip。

    ★ ``sizeHint()`` 只依赖支部名（不随 hover / checked 变化），悬停只重绘，
      绝不触发任何控件几何抖动。
    """

    def __init__(self, branch: PartyBranch, parent: QWidget | None = None) -> None:
        super().__init__(branch.name, parent)
        self._branch = branch
        self._marked_count = sum(
            int(branch.stage_counts.get(stage, 0)) for stage in PARTY_STAGES
        )
        self._hovered = False
        self._display_width = 0
        self._elided_text = branch.name

        self.setCheckable(True)
        self.setObjectName("PartyBranchTab")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(_BRANCH_BTN_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._sync_tip_and_metrics()

    @property
    def branch(self) -> PartyBranch:
        return self._branch

    @property
    def branch_id(self) -> str:
        return self._branch.branch_id

    @property
    def full_name(self) -> str:
        return self._branch.name

    @property
    def org_path(self) -> str:
        return self._branch.org_path

    @property
    def shown_text(self) -> str:
        return self._elided_text

    @property
    def marked_count(self) -> int:
        return self._marked_count

    def update_branch(self, branch: PartyBranch) -> None:
        self._branch = branch
        self._marked_count = sum(
            int(branch.stage_counts.get(stage, 0)) for stage in PARTY_STAGES
        )
        self.setText(branch.name)
        self._sync_tip_and_metrics()
        self.update()

    def _badge_width(self, metrics: QFontMetrics) -> int:
        return max(24, metrics.horizontalAdvance(str(self._marked_count)) + 14)

    def _text_font(self) -> QFont:
        font = QFont(self.font())
        font.setBold(True)
        return font

    def _sync_tip_and_metrics(self) -> None:
        if self._branch.org_path:
            tip = f"{self._branch.org_path}\n{self._branch.name}（已标记 {self._marked_count} 人）"
            acc = f"{self._branch.name}，上级路径 {self._branch.org_path}，已标记 {self._marked_count} 人"
        else:
            tip = f"{self._branch.name}（已标记 {self._marked_count} 人）"
            acc = f"{self._branch.name}，已标记 {self._marked_count} 人"
        self.setToolTip(tip)
        self.setAccessibleName(acc)
        self._recompute_elision()

    def _recompute_elision(self) -> None:
        metrics = QFontMetrics(self._text_font())
        width = self._display_width or self.width() or self.sizeHint().width()
        badge_w = self._badge_width(metrics)
        avail = max(36, width - badge_w - 28)
        self._elided_text = metrics.elidedText(
            self._branch.name,
            Qt.TextElideMode.ElideRight,
            avail,
        )

    def set_display_width(self, width: int) -> None:
        clean = max(_BRANCH_BTN_MIN_W, int(width))
        if clean != self._display_width:
            self._display_width = clean
            self._recompute_elision()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        metrics = QFontMetrics(self._text_font())
        badge_w = self._badge_width(metrics)
        ideal = metrics.horizontalAdvance(self._branch.name) + badge_w + 32
        clamped = max(_BRANCH_BTN_MIN_W, min(_BRANCH_BTN_MAX_W, ideal))
        return QSize(clamped, _BRANCH_BTN_HEIGHT)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(_BRANCH_BTN_MIN_W, _BRANCH_BTN_HEIGHT)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._recompute_elision()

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
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, rect.height() / 2.0, rect.height() / 2.0)

        checked = self.isChecked()
        if checked:
            gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            gradient.setColorAt(0.0, QColor(COLOR_PARTY_BADGE_BG))
            gradient.setColorAt(1.0, QColor(COLOR_PARTY_TIMELINE_BADGE_TEXT))
            painter.fillPath(path, gradient)
            painter.setPen(QPen(QColor(COLOR_PARTY_CARD_GOLD_BORDER), 1.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
        elif self._hovered:
            painter.fillPath(path, QColor(COLOR_PARTY_TIMELINE_BADGE_BG))
            painter.setPen(QPen(QColor(COLOR_PARTY_TIMELINE_BADGE_BORDER), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
        else:
            painter.fillPath(path, QColor(COLOR_SURFACE))
            painter.setPen(QPen(QColor(COLOR_WB_NEUTRAL_BORDER), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)

        font = self._text_font()
        painter.setFont(font)
        metrics = QFontMetrics(font)
        badge_w = float(self._badge_width(metrics))
        avail_w = max(24.0, rect.width() - badge_w - 28.0)
        shown = metrics.elidedText(
            self._branch.name,
            Qt.TextElideMode.ElideRight,
            int(avail_w),
        )
        self._elided_text = shown

        text_rect = QRectF(
            rect.left() + 12.0,
            rect.top(),
            avail_w,
            rect.height(),
        )
        painter.setPen(QColor(COLOR_PARTY_BADGE_TEXT if checked else COLOR_WB_NEUTRAL_DARK))
        painter.drawText(
            text_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            shown,
        )

        badge = QRectF(
            rect.right() - badge_w - 6.0,
            rect.center().y() - 10.5,
            badge_w,
            21.0,
        )
        if checked:
            badge_bg = QColor(COLOR_SURFACE)
            badge_bg.setAlpha(46)
            badge_fg = QColor(COLOR_PARTY_BADGE_TEXT)
        else:
            badge_bg = QColor(COLOR_PARTY_TIMELINE_BADGE_BG if self._marked_count else COLOR_SURFACE_ALT)
            badge_fg = QColor(
                COLOR_PARTY_TIMELINE_BADGE_TEXT if self._marked_count else COLOR_WB_NEUTRAL_MUTED
            )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(badge_bg)
        painter.drawRoundedRect(badge, badge.height() / 2.0, badge.height() / 2.0)
        painter.setPen(badge_fg)
        badge_font = QFont(font)
        badge_font.setPixelSize(FONT_XS)
        painter.setFont(badge_font)
        painter.drawText(badge, int(Qt.AlignmentFlag.AlignCenter), str(self._marked_count))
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

        self.empty = QLabel(empty_hint)
        self.empty.setObjectName("PartyEmptyHint")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setStyleSheet(
            f"color: {COLOR_WB_NEUTRAL_MUTED};"
            "font-size: 13px;"
            "padding: 24px;"
            "background: transparent;"
        )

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

        layout.addWidget(self.empty, 1)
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
        if not has_rows and search_query.strip():
            self.empty.setText(PARTY_SEARCH_EMPTY_HINT.format(query=search_query.strip()))
        else:
            self.empty.setText(self._default_empty_hint)
        self.table.setVisible(has_rows)
        self.empty.setVisible(not has_rows)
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


class PartyPage(QWidget):
    """党员发展页：无支部空态卡 + 多支部自适应工作区。"""

    roster_changed = Signal()

    def __init__(self, store=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._store = store
        self._username = ""
        self._branches: tuple[PartyBranch, ...] = ()
        self._current_branch_id: str = ""
        self._has_legacy_data: bool = False
        self._legacy_count: int = 0
        self._legacy_missing_sid_count: int = 0
        self._load_error: str = ""

        self._rows: list[_StudentRow] = []
        self._counts: dict[str, int] = {}
        self._keys: tuple[str, ...] = (ALL_STAGE_KEY, *PARTY_STAGES)
        self._branch_buttons: list[_BranchTabButton] = []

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

        self._import_branches_button = QPushButton("批量导入党支部")
        self._import_branches_button.setObjectName("PartyImportBranchBtn")
        self._import_branches_button.setMinimumHeight(CONTROL_H_SM)
        self._import_branches_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._import_branches_button.setToolTip("粘贴组织架构文本批量新增党支部或迁入旧版记录")
        self._import_branches_button.clicked.connect(self.open_import_dialog)
        hero_right.addWidget(self._import_branches_button, 0, Qt.AlignmentFlag.AlignVCenter)
        hero_row.addLayout(hero_right)
        root.addWidget(hero)

        # 2. 顶部自适应支部导航栏
        branch_panel = make_glass_card()
        branch_panel.setObjectName("PartyBranchNavPanel")
        branch_box = QVBoxLayout(branch_panel)
        branch_box.setContentsMargins(20, 14, 20, 14)
        branch_box.setSpacing(10)

        branch_header = QHBoxLayout()
        branch_header.setSpacing(10)
        branch_header.addWidget(label("党支部导航", "H3"))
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

        self._branch_org_label = QLabel("")
        self._branch_org_label.setObjectName("PartyBranchOrgPath")
        self._branch_org_label.setTextFormat(Qt.TextFormat.PlainText)
        self._branch_org_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self._branch_org_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        branch_header.addWidget(self._branch_org_label, 1)
        branch_box.addLayout(branch_header)

        self._branch_nav_host = QWidget()
        self._branch_nav_host.setObjectName("PartyBranchNavHost")
        self._branch_flow = _FlowLayout(self._branch_nav_host, spacing=8)
        self._branch_flow.setContentsMargins(0, 0, 0, 0)
        branch_box.addWidget(self._branch_nav_host)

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
        timeline_hint = QLabel("点击任意阶段节点直跳对应名册并定位批量设立区，再次点击可返回全部名册")
        timeline_hint.setObjectName("PartyNavHint")
        timeline_hint.setTextFormat(Qt.TextFormat.PlainText)
        timeline_hint.setWordWrap(True)
        timeline_hint.setStyleSheet(
            f"color: {COLOR_WB_NEUTRAL_MUTED};"
            f"font-size: {FONT_SM}px;"
            "background: transparent;"
        )
        timeline_header.addWidget(timeline_hint, 1)

        self._all_roster_button = QPushButton(f"{ALL_STAGE_LABEL}（0）")
        self._all_roster_button.setObjectName("PartyAllRosterBtn")
        self._all_roster_button.setCheckable(True)
        self._all_roster_button.setChecked(True)
        self._all_roster_button.setMinimumHeight(32)
        self._all_roster_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._all_roster_button.setToolTip("查看当前支部全部在册学生（含尚未标记阶段的学生）")
        self._all_roster_button.clicked.connect(lambda: self._switch_to(0))
        timeline_header.addWidget(self._all_roster_button)
        timeline_box.addLayout(timeline_header)

        self._timeline = PartyStageTimeline(timeline_panel, allow_toggle_off=True)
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
            if key == ALL_STAGE_KEY:
                hint = PARTY_EMPTY_HINT
            else:
                hint = PARTY_STAGE_EMPTY_HINT.format(stage=key)
            page = _RosterPage(key, hint, object_suffix=f"_{index}")
            page.table.itemSelectionChanged.connect(self._on_selection_changed)
            page.table.cellDoubleClicked.connect(self._on_row_double_clicked)
            page.selection_changed.connect(self._on_selection_changed)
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
    def branch_buttons(self) -> tuple[_BranchTabButton, ...]:
        return tuple(self._branch_buttons)

    @property
    def stage_pages(self) -> tuple[_RosterPage, ...]:
        return tuple(self._pages)

    @property
    def members(self) -> tuple[_StudentRow, ...]:
        """当前支部当前阶段页展示的学生。"""
        return self._current_page().rows

    @property
    def active_stage(self) -> str:
        """当前页的阶段；``""`` = 全部名册。"""
        return self._current_page().stage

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
        self._sync_branch_buttons_checked()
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
            existing_branches=existing_pairs,
            on_submit=_handle_submit,
            initial_text=initial_text,
        )
        dialog._last_migration_result_holder = result_holder  # noqa: SLF001 - 供提交后读取摘要
        return dialog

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
        self._has_legacy_data = bool(workspace.has_legacy_data)
        self._legacy_count = int(workspace.legacy_count)
        self._legacy_missing_sid_count = int(workspace.legacy_missing_sid_count)

        if not self._branches:
            self._current_branch_id = ""
            self._clear_all_selections()
            self._sync_branch_navigation()
            if self._has_legacy_data:
                if self._legacy_missing_sid_count > 0:
                    subtitle = (
                        f"检测到 {self._legacy_count} 条旧版党建记录"
                        f"（含 {self._legacy_missing_sid_count} 条缺少学号）\n"
                        "点击导入党支部，建好组织后即可一并迁入带学号记录"
                    )
                else:
                    subtitle = (
                        f"检测到 {self._legacy_count} 条旧版党建记录可一并迁入\n"
                        "导入组织架构后即可按党支部接续管理"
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
        while self._branch_flow.count():
            item = self._branch_flow.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self._branch_buttons = []

        for branch in self._branches:
            btn = _BranchTabButton(branch, self._branch_nav_host)
            btn.setChecked(branch.branch_id == self._current_branch_id)
            btn.clicked.connect(
                lambda _checked=False, bid=branch.branch_id: self.switch_branch(bid)
            )
            self._branch_buttons.append(btn)
            self._branch_flow.addWidget(btn)

        self._branch_count_label.setText(f"共 {len(self._branches)} 个支部")
        self._sync_branch_buttons_checked()
        self._sync_branch_org_label()
        self._branch_nav_host.updateGeometry()

    def _sync_branch_buttons_checked(self) -> None:
        for btn in self._branch_buttons:
            blocker = QSignalBlocker(btn)
            try:
                btn.setChecked(btn.branch_id == self._current_branch_id)
            finally:
                blocker.unblock()
            btn.update()

    def _sync_branch_org_label(self) -> None:
        branch = self.current_branch
        if branch is None:
            self._branch_org_label.setText("")
            self._branch_org_label.setToolTip("")
            return
        full_text = f"{branch.org_path} / {branch.name}" if branch.org_path else branch.name
        avail_w = max(140, self._branch_org_label.width() or 320)
        elided = QFontMetrics(self._branch_org_label.font()).elidedText(
            full_text,
            Qt.TextElideMode.ElideMiddle,
            avail_w,
        )
        self._branch_org_label.setText(elided)
        self._branch_org_label.setToolTip(full_text)

    def _sync_legacy_banner(self) -> None:
        if not self._has_legacy_data:
            self._legacy_banner.setVisible(False)
            return
        if self._legacy_missing_sid_count > 0:
            text = (
                f"尚有 {self._legacy_count} 条旧版党建记录待迁入"
                f"（其中 {self._legacy_missing_sid_count} 条缺少学号，补齐学号后可续迁）。"
            )
        else:
            text = f"尚有 {self._legacy_count} 条旧版党建记录未迁入任何党支部，点击右侧按钮可选择目标支部一键迁入。"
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
        self._all_roster_button.setText(f"{ALL_STAGE_LABEL}（{total_active}）")
        for btn in self._branch_buttons:
            if btn.branch_id == self._current_branch_id:
                updated_branch = PartyBranch(
                    branch_id=btn.branch.branch_id,
                    name=btn.branch.name,
                    org_path=btn.branch.org_path,
                    parent_org=btn.branch.parent_org,
                    stage_counts=dict(counts),
                )
                btn.update_branch(updated_branch)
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
                marked_by_sid = {member.student_id: member for member in branch_members}
                records = StudentStore(
                    store=self._store,
                    username=self._username,
                ).rows(include_archived=False)
            except Exception:  # noqa: BLE001
                logger.warning("读取党支部名册或学生主档失败", exc_info=True)
                self._set_status("读取名册数据失败，请稍后重试。")
                marked_by_sid = {}
                records = []

            for record in records:
                sid = _bare_student_id(record.get("student_id"))
                if not sid:
                    continue
                member = marked_by_sid.get(sid)
                rows.append(
                    _StudentRow(
                        sid=sid,
                        name=str(record.get("name") or "").strip(),
                        class_name=str(record.get("class_name") or "").strip(),
                        stage=member.stage if member is not None else "",
                        year=member.year if member is not None else "",
                        since=member.since if member is not None else "",
                        note=member.note if member is not None else "",
                        updated_at=member.updated_at if member is not None else "",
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
            if page.stage == ALL_STAGE_KEY:
                subset = filtered
            else:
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
        if not stage:
            self._switch_to(0)
            return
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
        blocker_all = QSignalBlocker(self._all_roster_button)
        try:
            self._all_roster_button.setChecked(target_key == ALL_STAGE_KEY)
        finally:
            blocker_all.unblock()
        blocker_tl = QSignalBlocker(self._timeline)
        try:
            self._timeline.set_selected_stage(target_key)
        finally:
            blocker_tl.unblock()
        self._status.setText("")
        self._update_page_state()

    def _update_page_state(self) -> None:
        page = self._current_page()
        shown_count = len(page.rows)
        if page.stage == ALL_STAGE_KEY:
            total_in_scope = len(self._rows)
            title_text = ALL_STAGE_LABEL
        else:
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
