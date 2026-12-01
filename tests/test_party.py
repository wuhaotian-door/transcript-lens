"""党员发展数据共用学生主档和变更审计。"""

from datetime import date, timedelta

import pytest

from core.crypto_store import CryptoStore
from core.database import GradeAuditLog, OP_STUDENT_EDIT, StudentStore
from core.party import (
    PARTY_STAGES,
    PARTY_UNMARKED,
    clear_party_stage,
    clear_party_stage_bulk,
    load_party_roster,
    party_counts,
    party_year_options,
    set_party_stage,
    set_party_stage_bulk,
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


def test_party_year_and_since_round_trip_and_clear(roster):
    store, user = roster.store, roster.username
    roster.add("10001", "合成学生")
    member = set_party_stage(
        store, user, "10001", "预备党员", "合成备注", year=" 2023-2024 ", since="2024-02-29",
    )
    assert (member.year, member.since) == ("2023-2024", "2024-02-29")
    assert load_party_roster(store, user) == [member]
    assert roster.get("10001")["party_year"] == "2023-2024"
    assert roster.get("10001")["party_since"] == "2024-02-29"

    clear_party_stage(store, user, "10001")
    fields = ("party_stage", "party_note", "party_year", "party_since")
    assert all(roster.get("10001")[field] == "" for field in fields)
    stored = load_user_json(store, user, roster.filename)["rows"]["sid:10001"]
    assert all(field not in stored for field in fields)


@pytest.mark.parametrize(("fields", "message"), [
    ({"year": "2023-2025"}, "学年度"),
    ({"year": "2024–2025"}, "学年度"),
    ({"year": "0000-0001"}, "学年度"),
    ({"since": "2023-02-29"}, "确立日期"),
    ({"since": "2024-2-29"}, "确立日期"),
    ({"since": (date.today() + timedelta(days=1)).isoformat()}, "不能晚于今天"),
])
def test_party_invalid_year_or_since_leaves_roster_unchanged(roster, fields, message):
    roster.add("10001", "合成学生")
    file = user_file(roster.store, roster.username, roster.filename)
    before = file.read_bytes()
    with pytest.raises(ValueError, match=message):
        set_party_stage(roster.store, roster.username, "10001", "团员", **fields)
    assert file.read_bytes() == before


def test_party_bulk_is_atomic_and_audits_only_changed_students(roster, monkeypatch):
    store, user = roster.store, roster.username
    for sid in ("10001", "10002", "10003"):
        roster.add(sid, f"合成学生 {sid}", note="保留主档备注")
    path = user_file(store, user, roster.filename)
    before = path.read_bytes()
    writes = []
    original_write = StudentStore._write

    def track_write(self, rows):
        writes.append(tuple(rows))
        original_write(self, rows)

    monkeypatch.setattr(StudentStore, "_write", track_write)
    with pytest.raises(KeyError, match="10004"):
        set_party_stage_bulk(store, user, ("10002", "10004"), "中共党员", year="2024-2025")
    assert not writes and path.read_bytes() == before

    selected = ["10002", "sid:10001", "sid:10002"]
    changed = set_party_stage_bulk(store, user, selected, "中共党员", note="阶段备注", year="2024-2025")
    assert [item.student_id for item in changed] == ["10002", "10001"]
    assert all((item.year, item.since, item.note) == ("2024-2025", "", "阶段备注") for item in changed)
    assert len(writes) == 1 and roster.get("10003")["party_stage"] == ""

    before = path.read_bytes()
    with pytest.raises(KeyError, match="10004"):
        clear_party_stage_bulk(store, user, ("10001", "10004"))
    assert len(writes) == 1 and path.read_bytes() == before
    assert clear_party_stage_bulk(store, user, [*selected, "10003"]) == 2
    assert clear_party_stage_bulk(store, user, selected) == 0
    assert len(writes) == 2
    assert roster.get("10001")["note"] == "保留主档备注"
    edits = [row for row in GradeAuditLog(store=store, username=user).changes()
             if row["operation"] == OP_STUDENT_EDIT]
    assert len(edits) == 4
    assert all(row["detail"] == "修改学生信息" for row in edits)


def test_legacy_marked_student_reads_empty_dates_without_migration(roster):
    store, user = roster.store, roster.username
    sid = "sid:10001"
    save_user_json(store, user, roster.filename, {"rows": {
        sid: {"student_id": sid, "name": "合成旧档", "party_stage": "中共党员"},
    }})
    path = user_file(store, user, roster.filename)
    before = path.read_bytes()
    member, = load_party_roster(store, user)
    assert (member.year, member.since) == ("", "")
    assert roster.get(sid)["party_year"] == roster.get(sid)["party_since"] == ""
    assert path.read_bytes() == before


def test_party_year_options_changes_on_september_first():
    previous = party_year_options(date(2026, 8, 31))
    current = party_year_options(date(2026, 9, 1))
    assert len(previous) == len(current) == 8
    assert (current[0], current[-1]) == ("2026-2027", "2019-2020")
    assert current[1:] == previous[:-1]
