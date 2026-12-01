"""党员发展页：阶段导航 + 按班级分组的名册 + 批量标记。

★ **名单唯一真源是学生主档**：页面只读 :class:`core.database.StudentStore` 的在册
  学生（含尚未标记的学生——否则永远没法开始标记），写回只经
  :func:`core.party.set_party_stage_bulk` / :func:`core.party.clear_party_stage_bulk`，
  **不另立第二份名单**（AGENTS §37），也不直接写 StudentStore。

★ 结构：顶部 hero 汇总 + 六个胶囊导航页（``全部名册`` + 五个阶段），
  每页独占一个 ``QStackedWidget`` 页；阶段页只显示该阶段学生。
  表格按班级分组，插入不可选的「班级 · N 人」分组头行。

★ 批量栏对当前页的选中行生效（单行也走同一入口）；学年 / 日期 / 阶段
  的界面校验只在批量写之前做，数据层的最终校验仍在 ``core.party``。

★ 多选入口是行首「选择」勾选列：点一下切换该行，不需要按 Ctrl；勾选状态与
  表格选择模型双向同步（Ctrl / Shift 连选同样会打勾），所以批量栏仍以
  ``selected_sids()`` 为唯一判据。选中行由 :class:`_PartyRosterTable` 在
  ``paintEvent`` 之后画一圈蓝色呼吸圆角描边（共享低频时钟的相位），
  **不挂任何 QGraphicsEffect**（AGENTS §4b / §17）。

★ 阶段列用 :func:`ui.widgets.party_badge.paint_party_badge` 自绘
  「圆角胶囊 + 红底金字 + 金色呼吸光晕」，呼吸相位来自
  :class:`ui.widgets.party_badge.PartyGlowTicker`（页面隐藏即 detach）。
  **不挂 QGraphicsOpacityEffect**（AGENTS §4b / §17）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from PySide6.QtCore import QDate, QItemSelectionModel, QRectF, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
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
    clear_party_stage_bulk,
    party_counts,
    party_year_options,
    set_party_stage_bulk,
)
from ui.materials import (
    DEFAULT_STATIC_PHASE,
    BreathingIndicator,
    make_glass_card,
    make_page_hero,
)
from ui.tokens import (
    CARD_GAP,
    COLOR_PRIMARY,
    COLOR_PRIMARY_LIGHT,
    COLOR_SURFACE,
    COLOR_WB_NEUTRAL_BORDER,
    COLOR_WB_NEUTRAL_DARK,
    COLOR_WB_NEUTRAL_MUTED,
    COLOR_WB_NEUTRAL_SURFACE_ALT,
    COLOR_WB_PRIMARY_DARK,
    PAGE_PAD,
    RADIUS_CARD,
)
from ui.widgets.date_input import ThemedDateEdit, style_calendar_popup
from ui.widgets.party_badge import PARTY_BADGE_HEIGHT, PartyGlowTicker, paint_party_badge
from ui.widgets.profile_reading import profile_scroll
from ui.workbench_widgets import label

logger = logging.getLogger(__name__)

__all__ = [
    "COLUMN_TITLES",
    "PARTY_EMPTY_HINT",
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

#: 表格列（唯一来源；不要在别处手写下标）。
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

#: 各列宽度（备注列拉伸，其余固定，避免表头 ↔ 单元格漂移）。
_COLUMN_WIDTHS: tuple[int, ...] = (48, 112, 96, 128, 148, 104, 108, 200, 136)

#: 日期控件用最小日期当「未填写」哨兵（与资料页 birth_date 同一做法）。
_DATE_EMPTY = QDate(1900, 1, 1)

#: 表格行高（≥ 34，保证阶段列的光晕徽章不被裁切）。
_ROW_HEIGHT = 36
_HEADER_ROW_HEIGHT = 32


@dataclass(frozen=True)
class _StudentRow:
    """一页名册里的一行（只从学生主档读出，不在界面缓存第二份名单）。"""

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

    @classmethod
    def from_record(cls, record: dict) -> "_StudentRow | None":
        sid = _bare_student_id(record.get("student_id"))
        if not sid:
            return None
        return cls(
            sid=sid,
            name=str(record.get("name") or "").strip(),
            class_name=str(record.get("class_name") or "").strip(),
            stage=str(record.get("party_stage") or "").strip(),
            year=str(record.get("party_year") or "").strip(),
            since=str(record.get("party_since") or "").strip(),
            note=str(record.get("party_note") or "").strip(),
            updated_at=str(record.get("updated_at") or "").strip(),
        )


def _format_stamp(value: str) -> str:
    """把 ``2026-11-30T13:20:00`` 显示成 ``2026-11-30 13:20``。"""
    text = (value or "").strip()
    if not text:
        return "—"
    return text.replace("T", " ")[:16]


class _PartyStageCellDelegate(QStyledItemDelegate):
    """阶段列自绘：圆角胶囊 + 红底金字 + 金色呼吸光晕。

    ★ 不能只靠 ``QTableWidgetItem.setBackground()``：``ui/styles.qss`` 里的
      ``QTableWidget::item`` 规则会让 QStyleSheetStyle 接管单元格绘制，
      item 的 BackgroundRole 刷子被吞（D1）。这里在本列 delegate 里直接画。
    ★ 光晕会超出胶囊本体，因此按单元格矩形裁切，避免溢到相邻列。
    """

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


class _StageTabButton(QPushButton):
    """胶囊式阶段导航按钮：左侧阶段名，右侧人数徽标。"""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setCheckable(True)
        self.setObjectName("PartyStageTab")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(38)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._count = 0
        self._hovered = False
        self._sync_width()

    @property
    def count(self) -> int:
        return self._count

    def set_count(self, count: int) -> None:
        value = max(0, int(count))
        if value != self._count:
            self._count = value
            self._sync_width()
            self.update()

    def _badge_width(self, metrics: QFontMetrics) -> int:
        return max(26, metrics.horizontalAdvance(str(self._count)) + 16)

    def _sync_width(self) -> None:
        metrics = QFontMetrics(self.font())
        self.setMinimumWidth(
            metrics.horizontalAdvance(self.text()) + 22 + self._badge_width(metrics) + 12
        )

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(self.minimumWidth(), self.height() or 38)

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
            gradient.setColorAt(0.0, QColor(COLOR_PRIMARY))
            gradient.setColorAt(1.0, QColor(COLOR_WB_PRIMARY_DARK))
            painter.fillPath(path, gradient)
        elif self._hovered:
            painter.fillPath(path, QColor(COLOR_PRIMARY_LIGHT))
            painter.setPen(QPen(QColor(COLOR_PRIMARY), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
        else:
            painter.fillPath(path, QColor(COLOR_SURFACE))
            painter.setPen(QPen(QColor(COLOR_WB_NEUTRAL_BORDER), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)

        font = QFont(self.font())
        font.setBold(True)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        badge_width = float(self._badge_width(metrics))
        text_rect = QRectF(
            rect.left() + 13,
            rect.top(),
            max(0.0, rect.width() - badge_width - 24),
            rect.height(),
        )
        painter.setPen(QColor(COLOR_SURFACE if checked else COLOR_WB_NEUTRAL_DARK))
        painter.drawText(
            text_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            self.text(),
        )

        badge = QRectF(
            rect.right() - badge_width - 6,
            rect.center().y() - 11,
            badge_width,
            22,
        )
        badge_color = QColor(COLOR_SURFACE if checked else COLOR_PRIMARY_LIGHT)
        if checked:
            badge_color.setAlpha(56)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(badge_color)
        painter.drawRoundedRect(badge, badge.height() / 2.0, badge.height() / 2.0)
        painter.setPen(QColor(COLOR_WB_NEUTRAL_DARK if checked else COLOR_WB_NEUTRAL_MUTED))
        painter.drawText(badge, int(Qt.AlignmentFlag.AlignCenter), str(self._count))


class _PartyRosterTable(QTableWidget):
    """名册表格：行首勾选列即点即选，选中行画蓝色呼吸圆角描边。

    ★ 为什么不只靠 QSS 的 ``item:selected``：真实 QSS 下选中底色与白底只差
      一档，多选后几乎看不出来（human #753）。
      这里在 ``super().paintEvent()`` 之后按共享低频时钟的相位给整行描边，
      **只用 QPainter，不挂 QGraphicsEffect**（AGENTS §4b / §17）。
    ★ 勾选列拦截鼠标按下与双击事件，避免 Qt 默认的「单击清空其他选择」以及
      双击窗口期内第 2 击被吞掉导致快速连点失效。
    """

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
        # 分组头行是 NoItemFlags，不参与勾选。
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

    #: 表头全选 / 取消全选走的是静默选择，需要主动通知页面刷新「已选 N 人」。
    selection_changed = Signal()

    def __init__(
        self, stage: str, empty_hint: str, *, object_suffix: str, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.stage = stage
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
        self.table.setMinimumHeight(300)
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        for column, width in enumerate(_COLUMN_WIDTHS):
            self.table.setColumnWidth(column, width)
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(_REMARK_COLUMN, QHeaderView.ResizeMode.Stretch)
        select_header = self.table.horizontalHeaderItem(SELECT_COLUMN)
        if select_header is not None:
            select_header.setToolTip("点击「选择」表头可全选 / 取消全选本页")

        #: 阶段列自绘胶囊徽章；呼吸相位由本页 viewport 订阅共享低频时钟。
        self.ticker = PartyGlowTicker(self.table.viewport(), self)
        self.table.attach_glow_ticker(self.ticker)
        self._stage_delegate = _PartyStageCellDelegate(self.ticker, self.table)
        self.table.setItemDelegateForColumn(STAGE_COLUMN, self._stage_delegate)

        #: 勾选列 ↔ 选择模型双向同步（勾选状态即批量判据）。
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

    def populate(self, rows: list[_StudentRow], *, selected: set[str] | None = None) -> None:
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
                    # 检查指示器由 CheckStateRole 绘制；勾选动作由
                    # _PartyRosterTable.mousePressEvent 拦截，不走 Qt 默认选择。
                    check_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                    check_item.setData(
                        Qt.ItemDataRole.CheckStateRole,
                        Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked,
                    )
                    check_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    check_item.setToolTip("勾选后参与批量标记")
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
        self.table.setVisible(has_rows)
        self.empty.setVisible(not has_rows)
        if selected:
            self.select_sids(selected)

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
        """勾选列变化 → 同步选择模型（``selected_sids`` 仍是唯一判据）。"""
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
        """选择模型变化（Ctrl / Shift / 全选）后，把勾选框刷成一致。"""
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
    """党员发展页：阶段导航 + 真实名册 + 批量标记。"""

    roster_changed = Signal()

    def __init__(self, store=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        #: CryptoStore 由主窗注入；写回只经 core.party（见文件头）。
        self._store = store
        self._username = ""
        self._rows: list[_StudentRow] = []
        self._counts: dict[str, int] = {}
        self._keys: tuple[str, ...] = (ALL_STAGE_KEY, *PARTY_STAGES)

        self.setObjectName("PartyPage")

        surface = QWidget()
        surface.setObjectName("PartySurface")
        root = QVBoxLayout(surface)
        left, top, right, bottom = PAGE_PAD
        root.setContentsMargins(left, top, right, bottom)
        root.setSpacing(CARD_GAP)

        # 1. 顶部说明区
        hero = make_page_hero()
        hero_row = QHBoxLayout(hero)
        hero_row.setContentsMargins(20, 16, 20, 16)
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
            "按团员、入党积极分子、发展对象、预备党员、中共党员五个标准阶段统筹培养进程，"
            "阶段与名单均以学生主档为唯一真源。",
            "PageHeroSub",
        )
        self._hero_sub.setWordWrap(True)
        title_col.addWidget(self._hero_sub)
        hero_row.addLayout(title_col, 1)

        self._total_note = label("", "HeroBadge")
        self._total_note.setToolTip("统计范围：在册学生（已归档学生不计入）")
        hero_row.addWidget(self._total_note, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(hero)

        # 2. 阶段导航（胶囊 Tab，每项带人数徽标）
        nav_panel = make_glass_card()
        nav_panel.setObjectName("PartyNavPanel")
        nav_box = QVBoxLayout(nav_panel)
        nav_box.setContentsMargins(20, 14, 20, 16)
        nav_box.setSpacing(10)

        nav_header = QHBoxLayout()
        nav_header.setSpacing(8)
        nav_header.addWidget(label("阶段导航", "H3"))
        nav_header.addStretch(1)
        nav_hint = QLabel("每个阶段独占一页，点击切换名册")
        nav_hint.setObjectName("PartyNavHint")
        nav_hint.setStyleSheet(
            f"color: {COLOR_WB_NEUTRAL_MUTED};"
            "font-size: 12px;"
            "background: transparent;"
        )
        nav_header.addWidget(nav_hint)
        nav_box.addLayout(nav_header)

        tabs_row = QHBoxLayout()
        tabs_row.setSpacing(8)
        self._stage_tabs: list[_StageTabButton] = []
        for index, key in enumerate(self._keys):
            text = ALL_STAGE_LABEL if key == ALL_STAGE_KEY else key
            tab = _StageTabButton(text)
            tab.setToolTip(f"查看「{text}」名册")
            tab.clicked.connect(lambda _checked=False, i=index: self._switch_to(i))
            self._stage_tabs.append(tab)
            tabs_row.addWidget(tab)
        tabs_row.addStretch(1)
        nav_box.addLayout(tabs_row)
        root.addWidget(nav_panel)

        # 3. 名册页 + 批量维护
        roster_panel = make_glass_card()
        roster_panel.setObjectName("PartyRosterPanel")
        roster_box = QVBoxLayout(roster_panel)
        roster_box.setContentsMargins(20, 16, 20, 18)
        roster_box.setSpacing(12)

        roster_header = QHBoxLayout()
        roster_header.setSpacing(8)
        self._roster_title = label("阶段名册", "H3")
        roster_header.addWidget(self._roster_title)
        roster_header.addStretch(1)
        self._roster_count = QLabel("0 人")
        self._roster_count.setObjectName("PartyRosterCount")
        self._roster_count.setStyleSheet(
            f"color: {COLOR_WB_NEUTRAL_MUTED};"
            "font-size: 12px;"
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

        # 批量栏（单行也走同一入口）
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
        self._selection_note.setStyleSheet(
            f"color: {COLOR_WB_PRIMARY_DARK};"
            "font-size: 12px;"
            "font-weight: 700;"
            "background: transparent;"
        )
        selection_row.addWidget(self._selection_note)

        self._select_hint = QLabel("勾选行首方框即可多选，也可按 Ctrl / Shift 点击整行")
        self._select_hint.setObjectName("PartySelectionHint")
        self._select_hint.setStyleSheet(
            f"color: {COLOR_WB_NEUTRAL_MUTED};"
            "font-size: 12px;"
            "background: transparent;"
        )
        selection_row.addWidget(self._select_hint)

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
        selection_row.addStretch(1)
        batch_box.addLayout(selection_row)

        fields_row = QHBoxLayout()
        fields_row.setSpacing(8)
        fields_row.addWidget(self._captioned("批量标记为", "PartyStageCaption"))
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
        # 150 是像素审计量出来的下限：128 时「2025-04-18」最后一个数字会被
        # 日历下拉按钮压住（QDateEdit 内嵌的 line edit 不会给按钮让位）。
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
        self._status.setWordWrap(True)
        self._status.setStyleSheet(
            f"color: {COLOR_WB_PRIMARY_DARK};"
            "font-size: 12px;"
            "font-weight: 600;"
            "background: transparent;"
        )
        batch_box.addWidget(self._status)
        roster_box.addWidget(batch)
        root.addWidget(roster_panel)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(profile_scroll(surface))

        self._switch_to(0)
        self.reload()

    # ---------------------------------------------------------------- 构造辅助
    @staticmethod
    def _captioned(text: str, object_name: str) -> QLabel:
        caption = QLabel(text)
        caption.setObjectName(object_name)
        caption.setStyleSheet(
            f"color: {COLOR_WB_NEUTRAL_MUTED};"
            "font-size: 12px;"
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

    # ---------------------------------------------------------------- 对外
    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        # 每次显示都从学生主档重读，绝不展示上一次的过期名单。
        if self._username:
            self.reload()

    @property
    def stage_tabs(self) -> tuple[_StageTabButton, ...]:
        """六个阶段导航 Tab（顺序：全部名册 + ``PARTY_STAGES``）。"""
        return tuple(self._stage_tabs)

    @property
    def stage_pages(self) -> tuple[_RosterPage, ...]:
        return tuple(self._pages)

    @property
    def members(self) -> tuple[_StudentRow, ...]:
        """当前页的学生（已按阶段筛选）。"""
        return self._current_page().rows

    @property
    def active_stage(self) -> str:
        """当前页的阶段；``""`` = 全部名册。"""
        return self._current_page().stage

    def table_for_stage(self, stage: str | None = None) -> QTableWidget:
        """取某阶段页的表格；``None`` = 当前页。"""
        if stage is None:
            return self._current_page().table
        for page in self._pages:
            if page.stage == stage:
                return page.table
        raise KeyError(stage)

    def set_user(self, username: str) -> None:
        self._username = username or ""
        self._switch_to(0)
        self._status.setText("")
        self.reload()

    def reload(self) -> None:
        self._refresh_counts()
        self._refresh_roster()

    # ---------------------------------------------------------------- 读
    def _current_page(self) -> _RosterPage:
        index = max(0, self._stack.currentIndex())
        return self._pages[index]

    def _refresh_counts(self) -> None:
        counts: dict[str, int] = dict.fromkeys((*PARTY_STAGES, PARTY_UNMARKED), 0)
        if self._username:
            try:
                counts = party_counts(self._store, self._username)
            except Exception:  # noqa: BLE001 - 读失败只影响统计，不打断页面
                logger.warning("读取党员发展统计失败", exc_info=True)
                self._total_note.setText("统计读取失败")
                self._set_status("读取党员发展统计失败，请稍后重试。")
                return
        self._counts = counts
        marked = sum(int(counts.get(stage, 0)) for stage in PARTY_STAGES)
        unmarked = int(counts.get(PARTY_UNMARKED, 0))
        for tab, key in zip(self._stage_tabs, self._keys):
            tab.set_count(marked + unmarked if key == ALL_STAGE_KEY else counts.get(key, 0))
        if self._username:
            self._total_note.setText(
                f"在册 {marked + unmarked} 人 · 已标记 {marked} 人 · 未标记 {unmarked} 人"
            )
        else:
            self._total_note.setText("未登录")

    def _refresh_roster(self) -> None:
        rows: list[_StudentRow] = []
        if self._username:
            try:
                records = StudentStore(
                    store=self._store, username=self._username
                ).rows(include_archived=False)
            except Exception:  # noqa: BLE001 - 读失败只影响名册，不打断页面
                logger.warning("读取学生主档失败", exc_info=True)
                self._set_status("读取学生主档失败，请稍后重试。")
                records = []
            for record in records:
                row = _StudentRow.from_record(record)
                if row is not None:
                    rows.append(row)
        self._rows = rows

        current = self._current_page()
        for page in self._pages:
            if page.stage == ALL_STAGE_KEY:
                subset = rows
            else:
                subset = [row for row in rows if row.stage == page.stage]
            kept = set(current.selected_sids()) if page is current else None
            page.populate(subset, selected=kept)
        self._update_page_state()

    # ---------------------------------------------------------------- 页状态
    def _switch_to(self, index: int) -> None:
        if not 0 <= index < len(self._pages):
            return
        if index != self._stack.currentIndex():
            self._stack.setCurrentIndex(index)
        for position, tab in enumerate(self._stage_tabs):
            tab.setChecked(position == index)
        self._status.setText("")
        self._update_page_state()

    def _update_page_state(self) -> None:
        page = self._current_page()
        total = len(page.rows)
        self._roster_count.setText(f"{total} 人")
        self._roster_title.setText(
            ALL_STAGE_LABEL if page.stage == ALL_STAGE_KEY else f"{page.stage}名册"
        )
        self._update_selection_state()
        has_rows = total > 0
        self._save_button.setEnabled(has_rows)
        self._clear_button.setEnabled(has_rows)
        self._select_all_button.setEnabled(has_rows)
        self._clear_selection_button.setEnabled(has_rows)

    def _update_selection_state(self) -> None:
        count = len(self._current_page().selected_sids())
        self._selection_note.setText(f"已选 {count} 人")

    # ---------------------------------------------------------------- 选择
    def _on_selection_changed(self) -> None:
        # Ctrl / Shift 连选走选择模型，这里把勾选框刷成一致，避免「框没打勾
        # 却已经算进批量」的两套状态。
        self._current_page().sync_selection_checks()
        self._update_selection_state()
        # 只选 1 人时把该生现有阶段信息回填到批量栏：否则改阶段时
        # 默认的空学年度 / 空日期 / 空备注会把已有数据静默清掉（K 审阅提醒）。
        sids = self._current_page().selected_sids()
        if len(sids) == 1:
            member = self._current_page().find_row(sids[0])
            if member is not None:
                self._backfill_member(member)

    def _select_all_rows(self) -> None:
        self._current_page().select_all()
        # 单页只有 1 人时「全选」同样要回填，否则默认的空学年 / 空日期会在
        # 保存时把该生已有信息静默清掉（与单击选中同一条防线）。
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
        """把一行现有值回填到批量栏（改阶段时不丢已有学年 / 日期 / 备注）。"""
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

    # ---------------------------------------------------------------- 校验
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
        """读出并校验批量栏；不合法时给中文提示并返回 ``None``。"""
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

    # ---------------------------------------------------------------- 写
    def _reselect(self, sids: list[str]) -> None:
        page = self._current_page()
        page.select_sids(set(sids))
        self._update_selection_state()

    def _batch_save(self) -> None:
        if not self._username:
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
        answer = QMessageBox.question(
            self,
            "批量标记",
            f"将 {len(sids)} 名学生设为{stage}（学年度 {year}，"
            f"确立日期 {since or '未填写'}）？",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            set_party_stage_bulk(
                self._store, self._username, sids, stage, note=note, year=year, since=since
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
            f"已保存：{len(sids)} 名学生设为{stage}，其中 {changed} 人的信息有变化。"
        )
        self.roster_changed.emit()

    def _batch_clear(self) -> None:
        if not self._username:
            return
        sids = self._require_selection()
        if not sids:
            return
        answer = QMessageBox.question(
            self,
            "批量清除",
            f"确定清除 {len(sids)} 名学生的发展阶段标记吗？\n"
            "学生主档成绩、备注之外的信息不受影响，该操作不可恢复。",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            cleared = clear_party_stage_bulk(self._store, self._username, sids)
        except Exception:  # noqa: BLE001
            logger.exception("批量清除党员发展阶段失败")
            self._warn(self, "批量清除", "清除失败，请稍后重试。")
            return
        self.reload()
        self._set_status(f"已清除 {cleared} 名学生的阶段标记（所选 {len(sids)} 人）。")
        self.roster_changed.emit()

    def _set_status(self, text: str) -> None:
        self._status.setText(text)
