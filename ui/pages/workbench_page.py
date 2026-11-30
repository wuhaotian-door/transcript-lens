"""工作台看板：问候与今日概况、关键指标与进度环、今日待办与快捷入口。"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from html import escape
from random import choice

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontInfo, QFontMetrics, QPalette
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from core.archival import semester_rank
from core.database import GradeHistoryDB, StudentStore
from core.knowledge import KnowledgeLibrary
from core.student_import import BATCHES
from core.user_store import load_user_json
from ui.materials import AmbientSurfaceFrame, BreathingIndicator, make_glass_card
from ui.tokens import (
    COLOR_WB_MASTHEAD_GOLD,
    COLOR_WB_MASTHEAD_MUTED,
    COLOR_WB_NEUTRAL_MUTED,
    COLOR_WB_NEUTRAL_SUBTLE,
    COLOR_WB_NEUTRAL_TRACK,
)
from ui.widgets.profile_reading import profile_scroll
from ui.widgets.workbench_ring import WorkbenchRingChart
from ui.workbench_widgets import (
    AnimatedMetricNumber,
    WorkbenchMetricCard,
    WorkbenchQuickActionCard,
    WorkbenchSummaryPill,
    WorkbenchTodoRow,
    button,
    label,
)
from ui.workers import run_async

SEASONAL_LINES = (
    ("春风又绿江南岸", "等闲识得东风面", "春色满园关不住"),
    ("小荷才露尖尖角", "映日荷花别样红", "接天莲叶无穷碧"),
    ("晴空一鹤排云上", "霜叶红于二月花", "停车坐爱枫林晚"),
    ("晚来天欲雪", "墙角数枝梅", "千山鸟飞绝"),
)

_WEEKDAY_ZH = ("一", "二", "三", "四", "五", "六", "日")


def _greeting(hour: int) -> str:
    for upper, text in ((5, "夜深了"), (11, "早上好"), (18, "欢迎回来"), (23, "晚上好")):
        if hour < upper:
            return text
    return "夜深了"


def _set_label_color(widget: QLabel, color_hex: str) -> None:
    pal = widget.palette()
    pal.setColor(QPalette.ColorRole.WindowText, QColor(color_hex))
    widget.setPalette(pal)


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
        self.set_greeting("欢迎")

    def set_greeting(self, verse: str, month: str = "", username: str = "", salutation: str = "") -> None:
        self._greeting = verse, month, " ".join(username.split()), salutation
        self._fit()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        verse, month, username, salutation = self._greeting
        if not month:
            self.setText(escape(verse))
            self.setToolTip("")
            return
        prefix, separator = f"{verse} ～ ", " · "
        full = f"{prefix}{month}{separator}{username}，{salutation}"
        metrics = QFontMetrics(self.font())
        month_metrics = QFontMetrics(self._month_font)
        salutation_metrics = QFontMetrics(self._salutation_font)
        family = escape(QFontInfo(self._salutation_font).family())
        avail = max(0, self.contentsRect().width())

        salutation_html = (
            f'<span style="font-family:\'{family}\'; '
            f'font-size:{self._salutation_font.pixelSize()}px">{escape(salutation)}</span>'
        )
        core_width = metrics.horizontalAdvance(f"{username}，") + salutation_metrics.horizontalAdvance(salutation)
        full_width = (
            metrics.horizontalAdvance(prefix + separator)
            + month_metrics.horizontalAdvance(month)
            + core_width
        )

        # 优先保证账号名与问候语完整显示，空间不足时先省略月份、再压缩或省略诗句段
        if avail <= 0 or full_width <= avail:
            self.setText(
                f'{escape(prefix)}<span style="font-size:{self._month_font.pixelSize()}px">{escape(month)}</span>'
                f'{escape(separator + username)}，{salutation_html}'
            )
            self.setToolTip("")
            return

        sep_w = metrics.horizontalAdvance(separator)
        rem_for_verse = avail - core_width - sep_w
        if rem_for_verse >= metrics.horizontalAdvance("一二…"):
            shown_verse = (
                verse
                if metrics.horizontalAdvance(verse) <= rem_for_verse
                else metrics.elidedText(verse, Qt.TextElideMode.ElideRight, rem_for_verse)
            )
            self.setText(f"{escape(shown_verse + separator + username)}，{salutation_html}")
            self.setToolTip(full)
            return

        if core_width <= avail:
            self.setText(f"{escape(username)}，{salutation_html}")
            self.setToolTip(full)
            return

        name_budget = max(0, avail - metrics.horizontalAdvance("，") - salutation_metrics.horizontalAdvance(salutation))
        shown_name = metrics.elidedText(username, Qt.TextElideMode.ElideRight, name_budget)
        self.setText(f"{escape(shown_name)}，{salutation_html}")
        self.setToolTip(full)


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


class WorkbenchPage(QWidget):
    grades_requested = Signal()
    archive_requested = Signal()
    import_requested = Signal()
    knowledge_requested = Signal()
    models_requested = Signal()

    def __init__(self, store, parent=None) -> None:
        super().__init__(parent)
        self._store = store
        self._username = ""
        self._generation = 0
        self._last_overview: Overview | None = None
        self._ring_charts: list[WorkbenchRingChart] = []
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

        # 3. 中部下行：2 列对称进度环栅格（班级分布 / 各学期成绩记录）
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

        terms_card, term_layout = self._panel(
            "各学期成绩记录",
            action_text="打开成绩透析",
            action_callback=self.grades_requested.emit,
            tone="secondary",
        )
        self._term_chart = QVBoxLayout()
        self._term_chart.setContentsMargins(0, 2, 0, 2)
        self._term_chart.setSpacing(6)
        term_layout.addLayout(self._term_chart, 1)
        self._term_summary = label("", "WorkbenchCaption")
        self._term_summary.setWordWrap(True)
        self._term_summary.setFixedHeight(20)
        _set_label_color(self._term_summary, COLOR_WB_NEUTRAL_MUTED)
        term_layout.addWidget(self._term_summary)
        rings_grid.addWidget(terms_card, 0, 1)

        rings_grid.setColumnStretch(0, 1)
        rings_grid.setColumnStretch(1, 1)
        page.addLayout(rings_grid)

        # 4. 下部：今日待办与学校规章（左） + 快捷入口（右），7:5 自适应栅格
        bottom_grid = QGridLayout()
        bottom_grid.setContentsMargins(0, 0, 0, 0)
        bottom_grid.setHorizontalSpacing(14)
        bottom_grid.setVerticalSpacing(14)

        todo_card, todo_box = self._panel("今日待办与学校规章", tone="accent", reveal=False)
        todo_header = QHBoxLayout()
        todo_header.setContentsMargins(0, 0, 0, 0)
        todo_header.setSpacing(8)
        self._todo_summary = label("工作提醒", "WorkbenchCaption")
        _set_label_color(self._todo_summary, COLOR_WB_NEUTRAL_MUTED)
        todo_header.addWidget(self._todo_summary, 1)
        todo_box.addLayout(todo_header)

        self._todo_layout = QVBoxLayout()
        self._todo_layout.setContentsMargins(0, 0, 0, 0)
        self._todo_layout.setSpacing(8)
        todo_box.addLayout(self._todo_layout)

        divider = QFrame()
        divider.setFixedHeight(1)
        divider.setAutoFillBackground(True)
        div_pal = divider.palette()
        div_pal.setColor(QPalette.ColorRole.Window, QColor(COLOR_WB_NEUTRAL_TRACK))
        divider.setPalette(div_pal)
        todo_box.addWidget(divider)

        rules_header = QHBoxLayout()
        rules_header.setContentsMargins(0, 2, 0, 0)
        rules_header.setSpacing(8)
        rules_title = label("学校规章", "H3")
        rules_header.addWidget(rules_title)
        self._rules_count = label("", "WorkbenchCaption")
        _set_label_color(self._rules_count, COLOR_WB_NEUTRAL_MUTED)
        rules_header.addWidget(self._rules_count, 1)
        rules_header.addWidget(button("管理学校规章", self.knowledge_requested.emit))
        todo_box.addLayout(rules_header)

        self._rules = QListWidget()
        self._rules.setObjectName("WorkbenchRules")
        self._rules.setMinimumHeight(112)
        self._rules.setMaximumHeight(164)
        self._rules.setWordWrap(True)
        self._rules.setMouseTracking(True)
        todo_box.addWidget(self._rules, 1)

        self._rules_spacer = QWidget()
        self._rules_spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        todo_box.addWidget(self._rules_spacer, 1)
        bottom_grid.addWidget(todo_card, 0, 0)

        quick_card, quick_box = self._panel("快捷入口", tone="primary", reveal=False)
        quick_hint = label("常用辅导员业务与本地工具一键直达", "WorkbenchCaption")
        _set_label_color(quick_hint, COLOR_WB_NEUTRAL_MUTED)
        quick_box.addWidget(quick_hint)

        quick_grid = QGridLayout()
        quick_grid.setContentsMargins(0, 4, 0, 4)
        quick_grid.setHorizontalSpacing(12)
        quick_grid.setVerticalSpacing(12)
        quick_specs = (
            ("成长档案", "名册管理、个人侧写与谈话", "archive", "primary", self.archive_requested.emit),
            ("成绩透析", "多口径加权与奖学金测算", "analysis", "secondary", self.grades_requested.emit),
            ("学校规章", "制度检索与政策依据管理", "knowledge", "accent", self.knowledge_requested.emit),
            ("模型中心", "本地模型下载与推理配置", "models", "neutral", self.models_requested.emit),
        )
        for idx, (title, subtitle, glyph, tone, callback) in enumerate(quick_specs):
            action_card = WorkbenchQuickActionCard(title, subtitle, glyph=glyph, tone=tone)
            action_card.clicked.connect(callback)
            self._quick_cards.append(action_card)
            quick_grid.addWidget(action_card, idx // 2, idx % 2)
        quick_grid.setColumnStretch(0, 1)
        quick_grid.setColumnStretch(1, 1)
        quick_box.addLayout(quick_grid)
        quick_box.addStretch(1)

        footer_row = QHBoxLayout()
        footer_row.setContentsMargins(0, 4, 0, 0)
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
        bottom_grid.addWidget(quick_card, 0, 1)

        bottom_grid.setColumnStretch(0, 7)
        bottom_grid.setColumnStretch(1, 5)
        page.addLayout(bottom_grid)
        page.addStretch(1)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(profile_scroll(surface))
        self._present_empty("登录后查看")

    @staticmethod
    def _panel(
        title: str,
        *,
        action_text: str = "",
        action_callback=None,
        tone: str = "primary",
        reveal: bool = True,
    ) -> tuple[AmbientSurfaceFrame, QVBoxLayout]:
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
        if action_text and action_callback is not None:
            header.addWidget(button(action_text, action_callback))
        box.addLayout(header)
        return frame, box

    def set_allow_offscreen_animations(self, allow: bool) -> None:
        """测试专用：允许离屏环境下驱动数字递增与进度环扫描动画。"""
        self._allow_offscreen_anim = bool(allow)
        for card in self._metric_cards:
            card.allow_offscreen = self._allow_offscreen_anim
        for chart in self._ring_charts:
            chart.set_allow_offscreen(self._allow_offscreen_anim)
        for row in self._todo_rows:
            row.allow_offscreen = self._allow_offscreen_anim
        for card in self._quick_cards:
            card.allow_offscreen = self._allow_offscreen_anim

    @property
    def has_running_animations(self) -> bool:
        return (
            any(card.is_animating for card in self._metric_cards)
            or any(chart.is_sweeping for chart in self._ring_charts)
        )

    def replay_entrance_animations(self, *, force: bool = False) -> None:
        """重新播放工作台数字递增与进度环扫描进场动效。"""
        for card in self._metric_cards:
            card.replay_animation(force=force)
        for chart in self._ring_charts:
            chart.replay_sweep(force=force)

    def stop_all_animations(self) -> None:
        """停止本页全部进场与悬停动画，防止页面隐藏后继续消耗 CPU。"""
        for card in self._metric_cards:
            card.stop_animation()
        for chart in self._ring_charts:
            chart.stop_animation()
        for row in self._todo_rows:
            row.stop_animation()
        for card in self._quick_cards:
            card.stop_animation()

    def set_user(self, username: str) -> None:
        self._generation += 1
        self._username = username
        self._last_overview = None
        self._update_greeting()
        self._present_empty("正在读取…" if username else "登录后查看")
        if self.isVisible():
            self.refresh()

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
        self._greeting_line.set_greeting(
            self._last_verse, f"现在{now.month}月", self._username, _greeting(now.hour)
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
        self._update_greeting()
        self._greeting_timer.start()
        if self._last_overview is not None:
            self.replay_entrance_animations()
        self.refresh()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._greeting_timer.stop()
        self.stop_all_animations()
        super().hideEvent(event)

    def refresh(self) -> None:
        if not self._username or not self.isVisible():
            return
        username = self._username
        self._generation += 1
        generation = self._generation

        def show(result: Overview) -> None:
            if isValid(self) and generation == self._generation:
                self._render(result)

        def failed(_error) -> None:
            if isValid(self) and generation == self._generation:
                self._last_overview = None
                self._present_empty("读取未完成。再次进入工作台可重试。")

        run_async(self, lambda: read_overview(self._store, username), on_done=show, on_error=failed)

    def _clear_layout(self, layout: QVBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.hide()
                widget.deleteLater()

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

    def _draw_charts(self, classes, terms, empty_class: str, empty_terms: str) -> None:
        for old in self._ring_charts:
            if isValid(old):
                old.stop_animation()
        self._ring_charts = []
        class_ring = self._draw_ring(self._class_chart, classes, "人", empty_class)
        term_ring = self._draw_ring(self._term_chart, terms, "条", empty_terms)
        for chart in (class_ring, term_ring):
            if chart is not None:
                self._ring_charts.append(chart)

    def _rebuild_todos(self, overview: Overview | None, empty_message: str = "") -> None:
        for row in self._todo_rows:
            if isValid(row):
                row.stop_animation()
        self._todo_rows = []
        self._clear_layout(self._todo_layout)

        if overview is None:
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
            self._todo_summary.setText(f"待完善事项 · 共 {len(entries)} 项")

        for title, action_text, tone, callback in entries[:3]:
            row = WorkbenchTodoRow(title, action_text, tone=tone)
            row.allow_offscreen = self._allow_offscreen_anim
            row.clicked.connect(callback)
            self._todo_rows.append(row)
            self._todo_layout.addWidget(row)

    def _present_empty(self, message: str) -> None:
        self._draw_charts((), (), message, message)
        self._population.setText("")
        self._term_summary.setText("")
        self._rules_count.setText(message)
        self._rules.hide()
        self._rules_spacer.show()
        self._rules.clear()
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
            display_terms = list(result.term_counts[-5:])
            if result.terms > 5:
                display_terms.insert(0, ("更早学期", sum(count for _, count in result.term_counts[:-5])))
            self._draw_charts(display_classes, display_terms, "暂无在册学生。", "尚未导入成绩。")

        self._population.setText(
            f"在册 {result.students:,} 人，另有 {result.archived:,} 人已归档"
            if result.archived
            else (f"共覆盖 {class_count} 个班级，暂无归档学生" if result.students else "")
        )
        self._term_summary.setText(
            f"共覆盖 {result.terms} 个学期，累计 {result.grades:,} 条成绩"
            if result.terms
            else ""
        )

        self._rebuild_todos(result)

        has_rules = bool(result.regulations)
        self._rules_count.setText(
            f"已收录 {len(result.regulations)} 份" if has_rules else "可导入学校规章，供本地查询"
        )
        self._rules.setVisible(has_rules)
        self._rules_spacer.setVisible(not has_rules)
        self._rules.clear()
        for title, scope in result.regulations:
            item = QListWidgetItem(f"{title}\n{scope}" if scope else title, self._rules)
            item.setToolTip(f"{title} · {scope}" if scope else title)

        recent_text = f"最近资料导入 · {result.last_import}" if result.last_import else ""
        self._recent.setText(recent_text)
        self._recent.setVisible(bool(recent_text))
