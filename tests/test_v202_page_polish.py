"""v2.0.2 工作台页面像素级修整回归测试（任务 #8）。

覆盖范围：
1. 智育分析页二次导入 / 重填表格后窗口放大，操作列不残留双列「侧写」按钮；
2. 复选框选中态矢量自绘品牌蓝与白色对勾（不被 QSS 无图规则遮蔽）；
3. 成长档案页「快捷班级」按钮下拉箭头居中对齐配置；
4. ProfileDocument 流式清晰化对非 BMP 字符（如 emoji）按 UTF-16 单位计长。
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QMainWindow,
    QProxyStyle,
    QPushButton,
    QStyleFactory,
    QWidget,
)

from core.calculator import CalculationScope
from ui.main_window import _ensure_checkbox_indicator_style
from ui.pages.analysis_page import ACTION_COLUMN, AnalysisPage, TableRow
from ui.widgets.profile_reading import ProfileDocument

REPO_ROOT = Path(__file__).resolve().parents[1]


def _app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _flush_deferred_deletes(app: QApplication) -> None:
    """立即派发 Qt 延迟销毁事件，防止测试控件滞留在顶层窗口列表中。"""
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def _dispose_widgets(app: QApplication, *widgets: QWidget) -> None:
    """关闭并延迟销毁测试控件，确保失败路径同样完成清理。"""
    for widget in widgets:
        widget.close()
        widget.deleteLater()
    _flush_deferred_deletes(app)


def test_analysis_page_refill_no_duplicate_action_buttons() -> None:
    app = _app()
    win = QMainWindow()
    page: AnalysisPage | None = None
    try:
        page = AnalysisPage()
        win.setCentralWidget(page)
        win.resize(1100, 720)
        win.show()
        app.processEvents()

        page._parsed = SimpleNamespace(
            courses=[], valid_rows=[], invalid_rows=[], total_credit=4.0
        )
        page._rows = [
            TableRow(index=i, student=f"学生{i}", student_id=f"202300{i}")
            for i in range(4)
        ]
        page._results = {
            scope: [
                SimpleNamespace(weighted_average=90.0, total_credit=4.0, weighted_sum=360.0)
                for _ in range(4)
            ]
            for scope in CalculationScope
        }
        page._flags = {scope: [None] * 4 for scope in CalculationScope}

        # 模拟连续导入两份成绩表后放大窗口
        page._fill_table()
        app.processEvents()
        page._fill_table()
        app.processEvents()

        win.resize(1680, 960)
        for _ in range(6):
            app.processEvents()

        action_buttons = [
            btn
            for btn in page._table.findChildren(QPushButton)
            if btn.objectName() == "RowAction" and btn.isVisible()
        ]
        assert len(action_buttons) == len(page._rows)

        expected_x = page._table.columnViewportPosition(ACTION_COLUMN)
        for btn in action_buttons:
            holder = btn.parentWidget()
            assert holder is not None
            assert abs(holder.geometry().x() - expected_x) <= 2
    finally:
        if page is not None and page.parentWidget() is None:
            _dispose_widgets(app, page, win)
        else:
            _dispose_widgets(app, win)


def test_checkbox_indicator_draws_white_checkmark() -> None:
    app = _app()
    prev_qss = app.styleSheet()
    prev_installed = app.property("_tlCheckStyleInstalled")
    prev_style_name = ""
    cb: QCheckBox | None = None

    try:
        if not prev_installed:
            # 若存在全局 QSS，app.style() 会被 QStyleSheetStyle 包装而返回空 objectName；
            # 临时清空 QSS 以提取底层基础样式名，确保 finally 可经 QStyleFactory 重建还原。
            if prev_qss:
                app.setStyleSheet("")
            base_style = app.style()
            while isinstance(base_style, QProxyStyle) and not base_style.objectName():
                base_style = base_style.baseStyle()
            if base_style is not None:
                prev_style_name = base_style.objectName()

        qss = (REPO_ROOT / "ui" / "styles.qss").read_text(encoding="utf-8")
        app.setStyleSheet(qss)
        _ensure_checkbox_indicator_style()

        cb = QCheckBox("启用晨雾材质与微光高光")
        cb.setChecked(True)
        cb.resize(220, 28)
        cb.show()
        app.processEvents()

        pixmap = cb.grab()
        image: QImage = pixmap.toImage()
        # 只检查左侧复选框指示器区域（前 24 像素宽度）
        dpr = image.devicePixelRatio()
        scan_w = min(image.width(), int(24 * dpr))
        blue_pixels = 0
        white_in_blue_box = 0
        blue_xs: list[int] = []
        blue_ys: list[int] = []

        for y in range(image.height()):
            for x in range(scan_w):
                c = image.pixelColor(x, y)
                if c.blue() > 200 and c.red() < 110 and c.green() < 170:
                    blue_pixels += 1
                    blue_xs.append(x)
                    blue_ys.append(y)

        assert blue_pixels >= 30, f"复选框选中态缺少品牌蓝填充，仅检测到 {blue_pixels} 个蓝像素"
        min_x, max_x = min(blue_xs), max(blue_xs)
        min_y, max_y = min(blue_ys), max(blue_ys)
        for y in range(min_y + 1, max_y):
            for x in range(min_x + 1, max_x):
                c = image.pixelColor(x, y)
                if c.red() > 220 and c.green() > 220 and c.blue() > 220:
                    white_in_blue_box += 1

        assert white_in_blue_box >= 8, (
            f"复选框选中态蓝框内缺少白色对勾像素，仅检测到 {white_in_blue_box} 个"
        )
    finally:
        if cb is not None:
            _dispose_widgets(app, cb)
        else:
            _flush_deferred_deletes(app)
        if not prev_installed and app.property("_tlCheckStyleInstalled"):
            app.setStyleSheet("")
            restored_style = QStyleFactory.create(prev_style_name) if prev_style_name else None
            if restored_style is not None:
                app.setStyle(restored_style)
                app.setProperty("_tlCheckStyleInstalled", prev_installed)
        app.setStyleSheet(prev_qss)
        app.processEvents()


def test_class_shortcuts_menu_indicator_centered_in_qss() -> None:
    qss = (REPO_ROOT / "ui" / "styles.qss").read_text(encoding="utf-8")
    assert "QToolButton#ClassShortcuts::menu-indicator" in qss
    assert "subcontrol-position: right center;" in qss
    assert "QCheckBox::indicator:checked" not in qss


def test_profile_document_stream_chunk_utf16_surrogate_length() -> None:
    app = _app()
    doc = ProfileDocument()
    recorded: list[tuple[int, int]] = []
    orig_mark = doc.clarity_controller.mark_range

    def _spy(start: int, length: int) -> None:
        recorded.append((start, length))
        orig_mark(start, length)

    try:
        doc.clarity_controller.mark_range = _spy  # type: ignore[method-assign]
        doc.stream_chunk("📚优秀", start_entry=True)
        assert recorded == [(0, 4)], f"期望按 UTF-16 记为 (0, 4)，实际为 {recorded}"
    finally:
        doc.clarity_controller.mark_range = orig_mark  # type: ignore[method-assign]
        doc.reset_stream_clarity()
        _dispose_widgets(app, doc)
