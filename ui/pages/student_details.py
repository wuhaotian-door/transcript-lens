"""成长档案内的学生资料和谈话时间线。"""

import base64
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QDate, QDateTime, QSignalBlocker, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
    QGridLayout, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPlainTextEdit, QSpinBox, QSplitter, QVBoxLayout, QWidget,
)

from core.database import GradeHistoryDB, StudentStore
from core.photo_matching import index_photo, interview_vector, revoke_consent, search_interviews, set_consent
from core.psych_counseling import PsychStatus, load_psych_state, save_psych_state
from core.sensitive_vault import CONTACT_FIELDS, CONTACT_LABELS, mask_phone
from core.student_import import PHONE, encode_photo
from core.student_notes import (
    INTERVIEW_METHODS, INTERVIEW_TAGS, apply_summary, build_interview,
    filter_interviews, interview_line, restore_summary, save_summary_draft,
)
from ui.intentions import student_key
from ui.materials import BreathingIndicator, make_glass_card, make_page_hero
from ui.psych_counseling_dialog import PsychCounselingDialog, format_psych_timestamp
from ui.widgets.date_input import ThemedDateEdit, ThemedDateTimeEdit
from ui.widgets.date_input import style_calendar_popup as _style_calendar_popup
from ui.workbench_widgets import TaskDialog, button, fields, label, unlock


def _format_hhmm(stamp: str) -> str:
    text = str(stamp or "").strip()
    if not text:
        return ""
    try:
        return datetime.fromisoformat(text).strftime("%H:%M")
    except ValueError:
        return ""


def _age_text(value) -> str:
    """年龄展示：``None`` / 空串 → ""，数字 0 原样显示（0 是合法年龄，不是未填）。"""
    if value is None:
        return ""
    return str(value).strip()


#: 出生日期控件用最小日期当「未填写」哨兵：与年龄 -1 的做法同一道理，
#: 真实日期不可能是 1900-01-01，不会和已填值混淆。
BIRTH_EMPTY_DATE = QDate(1900, 1, 1)


def _format_timestamp(stamp: str) -> str:
    text = str(stamp or "").strip()
    if not text:
        return "未知时间"
    try:
        return datetime.fromisoformat(text).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return text[:16]


def edit_interview(parent, vault, sid: str, entry=None) -> bool:
    if not sid or not unlock(parent, vault):
        return False
    entry = entry or {}
    dialog = TaskDialog(parent, "谈话记录")
    guard = QTimer(dialog, interval=500)
    guard.timeout.connect(lambda: dialog.reject() if not vault.unlocked else None)
    guard.start()
    dialog.resize(620, 560)
    form = QFormLayout()

    date_edit = ThemedDateTimeEdit()
    date_edit.setDisplayFormat("yyyy-MM-dd HH:mm")
    date_edit.setCalendarPopup(True)
    _style_calendar_popup(date_edit)
    now_dt = datetime.now()
    max_dt = now_dt + timedelta(minutes=5)
    date_edit.setMaximumDateTime(QDateTime(max_dt.year, max_dt.month, max_dt.day, max_dt.hour, max_dt.minute, 59))
    initial_dt = now_dt
    if entry.get("date"):
        try:
            initial_dt = datetime.strptime(str(entry["date"]).strip(), "%Y-%m-%d %H:%M")
        except ValueError:
            initial_dt = now_dt
    date_edit.setDateTime(QDateTime(
        initial_dt.year, initial_dt.month, initial_dt.day, initial_dt.hour, initial_dt.minute, 0,
    ))

    method = QComboBox()
    method.setEditable(True)
    method.addItems(INTERVIEW_METHODS)
    method.setCurrentText(str(entry.get("method") or "面谈"))
    if method.lineEdit() is not None:
        method.lineEdit().setMaxLength(40)

    location = QLineEdit(str(entry.get("location") or ""))
    location.setMaxLength(200)
    location.setPlaceholderText("如：辅导员办公室、线上（选填）")

    participants = QLineEdit(str(entry.get("participants") or ""))
    participants.setMaxLength(200)
    participants.setPlaceholderText("如：学生本人、家长（选填）")

    existing_tags = set(entry.get("tags") or ())
    tags_box = QGridLayout()
    tags_box.setHorizontalSpacing(12)
    tags_box.setVerticalSpacing(6)
    tag_checks: dict[str, QCheckBox] = {}
    for idx, tag in enumerate(INTERVIEW_TAGS):
        cb = QCheckBox(tag)
        cb.setChecked(tag in existing_tags)
        tag_checks[tag] = cb
        tags_box.addWidget(cb, idx // 4, idx % 4)
    tags_box.setColumnStretch(4, 1)

    follow_up = QLineEdit(str(entry.get("follow_up") or ""))
    follow_up.setMaxLength(200)
    follow_up.setPlaceholderText("待办或下次跟进安排（选填）")

    form.addRow("时间", date_edit)
    form.addRow("方式", method)
    form.addRow("地点", location)
    form.addRow("参与人", participants)
    form.addRow("主题", tags_box)
    form.addRow("后续跟进", follow_up)
    dialog.body.addLayout(form)

    content = QPlainTextEdit(str(entry.get("content") or ""))
    content.setPlaceholderText("填写谈话内容（最多 20000 字符）")
    dialog.body.addWidget(content, 1)
    dialog.body.addWidget(dialog.status)
    key = entry.get("id") or uuid4().hex

    def save():
        try:
            record = build_interview(
                key,
                date_edit.dateTime().toString("yyyy-MM-dd HH:mm"),
                method.currentText(),
                content.toPlainText(),
                location=location.text(),
                participants=participants.text(),
                tags=[tag for tag, cb in tag_checks.items() if cb.isChecked()],
                follow_up=follow_up.text(),
                previous=entry,
            )
        except ValueError as exc:
            dialog.status.setText(str(exc))
            return

        def write():
            record["vector"] = interview_vector(vault.store.root, record["content"])

            def change(data):
                records = [r for r in data.get("interviews", []) if r["id"] != key]
                data["interviews"] = [*records, record]

            vault.update(sid, change)
            vault.audit("interview_update" if entry else "interview_create", sid)

        dialog.execute(write, lambda _: dialog.accept(), "正在保存谈话…")

    dialog.body.addWidget(button("保存记录", save, "Primary"))
    accepted = bool(dialog.exec())
    dialog.deleteLater()
    return accepted


class StudentProfileEditor(QDialog):
    """学生基本资料编辑：姓名 / 性别 / 出生日期 / 手动年龄。

    ★ 只改 ``StudentStore`` 主档里这几个字段；**学号不在这里改**
      （改学号必须走全量迁移，见 core.database.migrate_student_id）。
    ★ 姓名必填；性别允许留空（老档常见空性别，不能因此挡住只改姓名），
      已有但不在「男 / 女」里的特殊值原样保留。
    ★ 出生日期走 ``QDateEdit`` 下拉日历（``yyyy-MM-dd``），可留空，但不能晚于今天；
      控件最小日期 1900-01-01 是「未填写」哨兵，保存时映射回空串。
    """

    def __init__(self, parent, row: dict):
        super().__init__(parent)
        self.setWindowTitle("编辑学生基本资料")
        self.setModal(True)
        self.setMinimumWidth(430)
        self.values: dict[str, str] | None = None

        box = QVBoxLayout(self)
        box.setContentsMargins(22, 18, 22, 16)
        box.setSpacing(12)
        box.addWidget(label("编辑基本资料", "H2"))
        note = label(
            "姓名必填；性别、出生日期可留空。出生日期点击右侧日历选择，可留空。"
            "资料只保存在本机加密主档，不会上传。",
            "Muted",
        )
        note.setWordWrap(True)
        box.addWidget(note)

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)

        self.name_edit = QLineEdit(str(row.get("name") or ""))
        self.name_edit.setMaxLength(64)
        self.name_edit.setMinimumHeight(32)
        self.name_edit.setPlaceholderText("必填")
        form.addRow("姓名", self.name_edit)

        self.gender_combo = QComboBox()
        self.gender_combo.addItem("未填写", "")
        self.gender_combo.addItem("男", "男")
        self.gender_combo.addItem("女", "女")
        existing_gender = str(row.get("gender") or "").strip()
        if existing_gender and self.gender_combo.findData(existing_gender) < 0:
            # 老档 / 导入数据可能存着「男 / 女」之外的写法，原样保留而不是清空。
            self.gender_combo.addItem(existing_gender, existing_gender)
        index = self.gender_combo.findData(existing_gender)
        self.gender_combo.setCurrentIndex(index if index >= 0 else 0)
        self.gender_combo.setMinimumHeight(32)
        form.addRow("性别", self.gender_combo)

        self.birth_edit = ThemedDateEdit()
        self.birth_edit.setCalendarPopup(True)
        self.birth_edit.setDisplayFormat("yyyy-MM-dd")
        self.birth_edit.setMinimumDate(BIRTH_EMPTY_DATE)
        self.birth_edit.setMaximumDate(QDate.currentDate())
        self.birth_edit.setSpecialValueText("未填写")
        self.birth_edit.setMinimumHeight(32)
        initial_birth = QDate.fromString(str(row.get("birth_date") or "").strip(), "yyyy-MM-dd")
        if not initial_birth.isValid():
            initial_birth = BIRTH_EMPTY_DATE
        elif initial_birth > QDate.currentDate():
            # 老数据里的未来日期先夹到今天；保存时由 _validated_values 再拒绝一次。
            initial_birth = QDate.currentDate()
        self.birth_edit.setDate(initial_birth)
        _style_calendar_popup(self.birth_edit)
        birth_row = QWidget()
        birth_box = QHBoxLayout(birth_row)
        birth_box.setContentsMargins(0, 0, 0, 0)
        birth_box.setSpacing(8)
        birth_box.addWidget(self.birth_edit, 1)
        birth_clear = button("清除", lambda: self.birth_edit.setDate(BIRTH_EMPTY_DATE))
        birth_clear.setMinimumHeight(32)
        birth_box.addWidget(birth_clear)
        form.addRow("出生日期", birth_row)

        self.age_spin = QSpinBox()
        # ★ 用 -1 当「未填」哨兵：0 是合法的已填年龄，不能和空值共用一个值。
        self.age_spin.setRange(-1, 150)
        self.age_spin.setSpecialValueText("未填")
        age_text = _age_text(row.get("age"))
        self.age_spin.setValue(int(age_text) if age_text.isdigit() and int(age_text) <= 150 else -1)
        self.age_spin.setMinimumHeight(32)
        form.addRow("手动年龄", self.age_spin)

        self.note_edit = QLineEdit(str(row.get("note") or ""))
        self.note_edit.setMaxLength(200)
        self.note_edit.setPlaceholderText("备注（选填）")
        self.note_edit.setMinimumHeight(32)
        form.addRow("备注", self.note_edit)
        box.addLayout(form)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = button("取消", self.reject)
        save = button("保存", self.accept, "Primary")
        for widget in (cancel, save):
            widget.setAutoDefault(False)
            widget.setDefault(False)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        box.addLayout(buttons)

    def _validated_values(self) -> dict[str, str] | None:
        name = self.name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "资料不完整", "姓名不能为空。")
            return None
        # ★ 性别可留空：老档没有性别时，用户应当能只改姓名（#386 返工项）。
        gender = str(self.gender_combo.currentData() or "").strip()
        chosen_birth = self.birth_edit.date()
        if chosen_birth == BIRTH_EMPTY_DATE:
            birth = ""
        else:
            if chosen_birth > QDate.currentDate():  # 控件已限上限，这里仍是防线
                QMessageBox.warning(self, "出生日期不对", "出生日期不能晚于今天。")
                return None
            birth = chosen_birth.toString("yyyy-MM-dd")
        age = int(self.age_spin.value())
        return {
            "name": name,
            "gender": gender,
            "birth_date": birth,
            # -1 = 未填（清空），0 是用户明确填写的合法年龄，必须原样保存。
            "age": str(age) if age >= 0 else "",
            "note": self.note_edit.text().strip()[:200],
        }

    def accept(self) -> None:  # noqa: N802 - Qt 命名
        values = self._validated_values()
        if values is None:
            return
        self.values = values
        super().accept()


class StudentDetails(QWidget):
    back = Signal()
    model_center = Signal()
    psych_state_changed = Signal(str)
    vault_state_changed = Signal()
    #: 姓名/性别/出生日期等基本资料保存后发出（带学号），供主窗刷新名单
    profile_changed = Signal(str)

    def __init__(self, store, parent=None):
        super().__init__(parent)
        self.store = store
        self.vault = None
        self.sid = ""
        self._student_row: dict = {}
        self._term_count = 0
        self._showing = False
        self._last_vault_unlocked = False
        self._shown_field = ""
        self._loading_summary = False
        self._last_saved_summary = ""
        self._saved_psych_status = PsychStatus.UNMARKED
        self._saved_psych_note = ""
        self._all_interviews: list[dict] = []
        self._poll = QTimer(self, interval=750)
        self._poll.timeout.connect(self.check_lock)
        self._poll.start()
        self._hide_phone = QTimer(self, singleShot=True, interval=30000)
        self._hide_phone.timeout.connect(self.hide_phone)
        self._draft_timer = QTimer(self, singleShot=True, interval=2000)
        self._draft_timer.timeout.connect(self._save_summary_draft)

        box = QVBoxLayout(self)
        box.setContentsMargins(24, 18, 24, 20)
        box.setSpacing(14)

        hero = make_page_hero()
        hero_box = QVBoxLayout(hero)
        hero_box.setContentsMargins(20, 14, 20, 14)
        hero_box.setSpacing(6)

        heading = QHBoxLayout()
        heading.setSpacing(10)
        heading.addWidget(button("返回", self.back.emit))
        self._lock_dot = BreathingIndicator("muted", size=11)
        heading.addWidget(self._lock_dot)
        self.heading = label("", "PageHeroTitle")
        heading.addWidget(self.heading, 1)
        self.access = button("解锁资料", self._toggle_lock)
        heading.addWidget(self.access)
        self.counseling_btn = button("心理辅导", self._open_counseling)
        heading.addWidget(self.counseling_btn)
        self.profile_btn = button("编辑基本资料", self._edit_profile)
        heading.addWidget(self.profile_btn)
        heading.addWidget(BreathingIndicator("amber", size=10))
        heading.addWidget(button("AI 辅导", self._ai, "Primary"))
        hero_box.addLayout(heading)
        self.fact = label("", "PageHeroSub")
        self.fact.setWordWrap(True)
        hero_box.addWidget(self.fact)
        self.notice = label("照片、联系方式、心理状态、谈话记录和人工总结已锁定。", "Muted")
        self.notice.setWordWrap(True)
        hero_box.addWidget(self.notice)
        box.addWidget(hero)

        self.contents = QSplitter(Qt.Orientation.Horizontal, self)
        self.contents.setHandleWidth(12)
        box.addWidget(self.contents, 1)
        left = make_glass_card(object_name="GlassCard", reveal=True, tone="primary")
        left.setMinimumWidth(366)
        left_box = QVBoxLayout(left)
        left_box.setContentsMargins(18, 16, 18, 16)
        left_box.setSpacing(10)
        self.photo = label()
        self.photo.setObjectName("StudentPhotoBox")
        self.photo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.photo.setFixedSize(136, 170)
        left_box.addWidget(self.photo, 0, Qt.AlignmentFlag.AlignHCenter)
        photos = QHBoxLayout()
        photos.addWidget(button("更换照片", self._change_photo))
        photos.addWidget(button("放大照片", self._show_photo))
        left_box.addLayout(photos)
        contacts = QFormLayout()
        contacts.setHorizontalSpacing(14)
        contacts.setVerticalSpacing(8)
        self.hints = {}
        for field, name in zip(CONTACT_FIELDS, CONTACT_LABELS):
            row = QHBoxLayout()
            hint = label("")
            hint.setMinimumWidth(124)
            hint.setWordWrap(True)
            self.hints[field] = hint
            row.addWidget(hint, 1)
            reveal = button("查看", lambda _=False, f=field: self._reveal(f))
            copy = button("复制", lambda _=False, f=field: self._copy(f))
            for action in (reveal, copy):
                action.setMinimumWidth(max(70, action.sizeHint().width()))
                row.addWidget(action)
            contacts.addRow(name, row)
        left_box.addLayout(contacts)
        left_box.addWidget(button("编辑联系方式", self._edit_contacts))
        left_box.addStretch(1)
        face = QGridLayout()
        face.addWidget(button("记录照片匹配授权", self._record_consent), 0, 0, 1, 2)
        face.addWidget(button("撤回授权", self._revoke), 1, 0)
        face.addWidget(button("生成照片特征", self._index_face), 1, 1)
        left_box.addLayout(face)
        self.face_status = label("", "Muted")
        self.face_status.setWordWrap(True)
        left_box.addWidget(self.face_status)
        self.contents.addWidget(left)

        right = QWidget()
        right_box = QVBoxLayout(right)
        right_box.setContentsMargins(0, 0, 0, 0)
        right_box.setSpacing(14)

        psych_card = make_glass_card(object_name="GlassCard", reveal=True, tone="primary")
        psych_box = QVBoxLayout(psych_card)
        psych_box.setContentsMargins(18, 12, 18, 12)
        psych_box.setSpacing(8)
        psych_row = QHBoxLayout()
        psych_row.setSpacing(8)
        self.psych_dot = BreathingIndicator("muted", size=11)
        psych_row.addWidget(self.psych_dot)
        psych_row.addWidget(label("心理状态", "H2"))
        self.psych_status = QComboBox()
        self.psych_status.setMinimumWidth(128)
        self.psych_status.setMinimumHeight(32)
        for status_item in PsychStatus:
            self.psych_status.addItem(status_item.value, status_item.value)
        self.psych_status.currentIndexChanged.connect(self._on_psych_combo_changed)
        psych_row.addWidget(self.psych_status)
        self.psych_save_btn = button("保存状态", self._save_psych_state, "Primary")
        psych_row.addWidget(self.psych_save_btn)
        self.psych_meta = label("", "Muted")
        self.psych_meta.setWordWrap(True)
        psych_row.addWidget(self.psych_meta, 1)
        psych_box.addLayout(psych_row)

        self.psych_note = QLineEdit()
        self.psych_note.setMaxLength(500)
        self.psych_note.setMinimumHeight(32)
        self.psych_note.setPlaceholderText("填写心理状态备注（选填，仅加密保存在本机敏感资料库）")
        self.psych_note.returnPressed.connect(self._save_psych_state)
        psych_box.addWidget(self.psych_note)
        right_box.addWidget(psych_card)

        summary_card = make_glass_card(object_name="GlassCard", reveal=True, tone="verification")
        summary_box = QVBoxLayout(summary_card)
        summary_box.setContentsMargins(18, 14, 18, 14)
        summary_box.setSpacing(8)
        summary_row = QHBoxLayout()
        summary_row.addWidget(label("人工总结", "H2"))
        self.summary_status = label("", "Muted")
        summary_row.addWidget(self.summary_status, 1)
        summary_row.addWidget(button("历史版本", self._show_summary_history))
        summary_row.addWidget(button("保存总结", self._save_summary))
        summary_box.addLayout(summary_row)
        self.summary = QPlainTextEdit()
        self.summary.setPlaceholderText("记录辅导员的总结与后续安排")
        self.summary.setMaximumHeight(135)
        self.summary.textChanged.connect(self._on_summary_changed)
        summary_box.addWidget(self.summary)
        right_box.addWidget(summary_card)

        timeline_card = make_glass_card(object_name="GlassCard", reveal=True, tone="primary")
        timeline_box = QVBoxLayout(timeline_card)
        timeline_box.setContentsMargins(18, 14, 18, 14)
        timeline_box.setSpacing(10)
        timeline_box.addWidget(label("谈话记录", "H2"))

        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        self.query = QLineEdit()
        self.query.setPlaceholderText("检索该学生的谈话")
        self.query.returnPressed.connect(self._search)
        search_row.addWidget(self.query, 1)
        search_btn = button("检索", self._search)
        search_btn.setMinimumWidth(68)
        search_row.addWidget(search_btn)
        reset_btn = button("全部", self._reset_interview_filter)
        reset_btn.setMinimumWidth(68)
        search_row.addWidget(reset_btn)
        timeline_box.addLayout(search_row)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        self.method_filter = QComboBox()
        self.method_filter.addItem("全部方式", "")
        for item in INTERVIEW_METHODS:
            self.method_filter.addItem(item, item)
        self.method_filter.currentIndexChanged.connect(self._apply_interview_filter)
        filter_row.addWidget(self.method_filter)
        self.tag_filter = QComboBox()
        self.tag_filter.addItem("全部主题", "")
        for item in INTERVIEW_TAGS:
            self.tag_filter.addItem(item, item)
        self.tag_filter.currentIndexChanged.connect(self._apply_interview_filter)
        filter_row.addWidget(self.tag_filter)
        filter_row.addStretch(1)
        timeline_box.addLayout(filter_row)

        self.interviews = QListWidget()
        self.interviews.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.interviews.setWordWrap(True)
        timeline_box.addWidget(self.interviews, 1)
        self.interviews.itemActivated.connect(lambda _: self._edit_interview())
        interview_actions = QHBoxLayout()
        interview_actions.addStretch(1)
        interview_actions.addWidget(button("编辑", self._edit_interview))
        interview_actions.addWidget(button("删除", self._remove_interview))
        interview_actions.addWidget(button("新增", self.new_interview, "Primary"))
        timeline_box.addLayout(interview_actions)
        right_box.addWidget(timeline_card, 1)
        self.contents.addWidget(right)
        self.contents.setStretchFactor(0, 2)
        self.contents.setStretchFactor(1, 3)
        self.contents.hide()

    def open_student(self, vault, sid: str) -> bool:
        self.forget()
        self.vault = vault
        self._last_vault_unlocked = bool(vault is not None and vault.unlocked)
        row = StudentStore(store=self.store, username=vault.username).get(sid)
        if row is None:
            return False
        sid = sid.removeprefix("sid:")
        self.sid = sid
        self._student_row = dict(row)
        self.heading.setText(row["name"])
        grade_rows = GradeHistoryDB(store=self.store, username=vault.username).rows()
        terms = {entry["semester"] for entry in grade_rows if entry.get("student_id") in (sid, f"sid:{sid}")}
        self._term_count = len(terms)
        self._refresh_facts()
        self.refresh()
        return True

    def _refresh_facts(self) -> None:
        """重画抬头下方那行事实（学号 / 班级 / 性别 / 出生日期或年龄 / 学期数）。"""
        row = self._student_row
        parts = [self.sid, str(row.get("class_name") or "未分班"), str(row.get("gender") or "")]
        birth = str(row.get("birth_date") or "").strip()
        age = _age_text(row.get("age"))
        if birth:
            parts.append(f"出生 {birth}")
        elif age:
            parts.append(f"年龄 {age}")
        if getattr(self, "_term_count", 0):
            parts.append(f"已记录 {self._term_count} 个学期")
        self.fact.setText("　|　".join(part for part in parts if part))

    def _edit_profile(self) -> None:
        """打开「编辑基本资料」；保存动作走 :meth:`apply_profile`。"""
        if not self.sid or self.vault is None:
            return
        dialog = StudentProfileEditor(self, self._student_row)
        accepted = bool(dialog.exec())
        values = dialog.values
        dialog.deleteLater()
        if not accepted or not values:
            return
        self.apply_profile(values)

    def apply_profile(self, values: dict) -> bool:
        """写入 ``StudentStore`` 并刷新抬头；返回是否保存成功。"""
        if not self.sid or self.vault is None or not values:
            return False
        try:
            row = StudentStore(store=self.store, username=self.vault.username).update(
                self.sid, **values
            )
        except Exception as error:  # noqa: BLE001 - 校验失败/写盘失败都要给中文提示
            QMessageBox.warning(self, "保存基本资料失败", str(error))
            return False
        self._student_row = dict(row)
        self.heading.setText(str(row.get("name") or ""))
        self._refresh_facts()
        self.profile_changed.emit(self.sid)
        return True

    def _student_key(self) -> str:
        return student_key(self.sid, str(self._student_row.get("name") or ""))

    def forget(self):
        self._draft_timer.stop()
        if self.sid and self.vault is not None and self.vault.unlocked and self._showing:
            draft_text = self.summary.toPlainText().strip()
            if draft_text != self._last_saved_summary and len(draft_text) <= 20000:
                try:
                    self.vault.update(self.sid, lambda record: save_summary_draft(record, draft_text))
                except Exception:  # noqa: BLE001
                    pass
        self.sid = ""
        self._student_row = {}
        self._term_count = 0
        self._last_saved_summary = ""
        self._saved_psych_status = PsychStatus.UNMARKED
        self._saved_psych_note = ""
        self._all_interviews = []
        self._clear_sensitive()
        self.heading.clear()
        self.fact.clear()

    def _clear_sensitive(self):
        self._draft_timer.stop()
        self._hide_phone.stop()
        self._shown_field = ""
        self._showing = False
        self.contents.hide()
        self.notice.setText("照片、联系方式、心理状态、谈话记录和人工总结已锁定。")
        self.notice.show()
        self.access.setText("解锁资料")
        if hasattr(self, "_lock_dot"):
            self._lock_dot.set_tone("muted")
        self.photo.clear()
        self._saved_psych_status = PsychStatus.UNMARKED
        self._saved_psych_note = ""
        with QSignalBlocker(self.psych_status):
            self.psych_status.setCurrentIndex(0)
        self.psych_note.clear()
        self.psych_meta.clear()
        self.psych_dot.set_tone("muted")
        self._loading_summary = True
        try:
            self.summary.clear()
            self.summary_status.clear()
        finally:
            self._loading_summary = False
        self.interviews.clear()
        self.query.clear()
        with QSignalBlocker(self.method_filter):
            self.method_filter.setCurrentIndex(0)
        with QSignalBlocker(self.tag_filter):
            self.tag_filter.setCurrentIndex(0)
        self.face_status.clear()
        for hint in self.hints.values():
            hint.clear()

    def _sync_vault_signal(self, *, emit_change: bool = True) -> None:
        unlocked = bool(self.vault is not None and self.vault.unlocked)
        changed = unlocked != self._last_vault_unlocked
        self._last_vault_unlocked = unlocked
        if changed and emit_change:
            self.vault_state_changed.emit()

    def _toggle_lock(self):
        if self.vault and self.vault.unlocked:
            self.vault.lock()
            self._clear_sensitive()
            self._sync_vault_signal(emit_change=False)
            self.vault_state_changed.emit()
        elif unlock(self, self.vault):
            self.refresh()
            self._sync_vault_signal(emit_change=False)
            self.vault_state_changed.emit()

    def check_lock(self, *, emit_change: bool = True):
        unlocked = bool(self.vault is not None and self.vault.unlocked)
        if self._showing and not unlocked:
            self._clear_sensitive()
        self._sync_vault_signal(emit_change=emit_change)

    def refresh(self):
        if not self.sid or not self.vault or not self.vault.unlocked:
            self._clear_sensitive()
            return
        try:
            data = self.vault.student(self.sid)
        except Exception as error:
            self._clear_sensitive()
            self.notice.setText(str(error))
            return
        self.notice.hide()
        self.contents.show()
        self._showing = True
        self.access.setText("锁定资料")
        if hasattr(self, "_lock_dot"):
            self._lock_dot.set_tone("success")
        self._shown_field = ""
        self._paint_photo(data.get("photo", ""))
        for field, widget in self.hints.items():
            widget.setText(data.get("contacts", {}).get(field, {}).get("hint", "未登记"))

        saved_text = str(data.get("summary") or "")
        self._last_saved_summary = saved_text
        draft = data.get("summary_draft")
        self._loading_summary = True
        try:
            if isinstance(draft, dict) and str(draft.get("text") or "") != saved_text:
                self.summary.setPlainText(str(draft.get("text") or ""))
                hhmm = _format_hhmm(draft.get("saved_at", ""))
                self.summary_status.setText(
                    f"有未保存的草稿（{hhmm}），点保存总结生效" if hhmm else "有未保存的草稿，点保存总结生效"
                )
            else:
                self.summary.setPlainText(saved_text)
                hhmm = _format_hhmm(data.get("summary_updated_at", ""))
                if saved_text and hhmm:
                    self.summary_status.setText(f"已保存 {hhmm}")
                elif saved_text:
                    self.summary_status.setText("已保存")
                else:
                    self.summary_status.clear()
        finally:
            self._loading_summary = False

        self._all_interviews = list(data.get("interviews", []))
        self._apply_interview_filter()
        self._sync_psych_state()
        consent = data.get("face_consent", {})
        status = "已提取特征" if data.get("face_vector") else "尚无特征"
        self.face_status.setText(f"授权有效期至 {consent['expires']}　{status}" if consent else "此学生未授权照片匹配")

    def _sync_psych_state(self) -> None:
        if not self.sid or self.vault is None or not self.vault.unlocked:
            return
        state = load_psych_state(self.vault, self._student_key())
        self._saved_psych_status = state.status
        self._saved_psych_note = state.note
        with QSignalBlocker(self.psych_status):
            idx = self.psych_status.findData(state.status.value)
            self.psych_status.setCurrentIndex(idx if idx >= 0 else 0)
        self.psych_note.setText(state.note)
        self.psych_dot.set_tone(state.tone)
        stamp = format_psych_timestamp(state.updated_at)
        if stamp:
            self.psych_meta.setText(f"已更新 {stamp}")
        else:
            self.psych_meta.setText("当前未标记")

    def _selected_psych_status(self) -> PsychStatus:
        raw = self.psych_status.currentData()
        if isinstance(raw, PsychStatus):
            return raw
        try:
            return PsychStatus(str(raw or self.psych_status.currentText() or PsychStatus.UNMARKED.value))
        except ValueError:
            return PsychStatus.UNMARKED

    def _on_psych_combo_changed(self, _index: int) -> None:
        from core.psych_counseling import PSYCH_TONES

        selected = self._selected_psych_status()
        self.psych_dot.set_tone(PSYCH_TONES[selected])
        if selected != self._saved_psych_status:
            self.psych_meta.setText("有未保存更改，点击保存状态生效")
        else:
            self._sync_psych_state()

    def _save_psych_state(self) -> None:
        if not self.sid or not unlock(self, self.vault):
            return
        self._sync_vault_signal(emit_change=True)
        status = self._selected_psych_status()
        note = self.psych_note.text().strip()
        try:
            save_psych_state(self.vault, self._student_key(), status, note)
        except Exception as error:  # noqa: BLE001
            QMessageBox.warning(self, "保存心理状态失败", str(error))
            return
        self.refresh()
        self.psych_state_changed.emit(self.sid)

    def _open_counseling(self) -> None:
        if not self.sid or self.vault is None:
            return
        dialog = PsychCounselingDialog(
            self,
            self.vault,
            self._student_key(),
            student=self._student_row,
        )
        dialog.exec()
        dialog.deleteLater()
        self._sync_vault_signal(emit_change=True)
        if self.sid and self.vault is not None and self.vault.unlocked:
            self.refresh()

    def _pixmap(self, photo):
        image = QPixmap()
        if photo:
            image.loadFromData(base64.b64decode(photo), "JPEG")
        return image

    def _paint_photo(self, photo):
        image = self._pixmap(photo)
        if image.isNull():
            self.photo.setPixmap(QPixmap())
            self.photo.setText("缺照片")
        else:
            self.photo.setText("")
            self.photo.setPixmap(image.scaled(130, 164, Qt.AspectRatioMode.KeepAspectRatio,
                                             Qt.TransformationMode.SmoothTransformation))

    def _show_photo(self):
        if not unlock(self, self.vault):
            return
        self._sync_vault_signal(emit_change=True)
        photo = self._pixmap(self.vault.student(self.sid).get("photo"))
        if not photo.isNull():
            dialog = TaskDialog(self, "学生照片")
            widget = label()
            widget.setPixmap(photo.scaled(640, 640, Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation))
            dialog.body.addWidget(widget)
            timer = QTimer(dialog, interval=500)
            timer.timeout.connect(lambda: dialog.reject() if not self.vault.unlocked else None)
            timer.start()
            dialog.exec()

    def _change_photo(self):
        if not unlock(self, self.vault):
            return
        self._sync_vault_signal(emit_change=True)
        filename, _ = QFileDialog.getOpenFileName(self, "选择学生照片", filter="图片 (*.jpg *.jpeg *.png *.webp *.bmp)")
        if not filename:
            return

        def execute():
            photo = encode_photo(Path(filename))

            def change(record):
                record["photo"] = photo
                record.pop("face_vector", None)

            self.vault.update(self.sid, change)

        self._task("更换照片", execute)

    def _ai(self):
        if not self.sid or not self.vault:
            return
        from ui.grounded_chat_dialog import GroundedChatDialog

        GroundedChatDialog(self, self.vault, self.sid, open_models=self.model_center.emit).exec()
        self._sync_vault_signal(emit_change=True)

    def _reveal(self, field):
        self.hide_phone()
        number = self.vault.phone(self.sid, field)
        self._shown_field = field
        self.hints[field].setText(number or "未登记")
        self._hide_phone.start()

    def hide_phone(self):
        if self._shown_field and self.vault and self.vault.unlocked and self.sid:
            field = self._shown_field
            data = self.vault.student(self.sid)
            self.hints[field].setText(data.get("contacts", {}).get(field, {}).get("hint", "未登记"))
        self._shown_field = ""

    def _copy(self, field):
        value = self.vault.phone(self.sid, field, action="phone_copy")
        if value:
            QApplication.clipboard().setText(value)
            QTimer.singleShot(60000, self, lambda copied=value: self._clear_clipboard_if_matches(copied))

    @staticmethod
    def _clear_clipboard_if_matches(copied: str) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None and clipboard.text() == copied:
            clipboard.clear()

    def _edit_contacts(self):
        current = self.vault.student(self.sid).get("contacts", {})
        form = [(f, f"{name}（{current.get(f, {}).get('hint', '未登记')}）", "")
                for f, name in zip(CONTACT_FIELDS, CONTACT_LABELS)]
        values = fields(self, "填写新电话，留空保留，输入「清除」移除", form)
        if not values:
            return
        if any(value not in ("清除", "") and not PHONE.fullmatch(value) for value in values.values()):
            QMessageBox.warning(self, "电话格式", "请检查电话号码。")
            return

        def change(data):
            contacts = data.setdefault("contacts", {})
            for field, value in values.items():
                if value == "清除":
                    contacts.pop(field, None)
                elif value:
                    contacts[field] = {"hint": mask_phone(value), "cipher": self.vault.seal_phone(self.sid, field, value)}

        self._task("保存联系方式", lambda: self.vault.update(self.sid, change))

    def _on_summary_changed(self):
        if self._loading_summary or not self.sid or self.vault is None or not self.vault.unlocked:
            return
        self._draft_timer.start()

    def _save_summary_draft(self):
        if not self.sid or self.vault is None or not self.vault.unlocked:
            return
        draft_text = self.summary.toPlainText().strip()
        if len(draft_text) > 20000:
            return
        try:
            saved = [False]

            def change(record):
                saved[0] = save_summary_draft(record, draft_text)

            self.vault.update(self.sid, change)
            if saved[0]:
                self.summary_status.setText(f"草稿已自动保存 {datetime.now().strftime('%H:%M')}")
            else:
                self.summary_status.setText("已保存" if self._last_saved_summary else "")
        except Exception:  # noqa: BLE001
            pass

    def _save_summary(self):
        self._draft_timer.stop()
        summary = self.summary.toPlainText().strip()
        if len(summary) > 20000:
            QMessageBox.warning(self, "总结过长", "人工总结最多 20000 字符。")
            return

        def save():
            changed = [False]

            def change(record):
                changed[0] = apply_summary(record, summary)

            self.vault.update(self.sid, change)
            if changed[0]:
                self.vault.audit("summary_update", self.sid)

        self._task("保存总结", save)

    def _show_summary_history(self):
        if not self.sid or not unlock(self, self.vault):
            return
        self._sync_vault_signal(emit_change=True)
        history = list(self.vault.student(self.sid).get("summary_history") or [])
        if not history:
            QMessageBox.information(self, "历史版本", "暂无历史版本记录。")
            return

        dialog = TaskDialog(self, "人工总结历史版本")
        dialog.resize(620, 460)
        versions = QListWidget()
        versions.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        versions.setWordWrap(True)
        for item in history:
            body = " ".join(str(item.get("text") or "").split())
            preview = body[:28] + "…" if len(body) > 28 else body
            versions.addItem(QListWidgetItem(f"{_format_timestamp(item.get('updated_at', ''))}　{preview}"))
        dialog.body.addWidget(versions, 1)

        viewer = QPlainTextEdit()
        viewer.setReadOnly(True)
        dialog.body.addWidget(viewer, 2)

        def on_select(row: int) -> None:
            if 0 <= row < len(history):
                viewer.setPlainText(str(history[row].get("text") or ""))
            else:
                viewer.clear()

        versions.currentRowChanged.connect(on_select)
        versions.setCurrentRow(0)
        dialog.body.addWidget(dialog.status)

        actions = QHBoxLayout()
        actions.addStretch(1)
        actions.addWidget(button("关闭", dialog.reject))

        def restore_selected():
            row = versions.currentRow()
            if not 0 <= row < len(history):
                return
            if QMessageBox.question(dialog, "恢复历史版本", "确定用所选历史版本替换当前人工总结？") != QMessageBox.StandardButton.Yes:
                return

            def work():
                changed = [False]

                def change(record):
                    changed[0] = restore_summary(record, row)

                self.vault.update(self.sid, change)
                if changed[0]:
                    self.vault.audit("summary_update", self.sid)

            dialog.execute(work, lambda _: dialog.accept(), "正在恢复历史版本…")

        actions.addWidget(button("恢复此版本", restore_selected, "Primary"))
        dialog.body.addLayout(actions)
        if dialog.exec():
            self.refresh()
        dialog.deleteLater()

    def _apply_interview_filter(self):
        method = str(self.method_filter.currentData() or "")
        tag = str(self.tag_filter.currentData() or "")
        self._render_interviews(filter_interviews(self._all_interviews, method=method, tag=tag))

    def _reset_interview_filter(self):
        self.query.clear()
        with QSignalBlocker(self.method_filter):
            self.method_filter.setCurrentIndex(0)
        with QSignalBlocker(self.tag_filter):
            self.tag_filter.setCurrentIndex(0)
        self.refresh()

    def _render_interviews(self, records):
        self.interviews.clear()
        for entry in sorted(records, key=lambda row: str(row.get("date") or ""), reverse=True):
            self.interviews.addItem(interview_line(entry))
            self.interviews.item(self.interviews.count() - 1).setData(Qt.ItemDataRole.UserRole, entry["id"])

    def new_interview(self):
        self._edit_record({})

    def _edit_interview(self):
        item = self.interviews.currentItem()
        if item is None:
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        for entry in self.vault.student(self.sid).get("interviews", []):
            if entry["id"] == key:
                self._edit_record(entry)
                return

    def _edit_record(self, entry):
        edited = edit_interview(self, self.vault, self.sid, entry)
        self._sync_vault_signal(emit_change=True)
        if edited:
            self.refresh()

    def _remove_interview(self):
        item = self.interviews.currentItem()
        if item is None or QMessageBox.question(self, "删除谈话记录", "删除所选记录及其检索特征？") != QMessageBox.StandardButton.Yes:
            return
        key = item.data(Qt.ItemDataRole.UserRole)

        def remove():
            def change(data):
                data["interviews"] = [entry for entry in data.get("interviews", []) if entry["id"] != key]

            self.vault.update(self.sid, change)
            self.vault.audit("interview_delete", self.sid)

        self._task("删除谈话记录", remove)

    def _search(self):
        query = self.query.text().strip()
        if not query:
            self._apply_interview_filter()
            return
        method = str(self.method_filter.currentData() or "")
        tag = str(self.tag_filter.currentData() or "")
        self._task(
            "检索谈话",
            lambda: filter_interviews(search_interviews(self.vault, self.sid, query), method=method, tag=tag),
            self._render_interviews,
        )

    def _record_consent(self):
        data = fields(self, "记录学生单独授权", [
            ("ref", "授权记录编号", ""), ("until", "有效截止日期 YYYY-MM-DD", ""),
        ])
        if data:
            self._task("记录授权", lambda: set_consent(self.vault, self.sid, data["ref"], data["until"]))

    def _revoke(self):
        if QMessageBox.question(self, "撤回授权", "撤回后删除此学生的照片特征和本机托管副本中的对应特征。") == QMessageBox.StandardButton.Yes:
            self._task("撤回授权", lambda: revoke_consent(self.vault, self.sid))

    def _index_face(self):
        self._task("生成照片特征", lambda: index_photo(self.vault, self.sid))

    def _task(self, title, action, done=None):
        dialog = TaskDialog(self, title)
        dialog.setMinimumWidth(440)
        dialog.body.addWidget(dialog.status)
        dialog.body.addWidget(button("关闭", dialog.reject))
        result = []

        def finished(value):
            result.append(value)
            dialog.accept()

        dialog.execute(action, finished, title + "…")
        if dialog.exec():
            if done is not None:
                done(result[0])
            else:
                self.refresh()
