"""党员发展阶段：旧版主档字段（只读兼容）与 v2.2.0 多支部单载荷存储。

两条路径并存：

* 不传 ``branch_id``（默认 ``None``）：沿用学生主档上的 ``party_stage`` 等字段，
  保持旧调用方与旧单测不变；B3 迁入完成后这条路径只作只读兼容。
* 传入 ``branch_id``：读写 ``party_branches.json.enc`` 这一份应用级加密载荷，
  全部支部定义与各支部成员都在里面，数据严格按 ``branch_id`` 隔离。

★ 写入一律在 ``ROSTER_WRITE_LOCK`` 内先 ``strict=True`` 读取并校验结构：已有文件
  解不开或结构不对就抛 :class:`StoreCorruptError`，绝不当作空库覆写。
★ 无效 ``branch_id`` 抛 :class:`PartyBranchNotFoundError`；有效支部但没人时返回空列表。
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable

from core.crypto_store import CryptoError, CryptoStore, StoreCorruptError, app_salt_path, load_encrypted
from core.database import (
    OP_STUDENT_EDIT,
    GradeAuditLog,
    StudentStore,
    _bare_student_id,
    _clean_text,
    _student_id_of,
    _student_optional_value,
)
from core.user_store import ROSTER_WRITE_LOCK, STAMP_KEY, load_user_json, save_user_json, user_file

PARTY_STAGES: tuple[str, ...] = ("团员", "入党积极分子", "发展对象", "预备党员", "中共党员")
PARTY_UNMARKED = "未标记"
_STAGE_ORDER = {stage: index for index, stage in enumerate(PARTY_STAGES)}

#: 多支部单载荷文件名（应用级加密）
PARTY_BRANCHES_FILE = "party_branches.json.enc"
#: 载荷结构版本
PARTY_BRANCHES_SCHEMA = 1
#: 支部名称与上级路径的长度上限
_NAME_LIMIT = 120
_ORG_PATH_LIMIT = 600
_BRANCH_ID_RE = re.compile(r"pb_[0-9a-f]{16}(?:_[0-9]{1,4})?")
_MEMBER_TEXT_FIELDS = ("note", "year", "since", "updated_at")


class PartyBranchNotFoundError(KeyError):
    """传入的 ``branch_id`` 不存在（与「有效支部但名册为空」严格区分）。"""

    def __init__(self, branch_id: Any) -> None:
        super().__init__(branch_id)
        self.branch_id = branch_id

    def __str__(self) -> str:
        return f"党支部不存在：{self.branch_id!s}"


class PartyLegacyReadOnlyError(RuntimeError):
    """旧版党建数据已完成迁入后，拒绝继续通过旧接口（``branch_id=None``）改写主档。"""


class PartyMemberConflictError(ValueError):
    """批量写入在锁内复核时发现目标学生冲突，整批零落盘。

    ``conflict_student_ids`` 是全部冲突学生的裸学号元组（按输入顺序、已去重），
    与界面勾选口径一致；``existing_student_ids`` 是当前支部名册中已存在的学号，
    ``archived_student_ids`` 是主档中已归档的学号。继承 :class:`ValueError`
    以兼容既有按 ``ValueError`` 捕获的调用方。
    """

    def __init__(
        self,
        conflict_student_ids: Iterable[str],
        *,
        existing_student_ids: Iterable[str] = (),
        archived_student_ids: Iterable[str] = (),
        branch_id: str = "",
        message: str = "",
    ) -> None:
        self.conflict_student_ids = tuple(dict.fromkeys(str(sid) for sid in conflict_student_ids))
        self.existing_student_ids = tuple(dict.fromkeys(str(sid) for sid in existing_student_ids))
        self.archived_student_ids = tuple(dict.fromkeys(str(sid) for sid in archived_student_ids))
        self.branch_id = branch_id or ""
        if not message:
            reasons = []
            if self.existing_student_ids:
                reasons.append(f"已在当前支部：{'、'.join(self.existing_student_ids)}")
            if self.archived_student_ids:
                reasons.append(f"已归档：{'、'.join(self.archived_student_ids)}")
            suffix = f"（{'；'.join(reasons)}）" if reasons else ""
            message = f"目标学生存在冲突{suffix}，整批未写入。"
        super().__init__(message)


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
    branch_id: str = ""


@dataclass(frozen=True)
class PartyBranch:
    """一个可导航的末级党支部及其各阶段人数。"""

    branch_id: str
    name: str
    org_path: str
    parent_org: str = ""
    stage_counts: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class LegacyPartyRecord:
    """旧版主档中待迁入党支部的一条党建记录。

    ``legacy_pending_records`` 返回的列表与 ``PartyWorkspace.legacy_count`` 以及
    实际迁移逻辑共用同一个选取函数，保证「提示条数 == 可查看的待迁入条目数」。
    归档学生（``archived=True``）与缺少学号的旧记录（``missing_sid=True``）同样
    出现在列表里并带标记，不再只计数却不展示。
    """

    key: str
    student_id: str
    name: str
    class_name: str
    stage: str
    note: str = ""
    year: str = ""
    since: str = ""
    updated_at: str = ""
    archived: bool = False
    missing_sid: bool = False

    @property
    def migratable(self) -> bool:
        """能否直接迁入支部（缺少学号的记录须先补齐学号）。"""
        return not self.missing_sid


@dataclass(frozen=True)
class PartyWorkspace:
    """党建页一次性读取的总览。``branches`` 为空时前端切到空状态页。"""

    branches: tuple[PartyBranch, ...]
    has_legacy_data: bool
    legacy_count: int
    legacy_missing_sid_count: int = 0
    legacy_records: tuple[LegacyPartyRecord, ...] = ()


@dataclass(frozen=True)
class PartyMembership:
    """某个学生在一个支部里的阶段信息（档案悬浮提示与学生抬头共用）。"""

    branch_id: str
    branch_name: str
    org_path: str
    stage: str
    year: str
    since: str


@dataclass(frozen=True)
class PartyOrgNode:
    """党建多级组织树节点（基于 ``org_path`` 包含关系构建）。

    * 纯上级分组节点：``branch`` 为 ``None``，前端只用于展开/收起，不可选中。
    * 真实支部节点：``branch`` 为对应的 :class:`PartyBranch`，可选；若其同时挂载下级支部，
      ``children`` 非空。
    """

    key: str
    name: str
    full_path: str
    depth: int
    parent_key: str = ""
    branch: PartyBranch | None = None
    marked_count: int = 0
    branch_count: int = 0
    children: tuple[PartyOrgNode, ...] = ()

    @property
    def is_branch(self) -> bool:
        return self.branch is not None

    @property
    def is_group_only(self) -> bool:
        return self.branch is None

    @property
    def has_children(self) -> bool:
        return bool(self.children)

    @property
    def branch_id(self) -> str:
        return self.branch.branch_id if self.branch is not None else ""


@dataclass(frozen=True)
class PartyBranchMigrationResult:
    """批量建支部与可选历史数据迁入的原子提交结果。"""

    branch_ids: tuple[str, ...]
    created_branch_ids: tuple[str, ...]
    migrated_branch_id: str = ""
    migrated_count: int = 0
    skipped_existing_count: int = 0
    already_migrated: bool = False
    skipped_missing_sid_count: int = 0
    legacy_completed: bool = False
    notice: str = ""


# ---------------------------------------------------------------------------
# 通用校验
# ---------------------------------------------------------------------------

def _validated_stage(stage: str) -> str:
    clean = stage.strip() if isinstance(stage, str) else ""
    if clean not in _STAGE_ORDER:
        expected = "、".join(PARTY_STAGES)
        raise ValueError(f"发展阶段须为以下之一：{expected}。")
    return clean


def _empty_counts() -> dict[str, int]:
    return dict.fromkeys((*PARTY_STAGES, PARTY_UNMARKED), 0)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _sid_keys(sids: Iterable[str]) -> list[str]:
    """按输入顺序去重的 ``sid:`` 键；拒绝单个字符串与没有学号的键。"""
    if isinstance(sids, str):
        raise TypeError("批量修改须传入学号序列。")
    keys = list(dict.fromkeys(_student_id_of(sid) for sid in sids))
    for key in keys:
        if not key.startswith("sid:") or not key[4:].strip():
            raise ValueError("党建名册只接受带学号的学生。")
    return keys


# ---------------------------------------------------------------------------
# 旧版主档字段路径（branch_id=None）
# ---------------------------------------------------------------------------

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


def _legacy_roster(store: CryptoStore | None, username: str, wanted: str | None) -> list[PartyMember]:
    rows = StudentStore(store=store, username=username).rows(include_archived=False)
    members = []
    for row in rows:
        current = str(row.get("party_stage") or "")
        if current in _STAGE_ORDER and (wanted is None or current == wanted):
            members.append(_member(row))
    return sorted(members, key=lambda member: (_STAGE_ORDER[member.stage], member.class_name, member.student_id))


# ---------------------------------------------------------------------------
# 多支部单载荷：读取与结构校验
# ---------------------------------------------------------------------------

def _name_key(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split()).casefold()


def _branch_identity(org_path: str, name: str) -> tuple[str, str]:
    return _name_key(org_path), _name_key(name)


def _new_branch_id(org_path: str, name: str, taken: set[str]) -> str:
    digest = hashlib.sha256("\x1f".join(_branch_identity(org_path, name)).encode("utf-8")).hexdigest()
    base = f"pb_{digest[:16]}"
    candidate, suffix = base, 1
    while candidate in taken:
        suffix += 1
        candidate = f"{base}_{suffix}"
    return candidate


def _empty_payload() -> dict[str, Any]:
    return {
        "schema": PARTY_BRANCHES_SCHEMA,
        "branches": {},
        "members": {},
        "legacy_migrated": False,
        "legacy_migration_started": False,
        "migrated_legacy_keys": [],
    }


def _corrupt(detail: str) -> StoreCorruptError:
    return StoreCorruptError(f"党建支部数据结构无法识别（{detail}），已停止读写以免覆盖原数据。")


def _validated_payload(payload: Any) -> dict[str, Any]:
    """校验整份载荷；任何一处不对都抛 :class:`StoreCorruptError`。返回规范化副本。"""
    if not isinstance(payload, dict):
        raise _corrupt("顶层不是对象")
    schema = payload.get("schema")
    if type(schema) is not int or schema != PARTY_BRANCHES_SCHEMA:
        raise _corrupt("结构版本不受支持")
    branches = payload.get("branches")
    members = payload.get("members")
    migrated = payload.get("legacy_migrated")
    if not isinstance(branches, dict) or not isinstance(members, dict) or not isinstance(migrated, bool):
        raise _corrupt("缺少支部、名册或迁入标记")
    clean_branches: dict[str, dict[str, str]] = {}
    identities: set[tuple[str, str]] = set()
    for branch_id, record in branches.items():
        if not isinstance(branch_id, str) or not _BRANCH_ID_RE.fullmatch(branch_id):
            raise _corrupt("支部编号非法")
        if not isinstance(record, dict) or record.get("branch_id") != branch_id:
            raise _corrupt("支部记录不完整")
        name, org_path = record.get("name"), record.get("org_path")
        parent_org = record.get("parent_org", "")
        created_at = record.get("created_at", "")
        if not all(isinstance(value, str) for value in (name, org_path, parent_org, created_at)):
            raise _corrupt("支部字段类型错误")
        if not name.strip():
            raise _corrupt("支部名称为空")
        identity = _branch_identity(org_path, name)
        if identity in identities:
            raise _corrupt("同一上级下支部重复")
        identities.add(identity)
        clean_branches[branch_id] = {
            "branch_id": branch_id, "name": name, "org_path": org_path,
            "parent_org": parent_org, "created_at": created_at,
        }
    clean_members: dict[str, dict[str, dict[str, str]]] = {}
    for branch_id, roster in members.items():
        if branch_id not in clean_branches:
            raise _corrupt("名册指向不存在的支部")
        if not isinstance(roster, dict):
            raise _corrupt("支部名册不是对象")
        clean_roster: dict[str, dict[str, str]] = {}
        for key, entry in roster.items():
            if not isinstance(key, str) or not key.startswith("sid:") or not key[4:].strip():
                raise _corrupt("名册学号非法")
            stage = entry.get("stage") if isinstance(entry, dict) else None
            if not isinstance(stage, str) or stage not in _STAGE_ORDER:
                raise _corrupt("名册阶段非法")
            if not all(isinstance(entry.get(name, ""), str) for name in _MEMBER_TEXT_FIELDS):
                raise _corrupt("名册字段类型错误")
            clean_roster[key] = {"stage": entry["stage"],
                                 **{name: entry.get(name, "") for name in _MEMBER_TEXT_FIELDS}}
        clean_members[branch_id] = clean_roster
    for branch_id in clean_branches:
        clean_members.setdefault(branch_id, {})
    raw_migrated_keys = payload.get("migrated_legacy_keys", [])
    if not isinstance(raw_migrated_keys, list):
        raise _corrupt("已迁入历史学号列表类型错误")
    clean_migrated_keys: list[str] = []
    seen_migrated_keys: set[str] = set()
    for key in raw_migrated_keys:
        if not isinstance(key, str) or not key.startswith("sid:") or not key[4:].strip():
            raise _corrupt("已迁入历史学号非法")
        if key not in seen_migrated_keys:
            seen_migrated_keys.add(key)
            clean_migrated_keys.append(key)
    raw_started = payload.get("legacy_migration_started")
    if raw_started is None:
        started = bool(migrated or clean_migrated_keys)
    elif isinstance(raw_started, bool):
        started = raw_started or migrated or bool(clean_migrated_keys)
    else:
        raise _corrupt("迁入启动标记类型错误")
    return {
        "schema": PARTY_BRANCHES_SCHEMA,
        "branches": clean_branches,
        "members": clean_members,
        "legacy_migrated": migrated,
        "legacy_migration_started": started,
        "migrated_legacy_keys": clean_migrated_keys,
    }


def _read_branch_file(store: CryptoStore, path: Path, base: Path) -> dict[str, Any]:
    if (path.is_symlink() or path.is_junction() or base.is_symlink() or base.is_junction()
            or path.resolve() != base.resolve() / PARTY_BRANCHES_FILE):
        raise CryptoError("党建支部数据路径存在重定向。")
    if not app_salt_path(store.root).is_file():
        raise CryptoError("本地加密盐缺失，无法读取党建支部数据。")
    payload = load_encrypted(path, root=store.root)
    if isinstance(payload, dict):
        payload = {key: value for key, value in payload.items() if key != STAMP_KEY}
    return _validated_payload(payload)


def _rewrite_party_students(
    payload: dict[str, Any],
    student_ids: set[str],
    *,
    new_id: str | None = None,
) -> dict[str, Any]:
    """学号更正或彻底删除时重写各支部名册与已迁入去重键，保留其余支部与迁入状态。"""
    validated = _validated_payload(payload)
    if not student_ids:
        return validated
    old_id = next(iter(student_ids)) if new_id is not None else None
    new_members: dict[str, dict[str, dict[str, str]]] = {}
    for branch_id, roster in validated["members"].items():
        if new_id is not None and old_id is not None:
            if old_id in roster and new_id in roster:
                raise CryptoError("新学号下已有党支部记录，无法合并。")
            new_members[branch_id] = {
                (new_id if key == old_id else key): dict(entry)
                for key, entry in roster.items()
            }
        else:
            new_members[branch_id] = {
                key: dict(entry)
                for key, entry in roster.items()
                if key not in student_ids
            }
    if new_id is not None and old_id is not None:
        rekeyed_legacy: list[str] = []
        seen: set[str] = set()
        for key in validated["migrated_legacy_keys"]:
            mapped = new_id if key == old_id else key
            if mapped not in seen:
                seen.add(mapped)
                rekeyed_legacy.append(mapped)
    else:
        rekeyed_legacy = [key for key in validated["migrated_legacy_keys"] if key not in student_ids]
    if new_members == validated["members"] and rekeyed_legacy == validated["migrated_legacy_keys"]:
        return validated
    return {
        **validated,
        "members": new_members,
        "migrated_legacy_keys": rekeyed_legacy,
    }


def _stage_party_rekey(
    store: CryptoStore,
    base: Path,
    old_id: str,
    new_id: str,
) -> tuple[Path, bytes, dict[str, Any]] | None:
    """为学号更正事务预演党建支部载荷变更（未变更返回 ``None``）。"""
    path = base / PARTY_BRANCHES_FILE
    if not path.exists() and not path.is_symlink():
        return None
    before = _read_branch_file(store, path, base)
    after = _rewrite_party_students(before, {old_id}, new_id=new_id)
    return (path, path.read_bytes(), after) if after != before else None


def _stage_party_purge(
    store: CryptoStore,
    base: Path,
    student_ids: set[str],
) -> tuple[Path, bytes, dict[str, Any]] | None:
    """为删档/删班事务预演党建支部载荷清理（未变更返回 ``None``）。"""
    if not student_ids:
        return None
    path = base / PARTY_BRANCHES_FILE
    if not path.exists() and not path.is_symlink():
        return None
    before = _read_branch_file(store, path, base)
    after = _rewrite_party_students(before, student_ids)
    return (path, path.read_bytes(), after) if after != before else None


def _read_branch_payload(store: CryptoStore | None, username: str) -> dict[str, Any]:
    """严格读取单载荷：文件不存在才算空库，已存在但读不出或结构不对一律抛错。"""
    store = store if store is not None else CryptoStore()
    path = user_file(store, username, PARTY_BRANCHES_FILE)
    if path is None or not path.exists():
        return _empty_payload()
    payload = load_user_json(store, username, PARTY_BRANCHES_FILE, None, strict=True)
    if isinstance(payload, dict):
        payload = {key: value for key, value in payload.items() if key != STAMP_KEY}
    return _validated_payload(payload)


def _write_branch_payload(store: CryptoStore | None, username: str, payload: dict[str, Any]) -> None:
    store = store if store is not None else CryptoStore()
    save_user_json(store, username, PARTY_BRANCHES_FILE, _validated_payload(payload))


def _branch_or_raise(payload: dict[str, Any], branch_id: Any) -> dict[str, str]:
    record = payload["branches"].get(branch_id) if isinstance(branch_id, str) else None
    if record is None:
        raise PartyBranchNotFoundError(branch_id)
    return record


def _active_rows(store: CryptoStore | None, username: str) -> dict[str, dict[str, Any]]:
    rows = StudentStore(store=store, username=username).rows(include_archived=False, recover=False)
    return {_student_id_of(row.get("student_id")): row for row in rows}


def _branch_counts(roster: dict[str, dict[str, str]], active: dict[str, dict[str, Any]]) -> dict[str, int]:
    counts = _empty_counts()
    for key in active:
        entry = roster.get(key)
        counts[entry["stage"] if entry is not None else PARTY_UNMARKED] += 1
    return counts


def _branch_member(key: str, entry: dict[str, str], row: dict[str, Any], branch_id: str) -> PartyMember:
    return PartyMember(
        student_id=_bare_student_id(key),
        name=str(row.get("name") or ""),
        class_name=str(row.get("class_name") or ""),
        stage=entry["stage"],
        note=entry.get("note", ""),
        updated_at=entry.get("updated_at", ""),
        year=entry.get("year", ""),
        since=entry.get("since", ""),
        branch_id=branch_id,
    )


def _legacy_pending_records(
    store: CryptoStore | None,
    username: str,
    migrated_keys: set[str],
) -> list[LegacyPartyRecord]:
    """旧版主档中尚未迁入的党建记录**唯一真源**（含归档学生）。

    * 只读主档（``recover=False``，不触发导入日志恢复），且按 ``strict=True`` 读取，
      与迁入写入路径完全一致，避免「统计时算 1 条、迁入时 0 条」的口径漂移；
    * 缺少学号（``name:`` 键）的记录同样保留在列表里并标记 ``missing_sid``，
      保证数量与弹窗可见条目一致；
    * 已处理过的 ``sid:`` 键（``migrated_keys``）不再计入，防止重复提示/复活。
    """
    rows = StudentStore(store=store, username=username).all_rows(strict=True, recover=False)
    records: list[LegacyPartyRecord] = []
    for row in rows:
        stage = str(row.get("party_stage") or "")
        if stage not in _STAGE_ORDER:
            continue
        key = _student_id_of(row.get("student_id"))
        valid_sid = key.startswith("sid:") and bool(key[4:].strip())
        if valid_sid and key in migrated_keys:
            continue
        records.append(
            LegacyPartyRecord(
                key=key,
                student_id=_bare_student_id(key) if valid_sid else "",
                name=str(row.get("name") or ""),
                class_name=str(row.get("class_name") or ""),
                stage=stage,
                note=str(row.get("party_note") or ""),
                year=str(row.get("party_year") or ""),
                since=str(row.get("party_since") or ""),
                updated_at=str(row.get("updated_at") or ""),
                archived=bool(row.get("archived")),
                missing_sid=not valid_sid,
            )
        )
    records.sort(
        key=lambda record: (
            _STAGE_ORDER[record.stage],
            record.class_name,
            record.student_id,
            record.name,
            record.key,
        )
    )
    return records


def legacy_pending_records(
    store: CryptoStore | None, username: str
) -> tuple[LegacyPartyRecord, ...]:
    """只读返回旧版主档中待迁入党支部的记录列表（与提示条数同源）。

    旧版迁入全部完成后返回空元组；``load_party_workspace`` 的
    ``legacy_records`` / ``legacy_count`` / ``legacy_missing_sid_count`` 均由本函数
    的结果推导，调用方据此展示待迁入明细即可保证「提示条数 == 可见条数」。
    """
    payload = _read_branch_payload(store, username)
    if payload["legacy_migrated"]:
        return ()
    return tuple(_legacy_pending_records(store, username, set(payload["migrated_legacy_keys"])))


def _legacy_stats(
    store: CryptoStore | None,
    username: str,
    migrated_keys: set[str],
) -> tuple[int, int]:
    """统计尚未迁入的旧主档党建记录总数，以及其中缺少学号的记录数。"""
    records = _legacy_pending_records(store, username, migrated_keys)
    return len(records), sum(1 for record in records if record.missing_sid)


def _ensure_legacy_writable(store: CryptoStore | None, username: str) -> None:
    """在互斥锁内检查迁入标记；首次成功迁入后即拒绝旧接口改写主档。"""
    payload = _read_branch_payload(store, username)
    if payload["legacy_migrated"] or payload["legacy_migration_started"] or payload.get("migrated_legacy_keys"):
        raise PartyLegacyReadOnlyError(
            "旧版党建记录已迁入党支部工作区，旧字段仅保留只读兼容，请指定 branch_id 在对应党支部中修改。"
        )


def _draft_temp_id(spec: Any) -> str:
    raw = spec.get("temp_id", "") if isinstance(spec, dict) else getattr(spec, "temp_id", "")
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise ValueError("待建支部临时编号必须为字符串。")
    return raw.strip()


def _migrate_legacy_into_branch(
    store: CryptoStore | None,
    username: str,
    payload: dict[str, Any],
    branch_id: str,
    stamp: str,
) -> tuple[list[str], int, int]:
    """把旧主档中的有效 ``party_stage``（含归档学生）迁入指定支部，不覆盖已有成员。

    * 显式关闭主档的导入日志自动恢复（``recover=False``），保证迁入过程严格只读主档。
    * 缺少学号（如 ``name:`` 键）的旧记录无法进入支部名册，计入 ``skipped_missing_sid``，
      并保留 ``legacy_migrated=False`` 以便补齐学号后继续迁入；已处理过的 ``sid:`` 键记录到
      ``migrated_legacy_keys``，防止后续补迁时重复迁入或复活已删除成员。
    """
    roster = payload["members"][branch_id]
    processed_keys: list[str] = list(payload.get("migrated_legacy_keys", []))
    processed_set = set(processed_keys)
    migrated_keys: list[str] = []
    skipped_existing = 0
    skipped_missing_sid = 0
    # 与 load_party_workspace / legacy_pending_records 共用同一选取口径
    for record in _legacy_pending_records(store, username, processed_set):
        if record.missing_sid:
            skipped_missing_sid += 1
            continue
        key = record.key
        if key in roster:
            skipped_existing += 1
            processed_set.add(key)
            processed_keys.append(key)
            continue
        roster[key] = {
            "stage": record.stage,
            "note": _clean_text(record.note),
            "year": _clean_text(record.year),
            "since": _clean_text(record.since),
            "updated_at": _clean_text(record.updated_at) or stamp,
        }
        migrated_keys.append(key)
        processed_set.add(key)
        processed_keys.append(key)
    payload["migrated_legacy_keys"] = processed_keys
    if migrated_keys or skipped_existing > 0 or skipped_missing_sid == 0:
        payload["legacy_migration_started"] = True
    if skipped_missing_sid == 0:
        payload["legacy_migrated"] = True
    return migrated_keys, skipped_existing, skipped_missing_sid


# ---------------------------------------------------------------------------
# 多支部：建支部（B3 的批量建支部与历史迁入在此基础上实现）
# ---------------------------------------------------------------------------

def _clean_branch_fields(name: Any, org_path: Any, parent_org: Any) -> tuple[str, str, str]:
    clean_name = _clean_text(name)
    clean_path = _clean_text(org_path)
    clean_parent = _clean_text(parent_org)
    if not clean_name:
        raise ValueError("支部名称不能为空。")
    if len(clean_name) > _NAME_LIMIT or len(clean_path) > _ORG_PATH_LIMIT or len(clean_parent) > _NAME_LIMIT:
        raise ValueError("支部名称或上级组织过长。")
    return clean_name, clean_path, clean_parent


def _add_branches(payload: dict[str, Any], specs: Iterable[Any]) -> list[str]:
    """把支部加进载荷（原地修改）；同一 ``(org_path, name)`` 复用已有编号。"""
    existing = {_branch_identity(record["org_path"], record["name"]): branch_id
                for branch_id, record in payload["branches"].items()}
    stamp = _now()
    ids = []
    for spec in specs:
        if isinstance(spec, dict):
            fields = (spec.get("name"), spec.get("org_path", ""), spec.get("parent_org", ""))
        else:
            fields = (getattr(spec, "name", None), getattr(spec, "org_path", ""), getattr(spec, "parent_org", ""))
        name, org_path, parent_org = _clean_branch_fields(*fields)
        identity = _branch_identity(org_path, name)
        branch_id = existing.get(identity)
        if branch_id is None:
            branch_id = _new_branch_id(org_path, name, set(payload["branches"]))
            payload["branches"][branch_id] = {
                "branch_id": branch_id, "name": name, "org_path": org_path,
                "parent_org": parent_org, "created_at": stamp,
            }
            payload["members"][branch_id] = {}
            existing[identity] = branch_id
        ids.append(branch_id)
    return ids


def create_party_branches(store: CryptoStore | None, username: str, specs: Iterable[Any]) -> list[str]:
    """批量建支部（单次锁内写入），按输入顺序返回 ``branch_id``。

    ``specs`` 每项为带 ``name`` / ``org_path`` / ``parent_org`` 的对象或字典
    （如已确认的 ``BranchDraft``）。同一上级下同名支部复用原编号，不重复创建；
    不同上级下同名支部各自分配独立且不可变的编号。任一项非法时整批不落盘。
    """
    specs = list(specs)
    with ROSTER_WRITE_LOCK:
        payload = _read_branch_payload(store, username)
        before = set(payload["branches"])
        ids = _add_branches(payload, specs)
        if set(payload["branches"]) != before:
            _write_branch_payload(store, username, payload)
    return ids


def create_branches_and_migrate(
    store: CryptoStore | None,
    username: str,
    confirmed_drafts: Iterable[Any],
    migrate_to_branch_id: str = "",
) -> PartyBranchMigrationResult:
    """批量建支部与可选旧 ``party_stage`` 一次性迁入，在互斥锁内单次原子落盘。

    * ``migrate_to_branch_id`` 可传入新确认草稿的 ``temp_id`` 或已有支部的
      ``branch_id``；空串表示仅建支部、暂不迁入。
    * 任意草稿非法、目标支部无效、主档或单载荷损坏、或写盘失败均抛异常且不改旧态。
    * 已完成迁入（``legacy_migrated=True``）后再次调用不会重复迁入；旧主档字段
      全程保持只读不变。
    """
    if isinstance(confirmed_drafts, (str, bytes)):
        raise TypeError("confirmed_drafts 须为支部草稿序列。")
    if not isinstance(migrate_to_branch_id, str):
        raise ValueError("迁入目标支部编号必须为字符串。")
    drafts = list(confirmed_drafts)
    target = migrate_to_branch_id.strip()

    temp_ids: list[str] = []
    seen_temp_ids: set[str] = set()
    for draft in drafts:
        temp_id = _draft_temp_id(draft)
        if temp_id:
            if temp_id in seen_temp_ids:
                raise ValueError(f"待建支部临时编号重复：{temp_id}")
            seen_temp_ids.add(temp_id)
        temp_ids.append(temp_id)

    with ROSTER_WRITE_LOCK:
        payload = _read_branch_payload(store, username)
        before_branches = set(payload["branches"])
        before_migrated_keys = list(payload["migrated_legacy_keys"])
        before_migration_started = bool(payload["legacy_migration_started"])
        already_migrated = bool(payload["legacy_migrated"])
        stamp = _now()

        ids = _add_branches(payload, drafts)
        created_ids = tuple(branch_id for branch_id in dict.fromkeys(ids) if branch_id not in before_branches)
        temp_to_branch = {
            temp_id: branch_id
            for temp_id, branch_id in zip(temp_ids, ids)
            if temp_id
        }

        resolved_target = ""
        if target:
            resolved_target = temp_to_branch.get(target, "")
            if not resolved_target and target in payload["branches"]:
                resolved_target = target
            if not resolved_target:
                raise PartyBranchNotFoundError(target)

        migrated_branch_id = ""
        migrated_keys: list[str] = []
        skipped_existing = 0
        skipped_missing_sid = 0
        if resolved_target and not already_migrated:
            migrated_keys, skipped_existing, skipped_missing_sid = _migrate_legacy_into_branch(
                store, username, payload, resolved_target, stamp,
            )
            migrated_branch_id = resolved_target

        dirty = (
            bool(created_ids)
            or bool(migrated_keys)
            or (payload["migrated_legacy_keys"] != before_migrated_keys)
            or (bool(payload["legacy_migration_started"]) != before_migration_started)
            or (bool(payload["legacy_migrated"]) != already_migrated)
        )
        if dirty:
            _write_branch_payload(store, username, payload)
            if migrated_keys:
                _audit(store, username, migrated_keys)

    notice = (
        f"尚有 {skipped_missing_sid} 条历史党建记录缺少学号，请先在学生档案中补齐学号后再继续迁入。"
        if skipped_missing_sid > 0
        else ""
    )
    return PartyBranchMigrationResult(
        branch_ids=tuple(ids),
        created_branch_ids=created_ids,
        migrated_branch_id=migrated_branch_id,
        migrated_count=len(migrated_keys),
        skipped_existing_count=skipped_existing,
        already_migrated=already_migrated,
        skipped_missing_sid_count=skipped_missing_sid,
        legacy_completed=bool(payload["legacy_migrated"]),
        notice=notice,
    )


# ---------------------------------------------------------------------------
# 冻结的读接口
# ---------------------------------------------------------------------------

def load_party_workspace(store: CryptoStore | None, username: str) -> PartyWorkspace:
    """一次只读返回全部支部与各阶段人数，以及旧版主档数据是否待迁入。"""
    payload = _read_branch_payload(store, username)
    active = _active_rows(store, username)
    branches = tuple(
        PartyBranch(
            branch_id=branch_id, name=record["name"], org_path=record["org_path"],
            parent_org=record["parent_org"],
            stage_counts=_branch_counts(payload["members"][branch_id], active),
        )
        for branch_id, record in payload["branches"].items()  # 按建支部顺序（即粘贴顺序）
    )
    records: list[LegacyPartyRecord] = []
    if not payload["legacy_migrated"]:
        records = _legacy_pending_records(store, username, set(payload["migrated_legacy_keys"]))
    return PartyWorkspace(
        branches=branches,
        has_legacy_data=bool(records),
        legacy_count=len(records),
        legacy_missing_sid_count=sum(1 for record in records if record.missing_sid),
        legacy_records=tuple(records),
    )


def load_party_roster(
    store: CryptoStore | None, username: str, *, stage: str | None = None, branch_id: str | None = None,
) -> list[PartyMember]:
    """读取在册且已标记的学生，依次按阶段、班级和学号排序。

    传 ``branch_id`` 时只读该支部；支部不存在抛 :class:`PartyBranchNotFoundError`。
    """
    wanted = _validated_stage(stage) if stage is not None else None
    if branch_id is None:
        return _legacy_roster(store, username, wanted)
    payload = _read_branch_payload(store, username)
    _branch_or_raise(payload, branch_id)
    active = _active_rows(store, username)
    members = [
        _branch_member(key, entry, active[key], branch_id)
        for key, entry in payload["members"][branch_id].items()
        if key in active and (wanted is None or entry["stage"] == wanted)
    ]
    return sorted(members, key=lambda member: (_STAGE_ORDER[member.stage], member.class_name, member.student_id))


def party_counts(store: CryptoStore | None, username: str, *, branch_id: str | None = None) -> dict[str, int]:
    """返回五阶段及未标记人数，归档学生不计入；传 ``branch_id`` 时按该支部统计。"""
    if branch_id is None:
        counts = _empty_counts()
        for row in StudentStore(store=store, username=username).rows(include_archived=False):
            stage = str(row.get("party_stage") or "")
            counts[stage if stage in _STAGE_ORDER else PARTY_UNMARKED] += 1
        return counts
    payload = _read_branch_payload(store, username)
    _branch_or_raise(payload, branch_id)
    return _branch_counts(payload["members"][branch_id], _active_rows(store, username))


def student_party_memberships(store: CryptoStore | None, username: str, sid: str) -> list[PartyMembership]:
    """该学生在全部支部中的阶段信息，顺序与支部导航一致（建支部顺序）。"""
    key = _student_id_of(sid)
    if not key.startswith("sid:"):
        return []
    payload = _read_branch_payload(store, username)
    found = []
    for branch_id, record in payload["branches"].items():
        entry = payload["members"][branch_id].get(key)
        if entry is not None:
            found.append(PartyMembership(
                branch_id=branch_id, branch_name=record["name"], org_path=record["org_path"],
                stage=entry["stage"], year=entry.get("year", ""), since=entry.get("since", ""),
            ))
    return found


# ---------------------------------------------------------------------------
# 冻结的写接口
# ---------------------------------------------------------------------------

def set_party_stage(
    store: CryptoStore | None, username: str, sid: str, stage: str, note: str = "",
    *, year: str = "", since: str = "", branch_id: str | None = None,
) -> PartyMember:
    """保存一个学生的发展阶段及其信息。"""
    return set_party_stage_bulk(
        store, username, (sid,), stage, note=note, year=year, since=since, branch_id=branch_id,
    )[0]


def set_party_stage_bulk(
    store: CryptoStore | None, username: str, sids: Iterable[str], stage: str,
    *, note: str = "", year: str = "", since: str = "", branch_id: str | None = None,
    reject_existing: bool = False, require_active: bool = False,
) -> list[PartyMember]:
    """整批保存发展阶段；任一学号不存在、支部无效或字段非法时不落盘。

    ``reject_existing=True`` / ``require_active=True`` 仅用于指定 ``branch_id`` 的支部名册
    写入：在 ``ROSTER_WRITE_LOCK`` 临界区内、落盘前以同一次严格主档读取原子完成
    「目标学生非归档」与「当前支部名册中尚不存在」复核，任一冲突即整批零落盘并抛
    :class:`PartyMemberConflictError`，避免界面预检与写入之间的覆盖窗口。旧版主档字段
    路径（``branch_id=None``）不支持这两项约束，传入即抛 :class:`ValueError`。
    """
    if branch_id is None and (reject_existing or require_active):
        raise ValueError("reject_existing / require_active 仅支持指定 branch_id 的党支部名册写入。")
    clean_stage = _validated_stage(stage)
    if branch_id is None:
        with ROSTER_WRITE_LOCK:
            _ensure_legacy_writable(store, username)
            rows, _ = StudentStore(store=store, username=username)._update_many(
                sids, party_stage=clean_stage, party_note=note, party_year=year, party_since=since,
            )
        return [_member(row) for row in rows]
    keys = _sid_keys(sids)
    fields = {
        "note": _clean_text(note),
        "year": _student_optional_value("party_year", year),
        "since": _student_optional_value("party_since", since),
    }
    with ROSTER_WRITE_LOCK:
        payload = _read_branch_payload(store, username)
        _branch_or_raise(payload, branch_id)
        if not keys:
            return []
        roster_rows = _require_students(store, username, keys)
        roster = payload["members"][branch_id]
        _reject_bulk_conflicts(
            roster_rows, keys, roster,
            branch_id=branch_id, reject_existing=reject_existing, require_active=require_active,
        )
        stamp = _now()
        changed = []
        for key in keys:
            entry = {"stage": clean_stage, **fields}
            current = roster.get(key)
            if current is None or {name: current.get(name, "") for name in entry} != entry:
                roster[key] = {**entry, "updated_at": stamp}
                changed.append(key)
        if changed:
            _write_branch_payload(store, username, payload)
            _audit(store, username, changed)
        return [_branch_member(key, roster[key], roster_rows[key], branch_id) for key in keys]


def _reject_bulk_conflicts(
    rows: dict[str, dict[str, Any]],
    keys: list[str],
    roster: dict[str, dict[str, str]],
    *,
    branch_id: str,
    reject_existing: bool,
    require_active: bool,
) -> None:
    """锁内统一复核：任一目标学生已归档或已在当前支部名册中即整批拒绝（不写盘、不记审计）。"""
    existing: list[str] = []
    archived: list[str] = []
    conflicts: list[str] = []
    for key in keys:
        bare = _bare_student_id(key)
        hit_existing = reject_existing and key in roster
        hit_archived = require_active and bool(rows[key].get("archived"))
        if hit_existing:
            existing.append(bare)
        if hit_archived:
            archived.append(bare)
        if hit_existing or hit_archived:
            conflicts.append(bare)
    if conflicts:
        raise PartyMemberConflictError(
            conflicts,
            existing_student_ids=existing,
            archived_student_ids=archived,
            branch_id=branch_id,
        )


def clear_party_stage(
    store: CryptoStore | None, username: str, sid: str, *, branch_id: str | None = None,
) -> None:
    """清除一个学生的发展阶段及其信息。"""
    clear_party_stage_bulk(store, username, (sid,), branch_id=branch_id)


def clear_party_stage_bulk(
    store: CryptoStore | None, username: str, sids: Iterable[str], *, branch_id: str | None = None,
) -> int:
    """整批清除发展阶段及其信息，返回实际清除人数；任一学号不在主档时不落盘。"""
    if branch_id is None:
        with ROSTER_WRITE_LOCK:
            _ensure_legacy_writable(store, username)
            _, cleared = StudentStore(store=store, username=username)._update_many(
                sids, party_stage="", party_note="", party_year="", party_since="",
            )
        return cleared
    keys = _sid_keys(sids)
    with ROSTER_WRITE_LOCK:
        payload = _read_branch_payload(store, username)
        _branch_or_raise(payload, branch_id)
        if not keys:
            return 0
        _require_students(store, username, keys)
        roster = payload["members"][branch_id]
        removed = [key for key in keys if roster.pop(key, None) is not None]
        if removed:
            _write_branch_payload(store, username, payload)
            _audit(store, username, removed)
        return len(removed)


def _require_students(store: CryptoStore | None, username: str, keys: list[str]) -> dict[str, dict[str, Any]]:
    """锁内严格读一次主档（含归档），任一学号不存在即抛错。"""
    rows = {_student_id_of(row.get("student_id")): row
            for row in StudentStore(store=store, username=username).all_rows(strict=True, recover=False)}
    for key in keys:
        if key not in rows:
            raise KeyError(f"主档里没有学号 {key}")
    return {key: rows[key] for key in keys}


def _audit(store: CryptoStore | None, username: str, keys: list[str]) -> None:
    try:
        GradeAuditLog(username=username, store=store).record_many([
            {"operation": OP_STUDENT_EDIT, "student_id": key, "count": 1, "detail": "修改学生信息"}
            for key in keys
        ])
    except Exception:  # noqa: BLE001 - 审计失败不影响党建数据
        pass


def party_year_options(today: date | None = None) -> tuple[str, ...]:
    """从当前学年起倒序返回最近八个学年，学年从九月开始。"""
    today = today or date.today()
    start = today.year - int(today.month < 9)
    return tuple(f"{year:04d}-{year + 1:04d}" for year in range(start, start - 8, -1))


def split_org_path(org_path: str | None) -> tuple[str, ...]:
    """把 ``org_path`` 拆成由顶向下的非空上级组织名称序列。"""
    if not isinstance(org_path, str):
        return ()
    cleaned = _clean_text(org_path)
    if not cleaned:
        return ()
    parts: list[str] = []
    for raw in re.split(r"\s*/\s*", cleaned):
        segment = _clean_text(raw)
        if segment:
            parts.append(segment)
    return tuple(parts)


@dataclass
class _MutableOrgNode:
    key: str
    name: str
    full_path: str
    depth: int
    parent_key: str
    branch: PartyBranch | None = None
    marked_count: int = 0
    children: list[_MutableOrgNode] = field(default_factory=list)


def _branch_marked_count(branch: PartyBranch) -> int:
    return sum(int(branch.stage_counts.get(stage, 0)) for stage in PARTY_STAGES)


def build_party_org_tree(branches: Iterable[PartyBranch]) -> tuple[PartyOrgNode, ...]:
    """依据各支部的 ``org_path`` 包含关系构建多级党组织树，保持支部输入顺序。

    * 同一 ``org_path`` 前缀自动合并到同一个上级分组节点；
    * ``org_path`` 为空的孤立支部直接置于顶层（``depth=0``）；
    * 若某真实支部的完整路径恰好也是另一支部的上级 ``org_path`` 前缀，
      二者合并为同一节点（既可选又含子节点）；
    * 不同上级下同名支部各自挂载在对应父节点下，保持独立 ``branch_id``。
    """
    roots: list[_MutableOrgNode] = []
    nodes_by_path: dict[tuple[str, ...], _MutableOrgNode] = {}
    used_keys: set[str] = set()

    def _unique_key(prefix_tokens: tuple[str, ...], extra: str = "") -> str:
        digest = hashlib.sha256("\x1f".join((*prefix_tokens, extra)).encode("utf-8")).hexdigest()[:16]
        base = f"org_{digest}"
        candidate, suffix = base, 1
        while candidate in used_keys:
            suffix += 1
            candidate = f"{base}_{suffix}"
        used_keys.add(candidate)
        return candidate

    def _ensure_node(
        prefix_tokens: tuple[str, ...],
        display_names: list[str],
        parent: _MutableOrgNode | None,
        depth: int,
    ) -> _MutableOrgNode:
        existing = nodes_by_path.get(prefix_tokens)
        if existing is not None:
            return existing
        node = _MutableOrgNode(
            key=_unique_key(prefix_tokens),
            name=display_names[-1],
            full_path=" / ".join(display_names),
            depth=depth,
            parent_key=parent.key if parent is not None else "",
        )
        nodes_by_path[prefix_tokens] = node
        if parent is None:
            roots.append(node)
        else:
            parent.children.append(node)
        return node

    for branch in branches:
        branch_name = _clean_text(branch.name) or branch.name
        ancestors = split_org_path(branch.org_path)
        parent: _MutableOrgNode | None = None
        prefix_tokens: list[str] = []
        display_names: list[str] = []

        for depth, seg in enumerate(ancestors):
            prefix_tokens.append(_name_key(seg))
            display_names.append(seg)
            parent = _ensure_node(tuple(prefix_tokens), display_names, parent, depth)

        leaf_depth = len(ancestors)
        branch_tokens = tuple([*prefix_tokens, _name_key(branch_name)])
        branch_display = [*display_names, branch_name]
        existing = nodes_by_path.get(branch_tokens)
        if existing is None:
            node = _ensure_node(branch_tokens, branch_display, parent, leaf_depth)
            node.branch = branch
            node.marked_count = _branch_marked_count(branch)
        elif existing.branch is None:
            existing.branch = branch
            existing.marked_count = _branch_marked_count(branch)
        elif existing.branch.branch_id != branch.branch_id:
            # 异常情况下出现同路径不同 branch_id，保留两个独立节点避免丢失数据
            dup = _MutableOrgNode(
                key=_unique_key(branch_tokens, branch.branch_id),
                name=branch_name,
                full_path=" / ".join(branch_display),
                depth=leaf_depth,
                parent_key=parent.key if parent is not None else "",
                branch=branch,
                marked_count=_branch_marked_count(branch),
            )
            if parent is None:
                roots.append(dup)
            else:
                parent.children.append(dup)

    def _freeze(node: _MutableOrgNode) -> tuple[PartyOrgNode, int]:
        frozen_children: list[PartyOrgNode] = []
        total_branches = 1 if node.branch is not None else 0
        for child in node.children:
            frozen_child, child_branches = _freeze(child)
            frozen_children.append(frozen_child)
            total_branches += child_branches
        return (
            PartyOrgNode(
                key=node.key,
                name=node.name,
                full_path=node.full_path,
                depth=node.depth,
                parent_key=node.parent_key,
                branch=node.branch,
                marked_count=node.marked_count,
                branch_count=total_branches,
                children=tuple(frozen_children),
            ),
            total_branches,
        )

    return tuple(_freeze(root)[0] for root in roots)


def flatten_party_org_tree(nodes: Iterable[PartyOrgNode]) -> tuple[PartyOrgNode, ...]:
    """按深度优先前序展平组织树（保持同级原顺序）。"""
    ordered: list[PartyOrgNode] = []

    def _walk(items: Iterable[PartyOrgNode]) -> None:
        for item in items:
            ordered.append(item)
            if item.children:
                _walk(item.children)

    _walk(nodes)
    return tuple(ordered)
