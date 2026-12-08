"""成长档案的跨学期个人专属侧写。"""

from dataclasses import replace
import logging

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPlainTextEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from core.crypto_store import CryptoError
from core.database import StudentStore
from core.gpa import DEFAULT_SCHEME, credit_of, resolve_scheme, scheme_label
from core.party import (
    PARTY_STAGES,
    PartyMembership,
    load_party_workspace,
    student_party_memberships,
)
from ui.academic_context import AcademicContext
from ui.anim import make_card
from ui.materials import BreathingIndicator, make_glass_card, make_page_hero
from ui.pages.profile_shared import (
    course_rows_from_archive, format_credit, format_score, group_grades_by_term, history_rows_for,
    rows_gpa, rows_weighted_mean, score_is_failed,
)
from ui.widgets.party_badge import PartyStageBadge
from ui.widgets.profile_reading import ProfileDocument, profile_scroll
from ui.workbench_widgets import TaskDialog, button, review_table, unlock

logger = logging.getLogger(__name__)
_STAGE_PRIORITY = {stage: index for index, stage in enumerate(PARTY_STAGES)}


def _pick_primary_membership(memberships: list[PartyMembership]) -> PartyMembership:
    """多支部时按发展阶段由高到低选出主展示阶段，同阶段保留建支部顺序。"""
    return max(memberships, key=lambda m: _STAGE_PRIORITY.get(m.stage, -1))


def _format_membership_line(membership: PartyMembership) -> str:
    org_text = (
        f"{membership.org_path} / {membership.branch_name}"
        if membership.org_path
        else membership.branch_name
    )
    parts = [f"{org_text}：{membership.stage}"]
    if membership.year:
        parts.append(f"学年度 {membership.year}")
    if membership.since:
        parts.append(f"确立 {membership.since}")
    return " · ".join(parts)


def _number(value: float | None, precision: int = 2) -> str:
    return "—" if value is None else f"{value:.{precision}f}"


class StudentOverviewPage(QWidget):
    back_requested = Signal()
    semester_requested = Signal(str)
    model_settings_requested = Signal()
    interview_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._store = None
        self._username = ""
        self.vault = None
        self._sid = ""
        self._academic_context: AcademicContext | None = None
        self._terms: list[str] = []
        self._gpa_scheme = resolve_scheme(DEFAULT_SCHEME)
        self._grouped = []
        self._overall = []
        self._generated_review = ""
        self._manual_review = ""
        self._review_was_unlocked = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 8, 4)
        layout.setSpacing(14)
        hero = make_page_hero()
        hero_box = QVBoxLayout(hero)
        hero_box.setContentsMargins(20, 14, 20, 16)
        hero_box.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(10)
        back = QPushButton("‹ 返回档案")
        back.setObjectName("Ghost")
        back.setMinimumHeight(34)
        back.clicked.connect(self.back_requested.emit)
        header.addWidget(back)
        header.addStretch()
        interviews = QPushButton("谈话记录")
        interviews.setObjectName("Ghost")
        interviews.setMinimumHeight(34)
        interviews.clicked.connect(self.interview_requested.emit)
        header.addWidget(interviews)
        header.addWidget(BreathingIndicator("amber", size=11))
        self._talk = QPushButton("全学期 AI 分析")
        self._talk.setObjectName("Primary")
        self._talk.setMinimumHeight(34)
        self._talk.clicked.connect(self._open_chat)
        header.addWidget(self._talk)
        hero_box.addLayout(header)

        title = QLabel("个人专属侧写")
        title.setObjectName("PageHeroTitle")
        hero_box.addWidget(title)
        identity_row = QHBoxLayout()
        identity_row.setSpacing(8)
        self._identity = QLabel("")
        self._identity.setObjectName("PageHeroSub")
        self._identity.setWordWrap(True)
        identity_row.addWidget(self._identity, 1)
        # 党员发展阶段标识（红底金字 + 金色呼吸光；未标记时隐藏）
        self._party_badge = PartyStageBadge()
        self._party_badge.setVisible(False)
        identity_row.addWidget(self._party_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        # 所属支部、学年度与正式确立时间（接入 student_party_memberships）
        self._party_meta = QLabel("")
        self._party_meta.setObjectName("ProfileMeta")
        self._party_meta.setTextFormat(Qt.TextFormat.PlainText)
        self._party_meta.setWordWrap(True)
        self._party_meta.setVisible(False)
        identity_row.addWidget(self._party_meta, 0, Qt.AlignmentFlag.AlignVCenter)
        hero_box.addLayout(identity_row)
        layout.addWidget(hero)

        summary = make_glass_card(object_name="ProfilePortrait", reveal=True, tone="primary")
        metrics = QHBoxLayout(summary)
        metrics.setContentsMargins(18, 14, 18, 14)
        self._metrics = []
        for caption in ("已导入", "累计加权均分", "累计 GPA", "最近变化"):
            column = QVBoxLayout()
            label = QLabel(caption)
            label.setObjectName("ProfileMeta")
            value = QLabel("—")
            value.setObjectName("H2")
            value.setWordWrap(True)
            column.addWidget(label)
            column.addWidget(value)
            metrics.addLayout(column, 1)
            self._metrics.append(value)
        self._metrics[1].setToolTip("按必修和限选课程的学分加权。")
        layout.addWidget(summary)

        review = make_glass_card(object_name="ProfilePanel", reveal=True, tone="verification")
        review_box = QVBoxLayout(review)
        review_box.setContentsMargins(18, 14, 18, 14)
        review_header = QHBoxLayout()
        review_title = QLabel("全面总评")
        review_title.setObjectName("H2")
        review_header.addWidget(review_title, 1)
        self._review_kind = QLabel("自动统计")
        self._review_kind.setObjectName("ProfileMeta")
        review_header.addWidget(self._review_kind)
        self._edit_review_button = button("编辑总评", self._edit_review)
        review_header.addWidget(self._edit_review_button)
        review_box.addLayout(review_header)
        self._review_text = ProfileDocument()
        self._review_text.setReadOnly(True)
        self._review_text.setMinimumHeight(116)
        self._review_text.setMaximumHeight(156)
        review_box.addWidget(self._review_text)
        layout.addWidget(review)

        panel = make_glass_card(object_name="ProfilePanel", reveal=True, tone="primary")
        box = QVBoxLayout(panel)
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(10)
        section = QLabel("各学期")
        section.setObjectName("H2")
        box.addWidget(section)
        self._scheme_caption = QLabel()
        self._scheme_caption.setObjectName("ProfileMeta")
        self._scheme_caption.setWordWrap(True)
        self._scheme_caption.setTextFormat(Qt.TextFormat.PlainText)
        box.addWidget(self._scheme_caption)
        self._empty = QLabel("暂无成绩记录。")
        self._empty.setObjectName("Muted")
        box.addWidget(self._empty)
        self._table = QTableWidget(0, 5)
        self._table.setObjectName("courseTable")
        self._table.setHorizontalHeaderLabels(("学期", "有成绩课程", "加权均分", "GPA", "挂科"))
        review_table(self._table)
        self._table.verticalHeader().setDefaultSectionSize(34)
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._table.cellDoubleClicked.connect(self._open_term)
        self._table.itemSelectionChanged.connect(self._sync_selection)
        box.addWidget(self._table, 1)
        self._semester = QPushButton("查看所选学期")
        self._semester.setObjectName("Primary")
        self._semester.setMinimumHeight(34)
        self._semester.clicked.connect(lambda: self._open_term(self._table.currentRow()))
        box.addWidget(self._semester, alignment=Qt.AlignmentFlag.AlignRight)
        layout.addWidget(panel, 1)
        outer.addWidget(profile_scroll(body))
        self._review_timer = QTimer(self, interval=650)
        self._review_timer.timeout.connect(self._check_review_lock)
        self._edit_review_button.setEnabled(False)

    def set_gpa_scheme(self, scheme) -> None:
        self._gpa_scheme = resolve_scheme(scheme)
        self._render_summary(keep_selection=True)

    def set_context(self, store, username: str, student, class_name: str = "") -> None:
        self._store, self._username = store, username
        self._sid = student.student_id
        record = StudentStore(store=store, username=username).get(self._sid) if store and username else None
        record = record or {}
        birth = str(record.get("birth_date") or "").strip()
        age = str(record.get("age") or "").strip()
        aging = f"出生 {birth}" if birth else (f"年龄 {age}" if age else "")
        # 姓名/性别以学生主档为准（资料页编辑后下一次打开即可见新值）
        identity = [
            str(record.get("name") or student.student or ""),
            student.student_id,
            class_name,
            str(record.get("gender") or ""),
            aging,
        ]
        self._manual_review = ""
        self._identity.setText("  ·  ".join(part for part in identity if part))
        self.refresh_party_membership(record=record)
        rows = course_rows_from_archive(student)
        if rows:
            effective = replace(student, records=student.calculation_records)
            overall = course_rows_from_archive(effective)
        else:
            rows = history_rows_for(store, username, student.student_id)
            overall = rows
        self._grouped = group_grades_by_term(rows)
        self._overall = overall
        self._render_summary()
        self._edit_review_button.setEnabled(bool(self.vault and self._sid))
        self._load_review()

    def refresh_party_membership(self, *, record: dict | None = None) -> None:
        """从 ``student_party_memberships`` 读取该生多支部党建信息并刷新抬头。

        仅当尚未建立任何党支部时，兼容回退到学生主档的旧版 ``party_stage`` 字段。
        """
        memberships: list[PartyMembership] = []
        has_branches = False
        if self._store is not None and self._username and self._sid:
            try:
                memberships = student_party_memberships(self._store, self._username, self._sid)
                if not memberships:
                    has_branches = bool(load_party_workspace(self._store, self._username).branches)
            except Exception:  # noqa: BLE001 - 读失败不阻断个人侧写展示
                logger.warning("读取个人侧写党员支部信息失败", exc_info=True)

        if memberships:
            primary = _pick_primary_membership(memberships)
            self._party_badge.set_stage(primary.stage)
            self._party_badge.setVisible(True)
            if len(memberships) == 1:
                m = memberships[0]
                branch_desc = f"{m.branch_name}（{m.org_path}）" if m.org_path else m.branch_name
                meta_parts = [branch_desc]
                if m.year:
                    meta_parts.append(f"学年度 {m.year}")
                if m.since:
                    meta_parts.append(f"确立 {m.since}")
                meta_text = " · ".join(meta_parts)
                tip = " · ".join([m.stage, *meta_parts])
            else:
                summary = "、".join(f"{m.branch_name}（{m.stage}）" for m in memberships)
                extra: list[str] = []
                if primary.year:
                    extra.append(f"学年度 {primary.year}")
                if primary.since:
                    extra.append(f"确立 {primary.since}")
                meta_text = f"共 {len(memberships)} 个支部：{summary}"
                if extra:
                    meta_text = f"{meta_text} · {' · '.join(extra)}"
                tip = "\n".join(_format_membership_line(m) for m in memberships)
            self._party_meta.setText(meta_text)
            self._party_meta.setVisible(True)
            self._party_badge.setToolTip(tip)
            self._party_meta.setToolTip(tip)
            return

        if has_branches:
            self._party_badge.set_stage("")
            self._party_badge.setVisible(False)
            self._party_meta.setText("")
            self._party_meta.setVisible(False)
            self._party_badge.setToolTip("")
            self._party_meta.setToolTip("")
            return

        if record is None and self._store is not None and self._username and self._sid:
            record = StudentStore(store=self._store, username=self._username).get(self._sid) or {}
        record = record or {}
        stage = str(record.get("party_stage") or "").strip()
        year = str(record.get("party_year") or "").strip()
        since = str(record.get("party_since") or "").strip()
        self._party_badge.set_stage(stage)
        self._party_badge.setVisible(bool(stage))
        meta_parts = []
        if year:
            meta_parts.append(f"学年度 {year}")
        if since:
            meta_parts.append(f"确立 {since}")
        self._party_meta.setText(" · ".join(meta_parts))
        self._party_meta.setVisible(bool(stage and meta_parts))
        tip = " · ".join([stage, *meta_parts]) if stage else ""
        self._party_badge.setToolTip(tip)
        self._party_meta.setToolTip(tip)

    def showEvent(self, event):
        super().showEvent(event)
        self._load_review()
        self._review_timer.start()

    def hideEvent(self, event):
        self._review_timer.stop()
        self._manual_review = ""
        self._display_review()
        super().hideEvent(event)

    def _check_review_lock(self):
        unlocked = bool(self.vault and self.vault.unlocked)
        if unlocked != self._review_was_unlocked:
            self._load_review()

    def _load_review(self):
        self._review_was_unlocked = bool(self.vault and self.vault.unlocked)
        self._manual_review = ""
        if self._review_was_unlocked and self._sid:
            try:
                self._manual_review = str(self.vault.student(self._sid).get("comprehensive_review") or "")
            except (CryptoError, OSError):
                pass
        self._display_review()

    def _display_review(self):
        self._review_kind.setText("已编辑" if self._manual_review else "自动统计")
        self._review_text.setPlainText(self._manual_review or self._generated_review)

    def _edit_review(self):
        vault, sid = self.vault, self._sid
        if not sid or not unlock(self, vault):
            return
        try:
            existing = vault.student(sid).get("comprehensive_review") or ""
        except (CryptoError, OSError) as error:
            QMessageBox.warning(self, "全面总评", str(error))
            return
        dialog = TaskDialog(self, "编辑全面总评")
        dialog.resize(660, 430)
        generated = self._generated_review
        editor = QPlainTextEdit(existing or generated)
        dialog.body.addWidget(editor, 1)
        dialog.body.addWidget(dialog.status)
        actions = QHBoxLayout()
        actions.addWidget(button("恢复自动总评", lambda: editor.setPlainText(generated)))
        actions.addStretch()
        actions.addWidget(button("取消", dialog.reject))

        def save():
            text = editor.toPlainText().strip()
            if len(text) > 20_000:
                dialog.status.setText("总评最多 20000 字符。")
                return

            def write():
                def change(record):
                    if text and text != generated:
                        record["comprehensive_review"] = text
                    else:
                        record.pop("comprehensive_review", None)
                vault.update(sid, change)
                vault.audit("comprehensive_review_update", sid)

            dialog.execute(write, lambda _: dialog.accept(), "正在保存总评…")

        actions.addWidget(button("保存总评", save, "Primary"))
        dialog.body.addLayout(actions)
        guard = QTimer(dialog, interval=600)
        guard.timeout.connect(lambda: dialog.reject() if not vault.unlocked else None)
        guard.start()
        dialog.exec()
        editor.clear()
        dialog.deleteLater()
        self._load_review()

    def _render_summary(self, *, keep_selection: bool = False) -> None:
        selected_row = self._table.currentRow() if keep_selection and self._table.selectedItems() else -1
        scheme_name = scheme_label(self._gpa_scheme)
        self._scheme_caption.setText(f"GPA 方案 · {scheme_name}")
        self._metrics[2].setToolTip(scheme_name)
        precision = self._gpa_scheme["round"]
        table = []
        context = []
        details = []
        for term, courses in self._grouped:
            count = sum(row["score"] is not None for row in courses)
            weighted = rows_weighted_mean(courses)
            gpa = rows_gpa(courses, self._gpa_scheme)
            failed = sum(score_is_failed(row["score"]) for row in courses)
            label = term or "未标注学期"
            table.append((term, label, count, weighted, gpa, failed))
            context.append(f"{label}：有成绩 {count} 门，加权均分 {_number(weighted)}，"
                           f"GPA {_number(gpa, precision)}，挂科 {failed} 门。")
            lines = []
            for row in sorted(courses, key=lambda item: not score_is_failed(item["score"])):
                course = " ".join(row["course"].split())
                score = format_score(row["score"]) if row["score"] is not None else "无成绩"
                credit = format_credit(row["credit"])
                kind = row["category"] or "类别未录入"
                lines.append((course, f"{label}｜{course}｜{kind}｜学分 {credit}｜成绩 {score}"))
            details.append((label, tuple(lines)))

        # 完整学年与对应的分学期归档同在时，累计和变化用既有归档口径去重。
        effective_terms = {row.get("term") or row.get("semester") or "" for row in self._overall}
        averages = [mean for term, _, _, mean, _, _ in table
                    if term in effective_terms and mean is not None]
        delta = f"{averages[-1] - averages[-2]:+.2f}" if len(averages) > 1 else "—"
        for label, value in zip(self._metrics, (
            f"{len(table)} 个学期", _number(rows_weighted_mean(self._overall)),
            _number(rows_gpa(self._overall, self._gpa_scheme), precision), delta,
        )):
            label.setText(value)

        self._terms = [term for term, *_ in table]
        self._table.clearSelection()
        self._table.setRowCount(len(table))
        for index, (_, term, count, weighted, gpa, failed) in enumerate(table):
            for col, value in enumerate((term, str(count), _number(weighted), _number(gpa, precision), str(failed))):
                cell = QTableWidgetItem(value)
                cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self._table.setItem(index, col, cell)
        if 0 <= selected_row < len(table):
            self._table.selectRow(selected_row)
        self._empty.setVisible(not table)
        self._table.setVisible(bool(table))
        self._semester.setVisible(bool(table))
        self._sync_selection()
        self._generated_review = self._summarize_terms(table, effective_terms, precision)
        self._display_review()
        self._academic_context = AcademicContext(
            "\n".join([f"GPA 方案：{scheme_name}。加权均分采用必修与限选。",
                       "各学期统计如下。完整学年与分学期记录可能重叠，累计范围以总评为准。",
                       *context, f"自动总评：{self._generated_review}"]),
            tuple(details),
        ) if context else None
        self._talk.setEnabled(bool(context) or self.vault is not None)

    def _summarize_terms(self, table, effective_terms, precision: int) -> str:
        included = [row for row in table if row[0] in effective_terms and row[2] > 0]
        if not included:
            return "暂无可用于总评的成绩。"
        keys = {row[0] for row in included}
        rows = [row for row in self._overall
                if (row.get("term") or row.get("semester") or "") in keys and row.get("score") is not None]
        means = [row[3] for row in included if row[3] is not None]
        change = f"{means[-1] - means[0]:+.2f} 分" if len(means) > 1 else "—"
        span = "、".join(row[1] for row in included)
        credits = sum(credit_of(row.get("credit")) or 0 for row in rows)
        failed = sum(score_is_failed(row.get("score")) for row in rows)
        return (
            f"纳入 {len(included)} 个有成绩学期：{span}\n"
            f"有成绩 {len(rows)} 门 · 学分合计 {credits:g} · 挂科 {failed} 门\n"
            f"加权均分 {_number(rows_weighted_mean(rows))} · "
            f"GPA {_number(rows_gpa(rows, self._gpa_scheme), precision)} · 首尾均分变化 {change}"
        )

    def _sync_selection(self) -> None:
        row = self._table.currentRow()
        self._semester.setEnabled(0 <= row < len(self._terms) and bool(self._terms[row])
                                  and bool(self._table.selectedItems()))

    def _open_term(self, row: int, _column: int = 0) -> None:
        if 0 <= row < len(self._terms) and self._terms[row]:
            self.semester_requested.emit(self._terms[row])

    def _open_chat(self) -> None:
        if self.vault is not None:
            from ui.grounded_chat_dialog import GroundedChatDialog

            dialog = GroundedChatDialog(self, self.vault, self._sid, self._academic_context,
                                        self.model_settings_requested.emit)
            dialog.question.setText("请结合全部已导入学期给出总评和下一阶段建议。")
            dialog.exec()
            return
        from ui.chat_dialog import ChatDialog

        if self._academic_context is None:
            return
        dialog = ChatDialog(
            self, academic_context=self._academic_context,
            system_prompt="结合全学期成绩解释表现、风险和改进建议。"
                          "区分缺考零分与未录入，资料缺失时如实说明。",
        )
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.show()
        dialog.input_edit.setPlainText("请根据全部已导入学期，给出综合总评、优势、风险和下一阶段建议。")
