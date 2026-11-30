"""任务 G（心理辅导前端）UI 回归测试：对话框、资料页、成长档案名单与脱敏锁库。"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import date
from pathlib import Path
import re

from docx import Document
import pytest
from PySide6.QtCore import QRect, QTimer
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QGraphicsOpacityEffect,
    QLabel,
    QPushButton,
    QStyleOptionViewItem,
)

from core.archival import Archive
from core.crypto_store import CryptoStore
from core.database import StudentStore
from core.psych_counseling import (
    CounselingForm,
    FORM_TITLE,
    LOCKED_CONTACT_HINT,
    PsychStatus,
    load_counseling_records,
    load_psych_state,
    save_psych_state,
)
from core.sensitive_vault import SensitiveVault
from ui.pages.archive_page import (
    ArchivePage,
    _PSYCH_ITEM_HEIGHT,
    _ROLE_CLASS_GROUP,
    _ROLE_ID,
    _ROLE_PSYCH_NOTE,
    _ROLE_PSYCH_STATUS,
    _ROLE_PSYCH_TONE,
    _ROLE_PSYCH_UPDATED,
)
from ui.pages.profile_shared import ITEM_HEIGHT, build_empty_student_archive
from ui.pages.student_details import StudentDetails
from ui import psych_counseling_dialog
from ui.psych_counseling_dialog import (
    PsychCounselingDialog,
    default_export_filename,
)

USER = "辅导员甲"
PASSWORD = "Synthetic-psych-ui-202!"
SID_A = "2023001"
SID_B = "2023002"
TODAY = date(2025, 3, 27)
_MD_FORBIDDEN = re.compile(r"(^|\s)(#{1,6}\s|\*\*|__|`{1,3})")


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def env(tmp_path):
    store = CryptoStore(tmp_path / "vault", iterations=2000)
    store.register(USER, PASSWORD)
    roster = StudentStore(store=store, username=USER)
    roster.add(SID_A, "同名同学", "软件2301", gender="女")
    roster.add(SID_B, "同名同学", "软件2301", gender="男")
    vault = SensitiveVault(store, USER)
    vault.unlock(PASSWORD)
    contacts = {
        "student_phone": {"hint": "138****0000", "cipher": vault.seal_phone(SID_A, "student_phone", "13800000000")},
        "father_phone": {"hint": "139****0001", "cipher": vault.seal_phone(SID_A, "father_phone", "13900000001")},
        "mother_phone": {"hint": "139****0002", "cipher": vault.seal_phone(SID_A, "mother_phone", "13900000002")},
    }
    vault.update(SID_A, lambda data: data.update(contacts=contacts))
    return store, vault


def test_default_export_filename_sanitizes_and_formats():
    form = CounselingForm(name="张/三*", consultation_date="2025 年 3 月 27 日")
    assert default_export_filename(form, today=TODAY) == "心理辅导记录-张三-2025-03-27.docx"

    fallback = CounselingForm(name="   ", consultation_date="未知日期")
    assert default_export_filename(fallback, today=TODAY) == "心理辅导记录-未命名-2025-03-27.docx"


def test_counseling_dialog_autofill_edit_save_continue_and_export(qapp, env, tmp_path, monkeypatch):
    _store, vault = env
    dlg = PsychCounselingDialog(None, vault, SID_A, today=TODAY)
    try:
        # 1. 自动填入验证
        assert dlg.doc_title_label.text() == FORM_TITLE
        assert dlg.name_input.text() == "同名同学"
        assert dlg.gender_input.text() == "女"
        assert dlg.class_input.text() == "软件2301"
        assert dlg.student_phone_input.text() == "13800000000"
        assert dlg.emergency_phone_input.text() == "13900000001"
        assert dlg.teacher_input.text() == USER
        assert dlg.date_input.text() == "2025 年 3 月 27 日"
        assert dlg.lock_banner.isHidden()

        # 2. 所有格子均可自由编辑
        for editor in dlg.fields.values():
            assert not editor.isReadOnly()
        dlg.age_input.setText("20")
        dlg.main_problem_input.setText("学业压力与作息调整")
        dlg.content_input.setPlainText("首次心理辅导沟通顺畅，约定下周三复访。")

        # 3. 底部按钮顺序严格为「保存」「导出 Word」「关闭」，且关闭 autoDefault
        footer_buttons = [dlg.save_btn, dlg.export_btn, dlg.close_btn]
        assert [b.text() for b in footer_buttons] == ["保存", "导出 Word", "关闭"]
        for btn in dlg.findChildren(QPushButton):
            assert not btn.autoDefault()
            assert not btn.isDefault()

        # 4. 首次保存 & 同记录续写
        first = dlg.save_record()
        assert first is not None
        dlg.content_input.setPlainText("首次心理辅导沟通顺畅，已补充家长反馈。")
        updated = dlg.save_record()
        assert updated is not None and updated.id == first.id
        records = load_counseling_records(vault, f"sid:{SID_A}")
        assert len(records) == 1
        assert "补充家长反馈" in records[0].form.content

        # 5. 新建第二份记录 & 历史下拉切换
        dlg._start_new_record()
        dlg.main_problem_input.setText("二次回访跟踪")
        dlg.content_input.setPlainText("情绪平稳，作息恢复规律。")
        second = dlg.save_record()
        assert second is not None and second.id != first.id
        assert len(load_counseling_records(vault, f"sid:{SID_A}")) == 2
        idx_first = dlg.record_combo.findData(first.id)
        assert idx_first > 0
        dlg.record_combo.setCurrentIndex(idx_first)
        assert dlg.main_problem_input.text() == "学业压力与作息调整"

        # 6. 导出 Word：验证默认文件名与实际 docx 内容
        captured = {}
        export_target = tmp_path / "out.docx"

        def fake_save_dialog(_parent, _title, suggested, _filt):
            captured["suggested"] = suggested
            return str(export_target), "Word 文档 (*.docx)"

        monkeypatch.setattr(QFileDialog, "getSaveFileName", fake_save_dialog)
        written = dlg.export_word()
        assert written == export_target and export_target.exists()
        assert captured["suggested"] == "心理辅导记录-同名同学-2025-03-27.docx"

        doc = Document(export_target)
        assert doc.paragraphs[0].text == FORM_TITLE
        table = doc.tables[0]
        assert "学业压力与作息调整" in table.cell(2, 0).text
        assert "补充家长反馈" in table.cell(4, 1).text
        assert "年龄：20" in table.cell(0, 3).text

        # 7. 文案红线与零 QGraphicsOpacityEffect 检查
        for lbl in dlg.findChildren(QLabel):
            text = lbl.text()
            assert "激活" not in text
            assert not _MD_FORBIDDEN.search(text)
        assert not dlg.findChildren(QGraphicsOpacityEffect)
    finally:
        dlg.close()
        dlg.deleteLater()


def test_counseling_dialog_locked_hint_and_relock_clears_sensitive(qapp, env):
    _store, vault = env
    vault.lock()
    dlg = PsychCounselingDialog(None, vault, SID_A, today=TODAY)
    try:
        assert not dlg.lock_banner.isHidden()
        assert dlg.lock_hint_label.text() == LOCKED_CONTACT_HINT
        assert dlg.student_phone_input.text() == ""
        assert dlg.emergency_phone_input.text() == ""
        assert dlg.name_input.text() == "同名同学"

        # 解锁后重新加载并验证中途锁库会立即清屏
        vault.unlock(PASSWORD)
        dlg.refresh_from_vault()
        assert dlg.student_phone_input.text() == "13800000000"
        dlg.main_problem_input.setText("临时敏感内容")
        vault.lock()
        dlg._check_vault_state()
        assert dlg.student_phone_input.text() == ""
        assert dlg.emergency_phone_input.text() == ""
        assert dlg.main_problem_input.text() == ""
        assert dlg.content_input.toPlainText() == ""
        assert not dlg.lock_banner.isHidden()
    finally:
        dlg.close()
        dlg.deleteLater()


def test_counseling_dialog_export_aborts_when_locked_during_file_dialog(qapp, env, tmp_path, monkeypatch):
    _store, vault = env
    dlg = PsychCounselingDialog(None, vault, SID_A, today=TODAY)
    try:
        dlg.main_problem_input.setText("敏感主诉问题")
        dlg.content_input.setPlainText("包含敏感辅导内容，不应在锁库后被导出。")
        assert dlg.student_phone_input.text() == "13800000000"
        assert dlg.emergency_phone_input.text() == "13900000001"

        # 场景 1：选文件窗口打开期间锁库且已触发清屏，确认路径后不得生成文件
        aborted_after_clear = tmp_path / "locked_after_clear.docx"

        def lock_and_clear_in_dialog(_parent, _title, _suggested, _filt):
            vault.lock()
            dlg._check_vault_state()
            return str(aborted_after_clear), "Word 文档 (*.docx)"

        monkeypatch.setattr(QFileDialog, "getSaveFileName", lock_and_clear_in_dialog)
        assert dlg.export_word() is None
        assert not aborted_after_clear.exists()
        assert "已锁定" in dlg.status_label.text() and "重新解锁" in dlg.status_label.text()
        assert dlg.student_phone_input.text() == ""
        assert dlg.content_input.toPlainText() == ""
        assert not dlg.lock_banner.isHidden()

        # 场景 2：选文件窗口打开期间锁库但定时清屏尚未触发，返回后同样立即清屏并取消导出
        vault.unlock(PASSWORD)
        dlg.refresh_from_vault()
        dlg.main_problem_input.setText("二次敏感主诉")
        dlg.content_input.setPlainText("定时器尚未触发时的敏感辅导记录。")
        aborted_before_timer = tmp_path / "locked_before_timer.docx"

        def lock_only_in_dialog(_parent, _title, _suggested, _filt):
            vault.lock()
            return str(aborted_before_timer), "Word 文档 (*.docx)"

        monkeypatch.setattr(QFileDialog, "getSaveFileName", lock_only_in_dialog)
        assert dlg.export_word() is None
        assert not aborted_before_timer.exists()
        assert "已锁定" in dlg.status_label.text() and "重新解锁" in dlg.status_label.text()
        assert dlg.student_phone_input.text() == ""
        assert dlg.emergency_phone_input.text() == ""
        assert dlg.content_input.toPlainText() == ""
        assert not dlg.lock_banner.isHidden()

        # 场景 3：重新解锁后恢复正常导出，真实读取 DOCX 校验内容完整
        vault.unlock(PASSWORD)
        dlg.refresh_from_vault()
        dlg.main_problem_input.setText("解锁后正常导出问题")
        dlg.content_input.setPlainText("解锁后确认导出的辅导记录。")
        ok_path = tmp_path / "unlocked_ok.docx"
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda _parent, _title, _suggested, _filt: (str(ok_path), "Word 文档 (*.docx)"),
        )
        written = dlg.export_word()
        assert written == ok_path and ok_path.exists()
        doc = Document(ok_path)
        table = doc.tables[0]
        assert "13800000000" in table.cell(1, 0).text
        assert "13900000001" in table.cell(1, 3).text
        assert "解锁后确认导出的辅导记录。" in table.cell(4, 1).text
    finally:
        dlg.close()
        dlg.deleteLater()


def test_counseling_dialog_unlock_merges_manual_edits_and_prefers_father_phone(qapp, env, monkeypatch):
    _store, vault = env
    # 给 SID_B 仅配置母亲电话，覆盖无父亲电话时的回退补填
    vault.update(
        SID_B,
        lambda data: data.update(
            contacts={
                "mother_phone": {"hint": "139****0009", "cipher": vault.seal_phone(SID_B, "mother_phone", "13900000009")},
            }
        ),
    )

    def fake_unlock(_parent, target_vault):
        target_vault.unlock(PASSWORD)
        return True

    monkeypatch.setattr(psych_counseling_dialog, "unlock", fake_unlock)

    # 1. SID_A 同时存在父亲/母亲电话：锁定态手工编辑年龄、辅导老师、咨询时间等，解锁后保留编辑并优先填入父亲电话
    vault.lock()
    dlg_a = PsychCounselingDialog(None, vault, SID_A, today=TODAY)
    try:
        assert not dlg_a.lock_banner.isHidden()
        assert dlg_a.student_phone_input.text() == ""
        assert dlg_a.emergency_phone_input.text() == ""

        dlg_a.age_input.setText("21")
        dlg_a.teacher_input.setText("王辅导员")
        dlg_a.date_input.setText("2025 年 3 月 20 日")
        dlg_a.main_problem_input.setText("学业适应与作息波动")
        dlg_a.content_input.setPlainText("锁定态先记录的访谈要点。")

        dlg_a.unlock_btn.click()

        assert dlg_a.lock_banner.isHidden()
        assert dlg_a.age_input.text() == "21"
        assert dlg_a.teacher_input.text() == "王辅导员"
        assert dlg_a.date_input.text() == "2025 年 3 月 20 日"
        assert dlg_a.main_problem_input.text() == "学业适应与作息波动"
        assert dlg_a.content_input.toPlainText() == "锁定态先记录的访谈要点。"
        assert dlg_a.student_phone_input.text() == "13800000000"
        assert dlg_a.emergency_phone_input.text() == "13900000001"
        assert dlg_a.record_combo.isEnabled()
    finally:
        dlg_a.close()
        dlg_a.deleteLater()

    # 2. SID_B 无父亲电话：锁定态手工填写学生电话与年龄，紧急联系人留空；解锁后保留手工电话并自动补填母亲电话
    vault.lock()
    dlg_b = PsychCounselingDialog(None, vault, SID_B, today=TODAY)
    try:
        dlg_b.age_input.setText("19")
        dlg_b.student_phone_input.setText("13711112222")
        dlg_b.teacher_input.setText("赵老师")

        dlg_b.unlock_btn.click()

        assert dlg_b.age_input.text() == "19"
        assert dlg_b.teacher_input.text() == "赵老师"
        assert dlg_b.student_phone_input.text() == "13711112222"
        assert dlg_b.emergency_phone_input.text() == "13900000009"
    finally:
        dlg_b.close()
        dlg_b.deleteLater()


def test_student_details_psych_state_save_refresh_and_button(qapp, env, monkeypatch):
    store, vault = env
    details = StudentDetails(store)
    try:
        assert details.open_student(vault, SID_A)
        assert details.counseling_btn.text() == "心理辅导"
        assert [details.psych_status.itemText(i) for i in range(details.psych_status.count())] == [
            s.value for s in PsychStatus
        ]

        emitted: list[str] = []
        details.psych_state_changed.connect(emitted.append)

        # 修改心理状态并保存，立即刷新
        idx = details.psych_status.findData(PsychStatus.PRIORITY.value)
        assert idx > 0
        details.psych_status.setCurrentIndex(idx)
        details.psych_note.setText("近期睡眠偏少，建议每周谈心")
        details.psych_save_btn.click()

        assert emitted == [SID_A]
        assert details.psych_dot.tone == "amber"
        assert "已更新" in details.psych_meta.text()
        saved = load_psych_state(vault, f"sid:{SID_A}")
        assert saved.status == PsychStatus.PRIORITY
        assert saved.note == "近期睡眠偏少，建议每周谈心"

        # 点击「心理辅导」打开对话框并立即关闭
        opened: list[str] = []

        def fake_exec(self_dlg):
            opened.append(self_dlg.windowTitle())
            return 0

        monkeypatch.setattr(PsychCounselingDialog, "exec", fake_exec)
        details.counseling_btn.click()
        assert opened == [FORM_TITLE]

        # 锁库后清空并隐藏心理状态
        vault.lock()
        details.check_lock()
        assert details.psych_status.currentData() == PsychStatus.UNMARKED.value
        assert details.psych_note.text() == ""
        assert details.psych_dot.tone == "muted"
        assert details.contents.isHidden()
    finally:
        details.forget()
        details.deleteLater()


def test_archive_page_roster_psych_badge_tooltip_and_same_name_isolation(qapp, env):
    store, vault = env
    save_psych_state(vault, f"sid:{SID_A}", PsychStatus.PRIORITY, "重点关注备注")

    page = ArchivePage(store)
    try:
        page.vault = vault
        page._username = USER
        archive = Archive()
        archive.students[f"sid:{SID_A}"] = build_empty_student_archive(f"sid:{SID_A}", "同名同学", SID_A)
        archive.students[f"sid:{SID_B}"] = build_empty_student_archive(f"sid:{SID_B}", "同名同学", SID_B)
        page._class_by_sid = {SID_A: "软件2301", SID_B: "软件2301"}
        page.set_archive(archive)

        items_by_sid = {}
        for i in range(page._list.count()):
            item = page._list.item(i)
            if not item.data(_ROLE_CLASS_GROUP):
                items_by_sid[item.data(_ROLE_ID)] = item

        item_a = items_by_sid[SID_A]
        item_b = items_by_sid[SID_B]

        # 1. 已标记学生：色点 + 状态文字 + 悬停备注与更新时间
        assert item_a.data(_ROLE_PSYCH_STATUS) == "重点关注"
        assert item_a.data(_ROLE_PSYCH_TONE) == "amber"
        assert item_a.data(_ROLE_PSYCH_NOTE) == "重点关注备注"
        assert item_a.data(_ROLE_PSYCH_UPDATED)
        assert item_a.sizeHint().height() == _PSYCH_ITEM_HEIGHT
        tip_a = item_a.toolTip()
        assert "重点关注" in tip_a and "重点关注备注" in tip_a and "更新时间：" in tip_a

        # 2. 同名另一学生（未标记）：不显示色点，不串号
        assert item_b.data(_ROLE_PSYCH_STATUS) == ""
        assert item_b.data(_ROLE_PSYCH_TONE) == ""
        assert item_b.sizeHint().height() == ITEM_HEIGHT
        assert "心理状态：" not in item_b.toolTip()

        # 3. 验证 delegate 实际绘制无异常
        delegate = page._list.itemDelegate()
        for item in (item_a, item_b):
            idx = page._list.indexFromItem(item)
            opt = QStyleOptionViewItem()
            opt.rect = QRect(0, 0, 224, item.sizeHint().height())
            pix = QPixmap(224, item.sizeHint().height())
            pix.fill()
            painter = QPainter(pix)
            delegate.paint(painter, opt, idx)
            painter.end()

        # 4. 锁库后刷新立即隐藏名单上的敏感心理状态与备注
        vault.lock()
        page.refresh_psych_states()
        assert item_a.data(_ROLE_PSYCH_STATUS) == ""
        assert item_a.data(_ROLE_PSYCH_TONE) == ""
        assert item_a.sizeHint().height() == ITEM_HEIGHT
        assert "重点关注备注" not in item_a.toolTip()
    finally:
        page.deleteLater()
