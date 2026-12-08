from concurrent.futures import ThreadPoolExecutor

import pytest

from core.crypto_store import CryptoError, CryptoStore
from core.database import StudentStore
from core.mentor_practice import (
    LEVEL_TABLE, LEVEL_THRESHOLDS, LEVEL_TITLES, MODE_NAMES, MODE_PHOTOS, MODE_REVIEW,
    ROUND_LENGTH, SettlementResult, calculate_settlement, consumes_daily_quota,
    count_daily_rounds, new_round, regular_targets, resolve_level, review_targets,
    round_settlement_date, score_practice_round,
)
from core.sensitive_vault import SensitiveVault
from core.student_deletion import purge_student
from core.workbench_cleanup import clear_all_student_data, clear_inventory


@pytest.fixture
def account(tmp_path):
    store = CryptoStore(tmp_path, iterations=2000)
    user, password = "synthetic-mentor", "Only-for-tests!1"
    store.register(user, password)
    roster = StudentStore(store=store, username=user)
    for sid, name in (("TEST0001", "测试甲"), ("TEST0002", "测试乙"), ("TEST0003", "测试丙")):
        roster.add(sid, name, "测试班")
    vault = SensitiveVault(store, user)
    vault.unlock(password)
    return store, roster, vault


@pytest.mark.parametrize("count", [2, 4, 20, 23])
def test_regular_round_has_twenty_without_repeating_until_pool_ends(count):
    pool = [str(i) for i in range(count)]
    targets = regular_targets(pool, MODE_NAMES)
    assert len(targets) == ROUND_LENGTH
    assert {mode for _, mode in targets} == {MODE_NAMES}
    ids = [sid for sid, _ in targets]
    assert all(a != b for a, b in zip(ids, ids[1:]))
    for offset in range(0, ROUND_LENGTH, count):
        group = ids[offset:offset + count]
        assert len(group) == len(set(group))
    assert regular_targets(["1"], MODE_NAMES) == []


def test_wrong_answer_queue_tracks_direction_and_account(account):
    store, roster, vault = account
    round_ = new_round("测试班", MODE_NAMES, ROUND_LENGTH)
    vault.update("TEST0001", lambda data: data.update(practice={"attempts": 5, "correct": 2}))
    assert vault.practice_rounds() == []
    vault.record_practice_answer(round_, 1, MODE_NAMES, "sid:TEST0001", "TEST0002")
    photo_round = new_round("测试班", MODE_PHOTOS, ROUND_LENGTH)
    vault.record_practice_answer(photo_round, 1, MODE_PHOTOS, "TEST0001", "TEST0003")
    ref = vault.student("TEST0001")["practice_ref"]
    assert set(review_targets(vault.practice_rounds(), {ref: "TEST0001"})) == {
        ("TEST0001", MODE_NAMES), ("TEST0001", MODE_PHOTOS),
    }
    retry = new_round("测试班", MODE_REVIEW, 1)
    vault.record_practice_answer(retry, 1, MODE_NAMES, "TEST0001", "TEST0001")
    assert review_targets(vault.practice_rounds(), {ref: "TEST0001"}) == [("TEST0001", MODE_PHOTOS)]
    assert review_targets(vault.practice_rounds(), {}) == []
    assert clear_inventory(store, vault.username, vault)["练习记录"] == 8

    store.register("other-mentor", "Only-for-tests!2")
    other = SensitiveVault(store, "other-mentor")
    other.unlock("Only-for-tests!2")
    assert other.practice_rounds() == []
    vault.lock()
    with pytest.raises(CryptoError):
        vault.practice_rounds()


def test_partial_round_saved_duplicate_answer_idempotent_and_refs_delete_cleanly(account):
    store, roster, vault = account
    round_ = new_round("测试班", MODE_NAMES, ROUND_LENGTH)
    with ThreadPoolExecutor(max_workers=2) as pool:
        writes = [pool.submit(vault.record_practice_answer, round_, 1, MODE_NAMES, "TEST0001", "TEST0002")
                  for _ in range(2)]
        first, second = [write.result() for write in writes]
    assert first == second
    persisted, = vault.practice_rounds()
    assert len(persisted["answers"]) == 1 and persisted["total"] == 20
    answer, = persisted["answers"]
    target_ref, chosen_ref = answer["target"], answer["selected"]
    assert target_ref != chosen_ref and not answer["correct"]
    assert "TEST0001" not in str(persisted) and "测试甲" not in str(persisted)
    assert len(list((store.user_dir(roster.uid)/"sensitive/practice").glob("*.enc"))) == 1

    vault.move_student("TEST0001", "TEST1001")
    assert vault.student("TEST1001")["practice_ref"] == target_ref
    assert purge_student(store, vault.username, "TEST1001")
    roster.add("TEST1001", "替换测试生", "测试班")
    assert vault.student("TEST1001").get("practice_ref") is None
    assert vault.student("TEST0002")["practice_ref"] == chosen_ref
    with pytest.raises(CryptoError):
        vault.record_practice_answer(round_, 3, MODE_NAMES, "TEST1001", "TEST0002")

    result = clear_all_student_data(store, vault.username)
    assert not result["failed"]
    assert vault.practice_rounds() == []


def test_level_table_and_resolve_level_boundaries():
    assert LEVEL_THRESHOLDS == (0, 200, 500, 1000, 1800, 3000)
    assert LEVEL_TITLES == ("初识杏坛", "青衿识面", "明眸记名", "洞悉班情", "春风化雨", "桃李满园")
    assert all(len(title) == 4 for title in LEVEL_TITLES)
    assert len(LEVEL_TABLE) == 6

    cases = [
        (-50, 1, "初识杏坛", 0, 200, False),
        (0, 1, "初识杏坛", 0, 200, False),
        (199, 1, "初识杏坛", 0, 200, False),
        (200, 2, "青衿识面", 200, 500, False),
        (499, 2, "青衿识面", 200, 500, False),
        (500, 3, "明眸记名", 500, 1000, False),
        (1000, 4, "洞悉班情", 1000, 1800, False),
        (1800, 5, "春风化雨", 1800, 3000, False),
        (2999, 5, "春风化雨", 1800, 3000, False),
        (3000, 6, "桃李满园", 3000, None, True),
        (9999, 6, "桃李满园", 3000, None, True),
    ]
    for pts, lvl, title, floor, nxt, is_max in cases:
        info = resolve_level(pts)
        assert (info.level, info.title, info.current_level_floor, info.next_level_points, info.is_max_level) == (
            lvl, title, floor, nxt, is_max,
        )


@pytest.mark.parametrize(
    ("correct", "wrong", "expected_points", "expected_perfect"),
    [
        (0, 20, 0, False),
        (20, 0, 100, True),
        (19, 1, 70, False),
        (18, 2, 50, False),
        (17, 3, 30, False),
        (16, 4, 15, False),
        (1, 19, 15, False),
    ],
)
def test_regular_mode_all_tiers_and_frozen_fields(correct, wrong, expected_points, expected_perfect):
    res = score_practice_round(
        session_id="sess-reg",
        kind=MODE_NAMES,
        correct=correct,
        wrong=wrong,
        total=20,
        before_points=150,
        prior_regular_rounds=0,
    )
    assert isinstance(res, SettlementResult)
    assert res.session_id == "sess-reg"
    assert (res.correct, res.wrong, res.total) == (correct, wrong, 20)
    assert res.awarded_points == expected_points
    assert res.daily_multiplier == 1.0
    assert res.cap_reason == ""
    assert res.before_points == 150
    assert res.after_points == 150 + expected_points
    assert res.before_level == 1 and res.before_title == "初识杏坛"
    assert res.level_thresholds == LEVEL_THRESHOLDS
    assert res.perfect_bonus is expected_perfect
    if expected_points >= 50:
        assert res.after_level == 2 and res.after_title == "青衿识面"
    else:
        assert res.after_level == 1 and res.after_title == "初识杏坛"


def test_regular_mode_daily_multiplier_and_floor_rounding():
    # 第 1~3 轮 100%
    for prior in (0, 1, 2):
        r = score_practice_round(
            session_id=f"r-{prior}", kind=MODE_PHOTOS, correct=20, wrong=0, total=20,
            before_points=0, prior_regular_rounds=prior,
        )
        assert r.awarded_points == 100 and r.daily_multiplier == 1.0 and r.cap_reason == ""

    # 第 4~6 轮 50% 向下取整（15 -> 7, 100 -> 50）
    for prior in (3, 4, 5):
        r_low = score_practice_round(
            session_id=f"h-low-{prior}", kind=MODE_NAMES, correct=10, wrong=10, total=20,
            before_points=0, prior_regular_rounds=prior,
        )
        assert r_low.awarded_points == 7 and r_low.daily_multiplier == 0.5
        assert "50%" in r_low.cap_reason

        r_perf = score_practice_round(
            session_id=f"h-perf-{prior}", kind=MODE_NAMES, correct=20, wrong=0, total=20,
            before_points=0, prior_regular_rounds=prior,
        )
        assert r_perf.awarded_points == 50 and r_perf.perfect_bonus is True

    # 第 7 轮起 0 分
    r_cap = score_practice_round(
        session_id="cap-7", kind=MODE_NAMES, correct=20, wrong=0, total=20,
        before_points=2950, prior_regular_rounds=6,
    )
    assert r_cap.awarded_points == 0 and r_cap.daily_multiplier == 0.0
    assert r_cap.after_points == 2950 and r_cap.after_level == 5
    assert "上限" in r_cap.cap_reason


def test_review_mode_scoring_cap_and_zero_quota_boundary():
    # 全对 20 题：基础分 80（不含全对 +20）× 50% × 1.0 = 40，无全对特效
    r20 = score_practice_round(
        session_id="rev-20", kind=MODE_REVIEW, correct=20, wrong=0, total=20,
        before_points=100, prior_review_scored_rounds=0,
    )
    assert r20.awarded_points == 40 and r20.perfect_bonus is False and "上限 40" in r20.cap_reason

    # 题量折算：10 题全对 -> 80 * 0.5 * 0.5 = 20；5 题错 1 -> floor(70 * 0.5 * 0.25) = 8；12 题错 2 -> floor(50 * 0.5 * 0.6) = 15
    assert score_practice_round(
        session_id="rev-10", kind=MODE_REVIEW, correct=10, wrong=0, total=10,
        before_points=0, prior_review_scored_rounds=0,
    ).awarded_points == 20
    assert score_practice_round(
        session_id="rev-5", kind=MODE_REVIEW, correct=4, wrong=1, total=5,
        before_points=0, prior_review_scored_rounds=1,
    ).awarded_points == 8
    assert score_practice_round(
        session_id="rev-12", kind=MODE_REVIEW, correct=10, wrong=2, total=12,
        before_points=0, prior_review_scored_rounds=0,
    ).awarded_points == 15

    # 超过 20 题也封顶 40
    assert score_practice_round(
        session_id="rev-25", kind=MODE_REVIEW, correct=25, wrong=0, total=25,
        before_points=0, prior_review_scored_rounds=0,
    ).awarded_points == 40

    # 全错得 0 分且不占额度
    r_zero = score_practice_round(
        session_id="rev-0", kind=MODE_REVIEW, correct=0, wrong=5, total=5,
        before_points=100, prior_review_scored_rounds=0,
    )
    assert r_zero.awarded_points == 0 and r_zero.cap_reason == ""

    # 单日已计分 2 轮后，第 3 轮 0 分
    r_cap = score_practice_round(
        session_id="rev-cap", kind=MODE_REVIEW, correct=20, wrong=0, total=20,
        before_points=100, prior_review_scored_rounds=2,
    )
    assert r_cap.awarded_points == 0 and r_cap.daily_multiplier == 0.0 and "2 轮" in r_cap.cap_reason


def test_settlement_date_quota_boundaries_and_calculate_settlement():
    # 边界 1：跨午夜作答，归属最后一题持久化时的本地日期
    round_ = {
        "id": "cross-day-1",
        "kind": MODE_NAMES,
        "total": 2,
        "started_at": "2026-12-07 23:58:10.000000",
        "answers": [
            {"at": "2026-12-07 23:59:55.000000", "correct": True},
            {"at": "2026-12-08 00:00:12.500000", "correct": True},
        ],
    }
    assert round_settlement_date(round_) == "2026-12-08"

    res = calculate_settlement(round_, before_points=2950, prior_regular_rounds=0)
    assert res.awarded_points == 100
    assert res.before_level == 5 and res.after_level == 6 and res.after_title == "桃李满园"

    # 未答完不可结算也不可确定结算日
    incomplete = {**round_, "answers": round_["answers"][:1]}
    with pytest.raises(ValueError):
        round_settlement_date(incomplete)
    with pytest.raises(ValueError):
        calculate_settlement(incomplete, before_points=0)

    # 边界 2：常规全错占当日轮次；错题全错/中途退出不占当日 2 轮额度
    assert consumes_daily_quota(MODE_NAMES, correct=0, total=20, completed=True) is True
    assert consumes_daily_quota(MODE_NAMES, correct=10, total=20, completed=False) is False
    assert consumes_daily_quota(MODE_REVIEW, correct=0, total=5, completed=True) is False
    assert consumes_daily_quota(MODE_REVIEW, correct=3, total=5, completed=False) is False
    assert consumes_daily_quota(MODE_REVIEW, correct=3, total=5, completed=True, prior_review_scored_rounds=1) is True
    assert consumes_daily_quota(MODE_REVIEW, correct=3, total=5, completed=True, prior_review_scored_rounds=2) is False

    settled = [
        {"day": "2026-12-08", "kind": MODE_NAMES, "awarded_points": 0, "consumes_quota": True},
        {"day": "2026-12-08", "kind": MODE_PHOTOS, "awarded_points": 100, "consumes_quota": True},
        {"day": "2026-12-08", "kind": MODE_REVIEW, "awarded_points": 0, "consumes_quota": False},
        {"day": "2026-12-08", "kind": MODE_REVIEW, "awarded_points": 20, "consumes_quota": True},
        {"day": "2026-12-07", "kind": MODE_NAMES, "awarded_points": 100, "consumes_quota": True},
    ]
    assert count_daily_rounds(settled, "2026-12-08") == (2, 1)
