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
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QDate, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QLabel, QPushButton, QToolButton,
)

from core.crypto_store import CryptoStore
from core.database import StudentStore
from core.sensitive_vault import SensitiveVault
from ui.pages.student_details import StudentDetails, StudentProfileEditor
from ui.psych_counseling_dialog import PsychCounselingDialog
from ui.widgets.date_input import CALENDAR_ARROW_WIDTH, ThemedDateEdit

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
        # 出生日期不能晚于今天：控件上限已被放宽时，校验层仍是防线
        future = QDate.currentDate().addDays(1)
        editor.birth_edit.setMaximumDate(future)
        editor.birth_edit.setDate(future)
        editor.accept()
        assert editor.result() != QDialog.DialogCode.Accepted
        assert any("晚于今天" in item for item in warnings)
        editor.birth_edit.setMaximumDate(QDate.currentDate())

        # 合法输入；性别留空也允许保存（老档空性别不能挡住改姓名）
        editor.birth_edit.setDate(QDate(1990, 5, 6))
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


def test_birth_date_is_calendar_popup_with_empty_sentinel(qapp):
    editor = StudentProfileEditor(None, {"name": "李明", "gender": "男"})
    try:
        assert editor.birth_edit.calendarPopup() is True
        assert editor.birth_edit.displayFormat() == "yyyy-MM-dd"
        assert editor.birth_edit.minimumDate() == QDate(1900, 1, 1)
        assert editor.birth_edit.maximumDate() == QDate.currentDate()
        assert editor.birth_edit.specialValueText() == "未填写"
        # 空出生日期 → 哨兵日期；保存时映射回空串
        assert editor.birth_edit.date() == QDate(1900, 1, 1)
        editor.accept()
        assert editor.values["birth_date"] == ""
    finally:
        editor.deleteLater()


def test_calendar_popup_uses_theme_nav_arrows_and_today_tint(qapp):
    editor = StudentProfileEditor(None, {"name": "李明", "gender": "男"})
    try:
        calendar = editor.birth_edit.calendarWidget()
        assert calendar is not None
        prev = calendar.findChild(QToolButton, "qt_calendar_prevmonth")
        next_ = calendar.findChild(QToolButton, "qt_calendar_nextmonth")
        assert prev is not None and next_ is not None
        assert prev.text() == "‹" and next_.text() == "›"
        assert prev.icon().isNull() and next_.icon().isNull()
        today_format = calendar.dateTextFormat(QDate.currentDate())
        assert today_format.background().color().name() == "#eff6ff"
        assert calendar.headerTextFormat().foreground().color().name() == "#64748b"
        saturday = calendar.weekdayTextFormat(Qt.DayOfWeek.Saturday)
        assert saturday.foreground().color().name() == "#2563eb"
    finally:
        editor.deleteLater()


def test_birth_dropdown_arrow_is_themed_not_native(qapp):
    """生日下拉按钮不得再画 Windows 立体边，且箭头点一下能弹出日历。

    150% DPI 真机审计的缺陷：QSS 已经统一了 QDateEdit 的外框，但 Qt 原生的
    日历下拉按钮仍在右侧 / 下方多画一圈深灰直角（实测 #555555），看起来像
    贴了一个系统方框。修复后下拉区由 QSS 清空、箭头由 ThemedDateEdit 自绘。
    """
    qss_path = Path(__file__).resolve().parents[1] / "ui" / "styles.qss"
    prev_qss = qapp.styleSheet()
    qapp.setStyleSheet(qss_path.read_text(encoding="utf-8"))
    editor = StudentProfileEditor(None, {"name": "李明", "gender": "男"})
    calendar = None
    try:
        edit = editor.birth_edit
        assert isinstance(edit, ThemedDateEdit)
        edit.resize(180, 32)
        editor.show()
        qapp.processEvents()

        image = edit.grab().toImage()
        width, height = image.width(), image.height()
        bevel: list[tuple[int, int]] = []
        arrow_dark = 0
        for y in range(height):
            for x in range(max(0, width - CALENDAR_ARROW_WIDTH - 2), width):
                color = image.pixelColor(x, y)
                if (color.red(), color.green(), color.blue()) == (85, 85, 85):
                    bevel.append((x, y))
                if color.red() < 140 and color.green() < 140 and color.blue() < 140:
                    arrow_dark += 1
        assert not bevel, f"下拉按钮仍绘出系统立体边：{bevel[:6]}"
        assert arrow_dark >= 8, "下拉区没有自绘箭头（只剩一块空白）"

        # 箭头区域仍然可点：不是把系统按钮藏掉就完事
        QTest.mouseClick(
            edit,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(width - CALENDAR_ARROW_WIDTH // 2, height // 2),
        )
        qapp.processEvents()
        calendar = edit.calendarWidget()
        assert calendar is not None and calendar.isVisible(), "点下拉区没有弹出日历"
    finally:
        if calendar is not None:
            calendar.hide()
        editor.close()
        editor.deleteLater()
        qapp.setStyleSheet(prev_qss)
        qapp.processEvents()


def test_birth_date_clear_button_resets_to_sentinel(qapp):
    editor = StudentProfileEditor(None, {"name": "李明", "gender": "男", "birth_date": "2005-09-01"})
    try:
        assert editor.birth_edit.date() == QDate(2005, 9, 1)
        clear_buttons = [btn for btn in editor.findChildren(QPushButton) if btn.text() == "清除"]
        assert len(clear_buttons) == 1
        clear_buttons[0].click()
        assert editor.birth_edit.date() == QDate(1900, 1, 1)
        editor.accept()
        assert editor.values["birth_date"] == ""
    finally:
        editor.deleteLater()


def test_birth_date_existing_value_round_trips(qapp):
    editor = StudentProfileEditor(None, {"name": "李明", "gender": "男", "birth_date": "2005-09-01"})
    try:
        editor.accept()
        assert editor.values["birth_date"] == "2005-09-01"
    finally:
        editor.deleteLater()


def test_styles_cover_date_editors_and_calendar_popup():
    qss = (Path(__file__).resolve().parents[1] / "ui" / "styles.qss").read_text(encoding="utf-8")
    for selector in (
        "QDateEdit",
        "QDateTimeEdit",
        "QCalendarWidget",
        "QCalendarWidget QToolButton",
        "QCalendarWidget QAbstractItemView:enabled",
        "QComboBox QAbstractItemView::item",
        "QDateEdit:focus",
        "QDateEdit::drop-down",
        "QDateTimeEdit::drop-down",
    ):
        assert selector in qss, f"styles.qss 缺少 {selector} 主题规则"
    # 下拉区宽度必须与自绘箭头用同一个常量，否则箭头会偏心
    start = qss.index("QDateEdit::drop-down")
    dropdown_rule = qss[start:qss.index("}", start)]
    assert f"width: {CALENDAR_ARROW_WIDTH}px;" in dropdown_rule
    # 全局表格的 6px 单元格内边距会撑高日历内部行高，把星期表头挤没
    start = qss.index("QCalendarWidget QTableView::item")
    item_rule = qss[start:qss.index("}", start)]
    assert "padding: 0;" in item_rule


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
