"""v2.2.0 前端 F4：导师刷题纯 QPainter 动效、跨级结算页与锁库联动测试。"""

from __future__ import annotations

import ast
import base64
import inspect
import os
import re
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QBuffer, QIODevice, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QGraphicsOpacityEffect, QLabel, QPushButton

from core import sensitive_vault as sv_mod
from core.crypto_store import CryptoStore
from core.database import StudentStore
from core.mentor_practice import (
    MODE_NAMES,
    MODE_PHOTOS,
    SettlementResult,
    new_round,
)
from core.sensitive_vault import SensitiveVault
from ui import mentor_practice_dialog as dlg_mod
from ui.materials import (
    STATE_ENV,
    BreathingIndicator,
    breathing_clock,
    is_breathing_clock_suspended,
    reset_materials_runtime_for_tests,
)
from ui.mentor_practice_dialog import (
    PARTICLE_COUNT,
    PARTICLE_DURATION_MS,
    PracticeDialog,
    build_level_segments,
)
from ui.pages import mentor_page as mentor_page_mod
from ui.pages.mentor_page import MentorPage

REPO_ROOT = Path(__file__).resolve().parents[1]
_MARKDOWN_PATTERNS = ("**", "__", "`")
_VERSION_LITERAL_RE = re.compile(r"^v?\d+\.\d+(?:\.\d+)*$")
_HEX_COLOR_RE = re.compile(r"#[0-9A-Fa-f]{6}\b")
_REVIVED_STEMS = ("activation", "activate", "active_version", "activated_year")
_QT_API_IDENTIFIER_ALLOWLIST = frozenset({"activatewindow", "itemactivated", "activated"})


def _has_disallowed_emoji(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if code >= 0x1F000 or code in (0xFE0F, 0x200D) or (0x2600 <= code <= 0x27BF):
            return True
    return False


def _make_photo_bytes(rgb: tuple[int, int, int]) -> bytes:
    img = QImage(96, 120, QImage.Format.Format_RGB32)
    img.fill(QColor(*rgb))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    assert img.save(buf, "PNG")
    return bytes(buf.data())


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    prev_qss = app.styleSheet()
    qss = (REPO_ROOT / "ui" / "styles.qss").read_text(encoding="utf-8")
    app.setStyleSheet(qss)
    yield app
    app.setStyleSheet(prev_qss)


@pytest.fixture(autouse=True)
def clean_materials(tmp_path, monkeypatch):
    monkeypatch.setenv(STATE_ENV, str(tmp_path / "ui_state.ini"))
    reset_materials_runtime_for_tests()
    yield
    reset_materials_runtime_for_tests()


@pytest.fixture
def practice_env(tmp_path):
    store = CryptoStore(tmp_path / "vault_root", iterations=2000)
    user, password = "mentor-ui-tester", "Only-for-tests!1"
    store.register(user, password)
    roster = StudentStore(store=store, username=user)
    photos = {
        "S001": ("测试甲", (52, 118, 214)),
        "S002": ("测试乙", (42, 168, 128)),
        "S003": ("测试丙", (214, 134, 48)),
        "S004": ("测试丁", (156, 86, 198)),
    }
    vault = SensitiveVault(store, user)
    vault.unlock(password)
    students: dict[str, tuple[dict, bytes]] = {}
    for sid, (name, rgb) in photos.items():
        roster.add(sid, name, "软工2401")
        raw_photo = _make_photo_bytes(rgb)
        encoded = base64.b64encode(raw_photo).decode("ascii")
        vault.update(sid, lambda data, ph=encoded: data.update(photo=ph))
        row = {
            "student_id": f"sid:{sid}",
            "name": name,
            "class_name": "软工2401",
        }
        students[sid] = (row, raw_photo)
    return store, vault, password, students


def _pump_until(app: QApplication, predicate, timeout_s: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    app.processEvents()
    return bool(predicate())


def _select_answer_and_wait(app: QApplication, dialog: PracticeDialog, *, choose_correct: bool) -> None:
    target = dialog.target
    idx = next(
        i
        for i, sid in enumerate(dialog.choices)
        if (sid == target) is choose_correct
    )
    dialog.options[idx].click()
    assert _pump_until(app, lambda: (not dialog._busy) and dialog.next.isEnabled(), timeout_s=3.0)


# --------------------------------------------------------------------------- #
# 静态红线与 import 零副作用
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("module", (dlg_mod, mentor_page_mod))
def test_mentor_ui_static_redlines_and_zero_import_side_effect(module):
    reset_materials_runtime_for_tests()
    assert breathing_clock(create=False) is None

    path = Path(inspect.getsourcefile(module))
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)

    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None)
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                docstrings.add(id(body[0].value))

    if module is dlg_mod:
        assert _HEX_COLOR_RE.findall(source) == [], f"{path.name} 不得硬编码 hex 色值，必须从 ui.tokens 导入"
    else:
        strip_src = inspect.getsource(mentor_page_mod._PracticeOverviewStrip)
        assert _HEX_COLOR_RE.findall(strip_src) == [], "_PracticeOverviewStrip 不得硬编码 hex 色值"

    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "QGraphicsOpacityEffect":
            raise AssertionError(f"{path.name} 禁止引用 QGraphicsOpacityEffect")
        if isinstance(node, ast.Attribute) and node.attr in ("graphicsEffect", "setGraphicsEffect"):
            raise AssertionError(f"{path.name} 禁止调用 {node.attr}")
        for attr in ("id", "attr", "arg", "name"):
            val = getattr(node, attr, None)
            if isinstance(val, str):
                low = val.lower()
                if low in _QT_API_IDENTIFIER_ALLOWLIST:
                    continue
                assert not any(stem in low for stem in _REVIVED_STEMS), f"{path.name} 禁止标识符 {val}"
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value
            if id(node) not in docstrings:
                assert "激活" not in text, f"{path.name} 文案禁止出现激活字样"
                assert not _VERSION_LITERAL_RE.match(text.strip()), f"{path.name} 禁止硬编码版本号 {text!r}"
                assert not _has_disallowed_emoji(text), f"{path.name} 禁止 emoji: {text!r}"
                for mark in _MARKDOWN_PATTERNS:
                    assert mark not in text, f"{path.name} 界面文案禁止 Markdown 记号 {mark!r}: {text!r}"


# --------------------------------------------------------------------------- #
# 开局倒计时 + skip_countdown + 呼吸时钟避让
# --------------------------------------------------------------------------- #


def test_countdown_stage_skip_switch_and_breathing_clock_pairing(qapp, practice_env):
    _, vault, _, students = practice_env
    targets = [("S001", MODE_NAMES), ("S002", MODE_NAMES)]

    # 外部挂一个可见呼吸订阅者并放开 offscreen，验证倒计时期间真实暂停与恢复
    dot = BreathingIndicator("primary")
    dot.show()
    qapp.processEvents()
    clock = breathing_clock(create=False)
    assert clock is not None
    clock.allow_offscreen = True
    assert clock.is_running is True

    # 1. skip_countdown=True 直通第 1 题，不进入倒计时页
    direct = PracticeDialog(None, vault, new_round("软工2401", MODE_NAMES, 2), targets, students, skip_countdown=True)
    try:
        assert direct.stack.currentIndex() == 1
        assert direct.is_countdown_active is False
        assert is_breathing_clock_suspended() is False
        assert clock.is_running is True
    finally:
        direct.close()
        direct.deleteLater()
        qapp.processEvents()

    # 2. skip_countdown=False 展示纯 QPainter 3-2-1 倒计时，期间暂停呼吸时钟，结束成对恢复
    dlg = PracticeDialog(None, vault, new_round("软工2401", MODE_NAMES, 2), targets, students, skip_countdown=False)
    try:
        assert dlg.stack.currentIndex() == 0
        assert dlg.is_countdown_active is True
        assert is_breathing_clock_suspended() is False

        dlg.show()
        qapp.processEvents()
        assert dlg.stack.currentIndex() == 0
        assert dlg.countdown_widget.is_running is True
        assert is_breathing_clock_suspended() is True
        assert clock.is_running is False

        img_3 = dlg.countdown_widget.grab().toImage()
        assert dlg.countdown_widget.step_for_test(900) == 2
        qapp.processEvents()
        img_2 = dlg.countdown_widget.grab().toImage()
        assert img_3 != img_2, "倒计时从 3 到 2 画面必须发生变化"

        assert dlg.countdown_widget.step_for_test(1800) == 1
        assert dlg.countdown_widget.step_for_test(2600) == 0
        qapp.processEvents()

        assert dlg.stack.currentIndex() == 1
        assert dlg.is_countdown_active is False
        assert is_breathing_clock_suspended() is False
        assert clock.is_running is True
    finally:
        dlg.close()
        dlg.deleteLater()
        dot.close()
        dot.deleteLater()
        qapp.processEvents()

    assert is_breathing_clock_suspended() is False


def test_closing_dialog_mid_countdown_restores_breathing_clock(qapp, practice_env):
    _, vault, _, students = practice_env
    targets = [("S001", MODE_NAMES), ("S002", MODE_NAMES)]

    dlg = PracticeDialog(None, vault, new_round("软工2401", MODE_NAMES, 2), targets, students, skip_countdown=False)
    dlg.show()
    qapp.processEvents()
    assert is_breathing_clock_suspended() is True
    dlg.reject()
    qapp.processEvents()
    assert is_breathing_clock_suspended() is False
    dlg.deleteLater()
    qapp.processEvents()


# --------------------------------------------------------------------------- #
# 答错水平抖动（geometry 不变）与像素位移
# --------------------------------------------------------------------------- #


def test_wrong_answer_painter_shake_keeps_geometry_invariant(qapp, practice_env):
    _, vault, _, students = practice_env
    targets = [("S001", MODE_NAMES), ("S002", MODE_NAMES)]
    dlg = PracticeDialog(None, vault, new_round("软工2401", MODE_NAMES, 2), targets, students, skip_countdown=True)
    dlg.show()
    qapp.processEvents()

    try:
        baseline_geos = [QRect(btn.geometry()) for btn in dlg.options]
        wrong_idx = next(i for i, sid in enumerate(dlg.choices) if sid != dlg.target)
        wrong_btn = dlg.options[wrong_idx]

        _select_answer_and_wait(qapp, dlg, choose_correct=False)
        assert wrong_btn.property("answerState") == "wrong"
        assert wrong_btn.is_shaking is True
        assert is_breathing_clock_suspended() is True

        # 验证步进偏移期间像素产生真实水平位移，但所有按钮 geometry 恒定不变
        wrong_btn.step_shake_for_test(0.0)
        qapp.processEvents()
        img_center = wrong_btn.grab().toImage()
        offset = wrong_btn.step_shake_for_test(0.10)
        assert abs(offset) >= 1.5
        qapp.processEvents()
        img_shifted = wrong_btn.grab().toImage()

        for btn, geo in zip(dlg.options, baseline_geos):
            assert btn.geometry() == geo, "答错水平抖动不得改变任何按钮的 geometry()"
        diff = sum(
            1
            for y in range(0, img_center.height(), 2)
            for x in range(0, img_center.width(), 2)
            if img_center.pixel(x, y) != img_shifted.pixel(x, y)
        )
        assert diff > 0, "painter.translate 抖动应引起按钮画面像素偏移"

        # 等待抖动自然结束，验证回归零偏移且恢复呼吸时钟
        assert _pump_until(qapp, lambda: not wrong_btn.is_shaking, timeout_s=1.2)
        assert wrong_btn.shake_offset == 0.0
        assert is_breathing_clock_suspended() is False
        for btn, geo in zip(dlg.options, baseline_geos):
            assert btn.geometry() == geo

        # 中途退出不入账、不占额度
        dlg.reject()
        qapp.processEvents()
        assert vault.practice_points_total() == 0
        assert vault.pending_practice_settlements() == []
    finally:
        dlg.close()
        dlg.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 跨级进度条（先蓄满旧等级再进余量）与全对 1.6s <=30 粒子特效
# --------------------------------------------------------------------------- #


def test_build_level_segments_fills_old_level_before_entering_next():
    res = SettlementResult(
        session_id="seg-test",
        correct=20,
        wrong=0,
        total=20,
        awarded_points=450,
        daily_multiplier=1.0,
        cap_reason="",
        before_points=150,
        after_points=600,
        before_level=1,
        after_level=3,
        before_title="初识杏坛",
        after_title="明眸记名",
        perfect_bonus=True,
    )
    segs = build_level_segments(res)
    assert len(segs) == 3
    assert (segs[0].level, segs[0].start_ratio, segs[0].end_ratio) == (1, pytest.approx(0.75), 1.0)
    assert (segs[1].level, segs[1].start_ratio, segs[1].end_ratio) == (2, 0.0, 1.0)
    assert (segs[2].level, segs[2].start_ratio, segs[2].end_ratio) == (3, 0.0, pytest.approx(0.2))


def test_perfect_settlement_cross_level_progress_and_particles_auto_hide(qapp, practice_env):
    _, vault, _, students = practice_env

    # 先完成一轮全对积攒 100 分（仍处于 Lv.1 100/200）
    seed_round = new_round("软工2401", MODE_NAMES, 2)
    for idx in (1, 2):
        vault.record_practice_answer(seed_round, idx, MODE_NAMES, "S001", "S001")
    vault.settle_practice_round(seed_round["id"])
    assert vault.practice_points_total() == 100

    # 再打一轮 2 题全对（+100 分 -> 200 分，恰好从 Lv.1 跨入 Lv.2 青衿识面）
    targets = [("S001", MODE_NAMES), ("S002", MODE_PHOTOS)]
    details_calls: list[dict] = []
    dlg = PracticeDialog(
        None,
        vault,
        new_round("软工2401", MODE_NAMES, 2),
        targets,
        students,
        skip_countdown=True,
        on_view_details=lambda round_obj, _parent: details_calls.append(round_obj),
    )
    dlg.show()
    qapp.processEvents()

    try:
        _select_answer_and_wait(qapp, dlg, choose_correct=True)
        dlg.next.click()
        qapp.processEvents()
        _select_answer_and_wait(qapp, dlg, choose_correct=True)

        assert dlg.settlement_result is not None
        assert dlg.settlement_result.awarded_points == 100
        assert dlg.settlement_result.perfect_bonus is True
        assert dlg.settlement_result.before_level == 1
        assert dlg.settlement_result.after_level == 2

        # 进入结算页：验证全对粒子数量 <=30、1.6s 时长与跨级进度条先蓄满再进余量
        dlg.next.click()
        qapp.processEvents()
        assert dlg.stack.currentIndex() == 2

        sview = dlg.settlement_view
        assert sview.details_button.isVisible()
        sview.details_button.click()
        qapp.processEvents()
        assert len(details_calls) == 1

        particles = sview.particles_overlay
        assert particles.particle_count == PARTICLE_COUNT <= 30
        assert particles.duration_ms == PARTICLE_DURATION_MS == 1600
        assert particles.is_animating is True
        assert particles.isVisible() is True
        assert is_breathing_clock_suspended() is True

        # 验证进度条在跨级前先蓄满 Lv.1 到 1.0，再跨入 Lv.2
        bar = sview.progress_bar
        bar.set_progress_for_test(0.35)
        qapp.processEvents()
        assert bar.displayed_level == 1
        assert bar.displayed_ratio > 0.70

        bar.set_progress_for_test(0.95)
        qapp.processEvents()
        assert bar.displayed_level == 2
        assert bar.displayed_title == "青衿识面"

        # 真实等待超过 1.6s，确认全对粒子自动停止并隐藏，同时所有动画结束后呼吸时钟恢复
        assert _pump_until(
            qapp,
            lambda: (not particles.is_animating) and (not bar.is_animating),
            timeout_s=2.6,
        )
        assert particles.isVisible() is False
        assert is_breathing_clock_suspended() is False
        assert sview.awarded_label.text() == "+100 分"
        assert "Lv.1 初识杏坛 -> Lv.2 青衿识面" in sview.level_change_label.text()

        # 全程零 QGraphicsOpacityEffect
        for w in [dlg, *dlg.findChildren(type(dlg.stack)), *dlg.findChildren(QPushButton), *dlg.findChildren(QLabel)]:
            assert not isinstance(w.graphicsEffect(), QGraphicsOpacityEffect)
    finally:
        dlg.close()
        dlg.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 最后一题结算失败原地重试（同 session_id）+ 锁库联动彻底清理
# --------------------------------------------------------------------------- #


def test_retry_settlement_same_session_id_and_lock_clears_state(qapp, practice_env, monkeypatch):
    _, vault, _, students = practice_env
    targets = [("S001", MODE_NAMES), ("S002", MODE_NAMES)]
    round_obj = new_round("软工2401", MODE_NAMES, 2)
    session_id = round_obj["id"]

    real_save = sv_mod.save_user_json
    fail_once = {"armed": True}

    def flaky_save(*args, **kwargs):
        if fail_once["armed"]:
            fail_once["armed"] = False
            raise OSError("模拟积分账本写入失败")
        return real_save(*args, **kwargs)

    monkeypatch.setattr(sv_mod, "save_user_json", flaky_save)

    dlg = PracticeDialog(
        None,
        vault,
        round_obj,
        targets,
        students,
        skip_countdown=True,
        on_view_details=lambda _r, _p: None,
    )
    dlg.show()
    qapp.processEvents()

    try:
        _select_answer_and_wait(qapp, dlg, choose_correct=True)
        dlg.next.click()
        qapp.processEvents()
        # 第 2 题保存成功，但随后的账本结算触发 OSError
        _select_answer_and_wait(qapp, dlg, choose_correct=True)

        assert dlg.settlement_result is None
        assert dlg.pending_settlement_session_id == session_id
        assert vault.pending_practice_settlements() == [session_id]

        dlg.next.click()
        qapp.processEvents()
        assert dlg.stack.currentIndex() == 2
        sview = dlg.settlement_view
        assert sview.retry_button.isVisible() is True
        assert sview.details_button.isVisible() is True
        assert "模拟积分账本写入失败" in sview.error_label.text()

        # 点击「重试结算」保留同一 session_id 幂等成功
        sview.retry_button.click()
        assert _pump_until(qapp, lambda: (not dlg._busy) and dlg.settlement_result is not None, timeout_s=3.0)
        assert dlg.settlement_result.session_id == session_id
        assert dlg.pending_settlement_session_id == ""
        assert vault.practice_points_total() == 100
        assert vault.pending_practice_settlements() == []
        assert sview.retry_button.isVisible() is False

        assert _pump_until(qapp, lambda: not sview.particles_overlay.is_animating, timeout_s=2.4)
    finally:
        dlg.close()
        dlg.deleteLater()
        qapp.processEvents()


def test_vault_lock_aborts_timers_animations_memory_and_retry_context(qapp, practice_env, monkeypatch):
    _, vault, password, students = practice_env
    targets = [("S001", MODE_NAMES), ("S002", MODE_NAMES)]

    # 场景 A：倒计时进行中触发 vault.lock()
    dlg_cd = PracticeDialog(None, vault, new_round("软工2401", MODE_NAMES, 2), targets, students, skip_countdown=False)
    dlg_cd.show()
    qapp.processEvents()
    assert dlg_cd.countdown_widget.is_running is True
    assert is_breathing_clock_suspended() is True
    before_listeners = len(vault._lock_listeners)
    assert before_listeners >= 1

    vault.lock()
    qapp.processEvents()
    assert dlg_cd.is_locked_aborted is True
    assert dlg_cd.isVisible() is False
    assert dlg_cd.countdown_widget.is_running is False
    assert dlg_cd.students == {}
    assert dlg_cd.targets == []
    assert dlg_cd.choices == []
    assert dlg_cd.photo.pixmap().isNull()
    assert all(opt.icon().isNull() and opt.text() == "" for opt in dlg_cd.options)
    assert is_breathing_clock_suspended() is False
    assert dlg_cd._on_vault_locked not in vault._lock_listeners
    dlg_cd.deleteLater()
    qapp.processEvents()

    # 场景 B：待重试结算态触发 vault.lock()，立刻取消重试上下文并清空数据
    vault.unlock(password)
    real_save = sv_mod.save_user_json

    def always_fail(*_args, **_kwargs):
        raise OSError("模拟锁库前故障")

    monkeypatch.setattr(sv_mod, "save_user_json", always_fail)
    dlg_retry = PracticeDialog(None, vault, new_round("软工2401", MODE_NAMES, 2), targets, students, skip_countdown=True)
    dlg_retry.show()
    qapp.processEvents()

    _select_answer_and_wait(qapp, dlg_retry, choose_correct=True)
    dlg_retry.next.click()
    qapp.processEvents()
    _select_answer_and_wait(qapp, dlg_retry, choose_correct=True)
    dlg_retry.next.click()
    qapp.processEvents()
    assert dlg_retry.stack.currentIndex() == 2
    assert dlg_retry.pending_settlement_session_id

    monkeypatch.setattr(sv_mod, "save_user_json", real_save)
    vault.lock()
    qapp.processEvents()
    assert dlg_retry.is_locked_aborted is True
    assert dlg_retry.isVisible() is False
    assert dlg_retry.pending_settlement_session_id == ""
    assert dlg_retry.students == {}
    assert is_breathing_clock_suspended() is False
    # 场景 C：结算动效与全对粒子播放过程中触发 vault.lock()，立刻停止动画并恢复呼吸时钟
    vault.unlock(password)
    dlg_anim = PracticeDialog(None, vault, new_round("软工2401", MODE_NAMES, 2), targets, students, skip_countdown=True)
    dlg_anim.show()
    qapp.processEvents()
    _select_answer_and_wait(qapp, dlg_anim, choose_correct=True)
    dlg_anim.next.click()
    qapp.processEvents()
    _select_answer_and_wait(qapp, dlg_anim, choose_correct=True)
    dlg_anim.next.click()
    qapp.processEvents()
    assert dlg_anim.settlement_view.particles_overlay.is_animating is True
    assert is_breathing_clock_suspended() is True

    vault.lock()
    qapp.processEvents()
    assert dlg_anim.is_locked_aborted is True
    assert dlg_anim.isVisible() is False
    assert dlg_anim.settlement_view.particles_overlay.is_animating is False
    assert dlg_anim.settlement_view.particles_overlay.isVisible() is False
    assert dlg_anim.settlement_view.progress_bar.is_animating is False
    assert is_breathing_clock_suspended() is False
    dlg_anim.deleteLater()
    qapp.processEvents()


# --------------------------------------------------------------------------- #
# MentorPage 解锁自动续结与积分概览条联动
# --------------------------------------------------------------------------- #


def test_mentor_page_auto_resumes_pending_settlements_and_clears_on_lock(qapp, practice_env):
    _, vault, password, _ = practice_env

    # 遗留一轮待结算记录后锁库
    pending_round = new_round("软工2401", MODE_NAMES, 2)
    vault.record_practice_answer(pending_round, 1, MODE_NAMES, "S001", "S001")
    vault.record_practice_answer(pending_round, 2, MODE_NAMES, "S002", "S002")
    assert vault.pending_practice_settlements() == [pending_round["id"]]
    assert vault.practice_points_total() == 0
    vault.lock()

    page = MentorPage()
    page.set_vault(vault)
    page.show()
    qapp.processEvents()

    try:
        # 锁定态不泄露积分
        assert page.overview_strip.overview_points is None
        assert page.overview_strip.overview_title == ""

        # 解锁后同步锁态：自动调用 resume_pending_settlements 并更新概览
        vault.unlock(password)
        page.sync_vault_state()
        qapp.processEvents()

        assert vault.pending_practice_settlements() == []
        assert vault.practice_points_total() == 100
        assert page.overview_strip.overview_points == 100
        assert page.overview_strip.overview_level == 1
        assert page.overview_strip.overview_title == "初识杏坛"
        assert "100" in page.status.text()

        # 锁库后立即清零概览缓存
        vault.lock()
        page.sync_vault_state()
        qapp.processEvents()
        assert page.overview_strip.overview_points is None
        assert page.overview_strip.overview_title == ""
        assert page.status.text() == ""
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 150% DPI 真实缩放像素渲染校验（独立子进程设定 QT_SCALE_FACTOR=1.5）
# --------------------------------------------------------------------------- #


def test_mentor_practice_ui_renders_cleanly_at_150_dpi_subprocess(tmp_path):
    script = f"""
import base64
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_SCALE_FACTOR"] = "1.5"

from pathlib import Path
from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QGraphicsOpacityEffect, QWidget

from core.crypto_store import CryptoStore
from core.database import StudentStore
from core.mentor_practice import MODE_NAMES, SettlementResult, new_round
from core.sensitive_vault import SensitiveVault
from ui.mentor_practice_dialog import PracticeDialog
from ui.pages.mentor_page import MentorPage

def make_png(rgb):
    img = QImage(96, 120, QImage.Format.Format_RGB32)
    img.fill(QColor(*rgb))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())

app = QApplication([])
app.setStyleSheet(Path("ui/styles.qss").read_text(encoding="utf-8"))

store = CryptoStore(Path({str(tmp_path / "dpi_vault")!r}), iterations=2000)
store.register("dpi-mentor", "Only-for-tests!1")
roster = StudentStore(store=store, username="dpi-mentor")
vault = SensitiveVault(store, "dpi-mentor")
vault.unlock("Only-for-tests!1")
students = {{}}
for sid, name, rgb in (("D001", "示例甲", (52, 118, 214)), ("D002", "示例乙", (42, 168, 128)), ("D003", "示例丙", (214, 134, 48)), ("D004", "示例丁", (156, 86, 198))):
    roster.add(sid, name, "一班")
    ph = make_png(rgb)
    vault.update(sid, lambda d, enc=base64.b64encode(ph).decode("ascii"): d.update(photo=enc))
    students[sid] = ({{"student_id": f"sid:{{sid}}", "name": name, "class_name": "一班"}}, ph)

page = MentorPage()
page.resize(1100, 760)
page.set_vault(vault)
page.show()
for _ in range(4):
    app.processEvents()
dpr = float(page.devicePixelRatioF())
assert abs(dpr - 1.5) < 0.05, f"期望 DPR=1.5，实际 {{dpr}}"
page_pix = page.grab()
assert not page_pix.isNull()
assert page.overview_strip.height() >= 56
assert page.overview_strip.graphicsEffect() is None

dlg = PracticeDialog(page, vault, new_round("一班", MODE_NAMES, 2), [("D001", MODE_NAMES), ("D002", MODE_NAMES)], students, skip_countdown=False)
dlg.show()
for _ in range(4):
    app.processEvents()
assert dlg.stack.currentIndex() == 0
cd_pix = dlg.countdown_widget.grab()
assert not cd_pix.isNull()
assert cd_pix.width() == int(round(dlg.countdown_widget.width() * dpr))

dlg.countdown_widget.skip()
for _ in range(4):
    app.processEvents()
assert dlg.stack.currentIndex() == 1
quiz_pix = dlg.grab()
assert not quiz_pix.isNull()
for opt in dlg.options:
    assert dlg.rect().contains(opt.geometry()), "150% DPI 下选项按钮超出窗口"

# 模拟全对结算页像素渲染与粒子绘制
res = SettlementResult(
    session_id="dpi-settle",
    correct=2,
    wrong=0,
    total=2,
    awarded_points=100,
    daily_multiplier=1.0,
    cap_reason="",
    before_points=150,
    after_points=250,
    before_level=1,
    after_level=2,
    before_title="初识杏坛",
    after_title="青衿识面",
    perfect_bonus=True,
)
dlg.settlement_result = res
dlg._enter_settlement_page()
dlg.settlement_view.particles_overlay.step_for_test(450)
for _ in range(4):
    app.processEvents()
settle_pix = dlg.settlement_view.grab()
assert not settle_pix.isNull()
assert dlg.settlement_view.particles_overlay.isVisible()
assert dlg.settlement_view.progress_bar.graphicsEffect() is None
for w in dlg.findChildren(QWidget):
    assert not isinstance(w.graphicsEffect(), QGraphicsOpacityEffect)

dlg.close()
page.close()
print("MENTOR_DPI_150_OK")
"""
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QT_SCALE_FACTOR"] = "1.5"
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run(
        [sys.executable, "-E", "-X", "utf8", "-c", script],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"150% DPI 子进程失败：\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "MENTOR_DPI_150_OK" in proc.stdout
