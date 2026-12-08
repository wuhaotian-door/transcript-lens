"""个人中心页（Spec 七）。

当前账号展示名与登录账号、找回邮箱、[重新生成找回码]、[切换账号]、[修改密码]、归档管理与版本信息。

★ 改名说明：Spec 六 把「侧写辅导」定名为 ``profile_page.py``，
  所以"个人中心"落在本模块，别走错。

★ 展示名与登录账号解耦（v2.1.0）：
--------------------------------
展示名 ``display_name`` 保存在 ``u_<uid>/profile.json.enc`` 中，通过
``CryptoStore.get_display_name`` / ``CryptoStore.set_display_name`` 读写，
仅用于个人中心、顶栏、工作台与欢迎页问候展示，不影响登录账号、会话令牌与找回码。

★ 为什么「重新生成找回码」要再问一次密码
----------------------------------------
生成找回码 = 用一把新的钥匙把**库密钥**重新包一遍 —— 所以手里必须有库密钥。
而库密钥只有输过密码才拿得到（自动登录的令牌里刻意不放它，见
``core/session_token.py``）。所以这一步会弹一个小框让你输密码，
输对了才发新码。

★ 「修改密码」怎么做的
--------------------
改密码**不是**把整个成绩库重新加密一遍 —— 库密钥不随密码变，只是换一把
钥匙去包它（``CryptoStore.change_password`` 就是干这个的），并清除旧自动登录令牌。
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from core.crypto_store import (
    DISPLAY_NAME_MAX_LEN,
    CryptoError,
    CryptoStore,
    StoreCorruptError,
    UnknownUserError,
    WrongPasswordError,
)
from core.database import StudentStore
from core.email_recovery import mail_configured, try_send_recovery_mail
from core.mentor_points import (
    PracticeSummary,
    default_practice_summary,
    get_practice_summary,
    set_title_display_enabled,
)
from core.recovery import RecoveryError, enable_recovery, recovery_info
from core.session_token import clear_token
from core.user_store import ROSTER_WRITE_LOCK
from core.version import CURRENT_VERSION
from ui.materials import BreathingIndicator, make_glass_card, make_page_hero
from ui.recovery_code_dialog import show_recovery_code
from ui.tokens import (
    COLOR_INK_MUTED,
    COLOR_LINE,
    COLOR_PRIMARY_BORDER,
    COLOR_PRIMARY_LIGHT,
    COLOR_SURFACE_ALT,
    COLOR_WB_ACCENT_BG,
    COLOR_WB_ACCENT_BORDER,
    COLOR_WB_ACCENT_DARK,
    COLOR_WB_PRIMARY_DARK,
)
from ui.widgets.profile_reading import profile_scroll
from ui.workbench_widgets import TaskDialog, button, label, review_table
from ui.workers import run_async

__all__ = ["AccountPage"]

#: 新密码最短长度。必须和 ui/login_window.MIN_PASSWORD_LENGTH 一致 ——
#: 注册时要求 8 位、改密码却允许 4 位的话，等于给自己开了个后门。
#: 那边 import 本模块会成环（login_window <- account_page），所以这里
#: 不去 import 它，而是用一条自检把两个数字钉在一起
#: （见文件末尾的 :func:`password_length_consistent`）。
MIN_PASSWORD_LENGTH = 8

_ABOUT = (
    ("程序", "朝夕工作台"),
    # ★ v1.8 修正：这里原来硬编码了旧版本号字面量，现统一从 core.version 读取。
    ("版本", f"v{CURRENT_VERSION}"),
)

_DEFAULT_NAME_HINT = f"输入 1 至 {DISPLAY_NAME_MAX_LEN} 个字符，保存后顶栏与工作台即时同步。"


def _mask_email(address: str) -> str:
    text = (address or "").strip()
    if "@" not in text:
        return "（未绑定）"
    local, _, domain = text.partition("@")
    head = local[:2] if len(local) > 2 else local[:1]
    return f"{head}***@{domain}"


def _wrap_label(widget: QLabel) -> QLabel:
    """配置自动换行与最小宽度约束，防止窄屏下把网格列撑宽。"""
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    widget.setMinimumWidth(0)
    widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    return widget


class _FloatingCardHost(QWidget):
    """纯 QPainter 悬浮投影外壳，内部承载单层晨雾玻璃卡片（零 graphicsEffect）。"""

    def __init__(self, card: QWidget, *, radius: float = 12.0, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._card = card
        self._radius = float(radius)
        self.setObjectName("AccountFloatingHost")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout = QVBoxLayout(self)
        # 留出四周微弱投影空间，卡片在网格中呈悬浮漂浮质感
        layout.setContentsMargins(4, 3, 4, 7)
        layout.setSpacing(0)
        layout.addWidget(card)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        card_geo = self._card.geometry()
        if card_geo.width() <= 4 or card_geo.height() <= 4:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        base = QRectF(card_geo)
        for spread, dy, alpha in ((3.0, 4.0, 8), (2.0, 2.5, 11), (1.0, 1.5, 14)):
            shadow_rect = base.adjusted(-spread, -spread + dy, spread, spread + dy)
            painter.setBrush(QColor(15, 23, 42, alpha))
            painter.drawRoundedRect(shadow_rect, self._radius + spread, self._radius + spread)


class _AccountAvatarBadge(QWidget):
    """纯矢量人物首字徽章，无任何图片资源或 emoji 依赖。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._initial = "未"
        self._active = False
        self.setFixedSize(54, 54)

    def set_identity(self, display_name: str, *, active: bool) -> None:
        text = (display_name or "").strip()
        self._initial = text[0].upper() if text else "未"
        self._active = bool(active and text)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)

        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        if self._active:
            grad.setColorAt(0.0, QColor("#3B82F6"))
            grad.setColorAt(1.0, QColor("#1D4ED8"))
            border_color = QColor(191, 219, 254, 210)
        else:
            grad.setColorAt(0.0, QColor("#94A3B8"))
            grad.setColorAt(1.0, QColor("#64748B"))
            border_color = QColor(203, 213, 225, 210)

        path = QPainterPath()
        path.addEllipse(rect)
        painter.fillPath(path, grad)
        painter.setPen(QPen(border_color, 1.4))
        painter.drawEllipse(rect)

        font = QFont(self.font())
        font.setPixelSize(22)
        font.setWeight(QFont.Weight.Bold)
        painter.setFont(font)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._initial)


class AccountPage(QWidget):
    """个人中心。

    Signals:
        switch_account(): 用户点了「切换账号」，主窗口负责回到登录窗。
        archives_changed(): 归档学生恢复后通知关联页面刷新名册。
        display_name_changed(str): 个人展示名更新后通知顶栏与工作台即时同步。
        title_display_changed(bool): 顶级称号称呼替换开关切换后通知顶栏与工作台即时同步。
    """

    switch_account = Signal()
    archives_changed = Signal()
    display_name_changed = Signal(str)
    title_display_changed = Signal(bool)

    def __init__(
        self,
        store: CryptoStore | None = None,
        root: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._store = store if store is not None else CryptoStore(root)
        self._data_root = root
        #: v1.9.8：没有发信配置时，新找回码直接显示，不寄邮件。
        self._mail_ready = mail_configured(root)
        self._username = ""
        self._display_name = ""
        self._practice_summary: PracticeSummary = default_practice_summary()
        self._archive_revision = 0
        self._build()

    @property
    def display_name(self) -> str:
        """当前账户生效的展示名。"""
        return self._display_name

    @property
    def practice_summary(self) -> PracticeSummary:
        """当前账户的导师自核等级与称号摘要。"""
        return self._practice_summary

    def _resolve_practice_summary(self, username: str) -> PracticeSummary:
        user = (username or "").strip()
        if not user:
            return default_practice_summary()
        try:
            return get_practice_summary(self._store, user)
        except Exception:  # noqa: BLE001 - 异常静默回退默认摘要
            return default_practice_summary()

    def _resolve_display_name(self, username: str) -> str:
        user = (username or "").strip()
        if not user:
            return ""
        getter = getattr(self._store, "get_display_name", None)
        if not callable(getter):
            return user
        try:
            resolved = getter(user)
            return resolved.strip() if isinstance(resolved, str) and resolved.strip() else user
        except (UnknownUserError, CryptoError, OSError):
            return user

    def set_user(self, username: str) -> None:
        self._username = username or ""
        self._display_name = self._resolve_display_name(self._username)
        logged_in = bool(self._username)

        self._user_label.setText(self._display_name or "未登录")
        self._login_name_label.setText(
            f"登录账号：{self._username}" if logged_in else "请先登录辅导员账号"
        )
        self._avatar_badge.set_identity(self._display_name, active=logged_in)
        self._update_login_pill(logged_in)

        self._name_input.setText(self._display_name if logged_in else "")
        self._name_input.setEnabled(logged_in)
        self._rename_btn.setEnabled(logged_in)
        self._set_name_status(
            _DEFAULT_NAME_HINT if logged_in else "登录后可自定义工作台与问候语显示名称。"
        )

        self._pwd_btn.setEnabled(logged_in)
        self._set_pwd_status("")
        self._set_regen("")
        self.refresh_practice_summary()

        if hasattr(self, "_account_dot"):
            self._account_dot.set_tone("success" if logged_in else "muted")
        self._refresh_recovery()
        self._archive_count.setText(
            "点击右侧按钮可检索并恢复已归档学生" if logged_in else "登录后查看归档名册"
        )
        self._manage_archive_button.setEnabled(logged_in)
        self.refresh_archives()

    def showEvent(self, event):  # noqa: N802 - Qt API
        super().showEvent(event)
        self.refresh_practice_summary()
        self.refresh_archives()

    # ---------------------------------------------------------------- 搭界面
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        body = QWidget()
        body.setObjectName("AccountSurface")
        box = QVBoxLayout(body)
        box.setContentsMargins(24, 20, 24, 24)
        box.setSpacing(14)

        hero = make_page_hero()
        hero_row = QHBoxLayout(hero)
        hero_row.setContentsMargins(20, 16, 20, 16)
        hero_row.setSpacing(12)
        hero_col = QVBoxLayout()
        hero_col.setSpacing(3)
        hero_title_row = QHBoxLayout()
        hero_title_row.setSpacing(8)
        self._account_dot = BreathingIndicator("muted", size=11)
        hero_title_row.addWidget(self._account_dot)
        title = QLabel("个人中心")
        title.setObjectName("PageHeroTitle")
        title.setTextFormat(Qt.TextFormat.PlainText)
        hero_title_row.addWidget(title)
        hero_title_row.addStretch(1)
        hero_col.addLayout(hero_title_row)
        hero_sub = _wrap_label(
            QLabel("管理个人展示名称、登录安全凭据、找回码与学生归档记录")
        )
        hero_sub.setObjectName("PageHeroSub")
        hero_col.addWidget(hero_sub)
        hero_row.addLayout(hero_col, 1)

        hero_badge = QLabel("本地加密账户")
        hero_badge.setObjectName("HeroBadge")
        hero_badge.setTextFormat(Qt.TextFormat.PlainText)
        hero_row.addWidget(hero_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        box.addWidget(hero)

        # 7:5 非对称悬浮大块卡片网格（仅每张主卡挂载 reveal=True，内部无嵌套 reveal）
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        grid.setColumnStretch(0, 7)
        grid.setColumnStretch(1, 5)
        self._grid = grid

        profile_host, profile_card = self._build_profile_card()
        ops_host, ops_card = self._build_operations_card()
        security_host, security_card = self._build_security_card()
        about_host, about_card = self._build_about_card()

        self._profile_card = profile_card
        self._ops_card = ops_card
        self._security_card = security_card
        self._about_card = about_card

        grid.addWidget(profile_host, 0, 0)
        grid.addWidget(ops_host, 0, 1)
        grid.addWidget(security_host, 1, 0)
        grid.addWidget(about_host, 1, 1)

        box.addLayout(grid)
        box.addStretch(1)
        outer.addWidget(profile_scroll(body))

    def _build_profile_card(self) -> tuple[_FloatingCardHost, QWidget]:
        card = make_glass_card(object_name="GlassCard", reveal=True, tone="primary", radius=12.0)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(14)

        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(self._section("个人资料"), 1)
        self._login_pill = QLabel("未登录")
        self._login_pill.setTextFormat(Qt.TextFormat.PlainText)
        self._login_pill.setObjectName("AccountStatusPillMuted")
        head.addWidget(self._login_pill, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(head)

        identity_panel = QFrame()
        identity_panel.setObjectName("AccountInsetPanel")
        id_row = QHBoxLayout(identity_panel)
        id_row.setContentsMargins(16, 14, 16, 14)
        id_row.setSpacing(14)
        self._avatar_badge = _AccountAvatarBadge()
        id_row.addWidget(self._avatar_badge, 0, Qt.AlignmentFlag.AlignVCenter)

        id_col = QVBoxLayout()
        id_col.setSpacing(4)
        self._user_label = _wrap_label(QLabel("未登录"))
        self._user_label.setObjectName("AccountDisplayName")
        id_col.addWidget(self._user_label)

        self._login_name_label = _wrap_label(QLabel("请先登录辅导员账号"))
        self._login_name_label.setObjectName("ProfileMeta")
        id_col.addWidget(self._login_name_label)
        id_row.addLayout(id_col, 1)
        layout.addWidget(identity_panel)

        rename_title = QLabel("修改显示名称")
        rename_title.setObjectName("H3")
        rename_title.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(rename_title)

        rename_desc = _wrap_label(
            QLabel("仅用于个人中心、顶栏、工作台与欢迎页问候展示，不改动登录用户名与找回码。")
        )
        rename_desc.setObjectName("Muted")
        layout.addWidget(rename_desc)

        input_row = QHBoxLayout()
        input_row.setSpacing(10)
        self._name_input = QLineEdit()
        self._name_input.setObjectName("AccountDisplayNameInput")
        self._name_input.setAccessibleName("个人显示名称")
        self._name_input.setPlaceholderText(f"输入显示名称（1~{DISPLAY_NAME_MAX_LEN} 字）")
        self._name_input.setClearButtonEnabled(True)
        self._name_input.setMinimumHeight(38)
        self._name_input.setMinimumWidth(140)
        self._name_input.setEnabled(False)
        self._name_input.returnPressed.connect(self._do_rename_display_name)
        input_row.addWidget(self._name_input, 1)

        self._rename_btn = QPushButton("修改名称")
        self._rename_btn.setObjectName("Primary")
        self._rename_btn.setMinimumSize(104, 38)
        self._rename_btn.setEnabled(False)
        self._rename_btn.clicked.connect(self._do_rename_display_name)
        input_row.addWidget(self._rename_btn, 0)
        layout.addLayout(input_row)

        self._name_status = _wrap_label(QLabel("登录后可自定义工作台与问候语显示名称。"))
        self._name_status.setObjectName("Muted")
        self._name_status.setMinimumHeight(20)
        layout.addWidget(self._name_status)

        title_panel = QFrame()
        title_panel.setObjectName("AccountInsetPanel")
        title_box = QVBoxLayout(title_panel)
        title_box.setContentsMargins(14, 12, 14, 12)
        title_box.setSpacing(6)

        title_head = QHBoxLayout()
        title_head.setSpacing(8)
        title_heading = QLabel("导师自核称号")
        title_heading.setObjectName("H3")
        title_heading.setTextFormat(Qt.TextFormat.PlainText)
        title_head.addWidget(title_heading, 0, Qt.AlignmentFlag.AlignVCenter)
        title_head.addStretch(1)

        self._title_badge = QLabel("未登录")
        self._title_badge.setObjectName("AccountTitleSummaryBadge")
        self._title_badge.setTextFormat(Qt.TextFormat.PlainText)
        title_head.addWidget(self._title_badge, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        title_box.addLayout(title_head)

        self._title_summary_label = _wrap_label(
            QLabel("登录后可查看导师自核等级、称号与积分进度。")
        )
        self._title_summary_label.setObjectName("Muted")
        title_box.addWidget(self._title_summary_label)

        self._title_replace_check = QCheckBox("顶级称号（桃李满园）称呼替换")
        self._title_replace_check.setObjectName("AccountTitleReplaceCheck")
        self._title_replace_check.setAccessibleName("顶级称号（桃李满园）称呼替换")
        self._title_replace_check.setEnabled(False)
        self._title_replace_check.toggled.connect(self._on_title_replace_toggled)
        title_box.addWidget(self._title_replace_check)

        self._title_replace_status = _wrap_label(
            QLabel("达成 Lv.6「桃李满园」（3,000 分）且开启后，欢迎页、顶栏与工作台将显示顶级称号。")
        )
        self._title_replace_status.setObjectName("Muted")
        title_box.addWidget(self._title_replace_status)
        layout.addWidget(title_panel)
        layout.addStretch(1)

        return _FloatingCardHost(card, radius=12.0), card

    def _build_operations_card(self) -> tuple[_FloatingCardHost, QWidget]:
        card = make_glass_card(object_name="GlassCard", reveal=True, tone="amber", radius=12.0)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(self._section("账号操作与归档"), 1)
        head.addWidget(BreathingIndicator("amber", size=10))
        layout.addLayout(head)

        switch_panel = QFrame()
        switch_panel.setObjectName("AccountInsetPanel")
        switch_box = QVBoxLayout(switch_panel)
        switch_box.setContentsMargins(15, 13, 15, 13)
        switch_box.setSpacing(8)
        switch_title = QLabel("切换账号")
        switch_title.setObjectName("H3")
        switch_title.setTextFormat(Qt.TextFormat.PlainText)
        switch_box.addWidget(switch_title)
        switch_desc = _wrap_label(
            QLabel("退出当前账户并返回登录界面，本地加密成绩库与档案不受影响。")
        )
        switch_desc.setObjectName("Muted")
        switch_box.addWidget(switch_desc)
        switch_actions = QHBoxLayout()
        switch_actions.addStretch(1)
        self._switch_btn = QPushButton("切换账号")
        self._switch_btn.setObjectName("Ghost")
        self._switch_btn.setMinimumSize(108, 36)
        self._switch_btn.clicked.connect(self._do_switch)
        switch_actions.addWidget(self._switch_btn)
        switch_box.addLayout(switch_actions)
        layout.addWidget(switch_panel)

        archive_panel = QFrame()
        archive_panel.setObjectName("AccountInsetPanel")
        archive_box = QVBoxLayout(archive_panel)
        archive_box.setContentsMargins(15, 13, 15, 13)
        archive_box.setSpacing(8)
        archive_title = QLabel("归档管理")
        archive_title.setObjectName("H3")
        archive_title.setTextFormat(Qt.TextFormat.PlainText)
        archive_box.addWidget(archive_title)
        self._archive_count = _wrap_label(label("登录后查看归档名册", "Muted"))
        archive_box.addWidget(self._archive_count)
        archive_actions = QHBoxLayout()
        archive_actions.addStretch(1)
        self._manage_archive_button = button("管理归档", self._open_archives)
        self._manage_archive_button.setMinimumSize(108, 36)
        self._manage_archive_button.setEnabled(False)
        archive_actions.addWidget(self._manage_archive_button)
        archive_box.addLayout(archive_actions)
        layout.addWidget(archive_panel)
        layout.addStretch(1)

        return _FloatingCardHost(card, radius=12.0), card

    def _build_security_card(self) -> tuple[_FloatingCardHost, QWidget]:
        card = make_glass_card(object_name="GlassCard", reveal=True, tone="verification", radius=12.0)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(self._section("账号安全与找回码"), 1)
        sec_badge = QLabel("本地密钥封装")
        sec_badge.setObjectName("HeroBadge")
        sec_badge.setTextFormat(Qt.TextFormat.PlainText)
        head.addWidget(sec_badge, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(head)

        pwd_panel = QFrame()
        pwd_panel.setObjectName("AccountInsetPanel")
        pwd_box = QVBoxLayout(pwd_panel)
        pwd_box.setContentsMargins(15, 13, 15, 13)
        pwd_box.setSpacing(6)
        self._pwd_btn = QPushButton("修改密码")
        self._pwd_btn.setEnabled(False)
        self._pwd_btn.clicked.connect(self._do_change_password)
        self._pwd_status = _wrap_label(QLabel())
        pwd_note = _wrap_label(QLabel("更换密码会自动清除旧的自动登录凭证，成绩库无需重加密。"))
        pwd_note.setObjectName("Muted")
        pwd_box.addLayout(self._action_row("登录密码", self._pwd_btn, self._pwd_status, pwd_note))
        layout.addWidget(pwd_panel)

        regen_panel = QFrame()
        regen_panel.setObjectName("AccountInsetPanel")
        regen_box = QVBoxLayout(regen_panel)
        regen_box.setContentsMargins(15, 13, 15, 13)
        regen_box.setSpacing(6)
        self._regen_btn = QPushButton("生成找回码")
        self._regen_btn.setEnabled(False)
        self._regen_btn.clicked.connect(self._do_regen)
        self._regen_status = _wrap_label(QLabel())
        self._recovery_note = _wrap_label(QLabel())
        self._recovery_note.setObjectName("Muted")
        regen_box.addLayout(
            self._action_row("密码找回", self._regen_btn, self._regen_status, self._recovery_note)
        )
        layout.addWidget(regen_panel)
        layout.addStretch(1)

        return _FloatingCardHost(card, radius=12.0), card

    def _build_about_card(self) -> tuple[_FloatingCardHost, QWidget]:
        card = make_glass_card(object_name="GlassCard", reveal=True, tone="primary", radius=12.0)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        layout.addWidget(self._section("安全守护与版本"))

        info_panel = QFrame()
        info_panel.setObjectName("AccountInsetPanel")
        info_box = QVBoxLayout(info_panel)
        info_box.setContentsMargins(15, 12, 15, 12)
        info_box.setSpacing(9)

        about_map = dict(_ABOUT)
        rows = (
            ("程序名称", about_map.get("程序", "朝夕工作台")),
            ("当前版本", about_map.get("版本", f"v{CURRENT_VERSION}")),
            ("存储方式", "本地加密密文落盘"),
            ("展示名称", "独立保存，不影响找回码"),
        )
        for idx, (k, v) in enumerate(rows):
            if idx:
                line = QFrame()
                line.setObjectName("AccountDivider")
                line.setFixedHeight(1)
                info_box.addWidget(line)
            row = QHBoxLayout()
            row.setSpacing(10)
            key_lbl = QLabel(k)
            key_lbl.setObjectName("AccountMetaKey")
            key_lbl.setTextFormat(Qt.TextFormat.PlainText)
            val_lbl = _wrap_label(QLabel(v))
            val_lbl.setObjectName("AccountMetaVal")
            val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            row.addWidget(key_lbl, 0)
            row.addWidget(val_lbl, 1)
            info_box.addLayout(row)

        layout.addWidget(info_panel)

        tip = _wrap_label(
            QLabel("找回码是忘记密码时恢复本地加密库的唯一第二把钥匙，重新生成后旧找回码立即失效。")
        )
        tip.setObjectName("Muted")
        layout.addWidget(tip)
        layout.addStretch(1)

        return _FloatingCardHost(card, radius=12.0), card

    @staticmethod
    def _action_row(
        text: str, action_btn: QPushButton, status: QLabel, detail: QLabel | None = None,
    ) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(12)
        content = QVBoxLayout()
        content.setSpacing(4)
        title = QLabel(text)
        title.setObjectName("H3")
        title.setTextFormat(Qt.TextFormat.PlainText)
        content.addWidget(title)
        if detail is not None:
            _wrap_label(detail)
            content.addWidget(detail)
        _wrap_label(status)
        status.setObjectName("Muted")
        status.hide()
        content.addWidget(status)
        row.addLayout(content, 1)
        action_btn.setObjectName("Ghost")
        action_btn.setMinimumSize(116, 36)
        row.addWidget(action_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        return row

    @staticmethod
    def _section(text: str) -> QLabel:
        heading = QLabel(text)
        heading.setObjectName("H2")
        heading.setTextFormat(Qt.TextFormat.PlainText)
        return heading

    def _update_login_pill(self, logged_in: bool) -> None:
        self._login_pill.setText("已登录" if logged_in else "未登录")
        self._login_pill.setObjectName(
            "AccountStatusPill" if logged_in else "AccountStatusPillMuted"
        )
        self._login_pill.style().unpolish(self._login_pill)
        self._login_pill.style().polish(self._login_pill)

    def _set_name_status(self, text: str, *, tone: str = "muted") -> None:
        obj_name = {"error": "Danger", "success": "Success"}.get(tone, "Muted")
        self._name_status.setObjectName(obj_name)
        self._name_status.setText(text)
        self._name_status.style().unpolish(self._name_status)
        self._name_status.style().polish(self._name_status)

    def _set_title_status(self, text: str, *, tone: str = "muted") -> None:
        obj_name = {"error": "Danger", "success": "Success"}.get(tone, "Muted")
        self._title_replace_status.setObjectName(obj_name)
        self._title_replace_status.setText(text)
        self._title_replace_status.style().unpolish(self._title_replace_status)
        self._title_replace_status.style().polish(self._title_replace_status)

    def _apply_title_badge_style(self, summary: PracticeSummary, logged_in: bool) -> None:
        if not logged_in:
            self._title_badge.setText("未登录")
            self._title_badge.setStyleSheet(
                f"QLabel#AccountTitleSummaryBadge {{ color: {COLOR_INK_MUTED}; "
                f"background: {COLOR_SURFACE_ALT}; border: 1px solid {COLOR_LINE}; "
                f"border-radius: 10px; padding: 2px 10px; font-size: 12px; font-weight: 600; }}"
            )
            return
        self._title_badge.setText(f"Lv.{summary.level} {summary.title}")
        if summary.is_max_level:
            self._title_badge.setStyleSheet(
                f"QLabel#AccountTitleSummaryBadge {{ color: {COLOR_WB_ACCENT_DARK}; "
                f"background: {COLOR_WB_ACCENT_BG}; border: 1px solid {COLOR_WB_ACCENT_BORDER}; "
                f"border-radius: 10px; padding: 2px 10px; font-size: 12px; font-weight: 700; }}"
            )
        else:
            self._title_badge.setStyleSheet(
                f"QLabel#AccountTitleSummaryBadge {{ color: {COLOR_WB_PRIMARY_DARK}; "
                f"background: {COLOR_PRIMARY_LIGHT}; border: 1px solid {COLOR_PRIMARY_BORDER}; "
                f"border-radius: 10px; padding: 2px 10px; font-size: 12px; font-weight: 600; }}"
            )

    def _render_practice_summary(self, summary: PracticeSummary, *, keep_status: bool = False) -> None:
        logged_in = bool(self._username)
        self._apply_title_badge_style(summary, logged_in)
        with QSignalBlocker(self._title_replace_check):
            self._title_replace_check.setChecked(bool(logged_in and summary.title_replace_enabled))
        self._title_replace_check.setEnabled(logged_in)

        if not logged_in:
            self._title_summary_label.setText("登录后可查看导师自核等级、称号与积分进度。")
            if not keep_status:
                self._set_title_status(
                    "达成 Lv.6「桃李满园」（3,000 分）且开启后，欢迎页、顶栏与工作台将显示顶级称号。"
                )
            return

        if summary.is_max_level:
            self._title_summary_label.setText(
                f"当前等级：Lv.{summary.level} {summary.title} · 累计 {summary.points:,} 分（已达顶级）"
            )
            default_note = (
                "已开启顶级称号替换，欢迎页、顶栏与工作台已同步显示「桃李满园」。"
                if summary.title_replace_enabled
                else "已达成顶级称号，勾选上方开关即可在欢迎页、顶栏与工作台展示「桃李满园」。"
            )
        else:
            remaining = max(0, (summary.next_level_points or 0) - summary.points)
            self._title_summary_label.setText(
                f"当前等级：Lv.{summary.level} {summary.title} · 累计 {summary.points:,} 分（距下一级还差 {remaining:,} 分）"
            )
            default_note = (
                "已预开启称号替换偏好；累计满 3,000 分晋升 Lv.6「桃李满园」后自动生效。"
                if summary.title_replace_enabled
                else "达成 Lv.6「桃李满园」（3,000 分）并开启开关后，欢迎页、顶栏与工作台将显示顶级称号。"
            )
        if not keep_status:
            self._set_title_status(default_note)

    def refresh_practice_summary(self) -> PracticeSummary:
        """无库密刷新个人中心当前导师等级、称号摘要与开关状态。"""
        summary = self._resolve_practice_summary(self._username)
        self._practice_summary = summary
        self._render_practice_summary(summary)
        return summary

    def _on_title_replace_toggled(self, checked: bool) -> None:
        if not self._username:
            with QSignalBlocker(self._title_replace_check):
                self._title_replace_check.setChecked(False)
            self._set_title_status("请先登录辅导员账号。", tone="error")
            return
        try:
            summary = set_title_display_enabled(self._store, self._username, bool(checked))
        except (CryptoError, StoreCorruptError, OSError, TypeError, ValueError) as exc:
            with QSignalBlocker(self._title_replace_check):
                self._title_replace_check.setChecked(not checked)
            self._set_title_status(f"展示开关保存失败：{exc}", tone="error")
            return

        self._practice_summary = summary
        self._render_practice_summary(summary, keep_status=True)
        if summary.is_max_level:
            msg = (
                "已开启顶级称号替换，欢迎页、顶栏与工作台已即时同步为「桃李满园」。"
                if summary.title_replace_enabled
                else "已关闭顶级称号替换，顶栏与工作台已恢复显示原展示名称。"
            )
        else:
            msg = (
                "已保存偏好：达成 Lv.6「桃李满园」后将自动启用称呼替换。"
                if summary.title_replace_enabled
                else "已关闭顶级称号替换偏好，当前保持显示原展示名称。"
            )
        self._set_title_status(msg, tone="success")
        self.title_display_changed.emit(summary.title_replace_enabled)

    def _do_rename_display_name(self) -> None:
        if not self._username:
            QMessageBox.warning(self, "还没有登录", "请先登录。")
            return
        raw = self._name_input.text()
        cleaned = raw.strip()
        if not cleaned:
            self._set_name_status("展示名不能为空，请输入 1 至 32 个有效字符。", tone="error")
            self._name_input.setFocus()
            return
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
            self._set_name_status("展示名不能包含换行或控制字符。", tone="error")
            self._name_input.setFocus()
            return
        if len(cleaned) > DISPLAY_NAME_MAX_LEN:
            self._set_name_status(
                f"展示名长度不能超过 {DISPLAY_NAME_MAX_LEN} 个字符（当前 {len(cleaned)} 字）。",
                tone="error",
            )
            self._name_input.setFocus()
            return
        if cleaned == self._display_name:
            self._name_input.setText(cleaned)
            self._set_name_status("当前展示名未发生变化。", tone="muted")
            return

        try:
            saved = self._store.set_display_name(self._username, raw)
        except (ValueError, TypeError, CryptoError, OSError) as exc:
            self._set_name_status(f"保存失败：{exc}", tone="error")
            self._name_input.setFocus()
            return

        self._display_name = saved
        self._user_label.setText(saved)
        self._name_input.setText(saved)
        self._avatar_badge.set_identity(saved, active=True)
        self._set_name_status(f"已将展示名更新为「{saved}」，顶栏与工作台已即时同步。", tone="success")
        self.display_name_changed.emit(saved)

    def refresh_archives(self):
        self._archive_revision += 1
        if not self._username or not self.isVisible():
            return
        username = self._username
        revision = self._archive_revision
        self._archive_count.setText("正在读取…")

        def display(text):
            if isValid(self) and revision == self._archive_revision:
                self._archive_count.setText(text)

        run_async(self, lambda: len(_archived_students(self._store, username)),
                  on_done=lambda count: display(f"已归档 {count} 名学生"),
                  on_error=lambda _: display("归档记录暂时无法读取。"))

    def _open_archives(self):
        if not self._username:
            return
        dialog = _ArchiveManagementDialog(self, self._store, self._username)
        dialog.restored.connect(self.archives_changed.emit)
        dialog.exec()
        dialog.deleteLater()
        self.refresh_archives()

    # ---------------------------------------------------------------- 状态
    def _refresh_recovery(self) -> None:
        if not self._username:
            self._recovery_note.clear()
            self._recovery_note.hide()
            self._regen_btn.setEnabled(False)
            return
        info = recovery_info(self._store, self._username)
        self._recovery_note.show()
        self._regen_btn.setEnabled(True)
        if info["enabled"]:
            if info["email"]:
                self._recovery_note.setText(f"找回邮箱 {_mask_email(info['email'])}")
            else:
                self._recovery_note.setText("找回码已设置（本机未绑定邮箱）")
            self._regen_btn.setText("重新生成找回码")
        else:
            self._recovery_note.setText("尚未设置找回码")
            self._regen_btn.setText("生成找回码")

    # ---------------------------------------------------------------- 动作
    def _do_switch(self) -> None:
        answer = QMessageBox.question(
            self,
            "切换账号",
            "当前账号会退出登录（成绩库和账户都不受影响）。\n\n要继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.switch_account.emit()

    def _do_regen(self) -> None:
        if not self._username:
            QMessageBox.warning(self, "还没有登录", "请先登录。")
            return

        dialog = _PasswordDialog(
            self._username,
            ask_email=self._mail_ready,
            display_name=self._display_name,
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        password = dialog.password
        email = dialog.email
        if not password or (self._mail_ready and not email):
            return

        self._regen_btn.setEnabled(False)
        self._regen_btn.setText("生成中…")
        self._set_regen("正在校验密码并生成新的找回码…")

        def _work() -> tuple[str, bool]:
            # ① 验密码 —— 顺带拿到库密钥（生成找回码必须有它）
            session = self._store.login(self._username, password)
            # ② 生成新包裹（旧码立刻作废）
            code = enable_recovery(session, email, store=self._store)
            delivered = bool(email) and try_send_recovery_mail(
                email, code, username=self._username, root=self._data_root
            )
            return code, delivered

        def _done(result: tuple[str, bool]) -> None:
            code, delivered = result
            self._regen_btn.setEnabled(True)
            self._regen_btn.setText("重新生成找回码")
            self._refresh_recovery()
            if delivered:
                self._set_regen(f"新的找回码已寄到 {_mask_email(email)}，旧的已作废。")
                QMessageBox.information(
                    self,
                    "新的找回码已寄出",
                    f"新找回码已经发到：\n{email}\n\n"
                    "旧的那串立刻作废，请把旧邮件删掉，只留新的这一封。",
                )
            else:
                delivery_notice = "邮件未能发出。" if email else ""
                self._set_regen(f"旧找回码已作废。{delivery_notice}请保存屏幕上的新找回码。")
                show_recovery_code(self, code)

        def _failed(exc: BaseException) -> None:
            self._regen_btn.setEnabled(True)
            self._regen_btn.setText("重新生成找回码")
            if isinstance(exc, WrongPasswordError):
                message = "密码不对，找回码没有改动。"
            elif isinstance(exc, (CryptoError, RecoveryError, ValueError)):
                message = str(exc)
            else:
                message = f"{type(exc).__name__}: {exc}"
            self._set_regen(f"失败：{message}", error=True)
            QMessageBox.critical(self, "没能生成", message)

        run_async(self, _work, on_done=_done, on_error=_failed)

    def _set_regen(self, text: str, *, error: bool = False) -> None:
        self._regen_status.setObjectName("Danger" if error else "Muted")
        self._regen_status.setText(text)
        self._regen_status.setVisible(bool(text))
        self._regen_status.style().unpolish(self._regen_status)
        self._regen_status.style().polish(self._regen_status)

    def _do_change_password(self) -> None:
        """改密码 = 换一把钥匙重新包住库密钥（不重加密成绩库）。

        ★ 走后台线程：``change_password`` 里面有两次 PBKDF2（验旧 + 派生新），
          主线程直接跑会让窗口僵住半秒多。
        """
        if not self._username:
            QMessageBox.warning(self, "还没有登录", "请先登录。")
            return

        username = self._username
        shown_name = self._display_name or username
        dialog = _ChangePasswordDialog(
            username,
            parent=self,
            can_use_recovery=recovery_info(self._store, username)["enabled"],
            display_name=shown_name,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if dialog.use_recovery:
            from ui.recover_dialog import RecoverDialog

            recovery = RecoverDialog(self._store, self._data_root, parent=self, username=username)
            if recovery.exec() == QDialog.DialogCode.Accepted:
                self._set_pwd_status(f"「{shown_name}」的密码已更新。")
            return
        old_password = dialog.old_password
        new_password = dialog.new_password
        if not old_password or not new_password:
            return

        self._pwd_btn.setEnabled(False)
        self._pwd_btn.setText("修改中…")
        self._set_pwd_status("正在校验旧密码并重新包裹库密钥…")

        def _work() -> str:
            # login 解出库密钥（也就验了旧密码），change_password 再换新的包裹
            session = self._store.login(username, old_password)
            self._store.change_password(session, old_password, new_password)
            return username

        def _done(name: str) -> None:
            self._pwd_btn.setEnabled(True)
            self._pwd_btn.setText("修改密码")
            # ★ 改密码通常就是为了把别人挡在外面；自动登录令牌是免密码入口，
            #   留着它等于门没锁。顺手清掉（不影响当前这次登录）。
            token_note = ""
            try:
                cleared = clear_token(self._data_root)
                if cleared:
                    token_note = "「自动登录」凭证已一并清除，下次启动需要重新输密码。"
            except Exception:  # noqa: BLE001 - 清不掉也要能继续用
                token_note = ""
            display_label = self._display_name or name
            self._set_pwd_status(f"「{display_label}」的密码已更新。{token_note}")
            QMessageBox.information(
                self,
                "密码已修改",
                f"账户「{display_label}」的密码已经改好。\n\n"
                "请使用新密码登录。此前保存的找回码仍可使用。\n"
                + (f"· {token_note}\n" if token_note else ""),
            )

        def _failed(exc: BaseException) -> None:
            self._pwd_btn.setEnabled(True)
            self._pwd_btn.setText("修改密码")
            if isinstance(exc, WrongPasswordError):
                message = "旧密码不对，密码没有改动。"
            elif isinstance(exc, (CryptoError, ValueError)):
                message = str(exc)
            else:
                message = f"{type(exc).__name__}: {exc}"
            self._set_pwd_status(f"失败：{message}", error=True)
            QMessageBox.critical(self, "没能修改", message)

        run_async(self, _work, on_done=_done, on_error=_failed)

    def _set_pwd_status(self, text: str, *, error: bool = False) -> None:
        self._pwd_status.setObjectName("Danger" if error else "Muted")
        self._pwd_status.setText(text)
        self._pwd_status.setVisible(bool(text))
        self._pwd_status.style().unpolish(self._pwd_status)
        self._pwd_status.style().polish(self._pwd_status)


def _archived_students(store, username):
    with ROSTER_WRITE_LOCK:
        return StudentStore(store=store, username=username).search(archived_only=True)


class _ArchiveManagementDialog(TaskDialog):
    restored = Signal()

    def __init__(self, parent, store, username):
        super().__init__(parent, "归档管理")
        self.resize(700, 500)
        self._store = store
        self._username = username
        self._rows = []
        self.body.addWidget(label("归档管理", "H2"))
        self._search = QLineEdit()
        self._search.setPlaceholderText("搜索姓名、学号或班级")
        self._search.setClearButtonEnabled(True)
        self.body.addWidget(self._search)
        self._table = QTableWidget(0, 3)
        self._table.setHorizontalHeaderLabels(("姓名", "学号", "班级"))
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._table.verticalHeader().setDefaultSectionSize(34)
        review_table(self._table)
        self.body.addWidget(self._table, 1)
        bottom = QHBoxLayout()
        bottom.addWidget(self.status, 1)
        bottom.addWidget(button("关闭", self.reject))
        self._restore = button("恢复到学生名单", self._restore_selected, "Primary")
        self._restore.setEnabled(False)
        bottom.addWidget(self._restore)
        self.body.addLayout(bottom)
        self._search.textChanged.connect(self._render)
        self._table.itemSelectionChanged.connect(self._update_restore)
        self.execute(lambda: _archived_students(store, username), self._show_rows, "正在读取归档…",
                     controls=(self._search, self._table))

    def _show_rows(self, rows):
        self._rows = rows
        self._render()

    def _render(self):
        needle = self._search.text().strip().casefold()
        rows = [(row["name"], row["student_id"].removeprefix("sid:"), row.get("class_name") or "")
                for row in self._rows]
        shown = [row for row in rows if any(needle in value.casefold() for value in row)]
        self._table.clearSelection()
        self._table.setRowCount(len(shown))
        for position, row in enumerate(shown):
            for column, value in enumerate(row):
                self._table.setItem(position, column, QTableWidgetItem(value or "—"))
        self._update_restore()
        self.status.setText(f"显示 {len(shown)} / {len(rows)} 人" if rows else "暂无归档学生。")

    def _update_restore(self):
        self._restore.setEnabled(bool(self._table.selectedItems()) and not self._busy)

    def _restore_selected(self):
        if not self._table.selectedItems():
            return
        sid = self._table.item(self._table.currentRow(), 1).text()

        def restore():
            with ROSTER_WRITE_LOCK:
                students = StudentStore(store=self._store, username=self._username)
                row = students.get(sid)
                if row is None:
                    raise ValueError("该学生已不存在，请关闭窗口后重新打开。")
                if row.get("archived"):
                    students.restore(sid)
            return _archived_students(self._store, self._username)

        def done(rows):
            self._show_rows(rows)
            self.status.setText("已恢复到学生名单。")
            self.restored.emit()

        self.execute(restore, done, "正在恢复…", controls=(self._search, self._table))


class _ChangePasswordDialog(QDialog):
    """改密码的小框：旧密码 / 新密码 / 确认新密码。

    密码只在内存里待一会儿：不落盘、不打日志、不进异常信息。
    """

    def __init__(
        self,
        username: str,
        parent: QWidget | None = None,
        *,
        can_use_recovery: bool = False,
        display_name: str = "",
    ) -> None:
        super().__init__(parent)
        self.use_recovery = False
        self.old_password = ""
        self.new_password = ""
        self.setWindowTitle("修改密码")
        self.setModal(True)
        self.setMinimumWidth(460)

        box = QVBoxLayout(self)
        box.setContentsMargins(22, 18, 22, 18)
        box.setSpacing(10)

        shown = (display_name or "").strip() or username
        title = QLabel(f"修改「{shown}」的密码")
        title.setObjectName("H2")
        title.setTextFormat(Qt.TextFormat.PlainText)
        box.addWidget(title)

        box.addWidget(QLabel("旧密码"))
        self._old = QLineEdit()
        self._old.setEchoMode(QLineEdit.EchoMode.Password)
        self._old.setMinimumHeight(36)
        box.addWidget(self._old)

        box.addWidget(QLabel("新密码"))
        self._new = QLineEdit()
        self._new.setEchoMode(QLineEdit.EchoMode.Password)
        self._new.setPlaceholderText(f"至少 {MIN_PASSWORD_LENGTH} 位")
        self._new.setMinimumHeight(36)
        box.addWidget(self._new)

        box.addWidget(QLabel("确认新密码"))
        self._new2 = QLineEdit()
        self._new2.setEchoMode(QLineEdit.EchoMode.Password)
        self._new2.setMinimumHeight(36)
        self._new2.returnPressed.connect(self._accept)
        box.addWidget(self._new2)

        buttons = QDialogButtonBox()
        if can_use_recovery:
            recovery = QPushButton("用找回码修改")
            recovery.setObjectName("Ghost")
            recovery.clicked.connect(self._choose_recovery)
            buttons.addButton(recovery, QDialogButtonBox.ButtonRole.ActionRole)
        cancel = QPushButton("取消")
        cancel.setObjectName("Ghost")
        cancel.clicked.connect(self.reject)
        buttons.addButton(cancel, QDialogButtonBox.ButtonRole.RejectRole)
        ok = QPushButton("确认修改")
        ok.setObjectName("Primary")
        ok.setDefault(True)
        ok.clicked.connect(self._accept)
        buttons.addButton(ok, QDialogButtonBox.ButtonRole.AcceptRole)
        box.addWidget(buttons)

    def _choose_recovery(self) -> None:
        self.use_recovery = True
        self.accept()

    def _accept(self) -> None:
        old = self._old.text()
        new = self._new.text()
        again = self._new2.text()
        if not old:
            QMessageBox.warning(self, "还差一点", "请输入旧密码。")
            return
        if len(new) < MIN_PASSWORD_LENGTH:
            QMessageBox.warning(
                self, "新密码太短", f"新密码至少 {MIN_PASSWORD_LENGTH} 位。"
            )
            return
        if new != again:
            QMessageBox.warning(self, "两次不一致", "两次输入的新密码不一样。")
            return
        if new == old:
            QMessageBox.warning(self, "没有变化", "新密码和旧密码一样，等于没改。")
            return
        self.old_password = old
        self.new_password = new
        self.accept()


class _PasswordDialog(QDialog):
    """要密码（能发信时再要一个邮箱）的小框。

    密码只在内存里待一会儿，不落盘、不打日志。
    """

    def __init__(
        self,
        username: str,
        *,
        ask_email: bool = True,
        display_name: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.password = ""
        self.email = ""
        self._ask_email = bool(ask_email)
        self.setWindowTitle("重新生成找回码")
        self.setModal(True)
        self.setMinimumWidth(460)

        box = QVBoxLayout(self)
        box.setContentsMargins(22, 18, 22, 18)
        box.setSpacing(10)

        shown = (display_name or "").strip() or username
        title = QLabel(f"确认是本人：{shown}")
        title.setObjectName("H2")
        title.setTextFormat(Qt.TextFormat.PlainText)
        box.addWidget(title)

        if self._ask_email:
            note_text = "新找回码发送成功后，旧找回码失效。"
        else:
            note_text = (
                "本机没有配置发信服务：新找回码生成后会直接显示在屏幕上，请当场保存。"
                "旧的立刻失效。"
            )
        note = QLabel(note_text)
        note.setObjectName("Muted")
        note.setWordWrap(True)
        box.addWidget(note)

        box.addWidget(QLabel("密码"))
        self._pass = QLineEdit()
        self._pass.setEchoMode(QLineEdit.EchoMode.Password)
        self._pass.setMinimumHeight(36)
        box.addWidget(self._pass)

        #: 邮箱框只在能真发信时才需要用；本地模式下不创建、不显示。
        self._email = QLineEdit()
        if self._ask_email:
            box.addWidget(QLabel("接收找回码的邮箱"))
            self._email.setPlaceholderText("you@163.com")
            self._email.setMinimumHeight(36)
            box.addWidget(self._email)

        buttons = QDialogButtonBox()
        cancel = QPushButton("取消")
        cancel.setObjectName("Ghost")
        cancel.clicked.connect(self.reject)
        buttons.addButton(cancel, QDialogButtonBox.ButtonRole.RejectRole)
        ok = QPushButton("生成并寄出" if self._ask_email else "生成找回码")
        ok.setObjectName("Primary")
        ok.setDefault(True)
        ok.clicked.connect(self._accept)
        buttons.addButton(ok, QDialogButtonBox.ButtonRole.AcceptRole)
        box.addWidget(buttons)

    def _accept(self) -> None:
        from core.recovery import EmailCodeError, normalize_email

        if not self._pass.text():
            QMessageBox.warning(self, "还差一点", "请输入密码。")
            return
        email = ""
        if self._ask_email:
            try:
                email = normalize_email(self._email.text())
            except EmailCodeError as exc:
                QMessageBox.warning(self, "邮箱不对", str(exc))
                return
        self.password = self._pass.text()
        self.email = email
        self.accept()


# ---------------------------------------------------------------------------
# 自检
# ---------------------------------------------------------------------------


def password_length_consistent() -> bool:
    """本页的密码长度下限和登录/注册页是不是同一个数。

    ★ 为什么不直接 ``from ui.login_window import MIN_PASSWORD_LENGTH``：
      ``ui.login_window`` 会（延迟地）import 本模块所在的页面树，写在文件头上
      会成环。所以这里在**函数里**延迟 import，只给自检用。
      两个数字一旦漂开（注册要 8 位、改密码只要 4 位），就是给自己开后门。
    """
    from ui.login_window import MIN_PASSWORD_LENGTH as OTHER

    return OTHER == MIN_PASSWORD_LENGTH
