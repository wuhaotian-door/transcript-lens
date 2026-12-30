# -*- coding: utf-8 -*-
"""旧版党建待迁入口径回归：提示条数必须等于待迁入明细列表条数。

覆盖：
* 普通在册学生、归档学生、缺少学号（name: 键）的旧记录同时出现在待迁入列表里，
  ``legacy_count`` / ``legacy_missing_sid_count`` / ``has_legacy_data`` 全部由同一份
  列表推导；
* 缺学号记录带 ``missing_sid=True`` 且不可直接迁入，补齐学号后自动变为可迁入；
* 迁移完成后待迁入列表为空、提示横幅条件为 False；
* 已迁移过的 sid 键与未标记党建阶段的学生不再出现在待迁入列表里。
"""

from __future__ import annotations

import pytest

from core.crypto_store import CryptoStore
from core.database import STUDENTS_FILE, StudentStore
from core.party import (
    create_branches_and_migrate,
    legacy_pending_records,
    load_party_workspace,
    set_party_stage,
)
from core.user_store import load_user_json, save_user_json

USER = "合成党建账号"


@pytest.fixture
def roster(tmp_path):
    store = CryptoStore(tmp_path, iterations=2000)
    store.register(USER, "Synthetic-party-220!")
    students = StudentStore(store=store, username=USER)
    for sid, klass in (("10001", "A"), ("10002", "A"), ("10003", "B")):
        students.add(sid, f"合成学生{sid}", klass)
    return students


def _add_name_only_row(students: StudentStore, name: str, stage: str) -> None:
    raw = load_user_json(students.store, USER, STUDENTS_FILE, strict=True)
    raw["rows"][f"name:{name}"] = {
        "student_id": f"name:{name}",
        "name": name,
        "class_name": "A",
        "archived": False,
        "party_stage": stage,
        "party_note": "缺学号旧备注",
        "party_year": "2024-2025",
        "party_since": "2024-07-01",
        "updated_at": "2025-01-01T00:00:00",
    }
    save_user_json(students.store, USER, STUDENTS_FILE, raw)


def test_pending_count_equals_visible_records_including_archived_and_missing_sid(roster):
    store = roster.store
    set_party_stage(store, USER, "10001", "中共党员", "在册旧记录")
    roster.add("10009", "归档合成学生", "A", archived=True)
    set_party_stage(store, USER, "10009", "团员", "归档旧记录")
    _add_name_only_row(roster, "合成无学号", "入党积极分子")
    assert roster.get("10002")["party_stage"] == ""

    workspace = load_party_workspace(store, USER)
    records = legacy_pending_records(store, USER)

    assert workspace.legacy_records == records
    assert workspace.legacy_count == len(records) == 3
    assert workspace.has_legacy_data is True
    assert workspace.legacy_missing_sid_count == 1
    assert sum(1 for record in records if record.missing_sid) == 1

    by_key = {record.key: record for record in records}
    assert by_key["sid:10001"].student_id == "10001"
    assert by_key["sid:10001"].migratable is True and by_key["sid:10001"].archived is False
    # 归档学生被计入待迁入数，也必须出现在明细列表里（不能被静默过滤掉）
    assert by_key["sid:10009"].archived is True
    assert by_key["sid:10009"].migratable is True
    assert by_key["name:合成无学号"].missing_sid is True
    assert by_key["name:合成无学号"].migratable is False
    assert by_key["name:合成无学号"].student_id == ""


def test_pending_records_align_with_migration_and_clear_after_completion(roster):
    store = roster.store
    set_party_stage(store, USER, "10001", "团员")
    roster.add("10009", "归档合成学生", "A", archived=True)
    set_party_stage(store, USER, "10009", "预备党员")
    _add_name_only_row(roster, "合成无学号", "发展对象")

    before = legacy_pending_records(store, USER)
    assert len(before) == 3

    first = create_branches_and_migrate(
        store,
        USER,
        [{"temp_id": "t1", "name": "第一党支部", "org_path": "合成党委 / 第一党支部"}],
        migrate_to_branch_id="t1",
    )
    branch_id = first.branch_ids[0]
    # 缺学号记录仍在列表里（带缺失标记），其余两条已迁入并从待迁入列表中移除
    assert first.migrated_count == 2
    assert first.skipped_missing_sid_count == 1
    mid = legacy_pending_records(store, USER)
    assert len(mid) == 1 and mid[0].missing_sid is True
    mid_ws = load_party_workspace(store, USER)
    assert mid_ws.legacy_count == len(mid) == 1
    assert mid_ws.legacy_missing_sid_count == 1

    # 补齐学号
    raw = load_user_json(store, USER, STUDENTS_FILE, strict=True)
    record = raw["rows"].pop("name:合成无学号")
    record["student_id"] = "sid:10008"
    raw["rows"]["sid:10008"] = record
    save_user_json(store, USER, STUDENTS_FILE, raw)

    after_backfill = legacy_pending_records(store, USER)
    assert len(after_backfill) == 1 and after_backfill[0].key == "sid:10008"
    assert after_backfill[0].migratable is True

    final = create_branches_and_migrate(store, USER, [], migrate_to_branch_id=branch_id)
    assert final.migrated_count == 1
    assert final.legacy_completed is True

    assert legacy_pending_records(store, USER) == ()
    done_ws = load_party_workspace(store, USER)
    assert done_ws.has_legacy_data is False
    assert done_ws.legacy_count == 0
    assert done_ws.legacy_missing_sid_count == 0
    assert done_ws.legacy_records == ()


def test_no_legacy_data_never_shows_pending_banner(roster):
    store = roster.store
    records = legacy_pending_records(store, USER)
    workspace = load_party_workspace(store, USER)
    assert records == ()
    assert workspace.legacy_records == ()
    assert workspace.legacy_count == 0
    assert workspace.has_legacy_data is False
