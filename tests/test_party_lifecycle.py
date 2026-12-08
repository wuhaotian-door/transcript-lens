"""v2.2.0 B4：党建多支部与学号更正、删档、删班及全量清理的生命周期联动测试。"""

from __future__ import annotations

from datetime import time
from shutil import copy2

import pytest

from core.crypto_store import CryptoError, CryptoStore, load_encrypted, save_encrypted
from core.database import StudentStore, migrate_student_id
from core.lottery import LotteryService, TimeSlot, TimetableEntry
from core.party import (
    PARTY_BRANCHES_FILE,
    PartyLegacyReadOnlyError,
    clear_party_stage,
    create_branches_and_migrate,
    create_party_branches,
    load_party_roster,
    load_party_workspace,
    set_party_stage,
    student_party_memberships,
)
from core.student_deletion import purge_class, purge_student
from core.user_store import save_user_json, user_file
from core.workbench_cleanup import clear_all_student_data, clear_inventory

USER = "party_lifecycle_user"
PASSWORD = "party-lifecycle-password"


def _make_account(tmp_path):
    store = CryptoStore(root=tmp_path)
    store.register(USER, PASSWORD)
    roster = StudentStore(store=store, username=USER)
    return store, roster


def _backup_party(store: CryptoStore, roster: StudentStore):
    active = user_file(store, USER, PARTY_BRANCHES_FILE)
    backup = store.root / "backup_v2.2.0_party" / store.user_dir(roster.uid).name / PARTY_BRANCHES_FILE
    backup.parent.mkdir(parents=True, exist_ok=True)
    copy2(active, backup)
    return active, backup


def _add_legacy_missing_sid_row(store: CryptoStore, name: str, stage: str) -> None:
    """往主档写入一条缺少学号的旧版党建记录（模拟历史 name: 键数据）。"""
    rows = StudentStore(store=store, username=USER)._load(strict=False, recover=False)
    key = f"name:{name}"
    rows[key] = {
        "student_id": key,
        "name": name,
        "class_name": "计科2401",
        "party_stage": stage,
        "party_note": "待补号历史记录",
        "party_year": "2024-2025",
        "party_since": "2024-10-01",
        "updated_at": "2025-01-01T10:00:00",
        "archived": False,
    }
    StudentStore(store=store, username=USER)._write(rows)


def test_rename_and_migrate_student_id_syncs_all_branches_and_migrated_keys(tmp_path):
    store, roster = _make_account(tmp_path)
    roster.add("2024001", "张一", "计科2401")
    roster.add("2024002", "李二", "计科2401")
    set_party_stage(store, USER, "2024001", "团员", note="旧主档备注", year="2024-2025", since="2024-09-01")

    result = create_branches_and_migrate(
        store,
        USER,
        [
            {"temp_id": "t1", "name": "本科生第一党支部", "org_path": "计算机学院党委 / 本科生第一党支部"},
            {"temp_id": "t2", "name": "本科生第二党支部", "org_path": "计算机学院党委 / 本科生第二党支部"},
        ],
        migrate_to_branch_id="t1",
    )
    b1, b2 = result.branch_ids
    set_party_stage(store, USER, "2024001", "入党积极分子", note="二支部跟进", year="2025-2026", branch_id=b2)
    set_party_stage(store, USER, "2024002", "团员", branch_id=b1)

    report = migrate_student_id("2024001", "2024099", store=store, username=USER)
    assert report.student == 1
    assert not roster.has("2024001") and roster.has("2024099")

    assert student_party_memberships(store, USER, "2024001") == []
    memberships = student_party_memberships(store, USER, "2024099")
    assert [(m.branch_id, m.stage, m.year) for m in memberships] == [
        (b1, "团员", "2024-2025"),
        (b2, "入党积极分子", "2025-2026"),
    ]
    assert [m.student_id for m in load_party_roster(store, USER, branch_id=b1)] == ["2024002", "2024099"]
    assert [m.student_id for m in load_party_roster(store, USER, branch_id=b2)] == ["2024099"]

    raw = load_encrypted(user_file(store, USER, PARTY_BRANCHES_FILE), root=store.root)
    assert raw["migrated_legacy_keys"] == ["sid:2024099"]
    assert "sid:2024001" not in raw["members"][b1]
    assert "sid:2024001" not in raw["members"][b2]


def test_rename_rollback_restores_party_and_lottery_when_roster_write_fails(tmp_path, monkeypatch):
    store, roster = _make_account(tmp_path)
    roster.add("2024001", "张一", "计科2401")
    b1 = create_party_branches(store, USER, [{"name": "第一党支部", "org_path": "学院党委 / 第一党支部"}])[0]
    set_party_stage(store, USER, "2024001", "发展对象", branch_id=b1)

    lottery = LotteryService(store=store, username=USER)
    lottery.configure((TimeSlot("AM", time(8), time(10)),))
    lottery.set_timetable("personal", "2024001", (TimetableEntry(1, "AM", "高数"),))

    party_file = user_file(store, USER, PARTY_BRANCHES_FILE)
    party_before = party_file.read_bytes()

    def broken_write(self, rows):
        raise OSError("模拟磁盘写失败")

    monkeypatch.setattr(StudentStore, "_write", broken_write)
    with pytest.raises(CryptoError):
        roster.rename("2024001", "2024088")

    assert party_file.read_bytes() == party_before
    assert roster.has("2024001") and not roster.has("2024088")
    assert [m.student_id for m in load_party_roster(store, USER, branch_id=b1)] == ["2024001"]
    assert set(lottery.snapshot().personal_timetables) == {"sid:2024001"}


def test_rename_blocks_when_party_payload_corrupt(tmp_path):
    store, roster = _make_account(tmp_path)
    roster.add("2024001", "张一", "计科2401")
    party_file = user_file(store, USER, PARTY_BRANCHES_FILE)
    party_file.write_bytes(b"corrupt-party-bytes")

    with pytest.raises(CryptoError):
        roster.rename("2024001", "2024077")

    assert party_file.read_bytes() == b"corrupt-party-bytes"
    assert roster.has("2024001") and not roster.has("2024077")


def test_legacy_missing_sid_student_can_resume_migration_after_sid_backfill(tmp_path):
    store, roster = _make_account(tmp_path)
    roster.add("2024001", "有学号甲", "计科2401")
    set_party_stage(store, USER, "2024001", "团员")
    _add_legacy_missing_sid_row(store, "缺学号乙", "预备党员")

    first = create_branches_and_migrate(
        store,
        USER,
        [{"temp_id": "t1", "name": "第一党支部", "org_path": "学院党委 / 第一党支部"}],
        migrate_to_branch_id="t1",
    )
    b1 = first.branch_ids[0]
    assert first.migrated_count == 1
    assert first.skipped_missing_sid_count == 1
    assert first.legacy_completed is False

    # 补齐缺学号历史学生的学号后，应可继续迁入，且不重复迁入 2024001
    roster.rename("name:缺学号乙", "2024999")
    workspace = load_party_workspace(store, USER)
    assert workspace.has_legacy_data is True
    assert workspace.legacy_count == 1
    assert workspace.legacy_missing_sid_count == 0

    second = create_branches_and_migrate(store, USER, [], migrate_to_branch_id=b1)
    assert second.migrated_count == 1
    assert second.skipped_missing_sid_count == 0
    assert second.legacy_completed is True
    assert [(m.student_id, m.stage) for m in load_party_roster(store, USER, branch_id=b1)] == [
        ("2024001", "团员"),
        ("2024999", "预备党员"),
    ]


def test_purge_student_cleans_active_and_backup_party_and_keeps_legacy_guard_locked(tmp_path):
    store, roster = _make_account(tmp_path)
    roster.add("2024001", "有学号甲", "计科2401")
    roster.add("2024002", "留存乙", "计科2401")
    set_party_stage(store, USER, "2024001", "入党积极分子")
    _add_legacy_missing_sid_row(store, "缺学号丙", "团员")

    result = create_branches_and_migrate(
        store,
        USER,
        [
            {"temp_id": "t1", "name": "第一党支部", "org_path": "学院党委 / 第一党支部"},
            {"temp_id": "t2", "name": "第二党支部", "org_path": "学院党委 / 第二党支部"},
        ],
        migrate_to_branch_id="t1",
    )
    b1, b2 = result.branch_ids
    set_party_stage(store, USER, "2024001", "发展对象", branch_id=b2)
    set_party_stage(store, USER, "2024002", "团员", branch_id=b1)

    # 模拟删除前磁盘上是旧版载荷（缺少 legacy_migration_started 字段，但 migrated_legacy_keys 非空）
    active = user_file(store, USER, PARTY_BRANCHES_FILE)
    legacy_shape = load_encrypted(active, root=store.root)
    legacy_shape.pop("legacy_migration_started", None)
    save_encrypted(legacy_shape, active, root=store.root)
    active, backup = _backup_party(store, roster)

    assert purge_student(store, USER, "2024001") is True
    assert not roster.has("2024001")

    for file in (active, backup):
        saved = load_encrypted(file, root=store.root)
        assert "sid:2024001" not in saved["members"][b1]
        assert "sid:2024001" not in saved["members"][b2]
        assert "sid:2024002" in saved["members"][b1]
        assert saved["migrated_legacy_keys"] == []
        assert saved["legacy_migrated"] is False
        assert saved["legacy_migration_started"] is True

    # 删除最后一个已迁入学生并清空 migrated_legacy_keys 后，旧写入口仍须保持只读禁止
    with pytest.raises(PartyLegacyReadOnlyError):
        set_party_stage(store, USER, "2024002", "预备党员")
    with pytest.raises(PartyLegacyReadOnlyError):
        clear_party_stage(store, USER, "2024002")


def test_purge_student_rollback_and_corrupt_guard(tmp_path, monkeypatch):
    store, roster = _make_account(tmp_path)
    roster.add("2024001", "张一", "计科2401")
    b1 = create_party_branches(store, USER, [{"name": "第一党支部", "org_path": "学院党委 / 第一党支部"}])[0]
    set_party_stage(store, USER, "2024001", "团员", branch_id=b1)
    active, backup = _backup_party(store, roster)
    active_before = active.read_bytes()
    backup_before = backup.read_bytes()

    import core.student_deletion as deletion_mod

    real_save = deletion_mod.save_user_json

    def fail_on_roster(s, username, filename, payload):
        if filename == StudentStore.filename:
            raise OSError("模拟主档写失败")
        return real_save(s, username, filename, payload)

    monkeypatch.setattr(deletion_mod, "save_user_json", fail_on_roster)
    with pytest.raises(CryptoError):
        purge_student(store, USER, "2024001")

    assert active.read_bytes() == active_before
    assert backup.read_bytes() == backup_before
    assert roster.has("2024001")

    monkeypatch.setattr(deletion_mod, "save_user_json", real_save)
    active.write_bytes(b"corrupt-ciphertext")
    with pytest.raises(CryptoError):
        purge_student(store, USER, "2024001")
    assert active.read_bytes() == b"corrupt-ciphertext"
    assert roster.has("2024001")


def test_purge_class_only_cleans_exclusive_students_and_keeps_shared_memberships(tmp_path):
    store, roster = _make_account(tmp_path)
    roster.add("2024001", "甲独占", "A-1")
    roster.add("2024002", "乙跨班", "A-1")
    roster.add("2024003", "丙他班", "B-1")

    save_user_json(store, USER, "class_A-1_y1.json.enc", {
        "students": [
            {"key": "sid:2024001", "student_id": "2024001", "name": "甲独占"},
            {"key": "sid:2024002", "student_id": "2024002", "name": "乙跨班"},
        ],
    })
    save_user_json(store, USER, "class_B-1_y1.json.enc", {
        "students": [
            {"key": "sid:2024002", "student_id": "2024002", "name": "乙跨班"},
            {"key": "sid:2024003", "student_id": "2024003", "name": "丙他班"},
        ],
    })

    b1, b2 = create_party_branches(
        store,
        USER,
        [
            {"name": "第一党支部", "org_path": "学院党委 / 第一党支部"},
            {"name": "第二党支部", "org_path": "学院党委 / 第二党支部"},
        ],
    )
    set_party_stage(store, USER, "2024001", "团员", branch_id=b1)
    set_party_stage(store, USER, "2024002", "入党积极分子", branch_id=b1)
    set_party_stage(store, USER, "2024002", "发展对象", branch_id=b2)
    set_party_stage(store, USER, "2024003", "中共党员", branch_id=b2)
    active, backup = _backup_party(store, roster)

    deleted, purged = purge_class(store, USER, "A-1")
    assert deleted is True
    assert purged == ("2024001",)
    assert not roster.has("2024001")
    assert roster.has("2024002") and roster.has("2024003")

    for file in (active, backup):
        saved = load_encrypted(file, root=store.root)
        assert set(saved["members"][b1]) == {"sid:2024002"}
        assert set(saved["members"][b2]) == {"sid:2024002", "sid:2024003"}


def test_workbench_cleanup_counts_and_removes_party_active_and_backups_only_for_current_user(tmp_path):
    store, roster = _make_account(tmp_path)
    roster.add("2024001", "甲", "A-1")
    b1 = create_party_branches(store, USER, [{"name": "第一党支部", "org_path": "学院党委 / 第一党支部"}])[0]
    set_party_stage(store, USER, "2024001", "团员", branch_id=b1)
    active, backup = _backup_party(store, roster)

    peer = "party_peer_user"
    store.register(peer, PASSWORD)
    peer_roster = StudentStore(store=store, username=peer)
    peer_roster.add("2024999", "他号学生", "C-1")
    peer_b1 = create_party_branches(store, peer, [{"name": "他号支部", "org_path": "学院党委 / 他号支部"}])[0]
    set_party_stage(store, peer, "2024999", "团员", branch_id=peer_b1)
    peer_file = user_file(store, peer, PARTY_BRANCHES_FILE)

    inv = clear_inventory(store, USER)
    assert inv["党支部与名册"] == 1
    assert inv["本机备份"] == 1

    res = clear_all_student_data(store, USER)
    assert res["failed"] == []
    assert not active.exists()
    assert not backup.exists()
    assert peer_file.is_file()


def test_backup_then_rename_then_purge_student_leaves_no_old_sid_in_backup(tmp_path, monkeypatch):
    store, roster = _make_account(tmp_path)
    roster.add("2024001", "张一", "计科2401")
    roster.add("2024002", "李二", "计科2401")
    set_party_stage(store, USER, "2024001", "团员", note="旧主档备注", year="2024-2025")

    result = create_branches_and_migrate(
        store,
        USER,
        [
            {"temp_id": "t1", "name": "第一党支部", "org_path": "学院党委 / 第一党支部"},
            {"temp_id": "t2", "name": "第二党支部", "org_path": "学院党委 / 第二党支部"},
        ],
        migrate_to_branch_id="t1",
    )
    b1, b2 = result.branch_ids
    set_party_stage(store, USER, "2024001", "入党积极分子", branch_id=b2)
    set_party_stage(store, USER, "2024002", "团员", branch_id=b1)
    active, backup = _backup_party(store, roster)

    # 先验证主档写入失败时，活动目录与迁移备份同步回滚
    active_before = active.read_bytes()
    backup_before = backup.read_bytes()
    real_write = StudentStore._write

    def broken_write(self, rows):
        raise OSError("模拟主档写失败")

    monkeypatch.setattr(StudentStore, "_write", broken_write)
    with pytest.raises(CryptoError):
        roster.rename("2024001", "2024099")
    assert active.read_bytes() == active_before
    assert backup.read_bytes() == backup_before
    monkeypatch.setattr(StudentStore, "_write", real_write)

    # 连续场景：备份 -> 更正学号 -> 彻底删档
    report = migrate_student_id("2024001", "2024099", store=store, username=USER)
    assert report.student == 1
    for file in (active, backup):
        renamed = load_encrypted(file, root=store.root)
        assert "sid:2024001" not in renamed["members"][b1]
        assert "sid:2024001" not in renamed["members"][b2]
        assert "sid:2024099" in renamed["members"][b1]
        assert "sid:2024099" in renamed["members"][b2]
        assert renamed["migrated_legacy_keys"] == ["sid:2024099"]

    assert purge_student(store, USER, "2024099") is True
    assert not roster.has("2024001") and not roster.has("2024099")
    for file in (active, backup):
        purged = load_encrypted(file, root=store.root)
        assert "sid:2024001" not in purged["members"][b1]
        assert "sid:2024001" not in purged["members"][b2]
        assert "sid:2024099" not in purged["members"][b1]
        assert "sid:2024099" not in purged["members"][b2]
        assert "sid:2024002" in purged["members"][b1]
        assert purged["migrated_legacy_keys"] == []
        assert purged["legacy_migration_started"] is True


def test_backup_then_rename_then_purge_class_leaves_no_old_sid_in_backup(tmp_path):
    store, roster = _make_account(tmp_path)
    roster.add("2024001", "甲独占", "A-1")
    roster.add("2024002", "乙跨班", "A-1")
    roster.add("2024003", "丙他班", "B-1")
    set_party_stage(store, USER, "2024001", "团员", year="2024-2025")

    save_user_json(store, USER, "class_A-1_y1.json.enc", {
        "students": [
            {"key": "sid:2024001", "student_id": "2024001", "name": "甲独占"},
            {"key": "sid:2024002", "student_id": "2024002", "name": "乙跨班"},
        ],
    })
    save_user_json(store, USER, "class_B-1_y1.json.enc", {
        "students": [
            {"key": "sid:2024002", "student_id": "2024002", "name": "乙跨班"},
            {"key": "sid:2024003", "student_id": "2024003", "name": "丙他班"},
        ],
    })

    result = create_branches_and_migrate(
        store,
        USER,
        [
            {"temp_id": "t1", "name": "第一党支部", "org_path": "学院党委 / 第一党支部"},
            {"temp_id": "t2", "name": "第二党支部", "org_path": "学院党委 / 第二党支部"},
        ],
        migrate_to_branch_id="t1",
    )
    b1, b2 = result.branch_ids
    set_party_stage(store, USER, "2024002", "入党积极分子", branch_id=b1)
    set_party_stage(store, USER, "2024002", "发展对象", branch_id=b2)
    set_party_stage(store, USER, "2024003", "中共党员", branch_id=b2)
    active, backup = _backup_party(store, roster)

    # 连续场景：备份 -> 更正学号 -> 删班
    report = migrate_student_id("2024001", "2024088", store=store, username=USER)
    assert report.student == 1

    deleted, purged = purge_class(store, USER, "A-1")
    assert deleted is True
    assert purged == ("2024088",)
    assert not roster.has("2024001") and not roster.has("2024088")
    assert roster.has("2024002") and roster.has("2024003")

    for file in (active, backup):
        saved = load_encrypted(file, root=store.root)
        assert set(saved["members"][b1]) == {"sid:2024002"}
        assert set(saved["members"][b2]) == {"sid:2024002", "sid:2024003"}
        assert saved["migrated_legacy_keys"] == []
        assert saved["legacy_migration_started"] is True
