"""党建批量粘贴组织架构与层级确认弹窗（v2.2.0 F2）。

职责边界：
* 复用 :func:`core.party_branch_parser.parse_branch_text` 离线解析多级组织文本；
* 不直接读写数据库或加密库，提交动作全部通过构造参数 ``on_submit`` 回调钩子交给调用方；
* 歧义项（``ambiguous=True``）默认不勾选，且在用户人工确认前禁止误勾；
* 回调抛异常时保留全部粘贴文本、人工确认状态、勾选状态与迁入选项，支持就地重试；
* 全程零 ``QGraphicsOpacityEffect`` / ``QGraphicsDropShadowEffect``，样式完全取自 :mod:`ui.tokens`。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Sequence

from PySide6.QtCore import QEvent, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics, QGuiApplication
from shiboken6 import isValid
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.party import LegacyPartyRecord
from core.party_branch_parser import BranchDraft, parse_branch_text
from ui.materials import BreathingIndicator, make_glass_card, make_page_hero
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
    COLOR_WB_PRIMARY_DARK,
    COLOR_WB_SECONDARY_BG,
    COLOR_WB_SECONDARY_BORDER,
    COLOR_WB_SECONDARY_DARK,
    CONTROL_H_SM,
    FONT_BASE,
    FONT_LG,
    FONT_MD,
    FONT_SM,
    FONT_XS,
    RADIUS_CARD,
    RADIUS_CTRL,
)

__all__ = [
    "ACTION_COLUMN",
    "COLUMN_TITLES",
    "LEGACY_COLUMN_TITLES",
    "NAME_COLUMN",
    "ORG_PATH_COLUMN",
    "PartyBranchImportDialog",
    "SELECT_COLUMN",
    "STATUS_COLUMN",
]

#: 预览列表列标题（唯一来源，索引全部由此推导）
COLUMN_TITLES: tuple[str, ...] = ("选择", "支部名称", "所属上级路径", "状态与说明", "操作")
SELECT_COLUMN: int = COLUMN_TITLES.index("选择")
NAME_COLUMN: int = COLUMN_TITLES.index("支部名称")
ORG_PATH_COLUMN: int = COLUMN_TITLES.index("所属上级路径")
STATUS_COLUMN: int = COLUMN_TITLES.index("状态与说明")
ACTION_COLUMN: int = COLUMN_TITLES.index("操作")

#: 旧版待迁入明细表列标题（唯一来源）
LEGACY_COLUMN_TITLES: tuple[str, ...] = ("姓名", "学号", "阶段", "学年", "状态说明")
_LEGACY_NAME_COL: int = LEGACY_COLUMN_TITLES.index("姓名")
_LEGACY_SID_COL: int = LEGACY_COLUMN_TITLES.index("学号")
_LEGACY_STAGE_COL: int = LEGACY_COLUMN_TITLES.index("阶段")
_LEGACY_YEAR_COL: int = LEGACY_COLUMN_TITLES.index("学年")
_LEGACY_STATE_COL: int = LEGACY_COLUMN_TITLES.index("状态说明")

_DEFAULT_DIALOG_SIZE = (980, 620)
_MIN_DIALOG_SIZE = (780, 520)
_DEFAULT_SPLITTER_SIZES = (320, 610)
_DEFAULT_DEBOUNCE_MS = 180
_MIN_ROW_HEIGHT = 44
_SELECT_COL_WIDTH = 60
_NAME_COL_WIDTH = 136
_STATUS_COL_WIDTH = 188
_ACTION_COL_WIDTH = 104

_SAMPLE_ORG_TEXT = (
    "信息科学与技术学院党委\n"
    "├── 本科生党总支\n"
    "│   ├── 计算机本科生第一党支部\n"
    "│   └── 计算机本科生第二党支部\n"
    "├── 研究生党总支\n"
    "│   └── 智能计算研究生党支部\n"
    "└── 教工联合党支部\n"
)


@dataclass
class _DraftEntry:
    """预览表内一条支部草稿的交互状态。"""

    draft: BranchDraft
    manual_confirmed: bool
    checked: bool


def _dialog_stylesheet() -> str:
    """基于 ui.tokens 生成局部弹窗样式（零硬编码 hex，兼容独立弹窗测试）。"""
    return (
        f"QDialog#PartyBranchImportDialog {{"
        f"  background: {COLOR_PAGE_BG};"
        f"  color: {COLOR_INK};"
        f"}}"
        f"QLabel#ImportHeroTitle {{"
        f"  color: {COLOR_INK_HEADING};"
        f"  font-size: {FONT_LG}px;"
        f"  font-weight: 700;"
        f"}}"
        f"QLabel#ImportHeroSub {{"
        f"  color: {COLOR_INK_MUTED};"
        f"  font-size: {FONT_SM}px;"
        f"}}"
        f"QLabel#ImportSectionTitle {{"
        f"  color: {COLOR_INK_HEADING};"
        f"  font-size: {FONT_MD}px;"
        f"  font-weight: 700;"
        f"}}"
        f"QLabel#ImportHintLabel {{"
        f"  color: {COLOR_INK_MUTED};"
        f"  font-size: {FONT_SM}px;"
        f"}}"
        f"QLabel#ImportCountPill {{"
        f"  color: {COLOR_WB_PRIMARY_DARK};"
        f"  background: {COLOR_PRIMARY_LIGHT};"
        f"  border: 1px solid {COLOR_PRIMARY_BORDER};"
        f"  border-radius: {RADIUS_CARD}px;"
        f"  padding: 3px 10px;"
        f"  font-size: {FONT_SM}px;"
        f"  font-weight: 700;"
        f"}}"
        f"QLabel#ImportSummaryBar {{"
        f"  color: {COLOR_INK_MUTED};"
        f"  font-size: {FONT_SM}px;"
        f"}}"
        f"QPlainTextEdit#PartyPasteEdit {{"
        f"  background: {COLOR_SURFACE};"
        f"  color: {COLOR_INK};"
        f"  border: 1px solid {COLOR_LINE_DARK};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"  padding: 10px;"
        f"  font-size: {FONT_BASE}px;"
        f"  selection-background-color: {COLOR_PRIMARY};"
        f"  selection-color: {COLOR_SURFACE};"
        f"}}"
        f"QPlainTextEdit#PartyPasteEdit:focus {{"
        f"  border-color: {COLOR_PRIMARY};"
        f"}}"
        f"QSplitter#PartyImportSplitter::handle:horizontal {{"
        f"  background: {COLOR_LINE};"
        f"  border-radius: 2px;"
        f"  margin: 6px 3px;"
        f"}}"
        f"QSplitter#PartyImportSplitter::handle:horizontal:hover {{"
        f"  background: {COLOR_LINE_DARK};"
        f"}}"
        f"QTableWidget#PartyDraftTable {{"
        f"  background: {COLOR_SURFACE};"
        f"  alternate-background-color: {COLOR_SURFACE_ALT};"
        f"  border: 1px solid {COLOR_GLASS_BORDER};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"  gridline-color: {COLOR_LINE};"
        f"  selection-background-color: {COLOR_PRIMARY_LIGHT};"
        f"  selection-color: {COLOR_INK_HEADING};"
        f"  outline: none;"
        f"}}"
        f"QTableWidget#PartyDraftTable QHeaderView::section {{"
        f"  background: {COLOR_SURFACE_ALT};"
        f"  color: {COLOR_INK_HEADING};"
        f"  border: none;"
        f"  border-right: 1px solid {COLOR_LINE};"
        f"  border-bottom: 1px solid {COLOR_LINE_DARK};"
        f"  padding: 7px 8px;"
        f"  font-size: {FONT_SM}px;"
        f"  font-weight: 700;"
        f"}}"
        f"QFrame#LegacyMigratePanel {{"
        f"  background: {COLOR_SURFACE_ALT};"
        f"  border: 1px solid {COLOR_GLASS_BORDER};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"}}"
        f"QLabel#LegacyMigrateLabel {{"
        f"  color: {COLOR_INK_HEADING};"
        f"  font-size: {FONT_BASE}px;"
        f"  font-weight: 600;"
        f"}}"
        f"QLabel#LegacyDetailHint {{"
        f"  color: {COLOR_INK_MUTED};"
        f"  font-size: {FONT_XS}px;"
        f"}}"
        f"QTableWidget#PartyLegacyDetailTable {{"
        f"  background: {COLOR_SURFACE};"
        f"  alternate-background-color: {COLOR_SURFACE_ALT};"
        f"  border: 1px solid {COLOR_LINE};"
        f"  border-radius: 6px;"
        f"  gridline-color: {COLOR_LINE};"
        f"  outline: none;"
        f"  font-size: {FONT_SM}px;"
        f"}}"
        f"QTableWidget#PartyLegacyDetailTable QHeaderView::section {{"
        f"  background: {COLOR_SURFACE_ALT};"
        f"  color: {COLOR_INK_HEADING};"
        f"  border: none;"
        f"  border-right: 1px solid {COLOR_LINE};"
        f"  border-bottom: 1px solid {COLOR_LINE_DARK};"
        f"  padding: 4px 6px;"
        f"  font-size: {FONT_XS}px;"
        f"  font-weight: 700;"
        f"}}"
        f"QComboBox#LegacyMigrateCombo {{"
        f"  background: {COLOR_SURFACE};"
        f"  color: {COLOR_INK};"
        f"  border: 1px solid {COLOR_LINE_DARK};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"  padding: 5px 10px;"
        f"  font-size: {FONT_BASE}px;"
        f"}}"
        f"QComboBox#LegacyMigrateCombo:focus {{"
        f"  border-color: {COLOR_PRIMARY};"
        f"}}"
        f"QFrame#ImportErrorBanner {{"
        f"  background: {COLOR_PARTY_TIMELINE_BADGE_BG};"
        f"  border: 1px solid {COLOR_PARTY_TIMELINE_BADGE_BORDER};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"}}"
        f"QLabel#ImportErrorText {{"
        f"  color: {COLOR_DANGER_TEXT};"
        f"  font-size: {FONT_SM}px;"
        f"  font-weight: 600;"
        f"}}"
        f"QLabel#DraftStatusTagNormal {{"
        f"  background: {COLOR_WB_SECONDARY_BG};"
        f"  color: {COLOR_WB_SECONDARY_DARK};"
        f"  border: 1px solid {COLOR_WB_SECONDARY_BORDER};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"  padding: 2px 8px;"
        f"  font-size: {FONT_XS}px;"
        f"  font-weight: 700;"
        f"}}"
        f"QLabel#DraftStatusTagPending {{"
        f"  background: {COLOR_WB_ACCENT_BG};"
        f"  color: {COLOR_WB_ACCENT_DARK};"
        f"  border: 1px solid {COLOR_WB_ACCENT_BORDER};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"  padding: 2px 8px;"
        f"  font-size: {FONT_XS}px;"
        f"  font-weight: 700;"
        f"}}"
        f"QLabel#DraftStatusTagConfirmed {{"
        f"  background: {COLOR_PRIMARY_LIGHT};"
        f"  color: {COLOR_WB_PRIMARY_DARK};"
        f"  border: 1px solid {COLOR_PRIMARY_BORDER};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"  padding: 2px 8px;"
        f"  font-size: {FONT_XS}px;"
        f"  font-weight: 700;"
        f"}}"
        f"QLabel#DraftReasonText {{"
        f"  color: {COLOR_WB_ACCENT_DARK};"
        f"  font-size: {FONT_XS}px;"
        f"}}"
        f"QLabel#DraftConfirmedNote {{"
        f"  color: {COLOR_INK_MUTED};"
        f"  font-size: {FONT_XS}px;"
        f"}}"
        f"QPushButton#RowConfirmBtn {{"
        f"  background: {COLOR_WB_ACCENT_BG};"
        f"  color: {COLOR_WB_ACCENT_DARK};"
        f"  border: 1px solid {COLOR_WB_ACCENT_BORDER};"
        f"  border-radius: 6px;"
        f"  padding: 4px 10px;"
        f"  font-size: {FONT_XS}px;"
        f"  font-weight: 700;"
        f"}}"
        f"QPushButton#RowConfirmBtn:hover {{"
        f"  background: {COLOR_WB_ACCENT_BORDER};"
        f"}}"
        f"QPushButton#RowRevokeBtn {{"
        f"  background: {COLOR_SURFACE};"
        f"  color: {COLOR_INK_MUTED};"
        f"  border: 1px solid {COLOR_LINE_DARK};"
        f"  border-radius: 6px;"
        f"  padding: 4px 10px;"
        f"  font-size: {FONT_XS}px;"
        f"  font-weight: 600;"
        f"}}"
        f"QPushButton#RowRevokeBtn:hover {{"
        f"  background: {COLOR_PARTY_TIMELINE_BADGE_BG};"
        f"  color: {COLOR_PARTY_TIMELINE_BADGE_TEXT};"
        f"  border-color: {COLOR_PARTY_TIMELINE_BADGE_BORDER};"
        f"}}"
        f"QPushButton#Primary {{"
        f"  background: {COLOR_PRIMARY};"
        f"  color: {COLOR_SURFACE};"
        f"  border: 1px solid {COLOR_PRIMARY};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"  padding: 6px 16px;"
        f"  font-size: {FONT_BASE}px;"
        f"  font-weight: 700;"
        f"}}"
        f"QPushButton#Primary:hover {{ background: {COLOR_PRIMARY_HOVER}; }}"
        f"QPushButton#Primary:pressed {{ background: {COLOR_PRIMARY_PRESSED}; }}"
        f"QPushButton#Ghost {{"
        f"  background: {COLOR_SURFACE};"
        f"  color: {COLOR_INK};"
        f"  border: 1px solid {COLOR_LINE_DARK};"
        f"  border-radius: {RADIUS_CTRL}px;"
        f"  padding: 6px 14px;"
        f"  font-size: {FONT_BASE}px;"
        f"}}"
        f"QPushButton#Ghost:hover {{"
        f"  background: {COLOR_PRIMARY_LIGHT};"
        f"  border-color: {COLOR_PRIMARY};"
        f"  color: {COLOR_WB_PRIMARY_DARK};"
        f"}}"
        f"QPushButton#CompactGhost {{"
        f"  background: {COLOR_SURFACE};"
        f"  color: {COLOR_INK};"
        f"  border: 1px solid {COLOR_LINE_DARK};"
        f"  border-radius: 6px;"
        f"  padding: 4px 10px;"
        f"  font-size: {FONT_SM}px;"
        f"}}"
        f"QPushButton#CompactGhost:hover {{"
        f"  background: {COLOR_PRIMARY_LIGHT};"
        f"  border-color: {COLOR_PRIMARY};"
        f"  color: {COLOR_WB_PRIMARY_DARK};"
        f"}}"
    )


def _initial_dialog_size(parent: QWidget | None) -> QSize:
    """计算初始尺寸：默认 980×620，在 150% DPI 或小屏下不超出可用屏幕范围。"""
    width, height = _DEFAULT_DIALOG_SIZE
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
            if avail.width() >= _MIN_DIALOG_SIZE[0]:
                width = min(width, max(_MIN_DIALOG_SIZE[0], avail.width() - 32))
            if avail.height() >= _MIN_DIALOG_SIZE[1]:
                height = min(height, max(_MIN_DIALOG_SIZE[1], avail.height() - 32))
        except Exception:  # noqa: BLE001
            pass
    return QSize(width, height)


def _normalize_existing_branches(
    existing_branches: Sequence[tuple[str, str]],
) -> tuple[tuple[str, str], ...]:
    items: list[tuple[str, str]] = []
    seen_ids: set[str] = set()
    for pair in existing_branches:
        if not isinstance(pair, (tuple, list)) or len(pair) < 2:
            continue
        branch_id = str(pair[0] or "").strip()
        branch_label = str(pair[1] or "").strip() or branch_id
        if not branch_id or branch_id in seen_ids:
            continue
        seen_ids.add(branch_id)
        items.append((branch_id, branch_label))
    return tuple(items)


def _make_plain_label(
    text: str = "",
    object_name: str = "",
    *,
    word_wrap: bool = False,
) -> QLabel:
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(word_wrap)
    if object_name:
        widget.setObjectName(object_name)
    return widget


class PartyBranchImportDialog(QDialog):
    """党建批量粘贴组织架构与层级确认弹窗。"""

    submitted = Signal(list, str)

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        has_legacy_data: bool = False,
        legacy_count: int = 0,
        legacy_records: Sequence[LegacyPartyRecord] | None = None,
        existing_branches: Sequence[tuple[str, str]] = (),
        on_submit: Callable[[list[BranchDraft], str], Any] | None = None,
        initial_text: str = "",
        debounce_ms: int = _DEFAULT_DEBOUNCE_MS,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("PartyBranchImportDialog")
        self.setWindowTitle("批量导入党支部")
        self.setModal(True)
        self.setMinimumSize(*_MIN_DIALOG_SIZE)
        self.resize(_initial_dialog_size(parent))
        self.setStyleSheet(_dialog_stylesheet())

        if legacy_records is not None:
            self._legacy_records: tuple[LegacyPartyRecord, ...] = tuple(legacy_records)
            self._legacy_count = len(self._legacy_records)
            self._has_legacy_data = bool(self._legacy_records)
            self._legacy_migratable_count = sum(
                1 for r in self._legacy_records if not bool(getattr(r, "missing_sid", False))
            )
            self._legacy_missing_sid_count = self._legacy_count - self._legacy_migratable_count
        else:
            self._legacy_records = ()
            self._has_legacy_data = bool(has_legacy_data)
            self._legacy_count = max(0, int(legacy_count))
            self._legacy_migratable_count = self._legacy_count
            self._legacy_missing_sid_count = 0
        self._existing_branches = _normalize_existing_branches(existing_branches)
        self._on_submit = on_submit
        self._debounce_ms = max(0, int(debounce_ms))

        self._entries: list[_DraftEntry] = []
        self._row_checkboxes: list[QCheckBox] = []
        self._row_tag_labels: list[QLabel] = []
        self._row_confirm_buttons: list[QPushButton | None] = []
        self._row_status_labels: list[QLabel | None] = []
        self._last_parsed_text: str | None = None
        self._parse_error: str = ""
        self._confirmed_result: list[BranchDraft] = []
        self._migrate_result: str = ""

        self._parse_timer = QTimer(self)
        self._parse_timer.setSingleShot(True)
        self._parse_timer.setInterval(self._debounce_ms)
        self._parse_timer.timeout.connect(self._parse_source)

        self._build_ui()
        self._refresh_legacy_combo()
        self._update_summary()

        if initial_text:
            self.set_raw_text(initial_text, parse_now=True)

    # ------------------------------------------------------------------ 界面构建
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(CARD_INNER_GAP)

        # 1. 顶部引导区（晨雾呼吸页头）
        hero = make_page_hero(object_name="ImportHero")
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(16, 12, 16, 12)
        hero_layout.setSpacing(10)

        hero_text_col = QVBoxLayout()
        hero_text_col.setSpacing(3)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        self._hero_dot = BreathingIndicator("primary", size=10, parent=hero)
        title_row.addWidget(self._hero_dot)
        title_row.addWidget(_make_plain_label("批量导入党支部", "ImportHeroTitle"))
        title_row.addStretch(1)
        hero_text_col.addLayout(title_row)

        hero_sub = _make_plain_label(
            "粘贴学校或学院党组织架构文本，自动识别基层党支部并标出层级待确认项；"
            "党委与党总支仅作为上级路径标签，不单独建为支部。",
            "ImportHeroSub",
            word_wrap=True,
        )
        hero_text_col.addWidget(hero_sub)
        hero_layout.addLayout(hero_text_col, 1)

        self._count_pill = _make_plain_label("待导入 0 个支部", "ImportCountPill")
        self._count_pill.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        hero_layout.addWidget(self._count_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(hero)

        # 2. 中部左右分栏：左 = 粘贴文本，右 = 解析预览表
        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.setObjectName("PartyImportSplitter")
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(6)

        left_card = self._build_input_card()
        right_card = self._build_preview_card()
        splitter.addWidget(left_card)
        splitter.addWidget(right_card)
        splitter.setStretchFactor(0, 35)
        splitter.setStretchFactor(1, 65)
        splitter.setSizes(list(_DEFAULT_SPLITTER_SIZES))
        splitter.splitterMoved.connect(lambda *_: self._sync_table_layout())
        self._splitter = splitter
        root.addWidget(splitter, 1)

        # 3. 历史迁入区（仅当 has_legacy_data=True 时展示；若传入 legacy_records 则直接展示明细表）
        self._legacy_panel = QFrame(self)
        self._legacy_panel.setObjectName("LegacyMigratePanel")
        legacy_outer = QVBoxLayout(self._legacy_panel)
        legacy_outer.setContentsMargins(14, 10, 14, 10)
        legacy_outer.setSpacing(8)

        legacy_layout = QHBoxLayout()
        legacy_layout.setContentsMargins(0, 0, 0, 0)
        legacy_layout.setSpacing(10)

        self._legacy_label = _make_plain_label(
            self._legacy_title_text(),
            "LegacyMigrateLabel",
        )
        legacy_layout.addWidget(self._legacy_label)

        self._legacy_combo = QComboBox(self._legacy_panel)
        self._legacy_combo.setObjectName("LegacyMigrateCombo")
        self._legacy_combo.setAccessibleName("历史党建记录迁入目标")
        self._legacy_combo.setMinimumHeight(CONTROL_H_SM)
        self._legacy_combo.setMinimumContentsLength(18)
        self._legacy_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._legacy_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._legacy_combo.currentIndexChanged.connect(self._on_legacy_combo_changed)
        legacy_layout.addWidget(self._legacy_combo, 1)
        legacy_outer.addLayout(legacy_layout)

        self._legacy_detail_hint = _make_plain_label("", "LegacyDetailHint", word_wrap=True)
        self._legacy_detail_hint.setVisible(False)
        legacy_outer.addWidget(self._legacy_detail_hint)

        self._legacy_detail_table = QTableWidget(0, len(LEGACY_COLUMN_TITLES), self._legacy_panel)
        self._legacy_detail_table.setObjectName("PartyLegacyDetailTable")
        self._legacy_detail_table.setHorizontalHeaderLabels(list(LEGACY_COLUMN_TITLES))
        self._legacy_detail_table.setAlternatingRowColors(True)
        self._legacy_detail_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._legacy_detail_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._legacy_detail_table.verticalHeader().setVisible(False)
        self._legacy_detail_table.verticalHeader().setDefaultSectionSize(28)
        legacy_header = self._legacy_detail_table.horizontalHeader()
        legacy_header.setMinimumHeight(28)
        legacy_header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._legacy_detail_table.setColumnWidth(_LEGACY_NAME_COL, 100)
        self._legacy_detail_table.setColumnWidth(_LEGACY_SID_COL, 110)
        self._legacy_detail_table.setColumnWidth(_LEGACY_STAGE_COL, 118)
        self._legacy_detail_table.setColumnWidth(_LEGACY_YEAR_COL, 98)
        legacy_header.setSectionResizeMode(_LEGACY_NAME_COL, QHeaderView.ResizeMode.Interactive)
        legacy_header.setSectionResizeMode(_LEGACY_SID_COL, QHeaderView.ResizeMode.Interactive)
        legacy_header.setSectionResizeMode(_LEGACY_STAGE_COL, QHeaderView.ResizeMode.Interactive)
        legacy_header.setSectionResizeMode(_LEGACY_YEAR_COL, QHeaderView.ResizeMode.Interactive)
        legacy_header.setSectionResizeMode(_LEGACY_STATE_COL, QHeaderView.ResizeMode.Stretch)
        self._populate_legacy_detail_table()
        legacy_outer.addWidget(self._legacy_detail_table)

        self._legacy_panel.setVisible(self._has_legacy_data)
        root.addWidget(self._legacy_panel)

        # 4. 错误与状态提示横幅（默认隐藏；提交失败或解析异常时明确展示，不关窗）
        self._error_banner = QFrame(self)
        self._error_banner.setObjectName("ImportErrorBanner")
        error_layout = QHBoxLayout(self._error_banner)
        error_layout.setContentsMargins(12, 8, 12, 8)
        self._error_label = _make_plain_label("", "ImportErrorText", word_wrap=True)
        error_layout.addWidget(self._error_label, 1)
        self._error_banner.setVisible(False)
        root.addWidget(self._error_banner)

        # 5. 底部操作栏
        footer = QHBoxLayout()
        footer.setSpacing(10)
        footer_hint = _make_plain_label(
            "确认创建前，请核对上级路径及「层级待确认」项的原因说明。",
            "ImportHintLabel",
            word_wrap=True,
        )
        footer.addWidget(footer_hint, 1)

        self._cancel_button = QPushButton("取消")
        self._cancel_button.setObjectName("Ghost")
        self._cancel_button.setMinimumHeight(CONTROL_H_SM)
        self._cancel_button.clicked.connect(self.reject)
        footer.addWidget(self._cancel_button)

        self._submit_button = QPushButton("确认创建支部")
        self._submit_button.setObjectName("Primary")
        self._submit_button.setMinimumHeight(CONTROL_H_SM)
        self._submit_button.setDefault(True)
        self._submit_button.clicked.connect(self._on_submit_clicked)
        footer.addWidget(self._submit_button)
        root.addLayout(footer)

    def _build_input_card(self) -> QWidget:
        card = make_glass_card(object_name="PartyPasteCard", reveal=False)
        card.setMinimumWidth(260)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        layout.addWidget(_make_plain_label("组织架构文本", "ImportSectionTitle"))

        guide = _make_plain_label(
            "支持缩进层级、树形线、一/(一)/1.1 编号或 > 分隔路径；停止输入后自动解析。",
            "ImportHintLabel",
            word_wrap=True,
        )
        layout.addWidget(guide)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)

        self._sample_button = QPushButton("填入示例")
        self._sample_button.setObjectName("CompactGhost")
        self._sample_button.setMinimumHeight(28)
        self._sample_button.clicked.connect(self._fill_sample)
        toolbar.addWidget(self._sample_button)

        self._clear_text_button = QPushButton("清空")
        self._clear_text_button.setObjectName("CompactGhost")
        self._clear_text_button.setMinimumHeight(28)
        self._clear_text_button.clicked.connect(self._clear_text)
        toolbar.addWidget(self._clear_text_button)

        toolbar.addStretch(1)

        self._parse_button = QPushButton("解析")
        self._parse_button.setObjectName("CompactGhost")
        self._parse_button.setMinimumHeight(28)
        self._parse_button.setToolTip("立即解析左侧组织架构文本")
        self._parse_button.clicked.connect(self.parse_now)
        toolbar.addWidget(self._parse_button)
        layout.addLayout(toolbar)

        self._paste_edit = QPlainTextEdit()
        self._paste_edit.setObjectName("PartyPasteEdit")
        self._paste_edit.setAccessibleName("党组织架构粘贴区")
        self._paste_edit.setPlaceholderText(
            "示例：\n"
            "信息学院党委\n"
            "  本科生党总支\n"
            "    本科生第一党支部\n"
            "    本科生第二党支部\n"
            "  教工联合党支部"
        )
        self._paste_edit.setTabStopDistance(24.0)
        self._paste_edit.textChanged.connect(self._on_text_changed)
        layout.addWidget(self._paste_edit, 1)
        return card

    def _build_preview_card(self) -> QWidget:
        card = make_glass_card(object_name="PartyPreviewCard", reveal=False)
        card.setMinimumWidth(420)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(6)
        header.addWidget(_make_plain_label("解析预览", "ImportSectionTitle"))
        header.addStretch(1)

        self._select_valid_button = QPushButton("全选有效项")
        self._select_valid_button.setObjectName("CompactGhost")
        self._select_valid_button.setMinimumHeight(28)
        self._select_valid_button.setToolTip("仅勾选无歧义项及已人工确认的支部")
        self._select_valid_button.clicked.connect(self.select_all_valid)
        header.addWidget(self._select_valid_button)

        self._clear_selection_button = QPushButton("清空勾选")
        self._clear_selection_button.setObjectName("CompactGhost")
        self._clear_selection_button.setMinimumHeight(28)
        self._clear_selection_button.clicked.connect(self.clear_selection)
        header.addWidget(self._clear_selection_button)
        layout.addLayout(header)

        self._summary_label = _make_plain_label("", "ImportSummaryBar", word_wrap=True)
        layout.addWidget(self._summary_label)

        table = QTableWidget(0, len(COLUMN_TITLES))
        table.setObjectName("PartyDraftTable")
        table.setHorizontalHeaderLabels(list(COLUMN_TITLES))
        table.setAlternatingRowColors(True)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setWordWrap(True)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(_MIN_ROW_HEIGHT)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        table.viewport().installEventFilter(self)

        header_view = table.horizontalHeader()
        header_view.setStretchLastSection(False)
        header_view.setMinimumHeight(36)
        header_view.setMinimumSectionSize(52)
        header_view.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        table.setColumnWidth(SELECT_COLUMN, _SELECT_COL_WIDTH)
        table.setColumnWidth(NAME_COLUMN, _NAME_COL_WIDTH)
        table.setColumnWidth(STATUS_COLUMN, _STATUS_COL_WIDTH)
        table.setColumnWidth(ACTION_COLUMN, _ACTION_COL_WIDTH)
        header_view.setSectionResizeMode(SELECT_COLUMN, QHeaderView.ResizeMode.Fixed)
        header_view.setSectionResizeMode(NAME_COLUMN, QHeaderView.ResizeMode.Interactive)
        header_view.setSectionResizeMode(ORG_PATH_COLUMN, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(STATUS_COLUMN, QHeaderView.ResizeMode.Interactive)
        header_view.setSectionResizeMode(ACTION_COLUMN, QHeaderView.ResizeMode.Fixed)
        header_view.sectionResized.connect(lambda *_: self._sync_table_layout())

        select_header_item = table.horizontalHeaderItem(SELECT_COLUMN)
        if select_header_item is not None:
            select_header_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

        self._table = table
        layout.addWidget(table, 1)
        return card

    # ------------------------------------------------------------------ 公开属性与方法
    @property
    def paste_edit(self) -> QPlainTextEdit:
        return self._paste_edit

    @property
    def preview_table(self) -> QTableWidget:
        return self._table

    @property
    def legacy_combo(self) -> QComboBox:
        return self._legacy_combo

    @property
    def legacy_panel(self) -> QWidget:
        return self._legacy_panel

    @property
    def legacy_detail_table(self) -> QTableWidget:
        return self._legacy_detail_table

    def legacy_records(self) -> tuple[LegacyPartyRecord, ...]:
        return self._legacy_records

    @property
    def submit_button(self) -> QPushButton:
        return self._submit_button

    @property
    def cancel_button(self) -> QPushButton:
        return self._cancel_button

    @property
    def parse_button(self) -> QPushButton:
        return self._parse_button

    @property
    def sample_button(self) -> QPushButton:
        return self._sample_button

    @property
    def clear_text_button(self) -> QPushButton:
        return self._clear_text_button

    @property
    def select_valid_button(self) -> QPushButton:
        return self._select_valid_button

    @property
    def clear_selection_button(self) -> QPushButton:
        return self._clear_selection_button

    @property
    def error_banner(self) -> QWidget:
        return self._error_banner

    @property
    def confirmed_drafts(self) -> list[BranchDraft]:
        return list(self._confirmed_result)

    @property
    def migrate_to_branch_id(self) -> str:
        return self._migrate_result

    def raw_text(self) -> str:
        return self._paste_edit.toPlainText()

    def set_raw_text(self, text: str, *, parse_now: bool = True) -> None:
        self._parse_timer.stop()
        blocker = QSignalBlocker(self._paste_edit)
        try:
            self._paste_edit.setPlainText(text)
        finally:
            blocker.unblock()
        if parse_now:
            self._last_parsed_text = None
            self._parse_source()
        else:
            self._parse_timer.start()

    def drafts(self) -> tuple[BranchDraft, ...]:
        return tuple(entry.draft for entry in self._entries)

    def checked_drafts(self) -> list[BranchDraft]:
        """返回当前已勾选且经过确认的支部草稿（严格排除未人工确认的歧义项）。"""
        return [
            entry.draft
            for entry in self._entries
            if entry.checked and (not entry.draft.ambiguous or entry.manual_confirmed)
        ]

    def is_row_checked(self, row: int) -> bool:
        return 0 <= row < len(self._entries) and self._entries[row].checked

    def is_row_confirmed(self, row: int) -> bool:
        return 0 <= row < len(self._entries) and self._entries[row].manual_confirmed

    def row_checkbox(self, row: int) -> QCheckBox | None:
        if 0 <= row < len(self._row_checkboxes):
            return self._row_checkboxes[row]
        return None

    def row_confirm_button(self, row: int) -> QPushButton | None:
        if 0 <= row < len(self._row_confirm_buttons):
            return self._row_confirm_buttons[row]
        return None

    def migrate_target(self) -> str:
        if not self._has_legacy_data:
            return ""
        return str(self._legacy_combo.currentData() or "")

    def error_text(self) -> str:
        return self._error_label.text() if self._error_banner.isVisible() else ""

    def parse_now(self) -> list[BranchDraft]:
        self._parse_timer.stop()
        self._parse_source()
        return [entry.draft for entry in self._entries]

    def confirm_row(self, row: int, *, checked: bool = True) -> None:
        """人工确认第 row 行的歧义支部，解锁并（默认）勾选它。"""
        if not 0 <= row < len(self._entries):
            raise IndexError(row)
        entry = self._entries[row]
        entry.manual_confirmed = True
        entry.checked = bool(checked)
        self._clear_error()
        self._refresh_row_controls(row)
        self._refresh_legacy_combo()
        self._update_summary()

    def revoke_row_confirmation(self, row: int) -> None:
        """撤销第 row 行歧义支部的人工确认并取消勾选。"""
        if not 0 <= row < len(self._entries):
            raise IndexError(row)
        entry = self._entries[row]
        if not entry.draft.ambiguous:
            return
        entry.manual_confirmed = False
        entry.checked = False
        self._clear_error()
        self._refresh_row_controls(row)
        self._refresh_legacy_combo()
        self._update_summary()

    def select_all_valid(self) -> None:
        """全选有效项（无歧义项以及已人工确认的歧义项；未确认歧义项保持不勾选）。"""
        self._clear_error()
        for idx, entry in enumerate(self._entries):
            if not entry.draft.ambiguous or entry.manual_confirmed:
                entry.checked = True
                self._sync_checkbox_state(idx)
        self._refresh_legacy_combo()
        self._update_summary()

    def clear_selection(self) -> None:
        """清空全部勾选状态。"""
        self._clear_error()
        for idx, entry in enumerate(self._entries):
            entry.checked = False
            self._sync_checkbox_state(idx)
        self._refresh_legacy_combo()
        self._update_summary()

    # ------------------------------------------------------------------ 文本解析与渲染
    def _fill_sample(self) -> None:
        self.set_raw_text(_SAMPLE_ORG_TEXT, parse_now=True)

    def _clear_text(self) -> None:
        self.set_raw_text("", parse_now=True)

    def _on_text_changed(self) -> None:
        self._clear_error()
        if self._debounce_ms == 0:
            self._parse_source()
        else:
            self._parse_timer.start()

    def _parse_source(self) -> None:
        raw = self._paste_edit.toPlainText()
        if raw == self._last_parsed_text and not self._parse_error:
            return
        self._clear_error()
        try:
            drafts = parse_branch_text(raw)
        except (TypeError, ValueError) as exc:
            self._parse_error = str(exc) or "组织架构文本解析失败，请检查格式。"
            self._last_parsed_text = raw
            self._entries = []
            self._rebuild_table()
            self._refresh_legacy_combo()
            self._update_summary()
            self._show_error(self._parse_error)
            return

        self._parse_error = ""
        self._last_parsed_text = raw
        self._entries = [
            _DraftEntry(
                draft=draft,
                manual_confirmed=not draft.ambiguous,
                checked=(bool(draft.default_checked) and not draft.ambiguous),
            )
            for draft in drafts
        ]
        self._rebuild_table()
        self._refresh_legacy_combo()
        self._update_summary()

    def _rebuild_table(self) -> None:
        self._table.setRowCount(0)
        self._row_checkboxes = []
        self._row_tag_labels = []
        self._row_confirm_buttons = []
        self._row_status_labels = []

        self._table.setRowCount(len(self._entries))
        for row, entry in enumerate(self._entries):
            self._populate_row(row, entry)
        self._sync_table_layout()

    def _populate_row(self, row: int, entry: _DraftEntry) -> None:
        draft = entry.draft

        # 列 0：勾选框（歧义项未确认前不可直接勾选）
        check_host = QWidget()
        check_host.setAutoFillBackground(False)
        check_layout = QHBoxLayout(check_host)
        check_layout.setContentsMargins(0, 0, 0, 0)
        check_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        checkbox = QCheckBox()
        checkbox.setAccessibleName(f"勾选 {draft.name}")
        checkbox.stateChanged.connect(lambda state, r=row: self._on_checkbox_toggled(r, state))
        check_layout.addWidget(checkbox)
        self._table.setCellWidget(row, SELECT_COLUMN, check_host)
        self._row_checkboxes.append(checkbox)

        # 列 1：支部名称
        name_item = QTableWidgetItem(draft.name)
        name_item.setData(Qt.ItemDataRole.UserRole, draft.name)
        name_item.setToolTip(draft.name)
        name_item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._table.setItem(row, NAME_COLUMN, name_item)

        # 列 2：所属上级路径（超长省略 + 完整 toolTip）
        path_item = QTableWidgetItem()
        path_item.setData(Qt.ItemDataRole.UserRole, draft.org_path)
        path_item.setToolTip(draft.org_path if draft.org_path else "无上级组织（直接作为顶级党支部）")
        path_item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._table.setItem(row, ORG_PATH_COLUMN, path_item)

        # 列 3：状态与说明（标签 + 原因换行 + toolTip）
        status_host = QWidget()
        status_host.setAutoFillBackground(False)
        status_layout = QVBoxLayout(status_host)
        status_layout.setContentsMargins(6, 5, 6, 5)
        status_layout.setSpacing(3)

        tag_row = QHBoxLayout()
        tag_row.setContentsMargins(0, 0, 0, 0)
        tag_label = _make_plain_label("")
        tag_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        tag_row.addWidget(tag_label)
        tag_row.addStretch(1)
        status_layout.addLayout(tag_row)

        reason_label: QLabel | None = None
        if draft.ambiguous and draft.ambiguous_reason:
            reason_label = _make_plain_label(draft.ambiguous_reason, "DraftReasonText", word_wrap=True)
            reason_label.setToolTip(draft.ambiguous_reason)
            status_layout.addWidget(reason_label)
        self._table.setCellWidget(row, STATUS_COLUMN, status_host)
        self._row_status_labels.append(reason_label)

        # 列 4：人工确认操作（仅歧义项需要）
        action_host = QWidget()
        action_host.setAutoFillBackground(False)
        action_layout = QHBoxLayout(action_host)
        action_layout.setContentsMargins(6, 4, 6, 4)
        action_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        confirm_btn: QPushButton | None = None
        if draft.ambiguous:
            confirm_btn = QPushButton("确认层级")
            confirm_btn.setObjectName("RowConfirmBtn")
            confirm_btn.setMinimumHeight(26)
            confirm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            confirm_btn.clicked.connect(lambda _=False, r=row: self._on_confirm_button_clicked(r))
            action_layout.addWidget(confirm_btn)
        else:
            dash = _make_plain_label("—", "ImportHintLabel")
            dash.setAlignment(Qt.AlignmentFlag.AlignCenter)
            action_layout.addWidget(dash)

        self._table.setCellWidget(row, ACTION_COLUMN, action_host)
        self._row_confirm_buttons.append(confirm_btn)
        self._row_tag_labels.append(tag_label)
        self._refresh_row_controls(row)

    def _refresh_row_controls(self, row: int) -> None:
        if not 0 <= row < len(self._entries):
            return
        entry = self._entries[row]
        draft = entry.draft
        checkbox = self._row_checkboxes[row]
        tag_label = self._row_tag_labels[row] if row < len(self._row_tag_labels) else None
        reason_label = self._row_status_labels[row]
        confirm_btn = self._row_confirm_buttons[row]

        self._sync_checkbox_state(row)
        if draft.ambiguous and not entry.manual_confirmed:
            checkbox.setEnabled(False)
            checkbox.setToolTip(
                f"层级待确认（{draft.ambiguous_reason}），请先点击右侧「确认层级」后再勾选"
            )
        else:
            checkbox.setEnabled(True)
            checkbox.setToolTip("勾选后纳入本次创建")

        if tag_label is not None:
            if not draft.ambiguous:
                tag_label.setText("正常")
                tag_label.setObjectName("DraftStatusTagNormal")
                tag_label.setToolTip("层级明确，可直接创建")
            elif entry.manual_confirmed:
                tag_label.setText("已确认")
                tag_label.setObjectName("DraftStatusTagConfirmed")
                tag_label.setToolTip(f"已人工确认：{draft.ambiguous_reason}")
            else:
                tag_label.setText("层级待确认")
                tag_label.setObjectName("DraftStatusTagPending")
                tag_label.setToolTip(draft.ambiguous_reason)
            self._repolish_widget(tag_label)

        if reason_label is not None:
            reason_label.setObjectName(
                "DraftConfirmedNote" if entry.manual_confirmed else "DraftReasonText"
            )
            self._repolish_widget(reason_label)

        if confirm_btn is not None:
            if entry.manual_confirmed:
                confirm_btn.setText("撤销确认")
                confirm_btn.setObjectName("RowRevokeBtn")
                confirm_btn.setToolTip("撤销人工确认并取消勾选")
            else:
                confirm_btn.setText("确认层级")
                confirm_btn.setObjectName("RowConfirmBtn")
                confirm_btn.setToolTip(f"人工确认并勾选（原因：{draft.ambiguous_reason}）")
            self._repolish_widget(confirm_btn)

        self._update_row_height(row)

    @staticmethod
    def _repolish_widget(widget: QWidget) -> None:
        style = widget.style()
        if style is not None:
            style.unpolish(widget)
            style.polish(widget)
        widget.update()

    def _sync_checkbox_state(self, row: int) -> None:
        if not 0 <= row < len(self._row_checkboxes):
            return
        checkbox = self._row_checkboxes[row]
        wanted = self._entries[row].checked
        blocker = QSignalBlocker(checkbox)
        try:
            checkbox.setChecked(wanted)
        finally:
            blocker.unblock()

    def _on_checkbox_toggled(self, row: int, state: int) -> None:
        if not 0 <= row < len(self._entries):
            return
        entry = self._entries[row]
        wanted = state == Qt.CheckState.Checked.value
        # 双重拦截：未经过人工确认的歧义节点绝不允许变为勾选态
        if wanted and entry.draft.ambiguous and not entry.manual_confirmed:
            self._sync_checkbox_state(row)
            self._show_error(
                f"「{entry.draft.name}」为层级待确认项，请先核对原因并点击右侧「确认层级」。"
            )
            return
        entry.checked = wanted
        self._clear_error()
        self._refresh_legacy_combo()
        self._update_summary()

    def _on_confirm_button_clicked(self, row: int) -> None:
        if not 0 <= row < len(self._entries):
            return
        entry = self._entries[row]
        if entry.manual_confirmed:
            self.revoke_row_confirmation(row)
        else:
            self.confirm_row(row, checked=True)

    # ------------------------------------------------------------------ 文本省略与高 DPI 行高自适应
    def _sync_table_layout(self) -> None:
        if not hasattr(self, "_table"):
            return
        # 确保操作列宽度在 150% DPI 下足以容纳按钮
        btn_min_w = 0
        for btn in self._row_confirm_buttons:
            if btn is not None:
                btn_min_w = max(btn_min_w, btn.minimumSizeHint().width())
        needed_action_w = max(_ACTION_COL_WIDTH, btn_min_w + 18)
        if self._table.columnWidth(ACTION_COLUMN) != needed_action_w:
            self._table.setColumnWidth(ACTION_COLUMN, needed_action_w)

        for row in range(len(self._entries)):
            self._elide_row_cells(row)
            self._update_row_height(row)

    def _elide_row_cells(self, row: int) -> None:
        metrics = QFontMetrics(self._table.font())

        name_item = self._table.item(row, NAME_COLUMN)
        if name_item is not None:
            full_name = str(name_item.data(Qt.ItemDataRole.UserRole) or "")
            avail_name_w = max(48, self._table.columnWidth(NAME_COLUMN) - 14)
            elided_name = metrics.elidedText(full_name, Qt.TextElideMode.ElideRight, avail_name_w)
            if name_item.text() != elided_name:
                name_item.setText(elided_name)

        path_item = self._table.item(row, ORG_PATH_COLUMN)
        if path_item is not None:
            full_path = str(path_item.data(Qt.ItemDataRole.UserRole) or "")
            if not full_path:
                if path_item.text() != "—":
                    path_item.setText("—")
            else:
                avail_path_w = max(60, self._table.columnWidth(ORG_PATH_COLUMN) - 14)
                elided_path = metrics.elidedText(
                    full_path, Qt.TextElideMode.ElideMiddle, avail_path_w
                )
                if path_item.text() != elided_path:
                    path_item.setText(elided_path)

    def _update_row_height(self, row: int) -> None:
        if not 0 <= row < len(self._entries):
            return
        needed = _MIN_ROW_HEIGHT
        status_widget = self._table.cellWidget(row, STATUS_COLUMN)
        if status_widget is not None:
            col_w = max(120, self._table.columnWidth(STATUS_COLUMN) - 12)
            reason_label = self._row_status_labels[row]
            if reason_label is not None:
                reason_label.setMaximumWidth(col_w)
                text_h = reason_label.heightForWidth(col_w)
                if text_h <= 0:
                    text_h = reason_label.sizeHint().height()
                tag_label = self._row_tag_labels[row] if row < len(self._row_tag_labels) else None
                tag_h = tag_label.sizeHint().height() if tag_label is not None else 22
                needed = max(needed, tag_h + text_h + 18)
            else:
                needed = max(needed, status_widget.minimumSizeHint().height() + 8)

        action_widget = self._table.cellWidget(row, ACTION_COLUMN)
        if action_widget is not None:
            needed = max(needed, action_widget.minimumSizeHint().height() + 10)

        self._table.setRowHeight(row, needed)

    # ------------------------------------------------------------------ 历史迁入下拉与统计
    def _legacy_title_text(self) -> str:
        if not self._legacy_records:
            return f"将历史党建记录（{self._legacy_count} 条）迁入"
        if self._legacy_missing_sid_count > 0:
            return (
                f"待迁入旧版党建记录：可迁入 {self._legacy_migratable_count} 条"
                f"（共 {self._legacy_count} 条，另有 {self._legacy_missing_sid_count} 条缺学号不可迁），迁入至"
            )
        return f"待迁入旧版党建记录（{self._legacy_migratable_count} 条可迁入），迁入至"

    def _populate_legacy_detail_table(self) -> None:
        records = self._legacy_records
        if not records:
            self._legacy_detail_hint.setVisible(False)
            self._legacy_detail_table.setRowCount(0)
            self._legacy_detail_table.setVisible(False)
            return

        if self._legacy_missing_sid_count > 0:
            self._legacy_detail_hint.setText(
                f"共检测到 {self._legacy_count} 条旧版待处理记录，其中 {self._legacy_migratable_count} 条可直接迁入；"
                f"{self._legacy_missing_sid_count} 条因缺少学号暂不可迁入（请在学生档案补齐学号）。"
            )
        else:
            self._legacy_detail_hint.setText(
                f"共 {self._legacy_migratable_count} 条待迁入旧版党建记录（含归档学生），选择目标党支部即可一并迁入。"
            )
        self._legacy_detail_hint.setVisible(True)

        table = self._legacy_detail_table
        table.setRowCount(len(records))
        for row, record in enumerate(records):
            name = str(getattr(record, "name", "") or "").strip() or "—"
            missing_sid = bool(getattr(record, "missing_sid", False))
            sid = "缺少学号" if missing_sid else (str(getattr(record, "student_id", "") or "").strip() or "—")
            stage = str(getattr(record, "stage", "") or "").strip() or "—"
            year = str(getattr(record, "year", "") or "").strip() or "—"
            archived = bool(getattr(record, "archived", False))
            if missing_sid:
                status_text = "不可迁入：缺少学号，补齐学号后可续迁"
            elif archived:
                status_text = "归档学生 · 可迁入"
            else:
                status_text = "在册学生 · 可迁入"

            cells = (
                (_LEGACY_NAME_COL, name),
                (_LEGACY_SID_COL, sid),
                (_LEGACY_STAGE_COL, stage),
                (_LEGACY_YEAR_COL, year),
                (_LEGACY_STATE_COL, status_text),
            )
            for col, text in cells:
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                table.setItem(row, col, item)
            table.setRowHeight(row, 28)

        visible_rows = min(3, len(records))
        table_h = 32 + visible_rows * 28 + 4
        table.setMinimumHeight(min(table_h, 120))
        table.setMaximumHeight(124)
        table.setVisible(True)

    def _on_legacy_combo_changed(self) -> None:
        self._sync_legacy_combo_tooltip()
        self._sync_submit_button_text()

    def _sync_submit_button_text(self) -> None:
        if not hasattr(self, "_submit_button"):
            return
        if self._can_migrate_existing_only():
            self._submit_button.setText("确认迁入旧记录")
        else:
            self._submit_button.setText("确认创建支部")

    def _can_migrate_existing_only(self) -> bool:
        if self._parse_error or self._entries or not self._has_legacy_data:
            return False
        if self._legacy_records and self._legacy_migratable_count <= 0:
            return False
        target = self.migrate_target()
        existing_ids = {b[0] for b in self._existing_branches}
        return bool(target and target in existing_ids)

    def _refresh_legacy_combo(self) -> None:
        if not self._has_legacy_data:
            self._legacy_panel.setVisible(False)
            self._sync_submit_button_text()
            return
        self._legacy_panel.setVisible(True)
        self._legacy_label.setText(self._legacy_title_text())

        previous_id = str(self._legacy_combo.currentData() or "")
        if self._legacy_records and self._legacy_migratable_count <= 0:
            options: list[tuple[str, str, str]] = [
                ("当前无可迁入记录（均缺少学号）", "", "请先在学生档案中补齐学号后再迁入"),
            ]
            self._legacy_combo.setEnabled(False)
        else:
            self._legacy_combo.setEnabled(True)
            options = [
                ("暂不迁入", "", "仅创建党支部，暂不迁移旧版党建阶段记录"),
            ]
            for draft in self.checked_drafts():
                label_text = (
                    f"新建 · {draft.name}（{draft.org_path}）"
                    if draft.org_path
                    else f"新建 · {draft.name}"
                )
                options.append((label_text, draft.temp_id, f"迁入本次新建支部：{label_text}"))

            for branch_id, branch_label in self._existing_branches:
                label_text = f"已有 · {branch_label}"
                options.append((label_text, branch_id, f"迁入已有支部：{branch_label}"))

        blocker = QSignalBlocker(self._legacy_combo)
        try:
            self._legacy_combo.clear()
            metrics = QFontMetrics(self._legacy_combo.font())
            max_combo_w = max(420, self._legacy_combo.width() - 36)
            for idx, (display, target_id, tip) in enumerate(options):
                shown = metrics.elidedText(display, Qt.TextElideMode.ElideMiddle, max_combo_w)
                self._legacy_combo.addItem(shown, target_id)
                self._legacy_combo.setItemData(idx, tip, Qt.ItemDataRole.ToolTipRole)
            restore_index = self._legacy_combo.findData(previous_id)
            self._legacy_combo.setCurrentIndex(restore_index if restore_index >= 0 else 0)
        finally:
            blocker.unblock()
        self._sync_legacy_combo_tooltip()
        self._sync_submit_button_text()

    def _sync_legacy_combo_tooltip(self) -> None:
        idx = self._legacy_combo.currentIndex()
        tip = self._legacy_combo.itemData(idx, Qt.ItemDataRole.ToolTipRole)
        self._legacy_combo.setToolTip(str(tip or self._legacy_combo.currentText()))

    def _update_summary(self) -> None:
        total = len(self._entries)
        checked = len(self.checked_drafts())
        pending = sum(
            1 for entry in self._entries if entry.draft.ambiguous and not entry.manual_confirmed
        )
        confirmed_ambiguous = sum(
            1 for entry in self._entries if entry.draft.ambiguous and entry.manual_confirmed
        )
        self._count_pill.setText(f"待导入 {checked} 个支部")
        if total == 0:
            self._summary_label.setText("尚未识别到党支部，请在左侧粘贴组织架构文本。")
        else:
            parts = [f"共识别 {total} 项", f"已勾选 {checked} 项"]
            if pending:
                parts.append(f"层级待确认 {pending} 项（须确认后才可勾选）")
            elif confirmed_ambiguous:
                parts.append(f"已人工确认 {confirmed_ambiguous} 项")
            else:
                parts.append("全部层级清晰")
            self._summary_label.setText(" · ".join(parts))

        has_valid_choices = any(
            not entry.draft.ambiguous or entry.manual_confirmed for entry in self._entries
        )
        has_checked = checked > 0
        self._select_valid_button.setEnabled(has_valid_choices)
        self._clear_selection_button.setEnabled(has_checked)
        self._sync_submit_button_text()

    # ------------------------------------------------------------------ 提交与错误提示
    def _show_error(self, message: str) -> None:
        self._error_label.setText(str(message).strip())
        self._error_banner.setVisible(True)

    def _clear_error(self) -> None:
        self._error_label.clear()
        self._error_banner.setVisible(False)

    def _on_submit_clicked(self) -> None:
        self.submit()

    def submit(self) -> bool:
        """校验勾选、触发 ``on_submit`` 回调并决定是否关闭弹窗；失败时完整保留现场。"""
        self._clear_error()
        if self._parse_timer.isActive():
            self._parse_timer.stop()
            self._parse_source()

        if self._parse_error:
            self._show_error(self._parse_error)
            return False

        confirmed = self.checked_drafts()
        migrate_existing_only = self._can_migrate_existing_only()
        if not confirmed and not migrate_existing_only:
            if not self._entries:
                self._show_error("请先粘贴组织架构文本并解析出至少一个党支部。")
            else:
                self._show_error(
                    "请至少勾选一个待创建的党支部；标为「层级待确认」的项须先点击右侧「确认层级」后才可勾选。"
                )
            return False

        target_id = self.migrate_target()
        if self._on_submit is not None:
            try:
                self._on_submit(list(confirmed), target_id)
            except Exception as exc:  # noqa: BLE001 - 回调失败须停留在弹窗内允许重试
                detail = str(exc).strip() or exc.__class__.__name__
                self._show_error(
                    f"提交失败：{detail}（已保留当前文本与勾选状态，请调整后重试）"
                )
                return False

        self._confirmed_result = list(confirmed)
        self._migrate_result = target_id
        self.submitted.emit(list(confirmed), target_id)
        self.accept()
        return True

    # ------------------------------------------------------------------ Qt 事件
    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        self._sync_table_layout()
        if self._has_legacy_data:
            self._refresh_legacy_combo()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._sync_table_layout()
        if self._has_legacy_data:
            self._refresh_legacy_combo()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt API
        table = getattr(self, "_table", None)
        if (
            table is not None
            and isValid(table)
            and obj is table.viewport()
            and event.type() == QEvent.Type.Resize
        ):
            self._sync_table_layout()
        return super().eventFilter(obj, event)
