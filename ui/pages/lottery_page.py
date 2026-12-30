"""摇号选人页：课表避让抽签、轮次审计、大课时段、课表导入预览、单日例外与停用池。

★ 唯一名单源：所有候选人、个人课表、学生例外与停用池统一读取
  :class:`core.database.StudentStore` 与 :class:`core.lottery.LotteryService`，
  绝不在界面层维护第二份学生名单，全部以 ``sid:<学号>`` 为唯一键。
★ 材质与红线：卡片采用单层晨雾玻璃容器 + 纯 QPainter 投影宿主，严禁使用
  ``QGraphicsOpacityEffect``；无嵌套 ``reveal=True``；无 emoji 与 Markdown 记号。
"""

from __future__ import annotations

import logging
import math
import random
import re
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QDate, QElapsedTimer, QRectF, QSignalBlocker, Qt, QTime, QTimer, Signal
from PySide6.QtGui import (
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
from ui.materials import (
    BreathingIndicator,
    is_breathing_enabled,
    make_glass_card,
    make_page_hero,
    resume_breathing_clock,
    suspend_breathing_clock,
)
from ui.tokens import (
    COLOR_DANGER_TEXT,
    COLOR_INK_HEADING,
    COLOR_INK_MUTED,
    COLOR_INK_SUBTLE,
    COLOR_LINE_DARK,
    COLOR_PRIMARY,
    COLOR_PRIMARY_BORDER,
    COLOR_PRIMARY_LIGHT,
    COLOR_SURFACE,
    COLOR_WB_ACCENT_DARK,
    COLOR_WB_PRIMARY_DARK,
    COLOR_WB_SECONDARY_DARK,
)
from ui.widgets.date_input import ThemedDateEdit, style_calendar_popup
from ui.widgets.profile_reading import profile_scroll
from ui.workbench_widgets import button, label

logger = logging.getLogger(__name__)

__all__ = [
    "CANDIDATE_COLUMNS",
    "DEFAULT_COMMON_SLOTS",
    "DISABLED_COLUMNS",
    "DRAW_ANIM_DECEL_END_MS",
    "DRAW_ANIM_DURATION_MS",
    "DRAW_ANIM_FAST_END_MS",
    "DRAW_ANIM_INTRO_END_MS",
    "DRAW_ANIM_PEAK_END_MS",
    "DRAW_ANIM_PULSE_START_MS",
    "DRAW_ANIM_TICK_MS",
    "DRAW_CANVAS_MIN_HEIGHT",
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

#: 摇号过渡动画时间轴参数（毫秒，总长 1800ms）
DRAW_ANIM_DURATION_MS: int = 1800
DRAW_ANIM_TICK_MS: int = 16
DRAW_ANIM_INTRO_END_MS: int = 160
DRAW_ANIM_FAST_END_MS: int = 900
DRAW_ANIM_DECEL_END_MS: int = 1500
DRAW_ANIM_PEAK_END_MS: int = 1660
DRAW_ANIM_PULSE_START_MS: int = 1560
DRAW_CANVAS_MIN_HEIGHT: int = 156
_ROLL_FAST_STEPS: int = 10
_ROLL_DECEL_STEPS: int = 4
_ROLL_TOTAL_STEPS: int = _ROLL_FAST_STEPS + _ROLL_DECEL_STEPS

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
            shadow_color = QColor(COLOR_INK_HEADING)
            shadow_color.setAlpha(alpha)
            painter.setBrush(shadow_color)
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
            grad.setColorAt(0.0, QColor(COLOR_PRIMARY))
            grad.setColorAt(1.0, QColor(COLOR_WB_PRIMARY_DARK))
            border_color = QColor(COLOR_PRIMARY_BORDER)
        else:
            grad.setColorAt(0.0, QColor(COLOR_INK_SUBTLE))
            grad.setColorAt(1.0, QColor(COLOR_INK_MUTED))
            border_color = QColor(COLOR_LINE_DARK)
        border_color.setAlpha(210)

        path = QPainterPath()
        path.addEllipse(rect)
        painter.fillPath(path, grad)
        painter.setPen(QPen(border_color, 1.4))
        painter.drawEllipse(rect)

        font = QFont(self.font())
        font.setPixelSize(22)
        font.setWeight(QFont.Weight.Bold)
        painter.setFont(font)
        painter.setPen(QColor(COLOR_SURFACE))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._initial)


@dataclass(frozen=True)
class _RollCandidateItem:
    """摇号滚动画布中的单条候选展示项（按学号 sid 唯一标识）。"""

    student_id: str
    name: str
    class_name: str

    @property
    def bare_id(self) -> str:
        return _display_sid(self.student_id)


@dataclass(frozen=True)
class _RollFrameState:
    """摇号过渡动画单帧视觉状态快照。"""

    phase: str
    box_alpha: float
    box_scale_y: float
    track_position: float
    neighbor_alpha: float
    center_scale: float
    center_font_px: float
    sub_alpha: float
    pulse_progress: float | None
    pulse_spread_px: float
    pulse_alpha: float


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _ease_out_cubic(u: float) -> float:
    t = _clamp01(u)
    return 1.0 - (1.0 - t) ** 3


def _ease_out_quart(u: float) -> float:
    t = _clamp01(u)
    return 1.0 - (1.0 - t) ** 4


def _ease_out_back(u: float) -> float:
    t = _clamp01(u)
    c1 = 1.70158
    c3 = c1 + 1.0
    shifted = t - 1.0
    return 1.0 + c3 * (shifted ** 3) + c1 * (shifted ** 2)


def _compute_roll_frame_state(
    elapsed_ms: float,
    total_steps: int,
    *,
    single_candidate: bool,
) -> _RollFrameState:
    """根据当前流逝毫秒计算 1800ms 摇号动画各阶段精确视觉状态。"""
    t = max(0.0, min(float(DRAW_ANIM_DURATION_MS), float(elapsed_ms)))

    if t <= float(DRAW_ANIM_INTRO_END_MS):
        u = _clamp01(t / float(DRAW_ANIM_INTRO_END_MS))
        eased = _ease_out_cubic(u)
        return _RollFrameState(
            phase="intro",
            box_alpha=eased,
            box_scale_y=0.78 + 0.22 * eased,
            track_position=0.0,
            neighbor_alpha=0.0 if single_candidate else 0.32 * eased,
            center_scale=1.0,
            center_font_px=26.0,
            sub_alpha=0.0,
            pulse_progress=None,
            pulse_spread_px=0.0,
            pulse_alpha=0.0,
        )

    if t <= float(DRAW_ANIM_FAST_END_MS):
        span = float(DRAW_ANIM_FAST_END_MS - DRAW_ANIM_INTRO_END_MS)
        u = _clamp01((t - float(DRAW_ANIM_INTRO_END_MS)) / span)
        fast_steps = 0.0 if single_candidate else float(min(_ROLL_FAST_STEPS, total_steps))
        return _RollFrameState(
            phase="fast",
            box_alpha=1.0,
            box_scale_y=1.0,
            track_position=fast_steps * u,
            neighbor_alpha=0.0 if single_candidate else 0.32,
            center_scale=1.0,
            center_font_px=26.0,
            sub_alpha=0.0,
            pulse_progress=None,
            pulse_spread_px=0.0,
            pulse_alpha=0.0,
        )

    if t <= float(DRAW_ANIM_DECEL_END_MS):
        span = float(DRAW_ANIM_DECEL_END_MS - DRAW_ANIM_FAST_END_MS)
        u = _clamp01((t - float(DRAW_ANIM_FAST_END_MS)) / span)
        if single_candidate or total_steps <= 0:
            track_pos = 0.0
        else:
            fast_steps = float(min(_ROLL_FAST_STEPS, total_steps))
            decel_steps = float(max(0, total_steps - int(fast_steps)))
            # 以 OutQuart 为主平滑减速：初速衔接线性段约 66ms/人，末段延至 ~258ms/人
            decel_ratio = 0.58 * u + 0.42 * _ease_out_quart(u)
            track_pos = fast_steps + decel_steps * decel_ratio
        return _RollFrameState(
            phase="decel",
            box_alpha=1.0,
            box_scale_y=1.0,
            track_position=track_pos,
            neighbor_alpha=0.0 if single_candidate else 0.32,
            center_scale=1.0,
            center_font_px=26.0,
            sub_alpha=0.0,
            pulse_progress=None,
            pulse_spread_px=0.0,
            pulse_alpha=0.0,
        )

    # 1500ms ~ 1800ms：定格阶段（含 1560 ~ 1800ms 的 240ms 主色扩散脉冲）
    pulse_progress: float | None = None
    pulse_spread_px = 0.0
    pulse_alpha = 0.0
    if t >= float(DRAW_ANIM_PULSE_START_MS):
        pulse_span = float(DRAW_ANIM_DURATION_MS - DRAW_ANIM_PULSE_START_MS)
        pulse_u = _clamp01((t - float(DRAW_ANIM_PULSE_START_MS)) / pulse_span)
        pulse_progress = pulse_u
        pulse_spread_px = 6.0 * _ease_out_cubic(pulse_u)
        pulse_alpha = max(0.0, 1.0 - pulse_u)

    if t <= float(DRAW_ANIM_PEAK_END_MS):
        span = float(DRAW_ANIM_PEAK_END_MS - DRAW_ANIM_DECEL_END_MS)
        u = _clamp01((t - float(DRAW_ANIM_DECEL_END_MS)) / span)
        eased = _ease_out_cubic(u)
        return _RollFrameState(
            phase="lock_peak",
            box_alpha=1.0,
            box_scale_y=1.0,
            track_position=0.0 if single_candidate else float(total_steps),
            neighbor_alpha=0.0 if single_candidate else 0.32 * (1.0 - eased),
            center_scale=1.0 + 0.08 * eased,
            center_font_px=26.0 + 2.0 * eased,
            sub_alpha=eased,
            pulse_progress=pulse_progress,
            pulse_spread_px=pulse_spread_px,
            pulse_alpha=pulse_alpha,
        )

    span = float(DRAW_ANIM_DURATION_MS - DRAW_ANIM_PEAK_END_MS)
    u = _clamp01((t - float(DRAW_ANIM_PEAK_END_MS)) / span)
    back = _ease_out_back(u)
    return _RollFrameState(
        phase="settle",
        box_alpha=1.0,
        box_scale_y=1.0,
        track_position=0.0 if single_candidate else float(total_steps),
        neighbor_alpha=0.0,
        center_scale=1.08 - 0.08 * back,
        center_font_px=28.0,
        sub_alpha=1.0,
        pulse_progress=pulse_progress,
        pulse_spread_px=pulse_spread_px,
        pulse_alpha=pulse_alpha,
    )


def _build_roll_reel(
    winner: _RollCandidateItem,
    pool: list[_RollCandidateItem],
    *,
    rng: random.Random | None = None,
) -> tuple[list[_RollCandidateItem], bool]:
    """生成纵向滚动轨道序列；确保候选人按 sid 区分且相邻槽位不重复。"""
    unique_by_sid: dict[str, _RollCandidateItem] = {winner.student_id: winner}
    for item in pool:
        if item.student_id not in unique_by_sid:
            unique_by_sid[item.student_id] = item
    others = [item for sid, item in unique_by_sid.items() if sid != winner.student_id]
    if not others:
        return [winner], True

    chooser = rng if rng is not None else random.SystemRandom()
    all_candidates = [winner, *others]
    if len(all_candidates) == 2:
        other = others[0]
        return [
            winner if (_ROLL_TOTAL_STEPS - idx) % 2 == 0 else other
            for idx in range(_ROLL_TOTAL_STEPS + 1)
        ], False

    reel: list[_RollCandidateItem] = []
    for step in range(_ROLL_TOTAL_STEPS):
        prev_sid = reel[-1].student_id if reel else None
        # 目标槽位之前一个位置绝不与中签者相同，确保最后一步有明显切入感
        forbidden = {prev_sid} if prev_sid is not None else set()
        if step == _ROLL_TOTAL_STEPS - 1:
            forbidden.add(winner.student_id)
        choices = [item for item in all_candidates if item.student_id not in forbidden]
        if not choices:
            choices = others
        reel.append(chooser.choice(choices))
    reel.append(winner)
    return reel, False


class _LotteryRollCanvas(QWidget):
    """纯 QPainter 原位摇号滚动画布（零 QGraphicsOpacityEffect，零硬编码色值）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._reel: list[_RollCandidateItem] = []
        self._single_candidate: bool = False
        self._elapsed_ms: float = 0.0
        self._frame_state: _RollFrameState = _compute_roll_frame_state(0.0, 0, single_candidate=True)
        self.setMinimumHeight(DRAW_CANVAS_MIN_HEIGHT)
        self.setAccessibleName("摇号过程动画区域")

    @property
    def frame_state(self) -> _RollFrameState:
        return self._frame_state

    def start(self, reel: list[_RollCandidateItem], *, single_candidate: bool) -> None:
        self._reel = list(reel)
        self._single_candidate = bool(single_candidate or len(self._reel) <= 1)
        self.set_elapsed(0.0)

    def set_elapsed(self, elapsed_ms: float) -> None:
        self._elapsed_ms = max(0.0, float(elapsed_ms))
        total_steps = max(0, len(self._reel) - 1)
        self._frame_state = _compute_roll_frame_state(
            self._elapsed_ms,
            total_steps,
            single_candidate=self._single_candidate,
        )
        self.update()

    def reset(self) -> None:
        self._reel = []
        self._single_candidate = False
        self._elapsed_ms = 0.0
        self._frame_state = _compute_roll_frame_state(0.0, 0, single_candidate=True)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        width = float(self.width())
        height = float(self.height())
        if width <= 4.0 or height <= 4.0:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        state = self._frame_state
        locked = state.phase in ("lock_peak", "settle")

        # 顶部状态字
        header_font = QFont(self.font())
        header_font.setPixelSize(12)
        header_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(header_font)
        header_color = QColor(COLOR_WB_PRIMARY_DARK if locked else COLOR_INK_MUTED)
        header_color.setAlpha(int(round(255.0 * max(0.35, state.box_alpha))))
        painter.setPen(header_color)
        header_rect = QRectF(12.0, 6.0, max(20.0, width - 24.0), 18.0)
        painter.drawText(header_rect, Qt.AlignmentFlag.AlignCenter, "已定格" if locked else "正在抽取")

        clip_rect = QRectF(10.0, 24.0, max(40.0, width - 20.0), max(48.0, height - 34.0))
        cx = clip_rect.center().x()
        cy = clip_rect.top() + clip_rect.height() * 0.48

        max_box_w = max(140.0, width - 160.0) if width >= 300.0 else max(110.0, width - 24.0)
        box_w = min(320.0, max_box_w)
        base_box_h = 54.0 + 12.0 * state.sub_alpha
        box_h = base_box_h * state.box_scale_y
        box_rect = QRectF(cx - box_w * 0.5, cy - box_h * 0.5, box_w, box_h)

        # 扩散主色描边（1560 ~ 1800ms，向外扩散 6px 后消失）
        if state.pulse_progress is not None and state.pulse_alpha > 0.01:
            spread = state.pulse_spread_px
            pulse_rect = box_rect.adjusted(-spread, -spread, spread, spread)
            pulse_color = QColor(COLOR_PRIMARY)
            pulse_color.setAlpha(int(round(195.0 * state.pulse_alpha)))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(pulse_color, 2.0))
            painter.drawRoundedRect(pulse_rect, 12.0 + spread, 12.0 + spread)

        # 中心圆角高亮框
        fill_color = QColor(COLOR_PRIMARY_LIGHT)
        fill_color.setAlpha(int(round(255.0 * state.box_alpha)))
        border_color = QColor(COLOR_PRIMARY_BORDER)
        border_color.setAlpha(int(round(255.0 * state.box_alpha)))
        painter.setBrush(fill_color)
        painter.setPen(QPen(border_color, 1.4))
        painter.drawRoundedRect(box_rect, 12.0, 12.0)

        if not self._reel:
            return

        painter.save()
        painter.setClipRect(clip_rect)

        slot_pitch = 40.0
        center_pos = state.track_position
        start_idx = max(0, int(math.floor(center_pos)) - 2)
        end_idx = min(len(self._reel) - 1, int(math.ceil(center_pos)) + 2)
        text_max_w = max(40.0, box_w - 24.0)

        for idx in range(start_idx, end_idx + 1):
            item = self._reel[idx]
            delta = float(idx) - center_pos
            y_center = cy + delta * slot_pitch
            dist = abs(delta)
            t_focus = max(0.0, 1.0 - min(1.0, dist))

            if locked:
                is_target = idx == len(self._reel) - 1
                if not is_target and state.neighbor_alpha <= 0.005:
                    continue
                if is_target:
                    painter.save()
                    painter.translate(cx, cy)
                    painter.scale(state.center_scale, state.center_scale)

                    name_font = QFont(self.font())
                    name_font.setPixelSize(int(round(state.center_font_px)))
                    name_font.setWeight(QFont.Weight.DemiBold)
                    painter.setFont(name_font)
                    fm = QFontMetrics(name_font)
                    shown_name = fm.elidedText(
                        item.name or item.bare_id,
                        Qt.TextElideMode.ElideRight,
                        int(text_max_w),
                    )
                    name_color = QColor(COLOR_INK_HEADING)
                    painter.setPen(name_color)
                    name_shift = 9.0 * state.sub_alpha
                    name_rect = QRectF(-box_w * 0.5 + 10.0, -22.0 - name_shift, box_w - 20.0, 34.0)
                    painter.drawText(name_rect, Qt.AlignmentFlag.AlignCenter, shown_name)

                    if state.sub_alpha > 0.01:
                        sub_font = QFont(self.font())
                        sub_font.setPixelSize(12)
                        sub_font.setWeight(QFont.Weight.Normal)
                        painter.setFont(sub_font)
                        sub_fm = QFontMetrics(sub_font)
                        meta_text = f"{item.bare_id} · {item.class_name or '未分班'}"
                        shown_meta = sub_fm.elidedText(
                            meta_text,
                            Qt.TextElideMode.ElideRight,
                            int(text_max_w),
                        )
                        sub_color = QColor(COLOR_INK_MUTED)
                        sub_color.setAlpha(int(round(255.0 * state.sub_alpha)))
                        painter.setPen(sub_color)
                        sub_rect = QRectF(-box_w * 0.5 + 10.0, 8.0, box_w - 20.0, 20.0)
                        painter.drawText(sub_rect, Qt.AlignmentFlag.AlignCenter, shown_meta)

                    painter.restore()
                    continue

                alpha_f = state.neighbor_alpha
                font_px = 16.0
                weight = QFont.Weight.Normal
            else:
                alpha_f = state.neighbor_alpha + (1.0 - state.neighbor_alpha) * (t_focus ** 1.4)
                alpha_f *= state.box_alpha
                font_px = 16.0 + (state.center_font_px - 16.0) * t_focus
                weight = QFont.Weight.DemiBold if t_focus >= 0.5 else QFont.Weight.Normal

            alpha_int = int(round(255.0 * _clamp01(alpha_f)))
            if alpha_int <= 1:
                continue

            item_font = QFont(self.font())
            item_font.setPixelSize(max(12, int(round(font_px))))
            item_font.setWeight(weight)
            painter.setFont(item_font)
            fm = QFontMetrics(item_font)
            shown = fm.elidedText(
                item.name or item.bare_id,
                Qt.TextElideMode.ElideRight,
                int(text_max_w),
            )
            txt_color = QColor(COLOR_INK_HEADING)
            txt_color.setAlpha(alpha_int)
            painter.setPen(txt_color)
            item_rect = QRectF(cx - box_w * 0.5 + 10.0, y_center - 18.0, box_w - 20.0, 36.0)
            painter.drawText(item_rect, Qt.AlignmentFlag.AlignCenter, shown)

        painter.restore()


def _release_clock_hold(hold_ref: list[bool]) -> None:
    """成对释放动画持有的呼吸时钟暂停计数，避免跨销毁周期误用 self。"""
    if hold_ref and hold_ref[0]:
        hold_ref[0] = False
        resume_breathing_clock()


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
        self._preview_failed: bool = False
        self._student_map: dict[str, dict[str, str]] = {}
        self._slot_draft: list[TimeSlot] = []
        self._last_drawn_sid: str = ""
        self._last_drawn_event_id: str = ""
        self._clock_override: Callable[[], datetime] | None = None
        self._draw_anim_active: bool = False
        self._draw_anim_duration_ms: int = DRAW_ANIM_DURATION_MS
        self._draw_anim_pending_event: DrawEvent | None = None
        self._draw_anim_elapsed = QElapsedTimer()
        self._draw_anim_timer = QTimer(self)
        self._draw_anim_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._draw_anim_timer.setInterval(DRAW_ANIM_TICK_MS)
        self._draw_anim_timer.timeout.connect(self._on_draw_anim_tick)
        self._anim_clock_hold: list[bool] = [False]

        self._build()
        hold_ref = self._anim_clock_hold
        self.destroyed.connect(lambda _obj=None, ref=hold_ref: _release_clock_hold(ref))
        self._apply_logged_out_state()

    def is_draw_animating(self) -> bool:
        """当前是否正在播放摇号选人过渡动画。"""
        return bool(self._draw_anim_active)

    def set_user(self, username: str) -> None:
        self._finish_draw_animation(commit_refresh=False)
        self._username = (username or "").strip()
        self._last_drawn_sid = ""
        self._last_drawn_event_id = ""
        if not self._username:
            self._service = None
            self._snapshot = None
            self._preview = None
            self._preview_failed = False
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
        if index != 0 and self._draw_anim_active:
            self._finish_draw_animation(commit_refresh=True)
        self._sub_stack.setCurrentIndex(index)
        if 0 <= index < len(self._sub_buttons):
            self._sub_buttons[index].setChecked(True)

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().hideEvent(event)
        if self._draw_anim_active:
            self._finish_draw_animation(commit_refresh=True)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._draw_anim_active:
            self._finish_draw_animation(commit_refresh=False)
        super().closeEvent(event)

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
        result_panel.setMinimumHeight(DRAW_CANVAS_MIN_HEIGHT)
        panel_box = QVBoxLayout(result_panel)
        panel_box.setContentsMargins(0, 0, 0, 0)
        panel_box.setSpacing(0)

        self._result_stack = QStackedWidget()
        self._result_static_page = QWidget()
        r_row = QHBoxLayout(self._result_static_page)
        r_row.setContentsMargins(16, 14, 16, 14)
        r_row.setSpacing(14)
        self._winner_avatar = _LotteryAvatarBadge()
        r_row.addWidget(self._winner_avatar, 0, Qt.AlignmentFlag.AlignVCenter)
        r_col = QVBoxLayout()
        r_col.setSpacing(4)
        r_col.addStretch(1)
        self._winner_name_label = _wrap_label(label("等待抽签", "LotteryWinnerName"))
        self._winner_meta_label = _wrap_label(label("确认范围与课表避让条件后，点击左侧开始抽签。", "Muted"))
        r_col.addWidget(self._winner_name_label)
        r_col.addWidget(self._winner_meta_label)
        r_col.addStretch(1)
        r_row.addLayout(r_col, 1)

        self._roll_canvas = _LotteryRollCanvas()
        self._result_stack.addWidget(self._result_static_page)
        self._result_stack.addWidget(self._roll_canvas)
        self._result_stack.setCurrentWidget(self._result_static_page)
        panel_box.addWidget(self._result_stack)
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
        self._finish_draw_animation(commit_refresh=False)
        self._preview = None
        self._preview_failed = False
        self._roll_canvas.reset()
        self._result_stack.setCurrentWidget(self._result_static_page)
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
        if self._draw_anim_active:
            pending = self._draw_anim_pending_event
            self._finish_draw_animation(commit_refresh=False)
            if pending is not None:
                self._last_drawn_sid = pending.student_id
                self._last_drawn_event_id = pending.event_id
                bare, name, _ = self._student_display(pending.student_id)
                self._draw_status.setText(f"已抽中：{name}（{bare}）")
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
        has_active_event = any(
            event.withdrawn_at is None for event in self._snapshot.current_round.events
        )
        self._round_pill.setText(f"第 {self._snapshot.current_round.number} 轮")
        try:
            self._preview = self._service.preview_candidates(
                at=self._now(),
                class_name=class_name,
                force=force,
            )
        except (CryptoError, ValueError, OSError) as exc:
            self._preview = None
            self._preview_failed = True
            self._eligible_pill.setText("可抽人数待刷新")
            self._first_monday_banner.setVisible(False)
            self._cand_summary_label.setText(
                f"候选状态刷新失败：{exc}，请点击「刷新状态」重试。"
            )
            _clear_table_widgets(self._candidates_table, CAND_ACTION_COL)
            self._draw_status.setText(f"候选预览失败：{exc}")
            self._draw_btn.setEnabled(False)
            self._withdraw_last_btn.setEnabled(has_active_event)
            return

        was_failed = self._preview_failed
        self._preview_failed = False
        if was_failed and self._draw_status.text().startswith("候选预览失败："):
            self._draw_status.setText("")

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
            if self._preview_failed:
                self._winner_meta_label.setText(
                    f"当前第 {self._snapshot.current_round.number} 轮，候选状态刷新失败，请点击「刷新状态」重试。"
                )
            else:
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
                status_item.setForeground(QColor(COLOR_WB_SECONDARY_DARK))
            elif cand.exclusion == "disabled":
                status_item.setForeground(QColor(COLOR_DANGER_TEXT))
            elif cand.exclusion in ("in_class", "next_class"):
                status_item.setForeground(QColor(COLOR_WB_ACCENT_DARK))
            else:
                status_item.setForeground(QColor(COLOR_WB_PRIMARY_DARK))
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
                status_item.setForeground(QColor(COLOR_INK_MUTED))
            else:
                status_item.setForeground(QColor(COLOR_WB_SECONDARY_DARK))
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
            status_item.setForeground(
                QColor(COLOR_WB_SECONDARY_DARK if entry.no_class else COLOR_WB_PRIMARY_DARK)
            )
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
            status_item.setForeground(
                QColor(COLOR_WB_SECONDARY_DARK if item.no_class else COLOR_WB_ACCENT_DARK)
            )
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
    def _acquire_anim_clock_suspend(self) -> None:
        if not self._anim_clock_hold[0]:
            self._anim_clock_hold[0] = True
            suspend_breathing_clock()

    def _release_anim_clock_suspend(self) -> None:
        _release_clock_hold(self._anim_clock_hold)

    def _set_draw_controls_locked(self, locked: bool) -> None:
        if locked:
            for widget in (
                self._draw_btn,
                self._draw_class_combo,
                self._force_check,
                self._withdraw_last_btn,
                self._next_round_btn,
                self._refresh_btn,
            ):
                widget.setEnabled(False)
        else:
            self._draw_class_combo.setEnabled(True)
            self._force_check.setEnabled(True)
            self._refresh_btn.setEnabled(True)
            self._next_round_btn.setEnabled(self._service is not None)

    def _build_animation_reel(
        self,
        event: DrawEvent,
        display_preview: CandidatePreview | None,
    ) -> tuple[list[_RollCandidateItem], bool]:
        bare, name, cls_name = self._student_display(event.student_id)
        winner_item = _RollCandidateItem(
            student_id=event.student_id,
            name=name or bare,
            class_name=cls_name,
        )
        if display_preview is None:
            return [winner_item], True

        eligible_items: list[_RollCandidateItem] = []
        all_items: list[_RollCandidateItem] = []
        for cand in display_preview.candidates:
            item = _RollCandidateItem(
                student_id=cand.student_id,
                name=(cand.name or "").strip() or _display_sid(cand.student_id),
                class_name=(cand.class_name or "").strip() or "未分班",
            )
            if cand.student_id == event.student_id:
                winner_item = item
            all_items.append(item)
            # 展示预览可能在 draw() 落盘后读取，本次刚中签学生仍计入本轮陪跑可抽池
            if cand.exclusion is None or cand.student_id == event.student_id:
                eligible_items.append(item)

        if len(eligible_items) >= 2:
            pool = eligible_items
        elif len(all_items) >= 2:
            pool = all_items
        else:
            pool = [winner_item]
        return _build_roll_reel(winner_item, pool)

    def _read_animation_preview(
        self,
        *,
        at: datetime,
        class_name: str | None,
        force: bool,
    ) -> CandidatePreview | None:
        """获取动画陪跑所需的只读候选预览；失败时安全降级为单卡展示。"""
        if self._service is None:
            return None
        try:
            return self._service.preview_candidates(
                at=at,
                class_name=class_name,
                force=force,
            )
        except (CryptoError, ValueError, OSError) as exc:
            logger.debug("抽签动画候选预览降级为单卡模式: %s", exc)
            return None

    def _start_draw_animation(
        self,
        event: DrawEvent,
        display_preview: CandidatePreview | None,
    ) -> None:
        self._draw_anim_active = True
        self._draw_anim_pending_event = event
        self._set_draw_controls_locked(True)
        self._draw_status.setText("正在随机抽取候选学生…")
        # 遮罩底层静态卡片文本，防止切换前后闪现未定格结果
        self._winner_avatar.set_student("", active=False)
        self._winner_name_label.setText("正在抽取")
        self._winner_meta_label.setText("请稍候，即将揭晓本次抽签结果。")

        reel, single_candidate = self._build_animation_reel(event, display_preview)
        self._roll_canvas.start(reel, single_candidate=single_candidate)
        self._result_stack.setCurrentWidget(self._roll_canvas)
        self._acquire_anim_clock_suspend()
        self._draw_anim_elapsed.restart()
        self._draw_anim_timer.start()

    def _on_draw_anim_tick(self) -> None:
        if not self._draw_anim_active:
            self._draw_anim_timer.stop()
            return
        elapsed = float(self._draw_anim_elapsed.elapsed())
        self._roll_canvas.set_elapsed(elapsed)
        if elapsed >= float(self._draw_anim_duration_ms):
            self._finish_draw_animation(commit_refresh=True)

    def _commit_draw_result(self, event: DrawEvent) -> None:
        self._last_drawn_sid = event.student_id
        self._last_drawn_event_id = event.event_id
        self.reload()
        if self._preview is not None and not self._preview_failed:
            bare, name, _ = self._student_display(event.student_id)
            self._draw_status.setText(f"已抽中：{name}（{bare}）")
        self.lottery_changed.emit()

    def _finish_draw_animation(self, *, commit_refresh: bool) -> None:
        was_active = self._draw_anim_active
        self._draw_anim_active = False
        self._draw_anim_timer.stop()
        self._release_anim_clock_suspend()

        event = self._draw_anim_pending_event
        self._draw_anim_pending_event = None
        if not was_active:
            return

        self._roll_canvas.reset()
        self._result_stack.setCurrentWidget(self._result_static_page)
        self._set_draw_controls_locked(False)

        if commit_refresh and event is not None and self._service is not None:
            self._commit_draw_result(event)

    def draw_once(
        self,
        *,
        class_name: str | None = None,
        force: bool = False,
        animate: bool = True,
    ) -> DrawEvent | None:
        """执行一次原子抽签并按需播放过渡动画（供按钮及工作台卡片复用）。"""
        if self._draw_anim_active:
            return None
        if self._service is None or self._snapshot is None:
            return None
        now = self._now()
        try:
            event = self._service.draw(
                at=now,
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

        if animate and is_breathing_enabled():
            display_preview = self._read_animation_preview(
                at=now,
                class_name=class_name,
                force=force,
            )
            self._start_draw_animation(event, display_preview)
            return event

        self._commit_draw_result(event)
        return event

    def _on_draw_clicked(self) -> None:
        if self._draw_anim_active:
            return
        class_name = self._draw_class_combo.currentData()
        force = self._force_check.isChecked()
        self.draw_once(class_name=class_name, force=force)

    def _on_withdraw_latest(self) -> None:
        if self._draw_anim_active or self._snapshot is None:
            return
        active = [ev for ev in self._snapshot.current_round.events if ev.withdrawn_at is None]
        if not active:
            return
        self._withdraw_event(active[-1].event_id)

    def _withdraw_event(self, event_id: str) -> None:
        if self._draw_anim_active or self._service is None:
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
        if self._draw_anim_active or self._service is None or self._snapshot is None:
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
        if self._draw_anim_active or self._service is None:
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
