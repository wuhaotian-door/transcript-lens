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


def _make_vault(tmp_path, name: str = "vault"):
    from core.crypto_store import CryptoStore
    from core.sensitive_vault import SensitiveVault

    store = CryptoStore(tmp_path / name, iterations=2000)
    store.register("fixture", "Synthetic-check-202!")
    return store, SensitiveVault(store, "fixture")


def _pump_until(qapp, check, timeout: float = 5.0) -> bool:
    deadline = monotonic() + timeout
    while not check() and monotonic() < deadline:
        QTest.qWait(12)
    return check()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Qt dialog regression")
def test_grounded_dialog_uses_policy_directory_and_768_tokens(tmp_path, monkeypatch):
    """P：worker 内 semantic=True/limit=5 取制度目录+摘录；768 tokens、温度 0.5。"""
    if QApplication.instance() is None and not os.getenv("QT_QPA_PLATFORM"):
        monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    store, vault = _make_vault(tmp_path, "policy")
    captured: dict = {}
    calls: dict = {}
    policy_text = (
        "【本机制度库目录】\n"
        "《测试管理办法》（学生处 · 2025-2026）每学期复核。\n"
        "【与问题相关的制度摘录】\n"
        "[1] 《测试管理办法》第 2 条\n奖学金按学年评定。\n"
        "【使用要求】\n摘录仅作内部依据。"
    )

    class Engine:
        n_ctx = 4096
        count_tokens = staticmethod(len)

        def load(self):
            pass

        def stream(self, prompt, **kwargs):
            captured["prompt"] = prompt
            captured.update(kwargs)
            yield "依据《测试管理办法》，请先核对材料。"

    mock_model = SimpleNamespace(name="合成模型", path=tmp_path / "fixture.gguf")
    monkeypatch.setattr(grounded, "engine_available", lambda: (True, ""))
    monkeypatch.setattr(grounded, "list_local_models", lambda *_: [mock_model])
    monkeypatch.setattr(grounded, "LocalModelEngine", lambda _path: Engine())

    def fake_policy(_store, username, query, *, limit=4, semantic=True):
        calls.update({"username": username, "query": query,
                      "limit": limit, "semantic": semantic})
        return policy_text

    monkeypatch.setattr(grounded, "build_policy_prompt", fake_policy)
    dialog = grounded.GroundedChatDialog(None, vault, "")
    dialog.show()
    try:
        dialog.question.setText("奖学金怎么复核？")
        dialog._ask()  # noqa: SLF001
        assert _pump_until(app, lambda: dialog._worker is None)  # noqa: SLF001
        assert calls == {
            "username": "fixture", "query": "奖学金怎么复核？",
            "limit": 5, "semantic": True,
        }
        assert "【本机制度库目录】" in captured["prompt"]
        assert "【与问题相关的制度摘录】" in captured["prompt"]
        assert "《测试管理办法》" in captured["prompt"]
        assert "3 到 5 条可执行步骤" in captured["prompt"]
        assert captured["max_tokens"] == 768
        assert captured["temperature"] == 0.5
        assert "已参考 1 条制度摘录" in dialog.status.text()
        assert "依据《测试管理办法》" in dialog.result.toPlainText()
    finally:
        dialog.close()
        app.processEvents()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Qt dialog regression")
def test_grounded_dialog_persists_redacted_history_per_student(tmp_path, monkeypatch):
    """P：谈话记录落到 cache/chat_history_<学号>.json.enc，重开可见、换人不串号。"""
    from core.user_store import load_user_json
    from ui.pages.profile_shared import chat_history_file

    if QApplication.instance() is None and not os.getenv("QT_QPA_PLATFORM"):
        monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    store, vault = _make_vault(tmp_path, "history")

    class Engine:
        n_ctx = 4096
        count_tokens = staticmethod(len)

        def load(self):
            pass

        def stream(self, _prompt, **_kwargs):
            yield "请拨打 13800138000 咨询，依据《测试管理办法》。"

    mock_model = SimpleNamespace(name="合成模型", path=tmp_path / "fixture.gguf")
    monkeypatch.setattr(grounded, "engine_available", lambda: (True, ""))
    monkeypatch.setattr(grounded, "list_local_models", lambda *_: [mock_model])
    monkeypatch.setattr(grounded, "LocalModelEngine", lambda _path: Engine())
    monkeypatch.setattr(
        grounded, "build_policy_prompt",
        lambda *_a, **_k: "【本机制度库目录】\n《测试管理办法》（学生处 · 2025-2026）\n"
                          "【与问题相关的制度摘录】\n未检索到直接相关条款。\n"
                          "【使用要求】\n摘录仅作内部依据。",
    )

    dialog = grounded.GroundedChatDialog(None, vault, "20230001")
    dialog.show()
    try:
        dialog.question.setText("我的电话是 13800138000，怎么联系教务处？")
        dialog._ask()  # noqa: SLF001
        assert _pump_until(app, lambda: dialog._worker is None)  # noqa: SLF001
        assert "本机制度库未检索到直接条款" in dialog.status.text()
    finally:
        dialog.close()
        app.processEvents()

    relative = chat_history_file("20230001")
    uid = store.load_users().find("fixture").uid
    path = store.user_dir(uid) / relative
    assert path.exists(), f"谈话记录没有落盘：{relative}"
    assert path.name.endswith(".json.enc")
    # 磁盘上只允许密文：问题和号码都不许以明文出现
    raw = path.read_bytes()
    assert "怎么联系教务处".encode("utf-8") not in raw
    assert b"13800138000" not in raw

    payload = load_user_json(store, "fixture", relative, None)
    texts = [turn["text"] for turn in payload["turns"]]
    assert any("怎么联系教务处" in text for text in texts)
    assert any("朝夕助手" not in text and "请拨打" in text for text in texts)
    assert not any("13800138000" in text for text in texts)
    assert any("[号码已隐去]" in text for text in texts)

    reopened = grounded.GroundedChatDialog(None, vault, "20230001")
    try:
        shown = reopened.result.toPlainText()
        assert "辅导员" in shown and "我的电话是" in shown
        assert "朝夕助手" in shown
        assert "13800138000" not in shown
    finally:
        reopened.close()
        app.processEvents()

    other = grounded.GroundedChatDialog(None, vault, "20239999")
    try:
        assert other.result.toPlainText() == ""
    finally:
        other.close()
        app.processEvents()

