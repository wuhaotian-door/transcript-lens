"""谈话记录与人工总结的纯逻辑校验、过滤及版本历史管理。"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Iterable

__all__ = [
    "INTERVIEW_METHODS",
    "INTERVIEW_TAGS",
    "SUMMARY_HISTORY_LIMIT",
    "apply_summary",
    "build_interview",
    "filter_interviews",
    "interview_line",
    "restore_summary",
    "save_summary_draft",
]

INTERVIEW_METHODS: tuple[str, ...] = ("面谈", "电话", "微信", "QQ", "邮件", "其他")
INTERVIEW_TAGS: tuple[str, ...] = ("学业", "心理", "资助", "就业", "纪律", "生活", "其他")
SUMMARY_HISTORY_LIMIT = 5
_META_MAX_LEN = 200
_METHOD_MAX_LEN = 40
_CONTENT_MAX_LEN = 20000


def _stamp(now: datetime | None) -> str:
    return (now or datetime.now()).isoformat(timespec="seconds")


def build_interview(
    entry_id: str,
    date_text: str,
    method: str,
    content: str,
    *,
    location: str = "",
    participants: str = "",
    tags: Iterable[str] = (),
    follow_up: str = "",
    previous: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """校验并组装一条谈话记录（不含向量字段）。"""
    raw_date = str(date_text or "").strip()
    try:
        parsed_dt = datetime.strptime(raw_date, "%Y-%m-%d %H:%M")
    except ValueError as exc:
        raise ValueError("时间格式须为 YYYY-MM-DD HH:mm。") from exc

    ref_now = now or datetime.now()
    if parsed_dt > ref_now + timedelta(minutes=5):
        raise ValueError("谈话时间不能晚于当前时间 5 分钟以上。")

    method_text = str(method or "").strip()
    if not 1 <= len(method_text) <= _METHOD_MAX_LEN:
        raise ValueError(f"请填写谈话方式（1–{_METHOD_MAX_LEN} 个字符）。")

    content_text = str(content or "").strip()
    if not 1 <= len(content_text) <= _CONTENT_MAX_LEN:
        raise ValueError(f"请填写谈话内容（1–{_CONTENT_MAX_LEN} 个字符）。")

    clean_tags: list[str] = []
    for item in tags or ():
        name = str(item or "").strip()
        if not name:
            continue
        if name not in INTERVIEW_TAGS:
            raise ValueError(f"不支持的谈话主题：{name}")
        if name not in clean_tags:
            clean_tags.append(name)

    location_text = str(location or "").strip()
    participants_text = str(participants or "").strip()
    follow_up_text = str(follow_up or "").strip()
    for label, text in (
        ("地点", location_text),
        ("参与人", participants_text),
        ("后续跟进", follow_up_text),
    ):
        if len(text) > _META_MAX_LEN:
            raise ValueError(f"{label}最多 {_META_MAX_LEN} 个字符。")

    now_str = _stamp(ref_now)
    prev = previous or {}
    created_at = str(prev.get("created_at") or "") or now_str
    return {
        "id": str(entry_id or "").strip(),
        "date": parsed_dt.strftime("%Y-%m-%d %H:%M"),
        "method": method_text,
        "location": location_text,
        "participants": participants_text,
        "tags": clean_tags,
        "follow_up": follow_up_text,
        "content": content_text,
        "created_at": created_at,
        "updated_at": now_str,
    }


def filter_interviews(
    records: Iterable[dict[str, Any]],
    method: str = "",
    tag: str = "",
) -> list[dict[str, Any]]:
    """按方式与主题过滤谈话记录，并按时间倒序排列。"""
    method_filter = str(method or "").strip()
    tag_filter = str(tag or "").strip()
    matched: list[dict[str, Any]] = []
    for entry in records or ():
        if method_filter and str(entry.get("method") or "") != method_filter:
            continue
        if tag_filter and tag_filter not in (entry.get("tags") or ()):
            continue
        matched.append(entry)
    return sorted(matched, key=lambda row: str(row.get("date") or ""), reverse=True)


def interview_line(entry: dict[str, Any]) -> str:
    """格式化单条谈话记录的列表摘要，兼容缺字段的旧记录。"""
    date_text = str(entry.get("date") or "")
    method_text = str(entry.get("method") or "")
    tags = [str(t) for t in (entry.get("tags") or ()) if t]
    tag_part = f"[{'/'.join(tags)}]" if tags else ""
    body = " ".join(str(entry.get("content") or "").split())
    snippet = body[:60] + "…" if len(body) > 60 else body
    return "　".join(part for part in (date_text, method_text, tag_part, snippet) if part)


def apply_summary(
    record: dict[str, Any],
    text: str,
    now: datetime | None = None,
) -> bool:
    """提交人工总结；若内容变化则将旧版本归入历史（最多 5 条）。"""
    new_text = str(text or "").strip()
    current = str(record.get("summary") or "")
    if new_text == current:
        record.pop("summary_draft", None)
        return False

    if current:
        history = list(record.get("summary_history") or [])
        history.insert(0, {
            "text": current,
            "updated_at": str(record.get("summary_updated_at") or ""),
        })
        record["summary_history"] = history[:SUMMARY_HISTORY_LIMIT]

    record["summary"] = new_text
    record["summary_updated_at"] = _stamp(now)
    record.pop("summary_draft", None)
    return True


def save_summary_draft(
    record: dict[str, Any],
    text: str,
    now: datetime | None = None,
) -> bool:
    """保存或清除人工总结自动草稿。"""
    draft_text = str(text or "").strip()
    current = str(record.get("summary") or "")
    if draft_text == current:
        record.pop("summary_draft", None)
        return False
    record["summary_draft"] = {
        "text": draft_text,
        "saved_at": _stamp(now),
    }
    return True


def restore_summary(
    record: dict[str, Any],
    index: int,
    now: datetime | None = None,
) -> bool:
    """从历史版本列表恢复人工总结。"""
    history = list(record.get("summary_history") or [])
    if not 0 <= index < len(history):
        raise ValueError("所选历史版本不存在。")
    target = str(history[index].get("text") or "")
    return apply_summary(record, target, now)
