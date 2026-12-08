"""认人练习的出题、错题与纯函数计分等级规则。"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
import random
from uuid import uuid4

ROUND_LENGTH = 20
MODE_NAMES = "name"
MODE_PHOTOS = "photo"
MODE_REVIEW = "review"
REGULAR_MODES = (MODE_NAMES, MODE_PHOTOS)
MODE_LABELS = {
    MODE_NAMES: "看照片选名字",
    MODE_PHOTOS: "看名字选照片",
    MODE_REVIEW: "错题练习",
}

LEVEL_THRESHOLDS: tuple[int, ...] = (0, 200, 500, 1000, 1800, 3000)
LEVEL_TITLES: tuple[str, ...] = (
    "初识杏坛",
    "青衿识面",
    "明眸记名",
    "洞悉班情",
    "春风化雨",
    "桃李满园",
)
LEVEL_TABLE: tuple[tuple[int, int, str], ...] = tuple(
    (idx + 1, threshold, title)
    for idx, (threshold, title) in enumerate(zip(LEVEL_THRESHOLDS, LEVEL_TITLES))
)
MAX_LEVEL = len(LEVEL_THRESHOLDS)

DAILY_REGULAR_FULL_LIMIT = 3
DAILY_REGULAR_HALF_LIMIT = 6
DAILY_REVIEW_SCORED_LIMIT = 2
REVIEW_MAX_POINTS = 40
PERFECT_BONUS_POINTS = 20


@dataclass(frozen=True)
class LevelInfo:
    level: int
    title: str
    current_level_floor: int
    next_level_points: int | None
    is_max_level: bool


@dataclass(frozen=True)
class SettlementResult:
    session_id: str
    correct: int
    wrong: int
    total: int
    awarded_points: int
    daily_multiplier: float
    cap_reason: str
    before_points: int
    after_points: int
    before_level: int
    after_level: int
    before_title: str
    after_title: str
    level_thresholds: tuple[int, ...] = LEVEL_THRESHOLDS
    perfect_bonus: bool = False


def settlement_result_to_dict(result: SettlementResult) -> dict:
    """将 SettlementResult 序列化为可 JSON 落盘的字典。"""
    return {
        "session_id": result.session_id,
        "correct": int(result.correct),
        "wrong": int(result.wrong),
        "total": int(result.total),
        "awarded_points": int(result.awarded_points),
        "daily_multiplier": float(result.daily_multiplier),
        "cap_reason": str(result.cap_reason),
        "before_points": int(result.before_points),
        "after_points": int(result.after_points),
        "before_level": int(result.before_level),
        "after_level": int(result.after_level),
        "before_title": str(result.before_title),
        "after_title": str(result.after_title),
        "level_thresholds": list(result.level_thresholds),
        "perfect_bonus": bool(result.perfect_bonus),
    }


def settlement_result_from_dict(data: dict) -> SettlementResult:
    """从持久化字典还原 SettlementResult。"""
    thresholds = tuple(int(x) for x in data.get("level_thresholds", LEVEL_THRESHOLDS))
    return SettlementResult(
        session_id=str(data["session_id"]),
        correct=int(data["correct"]),
        wrong=int(data["wrong"]),
        total=int(data["total"]),
        awarded_points=int(data["awarded_points"]),
        daily_multiplier=float(data["daily_multiplier"]),
        cap_reason=str(data.get("cap_reason", "")),
        before_points=int(data["before_points"]),
        after_points=int(data["after_points"]),
        before_level=int(data["before_level"]),
        after_level=int(data["after_level"]),
        before_title=str(data["before_title"]),
        after_title=str(data["after_title"]),
        level_thresholds=thresholds or LEVEL_THRESHOLDS,
        perfect_bonus=bool(data.get("perfect_bonus", False)),
    )


def resolve_level(points: int) -> LevelInfo:
    """根据累计积分解析当前等级、称号与升级门槛。"""
    safe_points = max(0, int(points))
    idx = 0
    for i, threshold in enumerate(LEVEL_THRESHOLDS):
        if safe_points >= threshold:
            idx = i
        else:
            break
    is_max = idx == MAX_LEVEL - 1
    next_pts = None if is_max else LEVEL_THRESHOLDS[idx + 1]
    return LevelInfo(
        level=idx + 1,
        title=LEVEL_TITLES[idx],
        current_level_floor=LEVEL_THRESHOLDS[idx],
        next_level_points=next_pts,
        is_max_level=is_max,
    )


def round_settlement_date(round_: dict) -> str:
    """自然日归属：以最后一题持久化时的本地日期（YYYY-MM-DD）为准。"""
    total = int(round_.get("total", 0))
    answers = round_.get("answers") or []
    if total <= 0 or len(answers) != total:
        raise ValueError("本轮尚未全部作答完成，无法确定结算日期。")
    last_at = answers[-1].get("at")
    if not isinstance(last_at, str) or not last_at.strip():
        raise ValueError("最后一题缺少持久化时间，无法确定结算日期。")
    return datetime.fromisoformat(last_at.strip()).date().isoformat()


def _base_points_without_perfect(correct: int, wrong: int) -> int:
    if correct <= 0:
        return 0
    if wrong == 0:
        return 80
    if wrong == 1:
        return 70
    if wrong == 2:
        return 50
    if wrong == 3:
        return 30
    return 15


def consumes_daily_quota(
    kind: str,
    *,
    correct: int,
    total: int,
    completed: bool,
    prior_review_scored_rounds: int = 0,
) -> bool:
    """判断本轮是否占用当日计分轮次额度。

    规则边界：
    - 中途退出（completed=False）一律不占额度；
    - 常规模式完整答完（含全错得 0 分）计入当日已用轮次；
    - 错题巩固模式仅在本轮答完且 correct > 0 且未超过单日 2 轮计分额度时占额度。
    """
    if not completed or total <= 0:
        return False
    if kind in REGULAR_MODES:
        return True
    if kind == MODE_REVIEW:
        return correct > 0 and prior_review_scored_rounds < DAILY_REVIEW_SCORED_LIMIT
    raise ValueError(f"不支持的练习模式：{kind}")


def count_daily_rounds(settled_records: Iterable[dict], day: str) -> tuple[int, int]:
    """统计指定自然日（YYYY-MM-DD）已用常规轮次数与已计分错题巩固轮次数。"""
    regular_used = 0
    review_scored = 0
    for rec in settled_records:
        if rec.get("day") != day:
            continue
        kind = rec.get("kind", "")
        if kind in REGULAR_MODES:
            regular_used += 1
        elif kind == MODE_REVIEW:
            if rec.get("consumes_quota") is True or int(rec.get("awarded_points", 0)) > 0:
                review_scored += 1
    return regular_used, review_scored


def score_practice_round(
    *,
    session_id: str,
    kind: str,
    correct: int,
    wrong: int,
    total: int,
    before_points: int,
    prior_regular_rounds: int = 0,
    prior_review_scored_rounds: int = 0,
) -> SettlementResult:
    """纯函数计算单轮练习结算结果与跨级称号变化。"""
    if kind not in (*REGULAR_MODES, MODE_REVIEW):
        raise ValueError(f"不支持的练习模式：{kind}")
    if total <= 0 or correct < 0 or wrong < 0 or correct + wrong != total:
        raise ValueError("答题统计与总题数不一致，无法结算。")
    if prior_regular_rounds < 0 or prior_review_scored_rounds < 0:
        raise ValueError("当日已用轮次不能为负数。")

    safe_before = max(0, int(before_points))
    before_info = resolve_level(safe_before)
    base_no_perfect = _base_points_without_perfect(correct, wrong)

    if kind in REGULAR_MODES:
        perfect_bonus = wrong == 0 and correct == total
        base_points = base_no_perfect + (PERFECT_BONUS_POINTS if perfect_bonus else 0)
        round_no = prior_regular_rounds + 1
        if round_no <= DAILY_REGULAR_FULL_LIMIT:
            daily_multiplier = 1.0
            awarded = base_points
            cap_reason = ""
        elif round_no <= DAILY_REGULAR_HALF_LIMIT:
            daily_multiplier = 0.5
            awarded = base_points // 2
            cap_reason = "今日常规练习第 4 至 6 轮，积分按 50% 折算"
        else:
            daily_multiplier = 0.0
            awarded = 0
            cap_reason = "今日常规练习已达 6 轮计分上限，本轮不计积分"
    else:
        perfect_bonus = False
        if correct == 0:
            daily_multiplier = 0.0
            awarded = 0
            cap_reason = ""
        elif prior_review_scored_rounds >= DAILY_REVIEW_SCORED_LIMIT:
            daily_multiplier = 0.0
            awarded = 0
            cap_reason = "今日错题巩固已达 2 轮计分上限，本轮不计积分"
        else:
            effective_q = min(total, ROUND_LENGTH)
            daily_multiplier = 0.5 * (effective_q / ROUND_LENGTH)
            awarded = min(
                REVIEW_MAX_POINTS,
                (base_no_perfect * effective_q) // (2 * ROUND_LENGTH),
            )
            if total < ROUND_LENGTH:
                cap_reason = "错题巩固按 50% 及题量折算，单轮上限 40 分"
            else:
                cap_reason = "错题巩固按 50% 折算，单轮上限 40 分"

    after_points = safe_before + awarded
    after_info = resolve_level(after_points)
    return SettlementResult(
        session_id=str(session_id),
        correct=correct,
        wrong=wrong,
        total=total,
        awarded_points=awarded,
        daily_multiplier=daily_multiplier,
        cap_reason=cap_reason,
        before_points=safe_before,
        after_points=after_points,
        before_level=before_info.level,
        after_level=after_info.level,
        before_title=before_info.title,
        after_title=after_info.title,
        level_thresholds=LEVEL_THRESHOLDS,
        perfect_bonus=perfect_bonus,
    )


def calculate_settlement(
    round_: dict,
    *,
    before_points: int,
    prior_regular_rounds: int = 0,
    prior_review_scored_rounds: int = 0,
) -> SettlementResult:
    """以敏感库已持久化的完整轮次记录为准计算结算结果。"""
    session_id = str(round_.get("id", "")).strip()
    if not session_id:
        raise ValueError("练习记录缺少轮次编号。")
    total = int(round_.get("total", 0))
    answers = round_.get("answers") or []
    if total <= 0 or len(answers) != total:
        raise ValueError("本轮尚未全部作答完成，无法结算。")
    correct = sum(1 for item in answers if bool(item.get("correct")))
    wrong = total - correct
    return score_practice_round(
        session_id=session_id,
        kind=str(round_.get("kind", "")),
        correct=correct,
        wrong=wrong,
        total=total,
        before_points=before_points,
        prior_regular_rounds=prior_regular_rounds,
        prior_review_scored_rounds=prior_review_scored_rounds,
    )


def new_round(scope: str, kind: str, total: int) -> dict:
    return {
        "id": uuid4().hex,
        "scope": scope,
        "kind": kind,
        "total": total,
        "started_at": datetime.now().isoformat(sep=" ", timespec="microseconds"),
        "answers": [],
    }


def regular_targets(student_ids: list[str], mode: str) -> list[tuple[str, str]]:
    """池内先不重复出题。用完后重新洗牌，避免两批交界连续出现同一人。"""
    if len(student_ids) < 2:
        return []
    chosen = []
    while len(chosen) < ROUND_LENGTH:
        order = random.sample(student_ids, len(student_ids))
        if chosen and order[0] == chosen[-1]:
            order[0], order[1] = order[1], order[0]
        chosen.extend(order)
    return [(sid, mode) for sid in chosen[:ROUND_LENGTH]]


def review_targets(rounds: list[dict], ids_by_ref: dict[str, str]) -> list[tuple[str, str]]:
    """同一学生的两种题型分别累计，最近一次答对即移出错题。"""
    latest = {}
    answers = sorted((answer for round_ in rounds for answer in round_["answers"]),
                     key=lambda answer: answer["at"])
    for answer in answers:
        sid = ids_by_ref.get(answer["target"])
        if sid is not None:
            latest[sid, answer["mode"]] = answer["correct"]
    pending = [question for question, correct in latest.items() if not correct]
    return random.sample(pending, min(ROUND_LENGTH, len(pending)))
