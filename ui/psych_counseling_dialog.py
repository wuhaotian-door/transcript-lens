"""心理辅导信息登记、回访表 —— 可编辑文档对话框与心理状态配色工具。"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from pathlib import Path
import re

from PySide6.QtCore import QSignalBlocker, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.crypto_store import CryptoError
from core.database import StudentStore
from core.psych_counseling import (
    CounselingForm,
    CounselingRecord,
    FORM_TITLE,
    LOCKED_CONTACT_HINT,
    build_counseling_form,
    counseling_contacts,
    export_counseling_docx,
    load_counseling_records,
    save_counseling_record,
)
from ui.intentions import student_key
from ui.tokens import (
    COLOR_DANGER,
    COLOR_DANGER_TEXT,
    COLOR_INK,
    COLOR_INK_HEADING,
    COLOR_INK_MUTED,
    COLOR_INK_SUBTLE,
    COLOR_LINE,
    COLOR_LINE_DARK,
    COLOR_PAGE_BG,
    COLOR_PRIMARY,
    COLOR_PRIMARY_LIGHT,
    COLOR_SUCCESS,
    COLOR_SURFACE,
    COLOR_SURFACE_ALT,
    COLOR_WARNING,
    COLOR_WARNING_TEXT,
    COLOR_WB_ACCENT,
    COLOR_WB_ACCENT_BG,
    COLOR_WB_ACCENT_BORDER,
    COLOR_WB_ACCENT_DARK,
    COLOR_WB_SECONDARY_BG,
    COLOR_WB_SECONDARY_BORDER,
    COLOR_WB_SECONDARY_DARK,
)
from ui.workbench_widgets import unlock

__all__ = [
    "PsychCounselingDialog",
    "default_export_filename",
    "format_psych_timestamp",
    "psych_tone_palette",
]

_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_CN_DATE_RE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
_ISO_DATE_RE = re.compile(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})")


def psych_tone_palette(tone: str) -> tuple[str, str, str, str]:
    """返回心理状态对应的 (色点, 文字, 柔和底色, 边框色)，全部取自设计令牌。"""
    mapping: dict[str, tuple[str, str, str, str]] = {
        "muted": (COLOR_INK_SUBTLE, COLOR_INK_MUTED, COLOR_SURFACE_ALT, COLOR_LINE),
        "success": (COLOR_SUCCESS, COLOR_WB_SECONDARY_DARK, COLOR_WB_SECONDARY_BG, COLOR_WB_SECONDARY_BORDER),
        "warning": (COLOR_WARNING, COLOR_WARNING_TEXT, COLOR_WB_ACCENT_BG, COLOR_WB_ACCENT_BORDER),
        "amber": (COLOR_WB_ACCENT, COLOR_WB_ACCENT_DARK, COLOR_WB_ACCENT_BG, COLOR_WB_ACCENT_BORDER),
        "danger": (COLOR_DANGER, COLOR_DANGER_TEXT, COLOR_SURFACE_ALT, COLOR_DANGER),
    }
    return mapping.get(tone, mapping["muted"])


def format_psych_timestamp(stamp: str) -> str:
    """将 ISO 时间戳规范为易读的本地日期时间字符串。"""
    text = str(stamp or "").strip()
    if not text:
        return ""
    try:
        return datetime.fromisoformat(text).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return text[:16]


def _sanitize_filename_part(value: str, fallback: str) -> str:
    cleaned = _INVALID_FILENAME_CHARS.sub("", str(value or "").strip())
    cleaned = re.sub(r"\s+", "", cleaned)
    return cleaned or fallback


def _extract_filename_date(text: str, today: date | None = None) -> str:
    raw = str(text or "").strip()
    for pattern in (_CN_DATE_RE, _ISO_DATE_RE):
        matched = pattern.search(raw)
        if matched:
            try:
                year, month, day = (int(part) for part in matched.groups())
                return date(year, month, day).strftime("%Y-%m-%d")
            except ValueError:
                pass
    return (today or date.today()).strftime("%Y-%m-%d")


def default_export_filename(form: CounselingForm, *, today: date | None = None) -> str:
    """生成 Word 导出默认文件名：心理辅导记录-姓名-日期.docx。"""
    name_part = _sanitize_filename_part(form.name, "未命名")
    date_part = _extract_filename_date(form.consultation_date, today=today)
    return f"心理辅导记录-{name_part}-{date_part}.docx"


def _make_action_button(text: str, callback, role: str = "Ghost") -> QPushButton:
    btn = QPushButton(text)
    btn.setObjectName(role)
    btn.setMinimumHeight(34)
    btn.setAutoDefault(False)
    btn.setDefault(False)
    btn.clicked.connect(callback)
    return btn


class PsychCounselingDialog(QDialog):
    """按登记、回访表模板排版的可编辑心理辅导文档对话框。"""

    record_saved = Signal(str)

    def __init__(
        self,
        parent: QWidget | None,
        vault,
        student_id_or_key: str,
        *,
        student: Mapping | None = None,
        record_id: str | None = None,
        today: date | None = None,
    ) -> None:
        super().__init__(parent)
        self.vault = vault
        self._today = today
        self._student_row = self._resolve_student_row(student_id_or_key, student)
        bare_sid = str(self._student_row.get("student_id") or student_id_or_key or "").strip().removeprefix("sid:")
        student_name = str(self._student_row.get("name") or self._student_row.get("student") or "").strip()
        self._student_key = student_key(bare_sid, student_name)
        self._records: list[CounselingRecord] = []
        self._current_record_id: str | None = None
        self._was_unlocked = bool(self.vault and self.vault.unlocked)
        self._loaded_form: CounselingForm | None = None
        self._lock_epoch = 0
        self._loading = False

        self.setWindowTitle(FORM_TITLE)
        self.resize(840, 740)
        self.setMinimumSize(700, 560)

        self._build_ui()
        self._reload_from_vault(select_record_id=record_id)

        self._lock_guard = QTimer(self, interval=500)
        self._lock_guard.timeout.connect(self._check_vault_state)
        self._lock_guard.start()

    def _resolve_student_row(self, student_id_or_key: str, provided: Mapping | None) -> dict:
        row: dict = dict(provided) if isinstance(provided, Mapping) else {}
        if self.vault is not None and getattr(self.vault, "store", None) is not None and getattr(self.vault, "username", ""):
            try:
                loaded = StudentStore(store=self.vault.store, username=self.vault.username).get(student_id_or_key)
                if isinstance(loaded, Mapping):
                    merged = dict(loaded)
                    merged.update({k: v for k, v in row.items() if v not in ("", None)})
                    row = merged
            except Exception:  # noqa: BLE001
                pass
        if not row.get("student_id"):
            row["student_id"] = str(student_id_or_key or "").strip().removeprefix("sid:")
        return row

    def _build_ui(self) -> None:
        self.setStyleSheet(
            f"QDialog {{ background: {COLOR_PAGE_BG}; }}"
            f"QFrame#PsychPaper {{ background: {COLOR_SURFACE}; border: 1px solid {COLOR_LINE}; border-radius: 10px; }}"
            f"QFrame#PsychTableGrid {{ background: {COLOR_LINE_DARK}; border: 1px solid {COLOR_LINE_DARK}; }}"
            f"QFrame#PsychCell {{ background: {COLOR_SURFACE}; border: none; }}"
            f"QFrame#PsychVerticalCell {{ background: {COLOR_SURFACE_ALT}; border: none; }}"
            f"QLabel#PsychDocTitle {{ color: {COLOR_INK_HEADING}; font-size: 20px; font-weight: 700; }}"
            f"QLabel#PsychCellLabel {{ color: {COLOR_INK_HEADING}; font-size: 13px; font-weight: 600; }}"
            f"QLabel#PsychVerticalLabel {{ color: {COLOR_INK_HEADING}; font-size: 14px; font-weight: 600; }}"
            f"QFrame#PsychLockBanner {{ background: {COLOR_WB_ACCENT_BG}; border: 1px solid {COLOR_WB_ACCENT_BORDER}; border-radius: 8px; }}"
            f"QLabel#PsychLockHint {{ color: {COLOR_WARNING_TEXT}; font-size: 12px; }}"
            f"QLineEdit#PsychCellInput {{ background: transparent; color: {COLOR_INK}; border: 1px solid transparent; border-radius: 4px; padding: 4px 6px; font-size: 13px; }}"
            f"QLineEdit#PsychCellInput:focus {{ background: {COLOR_PRIMARY_LIGHT}; border: 1px solid {COLOR_PRIMARY}; }}"
            f"QPlainTextEdit#PsychContentInput {{ background: transparent; color: {COLOR_INK}; border: 1px solid transparent; border-radius: 4px; padding: 6px; font-size: 13px; }}"
            f"QPlainTextEdit#PsychContentInput:focus {{ background: {COLOR_PRIMARY_LIGHT}; border: 1px solid {COLOR_PRIMARY}; }}"
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 16, 20, 16)
        outer.setSpacing(12)

        # 顶部历史记录切换栏
        toolbar = QHBoxLayout()
        toolbar.setSpacing(10)
        history_label = QLabel("记录切换")
        history_label.setObjectName("H3")
        history_label.setTextFormat(Qt.TextFormat.PlainText)
        toolbar.addWidget(history_label)

        self.record_combo = QComboBox()
        self.record_combo.setMinimumHeight(34)
        self.record_combo.setMinimumWidth(260)
        self.record_combo.currentIndexChanged.connect(self._on_record_selected)
        toolbar.addWidget(self.record_combo, 1)

        self.new_record_btn = _make_action_button("新建记录", self._start_new_record)
        toolbar.addWidget(self.new_record_btn)
        outer.addLayout(toolbar)

        # 敏感资料库锁定提示横幅
        self.lock_banner = QFrame()
        self.lock_banner.setObjectName("PsychLockBanner")
        banner_layout = QHBoxLayout(self.lock_banner)
        banner_layout.setContentsMargins(14, 8, 14, 8)
        banner_layout.setSpacing(10)
        self.lock_hint_label = QLabel(LOCKED_CONTACT_HINT)
        self.lock_hint_label.setObjectName("PsychLockHint")
        self.lock_hint_label.setTextFormat(Qt.TextFormat.PlainText)
        self.lock_hint_label.setWordWrap(True)
        banner_layout.addWidget(self.lock_hint_label, 1)
        self.unlock_btn = _make_action_button("解锁资料", self._unlock_vault)
        banner_layout.addWidget(self.unlock_btn)
        self.lock_banner.hide()
        outer.addWidget(self.lock_banner)

        # 中央纸张滚动区
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        paper_host = QWidget()
        paper_host_layout = QVBoxLayout(paper_host)
        paper_host_layout.setContentsMargins(0, 0, 4, 0)
        paper_host_layout.setSpacing(0)

        paper = QFrame()
        paper.setObjectName("PsychPaper")
        paper_layout = QVBoxLayout(paper)
        paper_layout.setContentsMargins(28, 22, 28, 24)
        paper_layout.setSpacing(16)

        self.doc_title_label = QLabel(FORM_TITLE)
        self.doc_title_label.setObjectName("PsychDocTitle")
        self.doc_title_label.setTextFormat(Qt.TextFormat.PlainText)
        self.doc_title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        paper_layout.addWidget(self.doc_title_label)

        table_frame = QFrame()
        table_frame.setObjectName("PsychTableGrid")
        grid = QGridLayout(table_frame)
        grid.setContentsMargins(1, 1, 1, 1)
        grid.setSpacing(1)
        for col, stretch in enumerate((17, 26, 37, 46, 45)):
            grid.setColumnStretch(col, stretch)

        self.name_input = self._make_line_edit("姓名")
        self.gender_input = self._make_line_edit("性别")
        self.age_input = self._make_line_edit("年龄")
        self.class_input = self._make_line_edit("班级")
        self.student_phone_input = self._make_line_edit("学生本人电话")
        self.emergency_phone_input = self._make_line_edit("父亲或母亲电话")
        self.main_problem_input = self._make_line_edit("填写本次辅导关注的主要问题")
        self.teacher_input = self._make_line_edit("辅导老师")
        self.date_input = self._make_line_edit("例如：2025 年 3 月 27 日")
        self.content_input = QPlainTextEdit()
        self.content_input.setObjectName("PsychContentInput")
        self.content_input.setPlaceholderText("填写心理辅导过程、沟通要点、评估情况与后续回访安排")
        self.content_input.setMinimumHeight(230)
        self.content_input.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.fields = {
            "name": self.name_input,
            "gender": self.gender_input,
            "age": self.age_input,
            "class_name": self.class_input,
            "student_phone": self.student_phone_input,
            "emergency_phone": self.emergency_phone_input,
            "main_problem": self.main_problem_input,
            "teacher": self.teacher_input,
            "consultation_date": self.date_input,
            "content": self.content_input,
        }

        # 第 1 行（4 格）：姓名、性别、年龄、班级
        grid.addWidget(self._build_field_cell("姓名：", self.name_input), 0, 0, 1, 2)
        grid.addWidget(self._build_field_cell("性别：", self.gender_input), 0, 2, 1, 1)
        grid.addWidget(self._build_field_cell("年龄：", self.age_input), 0, 3, 1, 1)
        grid.addWidget(self._build_field_cell("班级：", self.class_input), 0, 4, 1, 1)

        # 第 2 行（2 格）：联系电话、紧急联系人电话
        grid.addWidget(self._build_field_cell("联系电话：", self.student_phone_input), 1, 0, 1, 3)
        grid.addWidget(self._build_field_cell("紧急联系人电话：", self.emergency_phone_input), 1, 3, 1, 2)

        # 第 3 行（通栏）：主要问题
        grid.addWidget(self._build_field_cell("主要问题：", self.main_problem_input), 2, 0, 1, 5)

        # 第 4-5 行：左侧纵向合并「辅导内容」竖排栏 + 右侧上格（辅导老师 / 咨询时间）+ 右侧下格（辅导内容）
        vertical_cell = QFrame()
        vertical_cell.setObjectName("PsychVerticalCell")
        vertical_box = QVBoxLayout(vertical_cell)
        vertical_box.setContentsMargins(6, 12, 6, 12)
        self.vertical_title_label = QLabel("辅\n导\n内\n容")
        self.vertical_title_label.setObjectName("PsychVerticalLabel")
        self.vertical_title_label.setTextFormat(Qt.TextFormat.PlainText)
        self.vertical_title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        vertical_box.addWidget(self.vertical_title_label, 1)
        grid.addWidget(vertical_cell, 3, 0, 2, 1)

        grid.addWidget(self._build_field_cell("辅导老师：", self.teacher_input), 3, 1, 1, 2)
        grid.addWidget(self._build_field_cell("咨询时间：", self.date_input), 3, 3, 1, 2)

        content_cell = QFrame()
        content_cell.setObjectName("PsychCell")
        content_layout = QVBoxLayout(content_cell)
        content_layout.setContentsMargins(8, 8, 8, 8)
        content_layout.addWidget(self.content_input, 1)
        grid.addWidget(content_cell, 4, 1, 1, 4)

        grid.setRowStretch(4, 1)
        paper_layout.addWidget(table_frame, 1)
        paper_host_layout.addWidget(paper, 1)
        scroll.setWidget(paper_host)
        outer.addWidget(scroll, 1)

        # 底部状态与按钮区（严格依次为：保存、导出 Word、关闭）
        footer = QHBoxLayout()
        footer.setSpacing(10)
        self.status_label = QLabel("")
        self.status_label.setObjectName("Muted")
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setWordWrap(True)
        footer.addWidget(self.status_label, 1)

        self.save_btn = _make_action_button("保存", self.save_record, "Primary")
        self.export_btn = _make_action_button("导出 Word", lambda: self.export_word())
        self.close_btn = _make_action_button("关闭", self.close)
        footer.addWidget(self.save_btn)
        footer.addWidget(self.export_btn)
        footer.addWidget(self.close_btn)
        outer.addLayout(footer)

    @staticmethod
    def _make_line_edit(placeholder: str) -> QLineEdit:
        edit = QLineEdit()
        edit.setObjectName("PsychCellInput")
        edit.setPlaceholderText(placeholder)
        edit.setMinimumHeight(30)
        return edit

    @staticmethod
    def _build_field_cell(caption: str, editor: QWidget) -> QFrame:
        cell = QFrame()
        cell.setObjectName("PsychCell")
        row = QHBoxLayout(cell)
        row.setContentsMargins(10, 6, 8, 6)
        row.setSpacing(4)
        title = QLabel(caption)
        title.setObjectName("PsychCellLabel")
        title.setTextFormat(Qt.TextFormat.PlainText)
        row.addWidget(title)
        row.addWidget(editor, 1)
        return cell

    def _is_vault_unlocked(self) -> bool:
        return bool(self.vault and self.vault.unlocked)

    def _teacher_name(self) -> str:
        return str(getattr(self.vault, "username", "") or "")

    def _reload_from_vault(self, *, select_record_id: str | None = None) -> None:
        unlocked = self._is_vault_unlocked()
        self._was_unlocked = unlocked
        contacts = None
        records: list[CounselingRecord] = []
        if unlocked:
            try:
                contacts = counseling_contacts(self.vault, self._student_key)
                records = load_counseling_records(self.vault, self._student_key)
            except (CryptoError, ValueError) as exc:
                self.status_label.setText(str(exc))
                contacts = None
                records = []

        self._records = records
        self._populate_record_combo(select_record_id=select_record_id)

        selected: CounselingRecord | None = None
        if select_record_id:
            for item in self._records:
                if item.id == select_record_id:
                    selected = item
                    break

        self._current_record_id = selected.id if selected is not None else None
        form = build_counseling_form(
            self._student_row,
            selected,
            contacts,
            teacher=self._teacher_name(),
            today=self._today,
        )
        self.apply_form(form)
        self._sync_lock_banner(form.hint)

    def _populate_record_combo(self, *, select_record_id: str | None = None) -> None:
        with QSignalBlocker(self.record_combo):
            self.record_combo.clear()
            if self._records:
                self.record_combo.addItem(f"新建辅导记录（已有 {len(self._records)} 份历史记录）", "")
            else:
                self.record_combo.addItem("新建辅导记录", "")
            target_index = 0
            for idx, rec in enumerate(self._records, start=1):
                stamp = format_psych_timestamp(rec.updated_at) or rec.form.consultation_date
                summary = " ".join(rec.form.main_problem.split())
                if len(summary) > 18:
                    summary = summary[:18] + "…"
                label_text = f"{stamp}　{summary}" if summary else f"{stamp}　未填主要问题"
                self.record_combo.addItem(label_text, rec.id)
                if select_record_id and rec.id == select_record_id:
                    target_index = idx
            self.record_combo.setCurrentIndex(target_index)
            self.record_combo.setEnabled(bool(self.vault and self.vault.unlocked))

    def _sync_lock_banner(self, hint: str) -> None:
        text = str(hint or "").strip()
        if text:
            self.lock_hint_label.setText(text)
            self.lock_banner.show()
        else:
            self.lock_banner.hide()

    def apply_form(self, form: CounselingForm) -> None:
        self._loading = True
        try:
            self.name_input.setText(form.name)
            self.gender_input.setText(form.gender)
            self.age_input.setText(form.age)
            self.class_input.setText(form.class_name)
            self.student_phone_input.setText(form.student_phone)
            self.emergency_phone_input.setText(form.emergency_phone)
            self.main_problem_input.setText(form.main_problem)
            self.teacher_input.setText(form.teacher)
            self.date_input.setText(form.consultation_date)
            self.content_input.setPlainText(form.content)
            self._loaded_form = self.current_form()
        finally:
            self._loading = False

    def current_form(self) -> CounselingForm:
        return CounselingForm(
            name=self.name_input.text().strip(),
            gender=self.gender_input.text().strip(),
            age=self.age_input.text().strip(),
            class_name=self.class_input.text().strip(),
            student_phone=self.student_phone_input.text().strip(),
            emergency_phone=self.emergency_phone_input.text().strip(),
            main_problem=self.main_problem_input.text().strip(),
            teacher=self.teacher_input.text().strip(),
            consultation_date=self.date_input.text().strip(),
            content=self.content_input.toPlainText().strip(),
            hint=self.lock_hint_label.text() if self.lock_banner.isVisible() else "",
        )

    def _on_record_selected(self, index: int) -> None:
        if self._loading or index < 0:
            return
        chosen_id = str(self.record_combo.itemData(index) or "")
        if not chosen_id:
            self._start_new_record()
            return
        for rec in self._records:
            if rec.id == chosen_id:
                self._current_record_id = rec.id
                contacts = counseling_contacts(self.vault, self._student_key) if (self.vault and self.vault.unlocked) else None
                form = build_counseling_form(
                    self._student_row,
                    rec,
                    contacts,
                    teacher=self._teacher_name(),
                    today=self._today,
                )
                self.apply_form(form)
                self._sync_lock_banner(form.hint)
                self.status_label.setText(f"已载入历史记录（{format_psych_timestamp(rec.updated_at)}），修改后点保存可续写。")
                return

    def _start_new_record(self) -> None:
        self._current_record_id = None
        with QSignalBlocker(self.record_combo):
            self.record_combo.setCurrentIndex(0)
        contacts = counseling_contacts(self.vault, self._student_key) if (self.vault and self.vault.unlocked) else None
        form = build_counseling_form(
            self._student_row,
            None,
            contacts,
            teacher=self._teacher_name(),
            today=self._today,
        )
        self.apply_form(form)
        self._sync_lock_banner(form.hint)
        self.status_label.setText("已切换为新建辅导记录。")

    @staticmethod
    def _merge_unlocked_draft(
        baseline: CounselingForm | None,
        draft: CounselingForm,
        reloaded: CounselingForm,
    ) -> CounselingForm:
        """合并解锁前的手工编辑与解锁后自动填入的数据，空缺联系方式由敏感库补填。"""
        contact_fields = {"student_phone", "emergency_phone"}
        merged: dict[str, str] = {"hint": reloaded.hint}
        for name in (
            "name",
            "gender",
            "age",
            "class_name",
            "student_phone",
            "emergency_phone",
            "main_problem",
            "teacher",
            "consultation_date",
            "content",
        ):
            draft_val = getattr(draft, name)
            reloaded_val = getattr(reloaded, name)
            base_val = getattr(baseline, name) if baseline is not None else ""
            edited = draft_val != base_val if baseline is not None else bool(draft_val)
            if name in contact_fields:
                merged[name] = draft_val if (edited and draft_val) else reloaded_val
            else:
                merged[name] = draft_val if edited else reloaded_val
        return CounselingForm(**merged)

    def _unlock_vault(self) -> None:
        if not unlock(self, self.vault):
            return
        # 合并锁定态下用户已编辑的任意字段，同时自动补填空缺联系方式并刷新历史列表
        baseline = self._loaded_form
        draft = self.current_form()
        self._reload_from_vault(select_record_id=self._current_record_id)
        reloaded = self.current_form()
        merged = self._merge_unlocked_draft(baseline, draft, reloaded)
        self.apply_form(merged)
        self.status_label.setText("敏感资料库已解锁，已自动填入联系方式并保留已编辑内容。")

    def _check_vault_state(self) -> None:
        unlocked = self._is_vault_unlocked()
        if self._was_unlocked and not unlocked:
            # 锁库保护：立刻清空屏幕上的电话、问题、辅导内容与历史列表
            self._was_unlocked = False
            self._lock_epoch += 1
            self._records = []
            self._current_record_id = None
            self._populate_record_combo()
            cleared = build_counseling_form(
                self._student_row,
                None,
                None,
                teacher=self._teacher_name(),
                today=self._today,
            )
            self.apply_form(cleared)
            self._sync_lock_banner(cleared.hint)
            self.status_label.setText("敏感资料库已锁定，已清空敏感内容。")

    def save_record(self) -> CounselingRecord | None:
        if self.vault is None:
            QMessageBox.warning(self, "无法保存", "当前账号的敏感资料库未就绪。")
            return None
        if not self.vault.unlocked and not unlock(self, self.vault):
            return None
        form = self.current_form()
        try:
            saved = save_counseling_record(
                self.vault,
                self._student_key,
                form,
                record_id=self._current_record_id,
            )
        except (CryptoError, ValueError, OSError) as exc:
            QMessageBox.warning(self, "保存失败", str(exc))
            return None
        self._current_record_id = saved.id
        self._was_unlocked = True
        self._loaded_form = self.current_form()
        self._records = load_counseling_records(self.vault, self._student_key)
        self._populate_record_combo(select_record_id=saved.id)
        self._sync_lock_banner("")
        self.status_label.setText(f"已加密保存（{format_psych_timestamp(saved.updated_at)}）。")
        self.record_saved.emit(saved.id)
        return saved

    def export_word(self, target_path: str | Path | None = None) -> Path | None:
        if self._was_unlocked and not self._is_vault_unlocked():
            self._check_vault_state()
            self.status_label.setText("敏感资料库已锁定，已取消导出，请重新解锁后再试。")
            return None

        started_unlocked = self._is_vault_unlocked()
        lock_epoch = self._lock_epoch
        suggested = default_export_filename(self.current_form(), today=self._today)
        if target_path is None:
            chosen, _ = QFileDialog.getSaveFileName(
                self,
                "导出心理辅导记录",
                suggested,
                "Word 文档 (*.docx)",
            )
            if not chosen:
                if started_unlocked and not self._is_vault_unlocked():
                    self._check_vault_state()
                return None
            destination = Path(chosen)
        else:
            destination = Path(target_path)

        # 选路径返回后复查锁态：若本轮导出期间发生过锁定，立即清屏、取消导出并提示重新解锁
        if started_unlocked and (not self._is_vault_unlocked() or self._lock_epoch != lock_epoch):
            self._check_vault_state()
            self.status_label.setText("敏感资料库已锁定，已取消导出，请重新解锁后再试。")
            return None

        form = self.current_form()
        if destination.suffix.lower() != ".docx":
            destination = destination.with_suffix(".docx")

        try:
            written = export_counseling_docx(form, destination)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "导出失败", str(exc))
            return None
        self.status_label.setText(f"已导出 Word 文档：{written.name}")
        return written

    def refresh_from_vault(self) -> None:
        self._reload_from_vault(select_record_id=self._current_record_id)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._lock_guard.stop()
        super().closeEvent(event)
