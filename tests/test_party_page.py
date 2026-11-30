"""任务 F · 党员发展页真实名单、阶段维护与学生列表标识回归测试。

覆盖：
* 五阶段统计卡顺序 = ``core.party.PARTY_STAGES``，人数来自学生主档；
* 点击统计卡筛选名单，再点恢复全部；
* 选中学生设置 / 清除阶段写回主档，并发出 ``roster_changed``；
* 成长档案名单的党员阶段标识（红底金字）与共享呼吸时钟接线；
* 界面不含 Markdown 记号 / emoji / 「激活」，不挂 QGraphicsOpacityEffect；
* 阶段名单只经 ``core.party`` 读写；学生主档仅经 ``StudentStore`` 取候选，
  未标记学生可由下拉纳入阶段，且改阶段不清空已有阶段备注。

★ 全部 offscreen 运行，临时加密库只落在 ``tmp_path``；所有模态框被桩掉。
"""

from __future__ import annotations

import ast
import inspect
import os
import re
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QGraphicsOpacityEffect,
    QLabel,
    QMessageBox,
    QPushButton,
    QStyledItemDelegate,
    QTableWidget,
    QWidget,
)

from core.crypto_store import CryptoStore
from core.database import StudentStore
from core.party import PARTY_STAGES, set_party_stage
from ui.frameless import toggle_maximize
from ui.main_window import (
    ACCOUNT_PAGE_INDEX,
    ARCHIVE_PAGE_INDEX,
    DEFAULT_PAGE,
    GRADES_PAGE_INDEX,
    MENTOR_PAGE_INDEX,
    MODELS_PAGE_INDEX,
    NAV_ITEMS,
    PARTY_PAGE_INDEX,
    PROFILE_PAGE_INDEX,
    SETTINGS_PAGE_INDEX,
    WORKBENCH_PAGE_INDEX,
    MainWindow,
)
from ui.materials import RevealHighlightFilter
from ui.pages import PartyPage
from ui.pages import party_page as party_module
from ui.pages.party_page import PARTY_EMPTY_HINT
from ui.tokens import COLOR_PARTY_BADGE_BG, COLOR_PARTY_BADGE_TEXT

USER = "合成党员账号"
PASSWORD = "Synthetic-party-ui-202!"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def store(tmp_path):
    vault = CryptoStore(tmp_path / "vault", iterations=2000)
    vault.register(USER, PASSWORD)
    return vault


@pytest.fixture(autouse=True)
def message_spy(monkeypatch):
    calls: list[tuple[str, str]] = []

    def question(_parent, title, text, *args, **kwargs):
        calls.append((str(title), str(text)))
        return QMessageBox.StandardButton.Yes

    def warning(_parent, title, text, *args, **kwargs):
        calls.append((str(title), str(text)))

    monkeypatch.setattr(QMessageBox, "question", question)
    monkeypatch.setattr(QMessageBox, "warning", warning)
    return calls


def _has_emoji(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if code >= 0x1F000 or code == 0xFE0F:
            return True
    return False


def _seed_roster(store: CryptoStore) -> StudentStore:
    roster = StudentStore(store=store, username=USER)
    roster.add("30001", "团员甲", "软件2301")
    roster.add("30002", "积极乙", "软件2301")
    roster.add("30003", "党员丙", "软件2302")
    roster.add("30004", "未标记丁", "软件2302")
    set_party_stage(store, USER, "30001", "团员")
    set_party_stage(store, USER, "30002", "入党积极分子")
    set_party_stage(store, USER, "30003", "中共党员")
    return roster


def _count_near_colors(
    image, rect, colors: dict[str, str], *, tolerance: int = 18
) -> tuple[dict[str, int], int]:
    """统计 ``rect``（逻辑坐标）内每类颜色（±tolerance）的像素数。

    ★ 必须按 devicePixelRatio 换算：``grab()`` 出来的 QImage 是物理像素。
    """
    dpr = image.devicePixelRatio() or 1.0
    left = max(0, int(rect.left() * dpr))
    top = max(0, int(rect.top() * dpr))
    right = min(image.width(), int((rect.left() + rect.width()) * dpr))
    bottom = min(image.height(), int((rect.top() + rect.height()) * dpr))
    targets = {
        name: (
            int(hex_color[1:3], 16),
            int(hex_color[3:5], 16),
            int(hex_color[5:7], 16),
        )
        for name, hex_color in colors.items()
    }
    counts = {name: 0 for name in targets}
    for y in range(top, bottom):
        for x in range(left, right):
            pixel = image.pixelColor(x, y)
            for name, (red, green, blue) in targets.items():
                if (
                    abs(pixel.red() - red) <= tolerance
                    and abs(pixel.green() - green) <= tolerance
                    and abs(pixel.blue() - blue) <= tolerance
                ):
                    counts[name] += 1
                    break
    total = max(0, right - left) * max(0, bottom - top)
    return counts, total


def _count_color_in_image(image, hex_color: str, *, tolerance: int = 18) -> int:
    red = int(hex_color[1:3], 16)
    green = int(hex_color[3:5], 16)
    blue = int(hex_color[5:7], 16)
    hits = 0
    for y in range(0, image.height(), 2):
        for x in range(0, image.width(), 2):
            pixel = image.pixelColor(x, y)
            if (
                abs(pixel.red() - red) <= tolerance
                and abs(pixel.green() - green) <= tolerance
                and abs(pixel.blue() - blue) <= tolerance
            ):
                hits += 1
    return hits


def _prepare_styled_party_page(qapp, store) -> tuple[PartyPage, QTableWidget]:
    """真实套用 ui/styles.qss 的党员发展页 —— D1 只在 QSS 生效时复现。"""
    qss_path = Path("ui/styles.qss")
    qapp.setStyleSheet(qss_path.read_text(encoding="utf-8"))
    page = PartyPage(store)
    page.resize(1180, 1200)
    page.show()
    page.set_user(USER)
    qapp.processEvents()
    table = page.findChild(QTableWidget, "PartyRosterTable")
    assert table is not None
    table.scrollToItem(table.item(0, 3))
    qapp.processEvents()
    return page, table


def test_nav_items_party_position_symbol_and_derived_indices():
    keys = [key for key, _label in NAV_ITEMS]
    assert keys.index("party") == keys.index("archive") + 1
    party_label = dict(NAV_ITEMS)["party"]
    assert party_label == "☆  党员发展"
    assert not _has_emoji(party_label)

    assert WORKBENCH_PAGE_INDEX == keys.index("workbench")
    assert DEFAULT_PAGE == WORKBENCH_PAGE_INDEX
    assert GRADES_PAGE_INDEX == keys.index("analysis")
    assert ARCHIVE_PAGE_INDEX == keys.index("archive")
    assert PROFILE_PAGE_INDEX == ARCHIVE_PAGE_INDEX
    assert PARTY_PAGE_INDEX == keys.index("party")
    assert MENTOR_PAGE_INDEX == keys.index("mentor")
    assert MODELS_PAGE_INDEX == keys.index("models")
    assert SETTINGS_PAGE_INDEX == keys.index("settings")
    assert ACCOUNT_PAGE_INDEX == keys.index("account")


def test_party_page_uses_core_roster_and_filters(qapp, store):
    _seed_roster(store)
    page = PartyPage(store)
    page.resize(1040, 760)
    page.show()
    page.set_user(USER)
    qapp.processEvents()
    try:
        # 1. 五阶段顺序与 core.party 完全一致
        assert tuple(card.stage_title for card in page.stage_cards) == PARTY_STAGES
        assert len(page.stage_cards) == 5
        assert [card.count for card in page.stage_cards] == [1, 1, 0, 0, 1]

        # 2. 名单只显示已标记学生（3 人）
        table = page.findChild(QTableWidget, "PartyRosterTable")
        assert table is not None
        assert table.columnCount() == 5
        assert [table.horizontalHeaderItem(i).text() for i in range(5)] == [
            "学号", "姓名", "班级", "阶段", "更新时间",
        ]
        assert table.rowCount() == 3
        assert page.findChild(QLabel, "PartyEmptyHint").isHidden()

        # 3. 阶段列红底金字（颜色全部来自 ui.tokens）
        stage_cell = table.item(0, 3)
        assert stage_cell.background().color() == QColor(COLOR_PARTY_BADGE_BG)
        assert stage_cell.foreground().color() == QColor(COLOR_PARTY_BADGE_TEXT)
        assert stage_cell.font().bold()

        # 4. 点击「团员」卡筛选，再点一次恢复全部
        center = page.stage_cards[0].rect().center()
        QTest.mouseClick(page.stage_cards[0], Qt.MouseButton.LeftButton, pos=center)
        qapp.processEvents()
        assert page.active_stage == "团员"
        assert page.stage_cards[0].active
        assert table.rowCount() == 1
        QTest.mouseClick(page.stage_cards[0], Qt.MouseButton.LeftButton, pos=center)
        qapp.processEvents()
        assert page.active_stage == ""
        assert table.rowCount() == 3

        # 5. 选中学生 → 保存阶段写回主档，并发出 roster_changed
        spy = QSignalSpy(page.roster_changed)
        page._select_sid("30001")  # noqa: SLF001 - 验证选中流程
        assert page._save_button.isEnabled()  # noqa: SLF001
        combo = page.findChild(QComboBox, "PartyStageSelect")
        assert combo is not None
        combo.setCurrentText("发展对象")
        page._save_button.click()  # noqa: SLF001
        qapp.processEvents()
        assert spy.count() == 1
        assert StudentStore(store=store, username=USER).get("30001")["party_stage"] == "发展对象"
        assert [card.count for card in page.stage_cards] == [0, 1, 1, 0, 1]

        # 6. 清除标记：确认后主档空串，名单移除
        page._select_sid("30003")  # noqa: SLF001
        page._clear_button.click()  # noqa: SLF001
        qapp.processEvents()
        assert spy.count() == 2
        assert StudentStore(store=store, username=USER).get("30003")["party_stage"] == ""
        assert table.rowCount() == 2

        # 7. 红线文案 / 无 emoji / 无 Markdown
        texts: list[str] = []
        for widget in [page, *page.findChildren(QWidget)]:
            if isinstance(widget, (QLabel, QPushButton)):
                if widget.text():
                    texts.append(widget.text())
            tip = widget.toolTip()
            if tip:
                texts.append(tip)
        joined = "\n".join(texts)
        assert "激活" not in joined
        assert "**" not in joined and "__" not in joined and "`" not in joined
        assert not _has_emoji(joined)

        # 8. 零 QGraphicsOpacityEffect
        assert all(
            not isinstance(w.graphicsEffect(), QGraphicsOpacityEffect)
            for w in [page, *page.findChildren(QWidget)]
        )
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_empty_state_and_unauthenticated(qapp, store):
    page = PartyPage(store)
    page.resize(900, 700)
    page.show()
    qapp.processEvents()
    try:
        empty = page.findChild(QLabel, "PartyEmptyHint")
        assert empty is not None
        assert PARTY_EMPTY_HINT in empty.text()
        assert not empty.isHidden()
        assert all(card.count == 0 for card in page.stage_cards)

        page.set_user("")
        assert page.members == ()
        assert page.findChild(QTableWidget, "PartyRosterTable").rowCount() == 0
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_admits_unmarked_student_from_master(qapp, store):
    """未标记学生不在名单表里，必须能通过「学生主档」下拉纳入阶段。"""
    _seed_roster(store)
    page = PartyPage(store)
    page.resize(1040, 760)
    page.show()
    page.set_user(USER)
    qapp.processEvents()
    try:
        picker = page.findChild(QComboBox, "PartyStudentPicker")
        assert picker is not None
        index = picker.findData("30004")
        assert index >= 0, "学生主档候选里应包含未标记学生"
        picker.setCurrentIndex(index)
        qapp.processEvents()
        assert page._save_button.isEnabled()  # noqa: SLF001
        assert not page._clear_button.isEnabled()  # noqa: SLF001 - 未标记无从清除

        spy = QSignalSpy(page.roster_changed)
        page._stage_select.setCurrentText("预备党员")  # noqa: SLF001
        page._save_button.click()  # noqa: SLF001
        qapp.processEvents()
        assert spy.count() == 1
        assert (
            StudentStore(store=store, username=USER).get("30004")["party_stage"]
            == "预备党员"
        )
        assert page.findChild(QTableWidget, "PartyRosterTable").rowCount() == 4
        assert [card.count for card in page.stage_cards] == [1, 1, 0, 1, 1]
        assert page._clear_button.isEnabled()  # noqa: SLF001 - 已标记可清除
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_save_keeps_existing_party_note(qapp, store):
    """改阶段不能把已有的阶段备注静默清空。"""
    _seed_roster(store)
    StudentStore(store=store, username=USER).update("30001", party_note="联系人王老师")
    page = PartyPage(store)
    page.resize(1040, 760)
    page.show()
    page.set_user(USER)
    qapp.processEvents()
    try:
        page._select_sid("30001")  # noqa: SLF001
        page._stage_select.setCurrentText("发展对象")  # noqa: SLF001
        page._save_button.click()  # noqa: SLF001
        qapp.processEvents()
        record = StudentStore(store=store, username=USER).get("30001")
        assert record["party_stage"] == "发展对象"
        assert record["party_note"] == "联系人王老师"
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_archive_roster_marks_party_stage_with_breathing_badge(qapp, store, tmp_path):
    """成长档案名单：名单内学生显示党员阶段徽章并订阅共享呼吸时钟。"""
    from core.archival import Archive, StudentArchive, archive_key
    from core.user_store import save_user_json
    from ui.pages.analysis_page import ARCHIVE_FILE
    from ui.pages.archive_page import _ROLE_PARTY_STAGE, ArchivePage
    from ui.pages.profile_shared import _ROLE_ID

    _seed_roster(store)
    key = archive_key("30003", "党员丙")
    archive = Archive(students={
        key: StudentArchive(key=key, student="党员丙", roster_id="30003"),
    })
    save_user_json(store, USER, ARCHIVE_FILE, archive.to_dict())

    page = ArchivePage(store)
    page.resize(900, 700)
    page.show()
    page.set_user(USER)
    qapp.processEvents()
    try:
        # ★ 档案页本来就会把学生主档并入名单（AGENTS §37），因此按学号取行，
        #   不能用「第一个有阶段的行」——那会先命中 30001（团员）。
        item = next(
            page._list.item(i)  # noqa: SLF001
            for i in range(page._list.count())  # noqa: SLF001
            if page._list.item(i).data(_ROLE_ID) == "30003"  # noqa: SLF001
        )
        assert item.text() == "党员丙（30003）"
        assert item.data(_ROLE_PARTY_STAGE) == "中共党员"
        assert page._party_ticker.bound  # noqa: SLF001 - 共享低频时钟已订阅

        # 主档并入后名单共 4 名学生，其中已标记阶段的是 30001 / 30002 / 30003；
        # 班级分组标题与未标记的 30004 不带阶段标识。
        marked = []
        for i in range(page._list.count()):  # noqa: SLF001
            row_item = page._list.item(i)  # noqa: SLF001
            if row_item.data(Qt.ItemDataRole.UserRole + 40):  # 班级分组标题
                continue
            stage = row_item.data(_ROLE_PARTY_STAGE)
            if stage:
                marked.append((row_item.text(), stage))
        assert marked == [
            ("团员甲（30001）", "团员"),
            ("积极乙（30002）", "入党积极分子"),
            ("党员丙（30003）", "中共党员"),
        ]

        # 量像素：列表 viewport 里必须出现红底金字徽章的红底
        pixmap = page._list.viewport().grab()  # noqa: SLF001
        image = pixmap.toImage()
        reds = 0
        for y in range(0, min(image.height(), 240), 2):
            for x in range(0, image.width(), 2):
                color = image.pixelColor(x, y)
                if (
                    abs(color.red() - int(COLOR_PARTY_BADGE_BG[1:3], 16)) <= 18
                    and abs(color.green() - int(COLOR_PARTY_BADGE_BG[3:5], 16)) <= 18
                    and abs(color.blue() - int(COLOR_PARTY_BADGE_BG[5:7], 16)) <= 18
                ):
                    reds += 1
        assert reds > 0, "档案名单没有画出红底金字阶段徽章"
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_stage_column_paints_red_gold_pixels(qapp, store):
    """D1 像素级回归：真实 QSS 下阶段列必须是深红底 + 浅金字。

    对照组先卸掉本列 delegate —— 那正是 D1 的现场（QSS 的 QTableWidget::item
    吞掉 item 背景刷子），断言红底像素为 0，证明本用例真的能测到该缺陷。
    """
    _seed_roster(store)
    prev_qss = qapp.styleSheet()
    page, table = _prepare_styled_party_page(qapp, store)
    try:
        item = table.item(0, 3)
        assert item is not None and item.text()
        rect = table.visualItemRect(item)
        assert rect.width() > 0 and rect.height() > 0

        # 1. 对照组：无 delegate → 白底（D1 复现）
        delegate = page._stage_delegate  # noqa: SLF001 - 验证本列 delegate 接线
        table.setItemDelegateForColumn(3, QStyledItemDelegate(table))
        qapp.processEvents()
        control = table.viewport().grab().toImage()
        control_counts, control_total = _count_near_colors(
            control, rect, {"bg": COLOR_PARTY_BADGE_BG, "white": "#FFFFFF"}
        )
        assert control_total > 100
        assert control_counts["bg"] == 0, (
            "对照组（无阶段列 delegate）不应出现红底，否则用例测不到 D1"
        )

        # 2. 恢复 delegate → 深红底主导、浅金字存在、白底基本消失
        table.setItemDelegateForColumn(3, delegate)
        qapp.processEvents()
        image = table.viewport().grab().toImage()
        counts, total = _count_near_colors(
            image,
            rect,
            {
                "bg": COLOR_PARTY_BADGE_BG,
                "text": COLOR_PARTY_BADGE_TEXT,
                "white": "#FFFFFF",
            },
        )
        assert total > 100
        assert counts["bg"] / total > 0.5, f"阶段列红底占比不足：{counts} / {total}"
        assert counts["text"] > 0, f"阶段列没有浅金字：{counts}"
        assert counts["white"] / total < 0.05, f"阶段列仍是白底主导：{counts} / {total}"

        # 3. item 的语义角色仍保留（数据侧不回归）
        assert item.background().color() == QColor(COLOR_PARTY_BADGE_BG)
        assert item.foreground().color() == QColor(COLOR_PARTY_BADGE_TEXT)
    finally:
        page.close()
        page.deleteLater()
        qapp.setStyleSheet(prev_qss)
        qapp.processEvents()


def test_archive_unmarked_student_has_zero_party_red(qapp, store):
    """未标记学生零标识：档案名单里不得出现党员红底徽章像素。"""
    from core.archival import Archive, StudentArchive, archive_key
    from core.user_store import save_user_json
    from ui.pages.analysis_page import ARCHIVE_FILE
    from ui.pages.archive_page import _ROLE_PARTY_STAGE, ArchivePage
    from ui.pages.profile_shared import _ROLE_ID

    StudentStore(store=store, username=USER).add("30004", "未标记丁", "软件2302")
    key = archive_key("30004", "未标记丁")
    archive = Archive(
        students={key: StudentArchive(key=key, student="未标记丁", roster_id="30004")}
    )
    save_user_json(store, USER, ARCHIVE_FILE, archive.to_dict())

    page = ArchivePage(store)
    page.resize(900, 700)
    page.show()
    page.set_user(USER)
    qapp.processEvents()
    try:
        item = next(
            page._list.item(i)  # noqa: SLF001
            for i in range(page._list.count())  # noqa: SLF001
            if page._list.item(i).data(_ROLE_ID) == "30004"  # noqa: SLF001
        )
        assert item.data(_ROLE_PARTY_STAGE) in (None, "")
        image = page._list.viewport().grab().toImage()  # noqa: SLF001
        assert image.width() > 0 and image.height() > 0
        assert _count_color_in_image(image, COLOR_PARTY_BADGE_BG) == 0, (
            "未标记学生不应出现党员红底徽章"
        )
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_party_page_static_source_rules():
    source = Path(inspect.getsourcefile(party_module)).read_text(encoding="utf-8")
    tree = ast.parse(source)

    # 阶段名单只允许经 core.party 读写；学生主档仅可经 core.database.StudentStore
    # 读取候选（否则未标记学生永远进不了名单）。存储实现 / 网络一律禁止。
    forbidden_prefixes = (
        "core.crypto_store",
        "core.user_store",
        "core.sensitive_vault",
        "sqlite3",
        "urllib",
        "requests",
        "httpx",
    )
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith(forbidden_prefixes), f"党员发展页禁止导入 {alias.name}"
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith(forbidden_prefixes), f"党员发展页禁止导入 {node.module}"

    assert "from core.party import" in source
    assert "load_party_roster" in source and "party_counts" in source
    assert "StudentStore" in source, "未标记学生必须能从学生主档选出来"
    assert re.findall(r"#[0-9A-Fa-f]{6}\b", source) == [], "party_page.py 不应硬编码色值，请从 ui.tokens 读取"


def test_main_window_nav_party_page_switch_maximize_and_hover_zero_jitter(qapp, tmp_path):
    qss_path = Path("ui/styles.qss")
    prev_qss = qapp.styleSheet()
    if qss_path.exists():
        qapp.setStyleSheet(qss_path.read_text(encoding="utf-8"))

    win = MainWindow(root=str(tmp_path))
    win.resize(1280, 820)
    win.show()
    for _ in range(6):
        qapp.processEvents()

    try:
        assert win.nav_count == len(NAV_ITEMS)
        assert win._stack.widget(WORKBENCH_PAGE_INDEX) is win.workbench_page
        assert win._stack.widget(ARCHIVE_PAGE_INDEX) is win.archive_page
        assert win._stack.widget(PARTY_PAGE_INDEX) is win.party_page
        assert win._stack.widget(MENTOR_PAGE_INDEX) is win.mentor_page
        assert win._stack.widget(MODELS_PAGE_INDEX) is win.model_center_page
        assert win._stack.widget(SETTINGS_PAGE_INDEX) is win.settings_page
        assert win._stack.widget(ACCOUNT_PAGE_INDEX) is win.account_page
        assert win._nav_buttons[PARTY_PAGE_INDEX].text() == "☆  党员发展"

        QTest.mouseClick(win._nav_buttons[PARTY_PAGE_INDEX], Qt.MouseButton.LeftButton)
        QTest.qWait(450)
        assert win._stack.currentWidget() is win.party_page
        assert win._nav_buttons[PARTY_PAGE_INDEX].isChecked()
        assert win._top_page_label.text() == "党员发展"
        assert not win.switching

        assert win.root_frame.property("tlMaximized") in (None, False, "false")
        toggle_maximize(win)
        QTest.qWait(80)
        qapp.processEvents()
        assert win.root_frame.property("tlMaximized") == "true"
        assert win._sidebar.property("tlMaximized") == "true"
        assert win._topbar.property("tlMaximized") == "true"

        toggle_maximize(win)
        QTest.qWait(80)
        qapp.processEvents()
        assert win.root_frame.property("tlMaximized") == "false"
        assert win._sidebar.property("tlMaximized") == "false"
        assert win._topbar.property("tlMaximized") == "false"

        def _snapshot(root_w: QWidget) -> dict[int, tuple[str, tuple[int, int, int, int]]]:
            snap: dict[int, tuple[str, tuple[int, int, int, int]]] = {}
            for child in root_w.findChildren(QWidget):
                if child.isVisible() and child.width() > 0 and child.height() > 0:
                    snap[id(child)] = (
                        f"{type(child).__name__}#{child.objectName()}",
                        child.geometry().getRect(),
                    )
            return snap

        targets: list[QWidget] = [*win._nav_buttons, *win.party_page.stage_cards]
        roster_panel = win.party_page.findChild(QWidget, "PartyRosterPanel")
        if roster_panel is not None:
            targets.append(roster_panel)

        sync_calls = 0
        orig_sync = RevealHighlightFilter._sync_geometry

        def _counted_sync(self_filter):
            nonlocal sync_calls
            sync_calls += 1
            return orig_sync(self_filter)

        RevealHighlightFilter._sync_geometry = _counted_sync  # type: ignore[method-assign]
        try:
            baseline = _snapshot(win)
            changes: list[str] = []
            for target in targets:
                if not target.isVisible():
                    continue
                center = target.rect().center()
                for offset in (QPoint(-12, -6), QPoint(0, 0), QPoint(12, 6)):
                    pt = center + offset
                    if target.rect().contains(pt):
                        QTest.mouseMove(target, pt)
                        qapp.processEvents()
                        cur = _snapshot(win)
                        for wid, (name, rect) in cur.items():
                            if wid in baseline and baseline[wid][1] != rect:
                                changes.append(f"{name}: {baseline[wid][1]} -> {rect}")
                        baseline = cur
        finally:
            RevealHighlightFilter._sync_geometry = orig_sync  # type: ignore[method-assign]

        assert sync_calls == 0, f"党员发展页悬停扫描触发了 _sync_geometry ({sync_calls} 次)"
        assert changes == [], "党员发展页悬停扫描检测到控件抖动：\n" + "\n".join(changes[:10])
    finally:
        win.close()
        win.deleteLater()
        qapp.setStyleSheet(prev_qss)
        qapp.processEvents()
