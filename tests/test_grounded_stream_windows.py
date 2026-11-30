"""Exercise the actual Qt chat window with a model that pauses mid-answer."""

import os
from pathlib import Path
import sys
from threading import Event
from time import monotonic
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from core.crypto_store import CryptoStore
from core.sensitive_vault import SensitiveVault
from ui import grounded_chat_dialog as grounded


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Qt dialog regression")
def test_live_dialog_keeps_split_contacts_out_of_visible_stream(tmp_path, monkeypatch):
    if QApplication.instance() is None and not os.getenv("QT_QPA_PLATFORM"):
        monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    store = CryptoStore(tmp_path, iterations=2000)
    store.register("fixture", "Synthetic-check-202!")
    vault = SensitiveVault(store, "fixture")
    resume = Event()
    unsafe_fragments = ("13800000000", "qa.check", "@example.test")
    staged_updates = []

    class PausedEngine:
        n_ctx = 4096
        count_tokens = staticmethod(len)

        def load(self):
            pass

        def stream(self, _prompt, **_kwargs):
            yield from ("建议先核对材料。电话 ", "138", "0000", "0000", "，邮件 ",
                        "qa.check", "@", "example.test")
            resume.wait(8)
            yield "，请通过校内渠道联系。"

    mock_model = SimpleNamespace(name="合成模型", path=tmp_path / "fixture.gguf")
    monkeypatch.setattr(grounded, "engine_available", lambda: (True, ""))
    monkeypatch.setattr(grounded, "list_local_models", lambda *_: [mock_model])
    monkeypatch.setattr(grounded, "LocalModelEngine", lambda _path: PausedEngine())
    dialog = grounded.GroundedChatDialog(None, vault, "")

    def wait_for(check):
        deadline = monotonic() + 5
        while not check() and monotonic() < deadline:
            QTest.qWait(12)
        assert check()

    def record_output():
        staged_updates.append(dialog.result.toPlainText())

    dialog.result.textChanged.connect(record_output)
    dialog.show()
    try:
        dialog.question.setText("如何联系教务处？")
        QTest.mouseClick(dialog._ask_btn, Qt.MouseButton.LeftButton)
        wait_for(lambda: "建议先核对材料" in dialog.result.toPlainText())
        assert dialog._busy
        wait_for(lambda: "[号码已隐去]" in dialog.result.toPlainText())
        resume.set()
        wait_for(lambda: not dialog._busy)
        assert (
            "朝夕助手：建议先核对材料。电话 [号码已隐去]，邮件 [邮箱已隐去]，请通过校内渠道联系。"
            in dialog.result.toPlainText()
        )
        assert not any(fragment in text for text in staged_updates for fragment in unsafe_fragments)
    finally:
        resume.set()
        dialog.close()
        app.processEvents()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Qt dialog regression")
def test_markdown_split_contacts_stay_redacted_after_reply_cleanup(tmp_path, monkeypatch):
    """Markdown 记号把号码/邮箱切断时，清洗后必须再次脱敏。

    回归 #24/#401：``sanitize_reply()`` 会抹掉 ``**``，把 ``138**1234**5678``
    拼回完整号码、把 ``example**@fixture.test**`` 拼回完整邮箱。滑动脱敏在清洗
    之前识别不到这种组合，所以最终显示与每一帧流式文本都不许出现完整值。
    """
    if QApplication.instance() is None and not os.getenv("QT_QPA_PLATFORM"):
        monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    store = CryptoStore(tmp_path, iterations=2000)
    store.register("fixture", "Synthetic-check-202!")
    vault = SensitiveVault(store, "fixture")
    staged_updates: list[str] = []
    unsafe_fragments = ("13812345678", "example@fixture.test")

    class MarkdownSplitEngine:
        n_ctx = 4096
        count_tokens = staticmethod(len)

        def load(self):
            pass

        def stream(self, _prompt, **_kwargs):
            yield from (
                "建议先核对材料。电话 ",
                "138**",
                "1234",
                "**5678",
                "，邮件 ",
                "example**@fixture.test**",
                "，请通过校内渠道联系。",
            )

    mock_model = SimpleNamespace(name="合成模型", path=tmp_path / "fixture.gguf")
    monkeypatch.setattr(grounded, "engine_available", lambda: (True, ""))
    monkeypatch.setattr(grounded, "list_local_models", lambda *_: [mock_model])
    monkeypatch.setattr(grounded, "LocalModelEngine", lambda _path: MarkdownSplitEngine())
    dialog = grounded.GroundedChatDialog(None, vault, "")

    def wait_for(check):
        deadline = monotonic() + 5
        while not check() and monotonic() < deadline:
            QTest.qWait(12)
        assert check()

    dialog.result.textChanged.connect(lambda: staged_updates.append(dialog.result.toPlainText()))
    dialog.show()
    try:
        dialog.question.setText("如何联系教务处？")
        QTest.mouseClick(dialog._ask_btn, Qt.MouseButton.LeftButton)
        wait_for(lambda: not dialog._busy)
        final_text = dialog.result.toPlainText()
        assert "[号码已隐去]" in final_text
        assert "[邮箱已隐去]" in final_text
        assert "**" not in final_text
        assert not any(fragment in final_text for fragment in unsafe_fragments)
        # 逐帧确认：任何一次 textChanged 都没让完整号码/邮箱出现过
        assert staged_updates
        assert not any(
            fragment in snapshot
            for snapshot in staged_updates
            for fragment in unsafe_fragments
        )
    finally:
        dialog.close()
        app.processEvents()

