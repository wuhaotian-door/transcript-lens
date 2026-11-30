"""任务 A（#12）回归测试：AI 对话回车只发送，绝不误跳模型中心或关闭对话框。

覆盖对象：
1. ``ui.chat_dialog.ChatDialog``（含 ``ModelPicker``）
2. ``ui.grounded_chat_dialog.GroundedChatDialog``（含「前往模型中心」按钮）
3. ``ui.pages.profile_page.ProfilePage`` 页内谈话区（回车绝不冒泡给父级）

四类必测场景（均使用 ``QTest.keyClick(..., Qt.Key.Key_Return)``）：
- 输入框有焦点（Enter 发送 / Shift+Enter 换行）
- 生成中（不做任何操作，仅在状态行提示）
- 模型未就绪（无模型或引擎未就绪，不跳模型中心、不关窗）
- 焦点在模型选择器上（不跳模型中心、不弹菜单、不关窗）
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QDialog,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
)

from core.archival import archive_key  # noqa: E402
from core.crypto_store import CryptoStore  # noqa: E402
from core.sensitive_vault import SensitiveVault  # noqa: E402
from ui import chat_dialog as chat  # noqa: E402
from ui import grounded_chat_dialog as grounded  # noqa: E402
from ui.pages.profile_page import ProfilePage  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    return app


def _pump_until(app: QApplication, predicate, timeout: float = 4.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    app.processEvents()
    return bool(predicate())


def _fake_model(tmp_path: Path, name: str = "demo-q4") -> SimpleNamespace:
    path = tmp_path / f"{name}.gguf"
    if not path.exists():
        path.write_bytes(b"GGUF")
    return SimpleNamespace(
        name=name,
        label=name,
        display=name,
        path=path,
        usable=True,
    )


class _HostMainWindow(QMainWindow):
    """模拟主窗，捕获任何跳转到模型中心的调用。"""

    def __init__(self) -> None:
        super().__init__()
        self.model_center_calls = 0

    def _go_model_center(self) -> None:
        self.model_center_calls += 1


class _BlockingEngine:
    """可控暂停的假推理引擎：用于精确测「生成中」状态。"""

    n_ctx = 4096
    count_tokens = staticmethod(len)

    def __init__(self, release: threading.Event, started: threading.Event) -> None:
        self._release = release
        self._started = started
        self.calls: list[str] = []

    def load(self) -> None:
        return None

    def stream(self, prompt: str, *_args, **_kwargs):
        self.calls.append(prompt)
        self._started.set()
        yield "正在"
        self._release.wait(4.0)
        yield "回答完成。"


class _FastEngine:
    n_ctx = 4096
    count_tokens = staticmethod(len)

    def __init__(self) -> None:
        self.calls: list[str] = []

    def load(self) -> None:
        return None

    def stream(self, prompt: str, *_args, **_kwargs):
        self.calls.append(prompt)
        yield "收到，这是测试答复。"


# ---------------------------------------------------------------------------
# 1. ChatDialog
# ---------------------------------------------------------------------------


def test_chat_dialog_buttons_disable_auto_default(qapp, tmp_path):
    store = CryptoStore(tmp_path / "vault", iterations=2000)
    store.register("teacher", "Strong-Pass-2026!")
    dialog = chat.ChatDialog(None, store=store, username="teacher", models=[_fake_model(tmp_path)])
    try:
        buttons = dialog.findChildren(QPushButton)
        assert buttons
        for btn in buttons:
            assert btn.autoDefault() is False
            assert btn.isDefault() is False
    finally:
        dialog.close()


def test_chat_dialog_return_and_shift_return_with_input_focus(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(chat, "engine_available", lambda: (True, ""))
    store = CryptoStore(tmp_path / "vault_in", iterations=2000)
    store.register("teacher", "Strong-Pass-2026!")
    host = _HostMainWindow()
    engine = _FastEngine()
    dialog = chat.ChatDialog(
        host,
        store=store,
        username="teacher",
        engine=engine,
        models=[_fake_model(tmp_path)],
    )
    dialog.show()
    try:
        dialog.input_edit.setFocus()
        dialog.input_edit.setText("第一行")
        # Shift+Return：仅换行，不发送、不跳模型中心
        QTest.keyClick(dialog.input_edit, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
        qapp.processEvents()
        assert "\n" in dialog.input_edit.text()
        assert not engine.calls
        assert host.model_center_calls == 0
        assert dialog.isVisible()

        # 普通 Return：发送，不跳模型中心、对话框不关闭
        dialog.input_edit.setText("帮我梳理谈话提纲")
        QTest.keyClick(dialog.input_edit, Qt.Key.Key_Return)
        assert _pump_until(qapp, lambda: dialog._worker is None and len(engine.calls) == 1)
        assert host.model_center_calls == 0
        assert dialog.isVisible()
        assert "收到，这是测试答复。" in dialog.history_view.toPlainText()
    finally:
        dialog.close()
        host.close()


def test_chat_dialog_return_while_generating_only_updates_status(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(chat, "engine_available", lambda: (True, ""))
    store = CryptoStore(tmp_path / "vault_busy", iterations=2000)
    store.register("teacher", "Strong-Pass-2026!")
    host = _HostMainWindow()
    release = threading.Event()
    started = threading.Event()
    engine = _BlockingEngine(release, started)
    dialog = chat.ChatDialog(
        host,
        store=store,
        username="teacher",
        engine=engine,
        models=[_fake_model(tmp_path)],
    )
    dialog.show()
    try:
        dialog.input_edit.setFocus()
        dialog.input_edit.setText("先发一条问题")
        QTest.keyClick(dialog.input_edit, Qt.Key.Key_Return)
        assert _pump_until(qapp, lambda: started.is_set() and dialog._streaming)

        # 生成中分别在对话框与只读记录框按回车：不做任何操作，只在状态行提示
        dialog.status_label.setText("")
        QTest.keyClick(dialog, Qt.Key.Key_Return)
        qapp.processEvents()
        assert host.model_center_calls == 0
        assert dialog.isVisible()
        assert len(engine.calls) == 1
        assert "回答" in dialog.status_label.text() or "生成" in dialog.status_label.text()
        assert dialog.status_label.isVisible()

        dialog.status_label.setText("")
        dialog.history_view.setFocus()
        QTest.keyClick(dialog.history_view, Qt.Key.Key_Return)
        qapp.processEvents()
        assert host.model_center_calls == 0
        assert dialog.isVisible()
        assert len(engine.calls) == 1
        assert "回答" in dialog.status_label.text() or "生成" in dialog.status_label.text()
    finally:
        release.set()
        _pump_until(qapp, lambda: dialog._worker is None)
        dialog.close()
        host.close()


def test_chat_dialog_return_when_model_not_ready_never_jumps(qapp, tmp_path, monkeypatch):
    store = CryptoStore(tmp_path / "vault_noready", iterations=2000)
    store.register("teacher", "Strong-Pass-2026!")
    host = _HostMainWindow()

    # 情况 A：推理核心未就绪（backend_setup_btn 可见）
    monkeypatch.setattr(chat, "engine_available", lambda: (False, "未安装推理核心"))
    backend_opened: list[bool] = []
    d_no_core = chat.ChatDialog(host, store=store, username="teacher", models=[])
    d_no_core._open_backend_setup = lambda: backend_opened.append(True)
    d_no_core.show()
    try:
        QTest.keyClick(d_no_core, Qt.Key.Key_Return)
        qapp.processEvents()
        assert host.model_center_calls == 0
        assert not backend_opened
        assert d_no_core.isVisible()
    finally:
        d_no_core.close()

    # 情况 B：引擎就绪但无模型（ModelPicker 可见且菜单仅含「前往模型中心」）
    monkeypatch.setattr(chat, "engine_available", lambda: (True, ""))
    d_no_model = chat.ChatDialog(host, store=store, username="teacher", models=[])
    d_no_model.show()
    try:
        QTest.keyClick(d_no_model, Qt.Key.Key_Return)
        qapp.processEvents()
        assert host.model_center_calls == 0
        assert d_no_model.isVisible()
    finally:
        d_no_model.close()
        host.close()


def test_chat_dialog_return_on_model_picker_never_jumps(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(chat, "engine_available", lambda: (True, ""))
    store = CryptoStore(tmp_path / "vault_picker", iterations=2000)
    store.register("teacher", "Strong-Pass-2026!")
    host = _HostMainWindow()
    dialog = chat.ChatDialog(
        host,
        store=store,
        username="teacher",
        engine=_FastEngine(),
        models=[_fake_model(tmp_path)],
    )
    menu_opened: list[bool] = []
    dialog._model_picker.showMenu = lambda: menu_opened.append(True)
    dialog.show()
    try:
        dialog._model_picker.setFocus()
        QTest.keyClick(dialog._model_picker, Qt.Key.Key_Return)
        qapp.processEvents()
        assert host.model_center_calls == 0
        assert not menu_opened
        assert not dialog._model_picker._menu.isVisible()
        assert dialog.isVisible()
    finally:
        dialog.close()
        host.close()


# ---------------------------------------------------------------------------
# 2. GroundedChatDialog（必现现场）
# ---------------------------------------------------------------------------


def test_grounded_chat_dialog_return_all_four_scenarios(qapp, tmp_path, monkeypatch):
    store = CryptoStore(tmp_path / "vault_grounded", iterations=2000)
    store.register("teacher", "Strong-Pass-2026!")
    vault = SensitiveVault(store, "teacher")
    model = _fake_model(tmp_path, "grounded-q4")

    release = threading.Event()
    started = threading.Event()
    engine = _BlockingEngine(release, started)

    monkeypatch.setattr(grounded, "engine_available", lambda: (True, ""))
    monkeypatch.setattr(grounded, "list_local_models", lambda *_: [model])
    monkeypatch.setattr(grounded, "LocalModelEngine", lambda _p: engine)

    jumped: list[bool] = []
    dialog = grounded.GroundedChatDialog(
        None,
        vault,
        "",
        open_models=lambda: jumped.append(True),
    )
    dialog.show()
    try:
        # 所有按钮禁用 autoDefault / default
        for btn in dialog.findChildren(QPushButton):
            assert btn.autoDefault() is False
            assert btn.isDefault() is False

        # 场景 4：焦点在模型选择器（QComboBox）上按 Return，不跳模型中心、不关闭
        dialog.model.setFocus()
        QTest.keyClick(dialog.model, Qt.Key.Key_Return)
        qapp.processEvents()
        assert not jumped
        assert dialog.isVisible()

        # 场景 1a：Shift+Return 换行且不发送
        dialog.question.setFocus()
        dialog.question.setText("奖学金评定")
        QTest.keyClick(dialog.question, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
        qapp.processEvents()
        assert "\n" in dialog.question.text()
        assert not engine.calls
        assert not jumped
        assert dialog.isVisible()

        # 场景 1b：输入框有焦点按 Return -> 正常发送，绝不跳模型中心、对话框不关闭
        dialog.question.setText("请总结评优建议")
        QTest.keyClick(dialog.question, Qt.Key.Key_Return)
        assert _pump_until(qapp, lambda: started.is_set() and dialog._busy)
        assert not jumped
        assert dialog.isVisible()

        # 场景 2：生成中按 Return -> 不做任何操作，仅更新状态行提示，不跳模型中心、不关窗
        dialog.status.setText("")
        QTest.keyClick(dialog, Qt.Key.Key_Return)
        qapp.processEvents()
        assert not jumped
        assert dialog.isVisible()
        assert len(engine.calls) == 1
        assert "回答" in dialog.status.text() or "生成" in dialog.status.text()

        dialog.status.setText("")
        dialog.result.setFocus()
        QTest.keyClick(dialog.result, Qt.Key.Key_Return)
        qapp.processEvents()
        assert not jumped
        assert dialog.isVisible()
        assert len(engine.calls) == 1
        assert "回答" in dialog.status.text() or "生成" in dialog.status.text()
    finally:
        release.set()
        _pump_until(qapp, lambda: dialog._worker is None)
        dialog.close()

    # 场景 3：模型未就绪按 Return -> 不跳模型中心、对话框不关闭
    monkeypatch.setattr(grounded, "engine_available", lambda: (False, "未安装"))
    monkeypatch.setattr(grounded, "list_local_models", lambda *_: [])
    jumped2: list[bool] = []
    dialog2 = grounded.GroundedChatDialog(
        None,
        vault,
        "",
        open_models=lambda: jumped2.append(True),
    )
    dialog2.show()
    try:
        dialog2.question.setFocus()
        dialog2.question.setText("没有模型时按回车")
        QTest.keyClick(dialog2.question, Qt.Key.Key_Return)
        assert _pump_until(qapp, lambda: dialog2._worker is None)
        assert not jumped2
        assert dialog2.isVisible()
    finally:
        dialog2.close()


# ---------------------------------------------------------------------------
# 3. ProfilePage 页内谈话区
# ---------------------------------------------------------------------------


def test_profile_page_chat_return_does_not_propagate_to_parent(qapp, tmp_path, monkeypatch):
    """ProfilePage 谈话区：Return 只发送、不冒泡给父 QDialog，Shift+Return 换行。"""
    store = CryptoStore(tmp_path / "vault_profile", iterations=2000)
    store.register("teacher", "Strong-Pass-2026!")

    monkeypatch.setattr("ui.pages.profile_page.engine_available", lambda: (True, ""))
    monkeypatch.setattr(
        ProfilePage,
        "_start_worker",
        staticmethod(lambda worker, *a, **kw: worker.run()),
    )

    class _ParentTrapDialog(QDialog):
        def __init__(self) -> None:
            super().__init__()
            self.return_leaked = 0
            self.trap_clicked = 0
            layout = QVBoxLayout(self)
            self.trap_btn = QPushButton("父级陷阱按钮")
            self.trap_btn.setAutoDefault(True)
            self.trap_btn.setDefault(True)
            self.trap_btn.clicked.connect(self._on_trap)
            layout.addWidget(self.trap_btn)
            self.container = layout

        def _on_trap(self) -> None:
            self.trap_clicked += 1

        def keyPressEvent(self, event) -> None:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.return_leaked += 1
            super().keyPressEvent(event)

    engine = _FastEngine()
    parent_dlg = _ParentTrapDialog()
    page = ProfilePage(
        store,
        parent_dlg,
        chat_models=[_fake_model(tmp_path)],
        chat_engine=engine,
    )
    parent_dlg.container.addWidget(page)
    page.set_user("teacher")
    page.show_student(
        {
            "key": archive_key("2023001", "张三"),
            "student_id": "2023001",
            "student": "张三",
            "results": {},
            "archive": None,
        }
    )
    parent_dlg.show()
    try:
        # 谈话区按钮均关闭 autoDefault / default
        assert page._chat_send.autoDefault() is False
        assert page._chat_send.isDefault() is False
        assert page._backend_setup_btn.autoDefault() is False
        assert page._backend_setup_btn.isDefault() is False

        # Shift+Return 仅换行，不发送、不冒泡
        page._chat_input.setFocus()
        page._chat_input.setText("第一行")
        QTest.keyClick(page._chat_input, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
        qapp.processEvents()
        assert "\n" in page._chat_input.text()
        assert not engine.calls
        assert parent_dlg.return_leaked == 0
        assert parent_dlg.trap_clicked == 0

        # Return 发送且绝不冒泡到父 QDialog
        page._chat_input.setText("请给学业建议")
        QTest.keyClick(page._chat_input, Qt.Key.Key_Return)
        qapp.processEvents()
        assert len(engine.calls) == 1
        assert parent_dlg.return_leaked == 0
        assert parent_dlg.trap_clicked == 0

        # 焦点在 ModelPicker 上按 Return 不跳转、不冒泡
        opened_models: list[bool] = []
        page._open_chat_model_settings = lambda: opened_models.append(True)
        page._model_center_btn.setFocus()
        QTest.keyClick(page._model_center_btn, Qt.Key.Key_Return)
        qapp.processEvents()
        assert not opened_models
        assert parent_dlg.return_leaked == 0
        assert parent_dlg.trap_clicked == 0

        # 模拟生成中在谈话区按 Return：不触发父级、状态行提示
        page._chat_worker = SimpleNamespace(isRunning=lambda: True, cancel=lambda: None, wait=lambda _ms=0: True, deleteLater=lambda: None)
        page._set_chat_enabled(False)
        page._chat_status.setText("")
        QTest.keyClick(page._chat_input.parentWidget(), Qt.Key.Key_Return)
        qapp.processEvents()
        assert parent_dlg.return_leaked == 0
        assert parent_dlg.trap_clicked == 0
        assert "回答" in page._chat_status.text() or "生成" in page._chat_status.text()
        page._chat_worker = None
    finally:
        parent_dlg.close()
