"""侧写正文和谈话共用的阅读样式。内容仍按原格式复制和保存。"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextOption
from PySide6.QtWidgets import QFrame, QScrollArea, QTextEdit, QWidget

from ui.materials import StreamingClarityController, attach_streaming_clarity


def profile_scroll(content: QWidget) -> QScrollArea:
    scroll = QScrollArea()
    scroll.setObjectName("ProfileScroll")
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setWidget(content)
    return scroll


class ProfileDocument(QTextEdit):
    def __init__(self, parent: QWidget | None = None, *, conversation: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName("ProfileConversation" if conversation else "ProfileDocument")
        self.setAcceptRichText(False)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(16)
        self._clarity: StreamingClarityController = attach_streaming_clarity(self)
        self._space_paragraphs()

    @property
    def clarity_controller(self) -> StreamingClarityController:
        """返回流式输出「从模糊到清晰」渐显控制器。"""
        return self._clarity

    @staticmethod
    def _paragraph(tone: str = "") -> QTextBlockFormat:
        fmt = QTextBlockFormat()
        fmt.setLineHeight(150, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        fmt.setBottomMargin(6)
        if tone == "user":
            fmt.setBackground(QColor("#EAF3FE"))
            fmt.setLeftMargin(16)
        elif tone == "assistant":
            fmt.setBackground(QColor("#F2F9F7"))
            fmt.setRightMargin(16)
        if tone in {"user", "assistant"}:
            fmt.setTextIndent(8)
            fmt.setTopMargin(8)
            fmt.setBottomMargin(12)
        return fmt

    def _space_paragraphs(self) -> None:
        cursor = QTextCursor(self.document())
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.mergeBlockFormat(self._paragraph())
        emphasis = QTextCharFormat()
        emphasis.setFontWeight(QFont.Weight.DemiBold)
        emphasis.setForeground(QColor("#264F88"))
        block = self.document().begin()
        while block.isValid():
            text = block.text()
            marker_end = text.find("】", 1, 24) if text.startswith("【") else -1
            if marker_end > 0:
                cursor.setPosition(block.position())
                cursor.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor,
                                    marker_end + 1)
                cursor.mergeCharFormat(emphasis)
            block = block.next()

    def setPlainText(self, text: str) -> None:  # noqa: N802 - Qt API
        self._clarity.reset()
        super().setPlainText(text)
        self._space_paragraphs()

    def clear(self) -> None:
        self._clarity.reset()
        super().clear()
        self._space_paragraphs()

    def append_entry(self, text: str, tone: str = "") -> None:
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        fmt = self._paragraph(tone)
        if not self.document().isEmpty():
            cursor.insertBlock(fmt)
        else:
            cursor.setBlockFormat(fmt)
        cursor.insertText(text)
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def stream_chunk(
        self,
        text: str,
        *,
        start_entry: bool = False,
        prefix: str = "",
        tone: str = "assistant",
    ) -> None:
        """流式追加一段 AI 输出，并触发从模糊到清晰的渐显聚焦效果。"""
        if not text:
            return
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if start_entry:
            fmt = self._paragraph(tone)
            if not self.document().isEmpty():
                cursor.insertBlock(fmt)
            else:
                cursor.setBlockFormat(fmt)
            if prefix:
                cursor.insertText(prefix)
        start_pos = cursor.position()
        cursor.insertText(text)
        inserted_len = cursor.position() - start_pos
        self.setTextCursor(cursor)
        self.ensureCursorVisible()
        self._clarity.mark_range(start_pos, inserted_len)

    def finish_stream(self) -> None:
        """流式生成完成，等待末尾片段自然完成清晰聚焦。"""
        self._clarity.finish()

    def reset_stream_clarity(self) -> None:
        """立即重置所有流式聚焦状态。"""
        self._clarity.reset()
