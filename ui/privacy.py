"""共享的文本脱敏：手机号 / 身份证 / 邮箱。

★ 唯一实现（#24 v12）：原本私有的 ``grounded_chat_dialog._redact`` 与
``_StreamingRedactor`` 搬到这里，三个 AI 对话入口（``ui.chat_dialog``、
``ui.grounded_chat_dialog``、``ui.pages.profile_page``）共用同一份规则 ——
免得出问题只修一处、另外两处还是旧行为。

★ 为什么清洗之后必须再脱敏：``core.ai.identity.sanitize_reply()`` 会抹掉
Markdown 记号，``138**1234**5678`` / ``example**@fixture.test**`` 会被重新拼成
完整字段；滑动脱敏是在清洗**之前**看原文的，识别不到这种跨标记组合。
"""

from __future__ import annotations

import re

_EMAIL_RE = re.compile(r"[A-Za-z0-9_.+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_ID_CARD_RE = re.compile(r"(?<![A-Za-z0-9_])[0-9]{17}[Xx](?![A-Za-z0-9_])")
_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_])\+?([0-9](?:[ ()-]?[0-9]){6,})(?![A-Za-z0-9_])")
_ASCII_DIGITS = frozenset("0123456789")
_POTENTIAL_SENSITIVE_RE = re.compile(r"[A-Za-z0-9_.+@ ()-]")


def redact_sensitive(text: str) -> str:
    """把邮箱 / 身份证 / 长数字串替换成中文占位符。"""
    text = _EMAIL_RE.sub("[邮箱已隐去]", text)
    text = _ID_CARD_RE.sub("[号码已隐去]", text)
    return _NUMBER_RE.sub("[号码已隐去]", text)


class StreamingRedactor:
    """流式滑动尾部缓冲脱敏器：确保任意分片组合的最终输出严格等于整段脱敏。"""

    def __init__(self) -> None:
        self._buffer = ""

    @staticmethod
    def _safe_split_index(buf: str) -> int:
        """返回可将 ``buf[:cut]`` 安全脱敏放行的最大切分位置。"""
        length = len(buf)
        for idx in range(length - 1, -1, -1):
            ch = buf[idx]
            if not _POTENTIAL_SENSITIVE_RE.match(ch):
                return idx + 1
            if ch in " ()":
                prev_is_digit = idx > 0 and buf[idx - 1] in _ASCII_DIGITS
                next_is_digit = (idx + 1) < length and buf[idx + 1] in _ASCII_DIGITS
                if not prev_is_digit or ((idx + 1) < length and not next_is_digit):
                    return idx + 1
        return 0

    def feed(self, piece: str) -> str:
        """喂入一段流式原始文本，返回当前可安全放行的已脱敏片段。"""
        if not piece:
            return ""
        self._buffer += piece
        cut = self._safe_split_index(self._buffer)
        if cut <= 0:
            return ""
        ready = self._buffer[:cut]
        self._buffer = self._buffer[cut:]
        return redact_sensitive(ready)

    def flush(self) -> str:
        """流结束时对剩余尾部缓冲整体脱敏并清空。"""
        if not self._buffer:
            return ""
        tail = self._buffer
        self._buffer = ""
        return redact_sensitive(tail)
