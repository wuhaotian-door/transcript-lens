"""共用的学生资料操作控件与工作台看板组件（全令牌配色 + QPainter/QVariantAnimation 动效）。"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from core.crypto_store import CryptoError
from ui.materials import (
    AmbientSurfaceFrame,
    install_reveal,
    is_ambient_enabled,
    is_breathing_enabled,
)
from ui.tokens import (
    COLOR_WB_MASTHEAD_MUTED,
    COLOR_WB_MASTHEAD_PILL_BG,
    COLOR_WB_MASTHEAD_PILL_BORDER,
    COLOR_WB_MASTHEAD_TEXT,
    COLOR_WB_NEUTRAL_BORDER,
    COLOR_WB_NEUTRAL_DARK,
    COLOR_WB_NEUTRAL_HOVER,
    COLOR_WB_NEUTRAL_INK,
    COLOR_WB_NEUTRAL_MUTED,
    COLOR_WB_NEUTRAL_SUBTLE,
    COLOR_WB_NEUTRAL_SURFACE,
    COLOR_WB_NEUTRAL_SURFACE_ALT,
    COLOR_WB_NEUTRAL_TRACK,
    WORKBENCH_COUNTER_DURATION_MS,
    WORKBENCH_HOVER_GLOW_DURATION_MS,
    WORKBENCH_TONE_TOKENS,
)
from ui.workers import run_async

_HEADLESS_PLATFORMS = frozenset({"offscreen", "minimal", "minimalegl"})


def _is_headless_platform() -> bool:
    app = QApplication.instance()
    if app is None:
        return True
    return (app.platformName() or "").strip().lower() in _HEADLESS_PLATFORMS


def _tone_spec(tone: str) -> dict[str, str]:
    return WORKBENCH_TONE_TOKENS.get(tone, WORKBENCH_TONE_TOKENS["primary"])


def label(text: str = "", role: str = "") -> QLabel:
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        widget.setObjectName(role)
    return widget


def button(text, callback, role="Ghost") -> QPushButton:
    widget = QPushButton(text)
    widget.setObjectName(role)
    widget.setMinimumHeight(34)
    widget.clicked.connect(callback)
    return widget


def review_table(table):
    table.setAlternatingRowColors(True)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.verticalHeader().hide()
    table.setMouseTracking(True)
    table.viewport().setMouseTracking(True)


def fields(parent, title, items):
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(490, dialog.sizeHint().height())
    form = QFormLayout(dialog)
    inputs = {}
    for key, name, initial in items:
        widget = QLineEdit(initial)
        widget.setMaxLength(250)
        inputs[key] = widget
        form.addRow(name, widget)
    actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    actions.accepted.connect(dialog.accept)
    actions.rejected.connect(dialog.reject)
    form.addRow(actions)
    if not dialog.exec():
        return None
    return {key: widget.text().strip() for key, widget in inputs.items()}


def unlock(parent, vault, *, force=False) -> bool:
    if vault is None or not vault.username:
        return False
    if vault.unlocked and not force:
        return True
    password, ok = QInputDialog.getText(parent, "解锁学生资料", "输入当前账户登录密码", QLineEdit.EchoMode.Password)
    if not ok:
        return False
    try:
        vault.unlock(password)
    except (CryptoError, OSError) as exc:
        QMessageBox.warning(parent, "解锁未完成", str(exc))
        return False
    return True


class TaskDialog(QDialog):
    """同一对话框只运行一项任务，避免操作对象或账户中途变化。"""

    def __init__(self, parent, title):
        super().__init__(parent)
        self.setWindowTitle(title)
        self._busy = False
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(22, 20, 22, 20)
        self.body.setSpacing(12)
        self.status = label("", "Muted")
        self.status.setWordWrap(True)

    def execute(self, work, done, message="正在处理…", *, controls=(), on_error=None):
        if self._busy:
            return
        self._busy = True
        self.status.setText(message)
        widgets = [
            w
            for w in (*self.findChildren(QPushButton), *controls)
            if w.window() is self and w.isEnabled()
        ]
        for item in widgets:
            item.setEnabled(False)

        def release():
            if not isValid(self):
                return False
            self._busy = False
            for item in widgets:
                if isValid(item):
                    item.setEnabled(True)
            return True

        def completed(result):
            if release():
                self.status.clear()
                done(result)

        def failed(error):
            if release():
                self.status.setText(f"未完成。{error}")
                if on_error is not None:
                    on_error(error)

        run_async(self, work, on_done=completed, on_error=failed)

    def reject(self):
        if not self._busy:
            super().reject()

    def closeEvent(self, event):
        if self._busy:
            event.ignore()
        else:
            super().closeEvent(event)


# ---------------------------------------------------------------------------
# 工作台专用矢量微图标与动效看板控件
# ---------------------------------------------------------------------------


def _draw_workbench_glyph(painter: QPainter, rect: QRectF, kind: str, color: QColor) -> None:
    """用纯 QPainter 绘制高 DPI 清晰几何微图标，杜绝 emoji 依赖。"""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(color, 1.7)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    cx, cy = rect.center().x(), rect.center().y()
    w, h = rect.width(), rect.height()
    r = min(w, h) * 0.42

    if kind == "students":
        # 人物头肩剪影
        painter.drawEllipse(QPointF(cx - r * 0.16, cy - r * 0.34), r * 0.32, r * 0.32)
        arc = QPainterPath()
        arc.moveTo(cx - r * 0.78, cy + r * 0.68)
        arc.quadTo(cx - r * 0.16, cy + r * 0.04, cx + r * 0.44, cy + r * 0.68)
        painter.drawPath(arc)
        painter.drawEllipse(QPointF(cx + r * 0.48, cy - r * 0.22), r * 0.22, r * 0.22)
        side_arc = QPainterPath()
        side_arc.moveTo(cx + r * 0.38, cy + r * 0.26)
        side_arc.quadTo(cx + r * 0.66, cy + r * 0.28, cx + r * 0.84, cy + r * 0.64)
        painter.drawPath(side_arc)
    elif kind == "classes":
        # 四宫格班组方阵
        gap = r * 0.2
        box = r * 0.64
        x0, y0 = cx - box - gap * 0.5, cy - box - gap * 0.5
        for row in range(2):
            for col in range(2):
                painter.drawRoundedRect(
                    QRectF(x0 + col * (box + gap), y0 + row * (box + gap), box, box),
                    2.2,
                    2.2,
                )
    elif kind == "grades":
        # 阶梯柱状与趋势线
        base_y = cy + r * 0.68
        painter.drawLine(QPointF(cx - r * 0.75, base_y), QPointF(cx + r * 0.78, base_y))
        bars = ((-0.52, 0.38), (-0.06, 0.74), (0.40, 1.08))
        bw = r * 0.26
        for dx, bh in bars:
            painter.drawRoundedRect(
                QRectF(cx + dx * r, base_y - bh * r, bw, bh * r),
                1.5,
                1.5,
            )
    elif kind == "terms":
        # 学期日历框
        frame = QRectF(cx - r * 0.75, cy - r * 0.62, r * 1.5, r * 1.32)
        painter.drawRoundedRect(frame, 2.8, 2.8)
        painter.drawLine(
            QPointF(frame.left(), frame.top() + r * 0.42),
            QPointF(frame.right(), frame.top() + r * 0.42),
        )
        painter.drawLine(
            QPointF(cx - r * 0.36, frame.top() - r * 0.22),
            QPointF(cx - r * 0.36, frame.top() + r * 0.14),
        )
        painter.drawLine(
            QPointF(cx + r * 0.36, frame.top() - r * 0.22),
            QPointF(cx + r * 0.36, frame.top() + r * 0.14),
        )
    elif kind == "archive":
        # 档案册与书签
        doc = QRectF(cx - r * 0.68, cy - r * 0.76, r * 1.36, r * 1.52)
        painter.drawRoundedRect(doc, 2.8, 2.8)
        painter.drawLine(
            QPointF(doc.left() + r * 0.28, cy - r * 0.22),
            QPointF(doc.right() - r * 0.28, cy - r * 0.22),
        )
        painter.drawLine(
            QPointF(doc.left() + r * 0.28, cy + r * 0.18),
            QPointF(doc.right() - r * 0.42, cy + r * 0.18),
        )
        painter.drawLine(
            QPointF(doc.left() + r * 0.28, cy + r * 0.52),
            QPointF(doc.right() - r * 0.56, cy + r * 0.52),
        )
    elif kind == "analysis":
        # 趋势折线图
        axis = QPainterPath()
        axis.moveTo(cx - r * 0.72, cy - r * 0.68)
        axis.lineTo(cx - r * 0.72, cy + r * 0.68)
        axis.lineTo(cx + r * 0.78, cy + r * 0.68)
        painter.drawPath(axis)
        line = QPainterPath()
        line.moveTo(cx - r * 0.48, cy + r * 0.34)
        line.lineTo(cx - r * 0.08, cy - r * 0.06)
        line.lineTo(cx + r * 0.24, cy + r * 0.14)
        line.lineTo(cx + r * 0.68, cy - r * 0.44)
        painter.drawPath(line)
    elif kind == "knowledge":
        # 规章双页书册
        left_page = QPainterPath()
        left_page.moveTo(cx, cy - r * 0.56)
        left_page.quadTo(cx - r * 0.42, cy - r * 0.72, cx - r * 0.80, cy - r * 0.52)
        left_page.lineTo(cx - r * 0.80, cy + r * 0.58)
        left_page.quadTo(cx - r * 0.42, cy + r * 0.38, cx, cy + r * 0.56)
        painter.drawPath(left_page)
        right_page = QPainterPath()
        right_page.moveTo(cx, cy - r * 0.56)
        right_page.quadTo(cx + r * 0.42, cy - r * 0.72, cx + r * 0.80, cy - r * 0.52)
        right_page.lineTo(cx + r * 0.80, cy + r * 0.58)
        right_page.quadTo(cx + r * 0.42, cy + r * 0.38, cx, cy + r * 0.56)
        painter.drawPath(right_page)
        painter.drawLine(QPointF(cx, cy - r * 0.56), QPointF(cx, cy + r * 0.56))
    elif kind == "models":
        # 本地模型星核与连接节点
        painter.drawEllipse(QPointF(cx, cy), r * 0.28, r * 0.28)
        nodes = (
            QPointF(cx, cy - r * 0.74),
            QPointF(cx + r * 0.70, cy + r * 0.38),
            QPointF(cx - r * 0.70, cy + r * 0.38),
        )
        for pt in nodes:
            painter.drawLine(QPointF(cx, cy), pt)
            painter.setBrush(color)
            painter.drawEllipse(pt, r * 0.14, r * 0.14)
            painter.setBrush(Qt.BrushStyle.NoBrush)
    elif kind == "lottery":
        # 同心双环靶心与选中光点
        painter.drawEllipse(QPointF(cx, cy), r * 0.72, r * 0.72)
        painter.drawEllipse(QPointF(cx, cy), r * 0.36, r * 0.36)
        painter.setBrush(color)
        painter.drawEllipse(QPointF(cx, cy), r * 0.14, r * 0.14)
        painter.setBrush(Qt.BrushStyle.NoBrush)
    elif kind == "psych":
        # 护盾与心电折线
        shield = QPainterPath()
        shield.moveTo(cx, cy - r * 0.78)
        shield.lineTo(cx + r * 0.68, cy - r * 0.44)
        shield.lineTo(cx + r * 0.54, cy + r * 0.32)
        shield.quadTo(cx, cy + r * 0.82, cx, cy + r * 0.82)
        shield.quadTo(cx, cy + r * 0.82, cx - r * 0.54, cy + r * 0.32)
        shield.lineTo(cx - r * 0.68, cy - r * 0.44)
        shield.closeSubpath()
        painter.drawPath(shield)
        pulse = QPainterPath()
        pulse.moveTo(cx - r * 0.42, cy)
        pulse.lineTo(cx - r * 0.16, cy)
        pulse.lineTo(cx, cy - r * 0.28)
        pulse.lineTo(cx + r * 0.16, cy + r * 0.26)
        pulse.lineTo(cx + r * 0.30, cy)
        pulse.lineTo(cx + r * 0.44, cy)
        painter.drawPath(pulse)
    else:
        painter.drawRoundedRect(QRectF(cx - r * 0.65, cy - r * 0.65, r * 1.3, r * 1.3), 3.0, 3.0)

    painter.restore()


class _MetricGlyphBadge(QWidget):
    """指标卡片右上角的矢量微图标徽章（纯 QPainter 自绘）。"""

    def __init__(self, glyph: str, tone: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._glyph = glyph
        self._spec = _tone_spec(tone)
        self._hover_level = 0.0
        self.setFixedSize(34, 34)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_hover_level(self, level: float) -> None:
        level = max(0.0, min(1.0, float(level)))
        if abs(level - self._hover_level) >= 0.01:
            self._hover_level = level
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        bg = QColor(self._spec["bg"])
        border = QColor(self._spec["border"])
        accent = QColor(self._spec["main"])
        if self._hover_level > 0.01:
            border_hover = QColor(accent)
            border_hover.setAlpha(int(120 + 80 * self._hover_level))
            border = border_hover
        path = QPainterPath()
        path.addRoundedRect(rect, 9.0, 9.0)
        painter.fillPath(path, bg)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(border, 1.0))
        painter.drawPath(path)
        _draw_workbench_glyph(painter, rect.adjusted(6.0, 6.0, -6.0, -6.0), self._glyph, accent)
        painter.end()


class AnimatedMetricNumber(QLabel):
    """基于 QVariantAnimation 的数字递增标签，零 QGraphicsOpacityEffect，隐藏自动停表。"""

    def __init__(self, accessible_name: str = "", parent: QWidget | None = None) -> None:
        super().__init__("—", parent)
        self.setObjectName("WorkbenchValue")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setMinimumHeight(36)
        if accessible_name:
            self.setAccessibleName(accessible_name)
        pal = self.palette()
        pal.setColor(QPalette.ColorRole.WindowText, QColor(COLOR_WB_NEUTRAL_DARK))
        self.setPalette(pal)
        self._target: int | None = None
        self._displayed: int = 0
        self._allow_offscreen: bool = False
        self._anim: QVariantAnimation | None = None

    @property
    def target_value(self) -> int | None:
        return self._target

    @property
    def is_animating(self) -> bool:
        return bool(
            self._anim is not None
            and self._anim.state() == QVariantAnimation.State.Running
        )

    @property
    def allow_offscreen(self) -> bool:
        return self._allow_offscreen

    @allow_offscreen.setter
    def allow_offscreen(self, value: bool) -> None:
        self._allow_offscreen = bool(value)

    def _can_animate(self) -> bool:
        if self._target is None or self._target <= 0:
            return False
        if not is_breathing_enabled() or not self.isVisible():
            return False
        if _is_headless_platform() and not self._allow_offscreen:
            return False
        return True

    def set_target(self, value: int | None, *, animate: bool = True, force: bool = False) -> None:
        """设置目标数字并按需播放递增动画；传入 None 重置为占位符。"""
        self.stop_animation(snap_to_end=False)
        if value is None:
            self._target = None
            self._displayed = 0
            self.setText("—")
            return
        self._target = max(0, int(value))
        should_run = bool(
            animate
            and (self._can_animate() or (force and is_breathing_enabled() and self._target > 0))
        )
        if not should_run:
            self._displayed = self._target
            self.setText(f"{self._target:,}")
            return

        self._displayed = 0
        self.setText("0")
        anim = QVariantAnimation(self)
        anim.setStartValue(0.0)
        anim.setEndValue(float(self._target))
        anim.setDuration(WORKBENCH_COUNTER_DURATION_MS)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(self._on_anim_value)
        anim.finished.connect(self._on_anim_finished)
        self._anim = anim
        anim.start()

    def replay(self, *, force: bool = False) -> None:
        """重新播放当前目标值的递增动画。"""
        if self._target is not None:
            self.set_target(self._target, animate=True, force=force)

    def stop_animation(self, *, snap_to_end: bool = True) -> None:
        """停止递增动画；snap_to_end=True 时立即落定为目标值。"""
        if self._anim is not None:
            if self._anim.state() == QVariantAnimation.State.Running:
                self._anim.stop()
            self._anim.deleteLater()
            self._anim = None
        if snap_to_end and self._target is not None:
            self._displayed = self._target
            self.setText(f"{self._target:,}")

    def _on_anim_value(self, value: object) -> None:
        try:
            current = max(0, int(round(float(value))))
        except (TypeError, ValueError):
            current = self._target or 0
        if self._target is not None:
            current = min(current, self._target)
        if current != self._displayed:
            self._displayed = current
            self.setText(f"{current:,}")

    def _on_anim_finished(self) -> None:
        if self._anim is not None:
            self._anim.deleteLater()
            self._anim = None
        if self._target is not None:
            self._displayed = self._target
            self.setText(f"{self._target:,}")

    def hideEvent(self, event) -> None:  # noqa: N802
        self.stop_animation(snap_to_end=True)
        super().hideEvent(event)


class WorkbenchMetricCard(AmbientSurfaceFrame):
    """工作台核心指标卡片：数字递增 + 矢量微图标 + 悬停微光（零几何变化）。"""

    def __init__(
        self,
        title: str,
        *,
        glyph: str,
        tone: str = "primary",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("glass_card", object_name="WorkbenchStrip", parent=parent)
        self._tone = tone
        self._tone_colors = _tone_spec(tone)
        self._hover_level = 0.0
        self._hover_anim: QVariantAnimation | None = None
        self._allow_offscreen = False
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMinimumHeight(102)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        install_reveal(self, radius=12.0, tone=self._tone_colors["reveal"])

        box = QVBoxLayout(self)
        box.setContentsMargins(16, 12, 16, 11)
        box.setSpacing(4)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)
        self.title_label = label(title, "WorkbenchCaption")
        header.addWidget(self.title_label, 1)
        self._badge = _MetricGlyphBadge(glyph, tone, self)
        header.addWidget(self._badge, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        box.addLayout(header)

        self.value_label = AnimatedMetricNumber(accessible_name=title, parent=self)
        box.addWidget(self.value_label)

        self.subtitle_label = label("", "WorkbenchCaption")
        self.subtitle_label.setFixedHeight(18)
        pal = self.subtitle_label.palette()
        pal.setColor(QPalette.ColorRole.WindowText, QColor(COLOR_WB_NEUTRAL_SUBTLE))
        self.subtitle_label.setPalette(pal)
        sub_font = self.subtitle_label.font()
        sub_font.setPixelSize(12)
        self.subtitle_label.setFont(sub_font)
        box.addWidget(self.subtitle_label)

    @property
    def allow_offscreen(self) -> bool:
        return self._allow_offscreen

    @allow_offscreen.setter
    def allow_offscreen(self, value: bool) -> None:
        self._allow_offscreen = bool(value)
        self.value_label.allow_offscreen = bool(value)

    @property
    def is_animating(self) -> bool:
        hover_running = bool(
            self._hover_anim is not None
            and self._hover_anim.state() == QVariantAnimation.State.Running
        )
        return self.value_label.is_animating or hover_running

    def set_metric(self, value: int | None, subtitle: str = "", *, animate: bool = True) -> None:
        self.value_label.set_target(value, animate=animate)
        self.subtitle_label.setText(subtitle)

    def replay_animation(self, *, force: bool = False) -> None:
        self.value_label.replay(force=force)

    def stop_animation(self) -> None:
        self.value_label.stop_animation(snap_to_end=True)
        self._stop_hover_anim(target=0.0)

    def _stop_hover_anim(self, *, target: float | None = None) -> None:
        if self._hover_anim is not None:
            if self._hover_anim.state() == QVariantAnimation.State.Running:
                self._hover_anim.stop()
            self._hover_anim.deleteLater()
            self._hover_anim = None
        if target is not None:
            self._hover_level = max(0.0, min(1.0, float(target)))
            self._badge.set_hover_level(self._hover_level)
            self.update()

    def _animate_hover(self, target: float) -> None:
        self._stop_hover_anim(target=None)
        if (
            not is_ambient_enabled()
            or not is_breathing_enabled()
            or not self.isVisible()
            or (_is_headless_platform() and not self._allow_offscreen)
        ):
            self._hover_level = target
            self._badge.set_hover_level(target)
            self.update()
            return
        anim = QVariantAnimation(self)
        anim.setStartValue(self._hover_level)
        anim.setEndValue(target)
        anim.setDuration(WORKBENCH_HOVER_GLOW_DURATION_MS)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(self._on_hover_value)
        anim.finished.connect(self._on_hover_finished)
        self._hover_anim = anim
        anim.start()

    def _on_hover_value(self, value: object) -> None:
        try:
            self._hover_level = max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            self._hover_level = 0.0
        self._badge.set_hover_level(self._hover_level)
        self.update()

    def _on_hover_finished(self) -> None:
        if self._hover_anim is not None:
            self._hover_anim.deleteLater()
            self._hover_anim = None

    def enterEvent(self, event) -> None:  # noqa: N802
        self._animate_hover(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._animate_hover(0.0)
        super().leaveEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        self.stop_animation()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        w, h = float(self.width()), float(self.height())
        if w <= 4.0 or h <= 4.0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
        clip = QPainterPath()
        clip.addRoundedRect(rect, 11.5, 11.5)
        painter.setClipPath(clip)

        # 顶部精致色调细条（悬停时柔和舒展）
        accent_main = QColor(self._tone_colors["main"])
        accent_soft = QColor(self._tone_colors["soft"])
        bar_w = min(w - 32.0, 34.0 + 24.0 * self._hover_level)
        bar_rect = QRectF(16.0, 0.5, max(24.0, bar_w), 3.0)
        bar_grad = QLinearGradient(bar_rect.topLeft(), bar_rect.topRight())
        bar_grad.setColorAt(0.0, accent_main)
        bar_grad.setColorAt(1.0, accent_soft)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bar_grad)
        painter.drawRoundedRect(bar_rect, 1.5, 1.5)

        # 悬停态柔光洗色与边框增强（零几何变动）
        if self._hover_level > 0.01 and is_ambient_enabled():
            wash = QLinearGradient(QPointF(0.0, 0.0), QPointF(0.0, h * 0.58))
            top_tint = QColor(self._tone_colors["soft"])
            top_tint.setAlpha(int(20 * self._hover_level))
            end_tint = QColor(self._tone_colors["soft"])
            end_tint.setAlpha(0)
            wash.setColorAt(0.0, top_tint)
            wash.setColorAt(1.0, end_tint)
            painter.fillRect(rect, wash)

            glow_border = QColor(self._tone_colors["main"])
            glow_border.setAlpha(int(125 * self._hover_level))
            painter.setPen(QPen(glow_border, 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect, 11.5, 11.5)

        painter.end()


class WorkbenchSummaryPill(QWidget):
    """顶栏深色背景上的今日概况玻璃胶囊（纯 QPainter 自绘）。"""

    def __init__(self, caption: str, value: str = "—", *, tone: str = "primary", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._caption = caption
        self._value = value
        self._spec = _tone_spec(tone)
        self.setFixedHeight(28)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._sync_width()

    def set_value(self, value: str) -> None:
        if value != self._value:
            self._value = value
            self._sync_width()
            self.update()

    def _sync_width(self) -> None:
        font = self.font()
        font.setPixelSize(12)
        fm = QFontMetrics(font)
        bold = QFont(font)
        bold.setBold(True)
        bfm = QFontMetrics(bold)
        width = 22 + fm.horizontalAdvance(self._caption) + 6 + bfm.horizontalAdvance(self._value) + 12
        self.setFixedWidth(max(96, min(230, width)))

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 13.5, 13.5)

        bg = QColor(COLOR_WB_MASTHEAD_PILL_BG)
        bg.setAlpha(210 if is_ambient_enabled() else 235)
        painter.fillPath(path, bg)
        border = QColor(COLOR_WB_MASTHEAD_PILL_BORDER)
        border.setAlpha(185)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(border, 1.0))
        painter.drawPath(path)

        dot_color = QColor(self._spec["soft"])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(dot_color)
        painter.drawEllipse(QPointF(12.0, rect.center().y()), 3.2, 3.2)

        font = self.font()
        font.setPixelSize(12)
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QColor(COLOR_WB_MASTHEAD_MUTED))
        cap_w = QFontMetrics(font).horizontalAdvance(self._caption)
        painter.drawText(
            QRectF(20.0, 0.0, float(cap_w + 4), rect.height()),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self._caption,
        )

        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(COLOR_WB_MASTHEAD_TEXT))
        val_x = 20.0 + cap_w + 5.0
        val_w = max(12.0, rect.width() - val_x - 8.0)
        elided = QFontMetrics(font).elidedText(self._value, Qt.TextElideMode.ElideRight, int(val_w))
        painter.drawText(
            QRectF(val_x, 0.0, val_w, rect.height()),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            elided,
        )
        painter.end()


class WorkbenchTodoRow(QPushButton):
    """工作台下部待办提醒条目：纯 QPainter 自绘，悬停平滑过渡，零几何抖动。"""

    def __init__(
        self,
        title: str,
        action_text: str,
        *,
        tone: str = "primary",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._title = title
        self._action_text = action_text
        self._spec = _tone_spec(tone)
        self._hover_level = 0.0
        self._hover_anim: QVariantAnimation | None = None
        self._allow_offscreen = False
        self.setObjectName("WorkbenchTodoRow")
        self.setFlat(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setStyleSheet("QPushButton#WorkbenchTodoRow { border: 0px; padding: 0px; margin: 0px; background: transparent; }")
        self.setFixedHeight(42)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(f"{title}，{action_text}")
        self.setToolTip(f"{title}（{action_text}）")

    @property
    def allow_offscreen(self) -> bool:
        return self._allow_offscreen

    @allow_offscreen.setter
    def allow_offscreen(self, value: bool) -> None:
        self._allow_offscreen = bool(value)

    def stop_animation(self) -> None:
        if self._hover_anim is not None:
            if self._hover_anim.state() == QVariantAnimation.State.Running:
                self._hover_anim.stop()
            self._hover_anim.deleteLater()
            self._hover_anim = None
        self._hover_level = 0.0
        self.update()

    def _animate_hover(self, target: float) -> None:
        if self._hover_anim is not None:
            if self._hover_anim.state() == QVariantAnimation.State.Running:
                self._hover_anim.stop()
            self._hover_anim.deleteLater()
            self._hover_anim = None
        if (
            not is_ambient_enabled()
            or not is_breathing_enabled()
            or not self.isVisible()
            or (_is_headless_platform() and not self._allow_offscreen)
        ):
            self._hover_level = target
            self.update()
            return
        anim = QVariantAnimation(self)
        anim.setStartValue(self._hover_level)
        anim.setEndValue(target)
        anim.setDuration(WORKBENCH_HOVER_GLOW_DURATION_MS)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(self._on_hover_value)
        anim.finished.connect(self._on_hover_finished)
        self._hover_anim = anim
        anim.start()

    def _on_hover_value(self, value: object) -> None:
        try:
            self._hover_level = max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            self._hover_level = 0.0
        self.update()

    def _on_hover_finished(self) -> None:
        if self._hover_anim is not None:
            self._hover_anim.deleteLater()
            self._hover_anim = None

    def enterEvent(self, event) -> None:  # noqa: N802
        self._animate_hover(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._animate_hover(0.0)
        super().leaveEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        self.stop_animation()
        super().hideEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 9.0, 9.0)

        bg = QColor(COLOR_WB_NEUTRAL_HOVER if self._hover_level > 0.35 else COLOR_WB_NEUTRAL_SURFACE_ALT)
        if self.isDown():
            bg = QColor(self._spec["bg"])
        painter.fillPath(path, bg)

        border = QColor(self._spec["border"] if self._hover_level > 0.35 or self.hasFocus() else COLOR_WB_NEUTRAL_TRACK)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(border, 1.0))
        painter.drawPath(path)

        # 左侧语义圆点
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self._spec["main"]))
        painter.drawEllipse(QPointF(16.0, rect.center().y()), 4.0, 4.0)

        # 右侧轻量行动胶囊（语义色实心底 + 浅色前景字，悬停/按下零几何变化）
        action_font = self.font()
        action_font.setPixelSize(12)
        action_font.setBold(True)
        afm = QFontMetrics(action_font)
        action_text = f"{self._action_text} ›"
        badge_w = afm.horizontalAdvance(action_text) + 18.0
        badge_rect = QRectF(rect.right() - badge_w - 10.0, rect.center().y() - 12.0, badge_w, 24.0)
        badge_path = QPainterPath()
        badge_path.addRoundedRect(badge_rect, 12.0, 12.0)
        badge_bg = QColor(
            self._spec["dark"] if (self.isDown() or self._hover_level > 0.35) else self._spec["main"]
        )
        painter.fillPath(badge_path, badge_bg)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(badge_bg, 1.0))
        painter.drawPath(badge_path)
        painter.setFont(action_font)
        painter.setPen(QColor(COLOR_WB_MASTHEAD_TEXT))
        painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, action_text)

        # 中部待办标题
        title_font = self.font()
        title_font.setPixelSize(13)
        title_font.setBold(False)
        painter.setFont(title_font)
        painter.setPen(QColor(COLOR_WB_NEUTRAL_INK))
        title_x = 28.0
        title_w = max(24.0, badge_rect.left() - title_x - 10.0)
        elided = QFontMetrics(title_font).elidedText(self._title, Qt.TextElideMode.ElideRight, int(title_w))
        painter.drawText(
            QRectF(title_x, 0.0, title_w, rect.height()),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            elided,
        )
        painter.end()


class WorkbenchQuickActionCard(QPushButton):
    """工作台下部 2x2 快捷入口卡片：纯 QPainter 自绘 + 鼠标微光 + 零抖动。"""

    def __init__(
        self,
        title: str,
        subtitle: str,
        *,
        glyph: str,
        tone: str = "primary",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._title = title
        self._subtitle = subtitle
        self._glyph = glyph
        self._spec = _tone_spec(tone)
        self._hover_level = 0.0
        self._hover_anim: QVariantAnimation | None = None
        self._allow_offscreen = False
        self.setObjectName("WorkbenchQuickAction")
        self.setFlat(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setStyleSheet(
            "QPushButton#WorkbenchQuickAction { border: 0px; padding: 0px; margin: 0px; background: transparent; }"
        )
        self.setFixedHeight(72)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(title)
        self.setAccessibleDescription(subtitle)
        self.setToolTip(f"{title}：{subtitle}")

        install_reveal(self, radius=11.0, tone=self._spec["reveal"])

    @property
    def allow_offscreen(self) -> bool:
        return self._allow_offscreen

    @allow_offscreen.setter
    def allow_offscreen(self, value: bool) -> None:
        self._allow_offscreen = bool(value)

    def stop_animation(self) -> None:
        if self._hover_anim is not None:
            if self._hover_anim.state() == QVariantAnimation.State.Running:
                self._hover_anim.stop()
            self._hover_anim.deleteLater()
            self._hover_anim = None
        self._hover_level = 0.0
        self.update()

    def _animate_hover(self, target: float) -> None:
        if self._hover_anim is not None:
            if self._hover_anim.state() == QVariantAnimation.State.Running:
                self._hover_anim.stop()
            self._hover_anim.deleteLater()
            self._hover_anim = None
        if (
            not is_ambient_enabled()
            or not is_breathing_enabled()
            or not self.isVisible()
            or (_is_headless_platform() and not self._allow_offscreen)
        ):
            self._hover_level = target
            self.update()
            return
        anim = QVariantAnimation(self)
        anim.setStartValue(self._hover_level)
        anim.setEndValue(target)
        anim.setDuration(WORKBENCH_HOVER_GLOW_DURATION_MS)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(self._on_hover_value)
        anim.finished.connect(self._on_hover_finished)
        self._hover_anim = anim
        anim.start()

    def _on_hover_value(self, value: object) -> None:
        try:
            self._hover_level = max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            self._hover_level = 0.0
        self.update()

    def _on_hover_finished(self) -> None:
        if self._hover_anim is not None:
            self._hover_anim.deleteLater()
            self._hover_anim = None

    def enterEvent(self, event) -> None:  # noqa: N802
        self._animate_hover(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._animate_hover(0.0)
        super().leaveEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        self.stop_animation()
        super().hideEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 11.0, 11.0)

        bg_grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        if self.isDown():
            bg_grad.setColorAt(0.0, QColor(self._spec["bg"]))
            bg_grad.setColorAt(1.0, QColor(COLOR_WB_NEUTRAL_SURFACE))
        else:
            bg_grad.setColorAt(0.0, QColor(COLOR_WB_NEUTRAL_SURFACE))
            bg_grad.setColorAt(
                1.0,
                QColor(COLOR_WB_NEUTRAL_HOVER if self._hover_level > 0.25 else COLOR_WB_NEUTRAL_SURFACE_ALT),
            )
        painter.fillPath(path, bg_grad)

        border_color = QColor(COLOR_WB_NEUTRAL_BORDER)
        if self._hover_level > 0.05 or self.hasFocus():
            border_color = QColor(self._spec["main"])
            border_color.setAlpha(int(120 + 95 * max(self._hover_level, 0.6 if self.hasFocus() else 0.0)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(border_color, 1.0))
        painter.drawPath(path)

        # 左侧圆角几何图标徽章
        icon_rect = QRectF(12.0, rect.center().y() - 19.0, 38.0, 38.0)
        icon_path = QPainterPath()
        icon_path.addRoundedRect(icon_rect, 10.0, 10.0)
        painter.fillPath(icon_path, QColor(self._spec["bg"]))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(self._spec["border"]), 1.0))
        painter.drawPath(icon_path)
        _draw_workbench_glyph(
            painter,
            icon_rect.adjusted(7.0, 7.0, -7.0, -7.0),
            self._glyph,
            QColor(self._spec["main"]),
        )

        # 右侧轻盈引导符
        arrow_font = self.font()
        arrow_font.setPixelSize(16)
        arrow_font.setBold(True)
        painter.setFont(arrow_font)
        arrow_color = QColor(self._spec["main"] if self._hover_level > 0.35 else COLOR_WB_NEUTRAL_SUBTLE)
        painter.setPen(arrow_color)
        painter.drawText(
            QRectF(rect.right() - 22.0, 0.0, 14.0, rect.height()),
            Qt.AlignmentFlag.AlignCenter,
            "›",
        )

        # 中部标题与说明
        text_x = icon_rect.right() + 11.0
        text_w = max(24.0, rect.right() - text_x - 24.0)

        title_font = self.font()
        title_font.setPixelSize(14)
        title_font.setBold(True)
        painter.setFont(title_font)
        painter.setPen(QColor(COLOR_WB_NEUTRAL_DARK))
        title_elided = QFontMetrics(title_font).elidedText(self._title, Qt.TextElideMode.ElideRight, int(text_w))
        painter.drawText(
            QRectF(text_x, rect.top() + 13.0, text_w, 22.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            title_elided,
        )

        sub_font = self.font()
        sub_font.setPixelSize(12)
        sub_font.setBold(False)
        painter.setFont(sub_font)
        painter.setPen(QColor(COLOR_WB_NEUTRAL_MUTED))
        sub_elided = QFontMetrics(sub_font).elidedText(self._subtitle, Qt.TextElideMode.ElideRight, int(text_w))
        painter.drawText(
            QRectF(text_x, rect.top() + 37.0, text_w, 20.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            sub_elided,
        )
        painter.end()
