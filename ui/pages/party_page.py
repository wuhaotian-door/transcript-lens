"""党员发展页：五阶段统计卡 + 真实阶段名单 + 学生阶段维护。

★ **名单唯一真源是学生主档**：名单与统计只调用 :mod:`core.party` 的
  ``party_counts`` / ``load_party_roster`` / ``set_party_stage`` /
  ``clear_party_stage``，**不另立第二份名单**（AGENTS §37）。
  阶段写回走主档的应用级加密与审计（core.party 内部完成）。

★ 「学生主档」下拉只读 :class:`core.database.StudentStore` 的在册学生，
  用来把**尚未标记**的学生纳入某个阶段 —— 否则名单永远为空，无法开始标记。
  它只是候选来源，不缓存阶段名单。

★ 阶段顺序固定为 ``core.party.PARTY_STAGES``：
  团员 → 入党积极分子 → 发展对象 → 预备党员 → 中共党员。

★ 动效只用纯 QPainter + 共享低频时钟，页面隐藏即停；
  **不挂 QGraphicsOpacityEffect**（AGENTS §4b / §17）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.database import StudentStore
from core.party import (
    PARTY_STAGES,
    PARTY_UNMARKED,
    clear_party_stage,
    load_party_roster,
    party_counts,
    set_party_stage,
)
from ui.materials import BreathingIndicator, install_reveal, make_glass_card, make_page_hero
from ui.tokens import (
    CARD_GAP,
    COLOR_LINE_LIGHT,
    COLOR_PARTY_BADGE_BG,
    COLOR_PARTY_BADGE_TEXT,
    COLOR_WB_NEUTRAL_BORDER,
    COLOR_WB_NEUTRAL_DARK,
    COLOR_WB_NEUTRAL_MUTED,
    COLOR_WB_NEUTRAL_SURFACE,
    COLOR_WB_NEUTRAL_SURFACE_ALT,
    COLOR_WB_PRIMARY_DARK,
    PAGE_PAD,
    RADIUS_CARD,
    WORKBENCH_TONE_TOKENS,
)
from ui.widgets.profile_reading import profile_scroll
from ui.workbench_widgets import label

logger = logging.getLogger(__name__)

__all__ = ["PARTY_EMPTY_HINT", "PartyPage", "PartyStageSpec"]

#: 没有标记任何学生时的空状态提示。
PARTY_EMPTY_HINT = "还没有标记任何学生。在「学生主档」下拉里选择学生并设置发展阶段即可加入名单。"

#: 各阶段的培养说明（与 ``core.party.PARTY_STAGES`` 一一对应，按阶段查表）。
PARTY_STAGE_SUMMARIES: dict[str, str] = {
    "团员": "团支部在册，作为党员发展的起点",
    "入党积极分子": "经推优或支委会研究确定，落实培养联系人",
    "发展对象": "培养考察满一年以上，开展政审与集中培训",
    "预备党员": "支部大会讨论通过接收，进入一年预备考察期",
    "中共党员": "预备期满按期转正，纳入支部正式党员名册",
}

#: 五阶段卡片的视觉基调（顺序与 ``PARTY_STAGES`` 一致）。
_PARTY_STAGE_TONES: tuple[str, ...] = ("neutral", "primary", "secondary", "accent", "primary")


@dataclass(frozen=True)
class PartyStageSpec:
    """党员发展阶段的页面展示定义（名称仍以 core.party 为准）。"""

    key: str
    step: str
    title: str
    summary: str
    tone: str


def _stage_specs() -> tuple[PartyStageSpec, ...]:
    specs = []
    for index, stage in enumerate(PARTY_STAGES):
        specs.append(
            PartyStageSpec(
                key=f"{index + 1:02d}",
                step=f"{index + 1:02d}",
                title=stage,
                summary=PARTY_STAGE_SUMMARIES.get(stage, ""),
                tone=_PARTY_STAGE_TONES[index % len(_PARTY_STAGE_TONES)],
            )
        )
    return tuple(specs)


STAGE_SPECS: tuple[PartyStageSpec, ...] = _stage_specs()

#: 名单表中「阶段」列的列下标（唯一来源，不要手写 3）。
_STAGE_COLUMN = 3


class _PartyStageCellDelegate(QStyledItemDelegate):
    """阶段列自绘：红底金字。

    ★ 不能只靠 ``QTableWidgetItem.setBackground()``：``ui/styles.qss`` 里的
      ``QTableWidget::item`` 规则会让 QStyleSheetStyle 接管单元格绘制，
      item 的 BackgroundRole 刷子被吞 —— 实测阶段列渲染成白底 + 浅金字（D1）。
      这里直接在本列 delegate 里画深红底与浅金字，绕开 QSS 的绘制路径。
    """

    def paint(self, painter: QPainter, option, index) -> None:  # noqa: N802 - Qt API
        stage = str(index.data(Qt.ItemDataRole.DisplayRole) or "").strip()
        if not stage:
            super().paint(painter, option, index)
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        rect = QRectF(option.rect).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.fillRect(rect, QColor(COLOR_PARTY_BADGE_BG))
        font = QFont(option.font)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QPen(QColor(COLOR_PARTY_BADGE_TEXT)))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, stage)
        painter.restore()



def _format_stamp(value: str) -> str:
    """把 ``2026-11-30T13:20:00`` 显示成 ``2026-11-30 13:20``。"""
    text = (value or "").strip()
    if not text:
        return "—"
    return text.replace("T", " ")[:16]


class _PartyStageCard(QFrame):
    """单阶段统计卡：纯 QPainter 底板，可点击筛选名单，几何零变化。"""

    clicked = Signal(str)

    def __init__(self, spec: PartyStageSpec, *, is_last: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.spec = spec
        self._count = 0
        self._active = False
        self._hovered = False
        self._palette = WORKBENCH_TONE_TOKENS[spec.tone]

        self.setObjectName("PartyStageCard")
        self.setProperty("stageKey", spec.key)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(184)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setToolTip(f"点击筛选「{spec.title}」名单，再点一次回到全部名单")
        install_reveal(self, radius=RADIUS_CARD, tone=self._palette["reveal"])

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 18, 16, 16)
        layout.setSpacing(10)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)

        step_badge = QLabel(f"阶段 {spec.step}")
        step_badge.setObjectName("PartyStageStep")
        step_badge.setStyleSheet(
            f"background: {self._palette['bg']};"
            f"color: {self._palette['dark']};"
            f"border: 1px solid {self._palette['border']};"
            "border-radius: 6px;"
            "padding: 2px 8px;"
            "font-size: 11px;"
            "font-weight: 700;"
        )
        top_row.addWidget(step_badge, 0, Qt.AlignmentFlag.AlignLeft)
        top_row.addStretch(1)

        flow_mark = QLabel("★" if is_last else "→")
        flow_mark.setObjectName("PartyStageFlowMark")
        flow_mark.setStyleSheet(
            f"color: {self._palette['main']};"
            "font-size: 13px;"
            "font-weight: 700;"
            "background: transparent;"
        )
        top_row.addWidget(flow_mark, 0, Qt.AlignmentFlag.AlignRight)
        layout.addLayout(top_row)

        self._title_label = QLabel(spec.title)
        self._title_label.setObjectName("PartyStageTitle")
        self._title_label.setStyleSheet(
            f"color: {COLOR_WB_NEUTRAL_DARK};"
            "font-size: 15px;"
            "font-weight: 700;"
            "background: transparent;"
        )
        layout.addWidget(self._title_label)

        count_row = QHBoxLayout()
        count_row.setContentsMargins(0, 2, 0, 2)
        count_row.setSpacing(4)
        self._count_label = QLabel(str(self._count))
        self._count_label.setObjectName("PartyStageCount")
        self._count_label.setStyleSheet(
            f"color: {self._palette['dark']};"
            "font-size: 28px;"
            "font-weight: 700;"
            "background: transparent;"
        )
        count_unit = QLabel("人")
        count_unit.setObjectName("PartyStageUnit")
        count_unit.setStyleSheet(
            f"color: {COLOR_WB_NEUTRAL_MUTED};"
            "font-size: 12px;"
            "font-weight: 600;"
            "padding-bottom: 4px;"
            "background: transparent;"
        )
        count_row.addWidget(self._count_label, 0, Qt.AlignmentFlag.AlignBottom)
        count_row.addWidget(count_unit, 0, Qt.AlignmentFlag.AlignBottom)
        count_row.addStretch(1)
        layout.addLayout(count_row)

        divider = QFrame()
        divider.setFixedHeight(1)
        divider.setStyleSheet(f"background: {COLOR_LINE_LIGHT}; border: none;")
        layout.addWidget(divider)

        self._summary_label = QLabel(spec.summary)
        self._summary_label.setObjectName("PartyStageSummary")
        self._summary_label.setWordWrap(True)
        self._summary_label.setMinimumHeight(36)
        self._summary_label.setStyleSheet(
            f"color: {COLOR_WB_NEUTRAL_MUTED};"
            "font-size: 12px;"
            "background: transparent;"
        )
        layout.addWidget(self._summary_label)
        layout.addStretch(1)

    @property
    def count(self) -> int:
        return self._count

    @property
    def stage_title(self) -> str:
        return self.spec.title

    @property
    def active(self) -> bool:
        return self._active

    def set_count(self, count: int) -> None:
        value = max(0, int(count))
        if value != self._count:
            self._count = value
            self._count_label.setText(str(value))
            self.update()

    def set_active(self, active: bool) -> None:
        flag = bool(active)
        if flag != self._active:
            self._active = flag
            self.setProperty("tlStageActive", "true" if flag else "false")
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(self.spec.title)
        super().mouseReleaseEvent(event)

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
        rect = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)

        card_path = QPainterPath()
        card_path.addRoundedRect(rect, float(RADIUS_CARD), float(RADIUS_CARD))

        grad = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        grad.setColorAt(0.0, QColor(COLOR_WB_NEUTRAL_SURFACE))
        grad.setColorAt(1.0, QColor(COLOR_WB_NEUTRAL_SURFACE_ALT))
        painter.fillPath(card_path, grad)

        # 顶部细阶段标识条（裁切在圆角卡片内部，不引起布局抖动）
        painter.save()
        painter.setClipPath(card_path)
        bar_rect = QRectF(rect.left(), rect.top(), rect.width(), 3.5)
        painter.fillRect(bar_rect, QColor(self._palette["main"]))
        painter.restore()

        if self._active:
            painter.setPen(QPen(QColor(self._palette["main"]), 2.0))
        elif self._hovered:
            painter.setPen(QPen(QColor(self._palette["soft"]), 1.6))
        else:
            painter.setPen(QPen(QColor(COLOR_WB_NEUTRAL_BORDER), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(card_path)


class PartyPage(QWidget):
    """党员发展页：五阶段统计 + 真实名单 + 阶段维护。"""

    roster_changed = Signal()

    def __init__(self, store=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        #: CryptoStore 由主窗注入；本页不直接依赖存储实现（名单只经 core.party）。
        self._store = store
        self._username = ""
        self._members = []
        self._counts: dict[str, int] = {}
        self._active_stage = ""
        self._stage_cards: list[_PartyStageCard] = []
        #: 学生主档候选（只用于把未标记学生纳入阶段，不缓存名单）。
        self._students: list[dict] = []
        self._stage_by_sid: dict[str, str] = {}
        self._note_by_sid: dict[str, str] = {}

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

        # 2. 五阶段统计卡片
        stages_panel = make_glass_card()
        stages_panel.setObjectName("PartyStagesPanel")
        stages_box = QVBoxLayout(stages_panel)
        stages_box.setContentsMargins(20, 16, 20, 18)
        stages_box.setSpacing(14)

        stages_header = QHBoxLayout()
        stages_header.setSpacing(8)
        stages_header.addWidget(label("培养发展五阶段", "H3"))
        stages_header.addStretch(1)
        self._filter_note = QLabel("全部名单")
        self._filter_note.setObjectName("PartyFilterNote")
        self._filter_note.setStyleSheet(
            f"color: {COLOR_WB_PRIMARY_DARK};"
            "font-size: 12px;"
            "font-weight: 600;"
            "background: transparent;"
        )
        stages_header.addWidget(self._filter_note)
        stages_box.addLayout(stages_header)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        total_stages = len(STAGE_SPECS)
        for col, spec in enumerate(STAGE_SPECS):
            card = _PartyStageCard(spec, is_last=(col == total_stages - 1))
            card.clicked.connect(self._on_stage_clicked)
            self._stage_cards.append(card)
            grid.addWidget(card, 0, col)
            grid.setColumnStretch(col, 1)
        stages_box.addLayout(grid)
        root.addWidget(stages_panel)

        # 3. 阶段名单与维护
        roster_panel = make_glass_card()
        roster_panel.setObjectName("PartyRosterPanel")
        roster_box = QVBoxLayout(roster_panel)
        roster_box.setContentsMargins(20, 16, 20, 18)
        roster_box.setSpacing(12)

        roster_header = QHBoxLayout()
        roster_header.setSpacing(8)
        roster_header.addWidget(label("阶段名单", "H3"))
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

        # 未标记的学生不在名单表里，必须从学生主档选出来才能设置阶段。
        picker_row = QHBoxLayout()
        picker_row.setSpacing(8)
        picker_caption = QLabel("学生主档：")
        picker_caption.setObjectName("PartyStudentCaption")
        picker_caption.setStyleSheet(
            f"color: {COLOR_WB_NEUTRAL_MUTED};"
            "font-size: 12px;"
            "font-weight: 600;"
            "background: transparent;"
        )
        picker_row.addWidget(picker_caption)
        self._student_picker = QComboBox()
        self._student_picker.setObjectName("PartyStudentPicker")
        self._student_picker.setMinimumHeight(32)
        self._student_picker.setMinimumWidth(240)
        self._student_picker.setEnabled(False)
        self._student_picker.setToolTip("从学生主档选择学生，可把尚未标记的学生加入某个阶段")
        self._student_picker.currentIndexChanged.connect(self._on_student_picked)
        picker_row.addWidget(self._student_picker, 1)
        roster_box.addLayout(picker_row)

        self._table = QTableWidget(0, 5)
        self._table.setObjectName("PartyRosterTable")
        self._table.setHorizontalHeaderLabels(("学号", "姓名", "班级", "阶段", "更新时间"))
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setAlternatingRowColors(False)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(34)
        header = self._table.horizontalHeader()
        for column in range(4):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self._table.setMinimumHeight(236)
        self._table.setMaximumHeight(360)
        #: 阶段列自绘红底金字（QSS 的 QTableWidget::item 会吞掉 item 背景刷子）。
        self._stage_delegate = _PartyStageCellDelegate(self._table)
        self._table.setItemDelegateForColumn(_STAGE_COLUMN, self._stage_delegate)
        self._table.itemSelectionChanged.connect(self._on_selection_changed)
        roster_box.addWidget(self._table)

        self._empty_label = QLabel(PARTY_EMPTY_HINT)
        self._empty_label.setObjectName("PartyEmptyHint")
        self._empty_label.setWordWrap(True)
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_label.setMinimumHeight(96)
        self._empty_label.setStyleSheet(
            f"color: {COLOR_WB_NEUTRAL_MUTED};"
            "font-size: 13px;"
            "padding: 10px 24px;"
            "background: transparent;"
        )
        roster_box.addWidget(self._empty_label)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        stage_caption = QLabel("将当前学生设为：")
        stage_caption.setObjectName("PartyStageCaption")
        stage_caption.setStyleSheet(
            f"color: {COLOR_WB_NEUTRAL_MUTED};"
            "font-size: 12px;"
            "font-weight: 600;"
            "background: transparent;"
        )
        actions.addWidget(stage_caption)

        self._stage_select = QComboBox()
        self._stage_select.setObjectName("PartyStageSelect")
        self._stage_select.setMinimumHeight(32)
        self._stage_select.setMinimumWidth(150)
        for stage in PARTY_STAGES:
            self._stage_select.addItem(stage)
        self._stage_select.setEnabled(False)
        actions.addWidget(self._stage_select)

        self._save_button = QPushButton("保存阶段")
        self._save_button.setObjectName("Primary")
        self._save_button.setMinimumHeight(32)
        self._save_button.setEnabled(False)
        self._save_button.clicked.connect(self._save_stage)
        actions.addWidget(self._save_button)

        self._clear_button = QPushButton("清除标记")
        self._clear_button.setObjectName("Ghost")
        self._clear_button.setMinimumHeight(32)
        self._clear_button.setEnabled(False)
        self._clear_button.clicked.connect(self._clear_stage)
        actions.addWidget(self._clear_button)
        actions.addStretch(1)
        roster_box.addLayout(actions)

        self._status = QLabel("")
        self._status.setObjectName("PartyStatus")
        self._status.setWordWrap(True)
        self._status.setStyleSheet(
            f"color: {COLOR_WB_PRIMARY_DARK};"
            "font-size: 12px;"
            "font-weight: 600;"
            "background: transparent;"
        )
        roster_box.addWidget(self._status)
        root.addWidget(roster_panel)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(profile_scroll(surface))

        self.reload()

    # ---------------------------------------------------------------- 对外
    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        # 每次显示都从学生主档重读，绝不展示上一次的过期名单。
        if self._username:
            self.reload()

    @property
    def stage_cards(self) -> tuple[_PartyStageCard, ...]:
        """返回五阶段卡片列表（顺序与 core.party.PARTY_STAGES 一致）。"""
        return tuple(self._stage_cards)

    @property
    def members(self) -> tuple:
        """当前名单（已按统计卡筛选）。"""
        return tuple(self._members)

    @property
    def active_stage(self) -> str:
        return self._active_stage

    def set_user(self, username: str) -> None:
        self._username = username or ""
        self._active_stage = ""
        for card in self._stage_cards:
            card.set_active(False)
        self._status.setText("")
        self.reload()

    def reload(self) -> None:
        self._refresh_counts()
        self._refresh_student_picker()
        self._refresh_roster()

    # ---------------------------------------------------------------- 读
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
        for card, stage in zip(self._stage_cards, PARTY_STAGES):
            card.set_count(int(counts.get(stage, 0)))
        marked = sum(int(counts.get(stage, 0)) for stage in PARTY_STAGES)
        unmarked = int(counts.get(PARTY_UNMARKED, 0))
        if self._username:
            self._total_note.setText(
                f"在册 {marked + unmarked} 人 · 已标记 {marked} 人 · 未标记 {unmarked} 人"
            )
        else:
            self._total_note.setText("未登录")

    @staticmethod
    def _bare_sid(value: object) -> str:
        """把主档里的 ``sid:30001`` 归一成裸学号（与 core.party 的展示口径一致）。"""
        text = str(value or "").strip()
        return text[4:].strip() if text.startswith("sid:") else ""

    def _refresh_student_picker(self) -> None:
        """用学生主档填充候选人下拉；未标记学生靠它才能加入名单。"""
        rows: list[dict] = []
        if self._username:
            try:
                rows = StudentStore(store=self._store, username=self._username).rows(
                    include_archived=False
                )
            except Exception:  # noqa: BLE001 - 读不到主档只影响候选，不打断页面
                logger.warning("读取学生主档失败", exc_info=True)
                rows = []
        self._students = [row for row in rows if self._bare_sid(row.get("student_id"))]
        self._stage_by_sid = {
            self._bare_sid(row.get("student_id")): str(row.get("party_stage") or "")
            for row in self._students
        }
        self._note_by_sid = {
            self._bare_sid(row.get("student_id")): str(row.get("party_note") or "")
            for row in self._students
        }

        previous = str(self._student_picker.currentData() or "")
        blocked = self._student_picker.blockSignals(True)
        self._student_picker.clear()
        for row in self._students:
            sid = self._bare_sid(row.get("student_id"))
            name = str(row.get("name") or "").strip()
            klass = str(row.get("class_name") or "").strip()
            text = f"{sid} · {name}" if name else sid
            if klass:
                text += f"（{klass}）"
            self._student_picker.addItem(text, sid)
        if previous:
            index = self._student_picker.findData(previous)
            if index >= 0:
                self._student_picker.setCurrentIndex(index)
        self._student_picker.blockSignals(blocked)
        self._student_picker.setEnabled(bool(self._students))

        if not self._students:
            self._stage_select.setEnabled(False)
            self._save_button.setEnabled(False)
            self._clear_button.setEnabled(False)
            return
        self._on_student_picked()

    def _refresh_roster(self) -> None:
        members = []
        if self._username:
            try:
                members = load_party_roster(
                    self._store, self._username, stage=self._active_stage or None
                )
            except Exception:  # noqa: BLE001
                logger.warning("读取党员发展名单失败", exc_info=True)
                self._set_status("读取党员发展名单失败，请稍后重试。")
                members = []
        self._members = list(members)

        self._table.blockSignals(True)
        self._table.clearSelection()
        self._table.setRowCount(len(self._members))
        for row, member in enumerate(self._members):
            values = (
                member.student_id or "—",
                member.name or "—",
                member.class_name or "—",
                member.stage,
                _format_stamp(member.updated_at),
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if column == _STAGE_COLUMN:
                    cell.setForeground(QBrush(QColor(COLOR_PARTY_BADGE_TEXT)))
                    cell.setBackground(QBrush(QColor(COLOR_PARTY_BADGE_BG)))
                    font = QFont(cell.font())
                    font.setBold(True)
                    cell.setFont(font)
                self._table.setItem(row, column, cell)
        self._table.blockSignals(False)

        has_rows = bool(self._members)
        self._table.setVisible(has_rows)
        self._empty_label.setVisible(not has_rows)
        self._roster_count.setText(f"{len(self._members)} 人")
        self._filter_note.setText(
            f"仅看「{self._active_stage}」" if self._active_stage else "全部名单"
        )
        self._on_selection_changed()

    # ---------------------------------------------------------------- 交互
    def _on_stage_clicked(self, stage: str) -> None:
        self._active_stage = "" if self._active_stage == stage else stage
        for card in self._stage_cards:
            card.set_active(card.stage_title == self._active_stage)
        self._status.setText("")
        self._refresh_roster()

    def _on_student_picked(self, _index: int = -1) -> None:
        """下拉换人：清掉名单选中，避免"选中的行"和"当前学生"指向两个人。"""
        if self._table.selectedItems():
            self._table.clearSelection()
        self._apply_student_controls(str(self._student_picker.currentData() or ""))

    def _apply_student_controls(self, sid: str) -> None:
        stage = self._stage_by_sid.get(sid, "")
        self._stage_select.setEnabled(bool(sid))
        self._save_button.setEnabled(bool(sid))
        self._clear_button.setEnabled(bool(sid) and bool(stage))
        if sid:
            index = self._stage_select.findText(stage) if stage else -1
            self._stage_select.setCurrentIndex(index if index >= 0 else 0)

    def _current_sid(self) -> str:
        """当前操作对象：优先名单选中行，否则学生主档下拉。"""
        row = self._table.currentRow()
        if 0 <= row < len(self._members) and self._table.selectedItems():
            return self._members[row].student_id
        return str(self._student_picker.currentData() or "")

    def _on_selection_changed(self) -> None:
        row = self._table.currentRow()
        has_selection = 0 <= row < len(self._members) and bool(self._table.selectedItems())
        if not has_selection:
            self._apply_student_controls(str(self._student_picker.currentData() or ""))
            return
        sid = self._members[row].student_id
        self._apply_student_controls(sid)
        index = self._student_picker.findData(sid)
        if index >= 0 and index != self._student_picker.currentIndex():
            blocked = self._student_picker.blockSignals(True)
            self._student_picker.setCurrentIndex(index)
            self._student_picker.blockSignals(blocked)

    def _select_sid(self, student_id: str) -> None:
        for row, member in enumerate(self._members):
            if member.student_id == student_id:
                self._table.selectRow(row)
                return

    def _set_status(self, text: str) -> None:
        self._status.setText(text)

    def _save_stage(self) -> None:
        if not self._username:
            return
        sid = self._current_sid()
        if not sid:
            return
        target = self._stage_select.currentText()
        # 保留原有的阶段备注：core.party 的 note 默认是空串，直接传会把备注抹掉。
        note = self._note_by_sid.get(sid, "")
        try:
            set_party_stage(self._store, self._username, sid, target, note)
        except ValueError as error:
            QMessageBox.warning(self, "设置发展阶段", str(error))
            return
        except Exception:  # noqa: BLE001
            logger.exception("保存党员发展阶段失败")
            QMessageBox.warning(self, "设置发展阶段", "保存失败，请稍后重试。")
            return
        self.reload()
        self._select_sid(sid)
        self._set_status(f"已将 {self._student_label(sid)} 设为{target}。")
        self.roster_changed.emit()

    def _clear_stage(self) -> None:
        if not self._username:
            return
        sid = self._current_sid()
        if not sid:
            return
        answer = QMessageBox.question(
            self,
            "清除发展阶段",
            f"确定清除 {self._student_label(sid)} 的发展阶段标记吗？\n"
            "学生主档与成绩不受影响。",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            clear_party_stage(self._store, self._username, sid)
        except Exception:  # noqa: BLE001
            logger.exception("清除党员发展阶段失败")
            QMessageBox.warning(self, "清除发展阶段", "清除失败，请稍后重试。")
            return
        self.reload()
        self._set_status(f"已清除 {self._student_label(sid)} 的发展阶段标记。")
        self.roster_changed.emit()

    def _student_label(self, sid: str) -> str:
        for member in self._members:
            if member.student_id == sid and member.name:
                return member.name
        for row in self._students:
            if self._bare_sid(row.get("student_id")) == sid:
                return str(row.get("name") or "").strip() or sid
        return sid
