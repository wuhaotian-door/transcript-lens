"""双边磨砂玻璃气泡对话组件。

核心特性：
1. 辅导员提问靠右（主色调半透明磨砂玻璃）、AI 回答靠左（中性色半透明磨砂玻璃）。
2. 气泡外侧配 QPainter 自绘圆形头像：辅导员取当前账号名首字，AI 为品牌晨曦星徽渐变，
   不使用 emoji 或外部图片资源；气泡旁显示说话人与时间。
3. 严格零 ``QGraphicsOpacityEffect``：所有玻璃材质、圆角与头像均用 ``QPainter`` 自绘，
   支持外观设置中的 ``ambient_materials`` / ``breathing_motion`` 开关降级。
4. 完整保留流式「从模糊到清晰」渐显聚焦（``StreamingClarityController``）与隐藏重显
   立清、按天分组、右键复制/导出、纯文本序列化与零抖动约束。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import math
import re
from typing import Any

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
    QTextBlockFormat,
    QTextCursor,
    QTextOption,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QScrollArea,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ui.materials import (
    StreamingClarityController,
    attach_streaming_clarity,
    is_ambient_enabled,
)
from ui.tokens import (
    COLOR_AMBIENT_DAWN_GOLD,
    COLOR_AMBIENT_MIST_BLUE,
    COLOR_AMBIENT_NAVY_DEEP,
    COLOR_AMBIENT_NAVY_MID,
    COLOR_GLASS_BORDER,
    COLOR_GLASS_SURFACE,
    COLOR_GLASS_TINT,
    COLOR_INK,
    COLOR_INK_HEADING,
    COLOR_INK_MUTED,
    COLOR_INK_SUBTLE,
    COLOR_LINE,
    COLOR_PAGE_BG,
    COLOR_PRIMARY,
    COLOR_PRIMARY_BORDER,
    COLOR_PRIMARY_LIGHT,
    COLOR_PRIMARY_PRESSED,
    COLOR_SURFACE,
)

__all__ = [
    "ChatAvatarWidget",
    "ChatBubbleCard",
    "ChatBubbleRow",
    "ChatBubbleView",
    "THINKING_TEXT",
    "extract_avatar_initial",
]

_DAY_DIVIDER_RE = re.compile(r"^[—=\-\s]{2,}\s*(.+?)\s*[—=\-\s]{2,}$")
_PREFIX_WITH_TIME_RE = re.compile(r"^([^：:\n]{1,16})[（(](\d{1,2}:\d{2}(?::\d{2})?)[）)][：:](.*)$", re.DOTALL)
_PREFIX_SIMPLE_RE = re.compile(r"^(辅导员|朝夕助手|AI 助手|你)[：:](.*)$", re.DOTALL)

_AVATAR_SIZE = 34
_BUBBLE_MIN_TEXT_W = 54
_BUBBLE_MAX_TEXT_W = 820
_BUBBLE_WIDTH_RATIO = 0.70

#: 「思考中」占位：固定尺寸 + QTimer 只换文字里的圆点，**绝不触发几何变化**。
THINKING_TEXT = "思考中"
_THINKING_DOT_FRAMES = ("", "·", "··", "···")
_THINKING_LABEL_W = 86
_THINKING_LABEL_H = 22
_THINKING_INTERVAL_MS = 360


def extract_avatar_initial(name: str, fallback: str = "辅") -> str:
    """提取账号名首字用于辅导员圆形头像（中文取首字，英文转大写首字母）。"""
    cleaned = str(name or "").strip()
    for ch in cleaned:
        if ch.isalnum() or ("\u4e00" <= ch <= "\u9fff"):
            return ch.upper() if ch.isascii() else ch
    return fallback


def _short_clock() -> str:
    return datetime.now().strftime("%H:%M")


def _rounded_rect_path(rect: QRectF, tl: float, tr: float, br: float, bl: float) -> QPainterPath:
    """构造四角独立半径的平滑圆角路径（气泡定向圆角用）。"""
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    max_r = max(0.0, min(w, h) / 2.0)
    tl = max(0.0, min(tl, max_r))
    tr = max(0.0, min(tr, max_r))
    br = max(0.0, min(br, max_r))
    bl = max(0.0, min(bl, max_r))

    path = QPainterPath()
    if tl == tr == br == bl == 0.0:
        path.addRect(rect)
        return path

    path.moveTo(x + tl, y)
    path.lineTo(x + w - tr, y)
    if tr > 0:
        path.arcTo(QRectF(x + w - 2 * tr, y, 2 * tr, 2 * tr), 90.0, -90.0)
    path.lineTo(x + w, y + h - br)
    if br > 0:
        path.arcTo(QRectF(x + w - 2 * br, y + h - 2 * br, 2 * br, 2 * br), 0.0, -90.0)
    path.lineTo(x + bl, y + h)
    if bl > 0:
        path.arcTo(QRectF(x, y + h - 2 * bl, 2 * bl, 2 * bl), 270.0, -90.0)
    path.lineTo(x, y + tl)
    if tl > 0:
        path.arcTo(QRectF(x, y, 2 * tl, 2 * tl), 180.0, -90.0)
    path.closeSubpath()
    return path


# ---------------------------------------------------------------------------
# 自绘圆形头像（零 emoji、零外图、零 graphicsEffect）
# ---------------------------------------------------------------------------


class ChatAvatarWidget(QWidget):
    """QPainter 自绘圆形对话头像。

    - ``role == "user"``：品牌主色渐变圆 + 白色首字（取当前辅导员账号名首字）。
    - ``role == "assistant"``：深海晨曦渐变圆 + 霁蓝/暖金双微光 + 矢量晨曦星徽。
    """

    def __init__(
        self,
        role: str,
        user_name: str = "",
        *,
        size: int = _AVATAR_SIZE,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._role = "user" if role == "user" else "assistant"
        self._user_name = str(user_name or "").strip()
        self._glyph = extract_avatar_initial(self._user_name)
        self._size = max(24, int(size))
        self.setObjectName("ChatAvatarUser" if self._role == "user" else "ChatAvatarAi")
        self.setFixedSize(self._size, self._size)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    @property
    def role(self) -> str:
        return self._role

    @property
    def glyph(self) -> str:
        return self._glyph if self._role == "user" else "AI"

    def set_user_name(self, name: str) -> None:
        self._user_name = str(name or "").strip()
        new_glyph = extract_avatar_initial(self._user_name)
        if new_glyph != self._glyph:
            self._glyph = new_glyph
            if self._role == "user":
                self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        rect = QRectF(0.8, 0.8, self.width() - 1.6, self.height() - 1.6)
        cx, cy = rect.center().x(), rect.center().y()
        radius = min(rect.width(), rect.height()) / 2.0

        clip = QPainterPath()
        clip.addEllipse(rect)
        painter.save()
        painter.setClipPath(clip)

        if self._role == "user":
            grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
            grad.setColorAt(0.0, QColor(COLOR_PRIMARY))
            grad.setColorAt(1.0, QColor(COLOR_PRIMARY_PRESSED))
            painter.fillRect(rect, grad)

            if is_ambient_enabled():
                sheen = QRadialGradient(QPointF(rect.left() + rect.width() * 0.28, rect.top() + rect.height() * 0.22), radius * 1.1)
                sheen.setColorAt(0.0, QColor(255, 255, 255, 72))
                sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
                painter.fillRect(rect, sheen)

            font = QFont(self.font())
            font.setBold(True)
            font.setPixelSize(max(12, int(round(self._size * 0.44))))
            painter.setFont(font)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._glyph)
        else:
            grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
            grad.setColorAt(0.0, QColor(COLOR_AMBIENT_NAVY_DEEP))
            grad.setColorAt(1.0, QColor(COLOR_AMBIENT_NAVY_MID))
            painter.fillRect(rect, grad)

            if is_ambient_enabled():
                mist = QRadialGradient(QPointF(rect.left() + rect.width() * 0.22, rect.bottom() - rect.height() * 0.2), radius * 1.15)
                c_mist = QColor(COLOR_AMBIENT_MIST_BLUE)
                c_mist.setAlpha(95)
                c_mist_end = QColor(COLOR_AMBIENT_MIST_BLUE)
                c_mist_end.setAlpha(0)
                mist.setColorAt(0.0, c_mist)
                mist.setColorAt(1.0, c_mist_end)
                painter.fillRect(rect, mist)

                dawn = QRadialGradient(QPointF(rect.right() - rect.width() * 0.22, rect.top() + rect.height() * 0.22), radius * 1.05)
                c_dawn = QColor(COLOR_AMBIENT_DAWN_GOLD)
                c_dawn.setAlpha(92)
                c_dawn_end = QColor(COLOR_AMBIENT_DAWN_GOLD)
                c_dawn_end.setAlpha(0)
                dawn.setColorAt(0.0, c_dawn)
                dawn.setColorAt(1.0, c_dawn_end)
                painter.fillRect(rect, dawn)

            # 品牌矢量四芒晨曦星徽（纯几何路径，零 emoji / 零图片）
            star_r = radius * 0.50
            inner_r = star_r * 0.22
            star = QPainterPath()
            star.moveTo(cx, cy - star_r)
            star.quadTo(cx + inner_r, cy - inner_r, cx + star_r, cy)
            star.quadTo(cx + inner_r, cy + inner_r, cx, cy + star_r)
            star.quadTo(cx - inner_r, cy + inner_r, cx - star_r, cy)
            star.quadTo(cx - inner_r, cy - inner_r, cx, cy - star_r)
            star.closeSubpath()

            star_grad = QLinearGradient(QPointF(cx, cy - star_r), QPointF(cx, cy + star_r))
            star_grad.setColorAt(0.0, QColor("#FFFFFF"))
            star_grad.setColorAt(1.0, QColor(COLOR_AMBIENT_DAWN_GOLD))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(star_grad)
            painter.drawPath(star)

            # 右上角微星点
            dot_r = max(1.4, radius * 0.11)
            painter.setBrush(QColor(255, 255, 255, 225))
            painter.drawEllipse(QPointF(cx + star_r * 0.64, cy - star_r * 0.60), dot_r, dot_r)

        painter.restore()

        # 外圈 1px 柔和琉璃描边
        ring_color = QColor(255, 255, 255, 115) if self._role == "user" else QColor(148, 197, 253, 95)
        painter.setPen(QPen(ring_color, 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(rect)
        painter.end()


# ---------------------------------------------------------------------------
# 气泡内部只读文本与半透明磨砂玻璃卡片
# ---------------------------------------------------------------------------


class _BubbleTextEdit(QTextEdit):
    """气泡内部自适应高度的只读文本控件：支持选中复制与流式清晰化聚焦。"""

    context_requested = Signal(QPoint)

    def __init__(self, role: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._role = role
        self._last_w = -1
        self._last_h = -1
        self._max_text_w = 420
        self.setObjectName("ChatBubbleText")
        self.setReadOnly(True)
        self.setAcceptRichText(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.context_requested.emit)
        self.viewport().setAutoFillBackground(False)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        font = QFont(self.font())
        font.setPixelSize(14)
        self.setFont(font)
        self.document().setDefaultFont(font)

        text_color = COLOR_INK_HEADING if role == "user" else COLOR_INK
        self.setStyleSheet(
            "QTextEdit#ChatBubbleText {"
            " background: transparent;"
            " border: none;"
            " padding: 0px;"
            f" color: {text_color};"
            " font-size: 14px;"
            " selection-background-color: #BFDBFE;"
            f" selection-color: {COLOR_INK_HEADING};"
            "}"
        )

        self.document().setDocumentMargin(1.0)
        self._apply_block_format()
        self._clarity: StreamingClarityController = attach_streaming_clarity(self)

    @property
    def clarity_controller(self) -> StreamingClarityController:
        return self._clarity

    def _apply_block_format(self) -> None:
        fmt = QTextBlockFormat()
        fmt.setLineHeight(142, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        cursor = QTextCursor(self.document())
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.mergeBlockFormat(fmt)

    def set_body_text(self, text: str) -> None:
        self._clarity.reset()
        super().setPlainText(text)
        self._apply_block_format()
        self.sync_dimensions(self._max_text_w)

    def append_stream_chunk(self, chunk: str) -> None:
        if not chunk:
            return
        cursor = QTextCursor(self.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if self.document().isEmpty():
            fmt = QTextBlockFormat()
            fmt.setLineHeight(142, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
            cursor.setBlockFormat(fmt)
        start_pos = cursor.position()
        cursor.insertText(chunk)
        inserted_len = cursor.position() - start_pos
        self.sync_dimensions(self._max_text_w)
        self._clarity.mark_range(start_pos, inserted_len)

    def sync_dimensions(self, max_text_width: int) -> bool:
        """按当前文本与最大宽度约束精准同步控件尺寸，仅在真的变化时写固定尺寸。"""
        limit = max(_BUBBLE_MIN_TEXT_W, min(_BUBBLE_MAX_TEXT_W, int(max_text_width)))
        self._max_text_w = limit
        plain = self.toPlainText()
        fm = QFontMetricsF(self.font())
        lines = plain.split("\n") if plain else [""]
        widest = 0.0
        for line in lines:
            widest = max(widest, fm.horizontalAdvance(line))
        margin_pad = self.document().documentMargin() * 2.0 + 12.0
        target_w = int(math.ceil(max(float(_BUBBLE_MIN_TEXT_W), min(float(limit), widest + margin_pad))))
        self.document().setTextWidth(float(target_w))
        doc_h = int(math.ceil(self.document().size().height()))
        target_h = max(22, doc_h)

        changed = False
        if target_w != self._last_w:
            self._last_w = target_w
            self.setFixedWidth(target_w)
            changed = True
        if target_h != self._last_h:
            self._last_h = target_h
            self.setFixedHeight(target_h)
            changed = True
        if changed:
            self.updateGeometry()
            parent = self.parentWidget()
            if isinstance(parent, ChatBubbleCard):
                parent.sync_card_size()
        return changed

    def wheelEvent(self, event) -> None:  # noqa: N802 - 让滚轮交由外层滚动区处理
        event.ignore()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - 不吞回车，保留对话框级回车保护
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.ignore()
            return
        super().keyPressEvent(event)


class ChatBubbleCard(QFrame):
    """半透明磨砂玻璃气泡容器（QPainter 自绘，零 graphicsEffect）。

    - ``role == "user"``：品牌主色调半透明磨砂玻璃（靠右，右上小圆角）。
    - ``role == "assistant"``：中性色半透明磨砂玻璃（靠左，左上小圆角）。
    """

    def __init__(self, role: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._role = "user" if role == "user" else "assistant"
        self.setObjectName("ChatBubbleUser" if self._role == "user" else "ChatBubbleAi")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 9, 14, 9)
        layout.setSpacing(0)
        self.text_edit = _BubbleTextEdit(self._role, self)
        layout.addWidget(self.text_edit)

        # ★ 「思考中」占位：固定尺寸标签，QTimer 只轮换圆点文字。
        #   尺寸固定 ⇒ 动画期间行高 / 宽度 / 几何一律不变（B 单硬约束）。
        self.thinking_label = QLabel(THINKING_TEXT, self)
        self.thinking_label.setObjectName("ChatThinkingLabel")
        self.thinking_label.setFixedSize(_THINKING_LABEL_W, _THINKING_LABEL_H)
        self.thinking_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.thinking_label.setStyleSheet(
            f"QLabel#ChatThinkingLabel {{ color: {COLOR_INK_SUBTLE}; font-size: 13px;"
            " background: transparent; padding: 0px; }"
        )
        self.thinking_label.hide()
        layout.addWidget(self.thinking_label)

        self._thinking_active = False
        self._thinking_phase = 0
        self._thinking_timer = QTimer(self)
        self._thinking_timer.setInterval(_THINKING_INTERVAL_MS)
        self._thinking_timer.timeout.connect(self._advance_thinking)

    # ------------------------------------------------------------ 思考态
    @property
    def thinking_active(self) -> bool:
        return self._thinking_active

    def start_thinking(self, label: str = THINKING_TEXT) -> None:
        """开始「思考中」占位：隐藏正文区、显示固定尺寸动画标签。

        只在**开始生成**时调用一次 —— 之后定时器改的是标签文字，
        标签本身固定 86×22，所以动画不会引起任何布局/几何变化。
        """
        if self._role != "assistant":
            return
        self._thinking_active = True
        self._thinking_phase = 0
        self.thinking_label.setText(str(label or THINKING_TEXT))
        self.thinking_label.show()
        self.text_edit.hide()
        self.sync_card_size()
        if self.isVisible():
            self._thinking_timer.start()

    def stop_thinking(self) -> None:
        """停止占位动画并恢复正文区（首块 chunk / 失败 / 取消都会走到）。"""
        if not self._thinking_active:
            return
        self._thinking_active = False
        self._thinking_timer.stop()
        self.thinking_label.hide()
        self.text_edit.show()
        self.thinking_label.setText(THINKING_TEXT)
        self.sync_card_size()

    def set_thinking_running(self, running: bool) -> None:
        """外部统一暂停 / 恢复占位计时器。

        ★ 隐藏时**必须停表**：窗口最小化、切到别的标签页、对话框被遮住时，
          一个看不见的标签还在每 360ms 改字会持续触发重绘（实测隐藏 550ms
          后仍能看到文字变化）。重显时按需恢复即可，头像与几何都不受影响。
        """
        if not self._thinking_active:
            self._thinking_timer.stop()
            return
        if running:
            if not self._thinking_timer.isActive() and self.isVisible():
                self._thinking_timer.start()
        else:
            self._thinking_timer.stop()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        if self._thinking_active and not self._thinking_timer.isActive():
            self._thinking_timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._thinking_timer.stop()
        super().hideEvent(event)

    def _advance_thinking(self) -> None:
        # 防御：自己或任一祖先不可见时立刻停表，绝不在看不见的地方继续重绘。
        if not self._thinking_active or not self.isVisible():
            self._thinking_timer.stop()
            return
        self._thinking_phase = (self._thinking_phase + 1) % len(_THINKING_DOT_FRAMES)
        self.thinking_label.setText(THINKING_TEXT + _THINKING_DOT_FRAMES[self._thinking_phase])

    def sync_card_size(self) -> None:
        """同步磨砂玻璃卡片自身尺寸到内部当前可见控件 + 固定内边距。"""
        margins = self.layout().contentsMargins()
        if self._thinking_active:
            target_w = self.thinking_label.width()
            target_h = self.thinking_label.height()
        else:
            target_w = self.text_edit.width()
            target_h = self.text_edit.height()
        target_w += margins.left() + margins.right()
        target_h += margins.top() + margins.bottom()
        self.setFixedSize(max(40, target_w), max(32, target_h))
        self.updateGeometry()

    @property
    def role(self) -> str:
        return self._role

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(0.6, 0.6, self.width() - 1.2, self.height() - 1.2)
        if rect.width() <= 2.0 or rect.height() <= 2.0:
            painter.end()
            return

        if self._role == "user":
            corners = (14.0, 4.0, 14.0, 14.0)
        else:
            corners = (4.0, 14.0, 14.0, 14.0)
        path = _rounded_rect_path(rect, *corners)

        if is_ambient_enabled():
            painter.save()
            painter.setClipPath(path)

            if self._role == "user":
                # 主色调半透明磨砂玻璃底（柔和通透的晨雾蓝玻璃）
                base = QLinearGradient(rect.topLeft(), rect.bottomRight())
                base.setColorAt(0.0, QColor(222, 237, 255, 214))
                base.setColorAt(0.55, QColor(206, 228, 254, 206))
                base.setColorAt(1.0, QColor(190, 220, 253, 212))
                painter.fillRect(rect, base)

                # 右上品牌主色柔光晕
                glow = QRadialGradient(
                    QPointF(rect.right() - rect.width() * 0.16, rect.top() + rect.height() * 0.18),
                    max(rect.width(), rect.height()) * 0.85,
                )
                c_hi = QColor(COLOR_PRIMARY)
                c_hi.setAlpha(44)
                c_lo = QColor(COLOR_PRIMARY)
                c_lo.setAlpha(0)
                glow.setColorAt(0.0, c_hi)
                glow.setColorAt(1.0, c_lo)
                painter.fillRect(rect, glow)

                # 左上角磨砂白雾高光
                frost = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.top() + min(34.0, rect.height() * 0.55)))
                frost.setColorAt(0.0, QColor(255, 255, 255, 118))
                frost.setColorAt(1.0, QColor(255, 255, 255, 0))
                painter.fillRect(rect, frost)

                border_color = QColor(COLOR_PRIMARY)
                border_color.setAlpha(98)
                top_highlight = QColor(255, 255, 255, 190)
            else:
                # 中性色半透明磨砂玻璃底（柔白晨雾玻璃）
                base = QLinearGradient(rect.topLeft(), rect.bottomRight())
                base.setColorAt(0.0, QColor(255, 255, 255, 226))
                base.setColorAt(0.65, QColor(248, 251, 255, 214))
                base.setColorAt(1.0, QColor(241, 246, 252, 208))
                painter.fillRect(rect, base)

                frost = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.top() + min(34.0, rect.height() * 0.55)))
                frost.setColorAt(0.0, QColor(255, 255, 255, 150))
                frost.setColorAt(1.0, QColor(255, 255, 255, 0))
                painter.fillRect(rect, frost)

                border_color = QColor(COLOR_GLASS_BORDER)
                border_color.setAlpha(235)
                top_highlight = QColor(255, 255, 255, 232)

            # 顶部 1px 琉璃高光边
            painter.setPen(QPen(top_highlight, 1.0))
            painter.drawLine(
                QPointF(rect.left() + corners[0], rect.top() + 1.0),
                QPointF(rect.right() - corners[1], rect.top() + 1.0),
            )
            painter.restore()

            painter.setPen(QPen(border_color, 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
        else:
            fill = QColor(COLOR_PRIMARY_LIGHT) if self._role == "user" else QColor(COLOR_SURFACE)
            border = QColor(COLOR_PRIMARY_BORDER) if self._role == "user" else QColor(COLOR_LINE)
            painter.setPen(QPen(border, 1.0))
            painter.setBrush(fill)
            painter.drawPath(path)

        painter.end()


# ---------------------------------------------------------------------------
# 单条气泡行与日期分割行
# ---------------------------------------------------------------------------


@dataclass
class _EntryRecord:
    kind: str  # "day" | "message"
    role: str = ""
    speaker: str = ""
    plain_time: str = ""
    display_time: str = ""
    text: str = ""


class _DayDividerRow(QWidget):
    """按天分组的居中磨砂日期胶囊行。"""

    def __init__(self, day_label: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.day_label = str(day_label or "").strip()
        self.setObjectName("ChatDayDivider")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(28)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        w, h = self.width(), self.height()
        cy = h / 2.0

        font = QFont(self.font())
        font.setPixelSize(11)
        painter.setFont(font)
        fm = QFontMetricsF(font)
        text_w = fm.horizontalAdvance(self.day_label)
        pill_w = min(max(86.0, text_w + 26.0), max(86.0, w - 40.0))
        pill_h = 20.0
        pill_rect = QRectF((w - pill_w) / 2.0, (h - pill_h) / 2.0, pill_w, pill_h)

        # 左右细分割线
        line_pen = QPen(QColor(COLOR_GLASS_BORDER), 1.0)
        painter.setPen(line_pen)
        if pill_rect.left() > 24.0:
            painter.drawLine(QPointF(16.0, cy), QPointF(pill_rect.left() - 10.0, cy))
        if w - pill_rect.right() > 24.0:
            painter.drawLine(QPointF(pill_rect.right() + 10.0, cy), QPointF(w - 16.0, cy))

        # 磨砂日期胶囊
        painter.setPen(QPen(QColor(COLOR_GLASS_BORDER), 1.0))
        painter.setBrush(QColor(255, 255, 255, 198) if is_ambient_enabled() else QColor(COLOR_SURFACE))
        painter.drawRoundedRect(pill_rect, 10.0, 10.0)

        painter.setPen(QColor(COLOR_INK_MUTED))
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, self.day_label)
        painter.end()


class ChatBubbleRow(QWidget):
    """单条左右双边气泡消息行：外侧圆形头像 + 说话人/时间 + 磨砂玻璃气泡。"""

    def __init__(
        self,
        role: str,
        speaker: str,
        display_time: str,
        user_name: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._role = "user" if role == "user" else "assistant"
        self.speaker = speaker
        self.display_time = display_time
        self.setObjectName("ChatBubbleRowUser" if self._role == "user" else "ChatBubbleRowAi")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        row = QHBoxLayout(self)
        row.setContentsMargins(6, 2, 6, 2)
        row.setSpacing(10)

        self.avatar = ChatAvatarWidget(self._role, user_name=user_name, parent=self)
        self.bubble = ChatBubbleCard(self._role, self)

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)

        self.meta_label = QLabel(self._format_meta(speaker, display_time, user_name))
        self.meta_label.setObjectName("ChatBubbleMeta")
        self.meta_label.setStyleSheet(
            f"QLabel#ChatBubbleMeta {{ color: {COLOR_INK_SUBTLE}; font-size: 11px; background: transparent; }}"
        )

        if self._role == "user":
            self.meta_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            col.addWidget(self.meta_label, 0, Qt.AlignmentFlag.AlignRight)
            col.addWidget(self.bubble, 0, Qt.AlignmentFlag.AlignRight)
            row.addStretch(1)
            row.addLayout(col, 0)
            row.addWidget(self.avatar, 0, Qt.AlignmentFlag.AlignTop)
        else:
            self.meta_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            col.addWidget(self.meta_label, 0, Qt.AlignmentFlag.AlignLeft)
            col.addWidget(self.bubble, 0, Qt.AlignmentFlag.AlignLeft)
            row.addWidget(self.avatar, 0, Qt.AlignmentFlag.AlignTop)
            row.addLayout(col, 0)
            row.addStretch(1)

    @property
    def role(self) -> str:
        return self._role

    @property
    def text_edit(self) -> _BubbleTextEdit:
        return self.bubble.text_edit

    def _format_meta(self, speaker: str, display_time: str, user_name: str = "") -> str:
        name = str(speaker or "").strip()
        clock = str(display_time or "").strip()
        if self._role == "user":
            shown_name = str(user_name or "").strip() or name or "辅导员"
            if clock and shown_name:
                return f"{clock} · {shown_name}"
            return clock or shown_name
        shown_ai = "朝夕助手" if name in ("", "你") else name
        if shown_ai and clock:
            return f"{shown_ai} · {clock}"
        return shown_ai or clock

    def update_user_name(self, user_name: str) -> None:
        if self._role == "user":
            self.avatar.set_user_name(user_name)
            self.meta_label.setText(self._format_meta(self.speaker, self.display_time, user_name))

    def sync_width(self, max_text_width: int) -> None:
        self.bubble.text_edit.sync_dimensions(max_text_width)


# ---------------------------------------------------------------------------
# 统一流式聚焦代理（兼容 StreamingClarityController 契约）
# ---------------------------------------------------------------------------


class _BubbleClarityProxy:
    """将对话区内所有流式气泡的 ``StreamingClarityController`` 聚合为单一管理入口。"""

    def __init__(self, view: ChatBubbleView) -> None:
        self._view = view
        self._allow_offscreen = False
        self._active: StreamingClarityController | None = None

    def bind_active(self, controller: StreamingClarityController | None) -> None:
        self._active = controller
        if controller is not None:
            controller.allow_offscreen = self._allow_offscreen

    @property
    def allow_offscreen(self) -> bool:
        return self._allow_offscreen

    @allow_offscreen.setter
    def allow_offscreen(self, value: bool) -> None:
        self._allow_offscreen = bool(value)
        for row in self._view.bubble_rows():
            row.text_edit.clarity_controller.allow_offscreen = self._allow_offscreen

    @property
    def active_span_count(self) -> int:
        return sum(row.text_edit.clarity_controller.active_span_count for row in self._view.bubble_rows())

    @property
    def is_running(self) -> bool:
        return any(row.text_edit.clarity_controller.is_running for row in self._view.bubble_rows())

    def finish(self) -> None:
        for row in self._view.bubble_rows():
            row.text_edit.clarity_controller.finish()

    def reset(self) -> None:
        for row in self._view.bubble_rows():
            row.text_edit.clarity_controller.reset()
        self._active = None

    def step_for_test(self, delta_ms: float) -> int:
        remaining = 0
        for row in self._view.bubble_rows():
            ctrl = row.text_edit.clarity_controller
            if ctrl.active_span_count > 0 or ctrl.is_running:
                remaining += ctrl.step_for_test(delta_ms)
        return remaining


# ---------------------------------------------------------------------------
# 兼容光标空壳（仅用于兼容旧 moveCursor(End) 滚到底调用）
# ---------------------------------------------------------------------------


class _CompatCursor:
    MoveOperation = QTextCursor.MoveOperation


# ---------------------------------------------------------------------------
# 对话画布与双边气泡总容器
# ---------------------------------------------------------------------------


class _BubbleCanvas(QWidget):
    """滚动区内部画布：提供轻柔的晨雾渐变底，让前景半透明磨砂玻璃气泡显现质感。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ChatBubbleCanvas")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAutoFillBackground(False)


class ChatBubbleView(QScrollArea):
    """左右双边半透明磨砂玻璃气泡对话视图。

    完全兼容原有 ``ProfileDocument(conversation=True)`` 的核心方法与信号：
    - ``textChanged`` / ``toPlainText()`` / ``clear()`` / ``isReadOnly()``
    - ``append_entry()`` / ``stream_chunk()`` / ``finish_stream()`` / ``reset_stream_clarity()``
    - ``clarity_controller`` / ``createStandardContextMenu()`` / ``setPlaceholderText()``
    """

    textChanged = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        user_name: str = "",
        default_assistant_name: str = "朝夕助手",
    ) -> None:
        super().__init__(parent)
        self._user_name = str(user_name or "").strip()
        self._default_assistant_name = str(default_assistant_name or "朝夕助手").strip()
        self._placeholder_text = ""
        self._entries: list[_EntryRecord] = []
        self._rows: list[ChatBubbleRow] = []
        self._dividers: list[_DayDividerRow] = []
        self._stream_row: ChatBubbleRow | None = None
        self._stream_record: _EntryRecord | None = None
        self._thinking_row: ChatBubbleRow | None = None
        self._thinking_record: _EntryRecord | None = None
        self._context_source: _BubbleTextEdit | None = None
        self._clarity_proxy = _BubbleClarityProxy(self)
        self._scroll_pending = False
        self._stick_bottom = True

        self.setObjectName("ChatBubbleView")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # 始终预留细滚动条槽位（无溢出时透明不可见），避免流式增长撑出滚动条瞬间挤压 viewport 宽度导致已有气泡横向抖动
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.viewport().setAutoFillBackground(False)

        self._canvas = _BubbleCanvas(self)
        self._layout = QVBoxLayout(self._canvas)
        self._layout.setContentsMargins(14, 14, 14, 16)
        self._layout.setSpacing(12)

        self._placeholder = QLabel("")
        self._placeholder.setObjectName("ChatBubblePlaceholder")
        self._placeholder.setWordWrap(True)
        self._placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._placeholder.setStyleSheet(
            f"QLabel#ChatBubblePlaceholder {{ color: {COLOR_INK_SUBTLE}; font-size: 13px;"
            " background: transparent; padding: 36px 28px; }"
        )
        self._layout.addWidget(self._placeholder)
        self._layout.addStretch(1)

        self.setWidget(self._canvas)
        vbar = self.verticalScrollBar()
        if vbar is not None:
            vbar.setStyleSheet(
                "QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }"
                "QScrollBar::handle:vertical { background: #CBD5E1; border-radius: 5px; min-height: 28px; }"
                "QScrollBar::handle:vertical:hover { background: #94A3B8; }"
                "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }"
                "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }"
            )
            vbar.rangeChanged.connect(self._on_scroll_range_changed)
            vbar.valueChanged.connect(self._on_scroll_value_changed)
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setSingleShot(True)
        self._scroll_timer.setInterval(0)
        self._scroll_timer.timeout.connect(self._flush_scroll_bottom)
        self._sync_placeholder()

    # ------------------------------------------------------------ 属性与兼容接口
    @property
    def clarity_controller(self) -> _BubbleClarityProxy:
        return self._clarity_proxy

    def isReadOnly(self) -> bool:  # noqa: N802 - 兼容 QTextEdit 契约
        return True

    def setReadOnly(self, _readonly: bool) -> None:  # noqa: N802 - 兼容 QTextEdit 契约
        return None

    def setPlaceholderText(self, text: str) -> None:  # noqa: N802 - 兼容 QTextEdit 契约
        self._placeholder_text = str(text or "")
        self._placeholder.setText(self._placeholder_text)
        self._sync_placeholder()

    def placeholderText(self) -> str:  # noqa: N802 - 兼容 QTextEdit 契约
        return self._placeholder_text

    def set_user_name(self, name: str) -> None:
        """更新当前辅导员账号名，刷新右侧圆形头像首字与元信息。"""
        self._user_name = str(name or "").strip()
        for row in self._rows:
            if row.role == "user":
                row.update_user_name(self._user_name)

    def bubble_rows(self) -> list[ChatBubbleRow]:
        return list(self._rows)

    def day_dividers(self) -> list[str]:
        return [d.day_label for d in self._dividers]

    def textCursor(self) -> _CompatCursor:  # noqa: N802 - 兼容旧滚底写法
        return _CompatCursor()

    def moveCursor(self, *_args: Any, **_kwargs: Any) -> None:  # noqa: N802 - 兼容旧滚底写法
        self.scroll_to_bottom()

    def _sync_placeholder(self) -> None:
        has_items = bool(self._entries)
        self._placeholder.setVisible((not has_items) and bool(self._placeholder_text))

    def _max_bubble_text_width(self) -> int:
        vp = self.viewport()
        vp_w = vp.width() if vp is not None and vp.width() > 0 else max(420, self.width())
        # 扣除左右内边距 + 头像宽 + 间距 + 气泡左右内边距
        usable = max(180, vp_w - 28 - _AVATAR_SIZE - 10 - 28)
        target = int(usable * _BUBBLE_WIDTH_RATIO)
        return max(140, min(_BUBBLE_MAX_TEXT_W, target))

    def _insert_widget(self, widget: QWidget) -> None:
        # 最后一个元素始终是底部 stretch
        insert_pos = max(0, self._layout.count() - 1)
        self._layout.insertWidget(insert_pos, widget)
        if self.isVisible():
            widget.show()

    # ------------------------------------------------------------ 消息与流式写入
    def clear(self) -> None:
        self._clarity_proxy.reset()
        if self._thinking_row is not None:
            self._thinking_row.bubble.stop_thinking()
        self._stream_row = None
        self._stream_record = None
        self._thinking_row = None
        self._thinking_record = None
        self._context_source = None
        self._entries.clear()
        for row in self._rows:
            self._layout.removeWidget(row)
            row.hide()
            row.deleteLater()
        self._rows.clear()
        for div in self._dividers:
            self._layout.removeWidget(div)
            div.hide()
            div.deleteLater()
        self._dividers.clear()
        self._sync_placeholder()
        self.textChanged.emit()

    def append_day_divider(self, day_label: str) -> _DayDividerRow:
        clean = str(day_label or "").strip()
        row = _DayDividerRow(clean, self._canvas)
        self._dividers.append(row)
        self._entries.append(_EntryRecord(kind="day", text=clean))
        self._insert_widget(row)
        self._sync_placeholder()
        self._schedule_scroll_bottom()
        self.textChanged.emit()
        return row

    def append_message(
        self,
        role: str,
        text: str,
        *,
        speaker: str = "",
        time_text: str = "",
        plain_time: str | None = None,
    ) -> ChatBubbleRow:
        norm_role = "user" if role == "user" else "assistant"
        resolved_speaker = str(speaker or "").strip()
        if not resolved_speaker:
            resolved_speaker = "辅导员" if norm_role == "user" else self._default_assistant_name
        display_clock = str(time_text or "").strip() or _short_clock()
        saved_plain_time = (str(time_text or "").strip() if plain_time is None else str(plain_time or "").strip())
        body = str(text or "")

        row = ChatBubbleRow(
            norm_role,
            speaker=resolved_speaker,
            display_time=display_clock,
            user_name=self._user_name,
            parent=self._canvas,
        )
        row.text_edit.context_requested.connect(
            lambda pos, ed=row.text_edit: self._forward_bubble_context_menu(ed, pos)
        )
        row.text_edit.clarity_controller.allow_offscreen = self._clarity_proxy.allow_offscreen
        row.text_edit.set_body_text(body)
        row.sync_width(self._max_bubble_text_width())

        record = _EntryRecord(
            kind="message",
            role=norm_role,
            speaker=resolved_speaker,
            plain_time=saved_plain_time,
            display_time=display_clock,
            text=body,
        )
        self._rows.append(row)
        self._entries.append(record)
        self._insert_widget(row)
        self._sync_placeholder()
        self._schedule_scroll_bottom()
        self.textChanged.emit()
        return row

    def append_entry(
        self,
        text: str,
        tone: str = "",
        *,
        time_text: str = "",
        speaker: str = "",
    ) -> QWidget:
        """兼容旧 ``ProfileDocument.append_entry`` 调用。"""
        raw = str(text or "")
        if not tone:
            day_match = _DAY_DIVIDER_RE.match(raw.strip())
            if day_match:
                return self.append_day_divider(day_match.group(1).strip())

        parsed_speaker = speaker
        parsed_time = time_text
        parsed_body = raw
        plain_time = time_text

        m_time = _PREFIX_WITH_TIME_RE.match(raw)
        if m_time:
            parsed_speaker = parsed_speaker or m_time.group(1).strip()
            parsed_time = parsed_time or m_time.group(2).strip()
            plain_time = m_time.group(2).strip()
            parsed_body = m_time.group(3)
        else:
            m_simple = _PREFIX_SIMPLE_RE.match(raw)
            if m_simple:
                parsed_speaker = parsed_speaker or m_simple.group(1).strip()
                parsed_body = m_simple.group(2)
                plain_time = ""

        role = "assistant" if tone == "assistant" else ("user" if tone == "user" else (
            "assistant" if parsed_speaker in ("朝夕助手", "AI 助手", "你") else "user"
        ))
        return self.append_message(
            role,
            parsed_body,
            speaker=parsed_speaker,
            time_text=parsed_time,
            plain_time=plain_time,
        )

    # ------------------------------------------------------------ 思考占位
    @property
    def thinking_row(self) -> ChatBubbleRow | None:
        """当前「思考中」占位行；没有则为 ``None``（测试与状态判断用）。"""
        return self._thinking_row

    def begin_thinking(self, *, speaker: str = "", time_text: str = "") -> ChatBubbleRow:
        """**开始生成前**立即插入 AI 气泡 + 头像，并显示「思考中」占位。

        ★ 为什么要提前插入：模型加载 / 首 token 之前可能等好几秒。
          只在第一块 chunk 到达时才建气泡的话，这段时间界面上**完全没有反馈**
          （human #322 的现场）。现在头像和气泡先出现，用户知道 AI 已经在想。
        """
        if self._thinking_row is not None:
            return self._thinking_row
        resolved_speaker = str(speaker or "").strip() or self._default_assistant_name
        display_clock = str(time_text or "").strip() or _short_clock()
        row = ChatBubbleRow(
            "assistant",
            speaker=resolved_speaker,
            display_time=display_clock,
            user_name=self._user_name,
            parent=self._canvas,
        )
        row.text_edit.context_requested.connect(
            lambda pos, ed=row.text_edit: self._forward_bubble_context_menu(ed, pos)
        )
        row.text_edit.clarity_controller.allow_offscreen = self._clarity_proxy.allow_offscreen
        row.sync_width(self._max_bubble_text_width())
        row.bubble.start_thinking()

        record = _EntryRecord(
            kind="message",
            role="assistant",
            speaker=resolved_speaker,
            plain_time="",
            display_time=display_clock,
            text="",
        )
        self._rows.append(row)
        self._entries.append(record)
        self._thinking_row = row
        self._thinking_record = record
        self._insert_widget(row)
        self._sync_placeholder()
        self._schedule_scroll_bottom()
        self.textChanged.emit()
        return row

    def fail_thinking(self, message: str = "") -> None:
        """生成失败：把占位改成中文失败提示（不再留「思考中」）。"""
        row = self._thinking_row
        if row is None:
            return
        record = self._thinking_record
        self._thinking_row = None
        self._thinking_record = None
        row.bubble.stop_thinking()
        text = str(message or "").strip() or "这次生成没有成功，可以再试一次。"
        row.text_edit.set_body_text(text)
        row.sync_width(self._max_bubble_text_width())
        if record is not None:
            record.text = text
            record.plain_time = _short_clock()
        self._schedule_scroll_bottom()
        self.textChanged.emit()

    def cancel_thinking(self) -> None:
        """取消/无输出：整行移除，绝不把「思考中」留在界面上。"""
        row = self._thinking_row
        record = self._thinking_record
        self._thinking_row = None
        self._thinking_record = None
        if row is None:
            return
        row.bubble.stop_thinking()
        if row in self._rows:
            self._rows.remove(row)
        if record is not None and record in self._entries:
            self._entries.remove(record)
        self._layout.removeWidget(row)
        row.hide()
        row.deleteLater()
        self._sync_placeholder()
        self._schedule_scroll_bottom()
        self.textChanged.emit()

    def stream_chunk(
        self,
        text: str,
        *,
        start_entry: bool = False,
        prefix: str = "",
        tone: str = "assistant",
        time_text: str = "",
    ) -> None:
        """流式向当前 AI 气泡逐块追加文本，驱动从模糊到清晰聚焦并自动滚到底部。"""
        if not text:
            return
        if self._thinking_row is not None and (start_entry or self._stream_row is None):
            # ★ 首块 chunk 接管「思考中」占位：同一个气泡 / 同一个头像，
            #   停掉占位动画、清空占位、接着流式写入 —— 不新增第二行。
            row = self._thinking_row
            record = self._thinking_record
            self._thinking_row = None
            self._thinking_record = None
            row.bubble.stop_thinking()
            if record is None:
                record = _EntryRecord(
                    kind="message",
                    role=row.role,
                    speaker=row.speaker,
                    plain_time="",
                    display_time=row.display_time,
                    text="",
                )
                self._entries.append(record)
            self._stream_row = row
            self._stream_record = record
            self._clarity_proxy.bind_active(row.text_edit.clarity_controller)
        elif start_entry or self._stream_row is None or self._stream_record is None:
            role = "user" if tone == "user" else "assistant"
            speaker = prefix.rstrip("：:").strip()
            if not speaker:
                speaker = "辅导员" if role == "user" else self._default_assistant_name
            display_clock = str(time_text or "").strip() or _short_clock()
            row = ChatBubbleRow(
                role,
                speaker=speaker,
                display_time=display_clock,
                user_name=self._user_name,
                parent=self._canvas,
            )
            row.text_edit.context_requested.connect(
                lambda pos, ed=row.text_edit: self._forward_bubble_context_menu(ed, pos)
            )
            row.text_edit.clarity_controller.allow_offscreen = self._clarity_proxy.allow_offscreen
            row.sync_width(self._max_bubble_text_width())
            record = _EntryRecord(
                kind="message",
                role=role,
                speaker=speaker,
                plain_time="",
                display_time=display_clock,
                text="",
            )
            self._rows.append(row)
            self._entries.append(record)
            self._stream_row = row
            self._stream_record = record
            self._insert_widget(row)
            self._sync_placeholder()
            self._clarity_proxy.bind_active(row.text_edit.clarity_controller)

        self._stream_record.text += text
        self._stream_row.text_edit.append_stream_chunk(text)
        self._schedule_scroll_bottom()
        self.textChanged.emit()

    def replace_stream_text(self, text: str) -> None:
        """用清洗后的**累计文本**重建当前流式气泡。

        ★ 为什么需要：跨分片复述清洗是在累计原文上做的。一旦发现模型把
          用户问题重复了一遍，清洗结果会比已经显示的内容**短**（截断），
          此时不能继续 append，只能整段替换。正常流式（清洗结果是已显示
          文本的前缀延伸）仍然走 :meth:`stream_chunk` 的逐块追加路径。
        """
        row = self._stream_row
        if row is None:
            return
        body = str(text or "")
        if self._stream_record is not None:
            self._stream_record.text = body
        row.text_edit.set_body_text(body)
        row.sync_width(self._max_bubble_text_width())
        self._schedule_scroll_bottom()
        self.textChanged.emit()

    def finish_stream(self) -> None:
        """流式输出结束：等待最后一段聚焦自然收敛，解除活跃流式绑定。

        如果一次 chunk 都没到（模型返回空），顺手把「思考中」占位移除 ——
        绝不留一个永远在思考的气泡。
        """
        if self._thinking_row is not None and self._stream_row is None:
            self.cancel_thinking()
        self._clarity_proxy.finish()
        self._stream_row = None
        self._stream_record = None
        self._schedule_scroll_bottom()

    def reset_stream_clarity(self) -> None:
        """立即重置所有流式模糊过渡，文字立刻落到清晰态。"""
        self._clarity_proxy.reset()

    def toPlainText(self) -> str:  # noqa: N802 - 兼容 QTextEdit 契约
        lines: list[str] = []
        for item in self._entries:
            if item.kind == "day":
                lines.append(f"—— {item.text} ——")
            else:
                stamp = f"（{item.plain_time}）" if item.plain_time else ""
                lines.append(f"{item.speaker}{stamp}：{item.text}")
        return "\n".join(lines)

    # ------------------------------------------------------------ 滚动与自适应
    def scroll_to_bottom(self) -> None:
        self._stick_bottom = True
        self._flush_scroll_bottom()
        self._schedule_scroll_bottom()

    def _schedule_scroll_bottom(self) -> None:
        self._stick_bottom = True
        if not self._scroll_pending:
            self._scroll_pending = True
            self._scroll_timer.start()

    def _flush_scroll_bottom(self) -> None:
        self._scroll_pending = False
        if not self._stick_bottom:
            return
        vbar = self.verticalScrollBar()
        if vbar is not None:
            vbar.setValue(vbar.maximum())

    def _on_scroll_range_changed(self, _minimum: int, maximum: int) -> None:
        if self._stick_bottom:
            vbar = self.verticalScrollBar()
            if vbar is not None and vbar.value() != maximum:
                vbar.setValue(maximum)

    def _on_scroll_value_changed(self, value: int) -> None:
        vbar = self.verticalScrollBar()
        if vbar is None or self._scroll_pending:
            return
        if vbar.maximum() > 0:
            self._stick_bottom = (vbar.maximum() - value) <= 24

    def _relayout_bubbles(self) -> None:
        max_w = self._max_bubble_text_width()
        for row in self._rows:
            row.sync_width(max_w)

    # ------------------------------------------------------------ 右键菜单
    def _forward_bubble_context_menu(self, editor: _BubbleTextEdit, pos: QPoint) -> None:
        self._context_source = editor
        vp_pos = editor.mapTo(self.viewport(), pos)
        if self.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu:
            self.customContextMenuRequested.emit(vp_pos)
        else:
            menu = self.createStandardContextMenu()
            menu.exec(self.viewport().mapToGlobal(vp_pos))

    def createStandardContextMenu(self) -> QMenu:  # noqa: N802 - 兼容 QTextEdit 契约
        menu = QMenu(self)
        source = self._context_source
        has_sel = False
        if source is not None:
            try:
                has_sel = source.textCursor().hasSelection()
            except RuntimeError:
                source = None
                self._context_source = None

        copy_sel = menu.addAction(
            "复制选中内容",
            lambda: source.copy() if source is not None else None,
        )
        copy_sel.setEnabled(has_sel)

        copy_all = menu.addAction("复制全部谈话", self._copy_all_text)
        copy_all.setEnabled(bool(self._entries))
        return menu

    def _copy_all_text(self) -> None:
        text = self.toPlainText()
        if text:
            QApplication.clipboard().setText(text)

    # ------------------------------------------------------------ 绘制与事件
    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.5, 0.5, self.viewport().width() - 1.0, self.viewport().height() - 1.0)
        if rect.width() > 2.0 and rect.height() > 2.0:
            path = _rounded_rect_path(rect, 10.0, 10.0, 10.0, 10.0)
            if is_ambient_enabled():
                painter.save()
                painter.setClipPath(path)
                bg = QLinearGradient(rect.topLeft(), rect.bottomRight())
                bg.setColorAt(0.0, QColor(COLOR_GLASS_SURFACE))
                bg.setColorAt(0.5, QColor(COLOR_GLASS_TINT))
                bg.setColorAt(1.0, QColor(COLOR_PAGE_BG))
                painter.fillRect(rect, bg)

                # 极轻柔的晨雾背景光斑，衬托前景磨砂玻璃气泡的通透层次
                left_glow = QRadialGradient(
                    QPointF(rect.left() + rect.width() * 0.14, rect.top() + rect.height() * 0.18),
                    max(140.0, rect.width() * 0.42),
                )
                c_l = QColor(COLOR_AMBIENT_MIST_BLUE)
                c_l.setAlpha(24)
                c_l0 = QColor(COLOR_AMBIENT_MIST_BLUE)
                c_l0.setAlpha(0)
                left_glow.setColorAt(0.0, c_l)
                left_glow.setColorAt(1.0, c_l0)
                painter.fillRect(rect, left_glow)

                right_glow = QRadialGradient(
                    QPointF(rect.right() - rect.width() * 0.14, rect.bottom() - rect.height() * 0.16),
                    max(140.0, rect.width() * 0.40),
                )
                c_r = QColor(COLOR_AMBIENT_DAWN_GOLD)
                c_r.setAlpha(20)
                c_r0 = QColor(COLOR_AMBIENT_DAWN_GOLD)
                c_r0.setAlpha(0)
                right_glow.setColorAt(0.0, c_r)
                right_glow.setColorAt(1.0, c_r0)
                painter.fillRect(rect, right_glow)
                painter.restore()

                painter.setPen(QPen(QColor(COLOR_GLASS_BORDER), 1.0))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(path)
            else:
                painter.setPen(QPen(QColor(COLOR_LINE), 1.0))
                painter.setBrush(QColor(COLOR_GLASS_SURFACE))
                painter.drawPath(path)
        painter.end()
        super().paintEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._relayout_bubbles()

    def hideEvent(self, event) -> None:  # noqa: N802 - 隐藏时立即收敛流式聚焦
        self._clarity_proxy.reset()
        for row in self._rows:
            row.bubble.set_thinking_running(False)
        super().hideEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802 - 重显时确保已到文本处于清晰态
        self._clarity_proxy.reset()
        super().showEvent(event)
        for row in self._rows:
            row.bubble.set_thinking_running(True)
        self._relayout_bubbles()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - 回车透传给父对话框做保护
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.ignore()
            return
        super().keyPressEvent(event)
