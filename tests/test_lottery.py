"""摇号后端的课表边界、事务和学生主档联动。"""

from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date, datetime, time, timedelta
from pathlib import Path
from shutil import copy2

import pytest

from core.crypto_store import CryptoError, CryptoStore, load_encrypted, save_encrypted
from core.database import StudentStore, migrate_student_id
from core.lottery import (
    LOTTERY_FILE, LotteryConflictError, LotteryService, NoEligibleStudentError,
    StudentException, TimeSlot, TimetableEntry,
)
from core.student_deletion import purge_class, purge_student
from core.user_store import user_file
from core.workbench_cleanup import clear_all_student_data, clear_inventory
from core.workbench_journal import JOURNAL

USER = "lottery-teacher"
MONDAY = date(2026, 1, 5)
MONDAY_0915 = datetime.combine(MONDAY, time(9, 15))
SLOTS = (TimeSlot("AM", time(9), time(10)), TimeSlot("PM", time(14), time(15)))
HEADERS = ("星期", "大课时段", "课程", "周次", "状态")


@pytest.fixture
def account(tmp_path):
    store = CryptoStore(root=tmp_path / "vault")
    store.register(USER, "lottery-password")
    roster = StudentStore(store=store, username=USER)
    return store, roster, LotteryService(store=store, username=USER)


def _exclusions(service, at=MONDAY_0915, **kwargs):
    return {row.student_id: row.exclusion for row in service.preview_candidates(at=at, **kwargs).candidates}


def _populate(roster):
    roster.add("001", "同名", "A-1")
    roster.add("002", "同名", "A-1")
    roster.add("003", "同名", "B-1")


def _import_file(tmp_path, ext, rows):
    file = tmp_path / f"schedule.{ext}"
    if ext == "csv":
        with file.open("w", newline="", encoding="utf-8-sig") as handle:
            csv.writer(handle).writerows(rows)
    elif ext == "xlsx":
        from openpyxl import Workbook

        book = Workbook()
        for row in rows:
            book.active.append(row)
        book.save(file)
        book.close()
    else:
        xlwt = pytest.importorskip("xlwt", reason="生成合成 .xls 测试输入需要 xlwt")
        book = xlwt.Workbook()
        sheet = book.add_sheet("课表")
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                sheet.write(i, j, value)
        book.save(str(file))
    return file


def test_three_layers_distinguish_uncovered_from_explicitly_free(account):
    _, roster, service = account
    _populate(roster)
    service.configure(SLOTS, first_monday=MONDAY)
    service.set_timetable("class", "A-1", (TimetableEntry(1, "AM", "班级课"),))
    service.set_timetable("personal", "001", (TimetableEntry(1, "PM", "个人课"),))
    service.set_timetable("personal", "002", (TimetableEntry(1, "AM", no_class=True),))
    service.set_timetable("personal", "003", (TimetableEntry(1, "AM", "个人课"),))
    assert _exclusions(service) == {"sid:001": "in_class", "sid:002": None, "sid:003": "in_class"}
    service.set_exceptions("001", (StudentException(MONDAY, "AM", True),))
    service.set_exceptions("002", (StudentException(MONDAY, "AM", False, "临时课"),))
    service.set_exceptions("003", (StudentException(MONDAY, "AM", True),))
    assert _exclusions(service) == {"sid:001": None, "sid:002": "in_class", "sid:003": None}
    assert _exclusions(service, MONDAY_0915.replace(hour=14))["sid:001"] == "in_class"


def test_week_restrictions_without_first_monday_are_conservative(account):
    _, roster, service = account
    roster.add("001", "甲", "A-1")
    service.configure(SLOTS)
    service.set_timetable("class", "A-1", (TimetableEntry(1, "AM", weeks=(2,)),))
    service.set_timetable("personal", "001", (TimetableEntry(1, "AM", weeks=(1,), no_class=True),))
    preview = service.preview_candidates(at=MONDAY_0915)
    assert preview.missing_first_monday
    assert preview.candidates[0].exclusion == "in_class"
    service.configure(SLOTS, first_monday=MONDAY)
    assert not service.preview_candidates(at=MONDAY_0915).missing_first_monday
    assert _exclusions(service)["sid:001"] is None
    assert _exclusions(service, MONDAY_0915 + timedelta(days=7))["sid:001"] == "in_class"


@pytest.mark.parametrize(("clock", "reason"), [
    (time(8, 45), None), (time(8, 45, 1), "next_class"), (time(9), "in_class"),
    (time(9, 30), "in_class"), (time(9, 59, 59), "in_class"), (time(10), None),
])
def test_halves_of_large_class_and_strict_lead_time(account, clock, reason):
    _, roster, service = account
    roster.add("001", "甲", "A-1")
    service.configure(SLOTS, lead_minutes=15)
    service.set_timetable("class", "A-1", (TimetableEntry(1, "AM"),))
    assert _exclusions(service, datetime.combine(MONDAY, clock))["sid:001"] == reason


def test_lead_time_across_midnight(account):
    _, roster, service = account
    roster.add("001", "甲", "A-1")
    slots = (TimeSlot("early", time(0, 5), time(1)),)
    service.configure(slots, lead_minutes=15)
    service.set_timetable("class", "A-1", (TimetableEntry(1, "early"),))
    assert _exclusions(service, datetime(2026, 1, 4, 23, 50))["sid:001"] is None
    assert _exclusions(service, datetime(2026, 1, 4, 23, 51))["sid:001"] == "next_class"


@pytest.mark.parametrize("extension", ["xls", "xlsx", "csv"])
def test_import_real_formats_merge_replace_and_revision(account, tmp_path, extension):
    store, roster, service = account
    roster.add("001", "甲", "A-1")
    service.configure(SLOTS)
    old = TimetableEntry(2, "PM", "旧课")
    service.set_timetable("personal", "001", (old,))
    source = _import_file(tmp_path, extension, [
        HEADERS, ("周一", "AM", "合成课程", "1-2，4", "有课"),
    ])
    payload = user_file(store, USER, LOTTERY_FILE)
    original = payload.read_bytes()
    merge = service.preview_import(source, kind="personal", target="001")
    replace = service.preview_import(source, kind="personal", target="sid:001", mode="replace")
    expected = TimetableEntry(1, "AM", "合成课程", (1, 2, 4))
    assert merge.issues == replace.issues == ()
    assert merge.before == replace.before == (old,)
    assert merge.after == (expected, old) and replace.after == (expected,)
    assert payload.read_bytes() == original
    assert service.apply_import(merge) == (expected, old)
    with pytest.raises(LotteryConflictError):
        service.apply_import(replace)
    fresh = service.preview_import(source, kind="personal", target="001", mode="replace")
    assert service.apply_import(fresh) == (expected,)
    with pytest.raises(LotteryConflictError):
        service.apply_import(fresh)


def test_import_reports_bad_rows_and_rejects_partial_commit(account, tmp_path):
    _, _, service = account
    service.configure(SLOTS)
    original = service.snapshot().revision
    source = _import_file(tmp_path, "csv", [HEADERS, (1, "AM", "好记录", "1-3", ""),
        (2, "missing", "", "", ""), (1, "AM", "重叠周次", "3-5", ""),
        (9, "PM", "", "", ""), (3, "PM", "无课也填课名", "", "无课")])
    preview = service.preview_import(source, kind="class", target="A-1")
    assert [item.row for item in preview.issues] == [3, 4, 5, 6]
    assert len(preview.incoming) == 1
    with pytest.raises(ValueError, match="预览"):
        service.apply_import(preview)
    assert service.snapshot().revision == original


def test_preview_is_read_only_even_with_pending_roster_recovery(account):
    store, roster, service = account
    roster.add("001", "甲", "A-1")
    pending = user_file(store, USER, JOURNAL)
    save_encrypted({"entries": {}}, pending, root=store.root)
    before = pending.read_bytes()
    with pytest.raises(CryptoError, match="等待恢复"):
        service.preview_candidates()
    assert pending.read_bytes() == before
    assert not user_file(store, USER, LOTTERY_FILE).exists()


def test_draw_revalidates_roster_and_force_only_bypasses_timetable(account):
    _, roster, service = account
    _populate(roster)
    service.configure(SLOTS)
    service.set_timetable("class", "A-1", (TimetableEntry(1, "AM"),))
    service.set_disabled("002")
    preview = service.preview_candidates(at=MONDAY_0915, class_name="B-1")
    assert [row.student_id for row in preview.eligible] == ["sid:003"]
    roster.archive("003")
    with pytest.raises(NoEligibleStudentError):
        service.draw(at=MONDAY_0915, class_name="B-1", expected_round=preview.round_number)
    with pytest.raises(NoEligibleStudentError):
        service.draw(at=MONDAY_0915)
    event = service.draw(at=MONDAY_0915, force=True)
    assert event.student_id == "sid:001" and event.forced
    assert _exclusions(service, force=True) == {"sid:001": "drawn", "sid:002": "disabled"}
    with pytest.raises(NoEligibleStudentError):
        service.draw(at=MONDAY_0915, force=True)


def test_atomic_draw_across_two_service_instances(account):
    store, roster, service = account
    _populate(roster)
    second = LotteryService(store=store, username=USER)

    def attempt(index):
        try:
            return (service if index % 2 else second).draw(at=MONDAY_0915)
        except NoEligibleStudentError:
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        events = [event for event in pool.map(attempt, range(12)) if event is not None]
    assert {event.student_id for event in events} == {"sid:001", "sid:002", "sid:003"}
    assert len(events) == len(second.snapshot().current_round.events) == 3


def test_failed_draw_can_retry_without_consuming_candidate(account, monkeypatch):
    _, roster, service = account
    roster.add("001", "甲", "A-1")
    with monkeypatch.context() as patch:
        def fail(*args, **kwargs):
            raise OSError("模拟写入失败")

        patch.setattr("core.lottery.save_user_json", fail)
        with pytest.raises(OSError, match="模拟"):
            service.draw(at=MONDAY_0915)
    assert service.snapshot().current_round.events == ()
    assert service.draw(at=MONDAY_0915).student_id == "sid:001"


def test_withdraw_is_idempotent_and_next_round_preserves_disabled(account):
    _, roster, service = account
    roster.add("001", "甲", "A-1")
    roster.add("002", "乙", "A-1")
    service.set_disabled("002")
    event = service.draw(at=MONDAY_0915)
    withdrawn_at = MONDAY_0915 + timedelta(seconds=1)
    assert service.withdraw(event.event_id, at=withdrawn_at)
    revision = service.snapshot().revision
    assert not service.withdraw(event.event_id)
    assert service.snapshot().revision == revision
    assert service.draw(at=withdrawn_at).student_id == "sid:001"
    assert service.next_round(expected_round=1, at=withdrawn_at).number == 2
    with pytest.raises(LotteryConflictError):
        service.next_round(expected_round=1)
    assert not service.withdraw(event.event_id)
    state = service.snapshot()
    assert state.history[0].events[0].withdrawn_at == withdrawn_at
    assert len(state.history[0].events) == 2
    assert state.history[0].closed_at == withdrawn_at
    assert state.disabled_ids == {"sid:002"}
    assert _exclusions(service) == {"sid:001": None, "sid:002": "disabled"}


def test_rename_archive_restore_and_purge_keep_record_identity_consistent(account):
    store, roster, service = account
    roster.add("001", "甲", "A-1")
    service.configure(SLOTS)
    service.set_timetable("personal", "001", (TimetableEntry(1, "AM"),))
    service.set_exceptions("001", (StudentException(MONDAY, "AM", True),))
    historical = service.draw(at=MONDAY_0915)
    service.next_round(expected_round=1)
    current = service.draw(at=MONDAY_0915)
    service.set_disabled("001")
    assert migrate_student_id("001", "009", store=store, username=USER).student == 1
    state = service.snapshot()
    assert set(state.personal_timetables) == set(state.exceptions) == state.disabled_ids == {"sid:009"}
    assert state.history[0].events[0].student_id == "sid:009"
    assert state.history[0].events[0].event_id == historical.event_id
    assert state.current_round.events[0].student_id == "sid:009"
    assert state.current_round.events[0].event_id == current.event_id
    roster.archive("009")
    assert _exclusions(service, force=True) == {}
    assert service.snapshot().disabled_ids == {"sid:009"}
    roster.restore("009")
    assert _exclusions(service, force=True) == {"sid:009": "disabled"}
    assert purge_student(store, USER, "009")
    state = service.snapshot()
    assert not state.personal_timetables and not state.exceptions and not state.disabled_ids
    assert not state.current_round.events and not state.history[0].events
    assert roster.get("009") is None
    roster.add("009", "新学籍", "B-1")
    assert _exclusions(service) == {"sid:009": None}


def test_roster_write_failure_rolls_back_renamed_or_removed_lottery(account, monkeypatch):
    store, roster, service = account
    roster.add("001", "甲", "A-1")
    service.set_disabled("001")
    file = user_file(store, USER, LOTTERY_FILE)
    original = file.read_bytes()
    with monkeypatch.context() as patch:
        def fail(*args, **kwargs):
            raise OSError("模拟主档写入失败")

        patch.setattr(StudentStore, "_write", fail)
        with pytest.raises(CryptoError, match="学号修改未完成"):
            migrate_student_id("001", "009", store=store, username=USER)
    assert file.read_bytes() == original
    assert roster.has("001") and not roster.has("009")

    from core.student_deletion import save_user_json

    def fail_roster(vault, username, filename, payload):
        if filename == StudentStore.filename:
            raise OSError("模拟主档写入失败")
        return save_user_json(vault, username, filename, payload)

    monkeypatch.setattr("core.student_deletion.save_user_json", fail_roster)
    with pytest.raises(CryptoError, match="已恢复"):
        purge_student(store, USER, "001")
    assert file.read_bytes() == original and roster.has("001")


def _backup_lottery(store, roster):
    active = user_file(store, USER, LOTTERY_FILE)
    backup = store.root / "backup_v2.1.0_lottery" / store.user_dir(roster.uid).name / LOTTERY_FILE
    backup.parent.mkdir(parents=True)
    copy2(active, backup)
    return active, backup


def test_purge_class_removes_class_schedule_and_matching_references_from_backups(account):
    store, roster, service = account
    _populate(roster)
    service.configure(SLOTS)
    for group in ("A-1", "B-1"):
        service.set_timetable("class", group, (TimetableEntry(1, "AM"),))
    service.set_disabled("001")
    service.set_disabled("003")
    active, backup = _backup_lottery(store, roster)
    assert purge_class(store, USER, "A-1") == (True, ("001", "002"))
    for file in (active, backup):
        value = load_encrypted(file, root=store.root)
        assert set(value["class_timetables"]) == {"B-1"}
        assert value["disabled_ids"] == ["sid:003"]


def test_encrypted_lazy_uid_isolation_and_clear_includes_backups(account):
    store, roster, service = account
    roster.add("001", "合成学生名", "A-1")
    file = user_file(store, USER, LOTTERY_FILE)
    assert service.snapshot().revision is None
    assert service.preview_candidates(at=MONDAY_0915).eligible[0].name == "合成学生名"
    assert not file.exists()
    service.configure(SLOTS)
    service.set_timetable("personal", "001", (TimetableEntry(1, "AM", "合成私有课"),))
    service.draw(at=MONDAY_0915, force=True)
    active, backup = _backup_lottery(store, roster)
    assert active.suffix == ".enc"
    for text in ("合成学生名", "合成私有课", "sid:001"):
        assert text.encode("utf-8") not in active.read_bytes()
    saved = load_encrypted(active, root=store.root)
    assert set(saved["personal_timetables"]) == {"sid:001"}
    assert "合成学生名" not in str(saved)
    assert not list(active.parent.glob("lottery*.json"))
    store.register("lottery-peer", "lottery-password")
    peer = LotteryService(store=store, username="lottery-peer")
    assert peer.preview_candidates(at=MONDAY_0915).candidates == ()
    assert peer.snapshot().personal_timetables == {}
    peer.configure(SLOTS)
    assert clear_inventory(store, USER)["摇号课表与历史"] == 1
    assert not clear_all_student_data(store, USER)["failed"]
    assert not active.exists() and not backup.exists()
    assert user_file(store, "lottery-peer", LOTTERY_FILE).is_file()


def test_corrupt_lottery_data_is_never_replaced(account):
    store, roster, service = account
    roster.add("001", "甲", "A-1")
    file: Path = user_file(store, USER, LOTTERY_FILE)
    file.write_bytes(b"broken ciphertext")
    with pytest.raises(CryptoError):
        service.draw(force=True)
    with pytest.raises(CryptoError):
        purge_student(store, USER, "001")
    assert file.read_bytes() == b"broken ciphertext" and roster.has("001")
