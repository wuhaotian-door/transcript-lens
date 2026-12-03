"""v2.1.0 展示名（display_name）加密存储与兼容回归测试。"""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path

import pytest

from core.crypto_store import (
    DISPLAY_NAME_MAX_LEN,
    FILE_GRADES,
    FILE_PROFILE,
    CryptoStore,
    UnknownUserError,
)
from core.recovery import (
    check_recovery_code,
    enable_recovery,
    reset_password_recovery,
)
from core.session_token import load_token, save_token, token_info


@pytest.fixture()
def data_root() -> Path:
    base = Path(__file__).resolve().parents[1] / ".tl_tmp" / "display_name_tests"
    base.mkdir(parents=True, exist_ok=True)
    root = base / f"case_{uuid.uuid4().hex[:10]}"
    root.mkdir()
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


@pytest.fixture()
def store(data_root: Path) -> CryptoStore:
    return CryptoStore(data_root, iterations=2_000)


def test_old_account_falls_back_to_login_username(store: CryptoStore) -> None:
    session = store.register("counselor_a", "pass-123456")
    assert not store.profile_path(session.uid).exists()
    assert store.get_display_name("counselor_a") == "counselor_a"


def test_set_and_persist_display_name_across_restart(
    data_root: Path, store: CryptoStore
) -> None:
    session = store.register("counselor_a", "pass-123456")
    saved = store.set_display_name("counselor_a", "  张辅导员  ")
    assert saved == "张辅导员"

    profile_file = store.profile_path(session.uid)
    assert profile_file.exists()
    assert profile_file.name == FILE_PROFILE
    # 磁盘密文不得包含明文展示名
    raw = profile_file.read_bytes()
    assert "张辅导员".encode("utf-8") not in raw

    # 重新实例化模拟程序重启
    restarted = CryptoStore(data_root, iterations=2_000)
    assert restarted.get_display_name("counselor_a") == "张辅导员"
    # users.json 中的登录用户名保持不变
    assert restarted.load_users().find("counselor_a") is not None
    assert restarted.load_users().find("张辅导员") is None


@pytest.mark.parametrize(
    "bad_value",
    [
        "",
        "   ",
        "\t\n",
        "张\n老师",
        "张\r老师",
        "a" * (DISPLAY_NAME_MAX_LEN + 1),
    ],
)
def test_set_display_name_validation_rejects_invalid_values(
    store: CryptoStore, bad_value: str
) -> None:
    store.register("counselor_a", "pass-123456")
    with pytest.raises(ValueError):
        store.set_display_name("counselor_a", bad_value)


def test_set_display_name_rejects_non_str_and_unknown_user(store: CryptoStore) -> None:
    store.register("counselor_a", "pass-123456")
    with pytest.raises(TypeError):
        store.set_display_name("counselor_a", 123)  # type: ignore[arg-type]
    with pytest.raises(UnknownUserError):
        store.set_display_name("ghost_user", "李老师")
    with pytest.raises(UnknownUserError):
        store.get_display_name("ghost_user")


def test_display_name_boundary_max_length_allowed(store: CryptoStore) -> None:
    store.register("counselor_a", "pass-123456")
    exact = "师" * DISPLAY_NAME_MAX_LEN
    assert store.set_display_name("counselor_a", f" {exact} ") == exact
    assert store.get_display_name("counselor_a") == exact


def test_auto_login_token_and_account_switch_unaffected(
    data_root: Path, store: CryptoStore
) -> None:
    store.register("teacher_one", "pass-one")
    store.register("teacher_two", "pass-two")

    save_token("teacher_one", root=data_root)
    store.set_display_name("teacher_one", "王老师")
    store.set_display_name("teacher_two", "赵老师")

    # 自动登录令牌仍然有效，且可直接读到新展示名
    assert load_token(root=data_root) == "teacher_one"
    info = token_info(root=data_root)
    assert info["valid"] is True
    assert info["username"] == "teacher_one"
    assert store.get_display_name(info["username"]) == "王老师"

    # 切换账号互不串号，原登录名仍可密码登录
    s1 = store.login("teacher_one", "pass-one")
    s2 = store.login("teacher_two", "pass-two")
    assert s1.username == "teacher_one"
    assert s2.username == "teacher_two"
    assert store.get_display_name(s1.username) == "王老师"
    assert store.get_display_name(s2.username) == "赵老师"


def test_recovery_code_still_works_after_display_name_change(
    store: CryptoStore,
) -> None:
    session = store.register("teacher_rec", "old-pass-123")
    store.save(session, FILE_GRADES, {"rows": [{"sid": "2024001", "score": 95}]})
    code = enable_recovery(session, "", store=store)

    # 修改展示名不应影响找回码与加密成绩库
    store.set_display_name("teacher_rec", "陈老师")
    assert check_recovery_code(store, "teacher_rec", code) is True

    recovered_session = reset_password_recovery(
        store, "teacher_rec", code, "new-pass-456"
    )
    assert store.load(recovered_session, FILE_GRADES) == {
        "rows": [{"sid": "2024001", "score": 95}]
    }
    assert store.get_display_name("teacher_rec") == "陈老师"
