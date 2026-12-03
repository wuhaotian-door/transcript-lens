"""摇号选人页：课表避让抽签、轮次审计、大课时段、课表导入预览、单日例外与停用池。

★ 唯一名单源：所有候选人、个人课表、学生例外与停用池统一读取
  :class:`core.database.StudentStore` 与 :class:`core.lottery.LotteryService`，
  绝不在界面层维护第二份学生名单，全部以 ``sid:<学号>`` 为唯一键。
★ 材质与红线：卡片采用单层晨雾玻璃容器 + 纯 QPainter 投影宿主，严禁使用
  ``QGraphicsOpacityEffect``；无嵌套 ``reveal=True``；无 emoji 与 Markdown 记号。
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, time
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QDate, QRectF, QSignalBlocker, Qt, QTime, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from core.crypto_store import CryptoError, CryptoStore
from core.database import StudentStore, _bare_student_id
from core.excel_io import ExcelEngineError, friendly_error
from core.lottery import (
    CandidatePreview,
    DrawEvent,
    ImportMode,
    LotteryConflictError,
    LotteryRound,
    LotteryService,
    LotterySnapshot,
    NoEligibleStudentError,
    StudentException,
    TimeSlot,
    TimetableEntry,
    TimetableImportPreview,
    TimetableKind,
)
from ui.materials import BreathingIndicator, make_glass_card, make_page_hero
from ui.widgets.date_input import ThemedDateEdit, style_calendar_popup
from ui.widgets.profile_reading import profile_scroll
from ui.workbench_widgets import button, label

logger = logging.getLogger(__name__)

__all__ = [
    "CANDIDATE_COLUMNS",
    "DEFAULT_COMMON_SLOTS",
    "DISABLED_COLUMNS",
    "EXCEPTION_COLUMNS",
    "IMPORT_PREVIEW_COLUMNS",
    "LotteryPage",
    "ROUND_EVENT_COLUMNS",
    "SLOT_COLUMNS",
    "TIMETABLE_COLUMNS",
    "TimetableImportDialog",
]

# ---------------------------------------------------------------- 唯一列定义
ROUND_EVENT_COLUMNS: tuple[str, ...] = (
    "序号",
    "学号",
    "姓名",
    "班级",
    "抽签时间",
    "方式",
    "状态",
    "操作",
)
EVENT_SEQ_COL = ROUND_EVENT_COLUMNS.index("序号")
EVENT_ID_COL = ROUND_EVENT_COLUMNS.index("学号")
EVENT_NAME_COL = ROUND_EVENT_COLUMNS.index("姓名")
EVENT_CLASS_COL = ROUND_EVENT_COLUMNS.index("班级")
EVENT_TIME_COL = ROUND_EVENT_COLUMNS.index("抽签时间")
EVENT_MODE_COL = ROUND_EVENT_COLUMNS.index("方式")
EVENT_STATUS_COL = ROUND_EVENT_COLUMNS.index("状态")
EVENT_ACTION_COL = ROUND_EVENT_COLUMNS.index("操作")

CANDIDATE_COLUMNS: tuple[str, ...] = ("学号", "姓名", "班级", "当前状态", "操作")
CAND_ID_COL = CANDIDATE_COLUMNS.index("学号")
CAND_NAME_COL = CANDIDATE_COLUMNS.index("姓名")
CAND_CLASS_COL = CANDIDATE_COLUMNS.index("班级")
CAND_STATUS_COL = CANDIDATE_COLUMNS.index("当前状态")
CAND_ACTION_COL = CANDIDATE_COLUMNS.index("操作")

SLOT_COLUMNS: tuple[str, ...] = ("时段标识", "开始时间", "结束时间", "操作")
SLOT_KEY_COL = SLOT_COLUMNS.index("时段标识")
SLOT_START_COL = SLOT_COLUMNS.index("开始时间")
SLOT_END_COL = SLOT_COLUMNS.index("结束时间")
SLOT_ACTION_COL = SLOT_COLUMNS.index("操作")

TIMETABLE_COLUMNS: tuple[str, ...] = (
    "星期",
    "大课时段",
    "状态",
    "课程名称",
    "周次",
    "操作",
)
TT_WEEKDAY_COL = TIMETABLE_COLUMNS.index("星期")
TT_SLOT_COL = TIMETABLE_COLUMNS.index("大课时段")
TT_STATUS_COL = TIMETABLE_COLUMNS.index("状态")
TT_COURSE_COL = TIMETABLE_COLUMNS.index("课程名称")
TT_WEEKS_COL = TIMETABLE_COLUMNS.index("周次")
TT_ACTION_COL = TIMETABLE_COLUMNS.index("操作")

EXCEPTION_COLUMNS: tuple[str, ...] = (
    "日期",
    "大课时段",
    "状态",
    "课程或说明",
    "操作",
)
EXC_DAY_COL = EXCEPTION_COLUMNS.index("日期")
EXC_SLOT_COL = EXCEPTION_COLUMNS.index("大课时段")
EXC_STATUS_COL = EXCEPTION_COLUMNS.index("状态")
EXC_COURSE_COL = EXCEPTION_COLUMNS.index("课程或说明")
EXC_ACTION_COL = EXCEPTION_COLUMNS.index("操作")

DISABLED_COLUMNS: tuple[str, ...] = ("学号", "姓名", "班级", "操作")
DIS_ID_COL = DISABLED_COLUMNS.index("学号")
DIS_NAME_COL = DISABLED_COLUMNS.index("姓名")
DIS_CLASS_COL = DISABLED_COLUMNS.index("班级")
DIS_ACTION_COL = DISABLED_COLUMNS.index("操作")

IMPORT_PREVIEW_COLUMNS: tuple[str, ...] = (
    "星期",
    "大课时段",
    "状态",
    "课程名称",
    "周次",
)
IMP_WEEKDAY_COL = IMPORT_PREVIEW_COLUMNS.index("星期")
IMP_SLOT_COL = IMPORT_PREVIEW_COLUMNS.index("大课时段")
IMP_STATUS_COL = IMPORT_PREVIEW_COLUMNS.index("状态")
IMP_COURSE_COL = IMPORT_PREVIEW_COLUMNS.index("课程名称")
IMP_WEEKS_COL = IMPORT_PREVIEW_COLUMNS.index("周次")

IMPORT_ISSUE_COLUMNS: tuple[str, ...] = ("行号", "问题说明")
ISSUE_ROW_COL = IMPORT_ISSUE_COLUMNS.index("行号")
ISSUE_MSG_COL = IMPORT_ISSUE_COLUMNS.index("问题说明")

_ROW_HEIGHT = 48
_ROW_BUTTON_HEIGHT = 26
_ACTION_COL_WIDTH = 96

_WEEKDAY_LABELS: dict[int, str] = {
    1: "周一",
    2: "周二",
    3: "周三",
    4: "周四",
    5: "周五",
    6: "周六",
    7: "周日",
}

_EXCLUSION_LABELS: dict[str | None, str] = {
    None: "可抽取",
    "in_class": "正在上课",
    "next_class": "即将上课",
    "drawn": "本轮已中签",
    "disabled": "已停用",
}

#: 常用高校大课时段快捷预设，供辅导员一键填入后再按校历微调。
DEFAULT_COMMON_SLOTS: tuple[TimeSlot, ...] = (
    TimeSlot("第1-2节", time(8, 0), time(9, 40)),
    TimeSlot("第3-4节", time(10, 0), time(11, 40)),
    TimeSlot("第5-6节", time(14, 0), time(15, 40)),
    TimeSlot("第7-8节", time(16, 0), time(17, 40)),
    TimeSlot("第9-10节", time(19, 0), time(20, 40)),
)


def _wrap_label(widget: QLabel) -> QLabel:
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    widget.setMinimumWidth(0)
    widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    return widget


def _display_sid(sid: str) -> str:
    bare = _bare_student_id(sid)
    return bare or sid


def _format_weeks(weeks: tuple[int, ...]) -> str:
    if not weeks:
        return "每周"
    return ", ".join(str(item) for item in weeks)


def _parse_weeks_text(raw: str) -> tuple[int, ...]:
    text = (raw or "").strip()
    if text in ("", "每周"):
        return ()
    weeks: list[int] = []
    for part in re.split(r"[,，、]", text):
        match = re.fullmatch(r"\s*([0-9]{1,2})(?:\s*[-–]\s*([0-9]{1,2}))?\s*", part)
        if not match:
            raise ValueError("周次请留空（表示每周），或填写正整数与范围，例如 1-4, 6。")
        start, end = int(match[1]), int(match[2] or match[1])
        if not 1 <= start <= end:
            raise ValueError("周次范围无效，起始周不能大于结束周。")
        weeks.extend(range(start, end + 1))
    if len(set(weeks)) != len(weeks):
        raise ValueError("周次存在重复，请检查后重试。")
    return tuple(sorted(weeks))


def _list_sheet_names(path: Path) -> list[str]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return []
    if suffix in {".xlsx", ".xlsm"}:
        try:
            from openpyxl import load_workbook

            book = load_workbook(path, read_only=True, data_only=True)
            try:
                return list(book.sheetnames)
            finally:
                book.close()
        except Exception:  # noqa: BLE001
            return []
    if suffix == ".xls":
        try:
            import xlrd

            book = xlrd.open_workbook(str(path), on_demand=True)
            try:
                return list(book.sheet_names())
            finally:
                book.release_resources()
        except Exception:  # noqa: BLE001
            return []
    return []


def _clear_table_widgets(table: QTableWidget, action_col: int | None = None) -> None:
    """清空表格前先显式销毁操作列挂件，避免窗口缩放时残留重影。"""
    if action_col is not None:
        for row in range(table.rowCount()):
            old = table.cellWidget(row, action_col)
            if old is not None:
                table.removeCellWidget(row, action_col)
                old.hide()
                old.setParent(None)
                old.deleteLater()
    table.setRowCount(0)


def _setup_table(
    table: QTableWidget,
    columns: tuple[str, ...],
    *,
    action_col: int | None = None,
    stretch_col: int | None = None,
    min_height: int = 220,
) -> None:
    table.setColumnCount(len(columns))
    table.setHorizontalHeaderLabels(columns)
    table.setSortingEnabled(False)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setAlternatingRowColors(True)
    table.setWordWrap(False)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(_ROW_HEIGHT)
    table.setMinimumHeight(min_height)
    header = table.horizontalHeader()
    header.setStretchLastSection(False)
    for col in range(len(columns)):
        if col == action_col:
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            table.setColumnWidth(col, _ACTION_COL_WIDTH)
        elif col == stretch_col:
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
        else:
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)


def _make_row_action(
    text: str,
    callback: Callable[[], None],
    *,
    tooltip: str = "",
    enabled: bool = True,
) -> QWidget:
    btn = QPushButton(text)
    btn.setObjectName("RowAction")
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setMinimumHeight(_ROW_BUTTON_HEIGHT)
    btn.setEnabled(enabled)
    if tooltip:
        btn.setToolTip(tooltip)
    btn.clicked.connect(lambda _checked=False, cb=callback: cb())
    holder = QWidget()
    box = QHBoxLayout(holder)
    box.setContentsMargins(6, 2, 6, 2)
    box.setSpacing(0)
    box.addWidget(btn)
    return holder


def _text_item(text: str, *, align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignCenter) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(align)
    return item


class _FloatingCardHost(QWidget):
    """纯 QPainter 悬浮投影外壳，内部承载单层晨雾玻璃卡片（零 graphicsEffect）。"""

    def __init__(self, card: QWidget, *, radius: float = 12.0, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._card = card
        self._radius = float(radius)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 3, 4, 7)
        layout.setSpacing(0)
        layout.addWidget(card)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        card_geo = self._card.geometry()
        if card_geo.width() <= 4 or card_geo.height() <= 4:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        base = QRectF(card_geo)
        for spread, dy, alpha in ((3.0, 4.0, 8), (2.0, 2.5, 11), (1.0, 1.5, 14)):
            shadow_rect = base.adjusted(-spread, -spread + dy, spread, spread + dy)
            painter.setBrush(QColor(15, 23, 42, alpha))
            painter.drawRoundedRect(shadow_rect, self._radius + spread, self._radius + spread)


class _LotteryAvatarBadge(QWidget):
    """矢量首字圆徽，展示当前抽中同学的首字，无 emoji 或外部图片依赖。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._initial = "抽"
        self._active = False
        self.setFixedSize(56, 56)

    def set_student(self, name: str, *, active: bool) -> None:
        text = (name or "").strip()
        self._initial = text[0].upper() if text else "抽"
        self._active = bool(active and text)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)

        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        if self._active:
            grad.setColorAt(0.0, QColor("#3B82F6"))
            grad.setColorAt(1.0, QColor("#1D4ED8"))
            border_color = QColor(191, 219, 254, 210)
        else:
            grad.setColorAt(0.0, QColor("#94A3B8"))
            grad.setColorAt(1.0, QColor("#64748B"))
            border_color = QColor(203, 213, 225, 210)

        path = QPainterPath()
        path.addEllipse(rect)
        painter.fillPath(path, grad)
        painter.setPen(QPen(border_color, 1.4))
        painter.drawEllipse(rect)

        font = QFont(self.font())
        font.setPixelSize(22)
        font.setWeight(QFont.Weight.Bold)
        painter.setFont(font)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._initial)


class _TimetableEntryDialog(QDialog):
    """新增单条班级/个人课表条目对话框。"""

    def __init__(self, slots: tuple[TimeSlot, ...], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("新增课表条目")
        self.resize(460, 290)
        self.entry: TimetableEntry | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        form = QFormLayout()
        form.setSpacing(10)

        self._weekday = QComboBox()
        for day, name in _WEEKDAY_LABELS.items():
            self._weekday.addItem(name, day)
        form.addRow("星期", self._weekday)

        self._slot = QComboBox()
        for slot in slots:
            self._slot.addItem(
                f"{slot.key}（{slot.start.strftime('%H:%M')} - {slot.end.strftime('%H:%M')}）",
                slot.key,
            )
        form.addRow("大课时段", self._slot)

        self._status = QComboBox()
        self._status.addItem("有课", False)
        self._status.addItem("明确无课（覆盖上层班级课表）", True)
        self._status.currentIndexChanged.connect(self._sync_no_class)
        form.addRow("上课状态", self._status)

        self._course = QLineEdit()
        self._course.setPlaceholderText("选填，例如 高等数学")
        self._course.setMaxLength(80)
        form.addRow("课程名称", self._course)

        self._weeks = QLineEdit()
        self._weeks.setPlaceholderText("留空表示每周；可填 1-8 或 1,3,5")
        self._weeks.setMaxLength(120)
        form.addRow("生效周次", self._weeks)

        layout.addLayout(form)

        note = _wrap_label(
            label("提示：选择「明确无课」时课程名称须留空，用于显式覆盖班级课表的同一时段。", "Muted")
        )
        layout.addWidget(note)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("确定")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self._submit)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _sync_no_class(self) -> None:
        no_class = bool(self._status.currentData())
        self._course.setEnabled(not no_class)
        if no_class:
            self._course.clear()

    def _submit(self) -> None:
        slot_key = str(self._slot.currentData() or "").strip()
        if not slot_key:
            QMessageBox.warning(self, "无法添加", "请先在上方配置大课时段。")
            return
        try:
            weeks = _parse_weeks_text(self._weeks.text())
        except ValueError as exc:
            QMessageBox.warning(self, "周次格式有误", str(exc))
            return
        no_class = bool(self._status.currentData())
        course = "" if no_class else self._course.text().strip()
        self.entry = TimetableEntry(
            weekday=int(self._weekday.currentData()),
            slot_key=slot_key,
            course=course,
            weeks=weeks,
            no_class=no_class,
        )
        self.accept()


class _StudentExceptionDialog(QDialog):
    """新增学生单日例外对话框。"""

    def __init__(self, slots: tuple[TimeSlot, ...], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("新增学生单日例外")
        self.resize(450, 260)
        self.exception: StudentException | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        form = QFormLayout()
        form.setSpacing(10)

        self._day = ThemedDateEdit()
        self._day.setMinimumHeight(32)
        # 150 是像素审计下限，避免 100%/150% DPI 下末尾数字被右侧日历按钮压住
        self._day.setMinimumWidth(150)
        self._day.setDisplayFormat("yyyy-MM-dd")
        self._day.setDate(QDate.currentDate())
        style_calendar_popup(self._day)
        form.addRow("日期", self._day)

        self._slot = QComboBox()
        for slot in slots:
            self._slot.addItem(
                f"{slot.key}（{slot.start.strftime('%H:%M')} - {slot.end.strftime('%H:%M')}）",
                slot.key,
            )
        form.addRow("大课时段", self._slot)

        self._status = QComboBox()
        self._status.addItem("明确无课（当日临时请假/停课）", True)
        self._status.addItem("临时有课（当日临时补课/调课）", False)
        self._status.currentIndexChanged.connect(self._sync_no_class)
        form.addRow("当日状态", self._status)

        self._course = QLineEdit()
        self._course.setPlaceholderText("选填，仅在临时有课时填写课程或说明")
        self._course.setMaxLength(80)
        form.addRow("说明或课程", self._course)
        self._sync_no_class()

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("保存")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self._submit)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _sync_no_class(self) -> None:
        no_class = bool(self._status.currentData())
        self._course.setEnabled(not no_class)
        if no_class:
            self._course.clear()

    def _submit(self) -> None:
        slot_key = str(self._slot.currentData() or "").strip()
        if not slot_key:
            QMessageBox.warning(self, "无法保存", "请先配置大课时段。")
            return
        qd = self._day.date()
        no_class = bool(self._status.currentData())
        course = "" if no_class else self._course.text().strip()
        self.exception = StudentException(
            day=date(qd.year(), qd.month(), qd.day()),
            slot_key=slot_key,
            no_class=no_class,
            course=course,
        )
        self.accept()


class TimetableImportDialog(QDialog):
    """课表文件（Excel/CSV）导入预览与合并/替换确认弹窗。"""

    def __init__(
        self,
        service: LotteryService,
        path: Path,
        *,
        kind: TimetableKind,
        target: str,
        target_label: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._path = Path(path)
        self._kind = kind
        self._target = target
        self._target_label = target_label
        self._preview: TimetableImportPreview | None = None
        self.applied_entries: tuple[TimetableEntry, ...] | None = None

        self.setWindowTitle("课表导入预览")
        self.resize(780, 560)
        self._build()
        self.refresh_preview()

    @property
    def preview(self) -> TimetableImportPreview | None:
        return self._preview

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        kind_text = "班级课表" if self._kind == "class" else "个人课表"
        meta = _wrap_label(
            label(f"导入对象：{kind_text} · {self._target_label}    来源文件：{self._path.name}", "H3")
        )
        layout.addWidget(meta)

        controls = QHBoxLayout()
        controls.setSpacing(10)
        controls.addWidget(label("导入模式", "Muted"))
        self._mode_combo = QComboBox()
        self._mode_combo.addItem("合并导入（保留未冲突原记录）", "merge")
        self._mode_combo.addItem("覆盖替换（清空原课表）", "replace")
        self._mode_combo.currentIndexChanged.connect(self.refresh_preview)
        controls.addWidget(self._mode_combo)

        sheets = _list_sheet_names(self._path)
        controls.addWidget(label("工作表", "Muted"))
        self._sheet_combo = QComboBox()
        if sheets:
            for name in sheets:
                self._sheet_combo.addItem(name, name)
        else:
            self._sheet_combo.addItem("默认工作表", 0)
            self._sheet_combo.setEnabled(False)
        self._sheet_combo.currentIndexChanged.connect(self.refresh_preview)
        controls.addWidget(self._sheet_combo)

        controls.addStretch(1)
        self._repreview_btn = button("重新预览", self.refresh_preview)
        controls.addWidget(self._repreview_btn)
        layout.addLayout(controls)

        self._summary_label = _wrap_label(label("正在解析课表…", "Muted"))
        layout.addWidget(self._summary_label)

        self._issues_title = label("待修正问题", "Danger")
        layout.addWidget(self._issues_title)
        self._issues_table = QTableWidget()
        _setup_table(self._issues_table, IMPORT_ISSUE_COLUMNS, stretch_col=ISSUE_MSG_COL, min_height=110)
        self._issues_table.setMaximumHeight(160)
        layout.addWidget(self._issues_table)

        layout.addWidget(label("导入后课表预览", "H3"))
        self._after_table = QTableWidget()
        _setup_table(
            self._after_table,
            IMPORT_PREVIEW_COLUMNS,
            stretch_col=IMP_COURSE_COL,
            min_height=220,
        )
        layout.addWidget(self._after_table, 1)

        actions = QHBoxLayout()
        actions.addStretch(1)
        self._cancel_btn = button("取消", self.reject)
        self._apply_btn = button("确认导入", self._apply, "Primary")
        self._apply_btn.setEnabled(False)
        actions.addWidget(self._cancel_btn)
        actions.addWidget(self._apply_btn)
        layout.addLayout(actions)

    def refresh_preview(self) -> None:
        mode: ImportMode = self._mode_combo.currentData() or "merge"
        sheet = self._sheet_combo.currentData()
        if sheet is None:
            sheet = 0
        try:
            preview = self._service.preview_import(
                self._path,
                kind=self._kind,
                target=self._target,
                mode=mode,
                sheet_name=sheet,
            )
        except (ValueError, CryptoError, ExcelEngineError, OSError) as exc:
            msg = friendly_error(exc) if isinstance(exc, ExcelEngineError) else str(exc)
            self._preview = None
            self._summary_label.setText(f"预览失败：{msg}")
            self._issues_title.setVisible(False)
            self._issues_table.setVisible(False)
            self._after_table.setRowCount(0)
            self._apply_btn.setEnabled(False)
            return

        self._preview = preview
        issues = preview.issues
        has_issues = bool(issues)
        self._issues_title.setVisible(has_issues)
        self._issues_table.setVisible(has_issues)

        self._issues_table.setRowCount(len(issues))
        for idx, issue in enumerate(issues):
            row_label = f"第 {issue.row} 行" if issue.row > 0 else "整表"
            self._issues_table.setItem(idx, ISSUE_ROW_COL, _text_item(row_label))
            self._issues_table.setItem(
                idx,
                ISSUE_MSG_COL,
                _text_item(issue.message, align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            )

        self._after_table.setRowCount(len(preview.after))
        for idx, entry in enumerate(preview.after):
            self._after_table.setItem(idx, IMP_WEEKDAY_COL, _text_item(_WEEKDAY_LABELS.get(entry.weekday, str(entry.weekday))))
            self._after_table.setItem(idx, IMP_SLOT_COL, _text_item(entry.slot_key))
            self._after_table.setItem(idx, IMP_STATUS_COL, _text_item("明确无课" if entry.no_class else "有课"))
            self._after_table.setItem(
                idx,
                IMP_COURSE_COL,
                _text_item(
                    entry.course or ("—" if entry.no_class else "未填课程名"),
                    align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                ),
            )
            self._after_table.setItem(idx, IMP_WEEKS_COL, _text_item(_format_weeks(entry.weeks)))

        if has_issues:
            self._summary_label.setText(
                f"检测到 {len(issues)} 处问题，已拦截部分提交。请修正表格或切换工作表后重新预览。"
            )
            self._apply_btn.setEnabled(False)
        elif not preview.incoming:
            self._summary_label.setText("未读取到可导入的课表记录。")
            self._apply_btn.setEnabled(False)
        else:
            self._summary_label.setText(
                f"校验通过：准备导入 {len(preview.incoming)} 条，原有 {len(preview.before)} 条，"
                f"应用后共 {len(preview.after)} 条。"
            )
            self._apply_btn.setEnabled(True)

    def _apply(self) -> None:
        if self._preview is None:
            return
        try:
            self.applied_entries = self._service.apply_import(self._preview)
        except LotteryConflictError as exc:
            QMessageBox.warning(self, "数据已变化", f"{exc}\n系统将自动重新预览最新课表。")
            self.refresh_preview()
            return
        except (ValueError, CryptoError, OSError) as exc:
            QMessageBox.warning(self, "导入未完成", str(exc))
            return
        self.accept()


class LotteryPage(QWidget):
    """摇号选人页：课表关联抽签、轮次管理、大课时段、课表导入与停用池。"""

    lottery_changed = Signal()

    def __init__(
        self,
        store: CryptoStore | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._store = store if store is not None else CryptoStore()
        self._username = ""
        self._service: LotteryService | None = None
        self._snapshot: LotterySnapshot | None = None
        self._preview: CandidatePreview | None = None
        self._student_map: dict[str, dict[str, str]] = {}
        self._slot_draft: list[TimeSlot] = []
        self._last_drawn_sid: str = ""
        self._last_drawn_event_id: str = ""
        self._clock_override: Callable[[], datetime] | None = None

        self._build()
        self._apply_logged_out_state()

    def set_user(self, username: str) -> None:
        self._username = (username or "").strip()
        self._last_drawn_sid = ""
        self._last_drawn_event_id = ""
        if not self._username:
            self._service = None
            self._snapshot = None
            self._preview = None
            self._student_map = {}
            self._slot_draft = []
            self._apply_logged_out_state()
            return
        try:
            self._service = LotteryService(store=self._store, username=self._username)
        except CryptoError as exc:
            logger.warning("初始化摇号服务失败: %s", exc)
            self._service = None
            self._apply_logged_out_state(str(exc))
            return
        self.reload()

    def _now(self) -> datetime:
        if callable(self._clock_override):
            return self._clock_override()
        return datetime.now()

    # ---------------------------------------------------------------- 搭界面
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 顶部 Hero + 分段切换
        hero_wrap = QWidget()
        hero_outer = QVBoxLayout(hero_wrap)
        hero_outer.setContentsMargins(22, 16, 22, 6)
        hero = make_page_hero()
        hero_row = QHBoxLayout(hero)
        hero_row.setContentsMargins(20, 14, 20, 14)
        hero_row.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setSpacing(3)
        title_line = QHBoxLayout()
        title_line.setSpacing(8)
        self._hero_dot = BreathingIndicator("muted", size=11)
        title_line.addWidget(self._hero_dot)
        title_line.addWidget(label("摇号选人", "PageHeroTitle"))
        title_line.addStretch(1)
        title_col.addLayout(title_line)
        hero_sub = _wrap_label(
            label("结合班级课表、个人课表与单日例外自动避让上课学生，保留完整抽签与撤回审计", "PageHeroSub")
        )
        title_col.addWidget(hero_sub)
        hero_row.addLayout(title_col, 1)

        self._sub_tabs = QButtonGroup(self)
        self._sub_tabs.setExclusive(True)
        self._sub_stack = QStackedWidget()
        self._sub_buttons: list[QPushButton] = []
        for idx, title in enumerate(("抽签与轮次", "课表与时段", "例外与停用池")):
            btn = button(title, lambda _=False, i=idx: self._switch_subpage(i), "SegmentButton")
            btn.setCheckable(True)
            btn.setChecked(idx == 0)
            self._sub_tabs.addButton(btn, idx)
            self._sub_buttons.append(btn)
            hero_row.addWidget(btn)

        hero_outer.addWidget(hero)
        outer.addWidget(hero_wrap)

        self._sub_stack.addWidget(profile_scroll(self._build_draw_subpage()))
        self._sub_stack.addWidget(profile_scroll(self._build_timetable_subpage()))
        self._sub_stack.addWidget(profile_scroll(self._build_exceptions_subpage()))
        outer.addWidget(self._sub_stack, 1)

    def _switch_subpage(self, index: int) -> None:
        self._sub_stack.setCurrentIndex(index)
        if 0 <= index < len(self._sub_buttons):
            self._sub_buttons[index].setChecked(True)

    def _build_draw_subpage(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(22, 10, 22, 22)
        box.setSpacing(12)

        # 上卡：实时抽签台（全宽横排双栏，保持紧凑高度）
        draw_card = make_glass_card(object_name="GlassCard", reveal=True, tone="primary", radius=12.0)
        d_box = QVBoxLayout(draw_card)
        d_box.setContentsMargins(18, 16, 18, 16)
        d_box.setSpacing(10)

        d_head = QHBoxLayout()
        d_head.setSpacing(8)
        d_head.addWidget(label("实时抽签台", "H2"), 1)
        self._round_pill = label("第 1 轮", "LotteryRoundPill")
        self._eligible_pill = label("可抽 0 / 0 人", "LotteryEligiblePill")
        d_head.addWidget(self._round_pill)
        d_head.addWidget(self._eligible_pill)
        d_box.addLayout(d_head)

        self._first_monday_banner = QFrame()
        self._first_monday_banner.setObjectName("LotteryWarningBanner")
        banner_box = QHBoxLayout(self._first_monday_banner)
        banner_box.setContentsMargins(12, 8, 12, 8)
        self._first_monday_banner_label = _wrap_label(
            label(
                "检测到带周次限制的课表但尚未设置首周周一，系统按每周有课保守避让。可在「课表与时段」中补齐首周周一。",
                "LotteryWarningText",
            )
        )
        banner_box.addWidget(self._first_monday_banner_label)
        self._first_monday_banner.setVisible(False)
        d_box.addWidget(self._first_monday_banner)

        d_body = QHBoxLayout()
        d_body.setSpacing(16)

        ctrl_col = QVBoxLayout()
        ctrl_col.setSpacing(10)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        filter_row.addWidget(label("范围", "Muted"))
        self._draw_class_combo = QComboBox()
        self._draw_class_combo.setMinimumWidth(140)
        self._draw_class_combo.currentIndexChanged.connect(self._refresh_preview_only)
        filter_row.addWidget(self._draw_class_combo, 1)

        self._force_check = QCheckBox("强制抽取（忽略课表）")
        self._force_check.setToolTip("仅跳过上课与即将上课过滤，仍遵守停用池和本轮已中签规则")
        self._force_check.toggled.connect(self._refresh_preview_only)
        filter_row.addWidget(self._force_check)
        ctrl_col.addLayout(filter_row)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self._draw_btn = button("开始抽签", self._on_draw_clicked, "Primary")
        self._withdraw_last_btn = button("撤回最近一次", self._on_withdraw_latest)
        self._next_round_btn = button("开启下一轮", self._on_next_round)
        btn_row.addWidget(self._draw_btn, 1)
        btn_row.addWidget(self._withdraw_last_btn)
        btn_row.addWidget(self._next_round_btn)
        ctrl_col.addLayout(btn_row)

        self._draw_status = _wrap_label(label("", "Muted"))
        ctrl_col.addWidget(self._draw_status)
        ctrl_col.addStretch(1)
        d_body.addLayout(ctrl_col, 5)

        result_panel = QFrame()
        result_panel.setObjectName("LotteryInsetPanel")
        r_row = QHBoxLayout(result_panel)
        r_row.setContentsMargins(16, 14, 16, 14)
        r_row.setSpacing(14)
        self._winner_avatar = _LotteryAvatarBadge()
        r_row.addWidget(self._winner_avatar, 0, Qt.AlignmentFlag.AlignVCenter)
        r_col = QVBoxLayout()
        r_col.setSpacing(4)
        self._winner_name_label = _wrap_label(label("等待抽签", "LotteryWinnerName"))
        self._winner_meta_label = _wrap_label(label("确认范围与课表避让条件后，点击左侧开始抽签。", "Muted"))
        r_col.addWidget(self._winner_name_label)
        r_col.addWidget(self._winner_meta_label)
        r_row.addLayout(r_col, 1)
        d_body.addWidget(result_panel, 6)

        d_box.addLayout(d_body)
        box.addWidget(_FloatingCardHost(draw_card))

        # 中卡：抽签记录与撤回审计（全宽展示，避免「抽签时间」等固定列被挤压）
        hist_card = make_glass_card(object_name="GlassCard", reveal=True, tone="secondary", radius=12.0)
        h_box = QVBoxLayout(hist_card)
        h_box.setContentsMargins(18, 16, 18, 16)
        h_box.setSpacing(10)

        h_head = QHBoxLayout()
        h_head.setSpacing(8)
        h_head.addWidget(label("抽签记录与撤回审计", "H2"), 1)
        h_head.addWidget(label("查看轮次", "Muted"))
        self._round_view_combo = QComboBox()
        self._round_view_combo.setMinimumWidth(148)
        self._round_view_combo.currentIndexChanged.connect(self._render_round_events)
        h_head.addWidget(self._round_view_combo)
        h_box.addLayout(h_head)

        self._events_table = QTableWidget()
        _setup_table(
            self._events_table,
            ROUND_EVENT_COLUMNS,
            action_col=EVENT_ACTION_COL,
            stretch_col=EVENT_CLASS_COL,
            min_height=220,
        )
        h_box.addWidget(self._events_table, 1)
        box.addWidget(_FloatingCardHost(hist_card))

        # 下卡：实时候选池预览
        cand_card = make_glass_card(object_name="GlassCard", reveal=True, tone="primary", radius=12.0)
        c_box = QVBoxLayout(cand_card)
        c_box.setContentsMargins(18, 16, 18, 16)
        c_box.setSpacing(10)

        c_head = QHBoxLayout()
        c_head.setSpacing(8)
        c_head.addWidget(label("在册学生候选状态", "H2"))
        self._cand_summary_label = _wrap_label(label("读取主档中…", "Muted"))
        c_head.addWidget(self._cand_summary_label, 1)
        self._refresh_btn = button("刷新状态", self.reload)
        c_head.addWidget(self._refresh_btn)
        c_box.addLayout(c_head)

        self._candidates_table = QTableWidget()
        _setup_table(
            self._candidates_table,
            CANDIDATE_COLUMNS,
            action_col=CAND_ACTION_COL,
            stretch_col=CAND_STATUS_COL,
            min_height=240,
        )
        c_box.addWidget(self._candidates_table, 1)

        box.addWidget(_FloatingCardHost(cand_card))
        box.addStretch(1)
        return page

    def _build_timetable_subpage(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(22, 10, 22, 22)
        box.setSpacing(12)

        # 上卡：大课时段与校历参数
        slot_card = make_glass_card(object_name="GlassCard", reveal=True, tone="primary", radius=12.0)
        s_box = QVBoxLayout(slot_card)
        s_box.setContentsMargins(18, 16, 18, 16)
        s_box.setSpacing(10)

        s_head = QHBoxLayout()
        s_head.setSpacing(8)
        s_head.addWidget(label("大课时段与避让参数", "H2"), 1)
        self._preset_slots_btn = button("填入常见大课时段", self._fill_preset_slots)
        self._save_config_btn = button("保存时段与参数", self._save_slot_config, "Primary")
        s_head.addWidget(self._preset_slots_btn)
        s_head.addWidget(self._save_config_btn)
        s_box.addLayout(s_head)

        cfg_row = QHBoxLayout()
        cfg_row.setSpacing(10)
        self._first_monday_enabled = QCheckBox("已设定首周周一")
        self._first_monday_enabled.toggled.connect(self._toggle_first_monday_input)
        cfg_row.addWidget(self._first_monday_enabled)

        self._first_monday_edit = ThemedDateEdit()
        self._first_monday_edit.setMinimumHeight(32)
        # 150 是像素审计下限，避免 100%/150% DPI 下末尾数字被右侧日历按钮压住
        self._first_monday_edit.setMinimumWidth(150)
        self._first_monday_edit.setDisplayFormat("yyyy-MM-dd")
        self._first_monday_edit.setDate(QDate.currentDate())
        self._first_monday_edit.setEnabled(False)
        style_calendar_popup(self._first_monday_edit)
        cfg_row.addWidget(self._first_monday_edit)

        cfg_row.addSpacing(12)
        cfg_row.addWidget(label("提前避让分钟数", "Muted"))
        self._lead_minutes_spin = QSpinBox()
        self._lead_minutes_spin.setRange(0, 1440)
        self._lead_minutes_spin.setSuffix(" 分钟")
        cfg_row.addWidget(self._lead_minutes_spin)
        cfg_row.addStretch(1)
        s_box.addLayout(cfg_row)

        self._slots_table = QTableWidget()
        _setup_table(
            self._slots_table,
            SLOT_COLUMNS,
            action_col=SLOT_ACTION_COL,
            stretch_col=SLOT_KEY_COL,
            min_height=180,
        )
        s_box.addWidget(self._slots_table)

        add_slot_row = QHBoxLayout()
        add_slot_row.setSpacing(8)
        add_slot_row.addWidget(label("新增时段", "Muted"))
        self._new_slot_key = QLineEdit()
        self._new_slot_key.setPlaceholderText("时段标识，如 第1-2节")
        self._new_slot_key.setMaxLength(32)
        add_slot_row.addWidget(self._new_slot_key, 1)
        add_slot_row.addWidget(label("开始", "Muted"))
        self._new_slot_start = QTimeEdit(QTime(8, 0))
        self._new_slot_start.setDisplayFormat("HH:mm")
        add_slot_row.addWidget(self._new_slot_start)
        add_slot_row.addWidget(label("结束", "Muted"))
        self._new_slot_end = QTimeEdit(QTime(9, 40))
        self._new_slot_end.setDisplayFormat("HH:mm")
        add_slot_row.addWidget(self._new_slot_end)
        self._add_slot_btn = button("添加时段", self._add_slot_item)
        add_slot_row.addWidget(self._add_slot_btn)
        s_box.addLayout(add_slot_row)

        box.addWidget(_FloatingCardHost(slot_card))

        # 下卡：班级课表与个人课表
        tt_card = make_glass_card(object_name="GlassCard", reveal=True, tone="secondary", radius=12.0)
        t_box = QVBoxLayout(tt_card)
        t_box.setContentsMargins(18, 16, 18, 16)
        t_box.setSpacing(10)

        t_head = QHBoxLayout()
        t_head.setSpacing(8)
        t_head.addWidget(label("班级与个人课表管理", "H2"), 1)
        self._import_tt_btn = button("导入课表（Excel/CSV）", self._open_import_dialog, "Primary")
        self._add_tt_btn = button("新增课表条目", self._add_timetable_entry)
        self._clear_tt_btn = button("清空当前课表", self._clear_current_timetable)
        t_head.addWidget(self._import_tt_btn)
        t_head.addWidget(self._add_tt_btn)
        t_head.addWidget(self._clear_tt_btn)
        t_box.addLayout(t_head)

        tt_scope_row = QHBoxLayout()
        tt_scope_row.setSpacing(8)
        tt_scope_row.addWidget(label("课表层级", "Muted"))
        self._tt_kind_combo = QComboBox()
        self._tt_kind_combo.addItem("班级课表", "class")
        self._tt_kind_combo.addItem("个人课表（优先级高于班级课表）", "personal")
        self._tt_kind_combo.currentIndexChanged.connect(self._populate_tt_targets)
        tt_scope_row.addWidget(self._tt_kind_combo)

        tt_scope_row.addWidget(label("适用对象", "Muted"))
        self._tt_target_combo = QComboBox()
        self._tt_target_combo.setMinimumWidth(220)
        self._tt_target_combo.currentIndexChanged.connect(self._render_timetable_rows)
        tt_scope_row.addWidget(self._tt_target_combo, 1)
        t_box.addLayout(tt_scope_row)

        self._tt_note = _wrap_label(
            label("判定优先级：学生单日例外 > 个人课表 > 班级课表。个人课表「明确无课」可覆盖班级课表，未录入时段沿用班级课表。", "Muted")
        )
        t_box.addWidget(self._tt_note)

        self._timetable_table = QTableWidget()
        _setup_table(
            self._timetable_table,
            TIMETABLE_COLUMNS,
            action_col=TT_ACTION_COL,
            stretch_col=TT_COURSE_COL,
            min_height=220,
        )
        t_box.addWidget(self._timetable_table, 1)

        box.addWidget(_FloatingCardHost(tt_card))
        box.addStretch(1)
        return page

    def _build_exceptions_subpage(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(22, 10, 22, 22)
        box.setSpacing(12)

        # 上卡：学生单日例外
        exc_card = make_glass_card(object_name="GlassCard", reveal=True, tone="amber", radius=12.0)
        e_box = QVBoxLayout(exc_card)
        e_box.setContentsMargins(18, 16, 18, 16)
        e_box.setSpacing(10)

        e_head = QHBoxLayout()
        e_head.setSpacing(8)
        e_head.addWidget(label("学生单日例外管理", "H2"), 1)
        self._add_exc_btn = button("新增单日例外", self._add_exception_entry, "Primary")
        e_head.addWidget(self._add_exc_btn)
        e_box.addLayout(e_head)

        e_sel_row = QHBoxLayout()
        e_sel_row.setSpacing(8)
        e_sel_row.addWidget(label("选择学生", "Muted"))
        self._exc_student_combo = QComboBox()
        self._exc_student_combo.setMinimumWidth(240)
        self._exc_student_combo.currentIndexChanged.connect(self._render_exception_rows)
        e_sel_row.addWidget(self._exc_student_combo, 1)
        e_box.addLayout(e_sel_row)

        self._exceptions_table = QTableWidget()
        _setup_table(
            self._exceptions_table,
            EXCEPTION_COLUMNS,
            action_col=EXC_ACTION_COL,
            stretch_col=EXC_COURSE_COL,
            min_height=210,
        )
        e_box.addWidget(self._exceptions_table, 1)
        box.addWidget(_FloatingCardHost(exc_card))

        # 下卡：长期停用池
        dis_card = make_glass_card(object_name="GlassCard", reveal=True, tone="primary", radius=12.0)
        p_box = QVBoxLayout(dis_card)
        p_box.setContentsMargins(18, 16, 18, 16)
        p_box.setSpacing(10)

        p_head = QHBoxLayout()
        p_head.setSpacing(8)
        p_head.addWidget(label("长期停用池（跨轮次保留，强制抽取亦跳过）", "H2"), 1)
        p_box.addLayout(p_head)

        p_add_row = QHBoxLayout()
        p_add_row.setSpacing(8)
        p_add_row.addWidget(label("在册学生", "Muted"))
        self._disable_student_combo = QComboBox()
        self._disable_student_combo.setMinimumWidth(240)
        p_add_row.addWidget(self._disable_student_combo, 1)
        self._disable_add_btn = button("加入停用池", self._on_add_disabled)
        p_add_row.addWidget(self._disable_add_btn)
        p_box.addLayout(p_add_row)

        self._disabled_table = QTableWidget()
        _setup_table(
            self._disabled_table,
            DISABLED_COLUMNS,
            action_col=DIS_ACTION_COL,
            stretch_col=DIS_CLASS_COL,
            min_height=200,
        )
        p_box.addWidget(self._disabled_table, 1)
        box.addWidget(_FloatingCardHost(dis_card))

        box.addStretch(1)
        return page

    # ---------------------------------------------------------------- 状态刷新
    def _apply_logged_out_state(self, reason: str = "") -> None:
        self._hero_dot.set_tone("muted")
        self._round_pill.setText("第 1 轮")
        self._eligible_pill.setText("可抽 0 / 0 人")
        self._winner_avatar.set_student("", active=False)
        self._winner_name_label.setText("未登录")
        self._winner_meta_label.setText(reason or "请先登录辅导员账号后再使用摇号与课表管理。")
        self._first_monday_banner.setVisible(False)
        self._draw_status.setText("")
        self._cand_summary_label.setText("当前未加载在册学生。")
        for widget in (
            self._draw_btn,
            self._withdraw_last_btn,
            self._next_round_btn,
            self._refresh_btn,
            self._preset_slots_btn,
            self._save_config_btn,
            self._add_slot_btn,
            self._import_tt_btn,
            self._add_tt_btn,
            self._clear_tt_btn,
            self._add_exc_btn,
            self._disable_add_btn,
        ):
            widget.setEnabled(False)
        _clear_table_widgets(self._events_table, EVENT_ACTION_COL)
        _clear_table_widgets(self._candidates_table, CAND_ACTION_COL)
        _clear_table_widgets(self._slots_table, SLOT_ACTION_COL)
        _clear_table_widgets(self._timetable_table, TT_ACTION_COL)
        _clear_table_widgets(self._exceptions_table, EXC_ACTION_COL)
        _clear_table_widgets(self._disabled_table, DIS_ACTION_COL)

    def reload(self) -> None:
        """从 StudentStore 与 LotteryService 重新读取最新唯一数据，刷新全部视图。"""
        if self._service is None or not self._username:
            self._apply_logged_out_state()
            return
        try:
            roster = StudentStore(store=self._store, username=self._username)
            rows = roster.rows(include_archived=False, strict=True, recover=False)
            self._student_map = {}
            for row in rows:
                bare = _bare_student_id(row.get("student_id"))
                if not bare:
                    continue
                sid = f"sid:{bare}"
                self._student_map[sid] = {
                    "sid": sid,
                    "bare": bare,
                    "name": str(row.get("name") or "").strip(),
                    "class_name": str(row.get("class_name") or "").strip(),
                }
            self._snapshot = self._service.snapshot()
            self._slot_draft = list(self._snapshot.slots)
        except (CryptoError, ValueError, OSError) as exc:
            self._apply_logged_out_state(f"读取摇号数据失败：{exc}")
            return

        self._hero_dot.set_tone("success")
        for widget in (
            self._refresh_btn,
            self._preset_slots_btn,
            self._save_config_btn,
            self._add_slot_btn,
            self._next_round_btn,
        ):
            widget.setEnabled(True)

        self._sync_class_filter_combo()
        self._sync_round_view_combo()
        self._sync_slot_config_widgets()
        self._populate_tt_targets()
        self._populate_student_combos()
        self._refresh_preview_only()
        self._render_round_events()
        self._render_slots_table()
        self._render_timetable_rows()
        self._render_exception_rows()
        self._render_disabled_table()
        self._refresh_winner_panel()

    def _student_display(self, sid: str) -> tuple[str, str, str]:
        info = self._student_map.get(sid)
        if info is not None:
            return info["bare"], info["name"] or "未填姓名", info["class_name"] or "未分班"
        # 历史轮中若学生已归档，尽量从只读主档查名称，避免误报。
        if self._username:
            try:
                roster = StudentStore(store=self._store, username=self._username)
                row = roster.get(sid, strict=False, recover=False)
                if row is not None:
                    return (
                        _display_sid(sid),
                        str(row.get("name") or "").strip() or "已归档学生",
                        str(row.get("class_name") or "").strip() or "已归档",
                    )
            except (CryptoError, OSError):
                pass
        return _display_sid(sid), "未知学生", "—"

    def _sync_class_filter_combo(self) -> None:
        current = self._draw_class_combo.currentData()
        classes = sorted(
            {
                info["class_name"]
                for info in self._student_map.values()
                if info["class_name"]
            }
        )
        with QSignalBlocker(self._draw_class_combo):
            self._draw_class_combo.clear()
            self._draw_class_combo.addItem("全部在册班级", None)
            for cls_name in classes:
                self._draw_class_combo.addItem(cls_name, cls_name)
            idx = self._draw_class_combo.findData(current)
            self._draw_class_combo.setCurrentIndex(idx if idx >= 0 else 0)

    def _sync_round_view_combo(self) -> None:
        if self._snapshot is None:
            return
        selected_num = self._round_view_combo.currentData()
        with QSignalBlocker(self._round_view_combo):
            self._round_view_combo.clear()
            cur = self._snapshot.current_round
            self._round_view_combo.addItem(f"当前第 {cur.number} 轮", cur.number)
            for item in reversed(self._snapshot.history):
                self._round_view_combo.addItem(f"历史第 {item.number} 轮", item.number)
            idx = self._round_view_combo.findData(selected_num)
            self._round_view_combo.setCurrentIndex(idx if idx >= 0 else 0)

    def _refresh_preview_only(self) -> None:
        if self._service is None or self._snapshot is None:
            return
        class_name = self._draw_class_combo.currentData()
        force = self._force_check.isChecked()
        try:
            self._preview = self._service.preview_candidates(
                at=self._now(),
                class_name=class_name,
                force=force,
            )
        except (CryptoError, ValueError, OSError) as exc:
            self._draw_status.setText(f"候选预览失败：{exc}")
            self._draw_btn.setEnabled(False)
            return

        preview = self._preview
        eligible_count = len(preview.eligible)
        total_count = len(preview.candidates)
        self._round_pill.setText(f"第 {preview.round_number} 轮")
        self._eligible_pill.setText(f"可抽 {eligible_count} / {total_count} 人")
        self._first_monday_banner.setVisible(preview.missing_first_monday)
        self._draw_btn.setEnabled(eligible_count > 0)

        counts = {
            "eligible": eligible_count,
            "in_class": sum(1 for c in preview.candidates if c.exclusion == "in_class"),
            "next_class": sum(1 for c in preview.candidates if c.exclusion == "next_class"),
            "drawn": sum(1 for c in preview.candidates if c.exclusion == "drawn"),
            "disabled": sum(1 for c in preview.candidates if c.exclusion == "disabled"),
        }
        self._cand_summary_label.setText(
            f"共 {total_count} 名在册带学号学生：可抽取 {counts['eligible']} 人，"
            f"正在上课 {counts['in_class']} 人，即将上课 {counts['next_class']} 人，"
            f"本轮已抽 {counts['drawn']} 人，停用 {counts['disabled']} 人。"
        )
        self._render_candidates_table(preview)

        # 同步最近一次抽签撤回按钮状态
        has_active_event = any(
            event.withdrawn_at is None for event in self._snapshot.current_round.events
        )
        self._withdraw_last_btn.setEnabled(has_active_event)

    def _refresh_winner_panel(self) -> None:
        if self._snapshot is None:
            return
        active_events = [
            ev for ev in self._snapshot.current_round.events if ev.withdrawn_at is None
        ]
        target_event: DrawEvent | None = None
        if self._last_drawn_event_id:
            for ev in active_events:
                if ev.event_id == self._last_drawn_event_id:
                    target_event = ev
                    break
        if target_event is None and active_events:
            target_event = active_events[-1]

        if target_event is None:
            self._winner_avatar.set_student("", active=False)
            self._winner_name_label.setText("等待抽签")
            eligible_n = len(self._preview.eligible) if self._preview else 0
            self._winner_meta_label.setText(
                f"当前第 {self._snapshot.current_round.number} 轮，共有 {eligible_n} 名可抽取学生。"
            )
            return

        bare, name, cls_name = self._student_display(target_event.student_id)
        mode_text = "强制抽取" if target_event.forced else "常规课表避让"
        stamp = target_event.drawn_at.strftime("%Y-%m-%d %H:%M:%S")
        self._winner_avatar.set_student(name, active=True)
        self._winner_name_label.setText(f"{name}（{bare}）")
        self._winner_meta_label.setText(f"班级：{cls_name}    方式：{mode_text}    时间：{stamp}")

    def _render_candidates_table(self, preview: CandidatePreview) -> None:
        _clear_table_widgets(self._candidates_table, CAND_ACTION_COL)
        rows = preview.candidates
        self._candidates_table.setRowCount(len(rows))
        for idx, cand in enumerate(rows):
            self._candidates_table.setItem(idx, CAND_ID_COL, _text_item(_display_sid(cand.student_id)))
            self._candidates_table.setItem(idx, CAND_NAME_COL, _text_item(cand.name or "—"))
            self._candidates_table.setItem(idx, CAND_CLASS_COL, _text_item(cand.class_name or "未分班"))
            status_text = _EXCLUSION_LABELS.get(cand.exclusion, str(cand.exclusion or ""))
            status_item = _text_item(status_text)
            if cand.exclusion is None:
                status_item.setForeground(QColor("#15803D"))
            elif cand.exclusion == "disabled":
                status_item.setForeground(QColor("#B91C1C"))
            elif cand.exclusion in ("in_class", "next_class"):
                status_item.setForeground(QColor("#B45309"))
            else:
                status_item.setForeground(QColor("#1D4ED8"))
            self._candidates_table.setItem(idx, CAND_STATUS_COL, status_item)

            is_disabled = cand.exclusion == "disabled"
            action_text = "恢复" if is_disabled else "停用"
            holder = _make_row_action(
                action_text,
                lambda sid=cand.student_id, target=(not is_disabled): self._toggle_disabled(sid, target),
                tooltip="移出停用池" if is_disabled else "加入长期停用池",
            )
            self._candidates_table.setCellWidget(idx, CAND_ACTION_COL, holder)

    def _render_round_events(self) -> None:
        _clear_table_widgets(self._events_table, EVENT_ACTION_COL)
        if self._snapshot is None:
            return
        selected_num = self._round_view_combo.currentData()
        cur = self._snapshot.current_round
        target_round: LotteryRound | None = cur if selected_num in (None, cur.number) else None
        is_current = target_round is not None
        if target_round is None:
            for item in self._snapshot.history:
                if item.number == selected_num:
                    target_round = item
                    break
        if target_round is None:
            return

        events = list(reversed(target_round.events))
        self._events_table.setRowCount(len(events))
        total = len(events)
        for idx, ev in enumerate(events):
            seq = total - idx
            bare, name, cls_name = self._student_display(ev.student_id)
            self._events_table.setItem(idx, EVENT_SEQ_COL, _text_item(str(seq)))
            self._events_table.setItem(idx, EVENT_ID_COL, _text_item(bare))
            self._events_table.setItem(idx, EVENT_NAME_COL, _text_item(name))
            self._events_table.setItem(idx, EVENT_CLASS_COL, _text_item(cls_name))
            self._events_table.setItem(
                idx,
                EVENT_TIME_COL,
                _text_item(ev.drawn_at.strftime("%m-%d %H:%M:%S")),
            )
            self._events_table.setItem(
                idx, EVENT_MODE_COL, _text_item("强制" if ev.forced else "常规")
            )
            if ev.withdrawn_at is not None:
                status_text = f"已撤回 ({ev.withdrawn_at.strftime('%H:%M')})"
            else:
                status_text = "有效"
            status_item = _text_item(status_text)
            if ev.withdrawn_at is not None:
                status_item.setForeground(QColor("#64748B"))
            else:
                status_item.setForeground(QColor("#15803D"))
            self._events_table.setItem(idx, EVENT_STATUS_COL, status_item)

            if is_current and ev.withdrawn_at is None:
                holder = _make_row_action(
                    "撤回",
                    lambda eid=ev.event_id: self._withdraw_event(eid),
                    tooltip="撤回本次抽签，保留审计并将该生放回本轮候选池",
                )
                self._events_table.setCellWidget(idx, EVENT_ACTION_COL, holder)
            else:
                self._events_table.setItem(idx, EVENT_ACTION_COL, _text_item("—"))

    def _sync_slot_config_widgets(self) -> None:
        if self._snapshot is None:
            return
        with QSignalBlocker(self._first_monday_enabled):
            has_monday = self._snapshot.first_monday is not None
            self._first_monday_enabled.setChecked(has_monday)
        self._first_monday_edit.setEnabled(has_monday)
        if self._snapshot.first_monday is not None:
            fm = self._snapshot.first_monday
            self._first_monday_edit.setDate(QDate(fm.year, fm.month, fm.day))
        with QSignalBlocker(self._lead_minutes_spin):
            self._lead_minutes_spin.setValue(self._snapshot.lead_minutes)

    def _toggle_first_monday_input(self, checked: bool) -> None:
        self._first_monday_edit.setEnabled(checked)

    def _render_slots_table(self) -> None:
        _clear_table_widgets(self._slots_table, SLOT_ACTION_COL)
        self._slots_table.setRowCount(len(self._slot_draft))
        for idx, slot in enumerate(self._slot_draft):
            self._slots_table.setItem(idx, SLOT_KEY_COL, _text_item(slot.key))
            self._slots_table.setItem(idx, SLOT_START_COL, _text_item(slot.start.strftime("%H:%M")))
            self._slots_table.setItem(idx, SLOT_END_COL, _text_item(slot.end.strftime("%H:%M")))
            holder = _make_row_action(
                "删除",
                lambda key=slot.key: self._remove_slot_item(key),
                tooltip="删除该大课时段（若已有课表引用需先清理课表）",
            )
            self._slots_table.setCellWidget(idx, SLOT_ACTION_COL, holder)

    def _populate_tt_targets(self) -> None:
        if self._snapshot is None:
            return
        kind = self._tt_kind_combo.currentData() or "class"
        prev_target = self._tt_target_combo.currentData()
        with QSignalBlocker(self._tt_target_combo):
            self._tt_target_combo.clear()
            if kind == "class":
                classes = sorted(
                    {
                        *(info["class_name"] for info in self._student_map.values() if info["class_name"]),
                        *self._snapshot.class_timetables.keys(),
                    }
                )
                for cls_name in classes:
                    self._tt_target_combo.addItem(cls_name, cls_name)
            else:
                students = sorted(
                    self._student_map.values(),
                    key=lambda item: (item["class_name"], item["bare"]),
                )
                for info in students:
                    cls_label = info["class_name"] or "未分班"
                    self._tt_target_combo.addItem(
                        f"{info['name'] or '未填姓名'} ({info['bare']} · {cls_label})",
                        info["sid"],
                    )
            idx = self._tt_target_combo.findData(prev_target)
            if idx >= 0:
                self._tt_target_combo.setCurrentIndex(idx)
            elif self._tt_target_combo.count() > 0:
                self._tt_target_combo.setCurrentIndex(0)
        has_target = self._tt_target_combo.count() > 0
        self._import_tt_btn.setEnabled(has_target)
        self._add_tt_btn.setEnabled(has_target)
        self._clear_tt_btn.setEnabled(has_target)
        self._render_timetable_rows()

    def _current_timetable_entries(self) -> tuple[TimetableKind, str, tuple[TimetableEntry, ...]]:
        kind: TimetableKind = self._tt_kind_combo.currentData() or "class"
        target = str(self._tt_target_combo.currentData() or "")
        if self._snapshot is None or not target:
            return kind, target, ()
        source = (
            self._snapshot.class_timetables
            if kind == "class"
            else self._snapshot.personal_timetables
        )
        return kind, target, source.get(target, ())

    def _render_timetable_rows(self) -> None:
        _clear_table_widgets(self._timetable_table, TT_ACTION_COL)
        kind, target, entries = self._current_timetable_entries()
        has_target = bool(target)
        self._import_tt_btn.setEnabled(has_target)
        self._add_tt_btn.setEnabled(has_target)
        self._clear_tt_btn.setEnabled(has_target and bool(entries))

        self._timetable_table.setRowCount(len(entries))
        for idx, entry in enumerate(entries):
            self._timetable_table.setItem(
                idx, TT_WEEKDAY_COL, _text_item(_WEEKDAY_LABELS.get(entry.weekday, str(entry.weekday)))
            )
            self._timetable_table.setItem(idx, TT_SLOT_COL, _text_item(entry.slot_key))
            status_item = _text_item("明确无课" if entry.no_class else "有课")
            status_item.setForeground(QColor("#15803D" if entry.no_class else "#1D4ED8"))
            self._timetable_table.setItem(idx, TT_STATUS_COL, status_item)
            self._timetable_table.setItem(
                idx,
                TT_COURSE_COL,
                _text_item(
                    entry.course or ("—" if entry.no_class else "未填课程名"),
                    align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                ),
            )
            self._timetable_table.setItem(idx, TT_WEEKS_COL, _text_item(_format_weeks(entry.weeks)))
            holder = _make_row_action(
                "删除",
                lambda k=kind, t=target, e=entry: self._remove_timetable_entry(k, t, e),
                tooltip="删除该课表记录",
            )
            self._timetable_table.setCellWidget(idx, TT_ACTION_COL, holder)

    def _populate_student_combos(self) -> None:
        if self._snapshot is None:
            return
        students = sorted(
            self._student_map.values(),
            key=lambda item: (item["class_name"], item["bare"]),
        )
        prev_exc = self._exc_student_combo.currentData()
        with QSignalBlocker(self._exc_student_combo):
            self._exc_student_combo.clear()
            for info in students:
                cls_label = info["class_name"] or "未分班"
                self._exc_student_combo.addItem(
                    f"{info['name'] or '未填姓名'} ({info['bare']} · {cls_label})",
                    info["sid"],
                )
            idx = self._exc_student_combo.findData(prev_exc)
            if idx >= 0:
                self._exc_student_combo.setCurrentIndex(idx)
            elif self._exc_student_combo.count() > 0:
                self._exc_student_combo.setCurrentIndex(0)
        self._add_exc_btn.setEnabled(self._exc_student_combo.count() > 0)

        prev_dis = self._disable_student_combo.currentData()
        disabled = self._snapshot.disabled_ids
        with QSignalBlocker(self._disable_student_combo):
            self._disable_student_combo.clear()
            for info in students:
                if info["sid"] in disabled:
                    continue
                cls_label = info["class_name"] or "未分班"
                self._disable_student_combo.addItem(
                    f"{info['name'] or '未填姓名'} ({info['bare']} · {cls_label})",
                    info["sid"],
                )
            idx2 = self._disable_student_combo.findData(prev_dis)
            if idx2 >= 0:
                self._disable_student_combo.setCurrentIndex(idx2)
            elif self._disable_student_combo.count() > 0:
                self._disable_student_combo.setCurrentIndex(0)
        self._disable_add_btn.setEnabled(self._disable_student_combo.count() > 0)

    def _render_exception_rows(self) -> None:
        _clear_table_widgets(self._exceptions_table, EXC_ACTION_COL)
        if self._snapshot is None:
            return
        sid = str(self._exc_student_combo.currentData() or "")
        rows = self._snapshot.exceptions.get(sid, ()) if sid else ()
        self._exceptions_table.setRowCount(len(rows))
        for idx, item in enumerate(rows):
            self._exceptions_table.setItem(idx, EXC_DAY_COL, _text_item(item.day.isoformat()))
            self._exceptions_table.setItem(idx, EXC_SLOT_COL, _text_item(item.slot_key))
            status_item = _text_item("明确无课" if item.no_class else "临时有课")
            status_item.setForeground(QColor("#15803D" if item.no_class else "#B45309"))
            self._exceptions_table.setItem(idx, EXC_STATUS_COL, status_item)
            self._exceptions_table.setItem(
                idx,
                EXC_COURSE_COL,
                _text_item(
                    item.course or ("—" if item.no_class else "临时上课"),
                    align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                ),
            )
            holder = _make_row_action(
                "删除",
                lambda target_sid=sid, exc_item=item: self._remove_exception_entry(target_sid, exc_item),
                tooltip="移除该单日例外",
            )
            self._exceptions_table.setCellWidget(idx, EXC_ACTION_COL, holder)

    def _render_disabled_table(self) -> None:
        _clear_table_widgets(self._disabled_table, DIS_ACTION_COL)
        if self._snapshot is None:
            return
        disabled_sids = sorted(self._snapshot.disabled_ids)
        self._disabled_table.setRowCount(len(disabled_sids))
        for idx, sid in enumerate(disabled_sids):
            bare, name, cls_name = self._student_display(sid)
            self._disabled_table.setItem(idx, DIS_ID_COL, _text_item(bare))
            self._disabled_table.setItem(idx, DIS_NAME_COL, _text_item(name))
            self._disabled_table.setItem(idx, DIS_CLASS_COL, _text_item(cls_name))
            holder = _make_row_action(
                "恢复",
                lambda target_sid=sid: self._toggle_disabled(target_sid, False),
                tooltip="将学生移出停用池并恢复参与后续摇号",
            )
            self._disabled_table.setCellWidget(idx, DIS_ACTION_COL, holder)

    # ---------------------------------------------------------------- 动作处理
    def draw_once(
        self,
        *,
        class_name: str | None = None,
        force: bool = False,
    ) -> DrawEvent | None:
        """执行一次原子抽签并刷新界面（供按钮及工作台卡片复用）。"""
        if self._service is None or self._snapshot is None:
            return None
        try:
            event = self._service.draw(
                at=self._now(),
                class_name=class_name,
                force=force,
                expected_round=self._snapshot.current_round.number,
            )
        except LotteryConflictError as exc:
            QMessageBox.warning(self, "轮次已变更", f"{exc}")
            self.reload()
            return None
        except NoEligibleStudentError as exc:
            QMessageBox.warning(self, "暂无可抽学生", str(exc))
            self.reload()
            return None
        except (CryptoError, ValueError, OSError) as exc:
            QMessageBox.warning(self, "抽签未完成", str(exc))
            return None

        self._last_drawn_sid = event.student_id
        self._last_drawn_event_id = event.event_id
        bare, name, _ = self._student_display(event.student_id)
        self._draw_status.setText(f"已抽中：{name}（{bare}）")
        self.reload()
        self.lottery_changed.emit()
        return event

    def _on_draw_clicked(self) -> None:
        class_name = self._draw_class_combo.currentData()
        force = self._force_check.isChecked()
        self.draw_once(class_name=class_name, force=force)

    def _on_withdraw_latest(self) -> None:
        if self._snapshot is None:
            return
        active = [ev for ev in self._snapshot.current_round.events if ev.withdrawn_at is None]
        if not active:
            return
        self._withdraw_event(active[-1].event_id)

    def _withdraw_event(self, event_id: str) -> None:
        if self._service is None:
            return
        try:
            changed = self._service.withdraw(event_id, at=self._now())
        except (CryptoError, ValueError, OSError) as exc:
            QMessageBox.warning(self, "撤回失败", str(exc))
            return
        if not changed:
            QMessageBox.information(self, "提示", "该抽签记录已撤回或不属于当前轮次。")
        else:
            self._draw_status.setText("已撤回本次抽签并保留审计记录，学生已放回本轮候选池。")
            if event_id == self._last_drawn_event_id:
                self._last_drawn_event_id = ""
                self._last_drawn_sid = ""
            self.lottery_changed.emit()
        self.reload()

    def _on_next_round(self) -> None:
        if self._service is None or self._snapshot is None:
            return
        current_num = self._snapshot.current_round.number
        answer = QMessageBox.question(
            self,
            "开启下一轮抽签",
            f"确定结束第 {current_num} 轮并开启第 {current_num + 1} 轮吗？\n"
            "当前轮记录将归档保存，长期停用池中的学生仍保持停用状态。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            new_round = self._service.next_round(expected_round=current_num, at=self._now())
        except LotteryConflictError as exc:
            QMessageBox.warning(self, "轮次冲突", str(exc))
            self.reload()
            return
        except (CryptoError, ValueError, OSError) as exc:
            QMessageBox.warning(self, "换轮失败", str(exc))
            return
        self._last_drawn_sid = ""
        self._last_drawn_event_id = ""
        self._draw_status.setText(f"已进入第 {new_round.number} 轮抽签。")
        self.reload()
        idx = self._round_view_combo.findData(new_round.number)
        if idx >= 0:
            self._round_view_combo.setCurrentIndex(idx)
        self.lottery_changed.emit()

    def _toggle_disabled(self, sid: str, disabled: bool) -> None:
        if self._service is None:
            return
        try:
            self._service.set_disabled(sid, disabled=disabled)
        except (CryptoError, ValueError, OSError) as exc:
            QMessageBox.warning(self, "操作失败", str(exc))
            return
        self.reload()
        self.lottery_changed.emit()

    def _on_add_disabled(self) -> None:
        sid = str(self._disable_student_combo.currentData() or "")
        if sid:
            self._toggle_disabled(sid, True)

    def _read_first_monday_input(self) -> date | None:
        if not self._first_monday_enabled.isChecked():
            return None
        qd = self._first_monday_edit.date()
        picked = date(qd.year(), qd.month(), qd.day())
        if picked.weekday() != 0:
            raise ValueError("首周开学日期须为周一，请重新选择或取消勾选。")
        return picked

    def _commit_slot_config(self, slots: tuple[TimeSlot, ...]) -> bool:
        if self._service is None:
            return False
        try:
            first_monday = self._read_first_monday_input()
            lead_minutes = int(self._lead_minutes_spin.value())
            self._service.configure(slots, first_monday=first_monday, lead_minutes=lead_minutes)
        except (ValueError, CryptoError, OSError) as exc:
            QMessageBox.warning(self, "时段或参数无效", str(exc))
            return False
        self.reload()
        self.lottery_changed.emit()
        return True

    def _save_slot_config(self) -> None:
        if self._commit_slot_config(tuple(self._slot_draft)):
            QMessageBox.information(self, "已保存", "大课时段与避让参数已更新。")

    def _fill_preset_slots(self) -> None:
        if self._slot_draft:
            answer = QMessageBox.question(
                self,
                "填入常见大课时段",
                "当前已有大课时段配置，确定替换为常见的 5 个大课时段吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self._commit_slot_config(DEFAULT_COMMON_SLOTS)

    def _add_slot_item(self) -> None:
        key = self._new_slot_key.text().strip()
        qs = self._new_slot_start.time()
        qe = self._new_slot_end.time()
        candidate = TimeSlot(
            key=key,
            start=time(qs.hour(), qs.minute()),
            end=time(qe.hour(), qe.minute()),
        )
        updated = (*self._slot_draft, candidate)
        if self._commit_slot_config(updated):
            self._new_slot_key.clear()

    def _remove_slot_item(self, key: str) -> None:
        updated = tuple(slot for slot in self._slot_draft if slot.key != key)
        self._commit_slot_config(updated)

    def _add_timetable_entry(self) -> None:
        if self._service is None or self._snapshot is None:
            return
        if not self._snapshot.slots:
            QMessageBox.warning(self, "缺少大课时段", "请先在上方添加至少一个大课时段。")
            return
        kind, target, current_entries = self._current_timetable_entries()
        if not target:
            QMessageBox.warning(self, "未选对象", "请先选择需要配置课表的班级或学生。")
            return
        dlg = _TimetableEntryDialog(self._snapshot.slots, self)
        try:
            if not dlg.exec() or dlg.entry is None:
                return
            updated = (*current_entries, dlg.entry)
            self._service.set_timetable(kind, target, updated)
        except (ValueError, CryptoError, OSError) as exc:
            QMessageBox.warning(self, "课表条目无效", str(exc))
            return
        finally:
            dlg.deleteLater()
        self.reload()
        self.lottery_changed.emit()

    def _remove_timetable_entry(self, kind: TimetableKind, target: str, entry: TimetableEntry) -> None:
        if self._service is None or self._snapshot is None:
            return
        source = (
            self._snapshot.class_timetables
            if kind == "class"
            else self._snapshot.personal_timetables
        )
        updated = tuple(row for row in source.get(target, ()) if row != entry)
        try:
            self._service.set_timetable(kind, target, updated)
        except (ValueError, CryptoError, OSError) as exc:
            QMessageBox.warning(self, "删除失败", str(exc))
            return
        self.reload()
        self.lottery_changed.emit()

    def _clear_current_timetable(self) -> None:
        if self._service is None:
            return
        kind, target, entries = self._current_timetable_entries()
        if not target or not entries:
            return
        target_label = self._tt_target_combo.currentText()
        answer = QMessageBox.question(
            self,
            "清空课表",
            f"确定清空「{target_label}」的全部 {len(entries)} 条课表记录吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self._service.set_timetable(kind, target, ())
        except (ValueError, CryptoError, OSError) as exc:
            QMessageBox.warning(self, "清空失败", str(exc))
            return
        self.reload()
        self.lottery_changed.emit()

    def _open_import_dialog(self) -> None:
        if self._service is None or self._snapshot is None:
            return
        if not self._snapshot.slots:
            QMessageBox.warning(self, "缺少大课时段", "导入课表前，请先配置大课时段。")
            return
        kind, target, _ = self._current_timetable_entries()
        if not target:
            QMessageBox.warning(self, "未选对象", "请先选择要导入课表的班级或学生。")
            return
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "选择课表文件",
            "",
            "课表文件 (*.xlsx *.xls *.csv)",
        )
        if not file_path:
            return
        dlg = TimetableImportDialog(
            self._service,
            Path(file_path),
            kind=kind,
            target=target,
            target_label=self._tt_target_combo.currentText(),
            parent=self,
        )
        try:
            if dlg.exec():
                self.reload()
                self.lottery_changed.emit()
        finally:
            dlg.deleteLater()

    def _add_exception_entry(self) -> None:
        if self._service is None or self._snapshot is None:
            return
        if not self._snapshot.slots:
            QMessageBox.warning(self, "缺少大课时段", "请先在「课表与时段」中配置大课时段。")
            return
        sid = str(self._exc_student_combo.currentData() or "")
        if not sid:
            return
        dlg = _StudentExceptionDialog(self._snapshot.slots, self)
        try:
            if not dlg.exec() or dlg.exception is None:
                return
            current = self._snapshot.exceptions.get(sid, ())
            self._service.set_exceptions(sid, (*current, dlg.exception))
        except (ValueError, CryptoError, OSError) as exc:
            QMessageBox.warning(self, "保存失败", str(exc))
            return
        finally:
            dlg.deleteLater()
        self.reload()
        self.lottery_changed.emit()

    def _remove_exception_entry(self, sid: str, item: StudentException) -> None:
        if self._service is None or self._snapshot is None:
            return
        current = self._snapshot.exceptions.get(sid, ())
        updated = tuple(row for row in current if row != item)
        try:
            self._service.set_exceptions(sid, updated)
        except (ValueError, CryptoError, OSError) as exc:
            QMessageBox.warning(self, "删除失败", str(exc))
            return
        self.reload()
        self.lottery_changed.emit()
