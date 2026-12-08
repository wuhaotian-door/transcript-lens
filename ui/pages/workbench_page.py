"""工作台看板：问候与今日概况、关键指标、班级分布、心灵预警、今日待办、一键选人与快捷入口。"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from html import escape
from random import choice

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontInfo, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from core.archival import semester_rank
from core.crypto_store import CryptoError, UnknownUserError
from core.database import GradeHistoryDB, StudentStore, _bare_student_id
from core.knowledge import KnowledgeLibrary
from core.lottery import (
    CandidatePreview,
    DrawEvent,
    LotteryConflictError,
    LotteryService,
    LotterySnapshot,
    NoEligibleStudentError,
)
from core.mentor_points import (
    PracticeSummary,
    default_practice_summary,
    effective_display_name,
    get_practice_summary,
)
from core.psych_counseling import PsychStatus, load_psych_states
from core.student_import import BATCHES
from core.user_store import load_user_json
from ui.materials import AmbientSurfaceFrame, BreathingIndicator, make_glass_card, plain_tooltip
from ui.tokens import (
    COLOR_LINE,
    COLOR_PARTY_CARD_GOLD_LIGHT,
    COLOR_PRIMARY_BORDER,
    COLOR_WB_MASTHEAD_GOLD,
    COLOR_WB_MASTHEAD_MUTED,
    COLOR_WB_NEUTRAL_MUTED,
    COLOR_WB_NEUTRAL_SUBTLE,
    COLOR_WB_PRIMARY,
    COLOR_WB_PRIMARY_DARK,
    COLOR_WB_PRIMARY_SOFT,
)
from ui.widgets.profile_reading import profile_scroll
from ui.widgets.workbench_ring import (
    PsychAlertStudent,
    PsychRingChart,
    PsychRingSegment,
    WorkbenchRingChart,
)
from ui.workbench_widgets import (
    AnimatedMetricNumber,
    WorkbenchMetricCard,
    WorkbenchQuickActionCard,
    WorkbenchSummaryPill,
    WorkbenchTodoRow,
    button,
    label,
    unlock,
)
from ui.workers import run_async

SEASONAL_LINES = (
    ("春风又绿江南岸", "等闲识得东风面", "春色满园关不住"),
    ("小荷才露尖尖角", "映日荷花别样红", "接天莲叶无穷碧"),
    ("晴空一鹤排云上", "霜叶红于二月花", "停车坐爱枫林晚"),
    ("晚来天欲雪", "墙角数枝梅", "千山鸟飞绝"),
)

_WEEKDAY_ZH = ("一", "二", "三", "四", "五", "六", "日")

_PSYCH_ORDER: tuple[tuple[PsychStatus, str, bool], ...] = (
    (PsychStatus.CRISIS, "danger", True),
    (PsychStatus.PRIORITY, "amber", True),
    (PsychStatus.CARE, "warning", True),
    (PsychStatus.GOOD, "success", False),
    (PsychStatus.UNMARKED, "muted", False),
)


def _greeting(hour: int) -> str:
    for upper, text in ((5, "夜深了"), (11, "早上好"), (18, "欢迎回来"), (23, "晚上好")):
        if hour < upper:
            return text
    return "夜深了"


def _set_label_color(widget: QLabel, color_hex: str) -> None:
    pal = widget.palette()
    pal.setColor(QPalette.ColorRole.WindowText, QColor(color_hex))
    widget.setPalette(pal)


def _wrap_label(widget: QLabel) -> QLabel:
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    widget.setMinimumWidth(0)
    widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    return widget


class _GreetingLine(QLabel):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("WorkbenchHeading")
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        _set_label_color(self, COLOR_WB_MASTHEAD_GOLD)
        verse_font = QFont()
        verse_font.setFamilies(["FangSong", "仿宋", "STFangsong", "SimSun"])
        verse_font.setPixelSize(22)
        self.setFont(verse_font)
        self._month_font = QFont(verse_font)
        self._month_font.setPixelSize(19)
        self._salutation_font = QFont(verse_font)
        self._salutation_font.setFamilies(["KaiTi", "楷体", "STKaiti", *verse_font.families()])
        self._salutation_font.setPixelSize(24)
        self._raw_name = ""
        self._title_active = False
        self.set_greeting("欢迎")

    @staticmethod
    def _normalize_inline_name(value: str) -> str:
        """保留内部连续空格，仅裁剪首尾空白并将换行/制表符替换为单空格。"""
        text = (value or "").strip()
        if not text:
            return ""
        return "".join(" " if ch in "\r\n\t" else ch for ch in text).strip()

    def set_greeting(
        self,
        verse: str,
        month: str = "",
        username: str = "",
        salutation: str = "",
        *,
        raw_name: str = "",
        title_active: bool = False,
    ) -> None:
        self._greeting = verse, month, self._normalize_inline_name(username), salutation
        self._raw_name = self._normalize_inline_name(raw_name)
        self._title_active = bool(title_active and self._raw_name)
        self._fit()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def _compose_tooltip(self, elided_full: str = "") -> str:
        raw_tip = f"原展示名：{self._raw_name}" if self._title_active else ""
        if elided_full and raw_tip:
            text = f"{elided_full}（{raw_tip}）"
        else:
            text = elided_full or raw_tip
        return plain_tooltip(text)

    def _fit(self) -> None:
        verse, month, username, salutation = self._greeting
        if not month:
            self.setText(escape(verse))
            self.setToolTip(self._compose_tooltip())
            return
        prefix, separator = f"{verse} ～ ", " · "
        full = f"{prefix}{month}{separator}{username}，{salutation}"
        metrics = QFontMetrics(self.font())
        month_metrics = QFontMetrics(self._month_font)
        salutation_metrics = QFontMetrics(self._salutation_font)
        name_font = QFont(self.font())
        if self._title_active:
            name_font.setBold(True)
        name_metrics = QFontMetrics(name_font)
        family = escape(QFontInfo(self._salutation_font).family())
        avail = max(0, self.contentsRect().width())

        def _format_name(shown_name: str) -> str:
            escaped = escape(shown_name)
            if not self._title_active:
                return f'<span style="white-space:pre-wrap">{escaped}</span>'
            return (
                f'<span style="color:{COLOR_PARTY_CARD_GOLD_LIGHT}; '
                f'font-weight:700; white-space:pre-wrap">{escaped}</span>'
            )

        salutation_html = (
            f'<span style="font-family:\'{family}\'; '
            f'font-size:{self._salutation_font.pixelSize()}px">{escape(salutation)}</span>'
        )
        core_width = (
            name_metrics.horizontalAdvance(username)
            + metrics.horizontalAdvance("，")
            + salutation_metrics.horizontalAdvance(salutation)
        )
        full_width = (
            metrics.horizontalAdvance(prefix + separator)
            + month_metrics.horizontalAdvance(month)
            + core_width
        )

        # 优先保证账号名与问候语完整显示，空间不足时先省略月份、再压缩或省略诗句段
        if avail <= 0 or full_width <= avail:
            self.setText(
                f'{escape(prefix)}<span style="font-size:{self._month_font.pixelSize()}px">{escape(month)}</span>'
                f'{escape(separator)}{_format_name(username)}，{salutation_html}'
            )
            self.setToolTip(self._compose_tooltip())
            return

        sep_w = metrics.horizontalAdvance(separator)
        rem_for_verse = avail - core_width - sep_w
        if rem_for_verse >= metrics.horizontalAdvance("一二…"):
            shown_verse = (
                verse
                if metrics.horizontalAdvance(verse) <= rem_for_verse
                else metrics.elidedText(verse, Qt.TextElideMode.ElideRight, rem_for_verse)
            )
            self.setText(f"{escape(shown_verse + separator)}{_format_name(username)}，{salutation_html}")
            self.setToolTip(self._compose_tooltip(full))
            return

        if core_width <= avail:
            self.setText(f"{_format_name(username)}，{salutation_html}")
            self.setToolTip(self._compose_tooltip(full))
            return

        name_budget = max(0, avail - metrics.horizontalAdvance("，") - salutation_metrics.horizontalAdvance(salutation))
        shown_name = name_metrics.elidedText(username, Qt.TextElideMode.ElideRight, name_budget)
        self.setText(f"{_format_name(shown_name)}，{salutation_html}")
        self.setToolTip(self._compose_tooltip(full))


class _QuickWinnerBadge(QWidget):
    """一键选人结果区圆形首字矢量徽章（全令牌配色）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._initial = "待"
        self._active = False
        self.setFixedSize(46, 46)

    def set_student(self, name: str, *, active: bool) -> None:
        text = (name or "").strip()
        self._initial = text[0].upper() if text else "待"
        self._active = bool(active and text)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        if self._active:
            grad.setColorAt(0.0, QColor(COLOR_WB_PRIMARY))
            grad.setColorAt(1.0, QColor(COLOR_WB_PRIMARY_DARK))
            border = QColor(COLOR_PRIMARY_BORDER)
        else:
            grad.setColorAt(0.0, QColor(COLOR_WB_NEUTRAL_SUBTLE))
            grad.setColorAt(1.0, QColor(COLOR_WB_NEUTRAL_MUTED))
            border = QColor(COLOR_LINE)

        path = QPainterPath()
        path.addEllipse(rect)
        painter.fillPath(path, grad)
        painter.setPen(QPen(border, 1.2))
        painter.drawEllipse(rect)

        font = QFont(self.font())
        font.setPixelSize(18)
        font.setWeight(QFont.Weight.Bold)
        painter.setFont(font)
        painter.setPen(QColor(COLOR_WB_MASTHEAD_GOLD if not self._active else COLOR_PRIMARY_BORDER))
        if self._active:
            painter.setPen(QColor(COLOR_WB_PRIMARY_SOFT).lighter(145))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._initial)
        painter.end()


@dataclass(frozen=True)
class Overview:
    students: int
    archived: int
    classes: tuple[tuple[str, int], ...]
    grades: int
    term_counts: tuple[tuple[str, int], ...]
    regulations: tuple[tuple[str, str], ...]
    last_import: str

    @property
    def terms(self) -> int:
        return len(self.term_counts)


@dataclass(frozen=True)
class PsychOverview:
    """在册学生心理状态统计（仅当敏感资料库解锁时读取，锁定时严禁保留）。"""

    total_students: int
    alert_count: int
    segments: tuple[PsychRingSegment, ...]


@dataclass(frozen=True)
class LotteryOverview:
    """一键选人卡片所需的轻量实时摘要。"""

    snapshot: LotterySnapshot
    preview: CandidatePreview
    students: dict[str, dict[str, str]]
    latest_event: DrawEvent | None


def read_overview(store, username: str) -> Overview:
    rows = StudentStore(store=store, username=username).rows()
    active = [row for row in rows if not row.get("archived")]
    classes = Counter(row.get("class_name") or "" for row in active)
    grades = GradeHistoryDB(store=store, username=username).rows()
    terms = Counter(row["semester"] for row in grades if row.get("semester"))
    batches = load_user_json(store, username, BATCHES, {}, strict=True).get("batches", ())
    documents = KnowledgeLibrary(store, username).list()
    return Overview(
        len(active),
        len(rows) - len(active),
        tuple(sorted(classes.items(), key=lambda pair: (-pair[1], pair[0]))),
        len(grades),
        tuple(sorted(terms.items(), key=lambda pair: (semester_rank(pair[0]), pair[0]))),
        tuple(
            (
                str(doc.get("title") or "未命名"),
                " · ".join(str(doc.get(key) or "") for key in ("school", "year")).strip(" ·"),
            )
            for doc in reversed(documents)
        ),
        batches[-1].get("at", "").replace("T", " ")[:16] if batches else "",
    )


def read_psych_overview(vault) -> PsychOverview | None:
    """仅当敏感库已解锁且归属有效账户时统计心理状态分布；锁定即返回 None。"""
    if vault is None or not getattr(vault, "unlocked", False):
        return None
    username = (getattr(vault, "username", "") or "").strip()
    if not username:
        return None
    roster = StudentStore(store=vault.store, username=username).rows(include_archived=False)
    active_by_sid: dict[str, dict] = {}
    for row in roster:
        sid = str(row.get("student_id") or "").strip()
        if sid.startswith("sid:") and _bare_student_id(sid):
            active_by_sid[sid] = row
    if not active_by_sid:
        return PsychOverview(0, 0, ())
    if not vault.unlocked:
        return None
    states = load_psych_states(vault, active_by_sid.keys())
    if not vault.unlocked:
        return None

    buckets: dict[PsychStatus, list[PsychAlertStudent]] = {status: [] for status, _, _ in _PSYCH_ORDER}
    for sid, row in active_by_sid.items():
        state = states.get(sid)
        status = state.status if state is not None else PsychStatus.UNMARKED
        note = state.note.strip() if state is not None and state.note else ""
        buckets[status].append(
            PsychAlertStudent(
                sid=sid,
                name=str(row.get("name") or "").strip() or _bare_student_id(sid),
                class_name=str(row.get("class_name") or "").strip(),
                status=status.value,
                note=note,
            )
        )

    segments: list[PsychRingSegment] = []
    alert_count = 0
    for status, tone, is_alert in _PSYCH_ORDER:
        students = tuple(
            sorted(buckets[status], key=lambda item: (item.class_name, item.sid))
        )
        if is_alert:
            alert_count += len(students)
        segments.append(
            PsychRingSegment(
                label=status.value,
                count=len(students),
                tone=tone,
                alert=is_alert,
                students=students if is_alert else (),
            )
        )
    return PsychOverview(len(active_by_sid), alert_count, tuple(segments))


def read_lottery_overview(store, username: str) -> LotteryOverview:
    service = LotteryService(store=store, username=username)
    snapshot = service.snapshot()
    preview = service.preview_candidates()
    roster = StudentStore(store=store, username=username).rows(include_archived=True)
    students: dict[str, dict[str, str]] = {}
    for row in roster:
        sid = str(row.get("student_id") or "").strip()
        if sid:
            students[sid] = {
                "name": str(row.get("name") or "").strip(),
                "class_name": str(row.get("class_name") or "").strip(),
            }
    active_events = [event for event in snapshot.current_round.events if event.withdrawn_at is None]
    latest = active_events[-1] if active_events else None
    return LotteryOverview(snapshot, preview, students, latest)


class WorkbenchPage(QWidget):
    grades_requested = Signal()
    archive_requested = Signal()
    import_requested = Signal()
    knowledge_requested = Signal()
    models_requested = Signal()
    lottery_requested = Signal()
    student_details_requested = Signal(str)
    lottery_changed = Signal()
    vault_state_changed = Signal()

    def __init__(self, store, parent=None) -> None:
        super().__init__(parent)
        self._store = store
        self._username = ""
        self._raw_display_name = ""
        self._display_name = ""
        self._title_active = False
        self._vault = None
        self._generation = 0
        self._psych_generation = 0
        self._lottery_generation = 0
        self._last_overview: Overview | None = None
        self._last_psych: PsychOverview | None = None
        self._last_lottery: LotteryOverview | None = None
        self._psych_todo_shown = False
        self._last_vault_unlocked = False
        self._ring_charts: list[WorkbenchRingChart] = []
        self._psych_chart: PsychRingChart | None = None
        self._todo_rows: list[WorkbenchTodoRow] = []
        self._quick_cards: list[WorkbenchQuickActionCard] = []
        self._allow_offscreen_anim = False

        surface = QWidget()
        surface.setObjectName("WorkbenchPage")
        page = QVBoxLayout(surface)
        page.setContentsMargins(24, 20, 24, 22)
        page.setSpacing(16)

        # 1. 顶部：问候与今日概况
        masthead = AmbientSurfaceFrame("masthead", object_name="WorkbenchMasthead")
        masthead_box = QHBoxLayout(masthead)
        masthead_box.setContentsMargins(24, 18, 24, 18)
        masthead_box.setSpacing(18)

        greet_col = QVBoxLayout()
        greet_col.setContentsMargins(0, 0, 0, 0)
        greet_col.setSpacing(7)

        greet_row = QHBoxLayout()
        greet_row.setContentsMargins(0, 0, 0, 0)
        greet_row.setSpacing(10)
        greet_row.addWidget(BreathingIndicator("amber", size=11))
        self._greeting_line = _GreetingLine()
        greet_row.addWidget(self._greeting_line, 1)
        greet_col.addLayout(greet_row)

        self._today_brief = label("", "WorkbenchTodayBrief")
        self._today_brief.setWordWrap(True)
        brief_font = self._today_brief.font()
        brief_font.setPixelSize(13)
        self._today_brief.setFont(brief_font)
        _set_label_color(self._today_brief, COLOR_WB_MASTHEAD_MUTED)
        self._today_brief.setStyleSheet(
            f"QLabel#WorkbenchTodayBrief {{ color: {COLOR_WB_MASTHEAD_MUTED}; background: transparent; }}"
        )
        greet_col.addWidget(self._today_brief)
        masthead_box.addLayout(greet_col, 1)

        right_cluster = QHBoxLayout()
        right_cluster.setContentsMargins(0, 0, 0, 0)
        right_cluster.setSpacing(10)
        self._pill_rules = WorkbenchSummaryPill("学校规章", "0 份", tone="accent")
        self._pill_import = WorkbenchSummaryPill("最近导入", "暂无记录", tone="secondary")
        right_cluster.addWidget(self._pill_rules, 0, Qt.AlignmentFlag.AlignVCenter)
        right_cluster.addWidget(self._pill_import, 0, Qt.AlignmentFlag.AlignVCenter)
        right_cluster.addWidget(
            button("导入学生资料", self.import_requested.emit, "WorkbenchPrimary"),
            0,
            Qt.AlignmentFlag.AlignVCenter,
        )
        masthead_box.addLayout(right_cluster, 0)
        page.addWidget(masthead)

        self._last_verse = ""
        self._greeting_timer = QTimer(self, interval=180_000)
        self._greeting_timer.timeout.connect(self._update_greeting)
        self._vault_watch_timer = QTimer(self, interval=1000)
        self._vault_watch_timer.timeout.connect(self._on_vault_watch)

        # 2. 中部上行：4 列等宽关键指标卡片栅格
        metrics_grid = QGridLayout()
        metrics_grid.setContentsMargins(0, 0, 0, 0)
        metrics_grid.setHorizontalSpacing(14)
        metrics_grid.setVerticalSpacing(14)
        self._metric_cards: list[WorkbenchMetricCard] = []
        self._metrics: list[AnimatedMetricNumber] = []
        metric_specs = (
            ("在册学生", "students", "primary"),
            ("在册班级", "classes", "secondary"),
            ("成绩记录", "grades", "primary"),
            ("已录学期", "terms", "accent"),
        )
        for col, (title, glyph, tone) in enumerate(metric_specs):
            card = WorkbenchMetricCard(title, glyph=glyph, tone=tone)
            self._metric_cards.append(card)
            self._metrics.append(card.value_label)
            metrics_grid.addWidget(card, 0, col)
            metrics_grid.setColumnStretch(col, 1)
        page.addLayout(metrics_grid)

        # 3. 中部下行：2 列对称分布环栅格（班级分布 / 心灵预警）
        rings_grid = QGridLayout()
        rings_grid.setContentsMargins(0, 0, 0, 0)
        rings_grid.setHorizontalSpacing(14)
        rings_grid.setVerticalSpacing(14)

        classes_card, class_layout = self._panel(
            "班级分布",
            action_text="打开成长档案",
            action_callback=self.archive_requested.emit,
            tone="primary",
        )
        self._class_chart = QVBoxLayout()
        self._class_chart.setContentsMargins(0, 2, 0, 2)
        self._class_chart.setSpacing(6)
        class_layout.addLayout(self._class_chart, 1)
        self._population = label("", "WorkbenchCaption")
        self._population.setWordWrap(True)
        self._population.setFixedHeight(20)
        _set_label_color(self._population, COLOR_WB_NEUTRAL_MUTED)
        class_layout.addWidget(self._population)
        rings_grid.addWidget(classes_card, 0, 0)

        psych_card, psych_layout, psych_header = self._panel_with_header(
            "心灵预警",
            tone="accent",
        )
        self._psych_pill = label("待解锁", "WorkbenchLockPill")
        psych_header.addWidget(self._psych_pill)
        self._psych_action_btn = button("解锁敏感资料", self.unlock_vault_and_refresh)
        psych_header.addWidget(self._psych_action_btn)

        self._psych_stack = QStackedWidget()
        # 页 0：未解锁安全占位（锁库/退出/换号时立刻切至此页，绝不保留敏感分布）
        locked_panel = QFrame()
        locked_panel.setObjectName("WorkbenchLockedPanel")
        locked_box = QVBoxLayout(locked_panel)
        locked_box.setContentsMargins(16, 16, 16, 16)
        locked_box.setSpacing(8)
        locked_box.addStretch(1)
        self._psych_locked_title = _wrap_label(label("敏感资料库未解锁", "H3"))
        self._psych_locked_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        locked_box.addWidget(self._psych_locked_title)
        self._psych_locked_hint = _wrap_label(
            label("为保护学生隐私，解锁敏感资料库后方可查看心理状态统计圆环与异常关注名单。", "WorkbenchCaption")
        )
        self._psych_locked_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _set_label_color(self._psych_locked_hint, COLOR_WB_NEUTRAL_MUTED)
        locked_box.addWidget(self._psych_locked_hint)
        unlock_row = QHBoxLayout()
        unlock_row.addStretch(1)
        self._psych_unlock_btn = button("解锁敏感资料", self.unlock_vault_and_refresh, "Primary")
        unlock_row.addWidget(self._psych_unlock_btn)
        unlock_row.addStretch(1)
        locked_box.addLayout(unlock_row)
        locked_box.addStretch(1)
        self._psych_stack.addWidget(locked_panel)

        # 页 1：已解锁态圆环容器
        unlocked_panel = QWidget()
        unlocked_box = QVBoxLayout(unlocked_panel)
        unlocked_box.setContentsMargins(0, 0, 0, 0)
        unlocked_box.setSpacing(6)
        self._psych_chart_host = QVBoxLayout()
        self._psych_chart_host.setContentsMargins(0, 2, 0, 2)
        self._psych_chart_host.setSpacing(6)
        unlocked_box.addLayout(self._psych_chart_host, 1)
        self._psych_stack.addWidget(unlocked_panel)

        psych_layout.addWidget(self._psych_stack, 1)
        self._psych_summary = label("", "WorkbenchCaption")
        self._psych_summary.setWordWrap(True)
        self._psych_summary.setFixedHeight(20)
        _set_label_color(self._psych_summary, COLOR_WB_NEUTRAL_MUTED)
        psych_layout.addWidget(self._psych_summary)
        rings_grid.addWidget(psych_card, 0, 1)

        rings_grid.setColumnStretch(0, 1)
        rings_grid.setColumnStretch(1, 1)
        page.addLayout(rings_grid)

        # 4. 下部上行：独立纯净「今日待办」（左） + 「一键选人」（右），7:5 自适应栅格
        middle_grid = QGridLayout()
        middle_grid.setContentsMargins(0, 0, 0, 0)
        middle_grid.setHorizontalSpacing(14)
        middle_grid.setVerticalSpacing(14)

        todo_card, todo_box = self._panel("今日待办", tone="accent", reveal=False)
        self._todo_summary = label("工作提醒", "WorkbenchCaption")
        _set_label_color(self._todo_summary, COLOR_WB_NEUTRAL_MUTED)
        todo_box.addWidget(self._todo_summary)

        self._todo_layout = QVBoxLayout()
        self._todo_layout.setContentsMargins(0, 0, 0, 0)
        self._todo_layout.setSpacing(8)
        todo_box.addLayout(self._todo_layout)
        todo_box.addStretch(1)
        middle_grid.addWidget(todo_card, 0, 0)

        lottery_card, lottery_box, lottery_header = self._panel_with_header(
            "一键选人",
            tone="primary",
            reveal=False,
        )
        self._lottery_round_pill = label("第 1 轮", "WorkbenchStatusPill")
        lottery_header.addWidget(self._lottery_round_pill)
        lottery_header.addWidget(button("打开摇号选人", self.lottery_requested.emit))

        self._lottery_hint = _wrap_label(label("结合课表自动避让上课学生，点击下方一键抽签。", "WorkbenchCaption"))
        _set_label_color(self._lottery_hint, COLOR_WB_NEUTRAL_MUTED)
        lottery_box.addWidget(self._lottery_hint)

        winner_panel = QFrame()
        winner_panel.setObjectName("WorkbenchInsetPanel")
        winner_row = QHBoxLayout(winner_panel)
        winner_row.setContentsMargins(14, 12, 14, 12)
        winner_row.setSpacing(12)
        self._lottery_badge = _QuickWinnerBadge()
        winner_row.addWidget(self._lottery_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        winner_col = QVBoxLayout()
        winner_col.setContentsMargins(0, 0, 0, 0)
        winner_col.setSpacing(3)
        self._lottery_winner_name = _wrap_label(label("等待抽签", "WorkbenchWinnerName"))
        self._lottery_winner_meta = _wrap_label(label("就绪后点击「一键选人」即可从当前可抽池中随机抽取。", "WorkbenchCaption"))
        _set_label_color(self._lottery_winner_meta, COLOR_WB_NEUTRAL_MUTED)
        winner_col.addWidget(self._lottery_winner_name)
        winner_col.addWidget(self._lottery_winner_meta)
        winner_row.addLayout(winner_col, 1)
        lottery_box.addWidget(winner_panel)

        lottery_actions = QHBoxLayout()
        lottery_actions.setContentsMargins(0, 2, 0, 0)
        lottery_actions.setSpacing(8)
        self._lottery_draw_btn = button("一键选人", self.draw_one, "Primary")
        self._lottery_draw_btn.setAccessibleName("一键选人")
        self._lottery_withdraw_btn = button("撤回本次", self.withdraw_latest)
        self._lottery_withdraw_btn.setEnabled(False)
        lottery_actions.addWidget(self._lottery_draw_btn, 1)
        lottery_actions.addWidget(self._lottery_withdraw_btn)
        lottery_box.addLayout(lottery_actions)
        lottery_box.addStretch(1)
        middle_grid.addWidget(lottery_card, 0, 1)

        middle_grid.setColumnStretch(0, 7)
        middle_grid.setColumnStretch(1, 5)
        page.addLayout(middle_grid)

        # 5. 最底部：快捷入口（4 张等宽卡片横排）
        quick_card, quick_box = self._panel("快捷入口", tone="primary", reveal=False)
        quick_header_note = label("常用辅导员业务与本地工具一键直达", "WorkbenchCaption")
        _set_label_color(quick_header_note, COLOR_WB_NEUTRAL_MUTED)
        quick_box.addWidget(quick_header_note)

        quick_grid = QGridLayout()
        quick_grid.setContentsMargins(0, 4, 0, 2)
        quick_grid.setHorizontalSpacing(12)
        quick_grid.setVerticalSpacing(12)
        quick_specs = (
            ("成长档案", "名册管理、个人侧写与谈话", "archive", "primary", self.archive_requested.emit),
            ("成绩透析", "多口径加权与奖学金测算", "analysis", "secondary", self.grades_requested.emit),
            ("学校规章", "制度检索与政策依据管理", "knowledge", "accent", self.knowledge_requested.emit),
            ("模型中心", "本地模型下载与推理配置", "models", "neutral", self.models_requested.emit),
        )
        for col, (title, subtitle, glyph, tone, callback) in enumerate(quick_specs):
            action_card = WorkbenchQuickActionCard(title, subtitle, glyph=glyph, tone=tone)
            action_card.clicked.connect(callback)
            self._quick_cards.append(action_card)
            quick_grid.addWidget(action_card, 0, col)
            quick_grid.setColumnStretch(col, 1)
        quick_box.addLayout(quick_grid)

        footer_row = QHBoxLayout()
        footer_row.setContentsMargins(0, 2, 0, 0)
        footer_row.setSpacing(8)
        self._recent = label("", "WorkbenchCaption")
        self._recent.setWordWrap(True)
        _set_label_color(self._recent, COLOR_WB_NEUTRAL_SUBTLE)
        self._recent.hide()
        footer_row.addWidget(self._recent, 1)
        privacy_note = label("所有学生与成绩数据仅在本地加密存储", "WorkbenchCaption")
        _set_label_color(privacy_note, COLOR_WB_NEUTRAL_SUBTLE)
        footer_row.addWidget(privacy_note, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        quick_box.addLayout(footer_row)
        page.addWidget(quick_card)
        page.addStretch(1)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(profile_scroll(surface))
        self._present_empty("登录后查看")
        self._clear_psych_state()
        self._present_lottery_empty("登录后使用")

    @property
    def vault(self):
        return self._vault

    @vault.setter
    def vault(self, value) -> None:
        self.set_vault(value)

    @staticmethod
    def _panel_with_header(
        title: str,
        *,
        tone: str = "primary",
        reveal: bool = True,
    ) -> tuple[AmbientSurfaceFrame, QVBoxLayout, QHBoxLayout]:
        reveal_tone = {"primary": "primary", "secondary": "verification", "accent": "amber"}.get(tone, "primary")
        frame = make_glass_card(object_name="WorkbenchStrip", reveal=reveal, tone=reveal_tone, radius=12)
        box = QVBoxLayout(frame)
        box.setContentsMargins(18, 15, 18, 15)
        box.setSpacing(10)
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)
        header.addWidget(label(title, "H2"))
        header.addStretch(1)
        box.addLayout(header)
        return frame, box, header

    @classmethod
    def _panel(
        cls,
        title: str,
        *,
        action_text: str = "",
        action_callback=None,
        tone: str = "primary",
        reveal: bool = True,
    ) -> tuple[AmbientSurfaceFrame, QVBoxLayout]:
        frame, box, header = cls._panel_with_header(title, tone=tone, reveal=reveal)
        if action_text and action_callback is not None:
            header.addWidget(button(action_text, action_callback))
        return frame, box

    def set_allow_offscreen_animations(self, allow: bool) -> None:
        """测试专用：允许离屏环境下驱动数字递增与进度环扫描动画。"""
        self._allow_offscreen_anim = bool(allow)
        for card in self._metric_cards:
            card.allow_offscreen = self._allow_offscreen_anim
        for chart in self._ring_charts:
            chart.set_allow_offscreen(self._allow_offscreen_anim)
        if self._psych_chart is not None and isValid(self._psych_chart):
            self._psych_chart.set_allow_offscreen(self._allow_offscreen_anim)
        for row in self._todo_rows:
            row.allow_offscreen = self._allow_offscreen_anim
        for card in self._quick_cards:
            card.allow_offscreen = self._allow_offscreen_anim

    @property
    def has_running_animations(self) -> bool:
        psych_running = bool(
            self._psych_chart is not None
            and isValid(self._psych_chart)
            and self._psych_chart.is_sweeping
        )
        return (
            any(card.is_animating for card in self._metric_cards)
            or any(chart.is_sweeping for chart in self._ring_charts)
            or psych_running
        )

    def replay_entrance_animations(self, *, force: bool = False) -> None:
        """重新播放工作台数字递增与进度环扫描进场动效。"""
        for card in self._metric_cards:
            card.replay_animation(force=force)
        for chart in self._ring_charts:
            chart.replay_sweep(force=force)
        if self._psych_chart is not None and isValid(self._psych_chart):
            self._psych_chart.replay_sweep(force=force)

    def stop_all_animations(self) -> None:
        """停止本页全部进场与悬停动画，防止页面隐藏后继续消耗 CPU。"""
        for card in self._metric_cards:
            card.stop_animation()
        for chart in self._ring_charts:
            chart.stop_animation()
        if self._psych_chart is not None and isValid(self._psych_chart):
            self._psych_chart.stop_animation()
        for row in self._todo_rows:
            row.stop_animation()
        for card in self._quick_cards:
            card.stop_animation()

    def _resolve_display_name(self, username: str) -> str:
        user = (username or "").strip()
        if not user:
            return ""
        getter = getattr(self._store, "get_display_name", None)
        if not callable(getter):
            return user
        try:
            resolved = getter(user)
            return resolved.strip() if isinstance(resolved, str) and resolved.strip() else user
        except (UnknownUserError, CryptoError, OSError):
            return user

    def _resolve_practice_summary(self, username: str) -> PracticeSummary:
        user = (username or "").strip()
        if not user:
            return default_practice_summary()
        try:
            return get_practice_summary(self._store, user)
        except Exception:  # noqa: BLE001 - 静默回退默认摘要，绝不阻断工作台展示
            return default_practice_summary()

    def _sync_effective_display_name(self, raw_override: str = "") -> None:
        if not self._username:
            self._raw_display_name = ""
            self._display_name = ""
            self._title_active = False
            return
        cleaned = (raw_override or "").strip()
        self._raw_display_name = cleaned or self._resolve_display_name(self._username)
        summary = self._resolve_practice_summary(self._username)
        self._title_active = bool(summary.is_max_level and summary.title_replace_enabled)
        self._display_name = effective_display_name(self._raw_display_name, summary)

    def set_vault(self, vault) -> None:
        """绑定当前账户敏感资料库实例；切换或未解锁时立刻清空心理分布数据。"""
        self._psych_generation += 1
        self._vault = vault
        self._last_vault_unlocked = self._is_vault_unlocked()
        if not self._last_vault_unlocked:
            self._clear_psych_state()
        elif self.isVisible():
            self.refresh_psych()

    def _is_vault_unlocked(self) -> bool:
        if not self._username or self._vault is None:
            return False
        if getattr(self._vault, "username", "") != self._username:
            return False
        return bool(getattr(self._vault, "unlocked", False))

    def _on_vault_watch(self) -> None:
        before = self._last_vault_unlocked
        self.sync_vault_state()
        if self._last_vault_unlocked != before:
            self.vault_state_changed.emit()

    def invalidate_psych_cache(self) -> None:
        """外部修改心理状态后作废缓存，下次进入工作台时重读最新分布。"""
        self._psych_generation += 1
        self._last_psych = None

    def sync_vault_state(self) -> None:
        """轮询或事件触发的锁态同步：一旦锁定立即清空敏感展示，解锁则补加载。"""
        unlocked = self._is_vault_unlocked()
        self._last_vault_unlocked = unlocked
        if not unlocked:
            if (
                self._last_psych is not None
                or self._psych_chart is not None
                or self._psych_stack.currentIndex() != 0
                or self._psych_todo_shown
            ):
                self._clear_psych_state()
        elif self._last_psych is None and self.isVisible():
            self.refresh_psych()

    def set_user(self, username: str) -> None:
        self._generation += 1
        self._psych_generation += 1
        self._lottery_generation += 1
        self._username = username
        self._sync_effective_display_name()
        self._last_overview = None
        self._last_lottery = None
        self._clear_psych_state()
        self._update_greeting()
        self._present_empty("正在读取…" if username else "登录后查看")
        self._present_lottery_empty("正在读取可抽池…" if username else "登录后使用")
        if self.isVisible() and self._username:
            self.refresh()

    def refresh_display_name(self, display_name: str = "") -> None:
        """展示名或称号开关变更后即时刷新工作台抬头问候语。"""
        self._sync_effective_display_name(display_name)
        self._update_greeting()

    def _date_prefix(self) -> str:
        now = datetime.now()
        weekday = _WEEKDAY_ZH[now.weekday()]
        return f"{now.year} 年 {now.month} 月 {now.day} 日 · 星期{weekday}"

    def _update_greeting(self) -> None:
        if not self._username:
            self._greeting_line.set_greeting("欢迎")
            self._last_verse = ""
            self._today_brief.setText(f"{self._date_prefix()} · 登录后查看班级与学业概览")
            return
        now = datetime.now()
        season = (now.month % 12) // 3
        verses = SEASONAL_LINES[(season - 1) % 4]
        self._last_verse = choice([line for line in verses if line != self._last_verse])
        shown_name = self._display_name or self._username
        self._greeting_line.set_greeting(
            self._last_verse,
            f"现在{now.month}月",
            shown_name,
            _greeting(now.hour),
            raw_name=self._raw_display_name if self._title_active else "",
            title_active=self._title_active,
        )
        self._update_today_brief(self._last_overview)

    def _update_today_brief(self, overview: Overview | None) -> None:
        prefix = self._date_prefix()
        if not self._username:
            self._today_brief.setText(f"{prefix} · 登录后查看班级与学业概览")
            return
        if overview is None:
            self._today_brief.setText(f"{prefix} · 正在汇总本账户班级名册与成绩记录")
            return
        class_count = sum(bool(name) for name, _ in overview.classes)
        if overview.students == 0 and overview.grades == 0:
            self._today_brief.setText(f"{prefix} · 当前尚未导入学生资料，可先从右侧导入首批名册")
            return
        parts = [f"在册 {overview.students:,} 人"]
        if class_count:
            parts.append(f"{class_count} 个班级")
        if overview.terms:
            parts.append(f"已录 {overview.terms} 个学期成绩")
        else:
            parts.append("待导入学期成绩")
        self._today_brief.setText(f"{prefix} · 今日概况：{'，'.join(parts)}")

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self._username:
            self._sync_effective_display_name()
        self._update_greeting()
        self._greeting_timer.start()
        self._vault_watch_timer.start()
        self.sync_vault_state()
        if self._last_overview is not None:
            self.replay_entrance_animations()
        self.refresh()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._greeting_timer.stop()
        self._vault_watch_timer.stop()
        if self._psych_chart is not None and isValid(self._psych_chart):
            self._psych_chart.close_popup()
        self.stop_all_animations()
        super().hideEvent(event)

    def refresh(self) -> None:
        if not self._username or not self.isVisible():
            return
        username = self._username
        self._generation += 1
        generation = self._generation

        def show(result: Overview) -> None:
            if isValid(self) and generation == self._generation and self._username == username:
                self._render(result)

        def failed(_error) -> None:
            if isValid(self) and generation == self._generation and self._username == username:
                self._last_overview = None
                self._present_empty("读取未完成。再次进入工作台可重试。")

        run_async(self, lambda: read_overview(self._store, username), on_done=show, on_error=failed)
        self.refresh_lottery()
        if self._is_vault_unlocked():
            self.refresh_psych()
        else:
            self._clear_psych_state()

    def refresh_psych(self) -> None:
        """读取并渲染心灵预警分布圆环；若敏感库未解锁则立即退回待解锁占位。"""
        if not self._is_vault_unlocked():
            self._clear_psych_state()
            return
        vault = self._vault
        username = self._username
        self._psych_generation += 1
        generation = self._psych_generation

        def show(result: PsychOverview | None) -> None:
            if not isValid(self) or generation != self._psych_generation:
                return
            if self._vault is not vault or self._username != username or not self._is_vault_unlocked():
                self._clear_psych_state()
                return
            if result is None:
                self._clear_psych_state()
                return
            self._render_psych(result)

        def failed(_error) -> None:
            if isValid(self) and generation == self._psych_generation:
                self._clear_psych_state()

        run_async(self, lambda: read_psych_overview(vault), on_done=show, on_error=failed)

    def refresh_lottery(self) -> None:
        """异步读取当前账户摇号可抽池状态并更新一键选人卡片。"""
        if not self._username:
            self._last_lottery = None
            self._present_lottery_empty("登录后使用")
            return
        username = self._username
        self._lottery_generation += 1
        generation = self._lottery_generation

        def show(result: LotteryOverview) -> None:
            if isValid(self) and generation == self._lottery_generation and self._username == username:
                self._render_lottery(result)

        def failed(_error) -> None:
            if isValid(self) and generation == self._lottery_generation and self._username == username:
                self._last_lottery = None
                self._present_lottery_empty("读取摇号状态未完成，点击打开摇号选人页查看。")

        run_async(self, lambda: read_lottery_overview(self._store, username), on_done=show, on_error=failed)

    def unlock_vault_and_refresh(self) -> None:
        """在心灵预警卡片直接发起解锁敏感资料库，解锁成功后即时渲染圆环。"""
        if not self._username or self._vault is None:
            return
        was_unlocked = self._is_vault_unlocked()
        if was_unlocked or unlock(self, self._vault):
            self._last_vault_unlocked = self._is_vault_unlocked()
            self.refresh_psych()
            if not was_unlocked and self._last_vault_unlocked:
                self.vault_state_changed.emit()

    def draw_one(self) -> None:
        """在工作台一键抽取一名当前符合课表避让条件的学生。"""
        if not self._username:
            return
        try:
            service = LotteryService(store=self._store, username=self._username)
            expected_round = self._last_lottery.snapshot.current_round.number if self._last_lottery else None
            service.draw(expected_round=expected_round)
        except NoEligibleStudentError:
            self._lottery_hint.setText("当前没有可抽取的学生（可能都在上课、已停用或本轮已抽完），可前往摇号选人页调整。")
            self.refresh_lottery()
            return
        except LotteryConflictError:
            self.refresh_lottery()
            self._lottery_hint.setText("摇号轮次已变化，已自动同步最新状态，请再试一次。")
            return
        except (CryptoError, OSError, ValueError) as exc:
            self._lottery_hint.setText(f"抽签未完成：{exc}")
            return
        self.refresh_lottery()
        self.lottery_changed.emit()

    def withdraw_latest(self) -> None:
        """撤回当前轮次最近一次抽签并恢复该生回可抽池。"""
        if not self._username or self._last_lottery is None or self._last_lottery.latest_event is None:
            return
        event_id = self._last_lottery.latest_event.event_id
        try:
            service = LotteryService(store=self._store, username=self._username)
            if not service.withdraw(event_id):
                self._lottery_hint.setText("该条抽签记录已撤回或轮次已结束，已刷新最新状态。")
        except (CryptoError, OSError, ValueError) as exc:
            self._lottery_hint.setText(f"撤回未完成：{exc}")
            return
        self.refresh_lottery()
        self.lottery_changed.emit()

    def _clear_layout(self, layout: QVBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

    def _clear_psych_state(self) -> None:
        """立即清除所有敏感心理统计、圆环实例与异常学生名单，切回待解锁占位。"""
        self._psych_generation += 1
        self._last_psych = None
        if self._psych_chart is not None and isValid(self._psych_chart):
            self._psych_chart.clear_data()
            self._psych_chart.hide()
            self._psych_chart.setParent(None)
            self._psych_chart.deleteLater()
            self._psych_chart = None
        self._clear_layout(self._psych_chart_host)
        self._psych_stack.setCurrentIndex(0)
        self._psych_pill.setObjectName("WorkbenchLockPill")
        self._psych_pill.setText("已锁定" if self._username else "未登录")
        self._repolish(self._psych_pill)
        self._psych_action_btn.setText("解锁敏感资料")
        self._psych_action_btn.setEnabled(bool(self._username and self._vault is not None))
        try:
            self._psych_action_btn.clicked.disconnect()
        except (TypeError, RuntimeError):
            pass
        self._psych_action_btn.clicked.connect(self.unlock_vault_and_refresh)
        self._psych_unlock_btn.setEnabled(bool(self._username and self._vault is not None))
        self._psych_locked_title.setText("敏感资料库未解锁" if self._username else "登录后解锁查看")
        self._psych_locked_hint.setText(
            "为保护学生隐私，解锁敏感资料库后方可查看心理状态统计圆环与异常关注名单。"
            if self._username
            else "请先登录辅导员账号，再解锁敏感资料库查看心理预警分布。"
        )
        self._psych_summary.setText("敏感资料已锁定，当前不展示心理状态与学生名单" if self._username else "")
        if self._last_overview is not None:
            self._rebuild_todos(self._last_overview)
        else:
            self._psych_todo_shown = False

    @staticmethod
    def _repolish(widget: QWidget) -> None:
        style = widget.style()
        if style is not None:
            style.unpolish(widget)
            style.polish(widget)

    def _render_psych(self, result: PsychOverview) -> None:
        if not self._is_vault_unlocked():
            self._clear_psych_state()
            return
        same_as_last = result == self._last_psych
        self._last_psych = result

        self._psych_action_btn.setText("前往成长档案")
        self._psych_action_btn.setEnabled(True)
        try:
            self._psych_action_btn.clicked.disconnect()
        except (TypeError, RuntimeError):
            pass
        self._psych_action_btn.clicked.connect(self.archive_requested.emit)

        if result.alert_count > 0:
            self._psych_pill.setObjectName("WorkbenchAlertPill")
            self._psych_pill.setText(f"异常关注 {result.alert_count} 人")
        else:
            self._psych_pill.setObjectName("WorkbenchStatusPill")
            self._psych_pill.setText("已解锁")
        self._repolish(self._psych_pill)

        if not same_as_last or self._psych_chart is None:
            if self._psych_chart is not None and isValid(self._psych_chart):
                self._psych_chart.clear_data()
                self._psych_chart = None
            self._clear_layout(self._psych_chart_host)
            if result.total_students > 0 and result.segments:
                chart = PsychRingChart(result.segments)
                chart.set_allow_offscreen(self._allow_offscreen_anim)
                chart.student_selected.connect(self._on_psych_student_selected)
                self._psych_chart = chart
                self._psych_chart_host.addWidget(chart)
            else:
                empty_label = label("暂无在册学生，导入名单后可统计心理状态分布。", "WorkbenchCaption")
                empty_label.setMinimumHeight(152)
                empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
                _set_label_color(empty_label, COLOR_WB_NEUTRAL_SUBTLE)
                self._psych_chart_host.addWidget(empty_label)
        self._psych_stack.setCurrentIndex(1)

        if result.total_students <= 0:
            self._psych_summary.setText("暂无在册学生")
        elif result.alert_count > 0:
            self._psych_summary.setText(
                f"在册 {result.total_students:,} 人中，共 {result.alert_count:,} 人需心理关注 · 悬停或点击异常扇区查看名单"
            )
        else:
            self._psych_summary.setText(
                f"已统计 {result.total_students:,} 名在册学生，当前暂未标记异常关注对象"
            )
        if self._last_overview is not None:
            self._rebuild_todos(self._last_overview)

    def _on_psych_student_selected(self, sid: str) -> None:
        if not self._is_vault_unlocked():
            self._clear_psych_state()
            return
        if sid:
            self.student_details_requested.emit(sid)

    def _draw_ring(self, layout: QVBoxLayout, rows, unit: str, empty: str) -> WorkbenchRingChart | None:
        self._clear_layout(layout)
        if rows:
            chart = WorkbenchRingChart(rows, unit)
            chart.set_allow_offscreen(self._allow_offscreen_anim)
            layout.addWidget(chart)
            return chart
        empty_label = label(empty, "WorkbenchCaption")
        empty_label.setMinimumHeight(152)
        empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _set_label_color(empty_label, COLOR_WB_NEUTRAL_SUBTLE)
        layout.addWidget(empty_label)
        return None

    def _draw_charts(self, classes, empty_class: str) -> None:
        for old in self._ring_charts:
            if isValid(old):
                old.stop_animation()
        self._ring_charts = []
        class_ring = self._draw_ring(self._class_chart, classes, "人", empty_class)
        if class_ring is not None:
            self._ring_charts.append(class_ring)

    def _present_lottery_empty(self, message: str) -> None:
        self._lottery_round_pill.setText("第 1 轮")
        self._lottery_hint.setText(message)
        self._lottery_badge.set_student("", active=False)
        self._lottery_winner_name.setText("等待抽签")
        self._lottery_winner_meta.setText("完成名单导入后，可在此一键随机抽取在册学生。")
        self._lottery_draw_btn.setEnabled(False)
        self._lottery_withdraw_btn.setEnabled(False)

    def _render_lottery(self, result: LotteryOverview) -> None:
        self._last_lottery = result
        total = len(result.preview.candidates)
        eligible = len(result.preview.eligible)
        round_no = result.preview.round_number
        self._lottery_round_pill.setText(f"第 {round_no} 轮 · 可抽 {eligible}/{total}")

        if total == 0:
            self._lottery_hint.setText("尚未建立在册学生名册，导入学生后即可开启摇号。")
        elif result.preview.missing_first_monday:
            self._lottery_hint.setText("检测到周次课表但未设首周周一，按每周有课避让。")
        elif eligible == 0:
            self._lottery_hint.setText("当前无可抽学生（均在上课、已停用或本轮已抽中），可前往摇号页换轮或强制抽取。")
        else:
            self._lottery_hint.setText(f"当前可抽 {eligible} 名在册学生，点击下方按钮立即随机选人。")

        self._lottery_draw_btn.setEnabled(eligible > 0)
        latest = result.latest_event
        self._lottery_withdraw_btn.setEnabled(latest is not None)
        if latest is not None:
            info = result.students.get(latest.student_id, {})
            name = info.get("name") or _bare_student_id(latest.student_id)
            cls = info.get("class_name") or "未分班"
            bare_sid = _bare_student_id(latest.student_id)
            stamp = latest.drawn_at.strftime("%H:%M:%S")
            mode_text = "强制抽取" if latest.forced else "课表避让"
            self._lottery_badge.set_student(name, active=True)
            self._lottery_winner_name.setText(name)
            self._lottery_winner_meta.setText(f"{bare_sid} · {cls} · {stamp} · {mode_text}")
        else:
            self._lottery_badge.set_student("", active=False)
            self._lottery_winner_name.setText("等待抽签")
            self._lottery_winner_meta.setText("本轮尚未产生有效抽签记录，点击「一键选人」开始。")

    def _rebuild_todos(self, overview: Overview | None, empty_message: str = "") -> None:
        for row in self._todo_rows:
            if isValid(row):
                row.stop_animation()
        self._todo_rows = []
        self._clear_layout(self._todo_layout)

        if overview is None:
            self._psych_todo_shown = False
            placeholder = label(empty_message or "登录后自动生成工作提醒", "WorkbenchCaption")
            placeholder.setMinimumHeight(42)
            _set_label_color(placeholder, COLOR_WB_NEUTRAL_SUBTLE)
            self._todo_layout.addWidget(placeholder)
            self._todo_summary.setText("工作提醒")
            return

        entries: list[tuple[str, str, str, object]] = []
        if overview.students == 0:
            entries.append(("尚未建立学生名册，建议先导入学生基础资料与联系方式", "去导入", "primary", self.import_requested.emit))
        if overview.grades == 0:
            entries.append(("尚未导入学期成绩单，导入后可开展加权分析与奖学金测算", "去分析", "secondary", self.grades_requested.emit))
        if not overview.regulations:
            entries.append(("学校规章库为空，可补充奖惩办法与学业预警制度文件", "去收录", "accent", self.knowledge_requested.emit))
        psych_alert_entry: tuple[str, str, str, object] | None = None
        if self._is_vault_unlocked() and self._last_psych is not None and self._last_psych.alert_count > 0:
            psych_alert_entry = (
                f"当前有 {self._last_psych.alert_count:,} 名在册学生处于心理关注状态，建议跟进谈话记录",
                "看档案",
                "accent",
                self.archive_requested.emit,
            )
            entries.append(psych_alert_entry)
        self._psych_todo_shown = psych_alert_entry is not None and psych_alert_entry in entries[:3]

        if not entries:
            entries.append(
                (
                    f"已维护 {overview.students:,} 名在册学生，可在成长档案中持续跟进谈话记录",
                    "看档案",
                    "primary",
                    self.archive_requested.emit,
                )
            )
            entries.append(
                (
                    f"已累计 {overview.grades:,} 条成绩记录，可前往成绩透析复核预警与奖学金",
                    "查成绩",
                    "secondary",
                    self.grades_requested.emit,
                )
            )
            self._todo_summary.setText("常规工作指引 · 各项基础数据已齐备")
        else:
            self._todo_summary.setText(f"待处理事项 · 共 {len(entries)} 项")

        for title, action_text, tone, callback in entries[:3]:
            row = WorkbenchTodoRow(title, action_text, tone=tone)
            row.allow_offscreen = self._allow_offscreen_anim
            row.clicked.connect(callback)
            self._todo_rows.append(row)
            self._todo_layout.addWidget(row)

    def _present_empty(self, message: str) -> None:
        self._draw_charts((), message)
        self._population.setText("")
        self._recent.clear()
        self._recent.hide()
        self._pill_rules.set_value("—")
        self._pill_import.set_value("—")
        self._rebuild_todos(None, message)
        for card in self._metric_cards:
            card.set_metric(None, "", animate=False)
        self._update_today_brief(None)

    def _render(self, result: Overview) -> None:
        same_as_last = result == self._last_overview
        self._last_overview = result
        self._update_today_brief(result)

        class_count = sum(bool(name) for name, _ in result.classes)
        metric_payloads = (
            (result.students, f"另有 {result.archived:,} 人已归档" if result.archived else "全部在册正常跟进"),
            (class_count, "已关联班级分群" if class_count else "等待导入班级信息"),
            (result.grades, "本地加密历史成绩库" if result.grades else "尚未导入成绩单"),
            (result.terms, f"最新：{result.term_counts[-1][0]}" if result.term_counts else "等待导入首学期"),
        )
        for card, (value, subtitle) in zip(self._metric_cards, metric_payloads):
            card.set_metric(value, subtitle, animate=not same_as_last)

        self._pill_rules.set_value(f"{len(result.regulations)} 份")
        self._pill_import.set_value(result.last_import[:10] if result.last_import else "暂无记录")

        if not same_as_last:
            display_classes = [(name or "未分班", count) for name, count in result.classes[:5]]
            if len(result.classes) > 5:
                display_classes.append(
                    (f"其余 {len(result.classes) - 5} 组", sum(count for _, count in result.classes[5:]))
                )
            self._draw_charts(display_classes, "暂无在册学生。")

        self._population.setText(
            f"在册 {result.students:,} 人，另有 {result.archived:,} 人已归档"
            if result.archived
            else (f"共覆盖 {class_count} 个班级，暂无归档学生" if result.students else "")
        )

        self._rebuild_todos(result)

        recent_text = f"最近资料导入 · {result.last_import}" if result.last_import else ""
        self._recent.setText(recent_text)
        self._recent.setVisible(bool(recent_text))
