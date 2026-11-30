"""在加密学生主档中管理党员发展阶段。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.crypto_store import CryptoStore
from core.database import StudentStore, _bare_student_id
from core.user_store import ROSTER_WRITE_LOCK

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
    store: CryptoStore | None, username: str, sid: str, stage: str, note: str = ""
) -> PartyMember:
    """保存发展阶段和备注。沿用主档变更审计。"""
    clean_stage = _validated_stage(stage)
    with ROSTER_WRITE_LOCK:
        row = StudentStore(store=store, username=username).update(sid, party_stage=clean_stage, party_note=note)
    return _member(row)


def clear_party_stage(store: CryptoStore | None, username: str, sid: str) -> None:
    """清除发展标记和备注，保留学生主档。"""
    with ROSTER_WRITE_LOCK:
        StudentStore(store=store, username=username).update(sid, party_stage="", party_note="")


def party_counts(store: CryptoStore | None, username: str) -> dict[str, int]:
    """返回五阶段及未标记人数，归档学生不计入。"""
    counts = dict.fromkeys((*PARTY_STAGES, PARTY_UNMARKED), 0)
    for row in StudentStore(store=store, username=username).rows(include_archived=False):
        stage = str(row.get("party_stage") or "")
        counts[stage if stage in _STAGE_ORDER else PARTY_UNMARKED] += 1
    return counts
