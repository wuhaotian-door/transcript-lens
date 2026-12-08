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

COUNTDOWN_SECONDS = 3
COUNTDOWN_STEP_MS = 850
SHAKE_DURATION_MS = 320
SHAKE_AMPLITUDE_PX = 6.0
PULSE_DURATION_MS = 360
SETTLEMENT_PROGRESS_DURATION_MS = 780
PARTICLE_DURATION_MS = 1600
PARTICLE_COUNT = 26

_PARTICLE_COLORS: tuple[str, ...] = (
    COLOR_WB_ACCENT_SOFT,
    COLOR_AMBIENT_DAWN_GOLD,
    COLOR_PRIMARY,
    COLOR_SUCCESS,
    COLOR_AMBIENT_MIST_BLUE,
    COLOR_WB_ACCENT_BORDER,
)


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


class _CountdownStageWidget(QWidget):
    """纯 QPainter 自绘 3-2-1 开局准备倒计时页面（无 QGraphicsOpacityEffect）。"""

    finished = Signal()
    cancel_requested = Signal()

    def __init__(self, kind_label: str, scope: str, total: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._kind_label = kind_label
        self._scope = scope
        self._total = total
        self._progress: float = 0.0
        self._completed = False
        self._anim: QVariantAnimation | None = None
        self._on_clock_release: Callable[[], None] | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 12, 20, 8)
        layout.setSpacing(10)

        head = label(f"{kind_label} · {scope}", "H2")
        head.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(head)

        sub = label(f"共 {total} 题 · 请看清题目后作答，准备开始", "Muted")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setWordWrap(True)
        layout.addWidget(sub)

        self._ring_canvas = _CountdownRingCanvas(self)
        layout.addWidget(self._ring_canvas, 1, Qt.AlignmentFlag.AlignCenter)

        self._hint = label("倒计时 3 秒后开始", "Muted")
        self._hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._hint)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.skip_button = button("跳过倒计时", self.skip, "Primary")
        self.close_button = button("关闭练习", self.cancel_requested.emit)
        footer.addWidget(self.close_button)
        footer.addWidget(self.skip_button)
        footer.addStretch(1)
        layout.addLayout(footer)

        self._sync_visual(0.0)

    @property
    def current_digit(self) -> int:
        if self._completed or self._progress >= float(COUNTDOWN_SECONDS):
            return 0
        idx = int(math.floor(self._progress))
        return max(1, COUNTDOWN_SECONDS - idx)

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
        anim.setEndValue(float(COUNTDOWN_SECONDS))
        anim.setDuration(COUNTDOWN_SECONDS * COUNTDOWN_STEP_MS)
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
        """推进倒计时毫秒数，返回当前显示数字（3/2/1/0）。"""
        total_ms = float(COUNTDOWN_SECONDS * COUNTDOWN_STEP_MS)
        ratio = max(0.0, min(1.0, float(elapsed_ms) / total_ms))
        value = ratio * float(COUNTDOWN_SECONDS)
        self._sync_visual(value)
        if ratio >= 1.0:
            self._finish()
        return self.current_digit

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

    def _sync_visual(self, value: float) -> None:
        self._progress = max(0.0, min(float(COUNTDOWN_SECONDS), float(value)))
        digit = self.current_digit
        frac = self._progress - math.floor(self._progress)
        if self._progress >= float(COUNTDOWN_SECONDS):
            frac = 1.0
        self._ring_canvas.set_state(digit if digit > 0 else 1, 1.0 - frac)
        if digit > 0:
            self._hint.setText(f"倒计时 {digit} 秒后开始")
        else:
            self._hint.setText("即将开始")

    def _on_anim_value(self, value: object) -> None:
        try:
            v = float(value)
        except (TypeError, ValueError):
            v = float(COUNTDOWN_SECONDS)
        self._sync_visual(v)

    def _on_anim_finished(self) -> None:
        self._finish()

    def _finish(self) -> None:
        if self._completed:
            self.stop()
            return
        self._completed = True
        try:
            self.stop()
        finally:
            self._release_clock()
        self.finished.emit()


class _CountdownRingCanvas(QWidget):
    """倒计时圆环与数字脉冲的纯 QPainter 画布。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._digit = COUNTDOWN_SECONDS
        self._arc_fraction = 1.0
        self.setFixedSize(220, 220)

    def set_state(self, digit: int, arc_fraction: float) -> None:
        self._digit = max(1, int(digit))
        self._arc_fraction = max(0.0, min(1.0, float(arc_fraction)))
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        w, h = float(self.width()), float(self.height())
        center = QPointF(w / 2.0, h / 2.0)
        outer_r = min(w, h) * 0.44

        # 柔和径向光晕
        glow = QRadialGradient(center, outer_r * 1.12)
        c_in = QColor(COLOR_PRIMARY)
        c_in.setAlpha(int(22 + 28 * self._arc_fraction))
        c_out = QColor(COLOR_PRIMARY)
        c_out.setAlpha(0)
        glow.setColorAt(0.0, c_in)
        glow.setColorAt(1.0, c_out)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(center, outer_r * 1.08, outer_r * 1.08)

        # 内圆底盘
        ring_rect = QRectF(center.x() - outer_r, center.y() - outer_r, outer_r * 2.0, outer_r * 2.0)
        painter.setBrush(QColor(COLOR_SURFACE))
        painter.setPen(QPen(QColor(COLOR_GLASS_BORDER), 1.5))
        painter.drawEllipse(ring_rect.adjusted(8.0, 8.0, -8.0, -8.0))

        # 外圈轨道
        track_rect = ring_rect.adjusted(10.0, 10.0, -10.0, -10.0)
        track_pen = QPen(QColor(COLOR_LINE), 8.0)
        track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(track_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(track_rect)

        # 扫描进度弧
        if self._arc_fraction > 0.01:
            grad = QLinearGradient(track_rect.topLeft(), track_rect.bottomRight())
            grad.setColorAt(0.0, QColor(COLOR_PRIMARY))
            grad.setColorAt(1.0, QColor(COLOR_AMBIENT_MIST_BLUE))
            arc_pen = QPen(grad, 8.0)
            arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(arc_pen)
            span_angle = int(round(360.0 * 16.0 * self._arc_fraction))
            painter.drawArc(track_rect, 90 * 16, -span_angle)

        # 中心倒计时数字（纯矢量缩放随单秒脉冲微放）
        pulse = 1.0 + 0.10 * math.sin(math.pi * max(0.0, 1.0 - self._arc_fraction))
        font = QFont(self.font())
        font.setPixelSize(int(round(60 * pulse)))
        font.setWeight(QFont.Weight.Bold)
        painter.setFont(font)
        painter.setPen(QColor(COLOR_WB_PRIMARY_DARK))
        painter.drawText(ring_rect, Qt.AlignmentFlag.AlignCenter, str(self._digit))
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


@dataclass
class _ParticleSpec:
    origin_rx: float
    origin_ry: float
    vx: float
    vy: float
    size: float
    rot: float
    v_rot: float
    kind: str
    color_hex: str


class _CelebrationParticlesOverlay(QWidget):
    """全对几何粒子庆贺层：纯 QPainter 自绘，<=30 粒子，1.6s 自动停止并隐藏。"""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("MentorCelebrationParticles")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self._active = False
        self._elapsed_ms = 0.0
        self._last_mono: float | None = None
        self._timer: QTimer | None = None
        self._on_finished: Callable[[], None] | None = None
        self._specs = self._build_specs()
        self.hide()

    @staticmethod
    def _build_specs() -> list[_ParticleSpec]:
        rng = random.Random(220)
        kinds = ("diamond", "star", "dot", "ribbon")
        specs: list[_ParticleSpec] = []
        for idx in range(PARTICLE_COUNT):
            angle = rng.uniform(-math.pi * 0.88, -math.pi * 0.12)
            speed = rng.uniform(130.0, 260.0)
            specs.append(
                _ParticleSpec(
                    origin_rx=rng.uniform(0.24, 0.76),
                    origin_ry=rng.uniform(0.30, 0.56),
                    vx=math.cos(angle) * speed,
                    vy=math.sin(angle) * speed,
                    size=rng.uniform(4.5, 8.5),
                    rot=rng.uniform(0.0, 360.0),
                    v_rot=rng.uniform(-220.0, 220.0),
                    kind=kinds[idx % len(kinds)],
                    color_hex=_PARTICLE_COLORS[idx % len(_PARTICLE_COLORS)],
                )
            )
        return specs

    @property
    def particle_count(self) -> int:
        return len(self._specs)

    @property
    def duration_ms(self) -> int:
        return PARTICLE_DURATION_MS

    @property
    def is_animating(self) -> bool:
        return self._active

    def start(self, on_finished: Callable[[], None] | None = None) -> None:
        self.stop()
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
            self._timer.setInterval(24)
            self._timer.timeout.connect(self._on_tick)
        try:
            self._timer.start()
        except Exception:
            self.stop()
            raise
        self.update()

    def step_for_test(self, elapsed_ms: float) -> bool:
        """将粒子推进至指定已流逝毫秒数；到达 1600ms 时自动停止隐藏并返回 False。"""
        if not self._active:
            return False
        self._elapsed_ms = max(0.0, float(elapsed_ms))
        if self._elapsed_ms >= float(PARTICLE_DURATION_MS):
            self._finish()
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

    def _finish(self) -> None:
        self.stop()

    def _on_tick(self) -> None:
        if not self._active:
            self.stop()
            return
        now = time.monotonic()
        delta_ms = 24.0 if self._last_mono is None else max(0.0, (now - self._last_mono) * 1000.0)
        self._last_mono = now
        self._elapsed_ms += delta_ms
        if self._elapsed_ms >= float(PARTICLE_DURATION_MS):
            self._finish()
            return
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        if not self._active:
            return
        w, h = float(self.width()), float(self.height())
        if w <= 2.0 or h <= 2.0:
            return
        t = max(0.0, min(1.0, self._elapsed_ms / float(PARTICLE_DURATION_MS)))
        sec = self._elapsed_ms / 1000.0
        if t < 0.14:
            alpha_scale = t / 0.14
        elif t > 0.65:
            alpha_scale = max(0.0, (1.0 - t) / 0.35)
        else:
            alpha_scale = 1.0
        alpha = int(round(230 * alpha_scale))
        if alpha <= 0:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        gravity = 240.0

        for spec in self._specs:
            px = spec.origin_rx * w + spec.vx * sec
            py = spec.origin_ry * h + spec.vy * sec + 0.5 * gravity * sec * sec
            if px < -20.0 or px > w + 20.0 or py < -20.0 or py > h + 20.0:
                continue
            color = QColor(spec.color_hex)
            color.setAlpha(alpha)
            painter.save()
            painter.translate(px, py)
            painter.rotate(spec.rot + spec.v_rot * sec)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            s = spec.size
            if spec.kind == "dot":
                painter.drawEllipse(QPointF(0.0, 0.0), s * 0.55, s * 0.55)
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
                # 四角星芒
                inner = s * 0.30
                pts = []
                for k in range(8):
                    ang = k * math.pi / 4.0
                    rad = s * 0.85 if k % 2 == 0 else inner
                    pts.append(QPointF(math.cos(ang) * rad, math.sin(ang) * rad))
                painter.drawPolygon(QPolygonF(pts))
            painter.restore()

        painter.end()


class _SummaryBannerFrame(QWidget):
    """结算页顶部纯 QPainter 卡片框（零 graphicsEffect）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._accent = False
        self._error = False

    def set_tone(self, *, accent: bool = False, error: bool = False) -> None:
        self._accent = accent
        self._error = error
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
        elif self._accent:
            bg = QColor(COLOR_WB_ACCENT_BG)
            border = QColor(COLOR_WB_ACCENT_BORDER)
        else:
            bg = QColor(COLOR_PRIMARY_LIGHT)
            border = QColor(COLOR_PRIMARY_BORDER)
        painter.fillPath(path, bg)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(border, 1.0))
        painter.drawPath(path)
        painter.end()


class _SettlementView(QWidget):
    """本轮练习结算页：展示积分动画、跨级进度、全对粒子与失败原地重试。"""

    retry_requested = Signal()
    details_requested = Signal()
    finish_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._awarded_target: int = 0
        self._awarded_anim: QVariantAnimation | None = None
        self._on_award_clock_release: Callable[[], None] | None = None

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
        self.bonus_pill = label("全对奖励 +20", "HeroBadge")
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
        answers = round_.get("answers") or []
        total = int(round_.get("total", len(answers)))
        right = sum(1 for ans in answers if ans.get("correct"))
        wrong = max(0, total - right)

        self._banner.set_tone(accent=False, error=False)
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
        self._banner.set_tone(accent=bool(result.perfect_bonus or result.after_level > result.before_level))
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

        # 启动三段同步动效，每段通过 try/finally 成对挂起/恢复共享呼吸时钟
        animate = is_breathing_enabled()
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

        if result.perfect_bonus:
            acquired_particles = False
            try:
                acquire_clock()
                acquired_particles = True
                self.particles_overlay.start(on_finished=release_clock)
            except Exception:
                if acquired_particles:
                    release_clock()
                raise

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

        # 页 0：纯 QPainter 3-2-1 开局倒计时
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
        quiz_page = QWidget(self)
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
        return self.stack.currentIndex() == 0 and self.countdown_widget.current_digit > 0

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
            feedback = f"回答正确 · {answer}" if is_correct else f"回答错误 · 正确答案是 {answer}"
            self._trigger_option_feedback_anim(selected_btn, is_correct)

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
