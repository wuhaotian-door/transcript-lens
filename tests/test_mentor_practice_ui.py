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
    LEVEL_THRESHOLDS,
    LEVEL_TITLES,
    MAX_LEVEL,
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
    set_appearance_prefs,
)
from ui.mentor_practice_dialog import (
    INTRO_STAGE_DURATIONS_MS,
    INTRO_STAGE_FONT_SIZES,
    INTRO_STAGE_TEXTS,
    INTRO_TOTAL_DURATION_MS,
    PARTICLE_COUNT,
    PARTICLE_DURATION_MS,
    SETTLEMENT_LEVEL_UP_DURATION_MS,
    SETTLEMENT_MAX_LEVEL_DURATION_MS,
    SETTLEMENT_NORMAL_DURATION_MS,
    SETTLEMENT_PARTICLE_MAX,
    SETTLEMENT_PERFECT_DURATION_MS,
    STREAK_BURST_DURATION_MS,
    STREAK_BURST_PARTICLES,
    STREAK_LIGHT_DURATION_MS,
    STREAK_LIGHT_PARTICLES,
    STREAK_PARTICLE_MAX,
    PracticeDialog,
    build_level_segments,
    compute_intro_frame_state,
    resolve_settlement_tier,
    settlement_celebration_spec,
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


def _image_color_stats(image: QImage) -> tuple[set[tuple[int, int, int]], float]:
    """统计离屏图像的唯一采样色值数与非纯白像素比例，防止静默白屏。"""
    assert not image.isNull()
    w, h = image.width(), image.height()
    assert w > 0 and h > 0
    colors: set[tuple[int, int, int]] = set()
    non_white = 0
    total = 0
    step_x = max(1, w // 48)
    step_y = max(1, h // 32)
    for y in range(0, h, step_y):
        for x in range(0, w, step_x):
            c = image.pixelColor(x, y)
            colors.add((c.red(), c.green(), c.blue()))
            total += 1
            if c.red() < 250 or c.green() < 250 or c.blue() < 250:
                non_white += 1
    return colors, non_white / max(1, total)


def _countdown_pixel_diff(img_a: QImage, img_b: QImage) -> int:
    assert img_a.size() == img_b.size()
    diff = 0
    for y in range(0, img_a.height(), 2):
        for x in range(0, img_a.width(), 2):
            if img_a.pixel(x, y) != img_b.pixel(x, y):
                diff += 1
    return diff


# --------------------------------------------------------------------------- #
# 开局三段冲击力引导 + 跳过引导 + 呼吸时钟避让
# --------------------------------------------------------------------------- #


def test_countdown_stage_skip_switch_and_breathing_clock_pairing(qapp, practice_env):
    assert INTRO_STAGE_TEXTS == ("3", "2", "1", "开始")
    assert INTRO_STAGE_DURATIONS_MS == (700, 700, 700, 900)
    assert INTRO_STAGE_FONT_SIZES == (48, 64, 82, 96)
    assert INTRO_TOTAL_DURATION_MS == 3000
    assert INTRO_STAGE_FONT_SIZES[0] < INTRO_STAGE_FONT_SIZES[1] < INTRO_STAGE_FONT_SIZES[2] < INTRO_STAGE_FONT_SIZES[3]

    # 验证四拍数学曲线及冲击参数（字号逐阶增大、缩放回弹、单环->双环->亮脉冲->双环扩散、末拍微震与淡出）
    f1_peak = compute_intro_frame_state(180.0)
    f1_hold = compute_intro_frame_state(450.0)
    f2_peak = compute_intro_frame_state(700.0 + 180.0)
    f3_peak = compute_intro_frame_state(1400.0 + 180.0)
    f4_peak = compute_intro_frame_state(2100.0 + 180.0)
    f4_shake = compute_intro_frame_state(2100.0 + 210.0)
    f4_fade = compute_intro_frame_state(2100.0 + 820.0)
    f_end = compute_intro_frame_state(3000.0)
    assert f1_peak.stage_index == 1 and f1_peak.text == "3" and f1_peak.font_px == 48
    assert f1_peak.scale == pytest.approx(1.12) and len(f1_peak.ring_radii) == 1
    assert f1_hold.scale == pytest.approx(1.0)
    assert f2_peak.stage_index == 2 and f2_peak.text == "2" and f2_peak.font_px == 64
    assert len(f2_peak.ring_radii) == 2
    assert f3_peak.stage_index == 3 and f3_peak.text == "1" and f3_peak.font_px == 82
    assert f3_peak.glow_alpha > 0.15
    assert f4_peak.stage_index == 4 and f4_peak.text == "开始" and f4_peak.font_px == 96
    assert f4_peak.scale == pytest.approx(1.12) and len(f4_shake.ring_radii) == 2
    assert abs(f4_shake.offset_x_px) >= 1.5
    assert f4_fade.alpha < 0.6
    assert f_end.stage_index == 0 and f_end.text == ""
    assert f1_peak.font_px < f2_peak.font_px < f3_peak.font_px < f4_peak.font_px

    # 减弱动效下仍保留静态逐拍字号递增，取消缩放、微震与光环脉冲
    r1 = compute_intro_frame_state(180.0, reduced_motion=True)
    r4 = compute_intro_frame_state(2100.0 + 210.0, reduced_motion=True)
    assert (r1.stage_index, r1.font_px, r1.scale, r1.ring_radii, r1.glow_alpha) == (1, 48, 1.0, (), 0.0)
    assert (r4.stage_index, r4.font_px, r4.scale, r4.offset_x_px, r4.ring_radii, r4.glow_alpha) == (4, 96, 1.0, 0.0, (), 0.0)

    _, vault, _, students = practice_env
    targets = [("S001", MODE_NAMES), ("S002", MODE_NAMES)]

    # 外部挂一个可见呼吸订阅者并放开 offscreen，验证引导期间真实暂停与恢复
    dot = BreathingIndicator("primary")
    dot.show()
    qapp.processEvents()
    clock = breathing_clock(create=False)
    assert clock is not None
    clock.allow_offscreen = True
    assert clock.is_running is True

    # 1. skip_countdown=True 直通第 1 题，不进入引导页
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

    # 2. skip_countdown=False 展示四拍纯 QPainter 引导，期间暂停呼吸时钟，结束成对恢复且仅触发一次
    dlg = PracticeDialog(None, vault, new_round("软工2401", MODE_NAMES, 2), targets, students, skip_countdown=False)
    finish_signals: list[int] = []
    dlg.countdown_widget.finished.connect(lambda: finish_signals.append(1))
    try:
        assert dlg.stack.currentIndex() == 0
        assert dlg.is_countdown_active is True
        assert dlg.countdown_widget.skip_button.text() == "跳过引导"
        assert is_breathing_clock_suspended() is False

        dlg.show()
        qapp.processEvents()
        dlg_pos = QPoint(dlg.pos())
        assert dlg.stack.currentIndex() == 0
        assert dlg.countdown_widget.is_running is True
        assert is_breathing_clock_suspended() is True
        assert clock.is_running is False

        # 第 1 拍：「3」（0 ~ 700ms）
        assert dlg.countdown_widget.step_for_test(350) == 1
        assert dlg.countdown_widget.current_text == "3"
        assert dlg.countdown_widget.frame_state.font_px == 48
        qapp.processEvents()
        img_stage1 = dlg.countdown_widget._stage_canvas.grab().toImage()  # noqa: SLF001
        colors1, non_white1 = _image_color_stats(img_stage1)
        assert len(colors1) >= 4 and non_white1 > 0.05

        # 第 2 拍：「2」（700 ~ 1400ms）
        assert dlg.countdown_widget.step_for_test(1050) == 2
        assert dlg.countdown_widget.current_text == "2"
        assert dlg.countdown_widget.frame_state.font_px == 64
        qapp.processEvents()
        img_stage2 = dlg.countdown_widget._stage_canvas.grab().toImage()  # noqa: SLF001
        colors2, non_white2 = _image_color_stats(img_stage2)
        assert len(colors2) >= 4 and non_white2 > 0.05
        assert _countdown_pixel_diff(img_stage1, img_stage2) > 30

        # 第 3 拍：「1」（1400 ~ 2100ms）
        assert dlg.countdown_widget.step_for_test(1750) == 3
        assert dlg.countdown_widget.current_text == "1"
        assert dlg.countdown_widget.frame_state.font_px == 82
        qapp.processEvents()
        img_stage3 = dlg.countdown_widget._stage_canvas.grab().toImage()  # noqa: SLF001
        colors3, non_white3 = _image_color_stats(img_stage3)
        assert len(colors3) >= 4 and non_white3 > 0.05
        assert _countdown_pixel_diff(img_stage2, img_stage3) > 30

        # 第 4 拍：「开始」（2100 ~ 3000ms，冲击缩放、光晕双环及微震，不移位整个窗口）
        assert dlg.countdown_widget.step_for_test(2310) == 4
        assert dlg.countdown_widget.current_text == "开始"
        assert dlg.countdown_widget.frame_state.font_px == 96
        qapp.processEvents()
        assert dlg.pos() == dlg_pos
        img_stage4 = dlg.countdown_widget._stage_canvas.grab().toImage()  # noqa: SLF001
        colors4, non_white4 = _image_color_stats(img_stage4)
        assert len(colors4) >= 5 and non_white4 > 0.08
        assert _countdown_pixel_diff(img_stage3, img_stage4) > 50
        # 小尺寸窗口下统一等比防裁切因子小于 1.0 且不异常
        assert dlg.countdown_widget._stage_canvas._compute_uniform_fit_scale(180.0, 140.0) < 1.0  # noqa: SLF001

        # 第 4 拍结束（3000ms）：自动停表清理并仅触发一次切换至页 1
        assert dlg.countdown_widget.step_for_test(3000) == 0
        qapp.processEvents()

        assert dlg.stack.currentIndex() == 1
        assert dlg.is_countdown_active is False
        assert dlg.countdown_widget.is_running is False
        assert len(finish_signals) == 1
        assert is_breathing_clock_suspended() is False
        assert clock.is_running is True

        # 幂等保护：再次调用 skip 不重复发射 finished
        dlg.countdown_widget.skip()
        assert len(finish_signals) == 1
    finally:
        dlg.close()
        dlg.deleteLater()

    # 3. 单独验证点击「跳过引导」按钮直接进入页 1 并恢复呼吸时钟
    dlg_skip = PracticeDialog(None, vault, new_round("软工2401", MODE_NAMES, 2), targets, students, skip_countdown=False)
    skip_signals: list[int] = []
    dlg_skip.countdown_widget.finished.connect(lambda: skip_signals.append(1))
    try:
        dlg_skip.show()
        qapp.processEvents()
        assert dlg_skip.stack.currentIndex() == 0
        assert is_breathing_clock_suspended() is True
        dlg_skip.countdown_widget.skip_button.click()
        qapp.processEvents()
        assert dlg_skip.stack.currentIndex() == 1
        assert dlg_skip.is_countdown_active is False
        assert dlg_skip.countdown_widget.is_running is False
        assert len(skip_signals) == 1
        assert is_breathing_clock_suspended() is False
    finally:
        dlg_skip.close()
        dlg_skip.deleteLater()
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
# 答题连对纯 QPainter 彩花/烟花庆祝（2/3/5连对、答错/重开重置、不阻塞交互）
# --------------------------------------------------------------------------- #


def test_streak_celebration_confettis_fireworks_reset_and_reduced_motion(qapp, practice_env):
    _, vault, _, students = practice_env
    targets = [
        ("S001", MODE_NAMES),
        ("S002", MODE_NAMES),
        ("S003", MODE_NAMES),
        ("S004", MODE_NAMES),
        ("S001", MODE_PHOTOS),
        ("S002", MODE_PHOTOS),
        ("S003", MODE_PHOTOS),
        ("S004", MODE_PHOTOS),
    ]
    dlg = PracticeDialog(None, vault, new_round("软工2401", MODE_NAMES, len(targets)), targets, students, skip_countdown=True)
    dlg.show()
    qapp.processEvents()

    try:
        particles = dlg.streak_particles
        assert particles.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents) is True

        # 第 1 题答对：streak=1 不触发彩花
        _select_answer_and_wait(qapp, dlg, choose_correct=True)
        assert dlg.streak_count == 1
        assert particles.is_animating is False
        assert particles.isVisible() is False

        # 进入第 2 题前先截取无粒子基线图像，随后第 2 题答对触发 24 粒 550ms 轻量彩花
        dlg.next.click()
        qapp.processEvents()
        img_plain = dlg.quiz_page.grab().toImage()

        _select_answer_and_wait(qapp, dlg, choose_correct=True)
        assert dlg.streak_count == 2
        assert particles.is_animating is True
        assert particles.isVisible() is True
        assert particles.last_kind == "confetti"
        assert particles.particle_count == STREAK_LIGHT_PARTICLES == 24
        assert particles.duration_ms == STREAK_LIGHT_DURATION_MS == 550
        assert particles.particle_count <= STREAK_PARTICLE_MAX
        assert dlg.next.isEnabled() is True
        assert is_breathing_clock_suspended() is True

        # 2 连对：18 粒双侧彩花 + 6 粒顶部星芒 = 24 粒
        assert any(s.kind == "star" for s in particles.specs)
        assert particles.particle_count == STREAK_LIGHT_PARTICLES == 24

        # 步进粒子中段，校验离屏渲染非白屏且相对无粒子界面有明显彩色像素差
        assert particles.step_for_test(160.0) is True
        qapp.processEvents()
        img_confetti = dlg.quiz_page.grab().toImage()
        colors_c, non_white_c = _image_color_stats(img_confetti)
        assert len(colors_c) >= 6 and non_white_c > 0.08
        assert _countdown_pixel_diff(img_plain, img_confetti) > 25

        # 不等待动画播完直接点「下一题」，交互无阻塞且立即停止并释放呼吸时钟
        dlg.next.click()
        qapp.processEvents()
        assert particles.is_animating is False
        assert particles.isVisible() is False
        assert is_breathing_clock_suspended() is False

        # 第 3 题答对：streak=3 触发 48 粒 850ms 彩花+小型放射烟花
        _select_answer_and_wait(qapp, dlg, choose_correct=True)
        assert dlg.streak_count == 3
        assert particles.is_animating is True
        assert particles.last_kind == "fireworks"
        assert particles.particle_count == STREAK_BURST_PARTICLES == 48
        assert particles.duration_ms == STREAK_BURST_DURATION_MS == 850
        assert particles.particle_count <= STREAK_PARTICLE_MAX
        shape_counts_burst = {
            kind: sum(1 for s in particles.specs if s.kind == kind)
            for kind in ("ribbon", "dot", "diamond")
        }
        assert shape_counts_burst == {"ribbon": 29, "dot": 12, "diamond": 7}

        assert particles.step_for_test(240.0) is True
        qapp.processEvents()
        img_fireworks = dlg.quiz_page.grab().toImage()
        colors_f, non_white_f = _image_color_stats(img_fireworks)
        assert len(colors_f) >= 6 and non_white_f > 0.08

        # 自然等待超过 850ms，确认烟花粒子自动结束并隐藏清理
        assert _pump_until(qapp, lambda: not particles.is_animating, timeout_s=1.6)
        assert particles.isVisible() is False
        assert is_breathing_clock_suspended() is False

        # 第 4 题答对（streak=4 -> 24 粒轻量），第 5 题答对（streak=5 -> 5 的倍数触发金色光波 + 连击数字 + 48 粒烟花）
        dlg.next.click()
        qapp.processEvents()
        _select_answer_and_wait(qapp, dlg, choose_correct=True)
        assert dlg.streak_count == 4
        assert particles.last_kind == "confetti" and particles.particle_count == 24

        dlg.next.click()
        qapp.processEvents()
        img_before_milestone = dlg.quiz_page.grab().toImage()
        _select_answer_and_wait(qapp, dlg, choose_correct=True)
        assert dlg.streak_count == 5
        assert particles.last_kind == "milestone" and particles.particle_count == 48
        assert particles.duration_ms == STREAK_BURST_DURATION_MS == 850
        assert particles.step_for_test(200.0) is True
        qapp.processEvents()
        img_milestone = dlg.quiz_page.grab().toImage()
        assert _countdown_pixel_diff(img_before_milestone, img_milestone) > 40

        # 第 6 题答错：立即停止残余粒子且连对计数归零
        dlg.next.click()
        qapp.processEvents()
        _select_answer_and_wait(qapp, dlg, choose_correct=False)
        assert dlg.streak_count == 0
        assert particles.is_animating is False
        assert particles.isVisible() is False
        assert _pump_until(qapp, lambda: not is_breathing_clock_suspended(), timeout_s=1.2)

        # 第 7 题答对：重置后 streak=1 不触发；第 8 题答对：再次达到 streak=2 触发彩花
        dlg.next.click()
        qapp.processEvents()
        _select_answer_and_wait(qapp, dlg, choose_correct=True)
        assert dlg.streak_count == 1
        assert particles.is_animating is False

        dlg.next.click()
        qapp.processEvents()
        _select_answer_and_wait(qapp, dlg, choose_correct=True)
        assert dlg.streak_count == 2
        assert particles.is_animating is True and particles.particle_count == 24

        # 最后一题切入结算页时自动清理页 1 粒子，零泄露（且本轮非全对，页 2 无全对粒子）
        dlg.next.click()
        qapp.processEvents()
        assert dlg.stack.currentIndex() == 2
        assert particles.is_animating is False
        assert particles.isVisible() is False
    finally:
        dlg.close()
        dlg.deleteLater()
        qapp.processEvents()

    assert is_breathing_clock_suspended() is False

    # 重开新轮：streak 从 0 开始，且关闭动效偏好时不触发连对粒子与引导微震/扩散环
    set_appearance_prefs(breathing_motion=False, persist=False)
    reduced_state = compute_intro_frame_state(2100.0 + 210.0, reduced_motion=True)
    assert reduced_state.offset_x_px == 0.0
    assert reduced_state.glow_alpha == 0.0
    assert reduced_state.ring_radii == ()

    dlg_reopen = PracticeDialog(None, vault, new_round("软工2401", MODE_NAMES, 2), targets[:2], students, skip_countdown=True)
    dlg_reopen.show()
    qapp.processEvents()
    try:
        assert dlg_reopen.streak_count == 0
        _select_answer_and_wait(qapp, dlg_reopen, choose_correct=True)
        assert dlg_reopen.streak_count == 1
        assert dlg_reopen.streak_particles.is_animating is False
        dlg_reopen.next.click()
        qapp.processEvents()
        _select_answer_and_wait(qapp, dlg_reopen, choose_correct=True)
        assert dlg_reopen.streak_count == 2
        assert dlg_reopen.streak_particles.is_animating is False
        assert "回答正确" in dlg_reopen.status.text()
        assert "连对 2 题" in dlg_reopen.status.text()
    finally:
        dlg_reopen.close()
        dlg_reopen.deleteLater()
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
        assert sview.active_tier == "level_up"
        assert sview.active_duration_ms == SETTLEMENT_LEVEL_UP_DURATION_MS == 1400
        assert sview.badge_banner.isVisible() is True
        assert sview.badge_banner.mode == "level_up"
        assert particles.particle_count <= SETTLEMENT_PARTICLE_MAX
        assert particles.duration_ms == SETTLEMENT_LEVEL_UP_DURATION_MS == 1400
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

        # 真实等待超过 1.4s，确认结算粒子自动停止并隐藏，同时所有动画结束后呼吸时钟恢复
        assert _pump_until(
            qapp,
            lambda: (not sview.is_celebrating) and (not particles.is_animating) and (not bar.is_animating),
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


def test_settlement_four_tiers_exclusive_first_max_and_already_max_static(qapp, practice_env):
    """验证结算四档互斥规则、首次满级 1800ms 错峰烟花/双层金晕、已满级静态徽章保留与减弱动效降级。"""
    # 1. 纯规则互斥表检验：first_max > level_up > perfect > normal；已满级绝不重播 first_max
    max_title = LEVEL_TITLES[MAX_LEVEL - 1]
    prev_title = LEVEL_TITLES[MAX_LEVEL - 2]
    res_normal = SettlementResult("s1", 15, 5, 20, 40, 1.0, "", 50, 90, 1, 1, LEVEL_TITLES[0], LEVEL_TITLES[0], LEVEL_THRESHOLDS, False)
    res_perfect = SettlementResult("s2", 20, 0, 20, 100, 1.0, "", 0, 100, 1, 1, LEVEL_TITLES[0], LEVEL_TITLES[0], LEVEL_THRESHOLDS, True)
    res_level_up = SettlementResult("s3", 20, 0, 20, 100, 1.0, "", 150, 250, 1, 2, LEVEL_TITLES[0], LEVEL_TITLES[1], LEVEL_THRESHOLDS, True)
    res_first_max = SettlementResult("s4", 20, 0, 20, 100, 1.0, "", 2950, 3050, MAX_LEVEL - 1, MAX_LEVEL, prev_title, max_title, LEVEL_THRESHOLDS, True)
    res_already_max_plain = SettlementResult("s5", 16, 4, 20, 40, 1.0, "", 3050, 3090, MAX_LEVEL, MAX_LEVEL, max_title, max_title, LEVEL_THRESHOLDS, False)
    res_already_max_perfect = SettlementResult("s6", 20, 0, 20, 100, 1.0, "", 3090, 3190, MAX_LEVEL, MAX_LEVEL, max_title, max_title, LEVEL_THRESHOLDS, True)

    assert resolve_settlement_tier(res_normal) == "normal"
    assert settlement_celebration_spec(res_normal) == ("normal", 0, SETTLEMENT_NORMAL_DURATION_MS)
    assert resolve_settlement_tier(res_perfect) == "perfect"
    assert settlement_celebration_spec(res_perfect) == ("perfect", PARTICLE_COUNT, SETTLEMENT_PERFECT_DURATION_MS)
    assert resolve_settlement_tier(res_level_up) == "level_up"
    assert settlement_celebration_spec(res_level_up) == ("level_up", 36, SETTLEMENT_LEVEL_UP_DURATION_MS)
    assert resolve_settlement_tier(res_first_max) == "first_max"
    assert settlement_celebration_spec(res_first_max) == ("first_max", SETTLEMENT_PARTICLE_MAX, SETTLEMENT_MAX_LEVEL_DURATION_MS)
    assert resolve_settlement_tier(res_already_max_plain) == "normal"
    assert resolve_settlement_tier(res_already_max_perfect) == "perfect"

    _, vault, _, students = practice_env
    targets = [("S001", MODE_NAMES), ("S002", MODE_NAMES)]
    dlg = PracticeDialog(None, vault, new_round("软工2401", MODE_NAMES, 2), targets, students, skip_countdown=True)
    dlg.show()
    qapp.processEvents()

    try:
        sview = dlg.settlement_view
        particles = sview.particles_overlay

        # 2. 正常开启轻呼吸动效下：
        # 2a. 普通结算（650ms，无徽章横幅与烟花粒子，finish 按钮立即可点击不阻塞）
        dlg.settlement_result = res_normal
        dlg._enter_settlement_page()  # noqa: SLF001
        qapp.processEvents()
        assert sview.active_tier == "normal" and sview.active_duration_ms == 650
        assert sview.badge_banner.isVisible() is False
        assert particles.is_animating is False
        assert sview.finish_button.isEnabled() is True
        assert _pump_until(qapp, lambda: not sview.is_celebrating, timeout_s=1.4)
        assert is_breathing_clock_suspended() is False

        # 2b. 全对结算（900ms，bonus_pill 点亮 + 26 粒双侧彩花）
        dlg.settlement_result = res_perfect
        dlg._enter_settlement_page()  # noqa: SLF001
        qapp.processEvents()
        assert sview.active_tier == "perfect" and sview.active_duration_ms == 900
        assert sview.bonus_pill.isVisible() is True
        assert sview.badge_banner.isVisible() is False
        assert particles.is_animating is True and particles.particle_count == PARTICLE_COUNT and particles.duration_ms == 900
        assert _pump_until(qapp, lambda: not sview.is_celebrating, timeout_s=1.6)
        assert is_breathing_clock_suspended() is False

        # 2c. 首次满级（1800ms，双层金晕 + 徽章绽放 + 左右错峰烟花 48 粒）
        dlg.settlement_result = res_first_max
        dlg._enter_settlement_page()  # noqa: SLF001
        qapp.processEvents()
        assert sview.active_tier == "first_max" and sview.active_duration_ms == 1800
        assert sview.badge_banner.isVisible() is True and sview.badge_banner.mode == "first_max"
        assert particles.is_animating is True and particles.tier == "first_max"
        assert particles.particle_count == 48 and particles.duration_ms == 1800

        # 验证左右错峰烟花：t=120ms 仅左半先发，t=420ms 右侧错峰绽放
        sview.step_celebration_for_test(420.0)
        assert particles.step_for_test(120.0) is True
        qapp.processEvents()
        img_left_burst = sview.grab().toImage()
        assert particles.step_for_test(420.0) is True
        qapp.processEvents()
        img_staggered_burst = sview.grab().toImage()
        assert _countdown_pixel_diff(img_left_burst, img_staggered_burst) > 35
        badge_colors, badge_non_white = _image_color_stats(sview.badge_banner.grab().toImage())
        assert len(badge_colors) >= 5 and badge_non_white > 0.10
        assert _pump_until(qapp, lambda: not sview.is_celebrating, timeout_s=2.6)
        assert is_breathing_clock_suspended() is False

        # 2d. 已满级重打（无全对 -> 650ms normal + 静态满级徽章保留，不重播首满庆典）
        dlg.settlement_result = res_already_max_plain
        dlg._enter_settlement_page()  # noqa: SLF001
        qapp.processEvents()
        assert sview.active_tier == "normal" and sview.active_duration_ms == 650
        assert sview.badge_banner.isVisible() is True and sview.badge_banner.mode == "max_static"
        assert particles.is_animating is False
        assert _pump_until(qapp, lambda: not sview.is_celebrating, timeout_s=1.4)

        # 2e. 已满级全对重打（只播 900ms 全对彩花 + 保留静态满级徽章，不重播 1800ms 首满烟花）
        dlg.settlement_result = res_already_max_perfect
        dlg._enter_settlement_page()  # noqa: SLF001
        qapp.processEvents()
        assert sview.active_tier == "perfect" and sview.active_duration_ms == 900
        assert sview.badge_banner.isVisible() is True and sview.badge_banner.mode == "max_static"
        assert particles.is_animating is True and particles.tier == "perfect" and particles.duration_ms == 900
        assert _pump_until(qapp, lambda: not sview.is_celebrating, timeout_s=1.6)

        # 3. 减弱动效下首次满级：直接呈现在位终值与静态徽章，不启缩放/光波/粒子，呼吸时钟保持零挂起
        set_appearance_prefs(breathing_motion=False, persist=False)
        dlg.settlement_result = res_first_max
        dlg._enter_settlement_page()  # noqa: SLF001
        qapp.processEvents()
        assert sview.is_celebrating is False
        assert particles.is_animating is False
        assert sview.badge_banner.isVisible() is True
        assert sview.awarded_label.text() == "+100 分"
        assert sview.progress_bar.displayed_level == MAX_LEVEL
        assert is_breathing_clock_suspended() is False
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
dlg.countdown_widget.step_for_test(350)
for _ in range(2):
    app.processEvents()
cd_pix_1 = dlg.countdown_widget.grab()
assert not cd_pix_1.isNull()
assert cd_pix_1.width() == int(round(dlg.countdown_widget.width() * dpr))

dlg.countdown_widget.step_for_test(2310)
for _ in range(2):
    app.processEvents()
cd_pix_3 = dlg.countdown_widget.grab()
assert not cd_pix_3.isNull()
assert cd_pix_3.toImage() != cd_pix_1.toImage()

dlg.countdown_widget.skip()
for _ in range(4):
    app.processEvents()
assert dlg.stack.currentIndex() == 1
quiz_pix = dlg.grab()
assert not quiz_pix.isNull()
for opt in dlg.options:
    assert dlg.rect().contains(opt.geometry()), "150% DPI 下选项按钮超出窗口"

# 150% DPI 下第 5 连金色光波连击粒子触发与几何贴合校验
dlg.streak_particles.trigger(5)
dlg.streak_particles.step_for_test(220)
for _ in range(2):
    app.processEvents()
assert dlg.streak_particles.isVisible()
assert dlg.streak_particles.last_kind == "milestone"
assert dlg.streak_particles.size() == dlg.quiz_page.size()
streak_pix = dlg.quiz_page.grab()
assert not streak_pix.isNull()
dlg.streak_particles.stop()

# 模拟首次满级结算页像素渲染与错峰烟花绘制
from core.mentor_practice import LEVEL_TITLES, MAX_LEVEL
res = SettlementResult(
    session_id="dpi-settle",
    correct=2,
    wrong=0,
    total=2,
    awarded_points=100,
    daily_multiplier=1.0,
    cap_reason="",
    before_points=2950,
    after_points=3050,
    before_level=MAX_LEVEL - 1,
    after_level=MAX_LEVEL,
    before_title=LEVEL_TITLES[MAX_LEVEL - 2],
    after_title=LEVEL_TITLES[MAX_LEVEL - 1],
    perfect_bonus=True,
)
dlg.settlement_result = res
dlg._enter_settlement_page()
dlg.settlement_view.step_celebration_for_test(450)
dlg.settlement_view.particles_overlay.step_for_test(450)
for _ in range(4):
    app.processEvents()
settle_pix = dlg.settlement_view.grab()
assert not settle_pix.isNull()
assert dlg.settlement_view.badge_banner.isVisible()
assert dlg.settlement_view.badge_banner.mode == "first_max"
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
