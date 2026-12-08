"""导师自核刷题积分的无库密称号摘要与展示开关（应用级加密单载荷）。

与 :mod:`core.sensitive_vault` 共用同一份应用级加密载荷
``mentor_practice_ledger.json.enc``：

* 积分入账与称号摘要在 :meth:`SensitiveVault.settle_practice_round` 中同一次写入，
  杜绝「积分与称号分叉」；
* 自动登录、欢迎页、顶栏与工作台无需解锁敏感资料库即可通过
  :func:`get_practice_summary` 读取当前等级、称号与展示开关；
* 读取异常、解密失败、盐缺失或记录损坏时静默回退 ``Lv.1 初识杏坛`` 与原
  ``display_name``，绝不阻断自动登录与欢迎页；
* 修改展示开关通过 :func:`set_title_display_enabled` 在 ``ROSTER_WRITE_LOCK`` 内
  以 ``strict=True`` 先读后写，防止损坏文件被当作空库覆写。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import math
from typing import Any
from uuid import UUID

from core.crypto_store import CryptoError, CryptoStore, StoreCorruptError
from core.mentor_practice import (
    DAILY_REGULAR_FULL_LIMIT,
    DAILY_REGULAR_HALF_LIMIT,
    DAILY_REVIEW_SCORED_LIMIT,
    LEVEL_THRESHOLDS,
    MAX_LEVEL,
    MODE_REVIEW,
    REGULAR_MODES,
    consumes_daily_quota,
    resolve_level,
    score_practice_round,
    settlement_result_from_dict,
)
from core.user_store import ROSTER_WRITE_LOCK, load_user_json, save_user_json, user_file

PRACTICE_LEDGER_FILE = "mentor_practice_ledger.json.enc"

__all__ = [
    "PRACTICE_LEDGER_FILE",
    "PracticeSummary",
    "default_practice_summary",
    "effective_display_name",
    "get_practice_summary",
    "normalize_practice_session_id",
    "set_title_display_enabled",
    "validate_practice_ledger",
    "validate_settled_entry",
]


@dataclass(frozen=True)
class PracticeSummary:
    """无库密读取的导师刷题等级与称号摘要。"""

    points: int
    level: int
    title: str
    is_max_level: bool
    current_level_floor: int
    next_level_points: int | None
    title_replace_enabled: bool


def default_practice_summary() -> PracticeSummary:
    """返回默认兜底摘要（Lv.1 初识杏坛，未开启称号替换）。"""
    level_info = resolve_level(0)
    return PracticeSummary(
        points=0,
        level=level_info.level,
        title=level_info.title,
        is_max_level=level_info.is_max_level,
        current_level_floor=level_info.current_level_floor,
        next_level_points=level_info.next_level_points,
        title_replace_enabled=False,
    )


def _summary_from_values(points: int, title_replace_enabled: bool) -> PracticeSummary:
    level_info = resolve_level(points)
    return PracticeSummary(
        points=points,
        level=level_info.level,
        title=level_info.title,
        is_max_level=level_info.is_max_level,
        current_level_floor=level_info.current_level_floor,
        next_level_points=level_info.next_level_points,
        title_replace_enabled=title_replace_enabled,
    )


def normalize_practice_session_id(session_id: str) -> str:
    """规范化练习轮次编号（UUID hex），不合法时抛 :class:`ValueError`。"""
    if not isinstance(session_id, str) or not session_id.strip():
        raise ValueError("练习轮次编号无效。")
    return UUID(session_id.strip()).hex


def validate_settled_entry(round_key: object, entry: object) -> None:
    """校验单条已结算练习记录的完整结构与规则一致性；不合法抛 :class:`StoreCorruptError`。"""
    if not isinstance(round_key, str) or not isinstance(entry, dict):
        raise StoreCorruptError("练习积分账本结算记录损坏。")
    try:
        normalized_key = normalize_practice_session_id(round_key)
    except ValueError as error:
        raise StoreCorruptError("练习积分账本轮次编号损坏。") from error
    if normalized_key != round_key or entry.get("session_id") != round_key:
        raise StoreCorruptError("练习积分账本轮次编号不一致。")

    day = entry.get("day")
    if not isinstance(day, str) or len(day) != 10:
        raise StoreCorruptError("练习积分账本结算日期损坏。")
    try:
        date.fromisoformat(day)
    except ValueError as error:
        raise StoreCorruptError("练习积分账本结算日期损坏。") from error

    kind = entry.get("kind")
    if kind not in (*REGULAR_MODES, MODE_REVIEW):
        raise StoreCorruptError("练习积分账本练习模式损坏。")

    awarded_points = entry.get("awarded_points")
    if isinstance(awarded_points, bool) or not isinstance(awarded_points, int) or awarded_points < 0:
        raise StoreCorruptError("练习积分账本积分字段损坏。")

    consumes_quota = entry.get("consumes_quota")
    if not isinstance(consumes_quota, bool):
        raise StoreCorruptError("练习积分账本配额标记损坏。")

    result_data = entry.get("result")
    if not isinstance(result_data, dict):
        raise StoreCorruptError("练习积分账本结算详情损坏。")
    for int_field in (
        "correct",
        "wrong",
        "total",
        "awarded_points",
        "before_points",
        "after_points",
        "before_level",
        "after_level",
    ):
        val = result_data.get(int_field)
        if isinstance(val, bool) or not isinstance(val, int):
            raise StoreCorruptError("练习积分账本结算详情数值损坏。")
    multiplier = result_data.get("daily_multiplier")
    if (
        isinstance(multiplier, bool)
        or not isinstance(multiplier, (int, float))
        or not math.isfinite(float(multiplier))
    ):
        raise StoreCorruptError("练习积分账本折算系数损坏。")
    for str_field in ("session_id", "before_title", "after_title"):
        if not isinstance(result_data.get(str_field), str):
            raise StoreCorruptError("练习积分账本结算详情文本损坏。")
    if "cap_reason" in result_data and not isinstance(result_data["cap_reason"], str):
        raise StoreCorruptError("练习积分账本封顶说明损坏。")
    if "perfect_bonus" in result_data and not isinstance(result_data["perfect_bonus"], bool):
        raise StoreCorruptError("练习积分账本全对标记损坏。")
    if "level_thresholds" in result_data:
        thresholds = result_data["level_thresholds"]
        if (
            not isinstance(thresholds, list)
            or not thresholds
            or any(isinstance(x, bool) or not isinstance(x, int) for x in thresholds)
        ):
            raise StoreCorruptError("练习积分账本等级门槛损坏。")

    try:
        res = settlement_result_from_dict(result_data)
    except (KeyError, TypeError, ValueError) as error:
        raise StoreCorruptError("练习积分账本结算详情无法解析。") from error

    if (
        res.session_id != round_key
        or res.awarded_points != awarded_points
        or res.total <= 0
        or res.correct < 0
        or res.wrong < 0
        or res.correct + res.wrong != res.total
        or res.before_points < 0
        or res.after_points != res.before_points + res.awarded_points
        or not (1 <= res.before_level <= MAX_LEVEL)
        or not (1 <= res.after_level <= MAX_LEVEL)
    ):
        raise StoreCorruptError("练习积分账本结算详情校验失败。")

    candidates: list[tuple[object, bool]] = []
    if kind in REGULAR_MODES:
        for prior_regular in (0, DAILY_REGULAR_FULL_LIMIT, DAILY_REGULAR_HALF_LIMIT):
            expected = score_practice_round(
                session_id=round_key,
                kind=kind,
                correct=res.correct,
                wrong=res.wrong,
                total=res.total,
                before_points=res.before_points,
                prior_regular_rounds=prior_regular,
            )
            expected_quota = consumes_daily_quota(
                kind,
                correct=res.correct,
                total=res.total,
                completed=True,
            )
            candidates.append((expected, expected_quota))
    else:
        for prior_review in (0, DAILY_REVIEW_SCORED_LIMIT):
            expected = score_practice_round(
                session_id=round_key,
                kind=kind,
                correct=res.correct,
                wrong=res.wrong,
                total=res.total,
                before_points=res.before_points,
                prior_review_scored_rounds=prior_review,
            )
            expected_quota = consumes_daily_quota(
                kind,
                correct=res.correct,
                total=res.total,
                completed=True,
                prior_review_scored_rounds=prior_review,
            )
            candidates.append((expected, expected_quota))

    matched = any(
        res.awarded_points == exp.awarded_points
        and math.isclose(res.daily_multiplier, exp.daily_multiplier, rel_tol=0.0, abs_tol=1e-9)
        and res.perfect_bonus is exp.perfect_bonus
        and res.after_points == exp.after_points
        and res.before_level == exp.before_level
        and res.after_level == exp.after_level
        and res.before_title == exp.before_title
        and res.after_title == exp.after_title
        and consumes_quota is exp_quota
        for exp, exp_quota in candidates
    )
    if not matched:
        raise StoreCorruptError("练习积分账本模式、积分或配额标记不一致。")


def validate_practice_ledger(raw: Any) -> dict[str, Any]:
    """统一校验练习积分账本（敏感库结算与无库密称号读取/开关共用唯一真源）。"""
    if not isinstance(raw, dict):
        raise StoreCorruptError("练习积分账本格式损坏。")
    settled = raw.get("settled")
    total_points = raw.get("total_points")
    version = raw.get("version", 1)
    title_replace_enabled = raw.get("title_replace_enabled", False)
    if (
        "settled" not in raw
        or "total_points" not in raw
        or not isinstance(settled, dict)
        or isinstance(total_points, bool)
        or not isinstance(total_points, int)
        or total_points < 0
        or isinstance(version, bool)
        or not isinstance(version, int)
        or version < 1
        or not isinstance(title_replace_enabled, bool)
    ):
        raise StoreCorruptError("练习积分账本格式损坏。")

    for round_key, entry in settled.items():
        validate_settled_entry(round_key, entry)
    if sum(entry["awarded_points"] for entry in settled.values()) != total_points:
        raise StoreCorruptError("练习积分账本累计积分与结算明细不一致。")

    level_info = resolve_level(total_points)
    return {
        "version": version,
        "total_points": total_points,
        "level": level_info.level,
        "title": level_info.title,
        "title_replace_enabled": title_replace_enabled,
        "settled": dict(settled),
    }


def get_practice_summary(store: CryptoStore | None, username: str) -> PracticeSummary:
    """无库密读取导师刷题积分与称号摘要；任何异常均静默回退默认值。"""
    if not username:
        return default_practice_summary()
    try:
        active_store = store if store is not None else CryptoStore()
        path = user_file(active_store, username, PRACTICE_LEDGER_FILE)
        if path is None or not path.exists():
            return default_practice_summary()
        raw = load_user_json(
            active_store,
            username,
            PRACTICE_LEDGER_FILE,
            default=None,
            strict=True,
        )
        ledger = validate_practice_ledger(raw)
        return _summary_from_values(ledger["total_points"], ledger["title_replace_enabled"])
    except Exception:  # pragma: no cover - 兜底静默回退，绝不阻断自动登录与欢迎页
        return default_practice_summary()


def set_title_display_enabled(
    store: CryptoStore | None,
    username: str,
    enabled: bool,
) -> PracticeSummary:
    """保存 Lv.6 顶级称号替换展示开关并返回最新摘要。"""
    if not isinstance(enabled, bool):
        raise TypeError("称号展示开关必须为布尔值。")
    if not username:
        raise CryptoError("未登录账户，无法保存称号展示开关。")

    active_store = store if store is not None else CryptoStore()
    with ROSTER_WRITE_LOCK:
        path = user_file(active_store, username, PRACTICE_LEDGER_FILE)
        if path is None:
            raise CryptoError("当前账户不存在，无法保存称号展示开关。")
        if not path.exists():
            level_info = resolve_level(0)
            ledger = {
                "version": 1,
                "total_points": 0,
                "level": level_info.level,
                "title": level_info.title,
                "title_replace_enabled": enabled,
                "settled": {},
            }
            save_user_json(active_store, username, PRACTICE_LEDGER_FILE, ledger)
            return _summary_from_values(0, enabled)

        try:
            raw = load_user_json(
                active_store,
                username,
                PRACTICE_LEDGER_FILE,
                default=None,
                strict=True,
            )
        except (CryptoError, OSError, ValueError) as error:
            raise StoreCorruptError("练习积分账本无法解密或已损坏。") from error

        ledger = validate_practice_ledger(raw)
        updated = {
            **ledger,
            "title_replace_enabled": enabled,
        }
        save_user_json(active_store, username, PRACTICE_LEDGER_FILE, updated)
        return _summary_from_values(ledger["total_points"], enabled)


def effective_display_name(display_name: str, summary: PracticeSummary | None) -> str:
    """按摘要与展示开关决定界面显示的称呼；未达满级或未开启时保留原称呼。"""
    if summary is not None and summary.is_max_level and summary.title_replace_enabled:
        return summary.title
    return str(display_name or "")
