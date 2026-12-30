"""v2.2.0 党建多支部：单载荷存储、按 branch_id 隔离的读写接口。"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import pytest

from core import crypto_store
from core import party as party_module
from core.crypto_store import CryptoStore, StoreCorruptError
from core.database import STUDENTS_FILE, StudentStore
from core.party import (
    PARTY_BRANCHES_FILE,
    PARTY_STAGES,
    PARTY_UNMARKED,
    PartyBranchMigrationResult,
    PartyBranchNotFoundError,
    PartyLegacyReadOnlyError,
    PartyMemberConflictError,
    PartyMembership,
    clear_party_stage,
    clear_party_stage_bulk,
    create_branches_and_migrate,
    create_party_branches,
    load_party_roster,
    load_party_workspace,
    party_counts,
    set_party_stage,
    set_party_stage_bulk,
    student_party_memberships,
)
from core.party_branch_parser import parse_branch_text
from core.user_store import list_user_json, load_user_json, save_user_json, user_file

USER = "合成账号"


@pytest.fixture
def roster(tmp_path):
    store = CryptoStore(tmp_path, iterations=2000)
    store.register(USER, "Synthetic-party-220!")
    students = StudentStore(store=store, username=USER)
    for sid, klass in (("10001", "A"), ("10002", "A"), ("10003", "B")):
        students.add(sid, f"合成学生{sid}", klass)
    return students


@dataclass
class _Draft:
    name: str
    org_path: str
    parent_org: str = ""
    temp_id: str = ""


def _two_branches(store):
    return create_party_branches(store, USER, [
        _Draft("第一党支部", "合成党委 / 甲党总支", "甲党总支"),
        _Draft("第一党支部", "合成党委 / 乙党总支", "乙党总支"),
    ])


def test_same_name_under_different_parents_gets_independent_immutable_ids(roster):
    store = roster.store
    first, second = _two_branches(store)
    assert first != second and first.startswith("pb_") and second.startswith("pb_")
    again = create_party_branches(store, USER, [
        {"name": " 第一党支部 ", "org_path": "合成党委 /  乙党总支"},
        _Draft("第一党支部", "合成党委 / 甲党总支"),
    ])
    assert again == [second, first]
    workspace = load_party_workspace(store, USER)
    assert [branch.branch_id for branch in workspace.branches] == [first, second]
    assert [branch.org_path for branch in workspace.branches] == ["合成党委 / 甲党总支", "合成党委 / 乙党总支"]
    assert workspace.branches[0].parent_org == "甲党总支"


def test_all_branches_share_one_encrypted_payload_and_data_is_isolated(roster):
    store = roster.store
    first, second = _two_branches(store)
    set_party_stage_bulk(store, USER, ["sid:10001", "sid:10002"], "团员", branch_id=first)
    set_party_stage(store, USER, "sid:10001", "预备党员", "合成备注", year="2024-2025", branch_id=second)

    assert [name for name in list_user_json(store, USER) if name.startswith("party")] == [PARTY_BRANCHES_FILE]
    assert user_file(store, USER, PARTY_BRANCHES_FILE).read_bytes()[:1] != b"{"
    assert [m.student_id for m in load_party_roster(store, USER, branch_id=first)] == ["10001", "10002"]
    only, = load_party_roster(store, USER, branch_id=second)
    assert (only.student_id, only.stage, only.note, only.year, only.branch_id) == (
        "10001", "预备党员", "合成备注", "2024-2025", second,
    )
    assert party_counts(store, USER, branch_id=first)["团员"] == 2
    assert party_counts(store, USER, branch_id=second) == {
        "团员": 0, "入党积极分子": 0, "发展对象": 0, "预备党员": 1, "中共党员": 0, PARTY_UNMARKED: 2,
    }
    # 旧主档字段不受多支部写入影响
    assert all(roster.get(sid)["party_stage"] == "" for sid in ("10001", "10002"))
    assert load_party_roster(store, USER) == []

    counts = {b.branch_id: b.stage_counts for b in load_party_workspace(store, USER).branches}
    assert counts[first]["团员"] == 2 and counts[second]["预备党员"] == 1

    assert clear_party_stage_bulk(store, USER, ["sid:10001"], branch_id=first) == 1
    assert [m.student_id for m in load_party_roster(store, USER, branch_id=first)] == ["10002"]
    assert len(load_party_roster(store, USER, branch_id=second)) == 1


@pytest.mark.parametrize("bad_id", ["pb_0000000000000000", "", "不存在", "pb_DCACCB2CC72C46AF"])
def test_invalid_branch_id_raises_distinct_from_empty_roster(roster, bad_id):
    store = roster.store
    empty, _ = _two_branches(store)
    assert load_party_roster(store, USER, branch_id=empty) == []
    assert party_counts(store, USER, branch_id=empty)[PARTY_UNMARKED] == 3
    path = user_file(store, USER, PARTY_BRANCHES_FILE)
    before = path.read_bytes()
    for call in (
        lambda: load_party_roster(store, USER, branch_id=bad_id),
        lambda: party_counts(store, USER, branch_id=bad_id),
        lambda: set_party_stage_bulk(store, USER, ["sid:10001"], "团员", branch_id=bad_id),
        lambda: clear_party_stage_bulk(store, USER, ["sid:10001"], branch_id=bad_id),
        lambda: set_party_stage_bulk(store, USER, [], "团员", branch_id=bad_id),
    ):
        with pytest.raises(PartyBranchNotFoundError, match="党支部不存在"):
            call()
    assert path.read_bytes() == before


def test_no_payload_means_empty_workspace_and_unknown_branch(roster):
    store = roster.store
    workspace = load_party_workspace(store, USER)
    assert workspace.branches == () and not workspace.has_legacy_data and workspace.legacy_count == 0
    with pytest.raises(PartyBranchNotFoundError):
        load_party_roster(store, USER, branch_id="pb_0000000000000000")
    assert student_party_memberships(store, USER, "10001") == []
    assert user_file(store, USER, PARTY_BRANCHES_FILE).exists() is False


def test_workspace_reports_legacy_party_stage_without_migrating(roster):
    store = roster.store
    set_party_stage(store, USER, "10001", "中共党员")
    roster.add("10009", "归档合成学生", "A", archived=True)
    set_party_stage(store, USER, "10009", "团员")
    workspace = load_party_workspace(store, USER)
    assert workspace.has_legacy_data and workspace.legacy_count == 2
    assert not user_file(store, USER, PARTY_BRANCHES_FILE).exists()


def test_bulk_write_is_atomic_and_only_accepts_explicit_sids(roster):
    store = roster.store
    first, _ = _two_branches(store)
    path = user_file(store, USER, PARTY_BRANCHES_FILE)
    before = path.read_bytes()
    with pytest.raises(KeyError, match="10004"):
        set_party_stage_bulk(store, USER, ["sid:10001", "10004"], "团员", branch_id=first)
    with pytest.raises(TypeError):
        set_party_stage_bulk(store, USER, "sid:10001", "团员", branch_id=first)
    with pytest.raises(ValueError, match="发展阶段"):
        set_party_stage_bulk(store, USER, ["sid:10001"], "未标记", branch_id=first)
    with pytest.raises(ValueError, match="学年度"):
        set_party_stage_bulk(store, USER, ["sid:10001"], "团员", year="2023-2025", branch_id=first)
    with pytest.raises(KeyError, match="10004"):
        clear_party_stage_bulk(store, USER, ["sid:10001", "10004"], branch_id=first)
    assert path.read_bytes() == before

    changed = set_party_stage_bulk(store, USER, ["10002", "sid:10001", "sid:10002"], "发展对象",
                                   note="  批量备注 ", since="2024-02-29", branch_id=first)
    assert [m.student_id for m in changed] == ["10002", "10001"]
    assert all((m.note, m.since, m.stage) == ("批量备注", "2024-02-29", "发展对象") for m in changed)
    after = path.read_bytes()
    set_party_stage_bulk(store, USER, ["10001"], "发展对象", note="批量备注", since="2024-02-29", branch_id=first)
    assert path.read_bytes() == after, "未变化时不重写"
    assert clear_party_stage_bulk(store, USER, ["10003"], branch_id=first) == 0
    assert path.read_bytes() == after
    clear_party_stage(store, USER, "10001", branch_id=first)
    assert [m.student_id for m in load_party_roster(store, USER, branch_id=first)] == ["10002"]


def test_archived_students_are_hidden_but_kept(roster):
    store = roster.store
    first, _ = _two_branches(store)
    set_party_stage_bulk(store, USER, ["10001", "10003"], "团员", branch_id=first)
    roster.update("10003", archived=True)
    assert [m.student_id for m in load_party_roster(store, USER, branch_id=first)] == ["10001"]
    assert party_counts(store, USER, branch_id=first)["团员"] == 1
    assert [m.branch_id for m in student_party_memberships(store, USER, "sid:10003")] == [first]


def test_student_party_memberships_lists_all_branches(roster):
    store = roster.store
    first, second = _two_branches(store)
    set_party_stage(store, USER, "10001", "入党积极分子", year="2023-2024", branch_id=second)
    set_party_stage(store, USER, "10001", "中共党员", since="2020-07-01", branch_id=first)
    assert student_party_memberships(store, USER, "10001") == [
        PartyMembership(first, "第一党支部", "合成党委 / 甲党总支", "中共党员", "", "2020-07-01"),
        PartyMembership(second, "第一党支部", "合成党委 / 乙党总支", "入党积极分子", "2023-2024", ""),
    ]
    assert student_party_memberships(store, USER, "sid:10002") == []


def _payload(store):
    return {key: value for key, value in load_user_json(store, USER, PARTY_BRANCHES_FILE).items()
            if key != "updated"}


@pytest.mark.parametrize("mutate", [
    lambda p: {},
    lambda p: {**p, "schema": 99},
    lambda p: {**p, "schema": 1.0},
    lambda p: {k: v for k, v in p.items() if k != "legacy_migrated"},
    lambda p: {**p, "branches": []},
    lambda p: {**p, "members": {**p["members"], "pb_ffffffffffffffff": {}}},
    lambda p: {**p, "members": {k: {"sid:10001": {"stage": "未标记"}} for k in p["members"]}},
    lambda p: {**p, "members": {k: {"sid:10001": {"stage": ["团员"]}} for k in p["members"]}},
    lambda p: {**p, "members": {k: {"sid:10001": {"stage": {"value": "团员"}}} for k in p["members"]}},
    lambda p: {**p, "members": {k: {"name:合成": {"stage": "团员"}} for k in p["members"]}},
    lambda p: {**p, "branches": {k: {**v, "name": ""} for k, v in p["branches"].items()}},
    lambda p: {**p, "branches": {k: {**v, "name": "同名", "org_path": "同上级"} for k, v in p["branches"].items()}},
    lambda p: {**p, "legacy_migrated": "yes"},
    lambda p: {**p, "migrated_legacy_keys": "sid:10001"},
    lambda p: {**p, "migrated_legacy_keys": ["name:合成"]},
])
def test_existing_malformed_payload_raises_and_is_never_overwritten(roster, mutate):
    store = roster.store
    first, _ = _two_branches(store)
    save_user_json(store, USER, PARTY_BRANCHES_FILE, mutate(_payload(store)))
    path = user_file(store, USER, PARTY_BRANCHES_FILE)
    before = path.read_bytes()
    for call in (
        lambda: load_party_workspace(store, USER),
        lambda: load_party_roster(store, USER, branch_id=first),
        lambda: set_party_stage_bulk(store, USER, ["10001"], "团员", branch_id=first),
        lambda: clear_party_stage_bulk(store, USER, ["10001"], branch_id=first),
        lambda: create_party_branches(store, USER, [_Draft("新支部", "合成党委")]),
        lambda: student_party_memberships(store, USER, "10001"),
    ):
        with pytest.raises(StoreCorruptError):
            call()
    assert path.read_bytes() == before


def test_undecryptable_payload_raises_and_is_never_overwritten(roster):
    store = roster.store
    first, _ = _two_branches(store)
    path = user_file(store, USER, PARTY_BRANCHES_FILE)
    path.write_bytes(b"not-a-valid-ciphertext")
    with pytest.raises(Exception) as caught:
        set_party_stage_bulk(store, USER, ["10001"], "团员", branch_id=first)
    assert not isinstance(caught.value, PartyBranchNotFoundError)
    with pytest.raises(Exception):
        create_party_branches(store, USER, [_Draft("新支部", "合成党委")])
    assert path.read_bytes() == b"not-a-valid-ciphertext"


def test_create_branches_rejects_invalid_batch_without_writing(roster):
    store = roster.store
    _two_branches(store)
    path = user_file(store, USER, PARTY_BRANCHES_FILE)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="支部名称"):
        create_party_branches(store, USER, [_Draft("新支部", "合成党委"), _Draft("  ", "合成党委")])
    assert path.read_bytes() == before
    assert len(load_party_workspace(store, USER).branches) == 2
    assert PARTY_STAGES[0] == "团员"


def _seed_legacy_party(roster: StudentStore) -> None:
    store = roster.store
    set_party_stage(store, USER, "10001", "中共党员", "主档备注1", year="2023-2024", since="2023-06-30")
    set_party_stage(store, USER, "10002", "入党积极分子", "主档备注2", year="2024-2025")
    roster.add("10009", "归档合成学生", "A", archived=True)
    set_party_stage(store, USER, "10009", "团员", "归档备注", since="2021-05-04")


def test_create_branches_and_migrate_via_draft_temp_id_keeps_legacy_readonly(roster):
    store = roster.store
    _seed_legacy_party(roster)
    students_path = user_file(store, USER, STUDENTS_FILE)
    students_before = students_path.read_bytes()

    drafts = parse_branch_text(
        "合成学院党委\n"
        "├── 本科生党总支\n"
        "│   ├── 计算机第一党支部\n"
        "│   └── 计算机第二党支部\n"
    )
    assert len(drafts) == 2 and drafts[0].temp_id
    result = create_branches_and_migrate(store, USER, drafts, migrate_to_branch_id=drafts[0].temp_id)

    assert isinstance(result, PartyBranchMigrationResult)
    assert len(result.branch_ids) == 2
    assert result.created_branch_ids == result.branch_ids
    assert result.migrated_branch_id == result.branch_ids[0]
    assert result.migrated_count == 3
    assert result.skipped_existing_count == 0
    assert result.already_migrated is False

    # 旧主档密文字节严格只读不变
    assert students_path.read_bytes() == students_before
    assert roster.get("10001")["party_stage"] == "中共党员"

    # 在册学生可见，归档学生隐藏于名册但保留于支部成员
    members = load_party_roster(store, USER, branch_id=result.branch_ids[0])
    assert [(m.student_id, m.stage, m.note, m.year, m.since) for m in members] == [
        ("10002", "入党积极分子", "主档备注2", "2024-2025", ""),
        ("10001", "中共党员", "主档备注1", "2023-2024", "2023-06-30"),
    ]
    assert [m.stage for m in student_party_memberships(store, USER, "10009")] == ["团员"]
    assert load_party_roster(store, USER, branch_id=result.branch_ids[1]) == []

    workspace = load_party_workspace(store, USER)
    assert workspace.has_legacy_data is False and workspace.legacy_count == 0


def test_create_only_then_migrate_to_existing_branch_preserves_existing_members(roster):
    store = roster.store
    _seed_legacy_party(roster)
    first_res = create_branches_and_migrate(
        store, USER, [_Draft("第一党支部", "合成党委", "合成党委", temp_id="t1")],
    )
    first_id = first_res.branch_ids[0]
    assert first_res.migrated_branch_id == "" and first_res.migrated_count == 0
    assert load_party_workspace(store, USER).has_legacy_data is True

    # 目标支部已提前维护 10001 的记录，迁入时必须保留不覆盖
    set_party_stage(store, USER, "10001", "预备党员", "支部新备注", year="2025-2026", branch_id=first_id)
    second_res = create_branches_and_migrate(
        store, USER, [_Draft("第二党支部", "合成党委", "合成党委", temp_id="t2")],
        migrate_to_branch_id=first_id,
    )
    assert second_res.migrated_branch_id == first_id
    assert second_res.migrated_count == 2  # 10002 + 10009
    assert second_res.skipped_existing_count == 1  # 10001
    assert second_res.already_migrated is False

    by_id = {m.student_id: m for m in load_party_roster(store, USER, branch_id=first_id)}
    assert (by_id["10001"].stage, by_id["10001"].note, by_id["10001"].year) == ("预备党员", "支部新备注", "2025-2026")
    assert (by_id["10002"].stage, by_id["10002"].note) == ("入党积极分子", "主档备注2")
    assert load_party_workspace(store, USER).has_legacy_data is False


def test_repeat_and_concurrent_migration_never_duplicates(roster):
    store = roster.store
    _seed_legacy_party(roster)
    drafts = [
        _Draft("第一党支部", "合成党委", "合成党委", temp_id="draft_1"),
        _Draft("第二党支部", "合成党委", "合成党委", temp_id="draft_2"),
    ]
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(create_branches_and_migrate, store, USER, drafts, "draft_1")
        f2 = pool.submit(create_branches_and_migrate, store, USER, drafts, "draft_1")
        results = [f1.result(), f2.result()]

    assert sorted(r.already_migrated for r in results) == [False, True]
    assert sorted(r.migrated_count for r in results) == [0, 3]
    branch_id = results[0].branch_ids[0]
    assert results[1].branch_ids[0] == branch_id

    # 清除支部成员后再次提交，绝不能把旧主档重新迁回来
    clear_party_stage(store, USER, "10001", branch_id=branch_id)
    path = user_file(store, USER, PARTY_BRANCHES_FILE)
    before = path.read_bytes()
    again = create_branches_and_migrate(store, USER, drafts, migrate_to_branch_id=branch_id)
    assert again.already_migrated is True
    assert again.migrated_branch_id == "" and again.migrated_count == 0
    assert path.read_bytes() == before
    assert [m.student_id for m in load_party_roster(store, USER, branch_id=branch_id)] == ["10002"]


def test_migration_rejects_invalid_inputs_corrupt_master_and_recovers_after_disk_full(roster, monkeypatch):
    store = roster.store
    _seed_legacy_party(roster)
    first, _ = _two_branches(store)
    path = user_file(store, USER, PARTY_BRANCHES_FILE)
    students_path = user_file(store, USER, STUDENTS_FILE)
    before = path.read_bytes()
    students_before = students_path.read_bytes()

    # 1. 非法目标 / 非法草稿 / 重复 temp_id 均整批回滚
    with pytest.raises(PartyBranchNotFoundError):
        create_branches_and_migrate(
            store, USER, [_Draft("第三党支部", "合成党委", temp_id="t3")], migrate_to_branch_id="not_exist",
        )
    with pytest.raises(ValueError, match="支部名称"):
        create_branches_and_migrate(
            store, USER, [_Draft("第三党支部", "合成党委", temp_id="t3"), _Draft(" ", "合成党委")],
            migrate_to_branch_id="t3",
        )
    with pytest.raises(ValueError, match="临时编号重复"):
        create_branches_and_migrate(
            store, USER,
            [_Draft("第三党支部", "合成党委", temp_id="dup"), _Draft("第四党支部", "合成党委", temp_id="dup")],
            migrate_to_branch_id="dup",
        )
    with pytest.raises(TypeError):
        create_branches_and_migrate(store, USER, "not_a_list", migrate_to_branch_id=first)  # type: ignore[arg-type]
    assert path.read_bytes() == before

    # 2. 模拟磁盘写满：原密文字节保持不变，恢复后重试成功
    real_atomic_write = crypto_store._atomic_write_bytes

    def _fail_once(target, data):
        raise OSError("No space left on device")

    monkeypatch.setattr(crypto_store, "_atomic_write_bytes", _fail_once)
    with pytest.raises(OSError, match="No space left"):
        create_branches_and_migrate(
            store, USER, [_Draft("第三党支部", "合成党委", temp_id="t3")], migrate_to_branch_id="t3",
        )
    assert path.read_bytes() == before
    assert load_party_workspace(store, USER).has_legacy_data is True

    monkeypatch.setattr(crypto_store, "_atomic_write_bytes", real_atomic_write)
    retried = create_branches_and_migrate(
        store, USER, [_Draft("第三党支部", "合成党委", temp_id="t3")], migrate_to_branch_id="t3",
    )
    assert retried.migrated_count == 3 and retried.already_migrated is False
    assert load_party_workspace(store, USER).has_legacy_data is False
    assert students_path.read_bytes() == students_before


def test_migration_rejects_corrupt_students_store_without_writing_branches(roster):
    store = roster.store
    _seed_legacy_party(roster)
    students_path = user_file(store, USER, STUDENTS_FILE)
    students_path.write_bytes(b"corrupt-students-ciphertext")
    branch_path = user_file(store, USER, PARTY_BRANCHES_FILE)

    with pytest.raises(StoreCorruptError):
        create_branches_and_migrate(
            store, USER, [_Draft("新支部", "合成党委", temp_id="t1")], migrate_to_branch_id="t1",
        )
    assert not branch_path.exists()


def test_migration_skips_import_journal_recovery_so_master_is_untouched(roster, monkeypatch):
    store = roster.store
    _seed_legacy_party(roster)
    called = []

    def _forbid_recover(*args, **kwargs):
        called.append((args, kwargs))
        raise AssertionError("迁入读主档不应触发导入日志自动恢复")

    import core.workbench_journal as journal_mod

    monkeypatch.setattr(journal_mod, "recover_import", _forbid_recover)
    workspace = load_party_workspace(store, USER)
    assert workspace.has_legacy_data is True
    result = create_branches_and_migrate(
        store, USER, [_Draft("只读核验支部", "合成党委", temp_id="t_ro")], migrate_to_branch_id="t_ro",
    )
    assert result.migrated_count == 3
    assert result.legacy_completed is True
    assert result.skipped_missing_sid_count == 0
    assert result.notice == ""
    assert called == []


def test_legacy_write_interfaces_are_rejected_after_migration_while_reads_stay_available(roster):
    store = roster.store
    set_party_stage(store, USER, "10001", "团员", "旧主档备注")
    students_path = user_file(store, USER, STUDENTS_FILE)
    students_before = students_path.read_bytes()

    result = create_branches_and_migrate(
        store, USER, [_Draft("第一党支部", "合成党委", temp_id="t1")], migrate_to_branch_id="t1",
    )
    branch_id = result.branch_ids[0]
    assert result.migrated_count == 1 and result.legacy_completed is True

    # 迁入完成后，所有不传 branch_id 的旧写接口必须拒绝改写主档
    for call in (
        lambda: set_party_stage(store, USER, "10001", "中共党员"),
        lambda: set_party_stage_bulk(store, USER, ["10001", "10002"], "中共党员"),
        lambda: clear_party_stage(store, USER, "10001"),
        lambda: clear_party_stage_bulk(store, USER, ["10001"]),
    ):
        with pytest.raises(PartyLegacyReadOnlyError, match="只读兼容"):
            call()

    assert students_path.read_bytes() == students_before
    assert roster.get("10001")["party_stage"] == "团员"

    # 旧版读接口继续只读可用
    legacy_members = load_party_roster(store, USER)
    assert [(m.student_id, m.stage) for m in legacy_members] == [("10001", "团员")]
    assert party_counts(store, USER)["团员"] == 1

    # 传入 branch_id 的新写接口正常可用，且只改支部载荷
    set_party_stage(store, USER, "10001", "中共党员", branch_id=branch_id)
    assert [(m.student_id, m.stage) for m in load_party_roster(store, USER, branch_id=branch_id)] == [
        ("10001", "中共党员"),
    ]
    assert students_path.read_bytes() == students_before


def test_missing_sid_legacy_records_stay_pending_until_sid_completed(roster):
    store = roster.store
    set_party_stage(store, USER, "10001", "团员", "有学号旧记录")

    # 构造一条缺学号（name: 键）的旧主档党建记录
    raw_students = load_user_json(store, USER, STUDENTS_FILE, strict=True)
    raw_students["rows"]["name:合成无学号"] = {
        "student_id": "name:合成无学号",
        "name": "合成无学号",
        "class_name": "A",
        "archived": False,
        "party_stage": "中共党员",
        "party_note": "缺学号旧备注",
        "party_year": "2024-2025",
        "party_since": "2024-07-01",
        "updated_at": "2025-01-01T00:00:00",
    }
    save_user_json(store, USER, STUDENTS_FILE, raw_students)

    before_ws = load_party_workspace(store, USER)
    assert before_ws.has_legacy_data is True
    assert before_ws.legacy_count == 2
    assert before_ws.legacy_missing_sid_count == 1

    # 第一次迁入：只迁入 10001，缺学号记录保留待迁状态并给出补齐学号提示
    first = create_branches_and_migrate(
        store, USER, [_Draft("第一党支部", "合成党委", temp_id="t1")], migrate_to_branch_id="t1",
    )
    branch_id = first.branch_ids[0]
    assert first.migrated_count == 1
    assert first.skipped_missing_sid_count == 1
    assert first.legacy_completed is False
    assert "补齐学号" in first.notice
    assert [m.student_id for m in load_party_roster(store, USER, branch_id=branch_id)] == ["10001"]

    mid_ws = load_party_workspace(store, USER)
    assert mid_ws.has_legacy_data is True
    assert mid_ws.legacy_count == 1
    assert mid_ws.legacy_missing_sid_count == 1

    # 删除已迁入的 10001 后，未补齐学号前再次提交迁入：不复活 10001，且继续保留待迁
    clear_party_stage(store, USER, "10001", branch_id=branch_id)
    branch_path = user_file(store, USER, PARTY_BRANCHES_FILE)
    before_retry = branch_path.read_bytes()
    retry = create_branches_and_migrate(store, USER, [], migrate_to_branch_id=branch_id)
    assert retry.migrated_count == 0
    assert retry.skipped_missing_sid_count == 1
    assert retry.legacy_completed is False
    assert "补齐学号" in retry.notice
    assert branch_path.read_bytes() == before_retry
    assert load_party_roster(store, USER, branch_id=branch_id) == []

    # 补齐学号为 10008 后，再次迁入即可完成全部历史迁入并锁定旧接口
    updated_students = load_user_json(store, USER, STUDENTS_FILE, strict=True)
    record = updated_students["rows"].pop("name:合成无学号")
    record["student_id"] = "sid:10008"
    updated_students["rows"]["sid:10008"] = record
    save_user_json(store, USER, STUDENTS_FILE, updated_students)

    final = create_branches_and_migrate(store, USER, [], migrate_to_branch_id=branch_id)
    assert final.migrated_count == 1
    assert final.skipped_missing_sid_count == 0
    assert final.legacy_completed is True
    assert final.notice == ""
    assert [(m.student_id, m.stage, m.note) for m in load_party_roster(store, USER, branch_id=branch_id)] == [
        ("10008", "中共党员", "缺学号旧备注"),
    ]

    done_ws = load_party_workspace(store, USER)
    assert done_ws.has_legacy_data is False
    assert done_ws.legacy_count == 0
    assert done_ws.legacy_missing_sid_count == 0

    with pytest.raises(PartyLegacyReadOnlyError):
        set_party_stage(store, USER, "10008", "团员")


def test_legacy_writes_rejected_during_partial_migration_while_resume_works(roster):
    """首次成功迁入后（即使仍有缺学号记录待补迁）立即禁用旧写入口，同时保留续迁能力。"""
    store = roster.store
    set_party_stage(store, USER, "10001", "团员", "已迁旧记录")

    raw_students = load_user_json(store, USER, STUDENTS_FILE, strict=True)
    raw_students["rows"]["name:合成待补学号"] = {
        "student_id": "name:合成待补学号",
        "name": "合成待补学号",
        "class_name": "A",
        "archived": False,
        "party_stage": "入党积极分子",
        "party_note": "待补齐学号",
        "party_year": "2024-2025",
        "party_since": "2024-09-01",
        "updated_at": "2025-01-01T00:00:00",
    }
    save_user_json(store, USER, STUDENTS_FILE, raw_students)
    students_path = user_file(store, USER, STUDENTS_FILE)
    students_before = students_path.read_bytes()

    first = create_branches_and_migrate(
        store, USER, [_Draft("第一党支部", "合成党委", temp_id="t1")], migrate_to_branch_id="t1",
    )
    branch_id = first.branch_ids[0]
    assert first.migrated_count == 1
    assert first.skipped_missing_sid_count == 1
    assert first.legacy_completed is False

    # 部分迁入期间，四个不传 branch_id 的旧写入口必须立即拒绝写入，防止旧主档与支部漂移
    for call in (
        lambda: set_party_stage(store, USER, "10001", "中共党员"),
        lambda: set_party_stage_bulk(store, USER, ["10001", "10002"], "中共党员"),
        lambda: clear_party_stage(store, USER, "10001"),
        lambda: clear_party_stage_bulk(store, USER, ["10001"]),
    ):
        with pytest.raises(PartyLegacyReadOnlyError, match="只读兼容"):
            call()

    assert students_path.read_bytes() == students_before
    assert [(m.student_id, m.stage) for m in load_party_roster(store, USER, branch_id=branch_id)] == [
        ("10001", "团员"),
    ]
    # 旧版读接口仍只读可用
    assert [(m.student_id or m.name, m.stage) for m in load_party_roster(store, USER)] == [
        ("10001", "团员"),
        ("合成待补学号", "入党积极分子"),
    ]

    # 补齐学号后，续迁仍可正常完成
    updated_students = load_user_json(store, USER, STUDENTS_FILE, strict=True)
    record = updated_students["rows"].pop("name:合成待补学号")
    record["student_id"] = "sid:10009"
    updated_students["rows"]["sid:10009"] = record
    save_user_json(store, USER, STUDENTS_FILE, updated_students)

    final = create_branches_and_migrate(store, USER, [], migrate_to_branch_id=branch_id)
    assert final.migrated_count == 1
    assert final.skipped_missing_sid_count == 0
    assert final.legacy_completed is True
    assert [(m.student_id, m.stage) for m in load_party_roster(store, USER, branch_id=branch_id)] == [
        ("10001", "团员"),
        ("10009", "入党积极分子"),
    ]


def test_bulk_reject_existing_rejects_whole_batch_and_keeps_original_member(roster, monkeypatch):
    store = roster.store
    first, _ = _two_branches(store)
    set_party_stage(store, USER, "10001", "中共党员", "原备注", year="2024-2025", branch_id=first)
    path = user_file(store, USER, PARTY_BRANCHES_FILE)
    before = path.read_bytes()
    audited = []
    monkeypatch.setattr(party_module, "_audit", lambda *args, **kwargs: audited.append(args))

    with pytest.raises(PartyMemberConflictError) as caught:
        set_party_stage_bulk(
            store, USER, ["sid:10001", "10002"], "团员", note="新备注", branch_id=first,
            reject_existing=True,
        )

    error = caught.value
    assert isinstance(error, ValueError)
    assert error.conflict_student_ids == ("10001",)
    assert error.existing_student_ids == ("10001",)
    assert error.archived_student_ids == ()
    assert error.branch_id == first
    assert "已在当前支部" in str(error) and "10001" in str(error)
    assert audited == []
    assert path.read_bytes() == before, "冲突时整批零落盘，同批未冲突学生也不写入"
    payload = _payload(store)
    assert payload["members"][first]["sid:10001"]["stage"] == "中共党员"
    assert payload["members"][first]["sid:10001"]["note"] == "原备注"
    assert payload["members"][first]["sid:10001"]["year"] == "2024-2025"
    assert "sid:10002" not in payload["members"][first]


def test_bulk_require_active_rejects_archived_target_atomically(roster, monkeypatch):
    store = roster.store
    first, _ = _two_branches(store)
    set_party_stage(store, USER, "10001", "团员", "在册原备注", branch_id=first)
    roster.update("10003", archived=True)
    path = user_file(store, USER, PARTY_BRANCHES_FILE)
    before = path.read_bytes()
    audited = []
    monkeypatch.setattr(party_module, "_audit", lambda *args, **kwargs: audited.append(args))

    with pytest.raises(PartyMemberConflictError) as caught:
        set_party_stage_bulk(
            store, USER, ["10001", "10003"], "发展对象", note="覆盖备注", branch_id=first,
            require_active=True,
        )

    error = caught.value
    assert error.conflict_student_ids == ("10003",)
    assert error.existing_student_ids == ()
    assert error.archived_student_ids == ("10003",)
    assert error.branch_id == first
    assert "已归档" in str(error) and "10003" in str(error)
    assert audited == []
    assert path.read_bytes() == before, "归档冲突时整批零落盘"
    payload = _payload(store)
    assert (payload["members"][first]["sid:10001"]["stage"], payload["members"][first]["sid:10001"]["note"]) == (
        "团员", "在册原备注",
    )
    assert "sid:10003" not in payload["members"][first]


def test_bulk_conflict_error_dedups_and_reports_existing_and_archived(roster):
    store = roster.store
    first, _ = _two_branches(store)
    set_party_stage(store, USER, "10001", "团员", "原备注", branch_id=first)
    set_party_stage(store, USER, "10003", "入党积极分子", "归档原备注", branch_id=first)
    roster.update("10003", archived=True)
    path = user_file(store, USER, PARTY_BRANCHES_FILE)
    before = path.read_bytes()

    with pytest.raises(PartyMemberConflictError) as caught:
        set_party_stage_bulk(
            store, USER, ["sid:10001", "10001", "10003", "sid:10003"], "中共党员",
            branch_id=first, reject_existing=True, require_active=True,
        )

    error = caught.value
    assert error.conflict_student_ids == ("10001", "10003")
    assert error.existing_student_ids == ("10001", "10003")
    assert error.archived_student_ids == ("10003",)
    assert "已在当前支部" in str(error) and "已归档" in str(error)
    assert path.read_bytes() == before


def test_bulk_conflict_guards_are_scoped_to_target_branch_and_defaults_keep_overwrite(roster):
    store = roster.store
    first, second = _two_branches(store)
    set_party_stage(store, USER, "10001", "团员", "第一支部备注", branch_id=first)
    roster.update("10003", archived=True)

    # 学生在其他支部已有身份，不妨碍加入当前支部
    joined = set_party_stage_bulk(
        store, USER, ["10001"], "预备党员", note="第二支部备注", branch_id=second,
        reject_existing=True, require_active=True,
    )
    assert (joined[0].student_id, joined[0].stage, joined[0].note) == ("10001", "预备党员", "第二支部备注")
    assert load_party_roster(store, USER, branch_id=first)[0].stage == "团员"

    # 默认参数保持原有覆盖语义（已有成员与归档学生均按原行为更新）
    overwritten = set_party_stage_bulk(store, USER, ["10001"], "发展对象", note="覆盖备注", branch_id=first)
    assert (overwritten[0].stage, overwritten[0].note) == ("发展对象", "覆盖备注")
    archived_write = set_party_stage_bulk(store, USER, ["10003"], "中共党员", branch_id=first)
    assert (archived_write[0].student_id, archived_write[0].stage) == ("10003", "中共党员")
    assert _payload(store)["members"][first]["sid:10003"]["stage"] == "中共党员"


def test_bulk_conflict_guards_reject_legacy_master_path(roster):
    store = roster.store
    students_path = user_file(store, USER, STUDENTS_FILE)
    before = students_path.read_bytes()
    for call in (
        lambda: set_party_stage_bulk(store, USER, ["10001"], "团员", reject_existing=True),
        lambda: set_party_stage_bulk(store, USER, ["10001"], "团员", require_active=True),
    ):
        with pytest.raises(ValueError, match="branch_id"):
            call()
    assert students_path.read_bytes() == before
    assert roster.get("10001")["party_stage"] == ""


def test_bulk_reject_existing_serializes_concurrent_writers(roster):
    store = roster.store
    first, _ = _two_branches(store)

    def _claim(stage):
        return set_party_stage_bulk(
            store, USER, ["10001"], stage, note=f"{stage}备注", branch_id=first,
            reject_existing=True, require_active=True,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(_claim, "团员"), pool.submit(_claim, "预备党员")]
        won, conflicts = [], []
        for future in futures:
            try:
                won.append(future.result())
            except PartyMemberConflictError as exc:
                conflicts.append(exc)

    assert len(won) == 1 and len(conflicts) == 1
    assert conflicts[0].conflict_student_ids == ("10001",)
    winner = won[0][0]
    assert [(m.student_id, m.stage, m.note) for m in load_party_roster(store, USER, branch_id=first)] == [
        ("10001", winner.stage, winner.note),
    ]
    assert len(_payload(store)["members"][first]) == 1
