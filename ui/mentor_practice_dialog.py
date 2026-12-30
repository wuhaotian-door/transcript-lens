"""导师自核的逐题练习、纯 QPainter 动效与积分结算窗口。"""

from __future__ import annotations

from dataclasses import dataclass
import math
import random
import time
from typing import Callable

from PySide6.QtCore import (
    QEasingCurve,
    QPointF,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QIcon,
    QImage,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QStyleOptionButton,
    QStylePainter,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from core.mentor_practice import (
    LEVEL_THRESHOLDS,
    LEVEL_TITLES,
    MAX_LEVEL,
    MODE_LABELS,
    MODE_PHOTOS,
    SettlementResult,
    resolve_level,
)
from ui.materials import (
    is_breathing_enabled,
    resume_breathing_clock,
    suspend_breathing_clock,
)
from ui.tokens import (
    COLOR_AMBIENT_DAWN_GOLD,
    COLOR_AMBIENT_MIST_BLUE,
    COLOR_DANGER,
    COLOR_DANGER_TEXT,
    COLOR_GLASS_BORDER,
    COLOR_INK,
    COLOR_INK_HEADING,
    COLOR_INK_MUTED,
    COLOR_INK_SUBTLE,
    COLOR_LINE,
    COLOR_PRIMARY,
    COLOR_PRIMARY_BORDER,
    COLOR_PRIMARY_LIGHT,
    COLOR_SUCCESS,
    COLOR_SURFACE,
    COLOR_SURFACE_ALT,
    COLOR_WARNING,
    COLOR_WARNING_TEXT,
    COLOR_WB_ACCENT,
    COLOR_WB_ACCENT_BG,
    COLOR_WB_ACCENT_BORDER,
    COLOR_WB_ACCENT_DARK,
    COLOR_WB_ACCENT_SOFT,
    COLOR_WB_PRIMARY_DARK,
    COLOR_WB_PRIMARY_SOFT,
    COLOR_WB_SECONDARY_BG,
    COLOR_WB_SECONDARY_BORDER,
    COLOR_WB_SECONDARY_DARK,
)
from ui.workbench_widgets import TaskDialog, button, label

INTRO_STAGE_TEXTS: tuple[str, str, str, str] = ("3", "2", "1", "开始")
INTRO_STAGE_DURATIONS_MS: tuple[int, int, int, int] = (700, 700, 700, 900)
INTRO_STAGE_FONT_SIZES: tuple[int, int, int, int] = (48, 64, 82, 96)
INTRO_TOTAL_DURATION_MS: int = sum(INTRO_STAGE_DURATIONS_MS)
SHAKE_DURATION_MS = 320
SHAKE_AMPLITUDE_PX = 6.0
PULSE_DURATION_MS = 360
SETTLEMENT_NORMAL_DURATION_MS = 650
SETTLEMENT_PERFECT_DURATION_MS = 900
SETTLEMENT_LEVEL_UP_DURATION_MS = 1400
SETTLEMENT_MAX_LEVEL_DURATION_MS = 1800
SETTLEMENT_PROGRESS_DURATION_MS = 650
PARTICLE_DURATION_MS = SETTLEMENT_PERFECT_DURATION_MS
PARTICLE_COUNT = 26
SETTLEMENT_PARTICLE_MAX = 48
STREAK_LIGHT_PARTICLES = 24
STREAK_LIGHT_DURATION_MS = 550
STREAK_BURST_PARTICLES = 48
STREAK_BURST_DURATION_MS = 850
STREAK_PARTICLE_MAX = 48

_PARTICLE_COLORS: tuple[str, ...] = (
    COLOR_WB_ACCENT_SOFT,
    COLOR_AMBIENT_DAWN_GOLD,
    COLOR_PRIMARY,
    COLOR_SUCCESS,
    COLOR_AMBIENT_MIST_BLUE,
    COLOR_WB_ACCENT_BORDER,
)

_GOLD_CELEBRATION_COLORS: tuple[str, ...] = (
    COLOR_AMBIENT_DAWN_GOLD,
    COLOR_WB_ACCENT_SOFT,
    COLOR_WB_ACCENT,
    COLOR_WB_ACCENT_BORDER,
    COLOR_PRIMARY,
    COLOR_AMBIENT_MIST_BLUE,
)

# 按 35% / 30% / 20% / 15% 比例交错构造 20 槽色板（COLOR_PRIMARY 7 / DAWN_GOLD 6 / SUCCESS 4 / MIST_BLUE 3）
_STREAK_PARTICLE_COLORS: tuple[str, ...] = (
    COLOR_PRIMARY,
    COLOR_AMBIENT_DAWN_GOLD,
    COLOR_SUCCESS,
    COLOR_PRIMARY,
    COLOR_AMBIENT_MIST_BLUE,
    COLOR_AMBIENT_DAWN_GOLD,
    COLOR_PRIMARY,
    COLOR_SUCCESS,
    COLOR_AMBIENT_DAWN_GOLD,
    COLOR_PRIMARY,
    COLOR_AMBIENT_MIST_BLUE,
    COLOR_AMBIENT_DAWN_GOLD,
    COLOR_PRIMARY,
    COLOR_SUCCESS,
    COLOR_PRIMARY,
    COLOR_AMBIENT_DAWN_GOLD,
    COLOR_AMBIENT_MIST_BLUE,
    COLOR_SUCCESS,
    COLOR_AMBIENT_DAWN_GOLD,
    COLOR_PRIMARY,
)


def compute_trailing_correct_streak(answers: list[dict] | tuple[dict, ...]) -> int:
    """从答题记录末尾倒序统计当前连续答对题数。"""
    streak = 0
    for ans in reversed(answers):
        if bool(ans.get("correct")):
            streak += 1
        else:
            break
    return streak


def streak_celebration_spec(streak: int) -> tuple[str, int, int] | None:
    """根据连对次数返回 (庆祝模式, 粒子总数, 时长ms)，不足阈值返回 None。"""
    if streak < 2:
        return None
    if streak >= 5 and streak % 5 == 0:
        return ("milestone", STREAK_BURST_PARTICLES, STREAK_BURST_DURATION_MS)
    if streak == 3:
        return ("fireworks", STREAK_BURST_PARTICLES, STREAK_BURST_DURATION_MS)
    return ("confetti", STREAK_LIGHT_PARTICLES, STREAK_LIGHT_DURATION_MS)


def resolve_settlement_tier(result: SettlementResult) -> str:
    """按最高档互斥原则解析结算庆典档位：first_max > level_up > perfect > normal。"""
    if int(result.before_level) < MAX_LEVEL <= int(result.after_level):
        return "first_max"
    if int(result.after_level) > int(result.before_level):
        return "level_up"
    if bool(result.perfect_bonus):
        return "perfect"
    return "normal"


def settlement_celebration_spec(result: SettlementResult) -> tuple[str, int, int]:
    """返回互斥结算档位及对应粒子数量、动画总时长 ms。"""
    tier = resolve_settlement_tier(result)
    if tier == "first_max":
        return ("first_max", SETTLEMENT_PARTICLE_MAX, SETTLEMENT_MAX_LEVEL_DURATION_MS)
    if tier == "level_up":
        return ("level_up", 36, SETTLEMENT_LEVEL_UP_DURATION_MS)
    if tier == "perfect":
        return ("perfect", PARTICLE_COUNT, SETTLEMENT_PERFECT_DURATION_MS)
    return ("normal", 0, SETTLEMENT_NORMAL_DURATION_MS)


def student_caption(row: dict) -> str:
    return f"{row['name']}（{row['student_id'].removeprefix('sid:')}）"


@dataclass(frozen=True)
class LevelProgressSegment:
    """跨级结算进度条的单段等级区间。"""

    level: int
    title: str
    floor: int
    ceil: int | None
    start_ratio: float
    end_ratio: float
    points_start: int
    points_end: int


def _ratio_in_level(points: int, level: int, thresholds: tuple[int, ...]) -> float:
    if level >= len(thresholds):
        return 1.0
    floor = thresholds[level - 1]
    ceil = thresholds[level]
    span = max(1, ceil - floor)
    return max(0.0, min(1.0, (points - floor) / span))


def build_level_segments(result: SettlementResult) -> list[LevelProgressSegment]:
    """将跨级积分变化拆分为先蓄满旧等级、再进入新等级余量的连续段落。"""
    thresholds = tuple(result.level_thresholds) or LEVEL_THRESHOLDS
    max_lv = len(thresholds)
    titles = LEVEL_TITLES
    before_lv = max(1, min(max_lv, int(result.before_level)))
    after_lv = max(before_lv, min(max_lv, int(result.after_level)))

    def _title_for(lv: int) -> str:
        if lv == before_lv and result.before_title:
            return result.before_title
        if lv == after_lv and result.after_title:
            return result.after_title
        if 1 <= lv <= len(titles):
            return titles[lv - 1]
        return resolve_level(thresholds[lv - 1]).title

    if before_lv == after_lv:
        if after_lv >= max_lv:
            return [
                LevelProgressSegment(
                    level=after_lv,
                    title=_title_for(after_lv),
                    floor=thresholds[-1],
                    ceil=None,
                    start_ratio=1.0,
                    end_ratio=1.0,
                    points_start=result.before_points,
                    points_end=result.after_points,
                )
            ]
        return [
            LevelProgressSegment(
                level=after_lv,
                title=_title_for(after_lv),
                floor=thresholds[after_lv - 1],
                ceil=thresholds[after_lv],
                start_ratio=_ratio_in_level(result.before_points, after_lv, thresholds),
                end_ratio=_ratio_in_level(result.after_points, after_lv, thresholds),
                points_start=result.before_points,
                points_end=result.after_points,
            )
        ]

    segments: list[LevelProgressSegment] = [
        LevelProgressSegment(
            level=before_lv,
            title=_title_for(before_lv),
            floor=thresholds[before_lv - 1],
            ceil=thresholds[before_lv],
            start_ratio=_ratio_in_level(result.before_points, before_lv, thresholds),
            end_ratio=1.0,
            points_start=result.before_points,
            points_end=thresholds[before_lv],
        )
    ]
    for lv in range(before_lv + 1, after_lv):
        segments.append(
            LevelProgressSegment(
                level=lv,
                title=_title_for(lv),
                floor=thresholds[lv - 1],
                ceil=thresholds[lv],
                start_ratio=0.0,
                end_ratio=1.0,
                points_start=thresholds[lv - 1],
                points_end=thresholds[lv],
            )
        )
    if after_lv >= max_lv:
        segments.append(
            LevelProgressSegment(
                level=after_lv,
                title=_title_for(after_lv),
                floor=thresholds[-1],
                ceil=None,
                start_ratio=0.0,
                end_ratio=1.0,
                points_start=thresholds[-1],
                points_end=result.after_points,
            )
        )
    else:
        segments.append(
            LevelProgressSegment(
                level=after_lv,
                title=_title_for(after_lv),
                floor=thresholds[after_lv - 1],
                ceil=thresholds[after_lv],
                start_ratio=0.0,
                end_ratio=_ratio_in_level(result.after_points, after_lv, thresholds),
                points_start=thresholds[after_lv - 1],
                points_end=result.after_points,
            )
        )
    return segments


class _QuizOptionButton(QPushButton):
    """答题选项按钮：答错通过 painter.translate 水平抖动，geometry 恒定不变。"""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("QuizChoice")
        self.setCheckable(True)
        self.setAutoDefault(False)
        self._shake_offset: float = 0.0
        self._pulse_alpha: int = 0
        self._shake_anim: QVariantAnimation | None = None
        self._pulse_anim: QVariantAnimation | None = None
        self._on_shake_done: Callable[[], None] | None = None
        self._on_pulse_done: Callable[[], None] | None = None

    @property
    def shake_offset(self) -> float:
        return self._shake_offset

    @property
    def is_shaking(self) -> bool:
        return bool(
            self._shake_anim is not None
            and self._shake_anim.state() == QVariantAnimation.State.Running
        )

    @property
    def is_pulsing(self) -> bool:
        return bool(
            self._pulse_anim is not None
            and self._pulse_anim.state() == QVariantAnimation.State.Running
        )

    def _compute_shake_offset(self, t: float) -> float:
        clamped = max(0.0, min(1.0, float(t)))
        if clamped >= 0.999:
            return 0.0
        return SHAKE_AMPLITUDE_PX * math.exp(-3.8 * clamped) * math.sin(5.0 * math.pi * clamped)

    def step_shake_for_test(self, t: float) -> float:
        """供测试按归一化进度 [0, 1] 步进水平抖动偏移量。"""
        self._shake_offset = self._compute_shake_offset(t)
        self.update()
        return self._shake_offset

    def trigger_shake(self, on_done: Callable[[], None] | None = None) -> None:
        self._stop_shake(fire_callback=True)
        self._on_shake_done = on_done
        anim = QVariantAnimation(self)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setDuration(SHAKE_DURATION_MS)
        anim.setEasingCurve(QEasingCurve.Type.Linear)
        anim.valueChanged.connect(self._on_shake_value)
        anim.finished.connect(self._on_shake_finished)
        self._shake_anim = anim
        try:
            anim.start()
        except Exception:
            self._stop_shake(fire_callback=True)
            raise

    def trigger_correct_pulse(self, on_done: Callable[[], None] | None = None) -> None:
        self._stop_pulse(fire_callback=True)
        self._on_pulse_done = on_done
        anim = QVariantAnimation(self)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setDuration(PULSE_DURATION_MS)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(self._on_pulse_value)
        anim.finished.connect(self._on_pulse_finished)
        self._pulse_anim = anim
        try:
            anim.start()
        except Exception:
            self._stop_pulse(fire_callback=True)
            raise

    def stop_animations(self) -> None:
        self._stop_shake(fire_callback=True)
        self._stop_pulse(fire_callback=True)

    def _stop_shake(self, *, fire_callback: bool) -> None:
        anim = self._shake_anim
        self._shake_anim = None
        if anim is not None:
            if anim.state() == QVariantAnimation.State.Running:
                anim.stop()
            anim.deleteLater()
        self._shake_offset = 0.0
        self.update()
        cb = self._on_shake_done
        self._on_shake_done = None
        if fire_callback and cb is not None:
            cb()

    def _stop_pulse(self, *, fire_callback: bool) -> None:
        anim = self._pulse_anim
        self._pulse_anim = None
        if anim is not None:
            if anim.state() == QVariantAnimation.State.Running:
                anim.stop()
            anim.deleteLater()
        self._pulse_alpha = 0
        self.update()
        cb = self._on_pulse_done
        self._on_pulse_done = None
        if fire_callback and cb is not None:
            cb()

    def _on_shake_value(self, value: object) -> None:
        try:
            t = float(value)
        except (TypeError, ValueError):
            t = 1.0
        self._shake_offset = self._compute_shake_offset(t)
        self.update()

    def _on_shake_finished(self) -> None:
        self._stop_shake(fire_callback=True)

    def _on_pulse_value(self, value: object) -> None:
        try:
            t = max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            t = 1.0
        self._pulse_alpha = int(round(135 * math.sin(math.pi * t)))
        self.update()

    def _on_pulse_finished(self) -> None:
        self._stop_pulse(fire_callback=True)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QStylePainter(self)
        if abs(self._shake_offset) >= 0.05:
            painter.translate(self._shake_offset, 0.0)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        if self._pulse_alpha > 0:
            ring = QColor(COLOR_SUCCESS)
            ring.setAlpha(self._pulse_alpha)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(ring, 2.0))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(2.0, 2.0, -2.0, -2.0), 7.0, 7.0)


@dataclass(frozen=True)
class _IntroFrameState:
    """测前三段引导单帧状态快照。"""

    stage_index: int
    text: str
    alpha: float
    offset_y_px: float
    offset_x_px: float
    scale: float
    font_px: int
    weight: QFont.Weight
    color_token: str
    glow_radius_px: float
    glow_alpha: float
    ring_radii: tuple[tuple[float, float], ...]


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _ease_out_cubic(u: float) -> float:
    t = _clamp01(u)
    return 1.0 - (1.0 - t) ** 3


def _ease_out_back(u: float) -> float:
    t = _clamp01(u)
    c1 = 1.70158
    c3 = c1 + 1.0
    shifted = t - 1.0
    return 1.0 + c3 * (shifted ** 3) + c1 * (shifted ** 2)


def compute_intro_frame_state(
    elapsed_ms: float,
    *,
    reduced_motion: bool = False,
) -> _IntroFrameState:
    """计算测前四拍倒计时引导（3 / 2 / 1 / 开始，700/700/700/900 ms）任意时刻的帧状态。"""
    t = max(0.0, float(elapsed_ms))
    d1, d2, d3, d4 = INTRO_STAGE_DURATIONS_MS
    t2_start = float(d1)
    t3_start = float(d1 + d2)
    t4_start = float(d1 + d2 + d3)
    total = float(d1 + d2 + d3 + d4)

    if t >= total:
        return _IntroFrameState(
            stage_index=0,
            text="",
            alpha=0.0,
            offset_y_px=0.0,
            offset_x_px=0.0,
            scale=1.0,
            font_px=INTRO_STAGE_FONT_SIZES[-1],
            weight=QFont.Weight.Bold,
            color_token=COLOR_PRIMARY,
            glow_radius_px=0.0,
            glow_alpha=0.0,
            ring_radii=(),
        )

    if t < t2_start:
        stage_idx = 1
        local = t
        stage_dur = float(d1)
        color_token = COLOR_WB_PRIMARY_DARK
        weight = QFont.Weight.DemiBold
    elif t < t3_start:
        stage_idx = 2
        local = t - t2_start
        stage_dur = float(d2)
        color_token = COLOR_PRIMARY
        weight = QFont.Weight.DemiBold
    elif t < t4_start:
        stage_idx = 3
        local = t - t3_start
        stage_dur = float(d3)
        color_token = COLOR_PRIMARY
        weight = QFont.Weight.Bold
    else:
        stage_idx = 4
        local = t - t4_start
        stage_dur = float(d4)
        color_token = COLOR_PRIMARY
        weight = QFont.Weight.Bold

    font_px = INTRO_STAGE_FONT_SIZES[stage_idx - 1]
    text = INTRO_STAGE_TEXTS[stage_idx - 1]

    if reduced_motion:
        return _IntroFrameState(
            stage_index=stage_idx,
            text=text,
            alpha=1.0,
            offset_y_px=0.0,
            offset_x_px=0.0,
            scale=1.0,
            font_px=font_px,
            weight=weight,
            color_token=color_token,
            glow_radius_px=0.0,
            glow_alpha=0.0,
            ring_radii=(),
        )

    # 每拍前 180ms 由 0.78 放大至 1.12，随后 120ms 回落至 1.00，余段定格，末拍最后 200ms 淡出
    if local < 180.0:
        e = _ease_out_cubic(local / 180.0)
        scale = 0.78 + 0.34 * e
        alpha = min(1.0, _clamp01(local / 90.0))
    elif local < 300.0:
        e = _ease_out_cubic((local - 180.0) / 120.0)
        scale = 1.12 - 0.12 * e
        alpha = 1.0
    elif stage_idx == 4 and local >= stage_dur - 200.0:
        scale = 1.0
        alpha = 1.0 - _clamp01((local - (stage_dur - 200.0)) / 200.0)
    else:
        scale = 1.0
        alpha = 1.0

    # 光环与脉冲层级：拍1单环 → 拍2双环 → 拍3亮脉冲+双环 → 拍4双环扩散+强脉冲+微震
    glow_r = 0.0
    glow_a = 0.0
    rings: list[tuple[float, float]] = []
    if stage_idx == 1:
        if local <= 480.0:
            ru = _clamp01(local / 480.0)
            rings.append((24.0 + 68.0 * _ease_out_cubic(ru), 0.36 * (1.0 - ru)))
            glow_r = 24.0 + 52.0 * _ease_out_cubic(ru)
            glow_a = 0.14 * (1.0 - ru)
    elif stage_idx == 2:
        for delay_ms, max_alpha in ((0.0, 0.40), (70.0, 0.30)):
            rt = local - delay_ms
            if 0.0 <= rt <= 460.0:
                ru = _clamp01(rt / 460.0)
                rings.append((24.0 + 88.0 * _ease_out_cubic(ru), max_alpha * (1.0 - ru)))
        if local <= 460.0:
            gu = _clamp01(local / 460.0)
            glow_r = 24.0 + 70.0 * _ease_out_cubic(gu)
            glow_a = 0.18 * (1.0 - gu)
    elif stage_idx == 3:
        if local <= 520.0:
            gu = _clamp01(local / 520.0)
            glow_r = 26.0 + 96.0 * _ease_out_cubic(gu)
            glow_a = 0.34 * (1.0 - gu)
        for delay_ms, max_alpha in ((0.0, 0.46), (70.0, 0.34)):
            rt = local - delay_ms
            if 0.0 <= rt <= 480.0:
                ru = _clamp01(rt / 480.0)
                rings.append((24.0 + 102.0 * _ease_out_cubic(ru), max_alpha * (1.0 - ru)))
    else:
        if local <= 520.0:
            gu = _clamp01(local / 520.0)
            glow_r = 28.0 + 104.0 * _ease_out_cubic(gu)
            glow_a = 0.38 * (1.0 - gu)
        for delay_ms, max_alpha in ((0.0, 0.50), (80.0, 0.38)):
            rt = local - delay_ms
            if 0.0 <= rt <= 480.0:
                ru = _clamp01(rt / 480.0)
                rings.append((26.0 + 116.0 * _ease_out_cubic(ru), max_alpha * (1.0 - ru)))

    # 末拍命中瞬间水平微震（180 ~ 252ms）
    dx = 0.0
    if stage_idx == 4:
        if 180.0 <= local < 205.0:
            dx = -2.0
        elif 205.0 <= local < 230.0:
            dx = 2.0
        elif 230.0 <= local < 252.0:
            dx = -1.0

    return _IntroFrameState(
        stage_index=stage_idx,
        text=text,
        alpha=alpha,
        offset_y_px=0.0,
        offset_x_px=dx,
        scale=scale,
        font_px=font_px,
        weight=weight,
        color_token=color_token,
        glow_radius_px=glow_r,
        glow_alpha=glow_a,
        ring_radii=tuple(rings),
    )


class _CountdownStageWidget(QWidget):
    """纯 QPainter 四拍递增倒计时引导页（零 QGraphicsOpacityEffect）。"""

    finished = Signal()
    cancel_requested = Signal()

    def __init__(self, kind_label: str, scope: str, total: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._kind_label = kind_label
        self._scope = scope
        self._total = total
        self._elapsed_ms: float = 0.0
        self._completed = False
        self._anim: QVariantAnimation | None = None
        self._on_clock_release: Callable[[], None] | None = None
        self._frame_state = compute_intro_frame_state(0.0, reduced_motion=not is_breathing_enabled())

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 12, 20, 8)
        layout.setSpacing(10)

        head = label(f"{kind_label} · {scope}", "H2")
        head.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(head)

        sub = label(f"共 {total} 题 · 请看清题目后作答", "Muted")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setWordWrap(True)
        layout.addWidget(sub)

        self._stage_canvas = _IntroStageCanvas(self)
        layout.addWidget(self._stage_canvas, 1, Qt.AlignmentFlag.AlignCenter)

        self._hint = label("专注准备，即将进入练习", "Muted")
        self._hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._hint)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.skip_button = button("跳过引导", self.skip, "Primary")
        self.close_button = button("关闭练习", self.cancel_requested.emit)
        footer.addWidget(self.close_button)
        footer.addWidget(self.skip_button)
        footer.addStretch(1)
        layout.addLayout(footer)

        self._sync_visual(0.0)

    @property
    def current_stage(self) -> int:
        if self._completed or self._elapsed_ms >= float(INTRO_TOTAL_DURATION_MS):
            return 0
        return self._frame_state.stage_index

    @property
    def current_digit(self) -> int:
        """兼容属性：引导进行中返回当前阶段号（1/2/3），结束后返回 0。"""
        return self.current_stage

    @property
    def current_text(self) -> str:
        return "" if self._completed else self._frame_state.text

    @property
    def frame_state(self) -> _IntroFrameState:
        return self._frame_state

    @property
    def is_running(self) -> bool:
        return bool(
            self._anim is not None
            and self._anim.state() == QVariantAnimation.State.Running
        )

    def start(self, on_clock_release: Callable[[], None] | None = None) -> None:
        if self._completed or self.is_running:
            if on_clock_release is not None and not self.is_running:
                on_clock_release()
            return
        self._on_clock_release = on_clock_release
        anim = QVariantAnimation(self)
        anim.setStartValue(0.0)
        anim.setEndValue(float(INTRO_TOTAL_DURATION_MS))
        anim.setDuration(INTRO_TOTAL_DURATION_MS)
        anim.setEasingCurve(QEasingCurve.Type.Linear)
        anim.valueChanged.connect(self._on_anim_value)
        anim.finished.connect(self._on_anim_finished)
        self._anim = anim
        try:
            anim.start()
        except Exception:
            self._release_clock()
            raise

    def step_for_test(self, elapsed_ms: float) -> int:
        """将测前引导推进到指定毫秒位置，返回当前阶段序号（1/2/3/4/0）。"""
        clamped = max(0.0, min(float(INTRO_TOTAL_DURATION_MS), float(elapsed_ms)))
        if self._anim is not None and self._anim.state() == QVariantAnimation.State.Running:
            self._anim.setCurrentTime(int(round(clamped)))
        self._sync_visual(clamped)
        if clamped >= float(INTRO_TOTAL_DURATION_MS):
            self._finish()
        return self.current_stage

    def skip(self) -> None:
        self._finish()

    def stop(self) -> None:
        anim = self._anim
        self._anim = None
        if anim is not None:
            if anim.state() == QVariantAnimation.State.Running:
                anim.stop()
            anim.deleteLater()
        self._release_clock()

    def _release_clock(self) -> None:
        cb = self._on_clock_release
        self._on_clock_release = None
        if cb is not None:
            cb()

    def _sync_visual(self, elapsed_ms: float) -> None:
        self._elapsed_ms = max(0.0, min(float(INTRO_TOTAL_DURATION_MS), float(elapsed_ms)))
        self._frame_state = compute_intro_frame_state(
            self._elapsed_ms,
            reduced_motion=not is_breathing_enabled(),
        )
        self._stage_canvas.set_state(self._frame_state)

    def _on_anim_value(self, value: object) -> None:
        try:
            v = float(value)
        except (TypeError, ValueError):
            v = float(INTRO_TOTAL_DURATION_MS)
        self._sync_visual(v)

    def _on_anim_finished(self) -> None:
        self._finish()

    def _finish(self) -> None:
        if self._completed:
            self.stop()
            return
        self._completed = True
        self._sync_visual(float(INTRO_TOTAL_DURATION_MS))
        try:
            self.stop()
        finally:
            self._release_clock()
        self.finished.emit()


class _IntroStageCanvas(QWidget):
    """四拍递增引导文案与光晕扩散、微震的纯 QPainter 画布。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state = compute_intro_frame_state(0.0)
        self.setMinimumSize(360, 292)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_state(self, state: _IntroFrameState) -> None:
        self._state = state
        self.update()

    def _compute_uniform_fit_scale(self, width: float, height: float) -> float:
        """按最宽文字与最大基准字号（96px）及峰值 1.12 倍统一缩小，确保绝不裁切。"""
        max_font = QFont(self.font())
        max_font.setPixelSize(max(INTRO_STAGE_FONT_SIZES))
        max_font.setWeight(QFont.Weight.Bold)
        fm = QFontMetrics(max_font)
        peak_w = max(float(fm.horizontalAdvance(txt)) for txt in INTRO_STAGE_TEXTS) * 1.12
        peak_h = float(fm.height()) * 1.12
        avail_w = max(60.0, width - 24.0)
        avail_h = max(60.0, height - 20.0)
        return min(1.0, avail_w / max(1.0, peak_w), avail_h / max(1.0, peak_h))

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        w, h = float(self.width()), float(self.height())
        if w <= 4.0 or h <= 4.0:
            painter.end()
            return

        center = QPointF(w / 2.0, h / 2.0)
        max_avail_r = max(48.0, min(w, h) * 0.48)
        radius_scale = min(1.0, max_avail_r / 142.0)

        # 背景温和氛围底圈，确保离屏视觉识别与非白屏对比
        bg_r = min(w, h) * 0.42
        bg_glow = QRadialGradient(center, bg_r)
        c_bg_in = QColor(COLOR_PRIMARY_LIGHT)
        c_bg_in.setAlpha(210)
        c_bg_out = QColor(COLOR_PRIMARY_LIGHT)
        c_bg_out.setAlpha(0)
        bg_glow.setColorAt(0.0, c_bg_in)
        bg_glow.setColorAt(1.0, c_bg_out)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg_glow)
        painter.drawEllipse(center, bg_r, bg_r)

        state = self._state

        # 径向脉冲光晕
        if state.glow_alpha > 0.005 and state.glow_radius_px > 1.0:
            r_glow = state.glow_radius_px * radius_scale
            burst = QRadialGradient(center, r_glow)
            c_in = QColor(COLOR_AMBIENT_DAWN_GOLD if state.stage_index == 4 else COLOR_PRIMARY)
            c_in.setAlpha(int(round(255.0 * state.glow_alpha)))
            c_out = QColor(c_in.red(), c_in.green(), c_in.blue(), 0)
            burst.setColorAt(0.0, c_in)
            burst.setColorAt(1.0, c_out)
            painter.setBrush(burst)
            painter.drawEllipse(center, r_glow, r_glow)

        # 扩散细圆环
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for idx, (ring_r, ring_a) in enumerate(state.ring_radii):
            if ring_a <= 0.01:
                continue
            ring_tok = (
                COLOR_AMBIENT_DAWN_GOLD
                if (state.stage_index == 4 and idx == 1)
                else (COLOR_PRIMARY if idx == 0 else COLOR_AMBIENT_MIST_BLUE)
            )
            c_ring = QColor(ring_tok)
            c_ring.setAlpha(int(round(255.0 * ring_a)))
            painter.setPen(QPen(c_ring, 2.2 if idx == 0 else 1.6))
            scaled_r = ring_r * radius_scale
            painter.drawEllipse(center, scaled_r, scaled_r)

        # 逐阶放大文字（3 -> 2 -> 1 -> 开始），统一等比防裁切，中心固定不变
        if state.text and state.alpha > 0.01:
            fit_scale = self._compute_uniform_fit_scale(w, h)
            total_scale = state.scale * fit_scale
            painter.save()
            painter.translate(center.x() + state.offset_x_px, center.y() + state.offset_y_px)
            painter.scale(total_scale, total_scale)

            font = QFont(self.font())
            font.setPixelSize(state.font_px)
            font.setWeight(state.weight)
            painter.setFont(font)

            txt_color = QColor(state.color_token)
            txt_color.setAlpha(int(round(255.0 * max(0.0, min(1.0, state.alpha)))))
            painter.setPen(txt_color)

            box_w = max(240.0, (w - 24.0) / max(0.4, total_scale))
            text_rect = QRectF(-box_w * 0.5, -80.0, box_w, 160.0)
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, state.text)
            painter.restore()

        painter.end()


class _LevelProgressBarWidget(QWidget):
    """纯 QPainter 跨级积分进度条：跨级时先蓄满旧等级再进入新等级余量。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._result: SettlementResult | None = None
        self._segments: list[LevelProgressSegment] = []
        self._weights: list[float] = []
        self._total_weight: float = 1.0
        self._anim: QVariantAnimation | None = None
        self._on_clock_release: Callable[[], None] | None = None
        self._progress_t: float = 1.0
        self._displayed_level: int = 1
        self._displayed_title: str = LEVEL_TITLES[0]
        self._displayed_points: int = 0
        self._displayed_ratio: float = 0.0
        self._displayed_floor: int = 0
        self._displayed_ceil: int | None = LEVEL_THRESHOLDS[1]
        self.setMinimumHeight(88)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    @property
    def segments(self) -> list[LevelProgressSegment]:
        return list(self._segments)

    @property
    def displayed_level(self) -> int:
        return self._displayed_level

    @property
    def displayed_title(self) -> str:
        return self._displayed_title

    @property
    def displayed_points(self) -> int:
        return self._displayed_points

    @property
    def displayed_ratio(self) -> float:
        return self._displayed_ratio

    @property
    def is_animating(self) -> bool:
        return bool(
            self._anim is not None
            and self._anim.state() == QVariantAnimation.State.Running
        )

    def start_settlement(
        self,
        result: SettlementResult,
        *,
        animate: bool = True,
        on_clock_release: Callable[[], None] | None = None,
    ) -> None:
        self.stop()
        self._result = result
        self._segments = build_level_segments(result)
        self._weights = [
            max(0.22, abs(seg.end_ratio - seg.start_ratio)) for seg in self._segments
        ]
        self._total_weight = max(0.001, sum(self._weights))
        self._on_clock_release = on_clock_release

        has_change = result.after_points != result.before_points or result.after_level != result.before_level
        if not animate or not has_change:
            self._apply_normalized_progress(1.0)
            self._release_clock()
            return

        self._apply_normalized_progress(0.0)
        anim = QVariantAnimation(self)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setDuration(SETTLEMENT_PROGRESS_DURATION_MS)
        anim.setEasingCurve(QEasingCurve.Type.InOutQuad)
        anim.valueChanged.connect(self._on_anim_value)
        anim.finished.connect(self._on_anim_finished)
        self._anim = anim
        try:
            anim.start()
        except Exception:
            self._release_clock()
            raise

    def set_progress_for_test(self, t: float) -> None:
        """直接将进度条设置到归一化进度 t ∈ [0.0, 1.0]，便于验证跨级过程。"""
        self._apply_normalized_progress(t)

    def stop(self) -> None:
        anim = self._anim
        self._anim = None
        if anim is not None:
            if anim.state() == QVariantAnimation.State.Running:
                anim.stop()
            anim.deleteLater()
        if self._result is not None and self._segments:
            self._apply_normalized_progress(1.0)
        self._release_clock()

    def _release_clock(self) -> None:
        cb = self._on_clock_release
        self._on_clock_release = None
        if cb is not None:
            cb()

    def _apply_normalized_progress(self, t: float) -> None:
        clamped = max(0.0, min(1.0, float(t)))
        self._progress_t = clamped
        if not self._segments:
            return
        if clamped <= 0.0:
            seg = self._segments[0]
            local_u = 0.0
        elif clamped >= 1.0:
            seg = self._segments[-1]
            local_u = 1.0
        else:
            cursor = clamped * self._total_weight
            acc = 0.0
            seg = self._segments[-1]
            local_u = 1.0
            for candidate, weight in zip(self._segments, self._weights):
                if cursor <= acc + weight:
                    seg = candidate
                    local_u = max(0.0, min(1.0, (cursor - acc) / weight))
                    break
                acc += weight

        self._displayed_level = seg.level
        self._displayed_title = seg.title
        self._displayed_floor = seg.floor
        self._displayed_ceil = seg.ceil
        self._displayed_ratio = seg.start_ratio + (seg.end_ratio - seg.start_ratio) * local_u
        self._displayed_points = int(round(seg.points_start + (seg.points_end - seg.points_start) * local_u))
        self.update()

    def _on_anim_value(self, value: object) -> None:
        try:
            t = float(value)
        except (TypeError, ValueError):
            t = 1.0
        self._apply_normalized_progress(t)

    def _on_anim_finished(self) -> None:
        try:
            self._apply_normalized_progress(1.0)
            anim = self._anim
            self._anim = None
            if anim is not None:
                anim.deleteLater()
        finally:
            self._release_clock()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        is_max = self._displayed_level >= MAX_LEVEL

        # 卡片底盘
        bg_path = QPainterPath()
        bg_path.addRoundedRect(rect, 10.0, 10.0)
        painter.fillPath(bg_path, QColor(COLOR_WB_ACCENT_BG if is_max else COLOR_SURFACE_ALT))
        painter.setPen(QPen(QColor(COLOR_WB_ACCENT_BORDER if is_max else COLOR_GLASS_BORDER), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(bg_path)

        pad_x = 16.0
        top_y = 12.0

        # 左侧等级徽章
        badge_text = f"Lv.{self._displayed_level} {self._displayed_title}"
        badge_font = QFont(self.font())
        badge_font.setPixelSize(13)
        badge_font.setBold(True)
        bfm = QFontMetrics(badge_font)
        badge_w = bfm.horizontalAdvance(badge_text) + 20.0
        badge_rect = QRectF(pad_x, top_y, badge_w, 26.0)
        badge_path = QPainterPath()
        badge_path.addRoundedRect(badge_rect, 13.0, 13.0)
        painter.fillPath(badge_path, QColor(COLOR_WB_ACCENT_BORDER if is_max else COLOR_PRIMARY_LIGHT))
        painter.setPen(QPen(QColor(COLOR_WB_ACCENT_SOFT if is_max else COLOR_PRIMARY_BORDER), 1.0))
        painter.drawPath(badge_path)
        painter.setFont(badge_font)
        painter.setPen(QColor(COLOR_WB_ACCENT_DARK if is_max else COLOR_WB_PRIMARY_DARK))
        painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, badge_text)

        # 右侧累计积分
        pts_text = f"累计 {self._displayed_points:,} 分"
        pts_font = QFont(self.font())
        pts_font.setPixelSize(13)
        pts_font.setBold(True)
        painter.setFont(pts_font)
        painter.setPen(QColor(COLOR_INK_HEADING))
        pts_rect = QRectF(badge_rect.right() + 10.0, top_y, max(40.0, rect.right() - badge_rect.right() - pad_x - 10.0), 26.0)
        painter.drawText(pts_rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, pts_text)

        # 进度条轨道
        bar_rect = QRectF(pad_x, top_y + 34.0, max(60.0, rect.width() - pad_x * 2.0), 12.0)
        track_path = QPainterPath()
        track_path.addRoundedRect(bar_rect, 6.0, 6.0)
        painter.fillPath(track_path, QColor(COLOR_LINE))

        if self._displayed_ratio > 0.005:
            fill_w = max(12.0, bar_rect.width() * min(1.0, self._displayed_ratio))
            fill_rect = QRectF(bar_rect.x(), bar_rect.y(), min(bar_rect.width(), fill_w), bar_rect.height())
            fill_path = QPainterPath()
            fill_path.addRoundedRect(fill_rect, 6.0, 6.0)
            grad = QLinearGradient(fill_rect.topLeft(), fill_rect.topRight())
            if is_max:
                grad.setColorAt(0.0, QColor(COLOR_WB_ACCENT))
                grad.setColorAt(1.0, QColor(COLOR_WB_ACCENT_SOFT))
            else:
                grad.setColorAt(0.0, QColor(COLOR_WB_PRIMARY_DARK))
                grad.setColorAt(1.0, QColor(COLOR_AMBIENT_MIST_BLUE))
            painter.fillPath(fill_path, grad)

        # 底部下一级门槛说明
        note_font = QFont(self.font())
        note_font.setPixelSize(12)
        painter.setFont(note_font)
        painter.setPen(QColor(COLOR_INK_MUTED))
        if self._displayed_ceil is None:
            note_text = "已达最高称号 · 桃李满园"
        else:
            rem = max(0, self._displayed_ceil - self._displayed_points)
            next_lv = self._displayed_level + 1
            next_title = LEVEL_TITLES[next_lv - 1] if 1 <= next_lv <= len(LEVEL_TITLES) else ""
            note_text = f"当前级进度 {int(round(self._displayed_ratio * 100))}% · 距 Lv.{next_lv} {next_title} 还差 {rem:,} 分"
        note_rect = QRectF(pad_x, bar_rect.bottom() + 6.0, rect.width() - pad_x * 2.0, 20.0)
        painter.drawText(note_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, note_text)
        painter.end()


@dataclass(frozen=True)
class _ParticleSpec:
    origin_rx: float
    origin_ry: float
    vx: float
    vy: float
    size: float
    rot: float
    v_rot: float
    kind: str
    color_token: str
    gravity: float = 240.0
    trail: bool = False
    delay_sec: float = 0.0


class _BaseParticlesOverlay(QWidget):
    """纯 QPainter 几何粒子叠加层基类（鼠标穿透、无 QGraphicsOpacityEffect）。"""

    def __init__(
        self,
        parent: QWidget,
        *,
        object_name: str,
        duration_ms: int,
        fade_in_ratio: float,
        fade_out_start: float,
        tick_ms: int = 24,
    ) -> None:
        super().__init__(parent)
        self.setObjectName(object_name)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self._active = False
        self._elapsed_ms = 0.0
        self._last_mono: float | None = None
        self._timer: QTimer | None = None
        self._tick_ms = int(tick_ms)
        self._duration_ms = int(duration_ms)
        self._fade_in_ratio = float(fade_in_ratio)
        self._fade_out_start = float(fade_out_start)
        self._on_finished: Callable[[], None] | None = None
        self._specs: list[_ParticleSpec] = []
        self.hide()

    @property
    def particle_count(self) -> int:
        return len(self._specs)

    @property
    def duration_ms(self) -> int:
        return self._duration_ms

    @property
    def is_animating(self) -> bool:
        return self._active

    def _begin_playback(self, on_finished: Callable[[], None] | None = None) -> None:
        self._on_finished = on_finished
        self._active = True
        self._elapsed_ms = 0.0
        self._last_mono = time.monotonic()
        if self.parentWidget() is not None:
            self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        if self._timer is None:
            self._timer = QTimer(self)
            self._timer.setInterval(self._tick_ms)
            self._timer.timeout.connect(self._on_tick)
        try:
            self._timer.start()
        except Exception:
            self.stop()
            raise
        self.update()

    def step_for_test(self, elapsed_ms: float) -> bool:
        """将粒子推进至指定已流逝毫秒数；到达总时长时自动停止隐藏并返回 False。"""
        if not self._active:
            return False
        self._elapsed_ms = max(0.0, float(elapsed_ms))
        if self._elapsed_ms >= float(self._duration_ms):
            self.stop()
            return False
        self.update()
        return True

    def stop(self) -> None:
        if self._timer is not None and isValid(self._timer) and self._timer.isActive():
            self._timer.stop()
        self._active = False
        self._last_mono = None
        self.hide()
        cb = self._on_finished
        self._on_finished = None
        if cb is not None:
            cb()

    def _on_tick(self) -> None:
        if not self._active:
            self.stop()
            return
        now = time.monotonic()
        delta_ms = (
            float(self._tick_ms)
            if self._last_mono is None
            else max(0.0, (now - self._last_mono) * 1000.0)
        )
        self._last_mono = now
        self._elapsed_ms += delta_ms
        if self._elapsed_ms >= float(self._duration_ms):
            self.stop()
            return
        self.update()

    def _paint_extra(self, _painter: QPainter, _w: float, _h: float, _t: float, _sec: float) -> None:
        """子类覆写以绘制星芒、光波或连击数字等补充层（不遮挡核心交互区）。"""

    def paintEvent(self, _event) -> None:  # noqa: N802
        if not self._active or self._duration_ms <= 0:
            return
        w, h = float(self.width()), float(self.height())
        if w <= 2.0 or h <= 2.0:
            return
        t = max(0.0, min(1.0, self._elapsed_ms / float(self._duration_ms)))
        sec = self._elapsed_ms / 1000.0

        if self._fade_in_ratio > 0.0 and t < self._fade_in_ratio:
            alpha_scale = t / self._fade_in_ratio
        elif t > self._fade_out_start:
            alpha_scale = max(0.0, (1.0 - t) / max(0.001, 1.0 - self._fade_out_start))
        else:
            alpha_scale = 1.0
        alpha = int(round(235 * alpha_scale))
        if alpha <= 0:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        for spec in self._specs:
            if sec < spec.delay_sec:
                continue
            local_sec = sec - spec.delay_sec
            px = spec.origin_rx * w + spec.vx * local_sec
            py = spec.origin_ry * h + spec.vy * local_sec + 0.5 * spec.gravity * local_sec * local_sec
            if px < -24.0 or px > w + 24.0 or py < -24.0 or py > h + 24.0:
                continue

            color = QColor(spec.color_token)
            color.setAlpha(alpha)

            if spec.trail and local_sec > 0.005:
                tail_sec = max(0.0, local_sec - 0.055)
                tx = spec.origin_rx * w + spec.vx * tail_sec
                ty = spec.origin_ry * h + spec.vy * tail_sec + 0.5 * spec.gravity * tail_sec * tail_sec
                tail_color = QColor(spec.color_token)
                tail_color.setAlpha(int(round(alpha * 0.45)))
                tail_pen = QPen(tail_color, max(1.4, spec.size * 0.35))
                tail_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(tail_pen)
                painter.drawLine(QPointF(tx, ty), QPointF(px, py))

            painter.save()
            painter.translate(px, py)
            painter.rotate(spec.rot + spec.v_rot * local_sec)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            s = spec.size
            if spec.kind == "dot":
                painter.drawEllipse(QPointF(0.0, 0.0), s * 0.52, s * 0.52)
            elif spec.kind == "ribbon":
                painter.drawRoundedRect(QRectF(-s * 0.85, -s * 0.25, s * 1.7, s * 0.5), 1.5, 1.5)
            elif spec.kind == "diamond":
                poly = QPolygonF([
                    QPointF(0.0, -s * 0.75),
                    QPointF(s * 0.65, 0.0),
                    QPointF(0.0, s * 0.75),
                    QPointF(-s * 0.65, 0.0),
                ])
                painter.drawPolygon(poly)
            else:
                inner = s * 0.30
                pts = []
                for k in range(8):
                    ang = k * math.pi / 4.0
                    rad = s * 0.85 if k % 2 == 0 else inner
                    pts.append(QPointF(math.cos(ang) * rad, math.sin(ang) * rad))
                painter.drawPolygon(QPolygonF(pts))
            painter.restore()

        self._paint_extra(painter, w, h, t, sec)
        painter.end()


class _CelebrationParticlesOverlay(_BaseParticlesOverlay):
    """页 2 分档结算纯 QPainter 粒子庆贺层（全对 900ms / 晋级 1400ms / 首满左右错峰烟花 1800ms）。"""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(
            parent,
            object_name="MentorCelebrationParticles",
            duration_ms=SETTLEMENT_PERFECT_DURATION_MS,
            fade_in_ratio=0.10,
            fade_out_start=0.68,
            tick_ms=20,
        )
        self._tier: str = "perfect"
        self._specs = self._build_specs_for_tier("perfect")

    @property
    def tier(self) -> str:
        return self._tier

    @staticmethod
    def _build_specs_for_tier(tier: str) -> list[_ParticleSpec]:
        if tier == "first_max":
            rng = random.Random(2201)
            specs: list[_ParticleSpec] = []
            burst_kinds = ("star", "diamond", "ribbon", "dot")
            # 左侧先发金色烟花（18 粒，t=0.00s）与右侧错峰金色烟花（18 粒，t=0.28s）
            for side_idx, (ox, oy, delay) in enumerate(((0.18, 0.36, 0.0), (0.82, 0.34, 0.28))):
                for k in range(18):
                    base_ang = (2.0 * math.pi * k) / 18.0 + rng.uniform(-0.14, 0.14)
                    speed = rng.uniform(135.0, 265.0)
                    specs.append(
                        _ParticleSpec(
                            origin_rx=ox,
                            origin_ry=oy,
                            vx=math.cos(base_ang) * speed,
                            vy=math.sin(base_ang) * speed,
                            size=rng.uniform(4.2, 7.6),
                            rot=rng.uniform(0.0, 360.0),
                            v_rot=rng.uniform(-260.0, 260.0),
                            kind=burst_kinds[(k + side_idx) % len(burst_kinds)],
                            color_token=_GOLD_CELEBRATION_COLORS[(k + side_idx * 2) % len(_GOLD_CELEBRATION_COLORS)],
                            gravity=240.0,
                            trail=True,
                            delay_sec=delay,
                        )
                    )
            # 顶部两侧斜落金色彩带（12 粒，合计 48 粒）
            for idx in range(12):
                left_side = (idx % 2 == 0)
                ang = rng.uniform(-math.pi * 0.44, -math.pi * 0.18) if left_side else rng.uniform(-math.pi * 0.82, -math.pi * 0.56)
                speed = rng.uniform(155.0, 255.0)
                specs.append(
                    _ParticleSpec(
                        origin_rx=0.14 if left_side else 0.86,
                        origin_ry=0.46,
                        vx=math.cos(ang) * speed,
                        vy=math.sin(ang) * speed,
                        size=rng.uniform(4.8, 7.8),
                        rot=rng.uniform(0.0, 360.0),
                        v_rot=rng.uniform(-280.0, 280.0),
                        kind="ribbon" if idx % 3 != 0 else "star",
                        color_token=_GOLD_CELEBRATION_COLORS[idx % len(_GOLD_CELEBRATION_COLORS)],
                        gravity=290.0,
                        trail=False,
                        delay_sec=0.10,
                    )
                )
            return specs

        if tier == "level_up":
            rng = random.Random(2202)
            kinds = ("ribbon", "star", "diamond", "ribbon", "dot")
            specs = []
            for idx in range(36):
                left_side = (idx % 2 == 0)
                ang = rng.uniform(-math.pi * 0.46, -math.pi * 0.16) if left_side else rng.uniform(-math.pi * 0.84, -math.pi * 0.54)
                speed = rng.uniform(140.0, 260.0)
                specs.append(
                    _ParticleSpec(
                        origin_rx=0.18 if left_side else 0.82,
                        origin_ry=0.48,
                        vx=math.cos(ang) * speed,
                        vy=math.sin(ang) * speed,
                        size=rng.uniform(4.5, 8.0),
                        rot=rng.uniform(0.0, 360.0),
                        v_rot=rng.uniform(-240.0, 240.0),
                        kind=kinds[idx % len(kinds)],
                        color_token=_GOLD_CELEBRATION_COLORS[idx % len(_GOLD_CELEBRATION_COLORS)],
                        gravity=260.0,
                        trail=(idx % 4 == 0),
                    )
                )
            return specs

        rng = random.Random(220)
        kinds = ("diamond", "star", "dot", "ribbon")
        specs = []
        for idx in range(PARTICLE_COUNT):
            left_side = (idx % 2 == 0)
            angle = rng.uniform(-math.pi * 0.45, -math.pi * 0.16) if left_side else rng.uniform(-math.pi * 0.84, -math.pi * 0.55)
            speed = rng.uniform(135.0, 250.0)
            specs.append(
                _ParticleSpec(
                    origin_rx=0.18 if left_side else 0.82,
                    origin_ry=0.46,
                    vx=math.cos(angle) * speed,
                    vy=math.sin(angle) * speed,
                    size=rng.uniform(4.4, 8.2),
                    rot=rng.uniform(0.0, 360.0),
                    v_rot=rng.uniform(-220.0, 220.0),
                    kind=kinds[idx % len(kinds)],
                    color_token=_PARTICLE_COLORS[idx % len(_PARTICLE_COLORS)],
                    gravity=250.0,
                    trail=False,
                )
            )
        return specs

    def start_tier(self, tier: str = "perfect", on_finished: Callable[[], None] | None = None) -> bool:
        """按结算最高档位启动对应时长与图案的粒子庆祝；normal 档不启动粒子层。"""
        self.stop()
        if tier == "normal":
            if on_finished is not None:
                on_finished()
            return False
        duration_map = {
            "first_max": SETTLEMENT_MAX_LEVEL_DURATION_MS,
            "level_up": SETTLEMENT_LEVEL_UP_DURATION_MS,
            "perfect": SETTLEMENT_PERFECT_DURATION_MS,
        }
        self._tier = tier if tier in duration_map else "perfect"
        self._duration_ms = duration_map[self._tier]
        self._specs = self._build_specs_for_tier(self._tier)
        self._begin_playback(on_finished)
        return True

    def start(self, on_finished: Callable[[], None] | None = None) -> None:
        self.start_tier("perfect", on_finished=on_finished)


def _streak_shape_sequence(count: int) -> list[str]:
    """按 60% 短矩形 / 25% 圆点 / 15% 菱形比例构建确定形状序列。"""
    n_ribbon = round(count * 0.60)
    n_dot = round(count * 0.25)
    n_diamond = max(0, count - n_ribbon - n_dot)
    pool = (["ribbon"] * n_ribbon) + (["dot"] * n_dot) + (["diamond"] * n_diamond)
    rng = random.Random(220 + count)
    rng.shuffle(pool)
    return pool


class _QuizStreakParticlesOverlay(_BaseParticlesOverlay):
    """页 1 答题连对纯 QPainter 特效层（普通 24 粒彩花星芒 / 3 连烟花 / 5 倍数金色光波连击数字，<=48 粒，鼠标穿透）。"""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(
            parent,
            object_name="MentorStreakParticles",
            duration_ms=STREAK_LIGHT_DURATION_MS,
            fade_in_ratio=0.0,
            fade_out_start=0.70,
            tick_ms=16,
        )
        self._last_streak = 0
        self._last_kind = ""

    @property
    def last_streak(self) -> int:
        return self._last_streak

    @property
    def last_kind(self) -> str:
        return self._last_kind

    @property
    def specs(self) -> tuple[_ParticleSpec, ...]:
        return tuple(self._specs)

    @staticmethod
    def _build_streak_specs(kind: str, count: int, streak: int) -> list[_ParticleSpec]:
        total = min(STREAK_PARTICLE_MAX, max(0, int(count)))
        if total <= 0:
            return []
        rng = random.Random(2200 + streak * 31)
        shapes = _streak_shape_sequence(total)
        specs: list[_ParticleSpec] = []

        if kind == "confetti":
            # 2 连对普通档：18 粒双侧抛射彩花 + 6 粒顶部星芒（严格保持 24 粒）
            confetti_count = max(0, total - 6)
            for idx in range(confetti_count):
                left_side = (idx % 2 == 0)
                angle = (
                    rng.uniform(-math.pi * 0.45, -math.pi * 0.18)
                    if left_side
                    else rng.uniform(-math.pi * 0.82, -math.pi * 0.55)
                )
                speed = rng.uniform(140.0, 260.0)
                spin_dir = -1.0 if idx % 2 else 1.0
                specs.append(
                    _ParticleSpec(
                        origin_rx=0.18 if left_side else 0.82,
                        origin_ry=0.60,
                        vx=math.cos(angle) * speed,
                        vy=math.sin(angle) * speed,
                        size=rng.uniform(3.2, 6.8),
                        rot=rng.uniform(0.0, 360.0),
                        v_rot=spin_dir * rng.uniform(90.0, 320.0),
                        kind=shapes[idx],
                        color_token=_STREAK_PARTICLE_COLORS[idx % len(_STREAK_PARTICLE_COLORS)],
                        gravity=rng.uniform(420.0, 560.0),
                        trail=False,
                    )
                )
            star_slots = total - confetti_count
            for k in range(star_slots):
                ang = (2.0 * math.pi * k) / float(max(1, star_slots))
                speed = rng.uniform(45.0, 95.0)
                specs.append(
                    _ParticleSpec(
                        origin_rx=0.50,
                        origin_ry=0.12,
                        vx=math.cos(ang) * speed,
                        vy=math.sin(ang) * speed * 0.55,
                        size=rng.uniform(4.2, 6.4),
                        rot=rng.uniform(0.0, 180.0),
                        v_rot=140.0 if k % 2 == 0 else -140.0,
                        kind="star",
                        color_token=COLOR_AMBIENT_DAWN_GOLD if k % 2 == 0 else COLOR_PRIMARY,
                        gravity=120.0,
                        trail=False,
                    )
                )
            return specs

        # 强化档（fireworks / milestone）：双侧彩花 + 双侧放射烟花
        confetti_count = total // 2
        palette = _GOLD_CELEBRATION_COLORS if kind == "milestone" else _STREAK_PARTICLE_COLORS
        for idx in range(confetti_count):
            left_side = (idx % 2 == 0)
            angle = (
                rng.uniform(-math.pi * 0.45, -math.pi * 0.18)
                if left_side
                else rng.uniform(-math.pi * 0.82, -math.pi * 0.55)
            )
            speed = rng.uniform(140.0, 260.0)
            spin_dir = -1.0 if idx % 2 else 1.0
            specs.append(
                _ParticleSpec(
                    origin_rx=0.18 if left_side else 0.82,
                    origin_ry=0.60,
                    vx=math.cos(angle) * speed,
                    vy=math.sin(angle) * speed,
                    size=rng.uniform(3.2, 6.8),
                    rot=rng.uniform(0.0, 360.0),
                    v_rot=spin_dir * rng.uniform(90.0, 320.0),
                    kind=shapes[idx],
                    color_token=palette[idx % len(palette)],
                    gravity=rng.uniform(420.0, 560.0),
                    trail=False,
                )
            )

        burst_count = total - confetti_count
        if burst_count > 0:
            per_side = max(1, burst_count // 2)
            for idx in range(confetti_count, total):
                local_i = idx - confetti_count
                left_side = local_i < per_side
                side_slot = local_i if left_side else (local_i - per_side)
                side_total = per_side if left_side else max(1, burst_count - per_side)
                base_angle = (2.0 * math.pi * side_slot) / float(side_total)
                angle = base_angle + rng.uniform(-0.18, 0.18)
                speed = rng.uniform(120.0, 235.0)
                spin_dir = 1.0 if idx % 2 == 0 else -1.0
                specs.append(
                    _ParticleSpec(
                        origin_rx=0.16 if left_side else 0.84,
                        origin_ry=0.36,
                        vx=math.cos(angle) * speed,
                        vy=math.sin(angle) * speed,
                        size=rng.uniform(3.4, 6.6),
                        rot=rng.uniform(0.0, 360.0),
                        v_rot=spin_dir * rng.uniform(90.0, 320.0),
                        kind="star" if (kind == "milestone" and local_i % 4 == 0) else shapes[idx],
                        color_token=palette[idx % len(palette)],
                        gravity=rng.uniform(400.0, 500.0),
                        trail=True,
                    )
                )
        return specs

    def _paint_extra(self, painter: QPainter, w: float, h: float, t: float, _sec: float) -> None:
        anchor = QPointF(w * 0.5, min(64.0, h * 0.12))
        if self._last_kind == "confetti":
            # 2 连对：顶部中上安全带星芒脉冲（不遮挡照片与选项文字）
            pulse_u = _clamp01(t / 0.85)
            alpha_f = math.sin(math.pi * pulse_u)
            if alpha_f > 0.02:
                ray_len = 16.0 + 18.0 * _ease_out_cubic(pulse_u)
                ray_col = QColor(COLOR_AMBIENT_DAWN_GOLD)
                ray_col.setAlpha(int(round(190.0 * alpha_f)))
                painter.save()
                painter.translate(anchor)
                painter.setPen(QPen(ray_col, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                for k in range(8):
                    ang = k * math.pi / 4.0
                    inner_r = 6.0
                    painter.drawLine(
                        QPointF(math.cos(ang) * inner_r, math.sin(ang) * inner_r),
                        QPointF(math.cos(ang) * ray_len, math.sin(ang) * ray_len),
                    )
                painter.restore()
            return

        if self._last_kind == "milestone":
            # 5 连及倍数：顶部安全带双层金色光波 + 醒目连击数字徽标
            if t <= 0.88:
                wu = _clamp01(t / 0.88)
                wave_r = 18.0 + 72.0 * _ease_out_cubic(wu)
                wave_col = QColor(COLOR_AMBIENT_DAWN_GOLD)
                wave_col.setAlpha(int(round(210.0 * (1.0 - wu))))
                painter.save()
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(wave_col, 2.4))
                painter.drawEllipse(anchor, wave_r, wave_r * 0.42)
                if wu > 0.14:
                    wu2 = _clamp01((wu - 0.14) / 0.86)
                    wave_r2 = 16.0 + 62.0 * _ease_out_cubic(wu2)
                    wave_col2 = QColor(COLOR_WB_ACCENT_SOFT)
                    wave_col2.setAlpha(int(round(170.0 * (1.0 - wu2))))
                    painter.setPen(QPen(wave_col2, 1.6))
                    painter.drawEllipse(anchor, wave_r2, wave_r2 * 0.42)
                painter.restore()

            badge_alpha = 1.0 if t < 0.65 else max(0.0, (1.0 - t) / 0.35)
            pop_scale = _ease_out_back(min(1.0, t / 0.24)) if t < 0.24 else 1.0
            if badge_alpha > 0.02:
                combo_text = f"{self._last_streak} 连对"
                font = QFont(self.font())
                font.setPixelSize(16)
                font.setWeight(QFont.Weight.Bold)
                fm = QFontMetrics(font)
                bw = float(fm.horizontalAdvance(combo_text)) + 26.0
                bh = 30.0
                painter.save()
                painter.translate(anchor.x(), anchor.y() - 4.0 * _clamp01(t))
                painter.scale(pop_scale, pop_scale)
                pill_rect = QRectF(-bw * 0.5, -bh * 0.5, bw, bh)
                bg = QColor(COLOR_WB_ACCENT_BG)
                bg.setAlpha(int(round(240.0 * badge_alpha)))
                border = QColor(COLOR_WB_ACCENT)
                border.setAlpha(int(round(255.0 * badge_alpha)))
                painter.setBrush(bg)
                painter.setPen(QPen(border, 1.6))
                painter.drawRoundedRect(pill_rect, 15.0, 15.0)
                txt_col = QColor(COLOR_WB_ACCENT_DARK)
                txt_col.setAlpha(int(round(255.0 * badge_alpha)))
                painter.setFont(font)
                painter.setPen(txt_col)
                painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, combo_text)
                painter.restore()

    def trigger(self, streak: int, *, on_finished: Callable[[], None] | None = None) -> bool:
        """按当前连对次数触发对应档位粒子庆祝，未达阈值时安全返回 False。"""
        self.stop()
        spec = streak_celebration_spec(streak)
        if spec is None:
            self._last_streak = int(streak)
            self._last_kind = ""
            self._specs = []
            if on_finished is not None:
                on_finished()
            return False

        kind, count, duration_ms = spec
        self._last_streak = int(streak)
        self._last_kind = kind
        self._duration_ms = int(duration_ms)
        self._specs = self._build_streak_specs(kind, count, streak)
        self._begin_playback(on_finished)
        return True


class _QuizOverlayHost(QWidget):
    """答题页容器：窗口缩放时同步连对粒子叠加层几何。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._overlay: QWidget | None = None

    def bind_overlay(self, overlay: QWidget) -> None:
        self._overlay = overlay
        self._overlay.setGeometry(self.rect())

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._overlay is not None and isValid(self._overlay):
            self._overlay.setGeometry(self.rect())


class _BonusPillLabel(QLabel):
    """全对奖励标签：沿用 QLabel 与 HeroBadge 样式，额外支持纯 QPainter 点亮边框脉冲。"""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("HeroBadge")
        self._glow_progress: float = 1.0

    def set_glow_progress(self, progress: float) -> None:
        self._glow_progress = _clamp01(progress)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if not (0.0 < self._glow_progress < 0.999):
            return
        pulse = math.sin(math.pi * self._glow_progress)
        if pulse <= 0.02:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        glow_col = QColor(COLOR_AMBIENT_DAWN_GOLD)
        glow_col.setAlpha(int(round(215.0 * pulse)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(glow_col, 2.0))
        painter.drawRoundedRect(rect, 10.0, 10.0)
        painter.end()


class _SummaryBannerFrame(QWidget):
    """结算页顶部纯 QPainter 卡片框（支持分档微光/金带/双层金晕，零 graphicsEffect）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._accent = False
        self._error = False
        self._tier = "normal"
        self._fx_progress = 1.0

    def set_tone(self, *, accent: bool = False, error: bool = False, tier: str = "normal") -> None:
        self._accent = accent
        self._error = error
        self._tier = tier
        self.update()

    def set_fx_progress(self, progress: float) -> None:
        self._fx_progress = _clamp01(progress)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 10.0, 10.0)
        if self._error:
            bg = QColor(COLOR_SURFACE_ALT)
            border = QColor(COLOR_DANGER)
        elif self._accent or self._tier in ("level_up", "first_max"):
            bg = QColor(COLOR_WB_ACCENT_BG)
            border = QColor(COLOR_WB_ACCENT_BORDER)
        else:
            bg = QColor(COLOR_PRIMARY_LIGHT)
            border = QColor(COLOR_PRIMARY_BORDER)
        painter.fillPath(path, bg)

        # 按档位叠加纯 QPainter 扫光或流光金带
        if not self._error and self._fx_progress < 0.999:
            painter.save()
            painter.setClipPath(path)
            u = self._fx_progress
            band_x = rect.left() - rect.width() * 0.3 + rect.width() * 1.6 * u
            band_grad = QLinearGradient(band_x - 80.0, rect.top(), band_x + 80.0, rect.bottom())
            if self._tier in ("level_up", "first_max"):
                c_mid = QColor(COLOR_AMBIENT_DAWN_GOLD)
                c_mid.setAlpha(72 if self._tier == "first_max" else 56)
                c_edge = QColor(COLOR_AMBIENT_DAWN_GOLD)
                c_edge.setAlpha(0)
            else:
                c_mid = QColor(COLOR_SURFACE)
                c_mid.setAlpha(95)
                c_edge = QColor(COLOR_SURFACE)
                c_edge.setAlpha(0)
            band_grad.setColorAt(0.0, c_edge)
            band_grad.setColorAt(0.5, c_mid)
            band_grad.setColorAt(1.0, c_edge)
            painter.fillRect(rect, band_grad)
            painter.restore()

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(border, 1.0))
        painter.drawPath(path)
        painter.end()


class _SettlementBadgeBanner(QWidget):
    """晋级与满级纯 QPainter 专属庆典徽章条（已满级重打保留静态徽章，零 QGraphicsOpacityEffect）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._mode: str = "hidden"  # hidden | level_up | first_max | max_static
        self._level: int = 1
        self._title: str = ""
        self._progress: float = 1.0
        self._animate: bool = False
        self.setMinimumHeight(74)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.hide()

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def progress(self) -> float:
        return self._progress

    def configure(self, *, mode: str, level: int, title: str, animate: bool) -> None:
        self._mode = mode
        self._level = int(level)
        self._title = str(title)
        self._animate = bool(animate)
        self._progress = 0.0 if (animate and mode in ("level_up", "first_max")) else 1.0
        if mode == "hidden":
            self.hide()
        else:
            self.show()
            self.update()

    def set_progress(self, progress: float) -> None:
        self._progress = _clamp01(progress)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self._mode == "hidden":
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        card_path = QPainterPath()
        card_path.addRoundedRect(rect, 10.0, 10.0)
        painter.fillPath(card_path, QColor(COLOR_WB_ACCENT_BG))

        u = self._progress
        is_first_max = self._mode == "first_max"
        is_level_up = self._mode == "level_up"

        # 1. 首次满级双层金色光晕脉冲
        if is_first_max and self._animate and u < 0.98:
            pulse_a = math.sin(math.pi * _clamp01(u))
            glow_center = QPointF(rect.left() + 44.0, rect.center().y())
            outer_r = 38.0 + 48.0 * _ease_out_cubic(u)
            outer_grad = QRadialGradient(glow_center, outer_r)
            c_out_in = QColor(COLOR_WB_ACCENT_SOFT)
            c_out_in.setAlpha(int(round(125.0 * pulse_a)))
            c_out_end = QColor(COLOR_WB_ACCENT_SOFT)
            c_out_end.setAlpha(0)
            outer_grad.setColorAt(0.0, c_out_in)
            outer_grad.setColorAt(1.0, c_out_end)
            painter.save()
            painter.setClipPath(card_path)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(outer_grad)
            painter.drawEllipse(glow_center, outer_r, outer_r)

            inner_r = 22.0 + 26.0 * _ease_out_cubic(min(1.0, u * 1.3))
            inner_grad = QRadialGradient(glow_center, inner_r)
            c_in_core = QColor(COLOR_AMBIENT_DAWN_GOLD)
            c_in_core.setAlpha(int(round(175.0 * pulse_a)))
            c_in_end = QColor(COLOR_AMBIENT_DAWN_GOLD)
            c_in_end.setAlpha(0)
            inner_grad.setColorAt(0.0, c_in_core)
            inner_grad.setColorAt(1.0, c_in_end)
            painter.setBrush(inner_grad)
            painter.drawEllipse(glow_center, inner_r, inner_r)
            painter.restore()

        # 2. 晋级 / 首满 流光金带横向掠过
        if (is_level_up or is_first_max) and self._animate and u < 0.999:
            painter.save()
            painter.setClipPath(card_path)
            band_x = rect.left() - 90.0 + (rect.width() + 180.0) * _ease_out_cubic(u)
            band_grad = QLinearGradient(band_x - 70.0, rect.top(), band_x + 70.0, rect.bottom())
            c_mid = QColor(COLOR_AMBIENT_DAWN_GOLD)
            c_mid.setAlpha(90 if is_first_max else 72)
            c_edge = QColor(COLOR_AMBIENT_DAWN_GOLD)
            c_edge.setAlpha(0)
            band_grad.setColorAt(0.0, c_edge)
            band_grad.setColorAt(0.5, c_mid)
            band_grad.setColorAt(1.0, c_edge)
            painter.fillRect(rect, band_grad)
            painter.restore()

        # 外框描边
        border_col = QColor(COLOR_WB_ACCENT if is_first_max else COLOR_WB_ACCENT_SOFT)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(border_col, 1.4 if is_first_max else 1.1))
        painter.drawPath(card_path)

        # 3. 左侧勋章徽章（晋级与首满带 OutBack 回弹与绽放星芒，已满级保留静态徽章）
        badge_center = QPointF(rect.left() + 42.0, rect.center().y())
        if (is_level_up or is_first_max) and self._animate:
            pop_u = _clamp01(u / 0.36)
            badge_scale = 0.66 + 0.34 * _ease_out_back(pop_u)
        else:
            badge_scale = 1.0

        if is_first_max and self._animate and u < 0.95:
            bloom_a = math.sin(math.pi * _clamp01(u))
            ray_col = QColor(COLOR_WB_ACCENT)
            ray_col.setAlpha(int(round(190.0 * bloom_a)))
            painter.save()
            painter.translate(badge_center)
            painter.rotate(u * 48.0)
            painter.setPen(QPen(ray_col, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for idx in range(8):
                ang = idx * math.pi / 4.0
                painter.drawLine(
                    QPointF(math.cos(ang) * 20.0, math.sin(ang) * 20.0),
                    QPointF(math.cos(ang) * 29.0, math.sin(ang) * 29.0),
                )
            painter.restore()

        painter.save()
        painter.translate(badge_center)
        painter.scale(badge_scale, badge_scale)
        medallion_grad = QLinearGradient(-18.0, -18.0, 18.0, 18.0)
        medallion_grad.setColorAt(0.0, QColor(COLOR_WB_ACCENT_SOFT))
        medallion_grad.setColorAt(1.0, QColor(COLOR_WB_ACCENT))
        painter.setBrush(medallion_grad)
        painter.setPen(QPen(QColor(COLOR_WB_ACCENT_DARK), 1.4))
        painter.drawEllipse(QPointF(0.0, 0.0), 19.0, 19.0)

        # 内层星徽
        star_pts = []
        for k in range(10):
            ang = k * math.pi / 5.0 - math.pi / 2.0
            rad = 10.5 if k % 2 == 0 else 4.8
            star_pts.append(QPointF(math.cos(ang) * rad, math.sin(ang) * rad))
        painter.setBrush(QColor(COLOR_SURFACE))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPolygon(QPolygonF(star_pts))
        painter.restore()

        # 4. 右侧称号与庆典文案
        text_left = rect.left() + 76.0
        text_w = max(80.0, rect.right() - text_left - 16.0)
        if is_first_max:
            headline = f"登顶最高称号 · Lv.{self._level} {self._title}"
            subline = "已解锁导师自核最高荣誉徽章，桃李满园"
        elif is_level_up:
            headline = f"晋升新称号 · Lv.{self._level} {self._title}"
            subline = "累计积分跨越等级门槛，解锁全新成长阶段"
        else:
            headline = f"最高称号 · Lv.{self._level} {self._title}"
            subline = "当前已稳居导师自核最高等级"

        head_font = QFont(self.font())
        head_font.setPixelSize(15)
        head_font.setWeight(QFont.Weight.Bold)
        painter.setFont(head_font)
        painter.setPen(QColor(COLOR_WB_ACCENT_DARK))
        painter.drawText(
            QRectF(text_left, rect.top() + 14.0, text_w, 24.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            headline,
        )

        sub_font = QFont(self.font())
        sub_font.setPixelSize(12)
        painter.setFont(sub_font)
        painter.setPen(QColor(COLOR_INK_MUTED))
        painter.drawText(
            QRectF(text_left, rect.top() + 40.0, text_w, 20.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            subline,
        )
        painter.end()


class _SettlementView(QWidget):
    """本轮练习结算页：展示积分动画、跨级进度、四档互斥庆典动效与失败原地重试。"""

    retry_requested = Signal()
    details_requested = Signal()
    finish_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._awarded_target: int = 0
        self._awarded_anim: QVariantAnimation | None = None
        self._on_award_clock_release: Callable[[], None] | None = None
        self._fx_anim: QVariantAnimation | None = None
        self._on_fx_clock_release: Callable[[], None] | None = None
        self._active_tier: str = "normal"
        self._active_duration_ms: int = SETTLEMENT_NORMAL_DURATION_MS

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 4, 0, 0)
        root.setSpacing(12)

        self._banner = _SummaryBannerFrame(self)
        banner_box = QVBoxLayout(self._banner)
        banner_box.setContentsMargins(18, 14, 18, 14)
        banner_box.setSpacing(6)

        top_row = QHBoxLayout()
        self.title_label = label("本轮练习已完成", "H2")
        top_row.addWidget(self.title_label, 1)
        self.bonus_pill = _BonusPillLabel("全对奖励 +20", self)
        self.bonus_pill.hide()
        top_row.addWidget(self.bonus_pill)
        banner_box.addLayout(top_row)

        self.stats_label = label("", "Muted")
        self.stats_label.setWordWrap(True)
        banner_box.addWidget(self.stats_label)

        self.awarded_label = label("+0 分", "H1")
        banner_box.addWidget(self.awarded_label)

        self.cap_reason_label = label("", "Muted")
        self.cap_reason_label.setWordWrap(True)
        self.cap_reason_label.hide()
        banner_box.addWidget(self.cap_reason_label)

        self.level_change_label = label("", "Muted")
        self.level_change_label.setWordWrap(True)
        self.level_change_label.hide()
        banner_box.addWidget(self.level_change_label)
        root.addWidget(self._banner)

        self.badge_banner = _SettlementBadgeBanner(self)
        root.addWidget(self.badge_banner)

        self.progress_bar = _LevelProgressBarWidget(self)
        root.addWidget(self.progress_bar)

        self.error_box = _SummaryBannerFrame(self)
        self.error_box.set_tone(error=True)
        err_layout = QVBoxLayout(self.error_box)
        err_layout.setContentsMargins(16, 12, 16, 12)
        err_layout.setSpacing(4)
        err_title = label("积分结算暂未完成", "H3")
        err_layout.addWidget(err_title)
        self.error_label = label("", "Muted")
        self.error_label.setWordWrap(True)
        err_layout.addWidget(self.error_label)
        self.session_hint_label = label("", "Muted")
        self.session_hint_label.setWordWrap(True)
        err_layout.addWidget(self.session_hint_label)
        self.error_box.hide()
        root.addWidget(self.error_box)

        root.addStretch(1)

        footer = QHBoxLayout()
        footer.setSpacing(10)
        self.details_button = button("查看逐题结果", self.details_requested.emit)
        footer.addWidget(self.details_button)
        footer.addStretch(1)
        self.retry_button = button("重试结算", self.retry_requested.emit, "Primary")
        self.retry_button.hide()
        footer.addWidget(self.retry_button)
        self.finish_button = button("完成练习", self.finish_requested.emit, "Primary")
        footer.addWidget(self.finish_button)
        root.addLayout(footer)

        self.particles_overlay = _CelebrationParticlesOverlay(self)

    @property
    def active_tier(self) -> str:
        return self._active_tier

    @property
    def active_duration_ms(self) -> int:
        return self._active_duration_ms

    @property
    def is_celebrating(self) -> bool:
        return bool(
            (self._fx_anim is not None and self._fx_anim.state() == QVariantAnimation.State.Running)
            or self.particles_overlay.is_animating
            or self.progress_bar.is_animating
            or (self._awarded_anim is not None and self._awarded_anim.state() == QVariantAnimation.State.Running)
        )

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.particles_overlay.setGeometry(self.rect())

    def show_pending_retry(
        self,
        *,
        round_: dict,
        session_id: str,
        error_message: str,
    ) -> None:
        self.stop_animations()
        self._active_tier = "normal"
        self._active_duration_ms = SETTLEMENT_NORMAL_DURATION_MS
        answers = round_.get("answers") or []
        total = int(round_.get("total", len(answers)))
        right = sum(1 for ans in answers if ans.get("correct"))
        wrong = max(0, total - right)

        self._banner.set_tone(accent=False, error=False, tier="normal")
        self._banner.set_fx_progress(1.0)
        self.badge_banner.configure(mode="hidden", level=1, title="", animate=False)
        self.title_label.setText(f"{MODE_LABELS.get(round_.get('kind', ''), '认人练习')} · 待重试结算")
        self.bonus_pill.hide()
        self.stats_label.setText(f"本轮已完整作答 {len(answers)} / {total} 题 · 答对 {right} 题 · 答错 {wrong} 题")
        self.awarded_label.setText("待入账")
        self.cap_reason_label.hide()
        self.level_change_label.hide()

        self.progress_bar.hide()
        self.error_box.show()
        self.error_label.setText(f"最后一题已加密保存，但写入积分账本失败：{error_message}")
        self.session_hint_label.setText(f"保留同一轮次编号重试（{session_id[:12]}…），重新解锁后也可自动续结。")

        self.retry_button.show()
        self.retry_button.setEnabled(True)
        self.finish_button.setObjectName("Ghost")
        self.finish_button.setText("稍后再试")
        self.finish_button.style().unpolish(self.finish_button)
        self.finish_button.style().polish(self.finish_button)

    def show_settlement(
        self,
        *,
        round_: dict,
        result: SettlementResult,
        acquire_clock: Callable[[], None],
        release_clock: Callable[[], None],
    ) -> None:
        self.stop_animations()
        tier, _p_count, total_ms = settlement_celebration_spec(result)
        self._active_tier = tier
        self._active_duration_ms = total_ms
        animate = is_breathing_enabled()

        self._banner.set_tone(
            accent=bool(result.perfect_bonus or result.after_level > result.before_level or result.after_level >= MAX_LEVEL),
            tier=tier,
        )
        self.error_box.hide()
        self.retry_button.hide()
        self.progress_bar.show()

        self.finish_button.setObjectName("Primary")
        self.finish_button.setText("完成练习")
        self.finish_button.style().unpolish(self.finish_button)
        self.finish_button.style().polish(self.finish_button)

        mode_name = MODE_LABELS.get(round_.get("kind", ""), "认人练习")
        self.title_label.setText(f"{mode_name} · 结算结果")
        self.stats_label.setText(
            f"{round_.get('scope', '')} · 共 {result.total} 题 · 答对 {result.correct} 题 · 答错 {result.wrong} 题"
        )
        self.bonus_pill.setVisible(bool(result.perfect_bonus))

        if result.cap_reason:
            self.cap_reason_label.setText(result.cap_reason)
            self.cap_reason_label.show()
        else:
            self.cap_reason_label.hide()

        if result.after_level > result.before_level:
            self.level_change_label.setText(
                f"等级晋升：Lv.{result.before_level} {result.before_title} -> Lv.{result.after_level} {result.after_title}"
            )
            self.level_change_label.show()
        else:
            self.level_change_label.setText(f"当前称号：Lv.{result.after_level} {result.after_title}")
            self.level_change_label.show()

        # 配置晋级/首满/已满级静态徽章展示区
        if tier == "first_max":
            self.badge_banner.configure(
                mode="first_max",
                level=result.after_level,
                title=result.after_title,
                animate=animate,
            )
        elif tier == "level_up":
            self.badge_banner.configure(
                mode="level_up",
                level=result.after_level,
                title=result.after_title,
                animate=animate,
            )
        elif result.after_level >= MAX_LEVEL:
            # 已满级重打不重播首满庆典，保留静态满级徽章
            self.badge_banner.configure(
                mode="max_static",
                level=result.after_level,
                title=result.after_title,
                animate=False,
            )
        else:
            self.badge_banner.configure(mode="hidden", level=result.after_level, title=result.after_title, animate=False)

        # 启动分档同步动效，每路均成对挂起/恢复共享呼吸时钟
        self._start_awarded_counter(result.awarded_points, animate, acquire_clock, release_clock)

        acquired_progress = False
        try:
            acquire_clock()
            acquired_progress = True
            self.progress_bar.start_settlement(
                result,
                animate=animate,
                on_clock_release=release_clock,
            )
        except Exception:
            if acquired_progress:
                release_clock()
            raise

        self._start_celebration_fx(tier, total_ms, animate, acquire_clock, release_clock)

        if animate and tier in ("perfect", "level_up", "first_max"):
            acquired_particles = False
            try:
                acquire_clock()
                acquired_particles = True
                if not self.particles_overlay.start_tier(tier, on_finished=release_clock):
                    acquired_particles = False
            except Exception:
                if acquired_particles:
                    release_clock()
                raise

    def step_celebration_for_test(self, elapsed_ms: float) -> None:
        """同步推进结算横幅扫光/金晕、奖励标签点亮与徽章帧进度（供离屏像素验证）。"""
        dur = max(1.0, float(self._active_duration_ms))
        u = _clamp01(float(elapsed_ms) / dur)
        self._banner.set_fx_progress(u)
        self.badge_banner.set_progress(u)
        self.bonus_pill.set_glow_progress(u)

    def _start_celebration_fx(
        self,
        tier: str,
        duration_ms: int,
        animate: bool,
        acquire_clock: Callable[[], None],
        release_clock: Callable[[], None],
    ) -> None:
        if not animate:
            self._banner.set_fx_progress(1.0)
            self.badge_banner.set_progress(1.0)
            self.bonus_pill.set_glow_progress(1.0)
            return
        self._on_fx_clock_release = release_clock
        acquired = False
        try:
            acquire_clock()
            acquired = True
            self._banner.set_fx_progress(0.0)
            self.badge_banner.set_progress(0.0)
            self.bonus_pill.set_glow_progress(0.0)
            anim = QVariantAnimation(self)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setDuration(max(1, int(duration_ms)))
            anim.setEasingCurve(QEasingCurve.Type.Linear)
            anim.valueChanged.connect(self._on_fx_value)
            anim.finished.connect(self._on_fx_finished)
            self._fx_anim = anim
            anim.start()
        except Exception:
            if acquired:
                self._release_fx_clock()
            self._banner.set_fx_progress(1.0)
            self.badge_banner.set_progress(1.0)
            self.bonus_pill.set_glow_progress(1.0)
            raise

    def _release_fx_clock(self) -> None:
        cb = self._on_fx_clock_release
        self._on_fx_clock_release = None
        if cb is not None:
            cb()

    def _on_fx_value(self, value: object) -> None:
        try:
            u = float(value)
        except (TypeError, ValueError):
            u = 1.0
        self._banner.set_fx_progress(u)
        self.badge_banner.set_progress(u)
        self.bonus_pill.set_glow_progress(u)

    def _on_fx_finished(self) -> None:
        anim = self._fx_anim
        self._fx_anim = None
        if anim is not None:
            anim.deleteLater()
        self._banner.set_fx_progress(1.0)
        self.badge_banner.set_progress(1.0)
        self.bonus_pill.set_glow_progress(1.0)
        self._release_fx_clock()

    def _start_awarded_counter(
        self,
        awarded_points: int,
        animate: bool,
        acquire_clock: Callable[[], None],
        release_clock: Callable[[], None],
    ) -> None:
        self._awarded_target = max(0, int(awarded_points))
        if not animate or self._awarded_target == 0:
            self.awarded_label.setText(f"+{self._awarded_target} 分")
            return
        self._on_award_clock_release = release_clock
        acquired = False
        try:
            acquire_clock()
            acquired = True
            self.awarded_label.setText("+0 分")
            anim = QVariantAnimation(self)
            anim.setStartValue(0.0)
            anim.setEndValue(float(self._awarded_target))
            anim.setDuration(480)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim.valueChanged.connect(self._on_award_value)
            anim.finished.connect(self._on_award_finished)
            self._awarded_anim = anim
            anim.start()
        except Exception:
            if acquired:
                self._release_award_clock()
            self.awarded_label.setText(f"+{self._awarded_target} 分")
            raise

    def _release_award_clock(self) -> None:
        cb = self._on_award_clock_release
        self._on_award_clock_release = None
        if cb is not None:
            cb()

    def _on_award_value(self, value: object) -> None:
        try:
            current = max(0, min(self._awarded_target, int(round(float(value)))))
        except (TypeError, ValueError):
            current = self._awarded_target
        self.awarded_label.setText(f"+{current} 分")

    def _on_award_finished(self) -> None:
        anim = self._awarded_anim
        self._awarded_anim = None
        if anim is not None:
            anim.deleteLater()
        self.awarded_label.setText(f"+{self._awarded_target} 分")
        self._release_award_clock()

    def stop_animations(self) -> None:
        if self._awarded_anim is not None:
            if self._awarded_anim.state() == QVariantAnimation.State.Running:
                self._awarded_anim.stop()
            self._awarded_anim.deleteLater()
            self._awarded_anim = None
        self._release_award_clock()
        if self._fx_anim is not None:
            if self._fx_anim.state() == QVariantAnimation.State.Running:
                self._fx_anim.stop()
            self._fx_anim.deleteLater()
            self._fx_anim = None
        self._release_fx_clock()
        self.progress_bar.stop()
        self.particles_overlay.stop()


class PracticeDialog(TaskDialog):
    def __init__(
        self,
        parent,
        vault,
        round_: dict,
        targets: list[tuple[str, str]],
        students: dict[str, tuple[dict, bytes]],
        skip_countdown: bool = False,
        *,
        on_view_details: Callable[[dict, "PracticeDialog"], None] | None = None,
    ):
        super().__init__(parent, MODE_LABELS[round_["kind"]])
        self.vault = vault
        self.round = round_
        self.targets = list(targets)
        self.students = dict(students)
        self.skip_countdown = bool(skip_countdown)
        self._on_view_details = on_view_details
        self.number = 0
        self.choices: list[str] = []

        self.settlement_result: SettlementResult | None = None
        self.pending_settlement_session_id: str = ""
        self._settlement_error: str = ""
        self._locked_aborted: bool = False
        self._force_closing: bool = False
        self._cleaned_up: bool = False
        self._clock_suspend_depth: int = 0
        self._lock_listener_bound: bool = False
        self._countdown_started: bool = False

        screen_obj = parent.screen() if parent is not None and hasattr(parent, "screen") else None
        if screen_obj is None:
            screen_obj = QApplication.primaryScreen()
        screen = screen_obj.availableGeometry() if screen_obj is not None else QRect(0, 0, 1280, 800)
        self._card_height = max(112, min(212, (screen.height() - 260) // 2))
        self._photo_height = max(160, min(310, screen.height() - 320))
        self.resize(min(800, max(560, screen.width() - 40)), min(720, max(520, screen.height() - 45)))

        self.stack = QStackedWidget(self)
        self.body.addWidget(self.stack, 1)

        # 页 0：纯 QPainter 三段式测前引导
        self.countdown_widget = _CountdownStageWidget(
            MODE_LABELS[round_["kind"]],
            str(round_.get("scope", "")),
            len(self.targets),
            self,
        )
        self.countdown_widget.finished.connect(self._on_countdown_finished)
        self.countdown_widget.cancel_requested.connect(self.reject)
        self.stack.addWidget(self.countdown_widget)

        # 页 1：逐题作答
        quiz_page = _QuizOverlayHost(self)
        self.quiz_page = quiz_page
        quiz_box = QVBoxLayout(quiz_page)
        quiz_box.setContentsMargins(0, 0, 0, 0)
        quiz_box.setSpacing(12)

        top = QHBoxLayout()
        self.question = label("", "H2")
        self.question.setWordWrap(True)
        self.counter = label("", "MentorQuizCounter")
        top.addWidget(self.question, 1)
        top.addWidget(self.counter, alignment=Qt.AlignmentFlag.AlignTop)
        quiz_box.addLayout(top)

        self.progress = QProgressBar()
        self.progress.setObjectName("MentorQuizProgress")
        self.progress.setAccessibleName("本轮已答题数")
        self.progress.setRange(0, max(1, len(self.targets)))
        self.progress.setTextVisible(False)
        quiz_box.addWidget(self.progress)

        self.photo = label("", "MentorQuizPhoto")
        self.photo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.photo.setFixedHeight(self._photo_height)
        quiz_box.addWidget(self.photo, alignment=Qt.AlignmentFlag.AlignHCenter)

        grid = QGridLayout()
        grid.setSpacing(10)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.options: list[_QuizOptionButton] = []
        for index in range(min(4, len(self.students))):
            option = _QuizOptionButton("", quiz_page)
            option.clicked.connect(lambda _=False, i=index: self._select(i))
            grid.addWidget(option, index // 2, index % 2)
            self.options.append(option)
            key = QShortcut(QKeySequence(str(index + 1)), self)
            key.activated.connect(lambda i=index: self._select(i))
        quiz_box.addLayout(grid)
        quiz_box.addStretch()
        self.status.setMinimumHeight(34)
        quiz_box.addWidget(self.status)

        footer = QHBoxLayout()
        self.score = label("", "Muted")
        footer.addWidget(self.score, 1)
        footer.addWidget(button("关闭练习", self.reject))
        self.next = button("下一题", self._advance, "Primary")
        footer.addWidget(self.next)
        quiz_box.addLayout(footer)

        self.streak_particles = _QuizStreakParticlesOverlay(quiz_page)
        quiz_page.bind_overlay(self.streak_particles)
        self.stack.addWidget(quiz_page)

        # 页 2：结算页
        self.settlement_view = _SettlementView(self)
        self.settlement_view.retry_requested.connect(self._retry_settlement)
        self.settlement_view.details_requested.connect(self._emit_view_details)
        self.settlement_view.finish_requested.connect(self._finish_settlement_dialog)
        self.stack.addWidget(self.settlement_view)

        if self._on_view_details is None:
            self.settlement_view.details_button.hide()

        # 绑定敏感库锁库监听与定时守卫
        if self.vault is not None and hasattr(self.vault, "register_lock_listener"):
            self.vault.register_lock_listener(self._on_vault_locked)
            self._lock_listener_bound = True
        self._vault_guard_timer = QTimer(self)
        self._vault_guard_timer.setInterval(400)
        self._vault_guard_timer.timeout.connect(self._check_vault_still_unlocked)
        self._vault_guard_timer.start()

        if self.targets:
            self._advance()

        if self.skip_countdown:
            self._countdown_started = True
            self.stack.setCurrentIndex(1)
        else:
            self.stack.setCurrentIndex(0)

    @property
    def is_locked_aborted(self) -> bool:
        return self._locked_aborted

    @property
    def is_countdown_active(self) -> bool:
        return self.stack.currentIndex() == 0 and self.countdown_widget.current_stage > 0

    @property
    def streak_count(self) -> int:
        """从本轮作答记录末尾计算当前连续答对题数。"""
        return compute_trailing_correct_streak(self.round.get("answers", ()))

    def _acquire_clock_suspend(self) -> None:
        suspend_breathing_clock()
        self._clock_suspend_depth += 1

    def _release_clock_suspend(self) -> None:
        if self._clock_suspend_depth > 0:
            self._clock_suspend_depth -= 1
            resume_breathing_clock()

    def _release_all_clock_suspends(self) -> None:
        while self._clock_suspend_depth > 0:
            self._clock_suspend_depth -= 1
            resume_breathing_clock()

    def start_countdown(self) -> None:
        """若尚未开启开局倒计时且未跳过，启动 3-2-1 倒计时并暂避呼吸时钟。"""
        if self.skip_countdown or self._countdown_started or self._locked_aborted:
            return
        self._countdown_started = True
        acquired = False
        try:
            self._acquire_clock_suspend()
            acquired = True
            self.countdown_widget.start(on_clock_release=self._release_clock_suspend)
        except Exception:
            if acquired:
                self._release_clock_suspend()
            raise

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self.skip_countdown and not self._countdown_started and not self._locked_aborted:
            self.start_countdown()

    def _on_countdown_finished(self) -> None:
        try:
            if not self._locked_aborted and self.stack.currentIndex() == 0:
                self.stack.setCurrentIndex(1)
        finally:
            self._release_all_clock_suspends()

    def _check_vault_still_unlocked(self) -> None:
        if self.vault is None or not self.vault.unlocked:
            self._on_vault_locked()

    def _on_vault_locked(self) -> None:
        if self._locked_aborted:
            return
        self._locked_aborted = True
        self._force_closing = True
        self._busy = False
        try:
            self.cleanup()
        finally:
            self._release_all_clock_suspends()
            if isValid(self):
                QDialog.reject(self)

    def _clear_sensitive_memory(self) -> None:
        self.students.clear()
        self.targets.clear()
        self.choices.clear()
        self.pending_settlement_session_id = ""
        self._settlement_error = ""
        if isValid(self.photo):
            self.photo.clear()
            self.photo.setPixmap(QPixmap())
        if isValid(self.question):
            self.question.clear()
        if isValid(self.status):
            self.status.clear()
        for option in self.options:
            if isValid(option):
                option.stop_animations()
                option.setIcon(QIcon())
                option.setText("")
                option.setEnabled(False)

    def _stop_all_animations_and_timers(self) -> None:
        if hasattr(self, "_vault_guard_timer") and isValid(self._vault_guard_timer):
            if self._vault_guard_timer.isActive():
                self._vault_guard_timer.stop()
        if hasattr(self, "countdown_widget") and isValid(self.countdown_widget):
            self.countdown_widget.stop()
        if hasattr(self, "streak_particles") and isValid(self.streak_particles):
            self.streak_particles.stop()
        if hasattr(self, "settlement_view") and isValid(self.settlement_view):
            self.settlement_view.stop_animations()
        for option in getattr(self, "options", ()):
            if isValid(option):
                option.stop_animations()

    def cleanup(self) -> None:
        """统一释放监听器、停止动效计时器、配对恢复呼吸时钟并清理内存敏感字节。"""
        if self._cleaned_up:
            self._release_all_clock_suspends()
            return
        self._cleaned_up = True
        try:
            if (
                self._lock_listener_bound
                and self.vault is not None
                and hasattr(self.vault, "unregister_lock_listener")
            ):
                self.vault.unregister_lock_listener(self._on_vault_locked)
                self._lock_listener_bound = False
            self._stop_all_animations_and_timers()
            self._clear_sensitive_memory()
        finally:
            self._release_all_clock_suspends()

    def done(self, result: int) -> None:  # noqa: N802
        try:
            self.cleanup()
        finally:
            super().done(result)

    def reject(self) -> None:
        if self._force_closing:
            try:
                self.cleanup()
            finally:
                QDialog.reject(self)
            return
        if self._busy:
            return
        try:
            self.cleanup()
        finally:
            super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._force_closing:
            try:
                self.cleanup()
            finally:
                event.accept()
            return
        if self._busy:
            event.ignore()
            return
        try:
            self.cleanup()
        finally:
            super().closeEvent(event)

    def _pixmap(self, photo: bytes, width: int, height: int) -> QPixmap:
        ratio = self.devicePixelRatioF()
        image = QImage.fromData(photo)
        pixmap = QPixmap.fromImage(image.scaled(
            round(width * ratio), round(height * ratio),
            Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation,
        ))
        pixmap.setDevicePixelRatio(ratio)
        return pixmap

    @staticmethod
    def _state(option: QPushButton, value: str) -> None:
        option.setProperty("answerState", value)
        option.style().unpolish(option)
        option.style().polish(option)
        option.update()

    def _refresh_score(self) -> None:
        answers = self.round["answers"]
        self.progress.setValue(len(answers))
        right = sum(answer["correct"] for answer in answers)
        self.score.setText(f"已答 {len(answers)} 题 · 答对 {right} 题")

    def _advance(self) -> None:
        if self._locked_aborted:
            return
        if hasattr(self, "streak_particles") and isValid(self.streak_particles):
            self.streak_particles.stop()
        if self.number == len(self.targets):
            self._enter_settlement_page()
            return
        self.number += 1
        self.target, self.mode = self.targets[self.number - 1]
        row, photo = self.students[self.target]
        show_choices_as_photos = self.mode == MODE_PHOTOS
        distractors = [sid for sid in self.students if sid != self.target]
        self.choices = [self.target, *random.sample(distractors, len(self.options) - 1)]
        random.shuffle(self.choices)
        self.question.setText(
            f"请选择 {student_caption(row)} 的照片" if show_choices_as_photos else "照片中的学生是谁？"
        )
        self.counter.setText(f"第 {self.number} / {len(self.targets)} 题")
        self.photo.setVisible(not show_choices_as_photos)
        if show_choices_as_photos:
            self.photo.clear()
        else:
            self.photo.setPixmap(self._pixmap(photo, 420, self._photo_height - 12))

        for index, (option, sid) in enumerate(zip(self.options, self.choices)):
            option.stop_animations()
            candidate, candidate_photo = self.students[sid]
            option.setChecked(False)
            option.setEnabled(True)
            self._state(option, "")
            option.setFixedHeight(self._card_height if show_choices_as_photos else 55)
            if show_choices_as_photos:
                pixmap = self._pixmap(candidate_photo, 286, self._card_height - 12)
                icon = QIcon(pixmap)
                icon.addPixmap(pixmap, QIcon.Mode.Disabled)
                option.setIcon(icon)
                option.setIconSize(QSize(self.width() // 2 - 50, self._card_height - 10))
                option.setText("")
                option.setAccessibleName(f"照片选项 {index + 1}")
            else:
                option.setIcon(QIcon())
                option.setText(student_caption(candidate))
                option.setAccessibleName(option.text())
        self._refresh_score()
        self.status.clear()
        self.next.setText("查看本轮结果" if self.number == len(self.targets) else "下一题")
        self.next.setEnabled(False)

    def _enter_settlement_page(self) -> None:
        if self._locked_aborted or self.vault is None or not self.vault.unlocked:
            self._on_vault_locked()
            return
        if hasattr(self, "streak_particles") and isValid(self.streak_particles):
            self.streak_particles.stop()
        # 进入结算页后即刻清除答题照片字节与题面图标，降低明文图片内存停留时间
        self.students.clear()
        self.choices.clear()
        self.photo.clear()
        self.photo.setPixmap(QPixmap())
        for option in self.options:
            option.stop_animations()
            option.setIcon(QIcon())

        self.stack.setCurrentIndex(2)
        if self.settlement_result is not None:
            self.settlement_view.show_settlement(
                round_=self.round,
                result=self.settlement_result,
                acquire_clock=self._acquire_clock_suspend,
                release_clock=self._release_clock_suspend,
            )
            return
        session_id = self.pending_settlement_session_id or str(self.round.get("id", ""))
        self.settlement_view.show_pending_retry(
            round_=self.round,
            session_id=session_id,
            error_message=self._settlement_error or "积分结算暂未完成",
        )

    def _emit_view_details(self) -> None:
        if self._locked_aborted or self.vault is None or not self.vault.unlocked:
            self._on_vault_locked()
            return
        if self._on_view_details is not None:
            self._on_view_details(self.round, self)

    def _finish_settlement_dialog(self) -> None:
        if self.settlement_result is not None:
            self.accept()
        else:
            self.reject()

    def _retry_settlement(self) -> None:
        if self._busy or self._locked_aborted or self.vault is None or not self.vault.unlocked:
            return
        session_id = self.pending_settlement_session_id or str(self.round.get("id", ""))
        if not session_id:
            return

        def work():
            return self.vault.settle_practice_round(session_id)

        def done(result: SettlementResult):
            if not isValid(self) or self._locked_aborted or self.vault is None or not self.vault.unlocked:
                self._on_vault_locked()
                return
            self.settlement_result = result
            self.pending_settlement_session_id = ""
            self._settlement_error = ""
            self.settlement_view.show_settlement(
                round_=self.round,
                result=result,
                acquire_clock=self._acquire_clock_suspend,
                release_clock=self._release_clock_suspend,
            )

        def failed(error: BaseException):
            if not isValid(self) or self._locked_aborted or self.vault is None or not self.vault.unlocked:
                self._on_vault_locked()
                return
            self._settlement_error = str(error)
            self.pending_settlement_session_id = session_id
            self.settlement_view.show_pending_retry(
                round_=self.round,
                session_id=session_id,
                error_message=self._settlement_error,
            )

        self.execute(
            work,
            done,
            "正在重试结算积分…",
            controls=(self.settlement_view.retry_button, self.settlement_view.finish_button),
            on_error=failed,
        )

    def _trigger_option_feedback_anim(self, selected_btn: _QuizOptionButton | None, is_correct: bool) -> None:
        if selected_btn is None:
            return
        if not is_correct:
            acquired = False
            try:
                self._acquire_clock_suspend()
                acquired = True
                selected_btn.trigger_shake(on_done=self._release_clock_suspend)
            except Exception:
                if acquired:
                    self._release_clock_suspend()
                raise
        else:
            acquired = False
            try:
                self._acquire_clock_suspend()
                acquired = True
                selected_btn.trigger_correct_pulse(on_done=self._release_clock_suspend)
            except Exception:
                if acquired:
                    self._release_clock_suspend()
                raise

    def _trigger_streak_celebration(self, is_correct: bool) -> None:
        if not hasattr(self, "streak_particles") or not isValid(self.streak_particles):
            return
        self.streak_particles.stop()
        if not is_correct or not is_breathing_enabled():
            return
        streak = compute_trailing_correct_streak(self.round.get("answers", ()))
        if streak_celebration_spec(streak) is None:
            return
        acquired = False
        try:
            self._acquire_clock_suspend()
            acquired = True
            self.streak_particles.trigger(streak, on_finished=self._release_clock_suspend)
        except Exception:
            if acquired:
                self._release_clock_suspend()
            raise

    def _select(self, index: int) -> None:
        if (
            self._busy
            or self._locked_aborted
            or self.stack.currentIndex() != 1
            or index >= len(self.options)
            or not self.options[index].isEnabled()
            or self.vault is None
            or not self.vault.unlocked
        ):
            return
        number, target, selected, mode = self.number, self.target, self.choices[index], self.mode
        is_last = number == len(self.targets)

        def work():
            saved = self.vault.record_practice_answer(self.round, number, mode, target, selected)
            settlement = None
            settle_error = None
            if is_last and len(saved.get("answers", ())) == int(saved.get("total", 0)):
                try:
                    settlement = self.vault.settle_practice_round(saved["id"])
                except Exception as exc:  # noqa: BLE001 - 保留待重试上下文
                    settle_error = exc
            return saved, settlement, settle_error

        def done(payload):
            if not isValid(self) or self._locked_aborted or self.vault is None or not self.vault.unlocked:
                self._on_vault_locked()
                return
            saved, settlement, settle_error = payload
            self.round = saved
            selected_btn: _QuizOptionButton | None = None
            for option, sid in zip(self.options, self.choices):
                option.setEnabled(False)
                option.setChecked(sid == selected)
                if sid == selected:
                    selected_btn = option
                self._state(option, "correct" if sid == target else "wrong" if sid == selected else "")

            is_correct = bool(saved["answers"][-1]["correct"])
            target_row = self.students.get(target)
            answer = student_caption(target_row[0]) if target_row is not None else target.removeprefix("sid:")
            streak = compute_trailing_correct_streak(saved.get("answers", ()))
            if is_correct:
                if not is_breathing_enabled() and streak >= 2:
                    feedback = f"回答正确 · {answer} · 连对 {streak} 题"
                else:
                    feedback = f"回答正确 · {answer}"
            else:
                feedback = f"回答错误 · 正确答案是 {answer}"
            self._trigger_option_feedback_anim(selected_btn, is_correct)
            self._trigger_streak_celebration(is_correct)

            if is_last:
                if settlement is not None:
                    self.settlement_result = settlement
                    self.pending_settlement_session_id = ""
                    self._settlement_error = ""
                    self.status.setText(feedback)
                    self.next.setText("查看本轮结果")
                else:
                    self.settlement_result = None
                    self.pending_settlement_session_id = str(saved.get("id", ""))
                    self._settlement_error = str(settle_error or "积分结算暂未完成")
                    self.status.setText(f"{feedback} · 积分结算暂未完成，请点击重试结算")
                    self.next.setText("前往重试结算")
            else:
                self.status.setText(feedback)
            self._refresh_score()
            self.next.setEnabled(True)
            self.next.setFocus()

        # QPushButton 会先切换选中状态，存盘失败时还原题目，允许重选。
        def failed(_error):
            if not isValid(self) or self._locked_aborted:
                return
            for option in self.options:
                option.setChecked(False)

        self.execute(work, done, "正在保存本题…", on_error=failed)
