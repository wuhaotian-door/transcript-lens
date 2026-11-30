"""党员发展数据共用学生主档和变更审计。"""

import pytest

from core.crypto_store import CryptoStore
from core.database import GradeAuditLog, OP_STUDENT_EDIT, StudentStore
from core.party import (
    PARTY_STAGES,
    PARTY_UNMARKED,
    clear_party_stage,
    load_party_roster,
    party_counts,
    set_party_stage,
)
from core.user_store import load_user_json, save_user_json, user_file


@pytest.fixture
def roster(tmp_path):
    store = CryptoStore(tmp_path, iterations=2000)
    store.register("合成账号", "Synthetic-party-202!")
    return StudentStore(store=store, username="合成账号")


def test_party_stages_are_stored_on_the_student_and_audited(roster):
    store, user = roster.store, roster.username
    roster.add("10001", "合成学生", "测试班")
    assert PARTY_STAGES == ("团员", "入党积极分子", "发展对象", "预备党员", "中共党员")

    member = set_party_stage(store, user, "sid:10001", PARTY_STAGES[0], note="  合成备注  ")
    assert (member.student_id, member.name, member.class_name, member.stage, member.note) == (
        "10001", "合成学生", "测试班", "团员", "合成备注",
    )
    assert member.updated_at
    assert roster.get("10001")["party_stage"] == "团员"

    for stage in PARTY_STAGES[1:]:
        member = set_party_stage(store, user, "10001", stage)
        assert load_party_roster(store, user, stage=stage) == [member]
        assert party_counts(store, user)[stage] == 1

    clear_party_stage(store, user, "10001")
    assert roster.get("10001")["party_stage"] == roster.get("10001")["party_note"] == ""
    assert load_party_roster(store, user) == []
    assert party_counts(store, user)[PARTY_UNMARKED] == 1
    audits = GradeAuditLog(store=store, username=user).changes()
    changes = [entry for entry in audits if entry["operation"] == OP_STUDENT_EDIT]
    assert len(changes) == 6 and all(entry["detail"] == "修改学生信息" for entry in changes)
    stored = load_user_json(store, user, roster.filename)["rows"]["sid:10001"]
    assert "party_stage" not in stored and "party_note" not in stored


def test_party_roster_orders_stages_and_excludes_archived_students(roster):
    store, user = roster.store, roster.username
    for sid, klass, stage in [
        ("20003", "B", "团员"), ("20002", "A", "团员"), ("20001", "A", "团员"),
        ("10000", "A", "中共党员"), ("20004", "A", "预备党员"),
    ]:
        roster.add(sid, "合成学生", klass, archived=sid == "20004")
        set_party_stage(store, user, sid, stage)
    roster.add("30000", "未标记的合成学生", "A")
    roster.add("40000", "归档的合成学生", "A", archived=True)

    assert [member.student_id for member in load_party_roster(store, user)] == ["20001", "20002", "20003", "10000"]
    assert [member.student_id for member in load_party_roster(store, user, stage="中共党员")] == ["10000"]
    assert party_counts(store, user) == {
        "团员": 3, "入党积极分子": 0, "发展对象": 0, "预备党员": 0, "中共党员": 1, "未标记": 1,
    }


@pytest.mark.parametrize("stage", ["未标记", "入党申请人", "", None])
def test_party_validation_rejects_invalid_stages_without_writing(roster, stage):
    store, user = roster.store, roster.username
    roster.add("10001", "合成学生")
    file = user_file(store, user, roster.filename)
    before = file.read_bytes()
    with pytest.raises(ValueError, match="发展阶段"):
        set_party_stage(store, user, "10001", stage)
    assert file.read_bytes() == before


def test_old_roster_reads_as_unmarked_and_missing_student_fails(roster):
    store, user = roster.store, roster.username
    save_user_json(store, user, roster.filename, {"rows": {"sid:10001": {"student_id": "sid:10001", "name": "合成旧档"}}})
    path = user_file(store, user, roster.filename)
    before = path.read_bytes()
    assert load_party_roster(store, user) == []
    assert party_counts(store, user)[PARTY_UNMARKED] == 1

    with pytest.raises(KeyError, match="学号"):
        set_party_stage(store, user, "10002", "团员")
    with pytest.raises(KeyError, match="学号"):
        clear_party_stage(store, user, "10002")
    assert path.read_bytes() == before
