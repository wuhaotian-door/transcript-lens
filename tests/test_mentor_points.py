"""v2.2.0 后端 M3 · 导师积分应用级无库密称号摘要与展示开关单元测试。"""

from __future__ import annotations

from uuid import uuid4

import pytest

from core.crypto_store import CryptoError, CryptoStore, StoreCorruptError, app_salt_path
from core.database import StudentStore
from core.mentor_points import (
    PRACTICE_LEDGER_FILE,
    PracticeSummary,
    default_practice_summary,
    effective_display_name,
    get_practice_summary,
    set_title_display_enabled,
)
from core.mentor_practice import (
    MODE_NAMES,
    new_round,
    score_practice_round,
    settlement_result_to_dict,
)
from core.sensitive_vault import SensitiveVault
from core.user_store import load_user_json, save_user_json, user_file

USER = "mentor-points-teacher"
PASSWORD = "mentor-points-password"


@pytest.fixture
def env(tmp_path):
    store = CryptoStore(root=tmp_path / "vault")
    store.register(USER, PASSWORD)
    roster = StudentStore(store=store, username=USER)
    for idx in range(1, 5):
        roster.add(f"202400{idx}", f"学生{idx}", "A-1")
    vault = SensitiveVault(store, USER)
    vault.unlock(PASSWORD)
    return store, vault


def _complete_perfect_round(vault: SensitiveVault, *, count: int = 3) -> str:
    round_ = new_round("A-1", MODE_NAMES, count)
    for idx in range(1, count + 1):
        sid = f"202400{idx}"
        vault.record_practice_answer(round_, idx, MODE_NAMES, sid, sid)
    return round_["id"]


def test_default_summary_without_ledger_and_no_vault_unlock(tmp_path):
    store = CryptoStore(root=tmp_path / "fresh")
    store.register(USER, PASSWORD)

    summary = get_practice_summary(store, USER)
    assert summary == default_practice_summary()
    assert summary == PracticeSummary(
        points=0,
        level=1,
        title="初识杏坛",
        is_max_level=False,
        current_level_floor=0,
        next_level_points=200,
        title_replace_enabled=False,
    )
    assert effective_display_name("张辅导员", summary) == "张辅导员"


def test_summary_reads_settled_points_without_vault_key_and_shares_single_payload(env):
    store, vault = env
    round_id = _complete_perfect_round(vault)
    settled = vault.settle_practice_round(round_id)
    assert settled.awarded_points == 100

    # 锁定敏感资料库，模拟自动登录 / 欢迎页无库密场景
    vault.lock()
    assert not vault.unlocked

    ledger_path = user_file(store, USER, PRACTICE_LEDGER_FILE)
    assert ledger_path is not None and ledger_path.exists()
    raw = ledger_path.read_bytes()
    assert b"awarded_points" not in raw and "初识杏坛".encode("utf-8") not in raw

    summary = get_practice_summary(store, USER)
    assert summary.points == 100
    assert summary.level == 1
    assert summary.title == "初识杏坛"
    assert summary.is_max_level is False
    assert summary.current_level_floor == 0
    assert summary.next_level_points == 200
    assert summary.title_replace_enabled is False


def test_toggle_title_display_preserves_points_and_works_on_fresh_account(env):
    store, vault = env
    # 新用户无账本时也可直接保存展示开关
    first = set_title_display_enabled(store, USER, True)
    assert first.points == 0
    assert first.title_replace_enabled is True
    assert get_practice_summary(store, USER).title_replace_enabled is True

    # 结算两轮常规全对 -> 200 分（Lv.2 青衿识面），原有开关设置保持不变
    for _ in range(2):
        rid = _complete_perfect_round(vault)
        vault.settle_practice_round(rid)

    vault.lock()
    after_settle = get_practice_summary(store, USER)
    assert after_settle.points == 200
    assert after_settle.level == 2
    assert after_settle.title == "青衿识面"
    assert after_settle.current_level_floor == 200
    assert after_settle.next_level_points == 500
    assert after_settle.title_replace_enabled is True
    # 未达满级时不替换称呼
    assert effective_display_name("李老师", after_settle) == "李老师"

    # 关闭开关，积分与账本明细完整保留
    toggled_off = set_title_display_enabled(store, USER, False)
    assert toggled_off.points == 200
    assert toggled_off.level == 2
    assert toggled_off.title == "青衿识面"
    assert toggled_off.title_replace_enabled is False

    vault.unlock(PASSWORD)
    assert vault.practice_points_total() == 200


def _build_valid_max_level_ledger() -> dict:
    """构造 30 笔符合真实结算规则的常规全对记录（共 3000 分，Lv.6 桃李满园）。"""
    settled: dict[str, dict] = {}
    before = 0
    for idx in range(30):
        rid = uuid4().hex
        res = score_practice_round(
            session_id=rid,
            kind=MODE_NAMES,
            correct=3,
            wrong=0,
            total=3,
            before_points=before,
            prior_regular_rounds=0,
        )
        settled[rid] = {
            "session_id": rid,
            "day": f"2026-05-{(idx % 28) + 1:02d}",
            "kind": MODE_NAMES,
            "awarded_points": res.awarded_points,
            "consumes_quota": True,
            "result": settlement_result_to_dict(res),
        }
        before = res.after_points
    return {
        "version": 1,
        "total_points": before,
        "level": 6,
        "title": "桃李满园",
        "title_replace_enabled": False,
        "settled": settled,
    }


def test_max_level_title_replacement_toggle(tmp_path):
    store = CryptoStore(root=tmp_path / "max_level")
    store.register(USER, PASSWORD)
    save_user_json(store, USER, PRACTICE_LEDGER_FILE, _build_valid_max_level_ledger())

    locked_summary = get_practice_summary(store, USER)
    assert locked_summary == PracticeSummary(
        points=3000,
        level=6,
        title="桃李满园",
        is_max_level=True,
        current_level_floor=3000,
        next_level_points=None,
        title_replace_enabled=False,
    )
    assert effective_display_name("王辅导员", locked_summary) == "王辅导员"

    enabled_summary = set_title_display_enabled(store, USER, True)
    assert enabled_summary.is_max_level is True
    assert enabled_summary.title == "桃李满园"
    assert enabled_summary.title_replace_enabled is True
    assert effective_display_name("王辅导员", enabled_summary) == "桃李满园"

    # 与敏感库路径读取同一份账本保持完全一致
    vault = SensitiveVault(store, USER)
    vault.unlock(PASSWORD)
    assert vault.practice_points_total() == 3000


def test_corrupt_ledger_silently_falls_back_on_read_and_refuses_overwrite_on_write(env):
    store, vault = env
    rid = _complete_perfect_round(vault)
    vault.settle_practice_round(rid)
    vault.lock()

    ledger_path = user_file(store, USER, PRACTICE_LEDGER_FILE)
    assert ledger_path is not None

    # 1) 密文损坏：只读静默回退 Lv.1，写入抛 StoreCorruptError 且不覆写原字节
    corrupt_bytes = ledger_path.read_bytes()[:-6] + b"broken"
    ledger_path.write_bytes(corrupt_bytes)
    assert get_practice_summary(store, USER) == default_practice_summary()
    with pytest.raises(StoreCorruptError):
        set_title_display_enabled(store, USER, True)
    assert ledger_path.read_bytes() == corrupt_bytes

    # 2) 结构不一致（total_points 与 settled 求和不匹配）：只读静默回退，写入拒绝覆写
    save_user_json(
        store,
        USER,
        PRACTICE_LEDGER_FILE,
        {
            "version": 1,
            "total_points": 9999,
            "level": 6,
            "title": "桃李满园",
            "title_replace_enabled": True,
            "settled": {"r1": {"awarded_points": 100}},
        },
    )
    mismatched_bytes = ledger_path.read_bytes()
    assert get_practice_summary(store, USER) == default_practice_summary()
    with pytest.raises(StoreCorruptError):
        set_title_display_enabled(store, USER, False)
    assert ledger_path.read_bytes() == mismatched_bytes


def test_real_settled_entry_missing_result_rejects_summary_and_toggle(env):
    """真实结算记录仅删除 result（保留积分及总分）时，双路径口径一致拒认且原密文逐字节保留。"""
    store, vault = env
    rid = _complete_perfect_round(vault)
    settled = vault.settle_practice_round(rid)
    assert settled.awarded_points == 100

    # 读取真实结算账本，仅移除该笔记录的 result，保留 awarded_points 与 total_points
    raw_ledger = load_user_json(store, USER, PRACTICE_LEDGER_FILE, default=None, strict=True)
    assert isinstance(raw_ledger, dict)
    assert rid in raw_ledger["settled"]
    del raw_ledger["settled"][rid]["result"]
    assert raw_ledger["settled"][rid]["awarded_points"] == 100
    assert raw_ledger["total_points"] == 100
    save_user_json(store, USER, PRACTICE_LEDGER_FILE, raw_ledger)

    ledger_path = user_file(store, USER, PRACTICE_LEDGER_FILE)
    assert ledger_path is not None
    damaged_bytes = ledger_path.read_bytes()

    # 解锁态敏感库路径报 StoreCorruptError
    with pytest.raises(StoreCorruptError):
        vault.practice_points_total()

    # 锁库后无库密称号摘要静默回退至 Lv.1，展示开关写入报错，原密文逐字节保留
    vault.lock()
    assert get_practice_summary(store, USER) == default_practice_summary()
    with pytest.raises(StoreCorruptError):
        set_title_display_enabled(store, USER, True)
    assert ledger_path.read_bytes() == damaged_bytes


def test_missing_salt_and_invalid_arguments(env):
    store, vault = env
    rid = _complete_perfect_round(vault)
    vault.settle_practice_round(rid)
    vault.lock()

    # 账户不存在 / 空用户名：只读静默回退，写入抛错
    assert get_practice_summary(store, "") == default_practice_summary()
    assert get_practice_summary(store, "ghost-user") == default_practice_summary()
    with pytest.raises(CryptoError):
        set_title_display_enabled(store, "", True)
    with pytest.raises(CryptoError):
        set_title_display_enabled(store, "ghost-user", True)
    with pytest.raises(TypeError):
        set_title_display_enabled(store, USER, 1)  # type: ignore[arg-type]

    # 应用盐缺失：只读静默回退不阻断启动，写入拒绝覆写
    salt = app_salt_path(store.root)
    salt.unlink()
    assert get_practice_summary(store, USER) == default_practice_summary()
    with pytest.raises(StoreCorruptError):
        set_title_display_enabled(store, USER, True)
