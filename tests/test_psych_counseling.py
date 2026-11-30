from dataclasses import replace
from datetime import date
from pathlib import Path
import sys

import pytest
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.ai.cloud_adapter import redact_student
from core.crypto_store import CryptoError, CryptoStore
from core.database import StudentStore
from core.psych_counseling import (
    CounselingForm, FORM_TITLE, LOCKED_CONTACT_HINT, PSYCH_TONES, PsychState, PsychStatus,
    build_counseling_form, counseling_contacts, export_counseling_docx,
    load_counseling_records, load_psych_state, load_psych_states, save_counseling_record,
    save_psych_state,
)
from core.sensitive_vault import SensitiveVault, sensitive_filename


USER = "测试账号"
PASSWORD = "Synthetic-check-202!"
SID = "sid:2023001"
TODAY = date(2025, 3, 27)


@pytest.fixture
def vault(tmp_path):
    store = CryptoStore(tmp_path, iterations=2000)
    store.register(USER, PASSWORD)
    StudentStore(store=store, username=USER).add(SID, "合成学生", "测试班")
    vault = SensitiveVault(store, USER)
    vault.unlock(PASSWORD)
    return vault


def _add_phones(vault, **phones):
    contacts = {field: {"cipher": vault.seal_phone(SID, field, number)}
                for field, number in phones.items()}
    vault.update(SID, lambda data: data.update(contacts=contacts))


@pytest.mark.parametrize(
    ("parents", "expected"),
    [
        ({"father_phone": "10000000001", "mother_phone": "10000000002"}, "10000000001"),
        ({"mother_phone": "10000000002"}, "10000000002"),
        ({}, ""),
    ],
)
def test_parent_priority(vault, parents, expected):
    _add_phones(vault, student_phone="10000000000", guardian_phone="10000000003", **parents)
    student = StudentStore(store=vault.store, username=USER).get(SID)
    contacts = counseling_contacts(vault, SID)
    form = build_counseling_form(student, contacts=contacts, teacher=USER, today=TODAY)
    assert form.name == "合成学生" and form.class_name == "测试班"
    assert form.student_phone == "10000000000"
    assert form.emergency_phone == expected
    assert form.consultation_date == "2025 年 3 月 27 日" and form.teacher == USER
    assert form.hint == ""


def test_locked_vault_hides_state_and_phones(vault):
    _add_phones(vault, student_phone="10000000000", father_phone="10000000001")
    save_psych_state(vault, SID, PsychStatus.CARE, "合成状态备注")
    draft = save_counseling_record(
        vault, SID, CounselingForm(student_phone="10000000000", emergency_phone="10000000001",
                                   main_problem="合成已保存的问题")
    )
    vault.lock()
    assert load_psych_state(vault, SID) == PsychState()
    assert load_psych_states(vault) == {}
    contacts = counseling_contacts(vault, SID)
    assert contacts is None
    for record in (None, draft):
        form = build_counseling_form({}, record, contacts, today=TODAY)
        assert form.student_phone == form.emergency_phone == form.main_problem == ""
        assert form.hint == LOCKED_CONTACT_HINT
    with pytest.raises(CryptoError, match="锁定"):
        load_counseling_records(vault, SID)
    with pytest.raises(CryptoError, match="锁定"):
        save_counseling_record(vault, SID, CounselingForm())


def test_encrypted_roundtrip_draft_and_account_isolation(vault):
    state = save_psych_state(vault, SID, "重点关注", "合成状态备注")
    first = save_counseling_record(vault, SID, CounselingForm(main_problem="合成辅导问题"))
    second = save_counseling_record(vault, SID, CounselingForm(content="合成第二次回访"))
    modified = save_counseling_record(vault, SID, replace(first.form, content="合成补写内容"),
                                      record_id=first.id)
    assert modified.id == first.id and modified.created_at == first.created_at
    assert modified.form.content == "合成补写内容"
    assert build_counseling_form({}, modified, {}, teacher="替代账号", today=TODAY) == modified.form
    assert state.tone == "amber" and state.updated_at

    roster = StudentStore(store=vault.store, username=USER)
    blob = (vault.store.user_dir(roster.uid) / sensitive_filename(SID)).read_bytes()
    for secret in (state.note, state.status.value, first.form.main_problem,
                   second.form.content, modified.form.content):
        assert secret.encode("utf8") not in blob

    reopened = SensitiveVault(vault.store, USER)
    reopened.unlock(PASSWORD)
    assert load_psych_states(reopened, [SID]) == {SID: state}
    assert load_counseling_records(reopened, SID) == [modified, second]
    with pytest.raises(CryptoError, match="不存在"):
        save_counseling_record(reopened, SID, first.form, record_id="stale-record")

    other_user = "合成另一账户"
    vault.store.register(other_user, PASSWORD)
    StudentStore(store=vault.store, username=other_user).add(SID, "另一个合成学生", "测试班")
    other = SensitiveVault(vault.store, other_user)
    other.unlock(PASSWORD)
    assert load_psych_states(other) == {SID: PsychState()}
    assert load_counseling_records(other, SID) == []


def test_legacy_defaults_and_student_id_change(vault):
    vault.update(SID, lambda data: data.update(summary="旧库里的合成记录"))
    assert load_psych_states(vault) == {SID: PsychState()}
    assert load_counseling_records(vault, SID) == []
    assert [PSYCH_TONES[status] for status in PsychStatus] == ["muted", "success", "warning", "amber", "danger"]
    with pytest.raises(ValueError, match="学号"):
        save_psych_state(vault, "name:合成学生", PsychStatus.GOOD)

    state = save_psych_state(vault, SID, PsychStatus.GOOD)
    draft = save_counseling_record(vault, SID, CounselingForm(content="合成迁移验证"))
    new_key = "sid:2023002"
    vault.move_student(SID, new_key)
    assert load_psych_states(vault) == {new_key: state}
    assert load_counseling_records(vault, new_key) == [draft]
    assert vault.student(new_key)["summary"] == "旧库里的合成记录"


@pytest.mark.parametrize(("student", "expected"), [
    ({"birth_date": "2005-03-27"}, "20"),
    ({"birth_date": date(2005, 3, 28)}, "19"),
    ({"id_number": "00000020050327000X"}, "20"),
    ({"id_number": "00000020050230000X"}, ""),
    ({"birth_date": "2030-01-01"}, ""),
    ({"student_id": "00000020050327000X"}, ""),
    ({"birth_date": "2005-03-28", "id_number": "00000020050327000X", "age": 18}, "19"),
    ({"id_number": "000000 20050327 000X", "age": "18"}, "20"),
    ({"id_number": "合成护照", "age": 18}, "18"),
    ({"birth_date": "2005-02-30", "age": "19"}, "19"),
    ({"age": 0}, "0"),
    ({"age": 151}, ""),
    ({"age": True}, ""),
])
def test_age_uses_demographic_data_when_available(student, expected):
    assert build_counseling_form(student, today=TODAY).age == expected


def test_counseling_form_uses_demographics_from_student_store(vault):
    roster = StudentStore(store=vault.store, username=vault.username)
    roster.update(SID, name="新合成学生", gender="女", birth_date="2005-03-28", age=20)
    form = build_counseling_form(roster.get(SID), today=TODAY)
    assert (form.name, form.gender, form.age) == ("新合成学生", "女", "19")
    assert build_counseling_form({"name": "", "student": "旧名"}, today=TODAY).name == "旧名"


def test_docx_reopens_with_editable_template(tmp_path):
    form = CounselingForm(
        name="合成学生", gender="男", age="20", class_name="测试班",
        student_phone="10000000000", emergency_phone="10000000001",
        main_problem="合成主要问题", teacher="合成辅导员",
        consultation_date="2025 年 3 月 27 日", content="首次记录。\n下一次回访安排。",
    )
    target = tmp_path / "合成心理辅导回访表.docx"
    assert export_counseling_docx(form, target) == target
    doc = Document(target)
    assert doc.paragraphs[0].text == FORM_TITLE
    assert doc.paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.CENTER
    table, = doc.tables
    assert len(table.rows) == 5 and len(table.columns) == 5
    assert [len(row._tr.tc_lst) for row in table.rows] == [4, 2, 1, 3, 2]
    assert table.cell(0, 0)._tc is table.cell(0, 1)._tc
    assert table.cell(1, 0)._tc is table.cell(1, 2)._tc
    assert table.cell(2, 0)._tc is table.cell(2, 4)._tc
    assert table.cell(3, 0)._tc is table.cell(4, 0)._tc
    assert table.cell(3, 0)._tc.tcPr.find(qn("w:vMerge")) is not None
    assert table.cell(3, 0).text == "辅\n导\n内\n容"
    assert table.cell(1, 3).text == f"紧急联系人电话：{form.emergency_phone}"
    assert table.cell(3, 3).text == f"咨询时间：{form.consultation_date}"
    assert table.cell(4, 1).text == form.content


def test_psych_fields_are_excluded_from_redacted_ai_payload(vault):
    save_psych_state(vault, SID, "危机干预", "合成敏感状态")
    save_counseling_record(vault, SID, CounselingForm(main_problem="合成敏感问题", content="合成敏感正文"))
    payload = {
        "S编号": "S001", "加权均分": 90, **vault.student(SID),
        "心理状态": "危机干预", "心理辅导记录": "合成敏感正文", "紧急联系人电话": "10000000001",
    }
    assert redact_student(payload) == {"S编号": "S001", "加权均分": 90}
