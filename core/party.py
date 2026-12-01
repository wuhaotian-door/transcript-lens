"""在加密学生主档中管理党员发展阶段。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable

from core.crypto_store import CryptoStore
from core.database import StudentStore, _bare_student_id

PARTY_STAGES: tuple[str, ...] = ("团员", "入党积极分子", "发展对象", "预备党员", "中共党员")
PARTY_UNMARKED = "未标记"
_STAGE_ORDER = {stage: index for index, stage in enumerate(PARTY_STAGES)}


@dataclass(frozen=True, repr=False)
class PartyMember:
    student_id: str
    name: str
    class_name: str
    stage: str
    note: str
    updated_at: str
    year: str = ""
    since: str = ""


def _validated_stage(stage: str) -> str:
    clean = stage.strip() if isinstance(stage, str) else ""
    if clean not in _STAGE_ORDER:
        expected = "、".join(PARTY_STAGES)
        raise ValueError(f"发展阶段须为以下之一：{expected}。")
    return clean


def _member(row: dict[str, Any]) -> PartyMember:
    return PartyMember(
        student_id=_bare_student_id(row["student_id"]),
        name=str(row.get("name") or ""),
        class_name=str(row.get("class_name") or ""),
        stage=str(row.get("party_stage") or ""),
        note=str(row.get("party_note") or ""),
        updated_at=str(row.get("updated_at") or ""),
        year=str(row.get("party_year") or ""),
        since=str(row.get("party_since") or ""),
    )


def load_party_roster(
    store: CryptoStore | None, username: str, *, stage: str | None = None
) -> list[PartyMember]:
    """读取在册且已标记的学生，依次按阶段、班级和学号排序。"""
    wanted = _validated_stage(stage) if stage is not None else None
    rows = StudentStore(store=store, username=username).rows(include_archived=False)
    members = []
    for row in rows:
        current = str(row.get("party_stage") or "")
        if current in _STAGE_ORDER and (wanted is None or current == wanted):
            members.append(_member(row))
    return sorted(members, key=lambda member: (_STAGE_ORDER[member.stage], member.class_name, member.student_id))


def set_party_stage(
    store: CryptoStore | None, username: str, sid: str, stage: str, note: str = "",
    *, year: str = "", since: str = "",
) -> PartyMember:
    """保存一个学生的发展阶段及其信息。"""
    return set_party_stage_bulk(store, username, (sid,), stage, note=note, year=year, since=since)[0]


def set_party_stage_bulk(
    store: CryptoStore | None, username: str, sids: Iterable[str], stage: str,
    *, note: str = "", year: str = "", since: str = "",
) -> list[PartyMember]:
    """整批保存发展阶段；任一学号不存在或字段非法时不落盘。"""
    clean_stage = _validated_stage(stage)
    rows, _ = StudentStore(store=store, username=username)._update_many(
        sids, party_stage=clean_stage, party_note=note, party_year=year, party_since=since,
    )
    return [_member(row) for row in rows]


def clear_party_stage(store: CryptoStore | None, username: str, sid: str) -> None:
    """清除一个学生的发展阶段及其信息。"""
    clear_party_stage_bulk(store, username, (sid,))


def clear_party_stage_bulk(store: CryptoStore | None, username: str, sids: Iterable[str]) -> int:
    """整批清除发展阶段及其信息，返回实际清除人数。"""
    _, cleared = StudentStore(store=store, username=username)._update_many(
        sids, party_stage="", party_note="", party_year="", party_since="",
    )
    return cleared


def party_year_options(today: date | None = None) -> tuple[str, ...]:
    """从当前学年起倒序返回最近八个学年，学年从九月开始。"""
    today = today or date.today()
    start = today.year - int(today.month < 9)
    return tuple(f"{year:04d}-{year + 1:04d}" for year in range(start, start - 8, -1))


def party_counts(store: CryptoStore | None, username: str) -> dict[str, int]:
    """返回五阶段及未标记人数，归档学生不计入。"""
    counts = dict.fromkeys((*PARTY_STAGES, PARTY_UNMARKED), 0)
    for row in StudentStore(store=store, username=username).rows(include_archived=False):
        stage = str(row.get("party_stage") or "")
        counts[stage if stage in _STAGE_ORDER else PARTY_UNMARKED] += 1
    return counts
