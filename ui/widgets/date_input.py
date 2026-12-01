"""日期输入控件主题辅助：晨雾下拉箭头 + 弹出日历主题。

本模块**零数据访问、零网络**，只做控件样式：

* ``ThemedDateEdit`` / ``ThemedDateTimeEdit`` 右侧下拉区由 QSS 清成透明，
  箭头由 :class:`_CalendarArrowPaint` 自绘 —— Qt 原生按钮带立体边
  （右边 / 下边多一圈深灰直角），而 QSS 的 border 三角在日期控件上会
  渲染成实心方块，两条路都走不通（150% DPI 实测）。
* ``style_calendar_popup`` 补 QSS 管不到的弹出日历三处：导航左右箭头、
  星期表头与周末颜色、「今天」格子的淡蓝底。

★ 单一真源：学生资料页（birth_date）、党员发展页（party_since）、
  谈话记录（QDateTimeEdit）与知识库文档日期共用本模块，
  不要在页面里各写一份（改一处漏一处）。

★ ``CALENDAR_ARROW_WIDTH`` 必须与 ``ui/styles.qss`` 里
  ``QDateEdit::drop-down`` 的 ``width`` 保持一致。
"""

from __future__ import annotations

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QTextCharFormat
from PySide6.QtWidgets import QDateEdit, QDateTimeEdit, QToolButton

from ui.tokens import (
    COLOR_PRIMARY_LIGHT,
    COLOR_PRIMARY_PRESSED,
    COLOR_WB_NEUTRAL_MUTED,
    COLOR_WB_PRIMARY_DARK,
)

__all__ = [
    "CALENDAR_ARROW_WIDTH",
    "ThemedDateEdit",
    "ThemedDateTimeEdit",
    "style_calendar_popup",
]

#: 下拉区宽度（与 ui/styles.qss 的 QDateEdit::drop-down width 一致）。
CALENDAR_ARROW_WIDTH = 24

#: 箭头颜色：与 QSS 里 QSpinBox 的三角同色，禁用态用浅一档的中性色。
_ARROW_COLOR = "#475569"
_ARROW_DISABLED_COLOR = "#94A3B8"

_CHEVRON_HALF_WIDTH = 4.0
_CHEVRON_HALF_HEIGHT = 2.5
_CHEVRON_PEN_WIDTH = 1.6


class _CalendarArrowPaint:
    """在日期控件右侧下拉区自绘晨雾箭头。

    QSS 的 ``::drop-down`` 规则把系统立体按钮清空后，Qt 不再绘制箭头；
    QSS 的 ``border`` 三角画法在 QDateEdit 上会渲染成实心方块（实测）。
    所以在 ``paintEvent`` 之后用 QPainter 画一条折线，DPI 无关。
    """

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt 虚函数命名
        super().paintEvent(event)
        if not self.calendarPopup():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        color = _ARROW_COLOR if self.isEnabled() else _ARROW_DISABLED_COLOR
        pen = QPen(QColor(color), _CHEVRON_PEN_WIDTH)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        center_x = self.width() - CALENDAR_ARROW_WIDTH / 2
        center_y = self.height() / 2
        chevron = QPainterPath()
        chevron.moveTo(center_x - _CHEVRON_HALF_WIDTH, center_y - _CHEVRON_HALF_HEIGHT)
        chevron.lineTo(center_x, center_y + _CHEVRON_HALF_HEIGHT)
        chevron.lineTo(center_x + _CHEVRON_HALF_WIDTH, center_y - _CHEVRON_HALF_HEIGHT)
        painter.drawPath(chevron)
        painter.end()


class ThemedDateEdit(_CalendarArrowPaint, QDateEdit):
    """QDateEdit：日历弹出恒开，右侧下拉箭头走晨雾主题。"""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.setCalendarPopup(True)


class ThemedDateTimeEdit(_CalendarArrowPaint, QDateTimeEdit):
    """QDateTimeEdit：同上，供「谈话记录」这类日期 + 时间输入使用。"""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.setCalendarPopup(True)


def style_calendar_popup(edit) -> None:
    """给 ``QDateEdit`` / ``QDateTimeEdit`` 的弹出日历补主题色。"""
    calendar = edit.calendarWidget()
    if calendar is None:
        return
    # 导航左右箭头默认是系统灰绿圆图标，和晨雾主题冲突：换成主色文字箭头。
    for object_name, glyph in (("qt_calendar_prevmonth", "‹"), ("qt_calendar_nextmonth", "›")):
        nav = calendar.findChild(QToolButton, object_name)
        if nav is not None:
            nav.setIcon(QIcon())
            nav.setText(glyph)
    header_format = QTextCharFormat()
    header_format.setForeground(QColor(COLOR_WB_NEUTRAL_MUTED))
    header_format.setFontWeight(QFont.Weight.DemiBold)
    calendar.setHeaderTextFormat(header_format)
    # 周末原本是系统红字，改成品牌蓝，和晨雾主题一致（表头与日期格同时生效）。
    weekend_format = QTextCharFormat()
    weekend_format.setForeground(QColor(COLOR_PRIMARY_PRESSED))
    for weekday in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday):
        calendar.setWeekdayTextFormat(weekday, weekend_format)
    today_format = QTextCharFormat()
    today_format.setBackground(QColor(COLOR_PRIMARY_LIGHT))
    today_format.setForeground(QColor(COLOR_WB_PRIMARY_DARK))
    today_format.setFontWeight(QFont.Weight.DemiBold)
    calendar.setDateTextFormat(QDate.currentDate(), today_format)
