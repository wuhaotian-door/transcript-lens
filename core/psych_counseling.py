"""心理状态与心理辅导表单。敏感数据仅由当前账户的密码加密库读写。"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime
from enum import Enum
from io import BytesIO
from pathlib import Path
import re
from uuid import uuid4

from core.crypto_store import CryptoError, _atomic_write_bytes
from core.database import StudentStore, _parse_student_birth_date, _student_age_text, _student_id_of
from core.sensitive_vault import SensitiveVault
from core.user_store import ROSTER_WRITE_LOCK


class PsychStatus(str, Enum):
    UNMARKED = "未标记"
    GOOD = "状态良好"
    CARE = "需关注"
    PRIORITY = "重点关注"
    CRISIS = "危机干预"


PSYCH_TONES = dict(zip(PsychStatus, ("muted", "success", "warning", "amber", "danger")))
LOCKED_CONTACT_HINT = "解锁敏感资料后可自动填入电话"
FORM_TITLE = "心理辅导信息登记、回访表"


@dataclass(frozen=True, repr=False)
class PsychState:
    status: PsychStatus = PsychStatus.UNMARKED
    note: str = ""
    updated_at: str = ""

    @property
    def tone(self) -> str:
        return PSYCH_TONES[self.status]


@dataclass(frozen=True, repr=False)
class CounselingForm:
    name: str = ""
    gender: str = ""
    age: str = ""
    class_name: str = ""
    student_phone: str = ""
    emergency_phone: str = ""
    main_problem: str = ""
    teacher: str = ""
    consultation_date: str = ""
    content: str = ""
    hint: str = ""


@dataclass(frozen=True, repr=False)
class CounselingRecord:
    id: str
    form: CounselingForm
    created_at: str
    updated_at: str


def _sid_key(key: str) -> str:
    result = _student_id_of(key)
    if not result.startswith("sid:") or not result[4:].strip():
        raise ValueError("心理辅导资料需要有效学号。")
    return result


def load_psych_state(vault: SensitiveVault, key: str) -> PsychState:
    """旧档案缺少标记时返回未标记。锁定时同样不返回任何敏感标记。"""
    sid = _sid_key(key)
    with ROSTER_WRITE_LOCK:
        if not vault.unlocked:
            return PsychState()
        state = vault.student(sid).get("psych_state", {})
    return PsychState(PsychStatus(state.get("status", PsychStatus.UNMARKED)),
                      state.get("note", ""), state.get("updated_at", ""))


def load_psych_states(vault: SensitiveVault, keys: Iterable[str] | None = None) -> dict[str, PsychState]:
    """以 sid:学号为键读取指定学生，省略 keys 时读取当前账号的名单。"""
    with ROSTER_WRITE_LOCK:
        if not vault.unlocked:
            return {}
        if keys is None:
            roster = StudentStore(store=vault.store, username=vault.username)
            keys = (row["student_id"] for row in roster.rows(include_archived=True))
        return {sid: load_psych_state(vault, sid) for sid in map(_sid_key, keys)}


def save_psych_state(vault: SensitiveVault, key: str, status: PsychStatus | str,
                     note: str = "") -> PsychState:
    sid = _sid_key(key)
    state = PsychState(PsychStatus(status), note, datetime.now().isoformat(timespec="seconds"))
    vault.update(sid, lambda data: data.update(psych_state=asdict(state)))
    return state


def counseling_contacts(vault: SensitiveVault, key: str) -> dict[str, str] | None:
    """仅在解锁时返回自动填表所需的电话。None 表示资料库锁定。"""
    sid = _sid_key(key)
    with ROSTER_WRITE_LOCK:
        if not vault.unlocked:
            return None
        student = vault.phone(sid, "student_phone", action="counseling_autofill")
        father = vault.phone(sid, "father_phone", action="counseling_autofill")
        mother = "" if father else vault.phone(sid, "mother_phone", action="counseling_autofill")
    return {"student_phone": student, "father_phone": father, "mother_phone": mother}


def _age_on(student: Mapping, today: date) -> str:
    raw_birth = student.get("birth_date")
    if isinstance(raw_birth, datetime):
        raw_birth = raw_birth.date()
    try:
        birth = _parse_student_birth_date(raw_birth)
    except ValueError:
        birth = None

    if birth is None or birth > today:
        identity = "".join(str(student.get("id_number") or student.get("id_card") or "").split())
        birth = None
        if re.fullmatch(r"[0-9]{17}[0-9Xx]", identity):
            try:
                birth = datetime.strptime(identity[6:14], "%Y%m%d").date()
            except ValueError:
                pass

    if birth is not None and birth <= today:
        years = today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))
        return str(years) if years <= 150 else ""

    try:
        return _student_age_text(student.get("age"))
    except ValueError:
        return ""


def build_counseling_form(
    student: Mapping,
    record: CounselingRecord | CounselingForm | None = None,
    contacts: Mapping[str, str] | None = None,
    *,
    teacher: str = "",
    today: date | None = None,
) -> CounselingForm:
    """创建表单或恢复人工编辑的内容。contacts 为 None 时隐藏两栏电话。"""
    if record is not None and contacts is not None:
        form = record.form if isinstance(record, CounselingRecord) else record
        return replace(form, hint="")

    today = today or date.today()
    numbers = contacts or {}
    return CounselingForm(
        name=str(student.get("name") or student.get("student") or ""),
        gender=str(student.get("gender") or ""),
        age=_age_on(student, today),
        class_name=str(student.get("class_name") or ""),
        student_phone=numbers.get("student_phone", ""),
        emergency_phone=numbers.get("father_phone") or numbers.get("mother_phone") or "",
        teacher=teacher,
        consultation_date=f"{today.year} 年 {today.month} 月 {today.day} 日",
        hint=LOCKED_CONTACT_HINT if contacts is None else "",
    )


def _record(record_id: str, payload: dict) -> CounselingRecord:
    return CounselingRecord(
        record_id, CounselingForm(**payload["form"]), payload["created_at"], payload["updated_at"],
    )


def load_counseling_records(vault: SensitiveVault, key: str) -> list[CounselingRecord]:
    """读取一名学生的辅导记录，最近更新的在最前。请先解锁敏感资料库。"""
    records = vault.student(_sid_key(key)).get("counseling_records", {})
    return sorted(
        (_record(record_id, payload) for record_id, payload in records.items()),
        key=lambda record: record.updated_at, reverse=True,
    )


def save_counseling_record(
    vault: SensitiveVault, key: str, form: CounselingForm, *, record_id: str | None = None,
) -> CounselingRecord:
    """首次保存生成记录 ID，续写时传回该 ID。"""
    sid = _sid_key(key)
    target = record_id if record_id is not None else uuid4().hex
    timestamp = datetime.now().isoformat(timespec="microseconds")
    fields = asdict(form)
    del fields["hint"]

    def write(data: dict) -> None:
        records = data.setdefault("counseling_records", {})
        previous = records.get(target)
        if record_id is not None and previous is None:
            raise CryptoError("这份辅导记录已不存在，请刷新后再试。")
        records[target] = {
            "form": fields,
            "created_at": previous["created_at"] if previous else timestamp,
            "updated_at": timestamp,
        }

    saved = vault.update(sid, write)
    return _record(target, saved["counseling_records"][target])


def export_counseling_docx(form: CounselingForm, path: str | Path) -> Path:
    """将界面上用户确认的表单导出为可编辑 Word 文档。"""
    from docx import Document
    from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    destination = Path(path)
    if destination.suffix.lower() != ".docx":
        raise ValueError("请选择 .docx 文件。")

    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin = section.right_margin = Cm(2)
    section.top_margin = section.bottom_margin = Cm(2)

    for name, size in (("Normal", 11), ("Title", 16)):
        style = doc.styles[name]
        style.font.name = "宋体"
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor.from_string("000000")
        style.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "宋体")
        style.paragraph_format.space_after = Pt(0)
    title_style = doc.styles["Title"].element.get_or_add_pPr()
    border = title_style.find(qn("w:pBdr"))
    if border is not None:
        title_style.remove(border)
    title = doc.add_paragraph(FORM_TITLE, style="Title")
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_after = Pt(9)

    table = doc.add_table(rows=5, cols=5)
    table.style = "Table Grid"
    table.autofit = False
    for column, width in zip(table.columns, (1.65, 2.55, 3.66, 4.65, 4.49)):
        column.width = Cm(width)
        for cell in column.cells:
            cell.width = column.width
    for row, height in zip(table.rows, (1.2, 1.35, 1.35, 1.75, 8.7)):
        row.height = Cm(height)
        row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST

    def fill(cell, text: str, *, top: bool = False, centered: bool = False) -> None:
        cell.text = text
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.TOP if top else WD_CELL_VERTICAL_ALIGNMENT.CENTER
        paragraph = cell.paragraphs[0]
        paragraph.paragraph_format.line_spacing = 1.18
        if centered:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER

    fill(table.cell(0, 0).merge(table.cell(0, 1)), f"姓名：{form.name}")
    fill(table.cell(0, 2), f"性别：{form.gender}")
    fill(table.cell(0, 3), f"年龄：{form.age}")
    fill(table.cell(0, 4), f"班级：{form.class_name}")
    fill(table.cell(1, 0).merge(table.cell(1, 2)), f"联系电话：{form.student_phone}")
    fill(table.cell(1, 3).merge(table.cell(1, 4)), f"紧急联系人电话：{form.emergency_phone}")
    fill(table.cell(2, 0).merge(table.cell(2, 4)), f"主要问题：{form.main_problem}")
    fill(table.cell(3, 0).merge(table.cell(4, 0)), "辅\n导\n内\n容", centered=True)
    fill(table.cell(3, 1).merge(table.cell(3, 2)), f"辅导老师：{form.teacher}")
    fill(table.cell(3, 3).merge(table.cell(3, 4)), f"咨询时间：{form.consultation_date}")
    fill(table.cell(4, 1).merge(table.cell(4, 4)), form.content, top=True)

    # Word 要求表格后有结束段落，压缩该段以免长记录落在整页边界时附带空白页。
    end = doc.add_paragraph()
    end.paragraph_format.line_spacing = Pt(1)
    end.paragraph_format.space_before = Pt(0)
    end.paragraph_format.space_after = Pt(0)

    with BytesIO() as stream:
        doc.save(stream)
        _atomic_write_bytes(destination, stream.getvalue())
    return destination
