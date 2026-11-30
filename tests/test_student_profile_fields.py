"""D 单回归：学生资料页基本资料编辑（姓名 / 性别 / 出生日期 / 手动年龄）。

覆盖：
1. 姓名必填；性别可留空且保留特殊值；出生日期格式与未来日期校验；
   手动年龄 0 是合法值，只有「未填」才清空（#386 返工）。
2. 保存走 StudentStore.update()，资料页抬头立即刷新。
3. 改名后成长档案列表 / 详情读主档最新姓名，主窗刷新链收到 profile_changed。
4. 保存后心理辅导对话框按新姓名 / 性别 / 出生日期回填年龄。
5. 界面文案无 Markdown 记号、无版本号字面量。
"""

from __future__ import annotations

import os
from datetime import date

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QLabel, QPushButton

from core.crypto_store import CryptoStore
from core.database import StudentStore
from core.sensitive_vault import SensitiveVault
from ui.pages.student_details import StudentDetails, StudentProfileEditor
from ui.psych_counseling_dialog import PsychCounselingDialog

USER = "辅导员乙"
PASSWORD = "Synthetic-profile-202!"
SID = "2024009"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def env(tmp_path):
    store = CryptoStore(tmp_path / "vault_profile", iterations=2000)
    store.register(USER, PASSWORD)
    roster = StudentStore(store=store, username=USER)
    roster.add(SID, "李明", "软件2401", gender="男")
    vault = SensitiveVault(store, USER)
    vault.unlock(PASSWORD)
    vault.update(SID, lambda data: data.setdefault("photo", ""))
    return store, vault, roster


def _warnings(monkeypatch) -> list[str]:
    seen: list[str] = []

    def _warn(_parent, title, text, *_args, **_kwargs):
        seen.append(f"{title}:{text}")
        return 0

    monkeypatch.setattr("ui.pages.student_details.QMessageBox.warning", _warn)
    return seen


def test_profile_editor_validates_name_and_birth_date(qapp, monkeypatch):
    warnings = _warnings(monkeypatch)
    editor = StudentProfileEditor(None, {"name": "李明", "gender": ""})
    try:
        # 姓名必填
        editor.name_edit.setText("   ")
        editor.accept()
        assert editor.result() != QDialog.DialogCode.Accepted
        assert any("姓名" in item for item in warnings)

        editor.name_edit.setText("李明")
        editor.birth_edit.setText("1990/01/01")
        editor.accept()
        assert editor.result() != QDialog.DialogCode.Accepted
        assert any("YYYY-MM-DD" in item for item in warnings)

        # 出生日期不能晚于今天
        editor.birth_edit.setText("2999-01-01")
        editor.accept()
        assert editor.result() != QDialog.DialogCode.Accepted
        assert any("晚于今天" in item for item in warnings)

        # 合法输入；性别留空也允许保存（老档空性别不能挡住改姓名）
        editor.birth_edit.setText("1990-05-06")
        editor.age_spin.setValue(20)
        editor.accept()
        assert editor.result() == QDialog.DialogCode.Accepted
        assert editor.values == {
            "name": "李明",
            "gender": "",
            "birth_date": "1990-05-06",
            "age": "20",
            "note": "",
        }
    finally:
        editor.deleteLater()


def test_profile_editor_keeps_special_gender_value(qapp):
    editor = StudentProfileEditor(None, {"name": "赵一", "gender": "未知"})
    try:
        assert editor.gender_combo.currentData() == "未知"
        assert editor.gender_combo.currentText() == "未知"
        editor.name_edit.setText("赵一一")
        editor.accept()
        assert editor.values["gender"] == "未知"
    finally:
        editor.deleteLater()


def test_profile_editor_age_zero_is_saved_and_only_sentinel_clears(qapp):
    zero = StudentProfileEditor(None, {"name": "王芳", "gender": "女", "age": "0"})
    try:
        # 0 是合法的已填年龄，不能在保存时被当成「未填」清掉
        assert zero.age_spin.value() == 0
        zero.accept()
        assert zero.values["age"] == "0"
    finally:
        zero.deleteLater()

    cleared = StudentProfileEditor(None, {"name": "王芳", "gender": "女", "age": "21"})
    try:
        cleared.age_spin.setValue(-1)  # 唯一表示「未填」的哨兵
        cleared.accept()
        assert cleared.values["age"] == ""
    finally:
        cleared.deleteLater()


def test_profile_save_refreshes_details_and_counseling_autofill(qapp, env):
    store, vault, roster = env
    details = StudentDetails(store)
    try:
        assert details.open_student(vault, SID) is True
        assert details.heading.text() == "李明"
        assert "男" in details.fact.text()
        assert details.profile_btn.text() == "编辑基本资料"

        assert details.apply_profile(
            {
                "name": "李明明",
                "gender": "女",
                "birth_date": "2005-09-01",
                "age": "",
                "note": "学习委员",
            }
        )
        saved = roster.get(SID)
        assert saved["name"] == "李明明"
        assert saved["gender"] == "女"
        assert saved["birth_date"] == "2005-09-01"
        assert saved["note"] == "学习委员"

        # 资料页抬头立即刷新
        assert details.heading.text() == "李明明"
        assert "女" in details.fact.text()
        assert "出生 2005-09-01" in details.fact.text()

        # 心理辅导按主档新资料回填，年龄由出生日期算出
        dlg = PsychCounselingDialog(
            None, vault, SID, student=details._student_row, today=date(2025, 3, 27)
        )  # noqa: SLF001 - 验证回填数据源
        try:
            assert dlg.name_input.text() == "李明明"
            assert dlg.gender_input.text() == "女"
            assert dlg.age_input.text() == "19"
        finally:
            dlg.close()
            dlg.deleteLater()
    finally:
        details.forget()
        details.deleteLater()


def test_archive_page_shows_renamed_roster_name(qapp, tmp_path):
    """主档改名后，成长档案列表与详情抬头都要用最新姓名（#386 返工项）。"""
    from core.archival import Archive, StudentArchive, archive_key
    from core.user_store import save_user_json
    from ui.pages.analysis_page import ARCHIVE_FILE
    from ui.pages.archive_page import ArchivePage

    store = CryptoStore(tmp_path / "vault_rename", iterations=2000)
    store.register(USER, PASSWORD)
    roster = StudentStore(store=store, username=USER)
    roster.add(SID, "李明", "软件2401", gender="男")
    key = archive_key(SID, "李明")
    archive = Archive(students={
        key: StudentArchive(key=key, student="李明", roster_id=SID)
    })
    save_user_json(store, USER, ARCHIVE_FILE, archive.to_dict())

    page = ArchivePage(store)
    try:
        page.set_user(USER)
        texts = [page._list.item(i).text() for i in range(page._list.count())]
        assert any("李明（2024009）" in text for text in texts)

        roster.update(SID, name="李明明")
        page.reload()
        texts = [page._list.item(i).text() for i in range(page._list.count())]
        assert any("李明明（2024009）" in text for text in texts)
        assert not any("李明（2024009）" in text for text in texts)

        student = next(iter(page._archive.students.values()))
        page.show_student(student)
        assert "李明明" in page._who.text()
    finally:
        page.deleteLater()


def test_profile_changed_reaches_main_window_refresh_chain(qapp, tmp_path, monkeypatch):
    """``StudentDetails.profile_changed`` 必须有接收方，否则返回档案页仍是旧名。"""
    from ui.main_window import MainWindow

    store = CryptoStore(tmp_path / "vault_wire", iterations=2000)
    store.register(USER, PASSWORD)
    window = MainWindow(store=store)
    try:
        window.set_user(USER)
        calls: list[str] = []
        monkeypatch.setattr(window.archive_page, "reload", lambda: calls.append("archive"))
        monkeypatch.setattr(window.mentor_page, "reload", lambda: calls.append("mentor"))
        monkeypatch.setattr(window.workbench_page, "refresh", lambda: calls.append("workbench"))
        monkeypatch.setattr(
            window.archive_page,
            "_select_student_by_id",
            lambda sid: calls.append(f"select:{sid}") or True,
        )

        window.student_details.profile_changed.emit(SID)

        assert "archive" in calls
        assert "mentor" in calls
        assert "workbench" in calls
        assert f"select:{SID}" in calls
    finally:
        window.student_details.forget()
        window.deleteLater()


def test_profile_editor_gender_options_and_no_redline_text(qapp):
    editor = StudentProfileEditor(None, {"name": "赵一", "gender": "女"})
    try:
        combo = editor.findChild(QComboBox)
        assert combo is not None
        assert [combo.itemText(i) for i in range(combo.count())] == ["未填写", "男", "女"]
        assert combo.currentData() == "女"

        texts: list[str] = []
        for widget in [editor, *editor.findChildren(QLabel), *editor.findChildren(QPushButton)]:
            if isinstance(widget, (QLabel, QPushButton)) and widget.text():
                texts.append(widget.text())
            tip = widget.toolTip()
            if tip:
                texts.append(tip)
        for text in texts:
            assert "**" not in text and "__" not in text and "`" not in text
            assert "激活" not in text
    finally:
        editor.deleteLater()
