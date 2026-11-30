"""本地生成式 AI 共用的身份、对话停止词与纯文本输出整理。"""

import re

ASSISTANT_NAME = "朝夕助手"
IDENTITY_PROMPT = (
    f"我是{ASSISTANT_NAME}，负责协助高校辅导员。"
    f"被问到「你是谁」时，用第一人称回答「我是{ASSISTANT_NAME}，是高校辅导员助理」。"
    "只回答最后一条辅导员消息，禁止复述对话记录或用户问题，也不要用第二人称转述身份设定。"
)

STOP_WORDS = (
    "\n辅导员：", "\n辅导员:", "\n辅导员",
    "辅导员：", "辅导员:", "用户：", "用户:", "助手：", "助手:",
    "Human：", "Human:", "User：", "User:", "Assistant：", "Assistant:",
)

_ROLE_LABEL = r"(?:辅导员|用户|朝夕助手|助手|Human|User|Assistant)[：:][ \t]*"
_SENTENCE_END = r"[。.!！？?]*"
_REPEAT_SEPARATOR = r"[\s。.!！？?，,；;、]*"

_MARKDOWN_BLOCK = re.compile(
    r"(?m)^[ \t]*(?:\x60{3,}[^\n]*|~{3,}[^\n]*|(?:-{3,}|\*{3,}|_{3,})[ \t]*)$"
)
_MARKDOWN_PREFIX = re.compile(r"(?m)^[ \t]*(?:#{1,6}[ \t]+|>[ \t]*|[-+*][ \t]+)")
_MARKDOWN_NUMBER = re.compile(r"(?m)^([ \t]*\d+)[.)][ \t]+")
_MARKDOWN_LINK = re.compile(r"!?\[([^\]\n]+)\]\([^)\n]+\)")
_MARKDOWN_STYLE = re.compile(
    r"(\*{1,3}|~~)(?=\S)([^\n]+?)(?<=\S)\1|(?<!\w)(_{1,3})(?=\S)([^\n]+?)(?<=\S)\3(?!\w)"
)


def _plain_text(text: str) -> str:
    text = _MARKDOWN_BLOCK.sub("", text)
    text = _MARKDOWN_PREFIX.sub("", text)
    text = _MARKDOWN_NUMBER.sub(r"\1、", text)
    text = _MARKDOWN_LINK.sub(r"\1", text)
    text = _MARKDOWN_STYLE.sub(lambda match: match[2] or match[4], text)
    return text.replace(chr(96), "").strip()


def sanitize_reply(text: str, question: str) -> str:
    """保留首个重复问题及其之前的文字，去除后续递归和常见 Markdown 记号。"""
    plain = _plain_text(text)
    question_text = re.sub(rf"^{_ROLE_LABEL}", "", _plain_text(question), flags=re.IGNORECASE)
    question_text = question_text.rstrip("。.!！？?").rstrip()
    if not question_text:
        return plain

    question_pattern = r"\s+".join(re.escape(part) for part in question_text.split())
    left_boundary = r"(?<![A-Za-z0-9_])" if question_text[0].isascii() and question_text[0].isalnum() else ""
    right_boundary = r"(?![A-Za-z0-9_])" if question_text[-1].isascii() and question_text[-1].isalnum() else ""
    utterance = rf"(?:{_ROLE_LABEL})?{left_boundary}{question_pattern}{right_boundary}{_SENTENCE_END}"
    repeated = re.search(
        rf"(?P<first>{utterance}){_REPEAT_SEPARATOR}{utterance}",
        plain,
        flags=re.IGNORECASE,
    )
    return plain[:repeated.end("first")].rstrip() if repeated else plain
