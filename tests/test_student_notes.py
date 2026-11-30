"""谈话记录与人工总结纯逻辑模块测试。"""

from datetime import datetime, timedelta

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog

from core.crypto_store import CryptoStore
from core.sensitive_vault import SensitiveVault
from core.student_notes import (
    SUMMARY_HISTORY_LIMIT,
    apply_summary,
    build_interview,
    filter_interviews,
    interview_line,
    restore_summary,
    save_summary_draft,
)
from ui.pages.student_details import edit_interview


def test_build_interview_validation_and_created_at_preserved():
    now = datetime(2026, 11, 27, 10, 0)
    rec = build_interview(
        "id1",
        "2026-11-27 09:50",
        "面谈",
        "学业沟通记录",
        location="办公室",
        participants="本人",
        tags=["学业", "心理", "学业"],
        follow_up="下周复查",
        now=now,
    )
    assert rec["tags"] == ["学业", "心理"]
    assert rec["created_at"] == "2026-11-27T10:00:00"

    later = datetime(2026, 11, 28, 9, 0)
    edited = build_interview(
        "id1",
        "2026-11-27 09:50",
        "电话",
        "补充沟通",
        previous=rec,
        now=later,
    )
    assert edited["created_at"] == rec["created_at"]
    assert edited["updated_at"] == "2026-11-28T09:00:00"

    future = (now + timedelta(minutes=6)).strftime("%Y-%m-%d %H:%M")
    with pytest.raises(ValueError):
        build_interview("id2", future, "面谈", "未来时间", now=now)
    with pytest.raises(ValueError):
        build_interview("id3", "2026-11-27 09:00", "面谈", "   ", now=now)
    with pytest.raises(ValueError):
        build_interview("id4", "2026-11-27 09:00", "面谈", "正文", tags=["不存在"], now=now)
    with pytest.raises(ValueError):
        build_interview("id5", "2026-11-27 09:00", "面谈", "正文", location="x" * 201, now=now)


def test_filter_interviews_and_line_formatting():
    records = [
        {"id": "1", "date": "2026-11-20 10:00", "method": "面谈", "content": "第一条"},
        {"id": "2", "date": "2026-11-25 14:00", "method": "微信", "tags": ["学业", "资助"], "content": "第二条" * 30},
    ]
    all_rows = filter_interviews(records)
    assert [r["id"] for r in all_rows] == ["2", "1"]
    assert [r["id"] for r in filter_interviews(records, method="微信", tag="资助")] == ["2"]

    line = interview_line(all_rows[0])
    assert "[学业/资助]" in line and line.endswith("…")
    legacy_line = interview_line(all_rows[1])
    assert "2026-11-20 10:00" in legacy_line and "第一条" in legacy_line


def test_summary_history_limit_draft_and_restore():
    record: dict = {}
    t0 = datetime(2026, 11, 27, 9, 0)
    assert apply_summary(record, "第一版", t0) is True
    assert apply_summary(record, "第一版", t0) is False
    assert record.get("summary_history", []) == []

    for i in range(1, 7):
        assert apply_summary(record, f"版本 {i}", t0 + timedelta(minutes=i)) is True
    assert len(record["summary_history"]) == SUMMARY_HISTORY_LIMIT
    assert record["summary_history"][0]["text"] == "版本 5"
    assert record["summary"] == "版本 6"

    assert save_summary_draft(record, "草稿内容", t0 + timedelta(minutes=10)) is True
    assert "summary_draft" in record
    assert save_summary_draft(record, "版本 6", t0 + timedelta(minutes=11)) is False
    assert "summary_draft" not in record

    assert restore_summary(record, 0, t0 + timedelta(minutes=12)) is True
    assert record["summary"] == "版本 5"
    assert record["summary_history"][0]["text"] == "版本 6"


def test_edit_interview_dialog_constructs_cleanly(tmp_path):
    app = QApplication.instance() or QApplication([])
    store = CryptoStore(tmp_path / "vault", iterations=2000)
    store.register("teacher01", "synthetic-password-01")
    vault = SensitiveVault(store, "teacher01")
    vault.unlock("synthetic-password-01")

    def close_modal():
        dlg = app.activeModalWidget()
        if isinstance(dlg, QDialog):
            dlg.reject()

    QTimer.singleShot(50, close_modal)
    assert edit_interview(None, vault, "20230001") is False

