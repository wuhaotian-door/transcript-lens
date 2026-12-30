"""主界面 —— 无边框窗口 + 深色侧栏 + 顶部窄条（兼自定义标题栏） + 内容区。

     ╭──────────────────────────────────────────────────────────╮  ← 圆角 12px + 阴影
     │ 成绩单    |  张老师                            📊 智育分析  — □ ✕ │
     │ 透镜      ├──────────────────────────────────────────────┤
     │           │                                              │
     │ 📊 智育   │                                              │
     │ 🎯 侧写   │           当前页面（QStackedWidget）           │
     │ 📈 档案   │                                              │
     │ 💰 奖学   │                                              │
     │ ⚙️ 设置   │                                              │
     │ 👤 个人   │                                              │
     ╰──────────────────────────────────────────────────────────╯

★ 顶栏就是自定义标题栏
----------------------

系统标题栏被 :func:`ui.frameless.apply_frameless` 拿掉了，所以"拖窗口 /
最小化 / 最大化 / 关闭"都得自己做。做法是把最上面那条顶栏直接当标题栏用
（``WindowTitleBar`` 的 ``content`` 参数塞的就是那一排用户名 + 当前页名），
而不是再加一条空条 —— 那样白占 36px 高度，还难看。

★ 顶栏**只有用户名和当前页名**：v1.8 删掉了整套激活码系统，所以原来那个
  "● 已激活"小圆点连同它的文字一起没了。注册登录之后所有功能即可用，
  界面上不该再有任何"解锁 / 激活"的字样。

★ 圆角不会裁剪子控件
--------------------

窗口容器有 12px 圆角，但 QSS 的 ``border-radius`` **不会**把子控件裁掉。
所以贴着窗口边的两块 —— 左侧栏（左上/左下）和顶栏（右上）——
在 QSS 里各自带了对应角的圆角；最大化时由 :mod:`ui.frameless` 统一取消。

★ 切页动画走 :class:`ui.anim.StackSwitcher`：抓双快照 → setCurrentIndex →
  覆盖层纯 QPainter 200ms OutCubic 叠化滑入，并带 ``_busy`` 锁防连点与 1500ms 看门狗。
★ 侧栏选中态由 QSS 的 ``QPushButton#NavButton:checked`` 负责 ——
  左侧 4px 蓝线 + 半透明浅蓝底。
★ 点侧栏「🎯 侧写辅导」**不会替你挑学生** —— 只落到名单上，看谁由你在名单里点。
"""

from __future__ import annotations

import logging
import math
import traceback

from PySide6.QtCore import QPointF, QRectF, QSize, QTimer, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProxyStyle,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from core.crypto_store import CryptoError, CryptoStore, UnknownUserError
from core.mentor_points import (
    PracticeSummary,
    default_practice_summary,
    effective_display_name,
    get_practice_summary,
)
from core.version import APP_NAME, CURRENT_VERSION
from ui.anim import StackSwitcher, cancel_reveal, reveal_page, window_fade_in
from ui.frameless import (
    SHADOW_MARGIN,
    WindowTitleBar,
    apply_frameless,
    build_root_frame,
    install_chrome,
    toggle_maximize,
)
from ui.intentions import load_intentions
from ui.materials import (
    DEFAULT_STATIC_PHASE,
    AmbientSurfaceFrame,
    BreathingIndicator,
    breathing_clock,
    is_ambient_enabled,
    is_breathing_enabled,
    make_page_hero,
    plain_tooltip,
    sync_appearance_from_disk,
)
from ui.tokens import (
    COLOR_PARTY_CARD_GOLD_LIGHT,
    COLOR_PARTY_CARD_GOLD_RICH,
    COLOR_WB_ACCENT,
    COLOR_WB_ACCENT_BG,
    COLOR_WB_ACCENT_BORDER,
    COLOR_WB_ACCENT_DARK,
    COLOR_WB_ACCENT_SOFT,
)
from ui.pages.model_center_page import ModelCenterPage
from ui.pages import (
    AccountPage,
    AnalysisPage,
    ArchivePage,
    PartyPage,
    ProfilePage,
    ScholarshipPage,
    SettingsPage,
)

from core.sensitive_vault import SensitiveVault
from ui.data_bus import DataBus
from ui.pages.lottery_page import LotteryPage
from ui.pages.mentor_page import MentorPage
from ui.pages.workbench_page import WorkbenchPage
from ui.pages.student_details import StudentDetails, edit_interview
from ui.student_import_dialog import StudentImportDialog
from ui.workbench_widgets import button, label

__all__ = [
    "APP_NAME",
    "ARCHIVE_PAGE_INDEX",
    "DEFAULT_PAGE",
    "GRADES_PAGE_INDEX",
    "LOTTERY_PAGE_INDEX",
    "MainWindow",
    "NAV_ITEMS",
    "PARTY_PAGE_INDEX",
    "PROFILE_NAV_KEY",
    "TOPBAR_HEIGHT",
]

#: 本模块的日志器。补档失败**只记 warning**，绝不影响导入结果、绝不弹窗。
logger = logging.getLogger(__name__)

#: 侧栏宽度（Spec 四：固定 190px）
SIDEBAR_WIDTH = 190

#: 顶栏（兼标题栏）高度
TOPBAR_HEIGHT = 54

#: 主窗淡入时长。
#:
#: 原来 260ms。它跟欢迎页的淡出**首尾相接**，两段加起来快半秒，
#: 而这两段传达的是同一件事（"换界面了"）。200ms 足够看清是淡入而不是闪现。
WINDOW_FADE_IN_MS = 200

#: 淡入看门狗的时限（见 :meth:`MainWindow.show_and_fade_in`）。
#: 比动画（200ms）长 4 倍多，正常路径永远碰不到它。
FADE_IN_FAILSAFE_MS = 900

#: 导航项：``(键, 图标+文字)``。顺序即侧栏顺序；前缀一律使用单色几何符号，禁止 emoji。
NAV_ITEMS: tuple[tuple[str, str], ...] = (
    ("workbench", "▦  工作台"),
    ("analysis", "◧  成绩透析"),
    ("archive", "◳  成长档案"),
    ("party", "☆  党员发展"),
    ("mentor", "▣  导师自核"),
    ("lottery", "◎  摇号选人"),
    ("models", "◈  模型中心"),
    ("settings", "◐  设置"),
    ("account", "◇  个人中心"),
)


def _nav_index(target_key: str) -> int:
    """从 ``NAV_ITEMS`` 推导指定导航键的下标，避免硬编码页码。"""
    return next(
        position
        for position, (key, _title) in enumerate(NAV_ITEMS)
        if key == target_key
    )


WORKBENCH_PAGE_INDEX = _nav_index("workbench")
GRADES_PAGE_INDEX = _nav_index("analysis")
#: 成长档案页在 ``NAV_ITEMS`` 里的下标
ARCHIVE_PAGE_INDEX = _nav_index("archive")
#: 党员发展页在 ``NAV_ITEMS`` 里的下标
PARTY_PAGE_INDEX = _nav_index("party")
MENTOR_PAGE_INDEX = _nav_index("mentor")
LOTTERY_PAGE_INDEX = _nav_index("lottery")
MODELS_PAGE_INDEX = _nav_index("models")
SETTINGS_PAGE_INDEX = _nav_index("settings")
ACCOUNT_PAGE_INDEX = _nav_index("account")

#: 兼容旧代码引用
PROFILE_NAV_KEY = "archive"
PROFILE_PAGE_INDEX = ARCHIVE_PAGE_INDEX

DEFAULT_PAGE = WORKBENCH_PAGE_INDEX


class _CheckIndicatorStyle(QProxyStyle):
    """矢量自绘复选框指示器，确保高 DPI 与打包版 exe 中选中对勾始终清晰锐利。"""

    def drawPrimitive(self, element, option, painter, widget=None) -> None:  # noqa: N802 - Qt API
        if element == QStyle.PrimitiveElement.PE_IndicatorCheckBox and option is not None:
            rect = QRectF(option.rect).adjusted(0.5, 0.5, -0.5, -0.5)
            side = min(rect.width(), rect.height(), 16.0)
            cx = rect.center().x()
            cy = rect.center().y()
            box = QRectF(cx - side / 2.0, cy - side / 2.0, side, side)
            state = option.state
            enabled = bool(state & QStyle.StateFlag.State_Enabled)
            checked = bool(state & QStyle.StateFlag.State_On)
            partial = bool(state & QStyle.StateFlag.State_NoChange)
            hovered = bool(state & QStyle.StateFlag.State_MouseOver)
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            if checked or partial:
                fill = QColor("#3B82F6" if enabled else "#BFD3F5")
                border = QColor("#2F76E8" if (hovered and enabled) else ("#3B82F6" if enabled else "#BFD3F5"))
            else:
                fill = QColor("#FFFFFF" if enabled else "#F1F5F9")
                border = QColor("#3B82F6" if (hovered and enabled) else ("#CBD5E1" if enabled else "#E2E8F0"))
            painter.setBrush(fill)
            painter.setPen(QPen(border, 1.2))
            painter.drawRoundedRect(box, 4.0, 4.0)
            if checked:
                path = QPainterPath()
                path.moveTo(QPointF(box.left() + side * 0.23, box.top() + side * 0.52))
                path.lineTo(QPointF(box.left() + side * 0.43, box.top() + side * 0.72))
                path.lineTo(QPointF(box.left() + side * 0.78, box.top() + side * 0.30))
                pen = QPen(
                    QColor("#FFFFFF"),
                    2.0,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(path)
            elif partial:
                pen = QPen(
                    QColor("#FFFFFF"),
                    2.0,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                )
                painter.setPen(pen)
                painter.drawLine(
                    QPointF(box.left() + side * 0.26, box.center().y()),
                    QPointF(box.right() - side * 0.26, box.center().y()),
                )
            painter.restore()
            return
        super().drawPrimitive(element, option, painter, widget)


def _ensure_checkbox_indicator_style() -> None:
    """在主窗初始化时为应用挂载一次复选框对勾绘制风格，并保留已有全局 QSS。"""
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        return
    if app.property("_tlCheckStyleInstalled"):
        return
    sheet = app.styleSheet()
    app.setStyle(_CheckIndicatorStyle())
    app.setProperty("_tlCheckStyleInstalled", True)
    if sheet:
        app.setStyleSheet(sheet)


def _honor_star_polygon(center: QPointF, outer_r: float, inner_r: float) -> QPolygonF:
    """生成纯矢量正五角星顶点（顶栏 Lv.6 称号勋章，零 emoji）。"""
    pts: list[QPointF] = []
    for idx in range(10):
        angle = -math.pi / 2.0 + idx * math.pi / 5.0
        radius = outer_r if idx % 2 == 0 else inner_r
        pts.append(
            QPointF(
                center.x() + math.cos(angle) * radius,
                center.y() + math.sin(angle) * radius,
            )
        )
    return QPolygonF(pts)


class _TopbarTitleBadge(QWidget):
    """顶栏 Lv.6 顶级称号精致金色矢量徽章（纯 QPainter，订阅共享时钟，零 graphicsEffect）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._phase = DEFAULT_STATIC_PHASE
        self._clock_bound = False
        self.setObjectName("TopbarHonorBadge")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setFixedSize(22, 22)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(22, 22)

    def _ensure_clock(self) -> None:
        if self._clock_bound:
            return
        clock = breathing_clock(create=True)
        if clock is not None:
            self._phase = clock.phase
            clock.register(self, self._on_phase)
            self._clock_bound = True

    def _on_phase(self, phase: float) -> None:
        if not self.isVisible():
            return
        self._phase = phase
        self.update()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        self._ensure_clock()
        clock = breathing_clock(create=False)
        if clock is not None:
            clock.reconcile()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().hideEvent(event)
        clock = breathing_clock(create=False)
        if clock is not None:
            clock.reconcile()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        rect = QRectF(self.rect())
        if rect.width() <= 4 or rect.height() <= 4:
            return
        phase = self._phase if is_breathing_enabled() else DEFAULT_STATIC_PHASE
        clamped = max(0.0, min(1.0, float(phase)))
        center = rect.center()

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if is_ambient_enabled():
            glow = QRadialGradient(center, 11.0)
            g_in = QColor(COLOR_WB_ACCENT_SOFT)
            g_in.setAlpha(int(48 + 48 * clamped))
            g_out = QColor(COLOR_WB_ACCENT_SOFT)
            g_out.setAlpha(0)
            glow.setColorAt(0.0, g_in)
            glow.setColorAt(1.0, g_out)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glow)
            painter.drawEllipse(center, 10.5, 10.5)

        medal = rect.adjusted(2.5, 2.5, -2.5, -2.5)
        grad = QLinearGradient(medal.topLeft(), medal.bottomRight())
        grad.setColorAt(0.0, QColor(COLOR_PARTY_CARD_GOLD_LIGHT))
        grad.setColorAt(0.55, QColor(COLOR_WB_ACCENT_SOFT))
        grad.setColorAt(1.0, QColor(COLOR_WB_ACCENT))
        painter.setBrush(grad)
        painter.setPen(QPen(QColor(COLOR_WB_ACCENT_DARK), 1.1))
        painter.drawEllipse(medal)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLOR_WB_ACCENT_DARK))
        painter.drawPolygon(_honor_star_polygon(center, 5.2, 2.2))

        inner_star_col = QColor(COLOR_PARTY_CARD_GOLD_LIGHT)
        inner_star_col.setAlpha(int(180 + 60 * clamped))
        painter.setBrush(inner_star_col)
        painter.drawPolygon(_honor_star_polygon(center, 3.8, 1.6))
        painter.end()


class MainWindow(QMainWindow):
    """主窗口。

    Signals:
        switch_account(): 用户在个人中心点了「切换账号」。
            主程序接住它去清令牌 + 起登录窗。
    """

    switch_account = Signal()

    def __init__(self, store: CryptoStore | None = None, root: str | None = None) -> None:
        super().__init__()
        _ensure_checkbox_indicator_style()
        self._store = store if store is not None else CryptoStore(root)
        self._data_root = root
        self._username = ""
        self.vault = None
        self._grade_views: QStackedWidget | None = None
        self._details_return_index = ARCHIVE_PAGE_INDEX
        self.data_bus = DataBus(self)
        self._dirty: dict[QWidget, Any] = {}
        self._pending_class: tuple[str, str] | None = None

        self.setWindowTitle(f"{APP_NAME} · v{CURRENT_VERSION}")
        # ★ 无边框 + 透明底必须在 show() 之前设好
        apply_frameless(self)
        # 最小/初始尺寸指**可见部分**，四周另有一圈透明边留给阴影
        self.setMinimumSize(1100 + 2 * SHADOW_MARGIN, 700 + 2 * SHADOW_MARGIN)
        self.resize(1240 + 2 * SHADOW_MARGIN, 780 + 2 * SHADOW_MARGIN)
        self.setWindowOpacity(0.0)
        sync_appearance_from_disk(self._data_root)

        self._build()
        self.analysis_page.set_data_bus(self.data_bus)
        self.settings_page.data_bus = self.data_bus
        self._wire()

    # ---------------------------------------------------------------- 搭界面
    def _build(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        self._root = build_root_frame(central, name="WindowRoot")

        body = QHBoxLayout(self._root)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        self._sidebar = self._build_sidebar()
        body.addWidget(self._sidebar)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)

        self._topbar = self._build_topbar()
        right.addWidget(self._topbar)

        self._stack = QStackedWidget()
        self._stack.setObjectName("Content")
        right.addWidget(self._stack, 1)
        body.addLayout(right, 1)

        self.workbench_page = WorkbenchPage(self._store)
        self.analysis_page = AnalysisPage(self._store)
        self.archive_page = ArchivePage(self._store)
        self.party_page = PartyPage(self._store)
        self.scholarship_page = ScholarshipPage(self._store)
        self.model_center_page = ModelCenterPage(self._store)
        self.settings_page = SettingsPage(self._store, self._data_root)
        self.mentor_page = MentorPage()
        self.lottery_page = LotteryPage(self._store)
        self.student_details = StudentDetails(self._store)
        self.account_page = AccountPage(self._store, self._data_root)
        self.profile_page = None

        for page in (
            self.workbench_page,
            self._build_grade_workspace(),
            self.archive_page,
            self.party_page,
            self.mentor_page,
            self.lottery_page,
            self.model_center_page,
            self.settings_page,
            self.account_page,
        ):
            self._stack.addWidget(page)

        self._stack.addWidget(self.student_details)

        # --- 切页动画（淡出 → 换 index → 淡入，带防连点锁）---
        self._switcher = StackSwitcher(self._stack, self)
        self._switcher.on_switched(self._sync_nav)

        # --- 无边框的窗口补丁：边缘缩放 + 最大化时收边距 ---
        install_chrome(
            self,
            self._root,
            maximizable=True,
            corners=[self._sidebar, self._topbar],
        )

    def _build_grade_workspace(self) -> QWidget:
        page = QWidget()
        body = QVBoxLayout(page)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        hero_wrap = QWidget()
        hero_outer = QVBoxLayout(hero_wrap)
        hero_outer.setContentsMargins(22, 16, 22, 4)
        hero = make_page_hero()
        row = QHBoxLayout(hero)
        row.setContentsMargins(20, 14, 20, 14)
        row.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setSpacing(3)
        title_line = QHBoxLayout()
        title_line.setSpacing(8)
        title_line.addWidget(BreathingIndicator("primary", size=11))
        title_line.addWidget(label("成绩透析", "PageHeroTitle"))
        title_line.addStretch(1)
        title_col.addLayout(title_line)
        subtitle = label("多口径学分加权分析与学年奖学金综合测算", "PageHeroSub")
        subtitle.setWordWrap(True)
        title_col.addWidget(subtitle)
        row.addLayout(title_col, 1)

        tabs = QButtonGroup(page)
        views = QStackedWidget(page)
        self._grade_views = views

        def select_view(index):
            if views.currentIndex() != index:
                views.setCurrentIndex(index)
                reveal_page(views, reverse=index == 0)

        self.analysis_page.set_embedded(True)
        self.scholarship_page.set_embedded(True)
        for index, (title, content) in enumerate((
            ("智育分析", self.analysis_page),
            ("奖学金测算", self.scholarship_page),
        )):
            tab = button(title, lambda _=False, i=index: select_view(i), "SegmentButton")
            tab.setAccessibleName(title)
            tab.setCheckable(True)
            tabs.addButton(tab)
            row.addWidget(tab)
            views.addWidget(content)
            tab.setChecked(index == 0)
            key = QShortcut(QKeySequence(f"Ctrl+{index + 1}"), page)
            key.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            key.activated.connect(tab.click)
        hero_outer.addWidget(hero)
        body.addWidget(hero_wrap)
        body.addWidget(views, 1)
        return page

    def _build_sidebar(self) -> QFrame:
        side = AmbientSurfaceFrame("sidebar", object_name="Sidebar")
        side.setFixedWidth(SIDEBAR_WIDTH)

        box = QVBoxLayout(side)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)

        # 品牌区
        brand = QWidget()
        brand_box = QHBoxLayout(brand)
        brand_box.setContentsMargins(15, 20, 12, 16)
        brand_box.setSpacing(8)
        self.brand_icon = QLabel()
        self.brand_icon.setFixedSize(34, 34)
        self.brand_icon.setPixmap(self.windowIcon().pixmap(34, 34))
        self.brand_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_box.addWidget(self.brand_icon)
        # 复用侧栏 34x34 品牌图标作为开屏动画唯一落点锚点，顶栏不额外占位
        self.intro_anchor = self.brand_icon
        names = QVBoxLayout()
        names.setSpacing(2)
        title = QLabel(APP_NAME)
        title.setObjectName("BrandTitle")
        names.addWidget(title)
        sub = QLabel("辅导员学生工作台")
        sub.setObjectName("BrandSub")
        names.addWidget(sub)
        brand_box.addLayout(names, 1)
        box.addWidget(brand)

        # 导航
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self._nav_buttons: list[QPushButton] = []
        for index, (_key, text) in enumerate(NAV_ITEMS):
            button = QPushButton(text)
            button.setObjectName("NavButton")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setMinimumHeight(44)
            button.clicked.connect(lambda _=False, i=index: self._nav_to(i))
            self._nav_group.addButton(button, index)
            self._nav_buttons.append(button)
            box.addWidget(button)

        box.addStretch(1)

        divider = QFrame()
        divider.setObjectName("SidebarDivider")
        divider.setFixedHeight(1)
        box.addWidget(divider)

        footer = QWidget()
        footer_row = QHBoxLayout(footer)
        footer_row.setContentsMargins(16, 12, 14, 14)
        footer_row.setSpacing(7)
        self._sidebar_dot = BreathingIndicator("amber", size=10)
        footer_row.addWidget(self._sidebar_dot)
        footer_text = QLabel("本地加密守护")
        footer_text.setObjectName("SidebarFooter")
        footer_row.addWidget(footer_text, 1)
        box.addWidget(footer)

        return side

    def _build_topbar(self) -> WindowTitleBar:
        """顶栏 = 自定义标题栏。

        左边是当前工作区名称，右边是状态光点与当前用户名；
        中间 ``addStretch(1)`` 顶开。
        三个窗口按钮由 :class:`ui.frameless.WindowTitleBar` 自己加。

        ★ v1.9.1 起**不再有**「AI 谈话助手」入口（Owner 决定）：全局入口删掉，
          谈话能力收进成长档案页的「AI 辅导」标签页（见
          :mod:`ui.pages.profile_page`）。:class:`ui.chat_dialog.ChatDialog`
          本身保留 —— 它的 ``open_chat`` 是 §34 的冻结接口。
        """
        strip = QWidget()
        box = QHBoxLayout(strip)
        box.setContentsMargins(6, 0, 0, 0)
        box.setSpacing(10)

        self._top_page_label = QLabel(NAV_ITEMS[DEFAULT_PAGE][1].split()[-1])
        self._top_page_label.setObjectName("TopPageTitle")
        box.addWidget(self._top_page_label)

        box.addStretch(1)

        self._status_indicator = BreathingIndicator("muted", size=12)
        self._status_indicator.setToolTip("本地加密工作区状态")
        box.addWidget(self._status_indicator)

        self._honor_badge = _TopbarTitleBadge()
        self._honor_badge.hide()
        box.addWidget(self._honor_badge)

        self._user_label = QLabel("（未登录）")
        self._user_label.setObjectName("TopMeta")
        self._user_label.setTextFormat(Qt.TextFormat.PlainText)
        box.addWidget(self._user_label)

        bar = WindowTitleBar(
            "",
            minimizable=True,
            maximizable=True,
            closable=True,
            content=strip,
            bar_height=TOPBAR_HEIGHT,
            object_name="TopBar",
        )
        bar.minimize_requested.connect(self.showMinimized)
        bar.maximize_requested.connect(lambda: toggle_maximize(self))
        bar.close_requested.connect(self.close)
        return bar

    # ---------------------------------------------------------------- 接线
    def _wire(self) -> None:
        # 智育分析页双击/点「侧写」→ 切到成长档案页的二级个人专属侧写
        self.analysis_page.student_selected.connect(self._open_archive_profile)
        # 分析页的名单也给旧侧写入口使用。
        self.analysis_page.roster_changed.connect(self._on_roster_changed)
        # 个人中心「切换账号」、展示名变更与顶级称号开关联动
        self.account_page.switch_account.connect(self._switch_account)
        self.account_page.display_name_changed.connect(self._on_display_name_changed)
        self.account_page.title_display_changed.connect(self._on_title_display_changed)
        self.account_page.archives_changed.connect(self._on_archive_restored)
        self.archive_page.archives_changed.connect(self.account_page.refresh_archives)
        self.archive_page.archives_changed.connect(self.mentor_page.reload)
        self.archive_page.archives_changed.connect(self.lottery_page.reload)
        self.archive_page.archives_changed.connect(self.workbench_page.refresh)
        self.archive_page.details_requested.connect(self._open_student_details)
        self.archive_page.interview_requested.connect(self._open_interview)
        self.archive_page.import_requested.connect(self._import_student_details)
        self.workbench_page.import_requested.connect(self._import_student_details)
        self.workbench_page.archive_requested.connect(lambda: self.goto(ARCHIVE_PAGE_INDEX))
        self.workbench_page.grades_requested.connect(lambda: self.goto(GRADES_PAGE_INDEX))
        self.workbench_page.models_requested.connect(self._go_model_center)
        self.workbench_page.knowledge_requested.connect(self._open_workbench_knowledge)
        self.workbench_page.lottery_requested.connect(lambda: self.goto(LOTTERY_PAGE_INDEX))
        self.workbench_page.student_details_requested.connect(self._open_student_details)
        self.workbench_page.lottery_changed.connect(self.lottery_page.reload)
        self.lottery_page.lottery_changed.connect(self.workbench_page.refresh_lottery)
        self.settings_page.vault_state_changed.connect(self._on_vault_state_changed)
        self.mentor_page.vault_state_changed.connect(self._on_vault_state_changed)
        self.mentor_page.vault_state_changed.connect(self._on_practice_summary_changed)
        self.mentor_page.practice_settled.connect(self._on_practice_summary_changed)
        self.student_details.vault_state_changed.connect(self._on_vault_state_changed)
        self.archive_page.vault_state_changed.connect(self._on_vault_state_changed)
        self.workbench_page.vault_state_changed.connect(self._on_vault_state_changed)
        self.student_details.psych_state_changed.connect(self._on_psych_state_changed)
        self.mentor_page.open_student.connect(self._open_student_details)
        self.mentor_page.model_center.connect(self._go_model_center)
        self.student_details.back.connect(self._return_from_details)
        self.student_details.model_center.connect(self._go_model_center)
        # ★ #386：资料页改完姓名/性别/年龄后，成长档案等名单必须重读主档，
        #   否则返回上一页仍显示旧名（这条信号原先没有接收方）。
        self.student_details.profile_changed.connect(self._on_student_profile_changed)
        self.settings_page.student_data_cleared.connect(self._on_all_student_data_cleared)
        # 设置页导出用的数据来自智育分析页（不复制数据，只给个取值函数）
        self.settings_page.set_export_provider(self.analysis_page.export_records)
        # ★ 导入完一个班 → 记录待刷新的班级上下文，由 data_changed 统一刷新
        self.analysis_page.class_saved.connect(self._on_class_saved)
        self.data_bus.data_changed.connect(self._on_data_changed)
        self.archive_page.student_deleted.connect(self._on_student_deleted, Qt.ConnectionType.QueuedConnection)
        self.archive_page.class_deleted.connect(self._on_class_deleted, Qt.ConnectionType.QueuedConnection)
        self.archive_page.model_settings_requested.connect(self._go_model_center)
        # ★ v2.0.2 F：党员发展阶段写回主档后，成长档案名单的红底金字标识与
        #   个人侧写抬头要跟着重读（一处真源 + 信号刷新，AGENTS §18）。
        self.party_page.roster_changed.connect(self.archive_page.reload)
        # ★ v1.9.1：设置页删完成绩库 → 别的页面读的是**同一个库**，
        #   不刷新就会继续显示已经删掉的学生（AGENTS §18：一处真源 + 信号刷新）。
        #   ★ 这条信号原先**没有接收方**（第一波只把发射端做出来了）。
        self.settings_page.library_cleared.connect(self._on_library_cleared)
        self.settings_page.gpa_scheme_changed.connect(self._refresh_gpa_scheme)

    def _conclude_transitions(self, reason: str) -> None:
        """在锁库、切号、清库或关窗时立即结束在途切页过渡并销毁快照。"""
        switcher = getattr(self, "_switcher", None)
        if switcher is not None:
            switcher.conclude(reason, log=False)
        cancel_reveal(getattr(self, "_stack", None))
        cancel_reveal(getattr(self, "_grade_views", None))

    # ---------------------------------------------------------------- 对外
    def set_user(self, username: str) -> None:
        """设置当前用户并刷新各页的用户相关状态。"""
        self._conclude_transitions("切换当前账号")
        if self.vault is not None:
            self.vault.lock()
        self.student_details.forget()
        self._username = username or ""
        self.vault = SensitiveVault(self._store, self._username)
        self.mentor_page.set_vault(self.vault)
        self.settings_page.vault = self.vault
        self.archive_page.vault = self.vault
        self.workbench_page.set_vault(self.vault)
        self.workbench_page.set_user(self._username)
        self._status_indicator.set_tone("success" if self._username else "muted")
        self._refresh_topbar_user_label()
        self.analysis_page.set_user(self._username)
        self.archive_page.set_user(self._username)
        self.party_page.set_user(self._username)
        self.lottery_page.set_user(self._username)
        self.scholarship_page.set_user(self._username)
        self.model_center_page.set_user(self._username)
        self.settings_page.set_user(self._username)
        self._refresh_gpa_scheme()
        self.account_page.set_user(self._username)
        if self.profile_page is not None:
            self.profile_page.set_user(self._username)

    def _resolve_display_name(self, username: str) -> str:
        user = (username or "").strip()
        if not user:
            return ""
        try:
            resolved = self._store.get_display_name(user)
            return resolved.strip() if isinstance(resolved, str) and resolved.strip() else user
        except (UnknownUserError, CryptoError, OSError):
            return user

    def _resolve_practice_summary(self, username: str) -> PracticeSummary:
        user = (username or "").strip()
        if not user:
            return default_practice_summary()
        try:
            return get_practice_summary(self._store, user)
        except Exception:  # noqa: BLE001 - 读取失败静默回退默认摘要，绝不阻断主窗口
            return default_practice_summary()

    def _refresh_topbar_user_label(self, display_name: str = "") -> None:
        if not self._username:
            self._user_label.setText("（未登录）")
            self._user_label.setToolTip("")
            self._user_label.setStyleSheet("")
            self._honor_badge.hide()
            self._honor_badge.setToolTip("")
            return
        raw_shown = (display_name or "").strip() or self._resolve_display_name(self._username)
        summary = self._resolve_practice_summary(self._username)
        shown = effective_display_name(raw_shown, summary)
        title_active = bool(summary.is_max_level and summary.title_replace_enabled)
        self._user_label.setText(shown)
        if title_active:
            tip = (
                f"原展示名：{raw_shown}（登录账号：{self._username}）"
                if raw_shown != self._username
                else f"原展示名 / 登录账号：{self._username}"
            )
            self._user_label.setToolTip(plain_tooltip(tip))
            self._user_label.setStyleSheet(
                f"QLabel#TopMeta {{ color: {COLOR_WB_ACCENT_DARK}; "
                f"background: {COLOR_WB_ACCENT_BG}; border: 1px solid {COLOR_WB_ACCENT_BORDER}; "
                f"border-radius: 10px; padding: 2px 9px; font-weight: 700; }}"
            )
            self._honor_badge.setToolTip(plain_tooltip(f"Lv.{summary.level} {summary.title} · {tip}"))
            self._honor_badge.show()
            return

        self._user_label.setStyleSheet("")
        self._honor_badge.hide()
        self._honor_badge.setToolTip("")
        if raw_shown != self._username:
            self._user_label.setToolTip(plain_tooltip(f"登录账号：{self._username}"))
        else:
            self._user_label.setToolTip("")

    def _refresh_title_presentation(self, display_name: str = "") -> None:
        self._refresh_topbar_user_label(display_name)
        self.workbench_page.refresh_display_name(display_name)

    def _on_display_name_changed(self, display_name: str) -> None:
        self._refresh_title_presentation(display_name)

    def _on_title_display_changed(self, _enabled: bool = False) -> None:
        """个人中心已自行更新摘要与操作反馈，开关变更时仅同步顶栏与工作台。"""
        if not self._username:
            return
        self._refresh_title_presentation()

    def _on_practice_summary_changed(self, _value: object = None) -> None:
        """导师页结算完成后，实时刷新顶栏、工作台与个人中心摘要。"""
        if not self._username:
            return
        self._refresh_title_presentation()
        self.account_page.refresh_practice_summary()

    def _on_vault_state_changed(self) -> None:
        """任何页面或定时器触发敏感库锁态变化时，立即全工作台同步清理或刷新。"""
        self._conclude_transitions("敏感资料锁状态变化")
        self.workbench_page.sync_vault_state()
        self.archive_page.refresh_psych_states()
        self.student_details.check_lock(emit_change=False)
        self.mentor_page.sync_vault_state()
        self.settings_page.sync_vault_state()

    def _on_psych_state_changed(self, _sid: str = "") -> None:
        self.archive_page.refresh_psych_states()
        if self.workbench_page.isVisible():
            self.workbench_page.refresh_psych()
        else:
            self.workbench_page.invalidate_psych_cache()

    def _refresh_gpa_scheme(self, _scheme_id: str = "") -> None:
        try:
            self.archive_page.set_gpa_scheme(self.settings_page.gpa_definition())
        except (TypeError, ValueError, RuntimeError):
            logger.exception("刷新档案 GPA 失败")

    def _on_class_saved(self, class_name: str) -> None:
        """记录本次刚保存的班级与学年，待统一刷新事件消费。"""
        self._pending_class = (class_name, self.analysis_page.term[:2])

    def _on_data_changed(self, _kinds: object, _revision: int) -> None:
        pending = self._pending_class
        self._pending_class = None
        try:
            if pending is not None:
                self.scholarship_page.reload_classes(select=pending[0], year=pending[1])
            else:
                self.scholarship_page.reload_classes(select=self.scholarship_page.current_class)
        except Exception:  # noqa: BLE001
            logger.exception("刷新奖学金页失败")

        current = self._stack.currentWidget()
        for page, callback in (
            (self.archive_page, self.archive_page.reload),
            (self.mentor_page, self.mentor_page.reload),
            (self.lottery_page, self.lottery_page.reload),
            (self.workbench_page, self.workbench_page.refresh),
        ):
            if current is page:
                try:
                    callback()
                except Exception:  # noqa: BLE001
                    logger.exception("刷新当前页失败")
            else:
                self._dirty[page] = callback

    def _flush_dirty(self, index: int) -> None:
        widget = self._stack.widget(index)
        if widget is None:
            return
        callback = self._dirty.pop(widget, None)
        if callable(callback):
            try:
                callback()
            except Exception:  # noqa: BLE001
                logger.exception("切换页刷新失败")

    def _go_model_center(self) -> None:
        self.goto(self._stack.indexOf(self.model_center_page))

    def _on_class_deleted(self, class_name: str, removed: tuple[str, ...]) -> None:
        self.mentor_page.reload()
        self.lottery_page.reload()
        self.analysis_page.forget_class(class_name, removed)
        self.scholarship_page.reload_classes()
        self.workbench_page.refresh()

    def _on_archive_restored(self):
        self.archive_page.reset_view()
        self.archive_page.reload()
        self.mentor_page.reload()
        self.lottery_page.reload()
        self.workbench_page.refresh()

    def _on_student_deleted(self, sid: str, name: str) -> None:
        self.mentor_page.reload()
        self.lottery_page.reload()
        self.analysis_page.forget_student(sid, name)
        self.scholarship_page.reload_classes(select=self.scholarship_page.current_class)
        self.workbench_page.refresh()

    def _on_library_cleared(self, grade_rows: int, profile_rows: int, files: int) -> None:
        """设置页「删除成绩库」之后的广播（接 ``SettingsPage.library_cleared``）。

        ★ v1.9.1 接的线：这条信号原先**没有接收方** —— 删完之后成长档案页还在
          列着已经删掉的学生（名单是智育分析页推进内存的，见 §18）。
        ★ 刷新失败**只打日志、不弹窗**：删除本身已经成功了，某一页没刷新出来
          是显示问题，不该打断用户。
        ★ 一律 ``getattr`` 探一下再调：各页方法名不一样，缺一个不该让整条
          刷新链断在半路上。

        Args:
            grade_rows: 删掉了几条成绩记录。
            profile_rows: 删掉了几份侧写。
            files: 删掉了几个文件。
        """
        self._conclude_transitions("清空成绩库")
        # ★ 成长档案页是两级视图（档案概览 / 个人专属侧写二级页）。清库后用 reset_view 把两级都复位
        archive_reset = getattr(self.archive_page, "reset_view", None)
        if callable(archive_reset):
            try:
                archive_reset()
            except Exception:  # noqa: BLE001 - 刷新失败只打日志（§18）
                traceback.print_exc()

        for target, method in (
            # 这两个是"重新从库里读一遍"，清库之后读出来自然是空的
            (self.archive_page, "reload"),
            (self.lottery_page, "reload"),
            (self.scholarship_page, "reload_classes"),
            (self.workbench_page, "refresh"),
        ):
            refresh = getattr(target, method, None)
            if not callable(refresh):
                continue
            try:
                refresh()
            except Exception:  # noqa: BLE001 - 刷新失败只打日志（§18）
                traceback.print_exc()
        print(
            f"[MainWindow] 成绩库已清空（成绩 {grade_rows} 条 / 侧写 {profile_rows} 份 / "
            f"文件 {files} 个），相关页面已重新读库。"
        )

    def goto(self, index: int) -> None:
        """切到第 ``index`` 页（统一走 StackSwitcher 过渡与防连点）。"""
        if self._switcher.busy:
            # 被 _busy 锁吃掉 —— 把导航选中态拨回当前目标页，别让界面说谎
            self._sync_nav(self._stack.currentIndex())
            return
        if not (0 <= index < self._stack.count()) or index == self._stack.currentIndex():
            self._sync_nav(self._stack.currentIndex())
            return
        was_details = self._stack.currentWidget() is self.student_details
        self._flush_dirty(index)
        if not self._switcher.switch(index):
            self._sync_nav(self._stack.currentIndex())
            return
        if was_details:
            self.student_details.forget()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        if self.data_bus.busy:
            answer = QMessageBox.question(
                self,
                "正在保存",
                "正在保存成绩，确定退出？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self._conclude_transitions("关闭主窗口")
        super().closeEvent(event)

    def show_and_fade_in(self, username: str) -> None:
        """显示窗口 + 淡入。登录窗淡出之后由主程序调这个。

        ★ 窗口可能**已经被 `AppFlow._prewarm_main` 提前 show 过**（透明度 0）。
          那种情况下这里的 ``show()`` 是空操作，只剩一次 opacity 0→1 ——
          这正是预热想要的结果，不用特判。

        ★ **兜底**：``__init__`` 里把透明度设成 0 了，如果这一跳的动画因为任何
          原因没跑起来（被最小化、被别的窗口挡住、远程桌面、驱动抽风），窗口就
          永远是"全透明但已显示"—— 用户看到的是"点了登录，程序没出来"。
          真出现过这种现场，所以挂一个 ``FADE_IN_FAILSAFE_MS`` 的看门狗：
          到点透明度还不到 0.99，就直接补成 1。
        """
        self.set_user(username)
        self._conclude_transitions("显示主窗默认页")
        self._stack.setCurrentIndex(DEFAULT_PAGE)
        self._sync_nav(DEFAULT_PAGE)
        self.show()
        window_fade_in(self, WINDOW_FADE_IN_MS)
        QTimer.singleShot(FADE_IN_FAILSAFE_MS, self, self._ensure_opaque)
        QTimer.singleShot(FADE_IN_FAILSAFE_MS, self, lambda: self._guide_new_user(username))

    def _guide_new_user(self, username: str) -> None:
        if username != self._username or not self.isVisible():
            return
        from ui.first_run import show_first_run_guide

        if show_first_run_guide(self, self._store, username):
            self._switcher.switch(GRADES_PAGE_INDEX, animate=False)
            self.analysis_page._import_btn.click()

        from core.startup_environment import supports_bundled_engine

        if self.isVisible() and supports_bundled_engine():
            from ui.startup_environment import offer_startup_ai

            offer_startup_ai(self)

    def _ensure_opaque(self) -> None:
        """淡入看门狗：**只在明显没到位时**兜底，正常动画不去碰它。"""
        if self.windowOpacity() < 0.99:
            from core import applog

            applog.write(
                "flow",
                f"淡入看门狗介入：opacity={self.windowOpacity():.2f}",
            )
            self.setWindowOpacity(1.0)

    # ---------------------------------------------------------------- 内部
    def _nav_to(self, index: int) -> None:
        """侧栏点击。"""
        self.goto(index)

    def _switch_account(self):
        self._conclude_transitions("退出当前账号")
        if self.vault is not None:
            self.vault.lock()
        self.student_details.forget()
        self._honor_badge.hide()
        self._honor_badge.setToolTip("")
        self._user_label.setStyleSheet("")
        self.workbench_page.set_vault(None)
        self.workbench_page.set_user("")
        self.switch_account.emit()

    def _open_student_details(self, sid: str) -> bool:
        if not sid or self.vault is None:
            return False
        self._switcher.conclude("跳转学生资料", log=False)
        if not self.student_details.open_student(self.vault, sid):
            return False
        if self._stack.currentWidget() is not self.student_details:
            self._details_return_index = self._stack.currentIndex()
        changed = self._switcher.switch(self._stack.indexOf(self.student_details), animate=False)
        if changed:
            reveal_page(self._stack)
        return changed

    def _return_from_details(self):
        self._switcher.conclude("返回工作区", log=False)
        self.student_details.forget()
        if self._switcher.switch(self._details_return_index, animate=False):
            reveal_page(self._stack, reverse=True)

    def _open_interview(self, sid: str):
        edit_interview(self, self.vault, sid)

    def _open_workbench_knowledge(self):
        self.settings_page._open_knowledge()
        self.workbench_page.refresh()

    def _import_student_details(self):
        if not self.vault or not self.vault.username:
            return
        dialog = StudentImportDialog(self, self.vault)
        dialog.completed.connect(self._on_student_details_imported)
        dialog.exec()
        dialog.deleteLater()
        self.workbench_page.refresh()

    def _on_student_details_imported(self, _count: int, sid: str):
        self.archive_page.reload()
        if sid:
            self.archive_page._select_student_by_id(sid)
        self.mentor_page.reload()
        self.lottery_page.reload()
        self.scholarship_page.reload_classes(select=self.scholarship_page.current_class)
        self.analysis_page._archive = None

    def _on_student_profile_changed(self, sid: str) -> None:
        """资料页保存了姓名/性别/年龄 → 各页名单重读主档。

        ★ 退出资料页只是切页、不会重读主档（``_return_from_details``）；
          成长档案列表 / 个人侧写抬头若不同步，就会一直显示改名前的姓名
          （#386 返工项）。
        ★ 刷新失败只打日志、不弹窗 —— 资料已经写进加密主档，不该回头吓用户
          （AGENTS §18：一处真源 + 信号刷新）。
        """
        for target, method in (
            (self.archive_page, "reload"),
            (self.mentor_page, "reload"),
            (self.lottery_page, "reload"),
            (self.workbench_page, "refresh"),
        ):
            callback = getattr(target, method, None)
            if not callable(callback):
                continue
            try:
                callback()
            except Exception:  # noqa: BLE001 - 刷新失败只打日志（AGENTS §18）
                logger.exception("资料修改后刷新 %s 失败", type(target).__name__)
        sid = str(sid or "").strip()
        select = getattr(self.archive_page, "_select_student_by_id", None)
        if sid and callable(select):
            try:
                select(sid)
            except Exception:  # noqa: BLE001
                logger.exception("资料修改后恢复成长档案选中失败")

    def _on_all_student_data_cleared(self):
        self._conclude_transitions("清空全部学生资料")
        if self.vault:
            self.vault.lock()
        self.student_details.forget()
        self.archive_page.reset_view()
        self.archive_page.reload()
        self.mentor_page.set_vault(self.vault)
        self.lottery_page.reload()
        self.analysis_page.reset_import_view()
        self.scholarship_page.reload_classes()
        self.workbench_page.sync_vault_state()
        self.workbench_page.refresh()
        self._on_vault_state_changed()

    def _open_archive_profile(self, payload: dict) -> None:
        """从智育分析页跳成长档案页的个人侧写二级页面。

        ★ 顺序：先把页切过去 → 再由成长档案页打开对应学生和学期的二级侧写。
        """
        self._nav_to(ARCHIVE_PAGE_INDEX)
        self.archive_page.open_student_profile(payload)

    def _open_profile(self, payload: dict) -> None:
        """兼容旧调用：统一路由至成长档案页的二级个人专属侧写。"""
        self._open_archive_profile(payload)

    def _on_roster_changed(self, rows: list) -> None:
        """把导入结果交给仍启用旧侧写入口的窗口。"""
        if self.profile_page is not None:
            self.profile_page.set_roster(rows)

    def _sync_nav(self, index: int) -> None:
        """把侧栏选中态对齐到当前页，并同步顶栏页面标题。"""
        self._flush_dirty(index)
        is_details = self._stack.widget(index) is self.student_details
        if is_details:
            index = ARCHIVE_PAGE_INDEX
        for position, button in enumerate(self._nav_buttons):
            button.setChecked(position == index)
        if hasattr(self, "_top_page_label"):
            if is_details:
                self._top_page_label.setText("成长档案 · 学生资料")
            elif 0 <= index < len(NAV_ITEMS):
                raw_title = NAV_ITEMS[index][1].split()[-1]
                self._top_page_label.setText(raw_title)

    # ---------------------------------------------------------------- 自检用
    @property
    def nav_count(self) -> int:
        return len(self._nav_buttons)

    @property
    def page_count(self) -> int:
        return self._stack.count()

    @property
    def current_index(self) -> int:
        return self._stack.currentIndex()

    @property
    def switching(self) -> bool:
        return self._switcher.busy

    @property
    def root_frame(self):
        """圆角容器（截图 / 命中判定自检用）。"""
        return self._root

    def intentions_of_current_user(self) -> dict[str, str]:
        """给自检用：当前用户已登记的发展意愿。"""
        return load_intentions(self._store, self._username)
