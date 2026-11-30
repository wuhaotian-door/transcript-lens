"""v2.0.1 数据刷新总线、异步提交、惰性刷新与隐私配置测试。"""

from PySide6.QtWidgets import QApplication

from core.crypto_store import CryptoStore
from core.database import GradeHistoryDB, StudentStore
from core.scholarship import ClassRecord
from core.sensitive_vault import SensitiveVault
from core.workbench_cleanup import clear_all_student_data
from ui.data_bus import DataBus
from ui.main_window import ARCHIVE_PAGE_INDEX, MainWindow
from ui.pages.analysis_page import ImportCommit, commit_grade_import


def test_data_bus_single_publish_and_busy_edge():
    bus = DataBus()
    changed = []
    bus.data_changed.connect(lambda kinds, rev: changed.append((kinds, rev)))
    busy_events = []
    bus.busy_changed.connect(busy_events.append)

    rev1 = bus.publish({"students", "grades"})
    rev2 = bus.publish(["classes"])
    assert rev1 == 1 and rev2 == 2
    assert changed == [(frozenset({"students", "grades"}), 1), (frozenset({"classes"}), 2)]

    bus.set_busy(False)
    bus.set_busy(True)
    bus.set_busy(True)
    bus.set_busy(False)
    assert busy_events == [True, False]


def test_commit_grade_import_persists_and_handles_anonymous(tmp_path):
    store = CryptoStore(tmp_path / "vault", iterations=2000)
    store.register("teacher01", "synthetic-password-01")

    record = ClassRecord(
        class_name="2023-1",
        source="grades.xlsx",
        term="大一上",
        students=[{"student": "测试生", "student_id": "0001", "key": "sid:0001", "academic": 87.0, "total_credit": 3.0, "courses": []}],
        school_year="2023-2024",
    )
    plan = ImportCommit(
        class_name="2023-1",
        students=[("0001", "测试生")],
        class_record=record,
        archive_payload=None,
        history_records=[{"student_id": "0001", "course_name": "验证科目", "score": 87, "credit": 3}],
        semester="大一上",
        decisions={},
    )
    outcome = commit_grade_import(store, "teacher01", plan)
    assert outcome.class_saved is True
    assert StudentStore(store=store, username="teacher01").has("0001")
    assert GradeHistoryDB(store=store, username="teacher01").count() == 1
    assert "新增 1 条" in outcome.history_text

    anon_outcome = commit_grade_import(store, "", plan)
    assert anon_outcome.class_saved is False
    assert anon_outcome.notes


def test_main_window_defers_background_page_reload(monkeypatch, tmp_path):
    _ = QApplication.instance() or QApplication([])
    store = CryptoStore(tmp_path / "vault", iterations=2000)
    store.register("teacher01", "synthetic-password-01")

    window = MainWindow(store=store)
    window.set_user("teacher01")
    calls = []
    monkeypatch.setattr(window.archive_page, "reload", lambda: calls.append("reload"))
    monkeypatch.setattr(window.scholarship_page, "reload_classes", lambda **_kw: None)
    monkeypatch.setattr(window.mentor_page, "reload", lambda: None)

    window.data_bus.publish({"students", "grades"})
    assert calls == []

    window.goto(ARCHIVE_PAGE_INDEX)
    assert calls == ["reload"]
    window.close()


def test_sensitive_vault_lock_minutes_and_clear_retention(tmp_path):
    store = CryptoStore(tmp_path / "vault", iterations=2000)
    store.register("teacher01", "synthetic-password-01")

    vault = SensitiveVault(store, "teacher01")
    assert vault.lock_minutes == 10
    vault.set_lock_minutes(5)

    reloaded = SensitiveVault(store, "teacher01")
    assert reloaded.lock_seconds == 300
    assert reloaded.lock_minutes == 5

    try:
        reloaded.set_lock_minutes(7)
    except ValueError:
        pass
    else:
        raise AssertionError("Expected ValueError for unsupported lock minutes")

    clear_all_student_data(store, "teacher01")
    after_clear = SensitiveVault(store, "teacher01")
    assert after_clear.lock_seconds == 300
