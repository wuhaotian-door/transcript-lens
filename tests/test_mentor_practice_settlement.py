from concurrent.futures import ThreadPoolExecutor

import pytest

from core import sensitive_vault as sv_mod
from core.crypto_store import CryptoError, CryptoStore, StoreCorruptError
from core.database import StudentStore
from core.mentor_practice import (
    MODE_NAMES, MODE_PHOTOS, MODE_REVIEW, new_round,
)
from core.sensitive_vault import PRACTICE_LEDGER_FILE, SensitiveVault
from core.user_store import load_user_json, save_user_json, user_file


@pytest.fixture
def vault_env(tmp_path):
    store = CryptoStore(tmp_path, iterations=2000)
    user, password = "synthetic-settle", "Only-for-tests!1"
    store.register(user, password)
    roster = StudentStore(store=store, username=user)
    for sid, name in (("TEST0001", "测试甲"), ("TEST0002", "测试乙"), ("TEST0003", "测试丙")):
        roster.add(sid, name, "测试班")
    vault = SensitiveVault(store, user)
    vault.unlock(password)
    return store, roster, vault, password


def _finish_round(vault: SensitiveVault, *, kind: str, total: int, wrong_count: int) -> dict:
    round_ = new_round("测试班", kind, total)
    q_mode = MODE_PHOTOS if kind == MODE_PHOTOS else MODE_NAMES
    for idx in range(1, total + 1):
        selected = "TEST0002" if idx <= wrong_count else "TEST0001"
        stored = vault.record_practice_answer(round_, idx, q_mode, "TEST0001", selected)
    return stored


def test_complete_settlement_single_atomic_payload_and_idempotent_retry(vault_env):
    store, _, vault, _ = vault_env
    stored = _finish_round(vault, kind=MODE_NAMES, total=4, wrong_count=0)
    assert stored["completed_date"]
    assert stored["settlement_pending"] is True

    first = vault.settle_practice_round(stored["id"])
    assert first.awarded_points == 100
    assert first.perfect_bonus is True
    assert first.before_points == 0 and first.after_points == 100
    assert vault.practice_points_total() == 100
    assert vault.practice_settlement(stored["id"]) == first
    assert vault.pending_practice_settlements() == []

    # 积分入账与无库密摘要在同一次应用级加密载荷中落盘，完全同源、无分叉
    raw_summary = load_user_json(store, vault.username, PRACTICE_LEDGER_FILE, strict=True)
    assert raw_summary["total_points"] == 100
    assert raw_summary["level"] == 1
    assert raw_summary["title"] == "初识杏坛"
    assert raw_summary["title_replace_enabled"] is False
    assert stored["id"] in raw_summary["settled"]

    # 并发或串行重复调用同一 session_id 必须幂等返回原结果，不重复加分
    with ThreadPoolExecutor(max_workers=3) as pool:
        retries = [pool.submit(vault.settle_practice_round, stored["id"]) for _ in range(3)]
        results = [fut.result() for fut in retries]
    assert all(res == first for res in results)
    assert vault.practice_points_total() == 100


def test_settlement_preserves_title_replace_flag(vault_env):
    store, _, vault, _ = vault_env
    first_round = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=0)
    vault.settle_practice_round(first_round["id"])

    # 模拟 M3 开启称呼替换开关后，再完成新一轮结算，开关不被覆盖
    payload = load_user_json(store, vault.username, PRACTICE_LEDGER_FILE, strict=True)
    payload["title_replace_enabled"] = True
    save_user_json(store, vault.username, PRACTICE_LEDGER_FILE, payload)

    second_round = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=0)
    res2 = vault.settle_practice_round(second_round["id"])
    assert res2.after_points == 200 and res2.after_level == 2 and res2.after_title == "青衿识面"

    after = load_user_json(store, vault.username, PRACTICE_LEDGER_FILE, strict=True)
    assert after["total_points"] == 200
    assert after["level"] == 2
    assert after["title"] == "青衿识面"
    assert after["title_replace_enabled"] is True


def test_incomplete_round_cannot_settle_and_does_not_consume_quota(vault_env):
    _, _, vault, _ = vault_env
    partial = new_round("测试班", MODE_NAMES, 4)
    vault.record_practice_answer(partial, 1, MODE_NAMES, "TEST0001", "TEST0001")
    vault.record_practice_answer(partial, 2, MODE_NAMES, "TEST0001", "TEST0002")

    assert vault.pending_practice_settlements() == []
    with pytest.raises(ValueError, match="尚未全部作答完成"):
        vault.settle_practice_round(partial["id"])
    assert vault.practice_points_total() == 0

    # 中途退出不消耗当日常规轮次：随后 3 轮仍全部按 100% 计分
    for expected_after in (100, 200, 300):
        done = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=0)
        res = vault.settle_practice_round(done["id"])
        assert res.daily_multiplier == 1.0 and res.after_points == expected_after


def test_regular_zero_point_round_consumes_daily_quota(vault_env):
    _, _, vault, _ = vault_env
    # 前 3 轮全错：均得 0 分，但每轮都计入当日已用常规轮次
    for _ in range(3):
        zero_round = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=2)
        res = vault.settle_practice_round(zero_round["id"])
        assert res.awarded_points == 0 and res.daily_multiplier == 1.0

    # 第 4 轮应触发 50% 折算（全对 100 -> 50）
    fourth = _finish_round(vault, kind=MODE_PHOTOS, total=2, wrong_count=0)
    res4 = vault.settle_practice_round(fourth["id"])
    assert res4.daily_multiplier == 0.5 and res4.awarded_points == 50

    # 再跑 2 轮占满第 5、6 轮，第 7 轮应封顶 0 分
    for _ in range(2):
        r = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=0)
        assert vault.settle_practice_round(r["id"]).daily_multiplier == 0.5
    seventh = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=0)
    res7 = vault.settle_practice_round(seventh["id"])
    assert res7.awarded_points == 0 and res7.daily_multiplier == 0.0 and "上限" in res7.cap_reason


def test_review_zero_point_round_does_not_consume_daily_quota(vault_env):
    _, _, vault, _ = vault_env
    # 错题巩固全错：得 0 分且不占当日 2 轮计分额度
    zero_rev = _finish_round(vault, kind=MODE_REVIEW, total=10, wrong_count=10)
    res0 = vault.settle_practice_round(zero_rev["id"])
    assert res0.awarded_points == 0

    # 随后两轮答对仍均可正常计分（10 题全对 -> 80 * 0.5 * 0.5 = 20）
    rev1 = _finish_round(vault, kind=MODE_REVIEW, total=10, wrong_count=0)
    rev2 = _finish_round(vault, kind=MODE_REVIEW, total=10, wrong_count=0)
    assert vault.settle_practice_round(rev1["id"]).awarded_points == 20
    assert vault.settle_practice_round(rev2["id"]).awarded_points == 20

    # 第 3 轮有答对才触发 2 轮上限
    rev3 = _finish_round(vault, kind=MODE_REVIEW, total=10, wrong_count=0)
    res3 = vault.settle_practice_round(rev3["id"])
    assert res3.awarded_points == 0 and "2 轮" in res3.cap_reason


def test_write_failure_retains_consistent_pending_and_resumes_after_unlock(vault_env, monkeypatch):
    store, _, vault, password = vault_env
    done = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=0)
    assert vault.pending_practice_settlements() == [done["id"]]

    real_save = sv_mod.save_user_json

    def failing_save(*args, **kwargs):
        raise OSError("模拟统一载荷写入失败")

    monkeypatch.setattr(sv_mod, "save_user_json", failing_save)
    with pytest.raises(OSError, match="模拟统一载荷写入失败"):
        vault.settle_practice_round(done["id"])

    # 失败后账本与摘要均未写入、完全一致且保持待结算
    assert user_file(store, vault.username, PRACTICE_LEDGER_FILE).exists() is False
    assert vault.practice_points_total() == 0
    assert vault.practice_settlement(done["id"]) is None
    assert vault.pending_practice_settlements() == [done["id"]]

    # 锁库并触发监听器清理，恢复写入后重新解锁并幂等续结成功
    locked_events: list[str] = []
    vault.register_lock_listener(lambda: locked_events.append("locked"))
    vault.lock()
    assert locked_events == ["locked"]
    with pytest.raises(CryptoError):
        vault.settle_practice_round(done["id"])
    with pytest.raises(CryptoError):
        vault.practice_points_total()

    monkeypatch.setattr(sv_mod, "save_user_json", real_save)
    vault.unlock(password)
    resumed = vault.resume_pending_settlements()
    assert len(resumed) == 1 and resumed[0].session_id == done["id"]
    assert resumed[0].awarded_points == 100
    assert vault.practice_points_total() == 100
    assert vault.pending_practice_settlements() == []

    # 锁库后应用级摘要仍可读且与已入账积分一致
    vault.lock()
    summary = load_user_json(store, vault.username, PRACTICE_LEDGER_FILE, strict=True)
    assert summary["total_points"] == 100 and summary["title"] == "初识杏坛"


def test_cross_day_retry_anchors_last_answer_date(vault_env):
    store, _, vault, _ = vault_env
    yesterday_ids = []
    for _ in range(3):
        r = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=0)
        rid = r["id"]
        filename = f"sensitive/practice/{rid}.enc"
        stored = vault._read(filename)
        stored["answers"][-1]["at"] = "2026-12-07 23:59:58.100000"
        stored["completed_date"] = "2026-12-07"
        path = store.user_dir(vault._uid) / filename
        path.write_bytes(vault._encode(filename, stored))
        yesterday_ids.append(rid)

    for rid in yesterday_ids:
        res = vault.settle_practice_round(rid)
        assert res.daily_multiplier == 1.0 and res.awarded_points == 100

    today_round = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=0)
    rid_today = today_round["id"]
    filename_today = f"sensitive/practice/{rid_today}.enc"
    stored_today = vault._read(filename_today)
    stored_today["answers"][-1]["at"] = "2026-12-08 08:10:00.000000"
    stored_today["completed_date"] = "2026-12-08"
    (store.user_dir(vault._uid) / filename_today).write_bytes(vault._encode(filename_today, stored_today))

    res_today = vault.settle_practice_round(rid_today)
    assert res_today.daily_multiplier == 1.0 and res_today.awarded_points == 100
    assert vault.practice_points_total() == 400


def test_corrupt_or_empty_existing_ledger_raises_instead_of_overwriting(vault_env):
    store, _, vault, _ = vault_env
    done = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=0)
    vault.settle_practice_round(done["id"])

    # 场景 A：已有账本文件可解密，但载荷为空字典 {} -> 必须抛 StoreCorruptError，绝不按 0 分初始化或静默覆写
    save_user_json(store, vault.username, PRACTICE_LEDGER_FILE, {})
    next_round = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=0)
    with pytest.raises(StoreCorruptError):
        vault.practice_points_total()
    with pytest.raises(StoreCorruptError):
        vault.settle_practice_round(next_round["id"])

    # 场景 B：total_points 类型非法（bool 在 Python 中是 int 子类，需显式拦截）
    save_user_json(store, vault.username, PRACTICE_LEDGER_FILE, {"total_points": True, "settled": {}})
    with pytest.raises(StoreCorruptError):
        vault.practice_points_total()

    # 场景 C：密文字节彻底损坏
    ledger_path = user_file(store, vault.username, PRACTICE_LEDGER_FILE)
    ledger_path.write_bytes(b"corrupted-ciphertext-bytes")
    with pytest.raises(StoreCorruptError):
        vault.practice_points_total()
    with pytest.raises(StoreCorruptError):
        vault.settle_practice_round(done["id"])


def test_legacy_completed_round_is_preserved_without_retroactive_points(vault_env):
    store, _, vault, password = vault_env
    # 模拟升级前（v2.1.0）已完成的旧格式轮次：无 completed_date、无 settlement_pending 标记
    legacy = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=0)
    rid = legacy["id"]
    filename = f"sensitive/practice/{rid}.enc"
    stored = vault._read(filename)
    stored.pop("completed_date", None)
    stored.pop("settlement_pending", None)
    (store.user_dir(vault._uid) / filename).write_bytes(vault._encode(filename, stored))

    # 锁库并重新解锁后，历史答题记录完整保留，但不进入待结算，不追溯补发积分
    vault.lock()
    vault.unlock(password)
    assert any(item["id"] == rid for item in vault.practice_rounds())
    assert vault.pending_practice_settlements() == []
    assert vault.resume_pending_settlements() == []
    assert vault.practice_points_total() == 0

    with pytest.raises(ValueError, match="历史练习记录"):
        vault.settle_practice_round(rid)
    assert vault.practice_points_total() == 0


def test_corrupt_settled_entry_raises_store_corrupt_and_blocks_writes(vault_env):
    store, _, vault, _ = vault_env
    # 先完成并结算当日 3 轮，占满 100% 档配额
    settled_ids = []
    for _ in range(3):
        done = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=0)
        vault.settle_practice_round(done["id"])
        settled_ids.append(done["id"])

    # 将其中一条已结算记录篡改为空字典 {}，模拟单条记录损坏
    payload = load_user_json(store, vault.username, PRACTICE_LEDGER_FILE, strict=True)
    corrupted_id = settled_ids[1]
    payload["settled"][corrupted_id] = {}
    save_user_json(store, vault.username, PRACTICE_LEDGER_FILE, payload)

    ledger_path = user_file(store, vault.username, PRACTICE_LEDGER_FILE)
    before_bytes = ledger_path.read_bytes()

    fourth = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=0)
    with pytest.raises(StoreCorruptError):
        vault.practice_points_total()
    with pytest.raises(StoreCorruptError):
        vault.practice_settlement(corrupted_id)
    with pytest.raises(StoreCorruptError):
        vault.settle_practice_round(corrupted_id)
    with pytest.raises(StoreCorruptError):
        vault.settle_practice_round(fourth["id"])

    # 损坏账本绝不会被覆写，磁盘字节保持原样
    assert ledger_path.read_bytes() == before_bytes

    # 再验证结算详情 result 字段缺失 / 类型错误同样触发 StoreCorruptError
    payload_bad_result = load_user_json(store, vault.username, PRACTICE_LEDGER_FILE, strict=True)
    valid_copy = dict(payload_bad_result["settled"][settled_ids[0]])
    valid_copy["session_id"] = corrupted_id
    bad_result = dict(valid_copy["result"])
    bad_result["session_id"] = corrupted_id
    bad_result.pop("after_points")
    valid_copy["result"] = bad_result
    payload_bad_result["settled"][corrupted_id] = valid_copy
    save_user_json(store, vault.username, PRACTICE_LEDGER_FILE, payload_bad_result)

    with pytest.raises(StoreCorruptError):
        vault.settle_practice_round(fourth["id"])


def test_atomic_replace_failure_preserves_existing_ledger_bytes_and_allows_retry(vault_env, monkeypatch):
    import core.crypto_store as cs_mod

    store, _, vault, _ = vault_env
    first = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=0)
    vault.settle_practice_round(first["id"])

    ledger_path = user_file(store, vault.username, PRACTICE_LEDGER_FILE)
    before_bytes = ledger_path.read_bytes()

    second = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=0)
    real_replace = cs_mod.os.replace

    def failing_replace(src, dst):
        if str(dst) == str(ledger_path):
            raise OSError("模拟原子替换失败")
        return real_replace(src, dst)

    monkeypatch.setattr(cs_mod.os, "replace", failing_replace)
    with pytest.raises(OSError, match="模拟原子替换失败"):
        vault.settle_practice_round(second["id"])

    # 已有账本字节必须原样保留，新轮次保持待结算
    assert ledger_path.read_bytes() == before_bytes
    assert vault.practice_points_total() == 100
    assert vault.pending_practice_settlements() == [second["id"]]

    # 恢复原子替换后重试结算成功入账
    monkeypatch.setattr(cs_mod.os, "replace", real_replace)
    res2 = vault.settle_practice_round(second["id"])
    assert res2.awarded_points == 100 and res2.after_points == 200
    assert vault.practice_points_total() == 200
    assert vault.pending_practice_settlements() == []


def test_ledger_rejects_kind_points_quota_mismatch_and_preserves_bytes(vault_env):
    store, _, vault, _ = vault_env
    # 先完成当日 3 轮常规练习（每轮 100 分）
    settled_ids = []
    for _ in range(3):
        done = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=0)
        vault.settle_practice_round(done["id"])
        settled_ids.append(done["id"])

    ledger_path = user_file(store, vault.username, PRACTICE_LEDGER_FILE)
    fourth = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=0)

    # 场景 1：仅把第 2 轮常规记录的 kind 篡改为错题巩固（保留 100 分，超出 review 上限 40 分）
    original_payload = load_user_json(store, vault.username, PRACTICE_LEDGER_FILE, strict=True)
    tampered_kind = {
        **original_payload,
        "settled": {
            rid: ({**rec, "kind": MODE_REVIEW} if rid == settled_ids[1] else dict(rec))
            for rid, rec in original_payload["settled"].items()
        },
    }
    save_user_json(store, vault.username, PRACTICE_LEDGER_FILE, tampered_kind)
    before_bytes = ledger_path.read_bytes()

    with pytest.raises(StoreCorruptError):
        vault.settle_practice_round(fourth["id"])
    assert ledger_path.read_bytes() == before_bytes


    # 场景 2：常规模式记录的 consumes_quota 被篡改为 False
    tampered_quota = {
        **original_payload,
        "settled": {
            rid: ({**rec, "consumes_quota": False} if rid == settled_ids[0] else dict(rec))
            for rid, rec in original_payload["settled"].items()
        },
    }
    save_user_json(store, vault.username, PRACTICE_LEDGER_FILE, tampered_quota)
    before_bytes = ledger_path.read_bytes()

    with pytest.raises(StoreCorruptError):
        vault.settle_practice_round(fourth["id"])
    assert ledger_path.read_bytes() == before_bytes


    # 场景 3：累计 total_points 与各条 settled 明细积分之和不一致
    tampered_total = {**original_payload, "total_points": 999}
    save_user_json(store, vault.username, PRACTICE_LEDGER_FILE, tampered_total)
    before_bytes = ledger_path.read_bytes()

    with pytest.raises(StoreCorruptError):
        vault.settle_practice_round(fourth["id"])
    assert ledger_path.read_bytes() == before_bytes


    # 场景 4：错题巩固全错记录（awarded=0）若 consumes_quota 被篡改为 True，同样拦截
    save_user_json(store, vault.username, PRACTICE_LEDGER_FILE, original_payload)
    zero_rev = _finish_round(vault, kind=MODE_REVIEW, total=4, wrong_count=4)
    vault.settle_practice_round(zero_rev["id"])
    with_zero_rev = load_user_json(store, vault.username, PRACTICE_LEDGER_FILE, strict=True)
    with_zero_rev["settled"][zero_rev["id"]]["consumes_quota"] = True
    save_user_json(store, vault.username, PRACTICE_LEDGER_FILE, with_zero_rev)
    before_bytes = ledger_path.read_bytes()

    with pytest.raises(StoreCorruptError):
        vault.settle_practice_round(fourth["id"])
    assert ledger_path.read_bytes() == before_bytes


def test_hyphenated_and_hex_uuid_settlement_idempotency_and_legacy_file_compat(vault_env):
    from uuid import UUID, uuid4

    store, _, vault, _ = vault_env

    # 场景 1：新建轮次传入带连字符的标准 UUID，存盘与结算自动规范化，且两种写法交替重试严格幂等
    raw_uuid = str(uuid4())
    hex_uuid = UUID(raw_uuid).hex
    round_a = new_round("测试班", MODE_NAMES, 2)
    round_a["id"] = raw_uuid
    for idx in (1, 2):
        stored_a = vault.record_practice_answer(round_a, idx, MODE_NAMES, "TEST0001", "TEST0001")
    assert stored_a["id"] == hex_uuid
    assert vault.pending_practice_settlements() == [hex_uuid]

    res1 = vault.settle_practice_round(raw_uuid)
    assert res1.session_id == hex_uuid
    assert res1.awarded_points == 100
    assert vault.practice_points_total() == 100
    assert vault.pending_practice_settlements() == []

    # 无连字符 hex、带连字符标准 UUID、大写带连字符 UUID 交替重试与查询均不抛 StoreCorruptError
    assert vault.settle_practice_round(hex_uuid) == res1
    assert vault.settle_practice_round(raw_uuid) == res1
    assert vault.settle_practice_round(f" {raw_uuid.upper()} ") == res1
    assert vault.practice_settlement(raw_uuid) == res1
    assert vault.practice_settlement(hex_uuid) == res1
    assert vault.practice_points_total() == 100

    # 场景 2：已落盘的 .enc 文件内部 id 为带连字符 UUID 时，结算前仍统一规范化并写入一致账本
    round_b = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=0)
    hex_b = round_b["id"]
    hyphen_b = str(UUID(hex_b))
    filename_b = f"sensitive/practice/{hex_b}.enc"
    disk_b = vault._read(filename_b)
    disk_b["id"] = hyphen_b
    (store.user_dir(vault._uid) / filename_b).write_bytes(vault._encode(filename_b, disk_b))

    assert vault.pending_practice_settlements() == [hex_b]
    res_b1 = vault.settle_practice_round(hyphen_b)
    assert res_b1.session_id == hex_b
    assert res_b1.awarded_points == 100 and res_b1.after_points == 200
    assert vault.settle_practice_round(hex_b) == res_b1
    assert vault.settle_practice_round(hyphen_b) == res_b1
    assert vault.practice_points_total() == 200
    assert vault.pending_practice_settlements() == []

    # 场景 3：磁盘练习记录内部 id 与文件名不一致或损坏时，拒绝结算并抛 StoreCorruptError
    round_c = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=0)
    hex_c = round_c["id"]
    filename_c = f"sensitive/practice/{hex_c}.enc"
    disk_c = vault._read(filename_c)
    disk_c["id"] = uuid4().hex
    (store.user_dir(vault._uid) / filename_c).write_bytes(vault._encode(filename_c, disk_c))
    with pytest.raises(StoreCorruptError):
        vault.settle_practice_round(hex_c)

    disk_c["id"] = "not-a-valid-uuid"
    (store.user_dir(vault._uid) / filename_c).write_bytes(vault._encode(filename_c, disk_c))
    with pytest.raises(StoreCorruptError):
        vault.settle_practice_round(hex_c)


def test_same_day_pending_round_keeps_quota_order_for_regular_mode(vault_env, monkeypatch):
    """常规模式：第 3 轮写账失败挂起后，第 4 轮先结算不得抢占第 3 轮的 100% 档位。"""
    _, _, vault, _ = vault_env
    for _ in range(2):
        r = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=0)
        assert vault.settle_practice_round(r["id"]).awarded_points == 100

    # 第 3 轮完成但写账失败挂起
    r3 = _finish_round(vault, kind=MODE_NAMES, total=2, wrong_count=0)
    real_save = sv_mod.save_user_json
    monkeypatch.setattr(
        sv_mod,
        "save_user_json",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("模拟第3轮写账失败")),
    )
    with pytest.raises(OSError, match="模拟第3轮写账失败"):
        vault.settle_practice_round(r3["id"])
    monkeypatch.setattr(sv_mod, "save_user_json", real_save)

    # 第 4 轮随后完成并先结算 -> 必须按第 4 轮 50% 档拿 50 分
    r4 = _finish_round(vault, kind=MODE_PHOTOS, total=2, wrong_count=0)
    res4 = vault.settle_practice_round(r4["id"])
    assert res4.daily_multiplier == 0.5 and res4.awarded_points == 50

    # 再重试第 3 轮 -> 必须仍按第 3 轮 100% 档拿 100 分，不被第 4 轮挤压
    res3 = vault.settle_practice_round(r3["id"])
    assert res3.daily_multiplier == 1.0 and res3.awarded_points == 100
    assert vault.practice_points_total() == 350
    assert vault.pending_practice_settlements() == []


def test_same_day_pending_round_keeps_quota_order_for_review_mode(vault_env, monkeypatch):
    """错题巩固模式：第 2 轮挂起时第 3 轮先结算应封顶 0 分；第 2 轮全错挂起则不占额度。"""
    _, _, vault, _ = vault_env
    # 2 题全对错题巩固：基础 80 * 0.5 * (2/20) = 4 分
    rev1 = _finish_round(vault, kind=MODE_REVIEW, total=2, wrong_count=0)
    assert vault.settle_practice_round(rev1["id"]).awarded_points == 4

    # 第 2 轮（答对）写账失败挂起
    rev2 = _finish_round(vault, kind=MODE_REVIEW, total=2, wrong_count=0)
    real_save = sv_mod.save_user_json
    monkeypatch.setattr(
        sv_mod,
        "save_user_json",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("模拟错题第2轮写账失败")),
    )
    with pytest.raises(OSError, match="模拟错题第2轮写账失败"):
        vault.settle_practice_round(rev2["id"])
    monkeypatch.setattr(sv_mod, "save_user_json", real_save)

    # 第 3 轮先结算 -> 第 1、2 轮已占满当日 2 轮计分额度，第 3 轮应得 0 分
    rev3 = _finish_round(vault, kind=MODE_REVIEW, total=2, wrong_count=0)
    res3 = vault.settle_practice_round(rev3["id"])
    assert res3.awarded_points == 0 and "2 轮" in res3.cap_reason

    # 重试第 2 轮 -> 应拿回第 2 轮应得的 4 分
    res2 = vault.settle_practice_round(rev2["id"])
    assert res2.awarded_points == 4
    assert vault.practice_points_total() == 8
    assert vault.pending_practice_settlements() == []


def test_same_day_pending_zero_review_round_does_not_block_later_review_round(vault_env):
    """错题巩固模式：同日更早完成但全错的挂起轮次不消耗额度，后续轮次可正常拿分。"""
    _, _, vault, _ = vault_env
    rev1 = _finish_round(vault, kind=MODE_REVIEW, total=2, wrong_count=0)
    assert vault.settle_practice_round(rev1["id"]).awarded_points == 4

    # 第 2 轮全错且挂起未结算 -> 不占当日 2 轮额度
    rev_zero = _finish_round(vault, kind=MODE_REVIEW, total=2, wrong_count=2)
    # 第 3 轮答对先结算 -> 仍应占用第 2 轮额度得 4 分
    rev_next = _finish_round(vault, kind=MODE_REVIEW, total=2, wrong_count=0)
    res_next = vault.settle_practice_round(rev_next["id"])
    assert res_next.awarded_points == 4

    res_zero = vault.settle_practice_round(rev_zero["id"])
    assert res_zero.awarded_points == 0
    assert vault.practice_points_total() == 8


