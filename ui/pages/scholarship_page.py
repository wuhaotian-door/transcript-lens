"""💰 奖学金测算页 —— 从"纯壳"升级成可用（规则见 charter v1.6 第 4 章）。

页面结构::

    ┌ 班级 [CS2023-1 ▾]   学年 [大一 ▾]   [重新读取] ────────────────┐
    │ ① 德育分（0-100）—— 可直接从 Excel 整列粘贴                      │
    │    序号 | 姓名 | 学号 | 智育分 | 德育分                         │
    │    [保存德育分]                                                  │
    ├ ② 名额：一等[2] 二等[3] 三等[4]  [保存名额]  ☐允许特等叠加       │
    │    [开始测算]                                                    │
    ├ ③ 结果表格（金/银/铜/紫着色）                                    │
    │    排名 | 姓名 | 学号 | 智育分 | 德育分 | 最终成绩 | 奖项 | 备注  │
    │    统计行 + [导出结果]                                           │
    └──────────────────────────────────────────────────────────────────┘

★ 这一页**一行加权算术都没有**：智育分是导入时算好存进加密库的
  （:class:`core.scholarship.ClassRecord`），这里只调
  :func:`core.scholarship.compute_scholarship`。

德育分按班级及学年保存，表格保留小数。
"""

from __future__ import annotations

import math

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.materials import BreathingIndicator, make_glass_card
from core.crypto_store import CryptoError, CryptoStore
from core.import_workers import (
    ImportFormatError,
    ImportPlan,
    ImportSummary,
    apply_plan,
    new_batch_id,
    plan_import,
)
from core.scholarship import (
    ACADEMIC_WEIGHT,
    ACADEMIC_YEARS,
    AWARD_FIRST,
    AWARD_SECOND,
    AWARD_SPECIAL,
    AWARD_THIRD,
    MORAL_WEIGHT,
    SPECIAL_MIN_SCORE,
    ClassRecord,
    Quota,
    ScholarshipRow,
    award_counts,
    compute_scholarship,
    list_classes,
    load_moral,
    load_quota,
    load_year_class,
    save_moral,
    save_quota,
)
from ui.anim import make_card
from ui.moral_import_dialog import MoralImportPreviewDialog
from ui.workers import run_async

__all__ = ["MORAL_MAX", "MORAL_MIN", "ScholarshipPage"]

#: 批量导入的进度条走 3 步（读表 / 写库 / 收尾），跟界面上那几次提示对齐
IMPORT_STEPS = 3

MORAL_MIN = 0
MORAL_MAX = 100

#: 结果表格列（顺序即列顺序；**从这一份推导下标，禁止手写元组**）
RESULT_COLUMNS: tuple[str, ...] = (
    "排名", "姓名", "学号", "智育分", "德育分", "最终成绩", "奖项", "备注",
)
RANK_COL = 0
NAME_COL = 1
ID_COL = 2
ACADEMIC_COL = 3
MORAL_COL = 4
FINAL_COL = 5
AWARD_COL = 6
NOTE_COL = 7

#: 德育分录入表列
MORAL_COLUMNS: tuple[str, ...] = ("序号", "姓名", "学号", "智育分", "德育分")
M_NAME_COL = 1
M_ID_COL = 2
M_ACADEMIC_COL = 3
M_MORAL_COL = 4

#: 奖项配色（一等金、二等银、三等铜、特等紫）
_AWARD_STYLE: dict[str, tuple[str, str]] = {
    AWARD_SPECIAL: ("#F3E8FF", "#6B21A8"),   # 紫
    AWARD_FIRST:   ("#FEF3C7", "#92400E"),   # 金
    AWARD_SECOND:  ("#E2E8F0", "#475569"),   # 银
    AWARD_THIRD:   ("#FFEDD5", "#9A3412"),   # 铜
}


def _cell(text: str, *, align=Qt.AlignmentFlag.AlignCenter,
          bg: str = "", fg: str = "", bold: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
    if bg:
        item.setBackground(QColor(bg))
    if fg:
        item.setForeground(QColor(fg))
    if bold:
        font = item.font()
        font.setBold(True)
        item.setFont(font)
    return item


class ScholarshipPage(QWidget):
    """奖学金测算页。

    Args:
        store: 加密存储。班级、德育分、名额都按用户存在里面。
    """

    def __init__(self, store: CryptoStore | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._store = store if store is not None else CryptoStore()
        self._username = ""
        #: 当前选中的班级快照
        self._record: ClassRecord | None = None
        #: 上一次测算的结果（导出用）
        self._rows: list[ScholarshipRow] = []
        #: 有没有一批导入正在后台跑（防止连点两次）
        self._import_busy = False
        self._build()

    # ---------------------------------------------------------------- 外部
    def set_user(self, username: str) -> None:
        self._username = username or ""
        self.reload_classes()

    def reload_classes(self, select: str | None = None, *, year: str = "") -> None:
        """重新扫一遍加密库里的班级，刷新下拉。

        ``select`` 指定要选中哪一个（刚导入完那个班时用）。
        """
        blocked = self._class_box.blockSignals(True)
        previous = select or self.current_class
        year_blocked = self._year_box.blockSignals(True)
        try:
            self._class_box.clear()
            try:
                records = (list_classes(self._store, self._username)
                           if self._username else [])
            except (CryptoError, OSError):
                records = []
            for record in records:
                self._class_box.addItem(record.class_name, record.class_name)
            if year in ACADEMIC_YEARS:
                self._year_box.setCurrentText(year)
            index = self._class_box.findData(previous)
            self._class_box.setCurrentIndex(index if index >= 0 else 0)
        finally:
            # ★ 必须 finally：中途抛异常也要把信号放回去，
            #   否则这个下拉从此**再也不响应选择**（最难查的那种）。
            self._class_box.blockSignals(blocked)
            self._year_box.blockSignals(year_blocked)

        if self._class_box.count() == 0:
            self._record = None
            self._set_status("还没有任何班级。先在「📊 智育分析」填好班级号并导入成绩表。")
            self._clear_moral_table()
            self._clear_result_table()
            self._run_btn.setEnabled(False)
            self._save_moral_btn.setEnabled(False)
            if hasattr(self, "_head_status"):
                self._head_status.setText("")
            return
        self._load_current_class()

    @property
    def class_count(self) -> int:
        return self._class_box.count()

    @property
    def current_class(self) -> str:
        return self._class_box.currentData() or ""

    def class_names(self) -> list[str]:
        return [self._class_box.itemData(i) for i in range(self._class_box.count())]

    def set_embedded(self, embedded: bool) -> None:
        self._title_label.setVisible(not embedded)
        if embedded:
            self._inner_layout.setContentsMargins(22, 10, 22, 18)
        else:
            self._inner_layout.setContentsMargins(22, 20, 22, 20)

    # ---------------------------------------------------------------- 搭界面
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 整页可滚 —— 三块卡片加起来比一屏高，不给滚动条就会被压扁
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        box = QVBoxLayout(inner)
        box.setContentsMargins(22, 20, 22, 20)
        box.setSpacing(14)
        self._inner_layout = box

        self._title_label = QLabel("💰  奖学金测算")
        self._title_label.setObjectName("H1")
        box.addWidget(self._title_label)

        formula_card = make_glass_card(object_name="GlassCard", reveal=False)
        formula_row = QHBoxLayout(formula_card)
        formula_row.setContentsMargins(16, 11, 16, 11)
        formula_row.setSpacing(10)
        formula_row.addWidget(BreathingIndicator("amber", size=10))
        formula = QLabel(
            f"最终成绩 = 智育加权（必修＋限选）× {ACADEMIC_WEIGHT:g}"
            f" + 德育分 × {MORAL_WEIGHT:g}　·　"
            f"特等奖：进入一等名额且每门 ≥ {SPECIAL_MIN_SCORE:g} 分，不占名额"
        )
        formula.setObjectName("Muted")
        formula.setWordWrap(True)
        formula_row.addWidget(formula, 1)
        box.addWidget(formula_card)

        box.addWidget(self._build_class_card())
        box.addWidget(self._build_moral_card())
        box.addWidget(self._build_quota_card())
        box.addWidget(self._build_result_card())
        box.addStretch(1)

        scroll.setWidget(inner)
        outer.addWidget(scroll)

    # --- ① 班级 ---
    def _build_class_card(self) -> QFrame:
        card = make_glass_card(object_name="Card", reveal=True, tone="primary")
        box = QHBoxLayout(card)
        box.setContentsMargins(20, 16, 20, 16)
        box.setSpacing(10)

        label = QLabel("班级")
        label.setObjectName("H2")
        box.addWidget(label)

        self._class_box = QComboBox()
        self._class_box.setMinimumHeight(36)
        self._class_box.setMinimumWidth(180)
        self._class_box.setMaximumWidth(240)
        self._class_box.currentIndexChanged.connect(self._load_current_class)
        box.addWidget(self._class_box)

        box.addWidget(QLabel("学年"))
        self._year_box = QComboBox()
        self._year_box.addItems(ACADEMIC_YEARS)
        self._year_box.setMinimumHeight(36)
        self._year_box.setMinimumWidth(92)
        self._year_box.setMaximumWidth(120)
        self._year_box.currentIndexChanged.connect(self._load_current_class)
        box.addWidget(self._year_box)

        reload_btn = QPushButton("重新读取")
        reload_btn.setObjectName("Ghost")
        reload_btn.setMinimumHeight(36)
        reload_btn.clicked.connect(lambda: self.reload_classes())
        box.addWidget(reload_btn)
        box.addStretch(1)

        self._head_status = QLabel("")
        self._head_status.setObjectName("Muted")
        self._head_status.setWordWrap(False)
        self._head_status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._head_status.setMinimumWidth(180)
        box.addWidget(self._head_status)
        return card

    # --- ② 德育分 ---
    def _build_moral_card(self) -> QFrame:
        card = make_glass_card(object_name="Card", reveal=True, tone="primary")
        box = QVBoxLayout(card)
        box.setContentsMargins(20, 16, 20, 16)
        box.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("① 德育分（0-100）")
        title.setObjectName("H2")
        head.addWidget(title)
        hint = QLabel("双击编辑，或从 Excel 复制一列直接 Ctrl+V 粘贴")
        hint.setObjectName("Muted")
        head.addWidget(hint)
        head.addStretch(1)

        self._save_moral_btn = QPushButton("保存德育分")
        self._save_moral_btn.setObjectName("Primary")
        self._save_moral_btn.setMinimumHeight(34)
        self._save_moral_btn.clicked.connect(self._do_save_moral)
        head.addWidget(self._save_moral_btn)

        self._import_moral_btn = QPushButton("批量导入")
        self._import_moral_btn.setObjectName("Ghost")
        self._import_moral_btn.setMinimumHeight(34)
        self._import_moral_btn.setToolTip(
            "从 Excel / CSV 读一列德育分（学号 + 姓名 + 分值），先预览再导入"
        )
        self._import_moral_btn.clicked.connect(self._do_import_moral)
        head.addWidget(self._import_moral_btn)
        box.addLayout(head)

        self._moral_table = QTableWidget(0, len(MORAL_COLUMNS))
        self._moral_table.setHorizontalHeaderLabels(list(MORAL_COLUMNS))
        self._moral_table.setAlternatingRowColors(True)
        self._moral_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self._moral_table.verticalHeader().setVisible(False)
        self._moral_table.verticalHeader().setDefaultSectionSize(34)
        self._moral_table.setShowGrid(False)
        self._moral_table.itemChanged.connect(self._on_moral_changed)
        header = self._moral_table.horizontalHeader()
        for col in range(len(MORAL_COLUMNS)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(M_MORAL_COL, QHeaderView.ResizeMode.Fixed)
        self._moral_table.setColumnWidth(M_MORAL_COL, 110)
        self._moral_table.setMinimumHeight(150)
        self._moral_table.setMaximumHeight(300)
        box.addWidget(self._moral_table)

        self._moral_status = QLabel("")
        self._moral_status.setObjectName("Muted")
        self._moral_status.setWordWrap(True)
        box.addWidget(self._moral_status)

        #: 批量导入的进度条（0~IMPORT_STEPS 步；平时藏着）
        self._import_progress = QProgressBar()
        self._import_progress.setRange(0, IMPORT_STEPS)
        self._import_progress.setValue(0)
        self._import_progress.setTextVisible(True)
        self._import_progress.setMinimumHeight(22)
        self._import_progress.setVisible(False)
        box.addWidget(self._import_progress)
        return card

    # --- ③ 名额 ---
    def _build_quota_card(self) -> QFrame:
        card = make_glass_card(object_name="Card", reveal=True, tone="amber")
        box = QHBoxLayout(card)
        box.setContentsMargins(20, 16, 20, 16)
        box.setSpacing(10)

        title = QLabel("② 名额")
        title.setObjectName("H2")
        box.addWidget(title)

        self._quota_spins: dict[str, QSpinBox] = {}
        for key, text in (("first", "一等"), ("second", "二等"), ("third", "三等")):
            box.addWidget(QLabel(text))
            spin = QSpinBox()
            spin.setRange(0, 500)
            spin.setMinimumHeight(34)
            spin.setFixedWidth(84)
            self._quota_spins[key] = spin
            box.addWidget(spin)

        save_btn = QPushButton("保存名额")
        save_btn.setObjectName("Ghost")
        save_btn.setMinimumHeight(34)
        save_btn.clicked.connect(self._do_save_quota)
        box.addWidget(save_btn)

        self._stack_box = QCheckBox("允许特等叠加一二三等")
        # ★ 气泡是**纯文本**，别写 Markdown 记号 —— 用户会看到两个星号本身
        #   （`%TEMP%\tl_label_lint.py` 就是专门抓这个的）
        self._stack_box.setToolTip(
            "默认不叠加：拿特等的人不占名额，后面的同学往前补。\n"
            "勾上则两个奖都算他的（表格里显示「特等+一等」）。"
        )
        box.addWidget(self._stack_box)
        box.addStretch(1)

        self._run_btn = QPushButton("开始测算")
        self._run_btn.setObjectName("Primary")
        self._run_btn.setMinimumHeight(38)
        self._run_btn.setMinimumWidth(130)
        self._run_btn.clicked.connect(self._do_compute)
        box.addWidget(self._run_btn)
        return card

    # --- ④ 结果 ---
    def _build_result_card(self) -> QFrame:
        card = make_glass_card(object_name="Card", reveal=True, tone="verification")
        box = QVBoxLayout(card)
        box.setContentsMargins(20, 16, 20, 16)
        box.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("④ 测算结果")
        title.setObjectName("H2")
        head.addWidget(title)
        head.addStretch(1)
        self._export_btn = QPushButton("导出结果")
        self._export_btn.setObjectName("Ghost")
        self._export_btn.setMinimumHeight(34)
        self._export_btn.setEnabled(False)
        self._export_btn.clicked.connect(self._do_export)
        head.addWidget(self._export_btn)
        box.addLayout(head)

        self._result_table = QTableWidget(0, len(RESULT_COLUMNS))
        self._result_table.setHorizontalHeaderLabels(list(RESULT_COLUMNS))
        self._result_table.setAlternatingRowColors(True)
        self._result_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._result_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._result_table.verticalHeader().setVisible(False)
        self._result_table.verticalHeader().setDefaultSectionSize(36)
        self._result_table.setShowGrid(False)
        header = self._result_table.horizontalHeader()
        for col in range(len(RESULT_COLUMNS)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(RANK_COL, QHeaderView.ResizeMode.Fixed)
        self._result_table.setColumnWidth(RANK_COL, 60)
        self._result_table.setMinimumHeight(200)
        box.addWidget(self._result_table)

        self._stat_label = QLabel("")
        self._stat_label.setObjectName("Muted")
        self._stat_label.setWordWrap(True)
        box.addWidget(self._stat_label)

        self._set_status("先在「📊 智育分析」填好班级号并导入成绩表。")
        return card

    # ---------------------------------------------------------------- 状态行
    def _set_status(self, text: str) -> None:
        if hasattr(self, "_stat_label"):
            self._stat_label.setText(text)

    # ---------------------------------------------------------------- 读班级
    def _load_current_class(self) -> None:
        name, year = self.current_class, self._year_box.currentText()
        self._record = None
        self._clear_moral_table()
        self._clear_result_table()
        self._run_btn.setEnabled(False)
        self._save_moral_btn.setEnabled(False)
        if not name or not self._username:
            return
        try:
            record = load_year_class(self._store, self._username, name, year)
            quota = load_quota(self._store, self._username, name, year=year)
            moral = (load_moral(self._store, self._username, name, year=year,
                                school_year=record.school_year) if record else {})
        except (CryptoError, OSError, ValueError) as exc:
            self._head_status.setText(f"无法读取{name}班{year}的数据")
            self._set_status(str(exc))
            return
        self._quota_spins["first"].setValue(quota.first)
        self._quota_spins["second"].setValue(quota.second)
        self._quota_spins["third"].setValue(quota.third)
        self._record = record
        if record is None:
            self._head_status.setText(f"{year}暂无成绩")
            self._set_status("请在「智育分析」导入该班该学年的成绩表。")
            return
        coverage = "完整学年" if record.annual_complete else f"仅{record.term[-1]}半学年"
        school_year = f"　·　{record.school_year}" if record.school_year else ""
        self._head_status.setText(f"{record.size} 人　·　{coverage}{school_year}")
        self._head_status.setToolTip(record.source)
        self._moral_table.setHorizontalHeaderItem(3, QTableWidgetItem("学年智育" if record.annual_complete else "本表智育"))
        self._fill_moral_table(record, moral)
        self._save_moral_btn.setEnabled(not self._import_busy)
        self._run_btn.setEnabled(bool(record.annual_complete))
        if record.annual_complete:
            self._set_status("可查看学年排名，填写名额后同时测算奖项。")
        else:
            self._set_status("可录入该学年的德育分。请补齐学年成绩后查看排名与奖项。")

    def _clear_moral_table(self) -> None:
        blocked = self._moral_table.blockSignals(True)
        self._moral_table.setRowCount(0)
        self._moral_table.blockSignals(blocked)
        self._moral_status.setText("")

    def _clear_result_table(self) -> None:
        self._result_table.setRowCount(0)
        self._rows = []
        self._export_btn.setEnabled(False)

    def _fill_moral_table(self, record: ClassRecord, moral: dict[str, int]) -> None:
        """按班级名单重建德育分录入表。

        ★ 行序沿用 ``record.students`` 的原始顺序（导入时的顺序），
          **不按成绩排** —— 辅导员是对着花名册录分的，
          一排序他就找不到人了。
        """
        blocked = self._moral_table.blockSignals(True)
        self._moral_table.setRowCount(len(record.students))
        for i, student in enumerate(record.students):
            self._moral_table.setItem(i, 0, _cell(str(i + 1)))
            self._moral_table.setItem(i, M_NAME_COL,
                                      _cell(str(student.get("student") or "")))
            self._moral_table.setItem(i, M_ID_COL,
                                      _cell(str(student.get("student_id") or "—")))
            academic = student.get("academic")
            self._moral_table.setItem(
                i, M_ACADEMIC_COL,
                _cell("—" if academic is None else f"{float(academic):.2f}"),
            )
            value = moral.get(str(student.get("key") or ""))
            # 没录过就给空白（不是 0）—— 0 是"真的德育 0 分"，
            # 空白是"还没录"，这两个必须能分开（红线 2 的同一条道理）
            item = QTableWidgetItem("" if value is None else str(value).removesuffix(".0"))
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter
                                  | Qt.AlignmentFlag.AlignVCenter)
            self._moral_table.setItem(i, M_MORAL_COL, item)
        self._moral_table.blockSignals(blocked)
        self._refresh_moral_status()

    # ---------------------------------------------------------------- 校验
    def _on_moral_changed(self, item: QTableWidgetItem) -> None:
        """保留合法小数，无效输入留空。"""
        if item.column() != M_MORAL_COL:
            return
        text = item.text().strip()
        if text:
            try:
                value = float(text)
            except ValueError:
                value = math.nan
            clean = str(value).removesuffix(".0") if MORAL_MIN <= value <= MORAL_MAX else ""
            if clean != text:
                blocked = self._moral_table.blockSignals(True)
                item.setText(clean)
                self._moral_table.blockSignals(blocked)
        # ★ 每次改动都重算"已录入 N / M" —— 不重算的话，用户粘完一列
        #   抬头一看还写着"已录入 0 / 6"，会以为没粘进去。
        self._refresh_moral_status()

    def _refresh_moral_status(self) -> None:
        if self._record is None:
            return
        filled = len(self._collect_moral())
        total = self._record.size
        self._moral_status.setText(
            f"已录入 {filled} / {total} 人的德育分。"
            + ("" if filled == total
               else "　⚠ 没录的人按 0 分参与测算，结果表里会注明。")
        )

    def _collect_moral(self) -> dict[str, float]:
        """把表格里的德育分收成 ``{学生 key: 分数}``（空格子 = 没录，不进去）。"""
        out: dict[str, float] = {}
        if self._record is None:
            return out
        for i, student in enumerate(self._record.students):
            if i >= self._moral_table.rowCount():
                break
            cell = self._moral_table.item(i, M_MORAL_COL)
            text = (cell.text() if cell is not None else "").strip()
            if not text:
                continue
            try:
                value = float(text)
            except ValueError:
                continue
            if MORAL_MIN <= value <= MORAL_MAX:
                out[str(student.get("key") or "")] = value
        return out

    # ---------------------------------------------------------------- 动作
    def _do_save_moral(self) -> None:
        if self._record is None:
            QMessageBox.information(self, "还没选班", "先选一个班级。")
            return
        try:
            save_moral(self._store, self._username, self._record.class_name,
                       self._collect_moral(), year=self._year_box.currentText(),
                       school_year=self._record.school_year)
        except (CryptoError, ValueError, OSError) as exc:
            QMessageBox.critical(self, "保存失败", f"{type(exc).__name__}: {exc}")
            return
        count = len(self._collect_moral())
        self._moral_status.setText(f"已保存 {count} 人的德育分。")
        QMessageBox.information(self, "已保存",
                                f"{self._record.class_name}：{count} 人的德育分已加密存盘。")

    # ------------------------------------------------------------ 批量导入
    def _do_import_moral(self) -> None:
        """批量导入德育分：选文件 → 后台读表 → 预览 5 行 → 后台写库。

        三步都走 :func:`ui.workers.run_async`（读 Excel 是磁盘大活，
        在界面线程里读几十人的表会让窗口"无响应"）。
        """
        if self._import_busy:
            QMessageBox.information(self, "正在导入", "上一批还没跑完，稍等一下。")
            return
        if not self._username:
            QMessageBox.information(self, "还没登录", "先登录再导入德育分。")
            return
        if self._record is None:
            QMessageBox.information(
                self, "缺少班级学年名单",
                "先在「智育分析」导入该班该学年的成绩，再导入对应的德育分。",
            )
            return

        path, _filter = QFileDialog.getOpenFileName(
            self,
            "选择德育分表（.xlsx / .xls / .csv）",
            "",
            "Excel 工作簿 (*.xlsx *.xls);;CSV 文件 (*.csv);;全部文件 (*)",
        )
        if not path:
            return

        self._begin_import_busy("正在读表…", 0)
        self._import_user = self._username
        default_class, year = self.current_class, self._year_box.currentText()
        known = (default_class,)
        run_async(
            self,
            lambda: plan_import(path, known_classes=known,
                                default_class=default_class, year=year),
            on_done=self._on_import_planned,
            on_error=self._on_import_failed,
        )

    def _on_import_planned(self, plan: ImportPlan) -> None:
        """读表回来了（**还没写库**）：摆预览，等用户点头。"""
        self._end_import_busy()
        if self._username != self._import_user:
            return
        if plan.school_year and self._record and self._record.school_year:
            if plan.school_year != self._record.school_year:
                self._on_import_failed(ImportFormatError(
                    f"原表属于 {plan.school_year} 学年，请核对当前所选学年。"
                ))
                return
        try:
            ok = MoralImportPreviewDialog.confirm(plan, self)
        except Exception as exc:  # noqa: BLE001 - 弹窗崩了也不能把数据写进去
            self._moral_status.setText("预览打不开，本次没有导入任何数据。")
            QMessageBox.critical(self, "预览打不开",
                                 f"{type(exc).__name__}: {exc}")
            return
        if not ok:
            self._moral_status.setText("已取消：没有确认预览，本次没有导入任何数据。")
            return

        self._begin_import_busy("正在写库…", 2)
        batch_id = new_batch_id()
        username = self._import_user
        run_async(
            self,
            lambda: apply_plan(self._store, username, plan,
                               batch_id=batch_id),
            on_done=self._on_import_applied,
            on_error=self._on_import_failed,
        )

    def _on_import_applied(self, summary: ImportSummary) -> None:
        """写库回来了：刷新界面 + 把"成功 N / 跳过 M / 失败 K"摆出来。"""
        self._end_import_busy()
        if self._username != self._import_user:
            return
        self._load_current_class()
        self._moral_status.setText(
            f"批量导入（{summary.source}）：成功 {summary.succeeded} 行 / "
            f"跳过 {summary.skipped} 行 / 失败 {summary.failed} 行。"
        )
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle("批量导入完成")
        box.setText(
            f"成功 {summary.succeeded} 行 / 跳过 {summary.skipped} 行 / "
            f"失败 {summary.failed} 行"
        )
        box.setInformativeText(summary.as_text())
        box.exec()

    def _on_import_failed(self, exc: BaseException) -> None:
        """读表或写库出错 —— 说人话，并且**绝不假装成功**。"""
        self._end_import_busy()
        if self._username != self._import_user:
            return
        if isinstance(exc, ImportFormatError):
            self._moral_status.setText("这份表读不进来：" + str(exc))
            QMessageBox.critical(self, "这份表读不进来", str(exc))
            return
        detail = getattr(exc, "_tl_traceback", "")
        self._moral_status.setText(f"导入失败：{type(exc).__name__}: {exc}")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle("导入失败")
        box.setText(f"{type(exc).__name__}: {exc}")
        if detail:
            box.setDetailedText(str(detail))
        box.exec()

    def _begin_import_busy(self, text: str, step: int) -> None:
        """进入"导入中"状态：进度条露头、按钮先禁用。"""
        self._import_busy = True
        self._import_progress.setRange(0, IMPORT_STEPS)
        self._import_progress.setValue(max(0, min(IMPORT_STEPS, int(step))))
        self._import_progress.setFormat("%v / %m")
        self._import_progress.setVisible(True)
        self._import_moral_btn.setEnabled(False)
        self._save_moral_btn.setEnabled(False)
        self._class_box.setEnabled(False)
        self._year_box.setEnabled(False)
        self._moral_status.setText(text)

    def _end_import_busy(self) -> None:
        self._import_busy = False
        self._import_progress.setVisible(False)
        self._import_moral_btn.setEnabled(True)
        self._save_moral_btn.setEnabled(self._record is not None)
        self._class_box.setEnabled(True)
        self._year_box.setEnabled(True)

    def _do_save_quota(self) -> None:
        if self._record is None:
            QMessageBox.information(self, "还没选班", "先选一个班级。")
            return
        quota = Quota(self._quota_spins["first"].value(),
                      self._quota_spins["second"].value(),
                      self._quota_spins["third"].value())
        try:
            save_quota(self._store, self._username, self._record.class_name, quota,
                       year=self._year_box.currentText())
        except (CryptoError, ValueError, OSError) as exc:
            QMessageBox.critical(self, "保存失败", f"{type(exc).__name__}: {exc}")
            return
        QMessageBox.information(
            self, "已保存",
            f"{self._record.class_name}：一等 {quota.first} / 二等 {quota.second}"
            f" / 三等 {quota.third} 名。",
        )

    def _do_compute(self) -> None:
        """测算。**不重新解析任何 Excel** —— 用导入时存好的快照。"""
        if self._record is None:
            QMessageBox.information(self, "还没选班",
                                    "先在「📊 智育分析」导入一个班的成绩表。")
            return
        quota = Quota(self._quota_spins["first"].value(),
                      self._quota_spins["second"].value(),
                      self._quota_spins["third"].value())
        if not self._record.annual_complete:
            return

        moral = self._collect_moral()
        rows = compute_scholarship(
            self._record, moral, quota, stackable=self._stack_box.isChecked()
        )
        self._rows = rows
        self._fill_result_table(rows, quota, moral)
        self._export_btn.setEnabled(bool(rows))

    # ---------------------------------------------------------------- 出表
    def _fill_result_table(self, rows: list[ScholarshipRow],
                           quota: Quota, moral: dict[str, float]) -> None:
        self._result_table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            bg, fg = _AWARD_STYLE.get(row.award, ("", ""))
            self._result_table.setItem(i, RANK_COL, _cell(str(row.rank) if row.rank is not None else "—", bg=bg, fg=fg))
            self._result_table.setItem(i, NAME_COL, _cell(row.student, bg=bg, fg=fg))
            self._result_table.setItem(
                i, ID_COL, _cell(row.student_id or "—", bg=bg, fg=fg))
            self._result_table.setItem(
                i, ACADEMIC_COL, _cell(row.academic_text, bg=bg, fg=fg))
            self._result_table.setItem(
                i, MORAL_COL, _cell(row.moral_text, bg=bg, fg=fg))
            self._result_table.setItem(
                i, FINAL_COL, _cell(row.final_text, bg=bg, fg=fg, bold=True))
            self._result_table.setItem(
                i, AWARD_COL,
                _cell(row.award or "—", bg=bg, fg=fg, bold=bool(row.award)))
            self._result_table.setItem(i, NOTE_COL,
                                       _cell(row.note, bg=bg, fg=fg))

        counts = award_counts(rows)
        missing = self._record.size - len(moral) if self._record else 0
        text = (
            f"该班 {self._record.size if self._record else 0} 人　·　"
            f"参测 {sum(row.rank is not None for row in rows)} 人　·　"
            f"特等 {counts[AWARD_SPECIAL]}/—　·　"
            f"一等 {counts[AWARD_FIRST]}/{quota.first}　·　"
            f"二等 {counts[AWARD_SECOND]}/{quota.second}　·　"
            f"三等 {counts[AWARD_THIRD]}/{quota.third}"
        )
        if missing:
            text += f"\n⚠ 有 {missing} 人没录德育分，按 0 分参与测算（结果表备注里有注明）。"
        self._set_status(text)

    # ---------------------------------------------------------------- 导出
    def _do_export(self) -> None:
        if not self._rows or self._record is None:
            return
        default = f"奖学金测算_{self._record.class_name}_{self._record.term}.xlsx"
        path, _f = QFileDialog.getSaveFileName(
            self, "导出测算结果", default, "Excel 工作簿 (*.xlsx)"
        )
        if not path:
            return
        try:
            written = _write_scholarship_xlsx(
                path, self._record, self._rows,
                Quota(self._quota_spins["first"].value(),
                      self._quota_spins["second"].value(),
                      self._quota_spins["third"].value()),
                self._collect_moral(),
            )
        except Exception as exc:  # noqa: BLE001 - 导出失败要说清楚
            QMessageBox.critical(self, "导出失败", f"{type(exc).__name__}: {exc}")
            return
        QMessageBox.information(
            self, "导出完成",
            f"已写到：\n{written}\n\n表格含姓名，仅供辅导员本人留档，请勿外传。",
        )


def _write_scholarship_xlsx(path: str, record: ClassRecord,
                            rows: list[ScholarshipRow], quota: Quota,
                            moral: dict[str, float]) -> str:
    """把测算结果写成 xlsx（openpyxl，**不联网**）。"""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    book = Workbook()
    sheet = book.active
    sheet.title = "奖学金测算"

    sheet.append([f"{record.class_name} {record.term} 奖学金测算"])
    sheet["A1"].font = Font(bold=True, size=14)
    sheet.append([
        f"最终成绩 = 智育（必修＋限选）×{ACADEMIC_WEIGHT:g} + 德育×{MORAL_WEIGHT:g}",
        f"特等奖：进入一等名额且每门 ≥ {SPECIAL_MIN_SCORE:g}，不占名额",
    ])
    sheet.append([
        f"名额：一等 {quota.first} / 二等 {quota.second} / 三等 {quota.third}",
        f"来源：{record.source or '（未知）'}" + (f" · {record.school_year}" if record.school_year else ""),
    ])
    sheet.append([])

    header_row = sheet.max_row + 1
    sheet.append(list(RESULT_COLUMNS))
    for cell in sheet[header_row]:
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="center")

    fills = {
        AWARD_SPECIAL: PatternFill("solid", fgColor="F3E8FF"),
        AWARD_FIRST: PatternFill("solid", fgColor="FEF3C7"),
        AWARD_SECOND: PatternFill("solid", fgColor="E5E7EB"),
        AWARD_THIRD: PatternFill("solid", fgColor="FFEDD5"),
    }

    for row in rows:
        sheet.append([
            row.rank, row.student, row.student_id,
            row.academic, row.moral, row.final, row.award, row.note,
        ])
        fill = fills.get(row.award)
        if fill is not None:
            for cell in sheet[sheet.max_row]:
                cell.fill = fill

    counts = award_counts(rows)
    sheet.append([])
    sheet.append([
        f"总计 {record.size} 人 / 参测 {sum(row.rank is not None for row in rows)} 人"
        f" / 已录德育分 {len(moral)} 人"
    ])
    sheet.append([
        f"实际分配：特等 {counts[AWARD_SPECIAL]}"
        f" / 一等 {counts[AWARD_FIRST]}（名额 {quota.first}）"
        f" / 二等 {counts[AWARD_SECOND]}（名额 {quota.second}）"
        f" / 三等 {counts[AWARD_THIRD]}（名额 {quota.third}）"
    ])
    sheet.append([])
    sheet.append(["本文件含学生姓名，仅供辅导员本人留档，请勿外传。"])

    for column, width in zip("ABCDEFGH", (6, 12, 14, 12, 10, 12, 12, 42)):
        sheet.column_dimensions[column].width = width

    book.save(path)
    return path
