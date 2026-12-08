"""v2.2.0 前端 F1：党建空态红金悬浮卡与五阶段 QPainter 时间轴组件测试。

覆盖：
* import 零副作用（不预建时钟、不写磁盘）；
* 全程零 QGraphicsOpacityEffect / 零 QGraphicsDropShadowEffect（运行时 + AST）；
* 空态红金悬浮卡：约 440×240 尺寸、共享呼吸时钟启停、红底金字与双相位高光像素差异、
  鼠标点击/键盘回车触发信号、真实 mouseMove 零几何抖动；
* 五阶段时间轴：与 core.party.PARTY_STAGES 一致、节点热区 >= 44×56px 且互不重叠、
  人数徽标、点击/方向键切换信号、真实 mouseMove 零几何抖动；
* 150% DPI（QT_SCALE_FACTOR=1.5）子进程真实缩放像素渲染与无裁剪校验；
* 静态红线：tokens 零 Qt import、控件零硬编码 hex、零 emoji / Markdown / 激活 / 版本号字面量。
"""

from __future__ import annotations

import ast
import inspect
import os
import re
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QHoverEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QGraphicsDropShadowEffect, QGraphicsOpacityEffect, QVBoxLayout, QWidget

from core.party import PARTY_STAGES
from ui import tokens as tokens_module
from ui.materials import (
    DEFAULT_STATIC_PHASE,
    STATE_ENV,
    breathing_clock,
    reset_materials_runtime_for_tests,
    set_appearance_prefs,
)
from ui.tokens import (
    PARTY_EMPTY_CARD_SIZE,
    PARTY_TIMELINE_NODE_MIN_H,
    PARTY_TIMELINE_NODE_MIN_W,
)
from ui.widgets import party_badge as party_badge_module
from ui.widgets import party_timeline as party_timeline_module
from ui.widgets.party_badge import PartyEmptyHeroCard
from ui.widgets.party_timeline import (
    PARTY_TIMELINE_MIN_NODE_HEIGHT,
    PARTY_TIMELINE_MIN_NODE_WIDTH,
    PartyStageTimeline,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
_MARKDOWN_PATTERNS = ("**", "__", "`")
_VERSION_LITERAL_RE = re.compile(r"^v?\d+\.\d+(?:\.\d+)*$")
_HEX_COLOR_RE = re.compile(r"#[0-9A-Fa-f]{6}\b")
_REVIVED_STEMS = ("activation", "activate", "active_version", "activated_year")


def _has_disallowed_emoji(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if code >= 0x1F000 or code in (0xFE0F, 0x200D) or (0x2600 <= code <= 0x27BF):
            return True
    return False


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def clean_materials(tmp_path, monkeypatch):
    monkeypatch.setenv(STATE_ENV, str(tmp_path / "ui_state.ini"))
    reset_materials_runtime_for_tests()
    yield
    reset_materials_runtime_for_tests()


def _count_red_and_gold_pixels(image) -> tuple[int, int]:
    """统计图像中的党政红底像素与暖金色高光/文字像素（步长 2 提速）。"""
    red_hits = 0
    gold_hits = 0
    for y in range(0, image.height(), 2):
        for x in range(0, image.width(), 2):
            c = image.pixelColor(x, y)
            if c.alpha() < 120:
                continue
            r, g, b = c.red(), c.green(), c.blue()
            if r >= 110 and r - g >= 55 and r - b >= 55:
                red_hits += 1
            elif r >= 180 and g >= 135 and r - b >= 45:
                gold_hits += 1
    return red_hits, gold_hits


def _image_diff_count(img_a, img_b) -> int:
    assert img_a.size() == img_b.size()
    diff = 0
    for y in range(0, img_a.height(), 2):
        for x in range(0, img_a.width(), 2):
            if img_a.pixel(x, y) != img_b.pixel(x, y):
                diff += 1
    return diff


# --------------------------------------------------------------------------- #
# 静态红线与 import 零副作用
# --------------------------------------------------------------------------- #


def test_party_widgets_import_zero_side_effect_and_tokens_pure_constants():
    reset_materials_runtime_for_tests()
    assert breathing_clock(create=False) is None

    tokens_src = Path(inspect.getsourcefile(tokens_module)).read_text(encoding="utf-8")
    tree = ast.parse(tokens_src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith(("PySide6", "PyQt")), "ui/tokens.py 禁止导入 Qt"
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith(("PySide6", "PyQt")), "ui/tokens.py 禁止导入 Qt"


@pytest.mark.parametrize("module", (party_badge_module, party_timeline_module))
def test_party_widgets_static_redlines(module):
    path = Path(inspect.getsourcefile(module))
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)

    # 收集文档字符串以豁免说明文本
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

    assert _HEX_COLOR_RE.findall(source) == [], f"{path.name} 不得硬编码 hex 色值，必须从 ui.tokens 导入"

    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in (
            "QGraphicsOpacityEffect",
            "QGraphicsDropShadowEffect",
        ):
            raise AssertionError(f"{path.name} 禁止引用 {node.id}")
        if isinstance(node, ast.Attribute) and node.attr in ("graphicsEffect", "setGraphicsEffect"):
            raise AssertionError(f"{path.name} 禁止调用 {node.attr}")
        for attr in ("id", "attr", "arg", "name"):
            val = getattr(node, attr, None)
            if isinstance(val, str):
                low = val.lower()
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
# 空态红金呼吸悬浮卡 PartyEmptyHeroCard
# --------------------------------------------------------------------------- #


def test_party_empty_hero_card_size_effects_clock_and_pixels(qapp):
    card = PartyEmptyHeroCard()
    assert card.sizeHint() == QSize(*PARTY_EMPTY_CARD_SIZE)
    assert card.size() == QSize(440, 240)
    assert card.graphicsEffect() is None
    assert not isinstance(card.graphicsEffect(), QGraphicsOpacityEffect)
    assert not isinstance(card.graphicsEffect(), QGraphicsDropShadowEffect)

    card.show()
    qapp.processEvents()
    try:
        clock = breathing_clock(create=False)
        assert clock is not None
        assert clock.subscriber_count >= 1
        assert clock.visible_subscriber_count >= 1
        # offscreen 默认停转
        assert not clock.is_running

        # 放开 offscreen 后可见运行、隐藏停转
        clock.allow_offscreen = True
        assert clock.is_running

        clock.step_for_test(0)
        qapp.processEvents()
        img_low = card.grab().toImage()

        clock.step_for_test(3200)
        qapp.processEvents()
        img_high = card.grab().toImage()

        red_hits, gold_hits = _count_red_and_gold_pixels(img_high)
        assert red_hits > 1000, f"空态卡缺少红底像素：{red_hits}"
        assert gold_hits > 80, f"空态卡缺少金色高光/金字像素：{gold_hits}"
        assert _image_diff_count(img_low, img_high) > 0, "不同呼吸相位下空态卡金色光斑应产生像素变化"

        # 隐藏后时钟自动停转
        card.hide()
        qapp.processEvents()
        assert not clock.is_running

        # 关闭呼吸动效后回到静止相位
        card.show()
        qapp.processEvents()
        set_appearance_prefs(breathing_motion=False, persist=False)
        assert not clock.is_running
        assert card.phase == pytest.approx(DEFAULT_STATIC_PHASE)

        # 文案合规检查
        joined = "\n".join([card.title, card.subtitle, card.action_text, card.toolTip()])
        assert not _has_disallowed_emoji(joined)
        assert "激活" not in joined
        for mark in _MARKDOWN_PATTERNS:
            assert mark not in joined
    finally:
        card.close()
        card.deleteLater()
        qapp.processEvents()


def test_party_empty_hero_card_click_keyboard_and_hover_zero_jitter(qapp):
    host = QWidget()
    host.resize(620, 420)
    box = QVBoxLayout(host)
    card = PartyEmptyHeroCard(parent=host)
    box.addWidget(card, 0, Qt.AlignmentFlag.AlignCenter)
    host.show()
    qapp.processEvents()
    try:
        clicked_spy = QSignalSpy(card.clicked)
        create_spy = QSignalSpy(card.create_requested)

        baseline_geo = QRect(card.geometry())
        for pt in (
            QPoint(30, 30),
            card.rect().center(),
            QPoint(card.width() - 30, card.height() - 30),
        ):
            QTest.mouseMove(card, pt)
            QApplication.sendEvent(
                card,
                QHoverEvent(QEvent.Type.HoverMove, QPointF(pt), QPointF(card.mapToGlobal(pt)), QPointF(pt)),
            )
            qapp.processEvents()
            assert card.geometry() == baseline_geo, "悬停空态悬浮卡期间几何位置不得发生变化"

        assert card.is_hovered
        QTest.mouseClick(card, Qt.MouseButton.LeftButton, pos=card.rect().center())
        qapp.processEvents()
        assert clicked_spy.count() == 1
        assert create_spy.count() == 1
        assert card.geometry() == baseline_geo

        card.setFocus()
        QTest.keyClick(card, Qt.Key.Key_Return)
        qapp.processEvents()
        assert clicked_spy.count() == 2
        assert create_spy.count() == 2

        QApplication.sendEvent(card, QEvent(QEvent.Type.Leave))
        qapp.processEvents()
        assert not card.is_hovered
        assert card.geometry() == baseline_geo
    finally:
        host.close()
        host.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 五阶段 QPainter 交互时间轴 PartyStageTimeline
# --------------------------------------------------------------------------- #


def test_party_timeline_hotzones_non_overlapping_and_no_effects(qapp):
    timeline = PartyStageTimeline()
    assert timeline.stages == PARTY_STAGES
    assert PARTY_TIMELINE_MIN_NODE_WIDTH == PARTY_TIMELINE_NODE_MIN_W == 44
    assert PARTY_TIMELINE_MIN_NODE_HEIGHT == PARTY_TIMELINE_NODE_MIN_H == 56
    assert timeline.graphicsEffect() is None

    for width, height in (
        (timeline.minimumWidth(), timeline.minimumHeight()),
        (580, 88),
        (720, 96),
        (1100, 112),
    ):
        timeline.resize(width, height)
        timeline.show()
        qapp.processEvents()

        rects = timeline.node_rects()
        assert tuple(rects.keys()) == PARTY_STAGES
        rect_list = list(rects.values())
        for stage, rect in rects.items():
            assert rect.width() >= 44.0, f"{width}×{height} 下阶段 {stage} 热区宽 {rect.width()} < 44"
            assert rect.height() >= 56.0, f"{width}×{height} 下阶段 {stage} 热区高 {rect.height()} < 56"
            assert timeline.rect().contains(rect.toRect()), f"阶段 {stage} 热区超出控件边界"

        for i in range(len(rect_list)):
            for j in range(i + 1, len(rect_list)):
                assert not rect_list[i].intersects(rect_list[j]), (
                    f"{width}×{height} 下节点 {i} 与 {j} 热区存在重叠"
                )

    timeline.close()
    timeline.deleteLater()
    qapp.processEvents()


def test_party_timeline_counts_clicks_toggle_keyboard_and_hover_zero_jitter(qapp):
    timeline = PartyStageTimeline()
    timeline.resize(760, 96)
    timeline.set_counts({
        "团员": 12,
        "入党积极分子": 8,
        "发展对象": -3,
        "预备党员": 4,
        "中共党员": 6,
    })
    assert timeline.counts == {
        "团员": 12,
        "入党积极分子": 8,
        "发展对象": 0,
        "预备党员": 4,
        "中共党员": 6,
    }

    with pytest.raises(ValueError, match="阶段"):
        timeline.set_selected_stage("不存在阶段")

    timeline.show()
    qapp.processEvents()
    try:
        clock = breathing_clock(create=False)
        assert clock is not None
        clock.allow_offscreen = True

        selected_spy = QSignalSpy(timeline.stage_selected)
        hovered_spy = QSignalSpy(timeline.stage_hovered)
        baseline_geo = QRect(timeline.geometry())

        # 真实鼠标扫过所有 5 个阶段热区，验证悬停状态、toolTip 与几何零变化
        for stage in PARTY_STAGES:
            center = timeline.node_rect(stage).center().toPoint()
            QTest.mouseMove(timeline, center)
            QApplication.sendEvent(
                timeline,
                QHoverEvent(
                    QEvent.Type.HoverMove,
                    QPointF(center),
                    QPointF(timeline.mapToGlobal(center)),
                    QPointF(center),
                ),
            )
            qapp.processEvents()
            assert timeline.hovered_stage == stage
            assert stage in timeline.toolTip()
            assert f"{timeline.counts[stage]} 人" in timeline.toolTip()
            assert timeline.geometry() == baseline_geo

        assert hovered_spy.count() >= len(PARTY_STAGES)

        # 点击切换选中阶段
        target_stage = "入党积极分子"
        QTest.mouseClick(
            timeline,
            Qt.MouseButton.LeftButton,
            pos=timeline.node_rect(target_stage).center().toPoint(),
        )
        qapp.processEvents()
        assert timeline.selected_stage == target_stage
        assert selected_spy.at(selected_spy.count() - 1)[0] == target_stage
        assert timeline.geometry() == baseline_geo

        # 默认 allow_toggle_off=False 时再点已选阶段仍保持选中；开启后可取消
        before_count = selected_spy.count()
        QTest.mouseClick(
            timeline,
            Qt.MouseButton.LeftButton,
            pos=timeline.node_rect(target_stage).center().toPoint(),
        )
        qapp.processEvents()
        assert timeline.selected_stage == target_stage
        assert selected_spy.count() == before_count + 1
        assert selected_spy.at(selected_spy.count() - 1)[0] == target_stage

        timeline.set_allow_toggle_off(True)
        QTest.mouseClick(
            timeline,
            Qt.MouseButton.LeftButton,
            pos=timeline.node_rect(target_stage).center().toPoint(),
        )
        qapp.processEvents()
        assert timeline.selected_stage == ""
        assert selected_spy.at(selected_spy.count() - 1)[0] == ""

        # 方向键导航选中
        timeline.setFocus()
        QTest.keyClick(timeline, Qt.Key.Key_Right)
        qapp.processEvents()
        assert timeline.selected_stage == PARTY_STAGES[0]
        QTest.keyClick(timeline, Qt.Key.Key_Right)
        qapp.processEvents()
        assert timeline.selected_stage == PARTY_STAGES[1]

        # 像素验证：选中态具有红/金渐变高亮像素，且呼吸相位变化时高亮像素有响应
        clock.step_for_test(0)
        qapp.processEvents()
        img_0 = timeline.grab().toImage()

        clock.step_for_test(3200)
        qapp.processEvents()
        img_1 = timeline.grab().toImage()

        red_hits, gold_hits = _count_red_and_gold_pixels(img_1)
        assert red_hits > 150, f"选中时间轴节点缺少红色主题像素：{red_hits}"
        assert gold_hits > 30, f"选中时间轴节点缺少金色高光像素：{gold_hits}"
        assert _image_diff_count(img_0, img_1) > 0, "选中节点金色微光应随呼吸相位变化"

        # 离开清 hover，隐藏停表
        QApplication.sendEvent(timeline, QEvent(QEvent.Type.Leave))
        qapp.processEvents()
        assert timeline.hovered_stage == ""
        assert timeline.toolTip() == ""

        timeline.hide()
        qapp.processEvents()
        assert not clock.is_running
    finally:
        timeline.close()
        timeline.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- #
# 150% DPI 真实缩放渲染校验（独立子进程设定 QT_SCALE_FACTOR=1.5）
# --------------------------------------------------------------------------- #


def test_party_widgets_render_cleanly_at_150_dpi_subprocess():
    script = """
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_SCALE_FACTOR"] = "1.5"

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget
from core.party import PARTY_STAGES
from ui.widgets.party_badge import PartyEmptyHeroCard
from ui.widgets.party_timeline import PartyStageTimeline

app = QApplication([])
host = QWidget()
host.resize(980, 540)
layout = QVBoxLayout(host)
layout.setContentsMargins(20, 20, 20, 20)
layout.setSpacing(16)

timeline = PartyStageTimeline(host)
timeline.set_counts({s: i + 2 for i, s in enumerate(PARTY_STAGES)})
timeline.set_selected_stage("预备党员")
card = PartyEmptyHeroCard(parent=host)
layout.addWidget(timeline)
layout.addWidget(card, 0, Qt.AlignmentFlag.AlignCenter)

host.show()
for _ in range(4):
    app.processEvents()

# 1. 验证 150% DPI 缩放生效
dpr = float(host.devicePixelRatioF())
assert abs(dpr - 1.5) < 0.05, f"期望 DPR=1.5，实际 {dpr}"

# 2. 空态悬浮卡物理像素约 660×360 且无阴影 Effect
card_pix = card.grab()
assert not card_pix.isNull()
assert card_pix.width() == int(round(card.width() * dpr))
assert card_pix.height() == int(round(card.height() * dpr))
assert card.graphicsEffect() is None

# 3. 时间轴热区逻辑尺寸 >= 44×56、无重叠、完整放下「入党积极分子」不省略
tl_pix = timeline.grab()
assert not tl_pix.isNull()
rects = timeline.node_rects()
font = QFont(timeline.font())
font.setPixelSize(12)
font.setBold(True)
fm = QFontMetrics(font)
for stage, rect in rects.items():
    assert rect.width() >= 44.0 and rect.height() >= 56.0
    assert rect.width() - 6.0 >= fm.horizontalAdvance(stage), (
        f"150% DPI 下阶段 {stage} 宽度 {rect.width()} 不足以完整绘制文字 {fm.horizontalAdvance(stage)}"
    )

print("DPI_150_OK")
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
    assert "DPI_150_OK" in proc.stdout
