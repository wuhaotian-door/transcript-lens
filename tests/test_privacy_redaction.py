"""#24 v12：Markdown 清洗之后必须**再次脱敏**，三条 AI 对话链路都要有。

回归现场（codex #401 退回）：``sanitize_reply()`` 抹掉 ``**`` 会把
``138**1234**5678`` / ``example**@fixture.test**`` 重新拼成完整号码与邮箱；
而流式滑动脱敏看的是清洗**之前**的原文，识别不到这种跨标记组合。
"""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from core.crypto_store import CryptoStore  # noqa: E402
from ui import grounded_chat_dialog as grounded  # noqa: E402
from ui import privacy  # noqa: E402
from ui.chat_dialog import ChatDialog  # noqa: E402
from ui.chat_dialog import _clean_reply as chat_clean  # noqa: E402
from ui.chat_dialog import _redact as chat_redact  # noqa: E402
from ui.pages.profile_page import ProfilePage  # noqa: E402
from ui.pages.profile_page import _clean_chat_reply as profile_clean  # noqa: E402
from ui.pages.profile_page import _redact as profile_redact  # noqa: E402

#: 模型输出被 Markdown 切断的敏感字段（跨分片送进来）。
CHUNKS = (
    "建议先核对材料。电话 ",
    "138**",
    "1234",
    "**5678",
    "，邮件 ",
    "example**@fixture.test**",
    "，请通过校内渠道联系。",
)
UNSAFE = ("13812345678", "example@fixture.test")
CLEANERS = (chat_clean, grounded._clean_reply, profile_clean)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _assert_safe(text: str) -> None:
    assert "**" not in text, text
    for fragment in UNSAFE:
        assert fragment not in text, text
    assert "[号码已隐去]" in text, text
    assert "[邮箱已隐去]" in text, text


@pytest.mark.parametrize("clean", CLEANERS)
def test_clean_reply_redacts_markdown_split_contacts(clean):
    _assert_safe(clean("".join(CHUNKS), "如何联系教务处？"))


@pytest.mark.parametrize("clean", CLEANERS)
def test_every_cumulative_prefix_stays_safe(clean):
    """流式每一帧都按累计原文清洗 —— 任何一帧都不许出现完整号码/邮箱。"""
    raw = ""
    for piece in CHUNKS:
        raw += piece
        value = clean(raw, "如何联系教务处？")
        for fragment in UNSAFE:
            assert fragment not in value, (piece, value)
    _assert_safe(clean(raw, "如何联系教务处？"))


def test_three_paths_share_one_redactor():
    """沿用同一份实现，不在各文件复制规则（改一处三处同步）。"""
    assert chat_redact is privacy.redact_sensitive
    assert grounded._redact is privacy.redact_sensitive  # noqa: SLF001
    assert profile_redact is privacy.redact_sensitive
    assert grounded._StreamingRedactor is privacy.StreamingRedactor  # noqa: SLF001


def test_chat_dialog_stream_final_and_history_are_redacted(qapp):
    dialog = ChatDialog(None, models=[])
    try:
        dialog._question_text = "如何联系教务处？"  # noqa: SLF001
        for piece in CHUNKS:
            dialog._stream_answer(piece)  # noqa: SLF001
            for fragment in UNSAFE:
                assert fragment not in dialog.history_view.toPlainText()
        _assert_safe(dialog.history_view.toPlainText())

        final_raw = "".join(CHUNKS)
        dialog._finalize_answer(SimpleNamespace(answer=final_raw))  # noqa: SLF001
        _assert_safe(dialog.history_view.toPlainText())

        dialog._record_partial(SimpleNamespace(answer=final_raw))  # noqa: SLF001
        assert dialog.messages(), "清洗后的回答应当写进历史"
        _assert_safe(dialog.messages()[-1]["text"])
        _assert_safe(dialog.history_as_text())
    finally:
        dialog.close()


def test_profile_page_stream_final_and_history_are_redacted(qapp, tmp_path):
    store = CryptoStore(root=tmp_path / "vault")
    store.register("fixture", "Synthetic-check-202!")
    page = ProfilePage(store=store)
    page.set_user("fixture")
    try:
        worker = SimpleNamespace(answer="".join(CHUNKS), deleteLater=lambda: None)
        page._chat_worker = worker  # noqa: SLF001
        page._chat_question = "如何联系教务处？"  # noqa: SLF001
        for piece in CHUNKS:
            page._on_chat_chunk(piece)  # noqa: SLF001
            for fragment in UNSAFE:
                assert fragment not in page._chat_view.toPlainText()  # noqa: SLF001
        _assert_safe(page._chat_view.toPlainText())  # noqa: SLF001

        page._on_chat_finished()  # noqa: SLF001
        _assert_safe(page._chat_view.toPlainText())  # noqa: SLF001
        assert page._chat_history, "清洗后的回答应当写进历史"  # noqa: SLF001
        _assert_safe(page._chat_history[-1]["text"])  # noqa: SLF001
    finally:
        page.deleteLater()
        qapp.processEvents()
