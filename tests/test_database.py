"""学生主档扩展字段与旧密文兼容。"""

import pytest

from core.crypto_store import CryptoStore
from core.database import StudentStore
from core.user_store import load_user_json, save_user_json, user_file


@pytest.fixture
def roster(tmp_path):
    store = CryptoStore(tmp_path, iterations=2000)
    store.register("合成用户", "Synthetic-check-203!")
    return StudentStore(store=store, username="合成用户")


def test_student_demographics_roundtrip_and_explicit_clear(roster):
    added = roster.add("10001", "合成学生", "测试班", gender="女",
                       birth_date="2005-03-27", id_number=" X 12 34 ", age=20)
    assert added["birth_date"] == "2005-03-27"
    assert added["id_number"] == "X1234"
    assert added["age"] == "20"

    roster.update("10001", birth_date="", id_number=" A 45 ", age="0", party_stage="团员", party_note="合成备注")
    loaded, = roster.rows()
    assert {field: loaded[field] for field in ("birth_date", "id_number", "age", "party_stage", "party_note")} == {
        "birth_date": "", "id_number": "A45", "age": "0", "party_stage": "团员", "party_note": "合成备注",
    }
    roster.update("10001", id_number=None, age="")
    assert roster.get("10001")["id_number"] == "A45"
    assert roster.get("10001")["age"] == ""
    assert "age" not in load_user_json(roster.store, roster.username, roster.filename)["rows"]["sid:10001"]


def test_old_student_defaults_are_read_without_changing_encrypted_payload(roster):
    old = {"table": roster.table, "version": 1, "rows": [{"student_id": "sid:10001", "name": "合成旧档"}]}
    save_user_json(roster.store, roster.username, roster.filename, old)
    path = user_file(roster.store, roster.username, roster.filename)
    before = path.read_bytes()
    row = roster.get("10001")
    for field in ("birth_date", "id_number", "age", "party_stage", "party_note"):
        assert row[field] == ""
    assert roster.rows() == [row]
    assert path.read_bytes() == before

    roster.update("10001", note="用户手工备注")
    actual = load_user_json(roster.store, roster.username, roster.filename)["rows"]["sid:10001"]
    assert actual["note"] == "用户手工备注"
    assert not actual.keys() & {"birth_date", "id_number", "age", "party_stage", "party_note"}


@pytest.mark.parametrize(("field", "value", "message"), [
    ("birth_date", "2000/01/01", "出生日期"),
    ("birth_date", "2005-02-29", "出生日期"),
    ("birth_date", "2000-1-01", "出生日期"),
    ("age", -1, "年龄"),
    ("age", 151, "年龄"),
    ("age", "1.5", "年龄"),
    ("age", True, "年龄"),
])
def test_invalid_student_demographics_do_not_write(roster, field, value, message):
    valid = roster.add("10001", "合成学生")
    path = user_file(roster.store, roster.username, roster.filename)
    before = path.read_bytes()
    with pytest.raises(ValueError, match=message):
        roster.add("10002", "第二个学生", **{field: value})
    with pytest.raises(ValueError, match=message):
        roster.update("10001", name="不可写入的名称", **{field: value})
    assert roster.get("10001") == valid
    assert roster.get("10002") is None
    assert path.read_bytes() == before
