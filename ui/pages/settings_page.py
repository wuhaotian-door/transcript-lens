"""设置页。管理成绩导出、GPA 换算、软件更新和成绩库。

* 导出     → :mod:`core.exporter`（明文版 / 脱敏版两个按钮）
* 删除成绩库 → :func:`core.database.clear_library`，**先盘点 → 二次确认 → 才删**
  （v1.9.1 修掉了"导入完成绩还说没有成绩库"那个误报：判据从"文件在不在"改成
  "``grade_history`` 表里真有没有记录 / 侧写 / 快照"）
* GPA 规则 → :mod:`core.gpa`（内置及用户自定义方案）
* 更新     → :mod:`core.updater`，**只在点按钮时**联网一次，不自动下载

★ **本页没有激活码卡片**（v1.8 已删除整套激活码系统）。见
  `docs/DEV_SUMMARY.md` §16.1。
  注册登录即全部功能可用，本页不再有、也不许再加任何形式的「解锁」输入框。

★ 界面文案一律纯文本：**不出现 Markdown 记号**（AGENTS §24，运行时闸门会扫）。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QHeaderView,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.ai.model_downloader import model_dir
from core.crypto_store import CryptoError, CryptoStore
from core.database import clear_library, library_inventory
from core.sensitive_vault import LOCK_CHOICES
from core.exporter import (
    export_anonymized_xlsx,
    export_deidentified_report,
    export_encrypted_archive,
    export_plain_xlsx,
)
from core.full_export import (
    ARCHIVE_SUFFIX,
    ExportAccount,
    ExportResult as FullExportResult,
    MODE_ENCRYPTED,
    PASSPHRASE_MIN_LEN,
    REPORT_SUFFIX,
    STATUS_EMPTY,
    STATUS_FAILED,
    STATUS_LOCKED,
    STATUS_OK,
    validate_export_destination,
)
from core import update_apply
from core.gpa import (
    DEFAULT_SCHEME, MAX_CUSTOM_SCHEMES, SchemeError, custom_id, grade_point,
    load_settings, resolve_scheme, save_settings, scheme_options, validate_scheme,
)
from core.updater import (
    CURRENT_VERSION,
    GITHUB_RELEASES_PAGE,
    STATUS_ERROR,
    UpdateCheck,
    check_for_update,
)
from ui.materials import (
    BreathingIndicator,
    load_appearance_prefs,
    make_glass_card,
    make_page_hero,
    set_appearance_prefs,
)
from ui.update_dialog import (
    ModuleChoiceDialog,
    ask_restart,
    download_release,
    plan_from_release,
)
from ui.workers import run_async
from ui.workbench_widgets import TaskDialog

__all__ = [
    "FullExportArchiveDialog",
    "SettingsPage",
    "clear_confirm_text",
    "clear_summary_text",
    "format_full_export_manifest",
]

_EXPORT_STATUS_LABELS: dict[str, str] = {
    STATUS_OK: "已导出",
    STATUS_EMPTY: "无数据",
    STATUS_LOCKED: "敏感库未解锁（已跳过）",
    STATUS_FAILED: "读取失败",
}


def format_full_export_manifest(result: FullExportResult) -> str:
    """将全量导出的逐域清单整理为纯文本摘要（供界面状态与回执弹窗展示）。"""
    lines: list[str] = [
        f"导出文件：{result.path}",
        f"导出时间：{result.exported_at}",
        f"覆盖在册/归档学生：{result.students} 人",
    ]
    if result.mode != MODE_ENCRYPTED:
        lines.append("已按单次随机代号完成脱敏处理，不含姓名、学号、联系方式与自由文本。")
    elif result.redacted_keys:
        lines.append(f"已自动剔除 {result.redacted_keys} 项凭据与密钥字段。")
    lines.append("")
    lines.append("逐域清单：")
    for item in result.domains:
        state = _EXPORT_STATUS_LABELS.get(item.status, item.status)
        if item.status == STATUS_OK:
            lines.append(f"· {item.label}：{state}（{item.files} 个文件，{item.records} 条记录）")
        else:
            lines.append(f"· {item.label}：{state}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 清库的两段界面文案（**纯函数**，pytest 直接可测，不碰 Qt）
# ---------------------------------------------------------------------------


def clear_confirm_text(inventory: dict[str, Any]) -> str:
    """「删除成绩库」的确认文案 —— **把要删的东西一条条写出来**。

    ★ 不许只说"清空成绩库"就开删：成绩、侧写、归档快照是三类不同的数据，
      用户点确认之前必须看得见自己将失去什么（AGENTS §30 第 4 条同源：
      删用户数据必须是用户主动、且知道自己在删什么）。
    """
    lines: list[str] = []
    rows = int(inventory.get("grade_rows") or 0)
    profiles = int(inventory.get("profile_rows") or 0)
    files = list(inventory.get("files") or [])
    if rows:
        lines.append(f"· 成绩记录 {rows} 条（grade_history）")
    if profiles:
        lines.append(f"· 学生侧写 {profiles} 份（student_profiles）")
    if inventory.get("archive"):
        lines.append("· 成长档案快照 1 份（archive.json.enc）")
    classes = list(inventory.get("class_files") or [])
    if classes:
        lines.append(f"· 班级成绩快照 {len(classes)} 份（{classes[0]} 等）")
    legacy = list(inventory.get("legacy_files") or [])
    if legacy:
        lines.append("· 旧版本残留的加密文件 " + "、".join(legacy))
    if rows or profiles:
        lines.append("· 已保存的 AI 侧写正文（如果勾选了上面的选项）")
    if files:
        lines.append("· 磁盘上的加密文件 " + str(len(files)) + " 个")
    if not lines:
        return "没有找到可删除的数据。"
    # ★ v1.9.2：聊天缓存（u_<uid>/cache/chat_history_<学号>.json.enc）由
    #   core.database.clear_library 一并清掉 —— 确认弹窗必须如实写出来，
    #   不能删了用户不知道（AGENTS §34：聊天历史按学生落盘）。
    lines.append("· 该生的 AI 聊天缓存也会一并清除")
    return "将删除本账户的下列数据：\n" + "\n".join(dict.fromkeys(lines))


def clear_summary_text(report: dict[str, Any]) -> str:
    """清完之后的回执（**写清删了多少**，不要只说"已清空"）。"""
    rows = int(report.get("grade_rows") or 0)
    profiles = int(report.get("profile_rows") or 0)
    files = len(list(report.get("files") or []))
    parts: list[str] = []
    if rows:
        parts.append(f"成绩记录 {rows} 条")
    if profiles:
        parts.append(f"侧写 {profiles} 份")
    if files:
        parts.append(f"加密文件 {files} 个")
    failed = list(report.get("failed") or [])
    text = "已删除：" + "、".join(parts) + "。" if parts else "没有任何数据被删除。"
    if failed:
        text += "\n没删掉的：" + "；".join(failed)
    return text


def _normalize_export_target(raw_path: str, suffix: str) -> Path:
    target = Path(raw_path.strip())
    if target.suffix.lower() != suffix:
        target = target.with_suffix(suffix)
    return target


def _prepare_export_destination(
    parent: QWidget,
    raw_path: str,
    suffix: str,
    *,
    store: CryptoStore,
    on_invalid: Callable[[str], None] | None = None,
) -> tuple[Path, bool] | None:
    text = (raw_path or "").strip()
    if not text:
        return None
    target = _normalize_export_target(text, suffix)
    try:
        target = validate_export_destination(target, suffix, store=store)
    except ValueError as exc:
        if on_invalid is not None:
            on_invalid(str(exc))
        return None
    allow_overwrite = False
    if target.exists():
        answer = QMessageBox.question(
            parent,
            "确认覆盖文件",
            f"目标文件已存在：\n{target}\n\n是否确认覆盖该文件？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return None
        allow_overwrite = True
    return target, allow_overwrite


class GpaSchemeDialog(QDialog):
    """编辑分档或线性换算并预览单科绩点。"""

    def __init__(self, definition: dict[str, Any] | None, parent: QWidget) -> None:
        super().__init__(parent)
        source = definition or {}
        self._scheme_id = source.get("id") or custom_id()
        self.setWindowTitle("编辑 GPA 方案" if definition else "新建 GPA 方案")
        self.resize(520, 560)
        box = QVBoxLayout(self)

        form = QFormLayout()
        self._name = QLineEdit(source.get("name", ""))
        self._name.setMaxLength(40)
        form.addRow("方案名称", self._name)
        self._mode = QComboBox()
        self._mode.addItem("分档换算", "table")
        self._mode.addItem("线性换算", "linear")
        self._mode.setCurrentIndex(self._mode.findData(source.get("kind", "table")))
        form.addRow("换算方式", self._mode)
        self._precision = QSpinBox()
        self._precision.setRange(0, 6)
        self._precision.setValue(source.get("round", 2))
        form.addRow("显示小数位数", self._precision)
        box.addLayout(form)

        self._modes = QStackedWidget()
        table_page = QWidget()
        table_box = QVBoxLayout(table_page)
        table_box.setContentsMargins(0, 0, 0, 0)
        self._rows = QTableWidget(0, 2)
        self._rows.setHorizontalHeaderLabels(("最低分（含）", "绩点"))
        self._rows.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._rows.setMinimumHeight(145)
        for floor, point in source.get("rows", ((90, 4), (60, 1), (0, 0))):
            self._insert_row(self._rows.rowCount(), str(floor), str(point))
        table_box.addWidget(self._rows, 1)
        actions = QHBoxLayout()
        add = QPushButton("增加一档")
        add.clicked.connect(self._add_row)
        actions.addWidget(add)
        remove = QPushButton("删除所选档")
        remove.clicked.connect(self._remove_row)
        actions.addWidget(remove)
        actions.addStretch()
        table_box.addLayout(actions)
        self._modes.addWidget(table_page)

        linear_page = QWidget()
        linear = QFormLayout(linear_page)
        linear.setContentsMargins(0, 0, 0, 0)
        self._linear = {}
        for key, caption, default in (
            ("a", "系数（乘以成绩）", 0.1), ("b", "截距（加到结果）", -5),
            ("min_point", "最低绩点", 0), ("max_point", "最高绩点", 5),
        ):
            field = QLineEdit(str(source.get(key, default)))
            linear.addRow(caption, field)
            self._linear[key] = field
            field.textChanged.connect(self._refresh)
        self._modes.addWidget(linear_page)
        self._modes.setCurrentIndex(self._mode.currentIndex())
        box.addWidget(self._modes, 1)

        preview = QFormLayout()
        mapping = "，".join(f"{label}={score:g}" for label, score in source.get("grade_map", {}).items())
        self._mapping = QLineEdit(mapping)
        self._mapping.setPlaceholderText("例如 优=95，良=85（选填）")
        preview.addRow("等级映射", self._mapping)
        self._sample = QLineEdit("85")
        self._result = QLabel()
        preview.addRow("试算成绩", self._sample)
        preview.addRow("试算绩点", self._result)
        box.addLayout(preview)
        feedback = QScrollArea()
        feedback.setWidgetResizable(True)
        feedback.setFrameShape(QFrame.Shape.NoFrame)
        feedback.setMaximumHeight(82)
        self._errors = QLabel()
        self._errors.setStyleSheet("color: #B42318;")
        self._errors.setTextFormat(Qt.TextFormat.PlainText)
        self._errors.setWordWrap(True)
        feedback.setWidget(self._errors)
        box.addWidget(feedback)

        self._buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        self._buttons.button(QDialogButtonBox.StandardButton.Save).setText("保存")
        self._buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)
        box.addWidget(self._buttons)

        self._mode.currentIndexChanged.connect(self._modes.setCurrentIndex)
        self._mode.currentIndexChanged.connect(self._refresh)
        for field in (self._name, self._mapping, self._sample):
            field.textChanged.connect(self._refresh)
        self._precision.valueChanged.connect(self._refresh)
        self._rows.itemChanged.connect(self._refresh)
        self._refresh()

    def _insert_row(self, row: int, floor: str, point: str) -> None:
        self._rows.insertRow(row)
        self._rows.setItem(row, 0, QTableWidgetItem(floor))
        self._rows.setItem(row, 1, QTableWidgetItem(point))

    def _add_row(self) -> None:
        row = max(0, self._rows.rowCount() - 1)
        self._insert_row(row, "", "")
        self._rows.setCurrentCell(row, 0)
        self._rows.editItem(self._rows.item(row, 0))
        self._refresh()

    def _remove_row(self) -> None:
        row = self._rows.currentRow()
        if row >= 0:
            self._rows.removeRow(row)
            self._refresh()

    def definition(self) -> dict[str, Any]:
        kind = self._mode.currentData()
        data = {"id": self._scheme_id, "name": self._name.text(),
                "kind": kind, "round": self._precision.value()}
        if kind == "table":
            data["rows"] = [
                tuple(self._rows.item(row, col).text() if self._rows.item(row, col) else ""
                      for col in range(2))
                for row in range(self._rows.rowCount())
            ]
        else:
            data.update({key: field.text() for key, field in self._linear.items()})
        if self._mapping.text().strip():
            mapping = {}
            for entry in self._mapping.text().replace("，", ",").split(","):
                label, _, score = entry.partition("=")
                if not label.strip() or not score.strip() or label.strip() in mapping:
                    raise SchemeError("等级映射格式为「优=95，良=85」，每个等级只填写一次。")
                mapping[label.strip()] = score.strip()
            data["grade_map"] = mapping
        return data

    def _validated(self) -> dict[str, Any] | None:
        try:
            data = self.definition()
            errors = validate_scheme(data)
        except SchemeError as exc:
            errors = [str(exc)]
        self._errors.setText("\n".join(errors))
        self._buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(not errors)
        return data if not errors else None

    def _refresh(self) -> None:
        data = self._validated()
        point = grade_point(self._sample.text(), data) if data else None
        self._result.setText("—" if point is None else f"{point:.{data['round']}f}")

    def accept(self) -> None:
        if self._validated() is not None:
            super().accept()

class FullExportArchiveDialog(TaskDialog):
    """全量加密归档导出对话框：二次鉴权登录密码 + 敏感库同步校验 + 独立导出口令。"""

    def __init__(
        self,
        parent: QWidget,
        store: CryptoStore,
        username: str,
        vault: Any,
        *,
        choose_destination: Callable[[], str] | None = None,
    ) -> None:
        super().__init__(parent, "全量加密归档导出")
        self._store = store
        self._username = username
        self._vault = vault
        self._choose_destination = choose_destination or self._default_destination
        self.result: FullExportResult | None = None
        self.unlocked_vault = False
        self.resize(520, 410)

        vault_locked = not bool(vault is not None and getattr(vault, "unlocked", False))
        intro_text = (
            "导出当前账户的全部业务数据为独立加密归档（不含登录凭据、会话令牌、找回材料与 API 密钥）。"
        )
        if vault_locked:
            intro_text += "\n当前学生敏感资料库已锁定，校验登录密码后将同步完成敏感库校验。"
        intro = QLabel(intro_text)
        intro.setObjectName("Muted")
        intro.setWordWrap(True)
        intro.setTextFormat(Qt.TextFormat.PlainText)
        self.body.addWidget(intro)

        form = QFormLayout()
        form.setSpacing(10)
        self.account_password = QLineEdit()
        self.account_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.account_password.setPlaceholderText("输入当前登录密码以完成二次鉴权")
        form.addRow("当前登录密码", self.account_password)

        self.export_passphrase = QLineEdit()
        self.export_passphrase.setEchoMode(QLineEdit.EchoMode.Password)
        self.export_passphrase.setPlaceholderText(f"至少 {PASSPHRASE_MIN_LEN} 位，首尾无空格，不能与登录密码相同")
        form.addRow("独立导出口令", self.export_passphrase)

        self.confirm_passphrase = QLineEdit()
        self.confirm_passphrase.setEchoMode(QLineEdit.EchoMode.Password)
        self.confirm_passphrase.setPlaceholderText("再次输入独立导出口令")
        form.addRow("确认导出口令", self.confirm_passphrase)
        self.body.addLayout(form)

        self.validation_label = QLabel("")
        self.validation_label.setObjectName("Danger")
        self.validation_label.setWordWrap(True)
        self.validation_label.setTextFormat(Qt.TextFormat.PlainText)
        self.validation_label.hide()
        self.body.addWidget(self.validation_label)
        self.body.addWidget(self.status)

        actions = QHBoxLayout()
        actions.addStretch(1)
        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setObjectName("Ghost")
        self.cancel_btn.setMinimumHeight(36)
        self.cancel_btn.clicked.connect(self.reject)
        actions.addWidget(self.cancel_btn)

        self.export_btn = QPushButton("选择位置并导出")
        self.export_btn.setObjectName("Primary")
        self.export_btn.setMinimumHeight(36)
        self.export_btn.clicked.connect(self._on_submit)
        actions.addWidget(self.export_btn)
        self.body.addLayout(actions)

        for field in (self.account_password, self.export_passphrase, self.confirm_passphrase):
            field.textChanged.connect(self._clear_validation)

    def _clear_validation(self) -> None:
        self.validation_label.hide()
        self.validation_label.setText("")

    def _show_error(self, message: str) -> None:
        self.validation_label.setText(message)
        self.validation_label.show()

    def _default_destination(self) -> str:
        default_name = f"朝夕工作台_全量归档_{date.today().isoformat()}.enc"
        path, _filter = QFileDialog.getSaveFileName(
            self,
            "导出全量加密归档",
            default_name,
            "全量加密归档 (*.enc)",
            "",
            QFileDialog.Option.DontConfirmOverwrite,
        )
        return path

    def _validate_inputs(self) -> tuple[str, str] | None:
        pwd = self.account_password.text()
        phrase = self.export_passphrase.text()
        confirm = self.confirm_passphrase.text()
        if not pwd:
            self._show_error("请输入当前账户登录密码。")
            return None
        if len(phrase) < PASSPHRASE_MIN_LEN:
            self._show_error(f"独立导出口令至少需要 {PASSPHRASE_MIN_LEN} 个字符。")
            return None
        if phrase.strip() != phrase:
            self._show_error("独立导出口令首尾不能有空格。")
            return None
        if phrase == pwd:
            self._show_error("独立导出口令不能与当前登录密码相同。")
            return None
        if phrase != confirm:
            self._show_error("两次输入的独立导出口令不一致。")
            return None
        return pwd, phrase

    def _on_submit(self) -> None:
        validated = self._validate_inputs()
        if validated is None:
            return
        pwd, phrase = validated
        raw_path = (self._choose_destination() or "").strip()
        if not raw_path:
            return
        prepared = _prepare_export_destination(
            self,
            raw_path,
            ARCHIVE_SUFFIX,
            store=self._store,
            on_invalid=self._show_error,
        )
        if prepared is None:
            return
        dest, allow_overwrite = prepared

        def work() -> tuple[FullExportResult, bool]:
            did_unlock = False
            if self._vault is not None and not getattr(self._vault, "unlocked", False):
                self._vault.unlock(pwd)
                did_unlock = True
            account = ExportAccount(store=self._store, username=self._username, vault=self._vault)
            exported = export_encrypted_archive(
                dest,
                account_context=account,
                account_password=pwd,
                export_passphrase=phrase,
                allow_overwrite=allow_overwrite,
            )
            return exported, did_unlock

        def done(payload: tuple[FullExportResult, bool]) -> None:
            exported, did_unlock = payload
            self.result = exported
            self.unlocked_vault = did_unlock
            self.accept()

        def failed(exc: BaseException) -> None:
            self._show_error(str(exc))

        self.execute(
            work,
            done,
            "正在完成二次鉴权并加密导出全部业务数据…",
            controls=(self.account_password, self.export_passphrase, self.confirm_passphrase),
            on_error=failed,
        )


class SettingsPage(QWidget):
    """设置页。

    Args:
        store: 加密存储（用来定位本用户的载荷文件）。
        root: 数据根目录；``None`` = 默认 AppData。
    """

    #: 「删除成绩库」真的删完之后的广播：``(成绩条数, 侧写份数, 删掉的加密文件数)``。
    #:
    #: ★ 档案页 / 智育分析页接到它就该 ``reload()`` —— 数据层已经干净了，
    #:   界面不刷新会继续显示一份"已经删掉的成绩"（AGENTS §18：一处真源 + 信号刷新）。
    library_cleared = Signal(int, int, int)
    student_data_cleared = Signal()
    gpa_scheme_changed = Signal(str)
    vault_state_changed = Signal()

    def __init__(
        self,
        store: CryptoStore | None = None,
        root: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._data_root = root
        self._store = store if store is not None else CryptoStore(root)
        self._username = ""
        self.vault = None
        self._last_vault_unlocked = False
        self.data_bus = None
        self._gpa_settings = load_settings()
        #: 由主窗口注入：返回当前要导出的记录列表（可能为空）
        self._export_provider: Callable[[], list[dict[str, Any]]] | None = None
        #: 更新检查正在进行中（防止连点，也防止回调里重复开弹窗）
        self._checking = False
        self._build()

    # ---------------------------------------------------------------- 外部
    def set_user(self, username: str) -> None:
        self._username = username or ""
        self._gpa_settings = load_settings(self._store, self._username)
        self._sync_gpa_card()
        self._sync_privacy_card()
        logged_in = bool(self._username)
        if hasattr(self, "_full_archive_btn"):
            self._full_archive_btn.setEnabled(logged_in)
        if hasattr(self, "_full_report_btn"):
            self._full_report_btn.setEnabled(logged_in)

    def set_export_provider(self, provider: Callable[[], list[dict[str, Any]]]) -> None:
        self._export_provider = provider

    # ---------------------------------------------------------------- 搭界面
    def _build(self) -> None:
        """排列导出、GPA、更新和成绩库操作。"""
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self._scroll = QScrollArea()
        self._scroll.setObjectName("PageScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        outer.addWidget(self._scroll)

        body = QWidget()
        self._scroll.setWidget(body)

        box = QVBoxLayout(body)
        box.setContentsMargins(24, 20, 24, 20)
        box.setSpacing(15)

        hero = make_page_hero()
        hero_row = QHBoxLayout(hero)
        hero_row.setContentsMargins(20, 16, 20, 16)
        hero_row.setSpacing(12)
        hero_col = QVBoxLayout()
        hero_col.setSpacing(3)
        hero_title_row = QHBoxLayout()
        hero_title_row.setSpacing(8)
        hero_title_row.addWidget(BreathingIndicator("primary", size=11))
        title = QLabel("设置")
        title.setObjectName("PageHeroTitle")
        hero_title_row.addWidget(title)
        hero_title_row.addStretch(1)
        hero_col.addLayout(hero_title_row)
        hero_sub = QLabel("统一配置成绩导出、GPA 换算、规章知识库、晨雾外观与隐私安全")
        hero_sub.setObjectName("PageHeroSub")
        hero_sub.setWordWrap(True)
        hero_col.addWidget(hero_sub)
        hero_row.addLayout(hero_col, 1)
        hero_badge = QLabel(f"v{CURRENT_VERSION}")
        hero_badge.setObjectName("HeroBadge")
        hero_row.addWidget(hero_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        box.addWidget(hero)

        # --- 导出 ---
        exp_card = make_glass_card(object_name="GlassCard", reveal=True, tone="primary")
        exp = QVBoxLayout(exp_card)
        exp.setContentsMargins(24, 20, 24, 20)
        exp.setSpacing(12)

        full_row = QHBoxLayout()
        full_text = QVBoxLayout()
        full_text.setSpacing(4)
        full_title = QLabel("一键导出全部数据")
        full_title.setObjectName("H2")
        full_text.addWidget(full_title)
        full_note = QLabel(
            "直接读取当前账户学生名册、历学期成绩、学年奖学金、侧写意愿、心理谈话及课表抽签历史，"
            "提供独立口令加密归档（.enc）与随机代号脱敏汇总报表（.xlsx）。"
        )
        full_note.setObjectName("Muted")
        full_note.setWordWrap(True)
        full_note.setTextFormat(Qt.TextFormat.PlainText)
        full_text.addWidget(full_note)
        full_row.addLayout(full_text, 1)

        self._full_archive_btn = QPushButton("全量加密归档")
        self._full_archive_btn.setObjectName("Primary")
        self._full_archive_btn.setAccessibleName("全量加密归档导出")
        self._full_archive_btn.setToolTip("二次鉴权后使用独立导出口令打包加密全部业务数据（不含账号凭据与密钥）")
        self._full_archive_btn.setMinimumHeight(38)
        self._full_archive_btn.clicked.connect(self._do_full_encrypted_export)
        full_row.addWidget(self._full_archive_btn)

        self._full_report_btn = QPushButton("脱敏汇总报表")
        self._full_report_btn.setObjectName("Ghost")
        self._full_report_btn.setAccessibleName("脱敏汇总报表导出")
        self._full_report_btn.setToolTip("生成按单次随机代号脱敏的多表汇总 Excel，不含姓名、学号与自由文本")
        self._full_report_btn.setMinimumHeight(38)
        self._full_report_btn.clicked.connect(self._do_full_deidentified_export)
        full_row.addWidget(self._full_report_btn)
        exp.addLayout(full_row)

        exp_sep = QFrame()
        exp_sep.setFixedHeight(1)
        exp_sep.setObjectName("AccountDivider")
        exp.addWidget(exp_sep)

        exp_title = QLabel("当前智育分析表导出")
        exp_title.setObjectName("H3")
        exp_row = QHBoxLayout()
        exp_text = QVBoxLayout()
        exp_text.setSpacing(4)
        exp_text.addWidget(exp_title)
        exp_note = QLabel("将当前智育分析结果导出为 Excel，支持含姓名版或脱敏版。")
        exp_note.setObjectName("Muted")
        exp_note.setWordWrap(True)
        exp_text.addWidget(exp_note)
        exp_row.addLayout(exp_text, 1)
        plain = QPushButton("含姓名版")
        plain.setToolTip("导出含学生姓名的 Excel 文件")
        plain.setObjectName("Ghost")
        plain.setMinimumHeight(38)
        plain.clicked.connect(lambda: self._do_export(anonymized=False))
        exp_row.addWidget(plain)

        masked = QPushButton("脱敏版")
        masked.setToolTip("导出移除姓名和学号的 Excel 文件")
        masked.setObjectName("Ghost")
        masked.setMinimumHeight(38)
        masked.clicked.connect(lambda: self._do_export(anonymized=True))
        exp_row.addWidget(masked)
        exp.addLayout(exp_row)

        self._exp_status = QLabel("")
        self._exp_status.setObjectName("Muted")
        self._exp_status.setWordWrap(True)
        self._exp_status.setTextFormat(Qt.TextFormat.PlainText)
        self._exp_status.hide()
        exp.addWidget(self._exp_status)
        box.addWidget(exp_card)

        # --- 删除成绩库 ---
        clr_card = make_glass_card(object_name="GlassCard", reveal=True, tone="primary")
        clr = QVBoxLayout(clr_card)
        clr.setContentsMargins(24, 20, 24, 20)
        clr.setSpacing(10)

        clr_title = QLabel("清除数据")
        clr_title.setObjectName("H2")
        clr.addWidget(clr_title)
        clr_row = QHBoxLayout()
        clear_note = QLabel("清除当前账户的学生资料、成绩和本机托管副本。")
        clear_note.setWordWrap(True)
        clr_row.addWidget(clear_note, 1)
        clear_btn = QPushButton("清除数据")
        clear_btn.setObjectName("Danger")
        clear_btn.setMinimumHeight(38)
        clear_btn.clicked.connect(self._do_clear_student_data)
        clr_row.addWidget(clear_btn)
        clr.addLayout(clr_row)
        self._clear_profiles_box = QCheckBox()
        self._clear_profiles_box.setChecked(True)
        self._clear_profiles_box.hide()

        self._clr_status = QLabel("")
        self._clr_status.setObjectName("Muted")
        self._clr_status.setWordWrap(True)
        self._clr_status.hide()
        clr.addWidget(self._clr_status)
        box.addWidget(self._build_gpa_card())

        from ui.workbench_widgets import button, label

        kb_card = make_glass_card(object_name="GlassCard", reveal=True, tone="primary")
        kb_box = QVBoxLayout(kb_card)
        kb_box.setContentsMargins(24, 20, 24, 20)
        kb_box.setSpacing(6)
        kb = QHBoxLayout()
        kb_text = QVBoxLayout()
        kb_text.setSpacing(4)
        kb_text.addWidget(label("规章制度知识库", "H2"))
        kb_note = QLabel("导入并管理学校规章文档，供工作台与 AI 辅导在回答时结合参考。")
        kb_note.setObjectName("Muted")
        kb_note.setWordWrap(True)
        kb_text.addWidget(kb_note)
        kb.addLayout(kb_text, 1)
        kb.addWidget(button("管理知识库", self._open_knowledge))
        kb_box.addLayout(kb)
        box.addWidget(kb_card)
        box.addWidget(self._build_appearance_card())
        box.addWidget(self._build_privacy_card())
        box.addWidget(self._build_update_card())
        box.addWidget(clr_card)
        box.addStretch(1)

    # ---------------------------------------------------------------- 外观与动效
    def _build_appearance_card(self) -> QFrame:
        card = make_glass_card(object_name="GlassCard", reveal=True, tone="amber")
        box = QVBoxLayout(card)
        box.setContentsMargins(24, 20, 24, 20)
        box.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("外观与动效")
        title.setObjectName("H2")
        head.addWidget(title, 1)

        self._appearance_dot = BreathingIndicator("primary", size=12)
        head.addWidget(self._appearance_dot)
        box.addLayout(head)

        prefs = load_appearance_prefs(self._data_root)
        self._ambient_box = QCheckBox("启用晨雾材质与微光高光")
        self._ambient_box.setChecked(prefs.ambient_materials)
        self._ambient_box.toggled.connect(self._on_appearance_changed)
        box.addWidget(self._ambient_box)

        self._breathing_box = QCheckBox("启用轻呼吸动效")
        self._breathing_box.setChecked(prefs.breathing_motion)
        self._breathing_box.toggled.connect(self._on_appearance_changed)
        box.addWidget(self._breathing_box)

        self._intro_box = QCheckBox("开屏动画（登录页与工作台，点击可跳过）")
        self._intro_box.setChecked(prefs.startup_animation)
        self._intro_box.toggled.connect(self._save_intro)
        box.addWidget(self._intro_box)

        note = QLabel(
            "开启后在侧栏、工作台横幅与卡片呈现柔和材质层次和轻呼吸微光；"
            "窗口失焦、最小化或隐藏时动效自动暂停，不额外占用后台资源。"
        )
        note.setObjectName("Muted")
        note.setWordWrap(True)
        note.setTextFormat(Qt.TextFormat.PlainText)
        box.addWidget(note)

        self._appearance_status = QLabel("")
        self._appearance_status.setObjectName("Muted")
        self._appearance_status.setWordWrap(True)
        self._appearance_status.setTextFormat(Qt.TextFormat.PlainText)
        self._appearance_status.hide()
        box.addWidget(self._appearance_status)
        self._refresh_appearance_indicator(prefs.ambient_materials, prefs.breathing_motion)
        return card

    def _refresh_appearance_indicator(self, ambient: bool, breathing: bool) -> None:
        if not hasattr(self, "_appearance_dot"):
            return
        if ambient and breathing:
            self._appearance_dot.set_tone("primary")
        elif ambient or breathing:
            self._appearance_dot.set_tone("amber")
        else:
            self._appearance_dot.set_tone("muted")

    def _save_intro(self, enabled: bool) -> None:
        set_appearance_prefs(startup_animation=enabled, root=self._data_root)
        self._appearance_status.setText("已开启登录页与工作台动画。" if enabled else "已关闭开屏动画。")
        self._appearance_status.show()

    def _on_appearance_changed(self) -> None:
        ambient = self._ambient_box.isChecked()
        breathing = self._breathing_box.isChecked()
        set_appearance_prefs(
            ambient_materials=ambient,
            breathing_motion=breathing,
            root=self._data_root,
            persist=True,
        )
        self._refresh_appearance_indicator(ambient, breathing)
        if ambient and breathing:
            text = "已开启晨雾材质与轻呼吸动效。"
        elif ambient:
            text = "已开启晨雾材质，呼吸动效已暂停。"
        elif breathing:
            text = "已关闭材质高光，仅保留状态光点呼吸。"
        else:
            text = "已切换为静默极简外观。"
        self._appearance_status.setText(text)
        self._appearance_status.show()

    # ---------------------------------------------------------------- 隐私与安全
    def _build_privacy_card(self) -> QFrame:
        card = make_glass_card(object_name="GlassCard", reveal=True, tone="verification")
        box = QVBoxLayout(card)
        box.setContentsMargins(24, 20, 24, 20)
        box.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)
        self._privacy_dot = BreathingIndicator("muted", size=10)
        head.addWidget(self._privacy_dot)
        title = QLabel("隐私与安全")
        title.setObjectName("H2")
        head.addWidget(title, 1)

        self._lock_state_label = QLabel("学生敏感资料：已锁定")
        self._lock_state_label.setObjectName("Muted")
        head.addWidget(self._lock_state_label)
        head.addSpacing(10)

        self._lock_now_btn = QPushButton("立即锁定")
        self._lock_now_btn.setObjectName("Ghost")
        self._lock_now_btn.setMinimumHeight(38)
        self._lock_now_btn.clicked.connect(self._lock_vault_now)
        head.addWidget(self._lock_now_btn)
        box.addLayout(head)

        auto_row = QHBoxLayout()
        auto_label = QLabel("自动锁定")
        auto_row.addWidget(auto_label)
        self._lock_minutes_box = QComboBox()
        for minutes in LOCK_CHOICES:
            self._lock_minutes_box.addItem(f"{minutes} 分钟", minutes)
        self._lock_minutes_box.setMinimumHeight(34)
        self._lock_minutes_box.setCurrentIndex(1)
        self._lock_minutes_box.currentIndexChanged.connect(self._on_lock_minutes_changed)
        auto_row.addWidget(self._lock_minutes_box)
        auto_row.addStretch(1)
        box.addLayout(auto_row)

        note = QLabel(
            "照片、联系方式、谈话记录与人工总结使用登录密码派生的密钥加密，只保存在本机。"
            "复制完整号码后 60 秒自动清空剪贴板。"
        )
        note.setObjectName("Muted")
        note.setWordWrap(True)
        note.setTextFormat(Qt.TextFormat.PlainText)
        box.addWidget(note)

        self._privacy_status = QLabel("")
        self._privacy_status.setObjectName("Muted")
        self._privacy_status.setWordWrap(True)
        self._privacy_status.setTextFormat(Qt.TextFormat.PlainText)
        self._privacy_status.hide()
        box.addWidget(self._privacy_status)

        self._privacy_timer = QTimer(self, interval=1000)
        self._privacy_timer.timeout.connect(self._refresh_privacy_status)
        self._privacy_timer.start()
        self._sync_privacy_card()
        return card

    def _set_privacy_status(self, text: str) -> None:
        self._privacy_status.setText(text)
        self._privacy_status.setVisible(bool(text))

    def _sync_privacy_card(self) -> None:
        if not hasattr(self, "_lock_minutes_box"):
            return
        self._set_privacy_status("")
        self._last_vault_unlocked = bool(self.vault is not None and self.vault.unlocked)
        if self.vault is not None:
            idx = self._lock_minutes_box.findData(self.vault.lock_minutes)
            if idx >= 0:
                with QSignalBlocker(self._lock_minutes_box):
                    self._lock_minutes_box.setCurrentIndex(idx)
        self._refresh_privacy_status(emit_change=False)

    def sync_vault_state(self) -> None:
        """供主窗统一联动调用的锁态刷新，不重复广播信号。"""
        self._refresh_privacy_status(emit_change=False)

    def _refresh_privacy_status(self, *, emit_change: bool = True) -> None:
        if not hasattr(self, "_lock_state_label"):
            return
        unlocked = bool(self.vault is not None and self.vault.unlocked)
        changed = unlocked != self._last_vault_unlocked
        self._last_vault_unlocked = unlocked
        self._lock_state_label.setText(
            "学生敏感资料：已解锁" if unlocked else "学生敏感资料：已锁定"
        )
        if hasattr(self, "_privacy_dot"):
            self._privacy_dot.set_tone("success" if unlocked else "muted")
        self._lock_now_btn.setEnabled(unlocked)
        if changed and emit_change:
            self.vault_state_changed.emit()

    def _lock_vault_now(self) -> None:
        if self.vault is not None:
            self.vault.lock()
        self._last_vault_unlocked = False
        self._refresh_privacy_status(emit_change=False)
        self.vault_state_changed.emit()

    def _on_lock_minutes_changed(self) -> None:
        if self.vault is None or not self._username:
            return
        minutes = self._lock_minutes_box.currentData()
        if minutes is None:
            return
        try:
            self.vault.set_lock_minutes(int(minutes))
            self._set_privacy_status(f"已将自动锁定时间设为 {minutes} 分钟。")
        except (CryptoError, OSError, ValueError) as exc:
            self._set_privacy_status(f"保存自动锁定设置失败：{exc}")
            idx = self._lock_minutes_box.findData(self.vault.lock_minutes)
            if idx >= 0:
                with QSignalBlocker(self._lock_minutes_box):
                    self._lock_minutes_box.setCurrentIndex(idx)

    # ---------------------------------------------------------------- GPA 规则
    def _build_gpa_card(self) -> QFrame:
        card = make_glass_card(object_name="GlassCard", reveal=True, tone="primary")
        box = QVBoxLayout(card)
        box.setContentsMargins(24, 20, 24, 20)
        box.setSpacing(10)
        title = QLabel("GPA 换算规则")
        title.setObjectName("H2")
        box.addWidget(title)

        row = QHBoxLayout()
        self._gpa_combo = QComboBox()
        self._gpa_combo.setMinimumHeight(34)
        self._gpa_combo.setMinimumWidth(280)
        self._gpa_combo.setMaximumWidth(400)
        self._gpa_combo.currentIndexChanged.connect(self._on_gpa_scheme_changed)
        row.addWidget(self._gpa_combo)
        self._gpa_edit = QPushButton("编辑")
        self._gpa_edit.setObjectName("Ghost")
        self._gpa_edit.clicked.connect(lambda: self._edit_gpa_scheme(self.gpa_definition()))
        row.addWidget(self._gpa_edit)
        self._gpa_delete = QPushButton("删除")
        self._gpa_delete.setObjectName("Ghost")
        self._gpa_delete.clicked.connect(self._delete_gpa_scheme)
        row.addWidget(self._gpa_delete)
        row.addStretch(1)
        box.addLayout(row)

        self._gpa_status = QLabel("")
        self._gpa_status.setObjectName("Muted")
        self._gpa_status.setWordWrap(True)
        self._gpa_status.setTextFormat(Qt.TextFormat.PlainText)
        box.addWidget(self._gpa_status)
        self._sync_gpa_card()
        return card

    def _sync_gpa_card(self) -> None:
        current = self.load_gpa_scheme()
        with QSignalBlocker(self._gpa_combo):
            self._gpa_combo.clear()
            for item in scheme_options(self._gpa_settings["custom"]):
                self._gpa_combo.addItem(item.get("label") or item["name"], item["id"])
            self._gpa_combo.addItem("自定义…")
            self._gpa_combo.setCurrentIndex(self._gpa_combo.findData(current))
        self._gpa_combo.setEnabled(bool(self._username))
        is_custom = current.startswith("custom:")
        self._gpa_edit.setVisible(is_custom)
        self._gpa_delete.setVisible(is_custom)

        definition = self.gpa_definition()
        if definition["kind"] == "table":
            rule = "，".join(f"≥{floor:g} → {point:g}" for floor, point in definition["rows"])
        else:
            a, b = definition["a"], definition["b"]
            rule = (f"成绩 × {a:g} {b:+g}，绩点范围 "
                    f"{definition['min_point']:g}–{definition['max_point']:g}")
        note = definition.get("note", "")
        if not note and definition.get("grade_map"):
            note = "、".join(f"{label} {score:g}" for label, score in definition["grade_map"].items()) + "。"
        self._gpa_status.setText(f"当前方案：{rule}。{note}")

    def load_gpa_scheme(self) -> str:
        return self._gpa_settings["scheme"]

    def gpa_definition(self) -> dict[str, Any]:
        return resolve_scheme(self.load_gpa_scheme(), self._gpa_settings["custom"])

    def _save_gpa_settings(self, **changes: Any) -> bool:
        try:
            self._gpa_settings = save_settings(self._store, self._username, **changes)
        except (OSError, ValueError, CryptoError) as exc:
            self._sync_gpa_card()
            self._gpa_status.setText(f"GPA 设置保存失败：{exc}")
            return False
        self._sync_gpa_card()
        self.gpa_scheme_changed.emit(self.load_gpa_scheme())
        return True

    def _on_gpa_scheme_changed(self, index: int) -> None:
        if index < 0 or not self._username:
            return
        scheme = self._gpa_combo.itemData(index)
        if scheme == self.load_gpa_scheme():
            return
        name = self._gpa_combo.itemText(index)
        self._sync_gpa_card()
        if scheme is None:
            self._edit_gpa_scheme()
        elif self._confirm_gpa_switch(name):
            self._save_gpa_settings(scheme=scheme)

    def _confirm_gpa_switch(self, name: str) -> bool:
        old = self._gpa_combo.currentText()
        dialog = QMessageBox(
            QMessageBox.Icon.Question, "切换 GPA 方案",
            f"确认从「{old}」切换为「{name}」？\n确认后将按新规则显示 GPA。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self,
        )
        dialog.button(QMessageBox.StandardButton.Yes).setText("确认切换")
        cancel = dialog.button(QMessageBox.StandardButton.No)
        cancel.setText("取消")
        dialog.setDefaultButton(QMessageBox.StandardButton.No)
        dialog.setEscapeButton(cancel)
        accepted = dialog.exec() == QMessageBox.StandardButton.Yes
        dialog.deleteLater()
        return accepted

    def _edit_gpa_scheme(self, definition: dict[str, Any] | None = None) -> None:
        items = self._gpa_settings["custom"]
        if definition is None and len(items) >= MAX_CUSTOM_SCHEMES:
            self._gpa_status.setText("自定义方案最多 10 个，请先删除不用的方案。")
            return
        dialog = GpaSchemeDialog(definition, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        saved = dialog.definition()
        if definition is None:
            if not self._confirm_gpa_switch(saved["name"]):
                return
            existing = {item["id"] for item in items}
            while saved["id"] in existing:
                saved["id"] = custom_id()
            items = [*items, saved]
        else:
            items = [saved if item["id"] == saved["id"] else item for item in items]
        self._save_gpa_settings(scheme=saved["id"], custom=items)

    def _delete_gpa_scheme(self) -> None:
        scheme = self.load_gpa_scheme()
        if not scheme.startswith("custom:"):
            return
        name = self.gpa_definition()["name"]
        answer = QMessageBox.question(
            self, "删除 GPA 方案", f"确定删除「{name}」并切回默认方案？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        items = [item for item in self._gpa_settings["custom"] if item["id"] != scheme]
        if self._save_gpa_settings(scheme=DEFAULT_SCHEME, custom=items):
            self._gpa_status.setText("已切回默认方案。" + self._gpa_status.text())

    # ---------------------------------------------------------------- 更新
    def _build_update_card(self) -> QFrame:
        """更新检查 + 自动更新（charter v1.7 第七节 → v1.8 第六节）。

        ★ **只在用户点按钮时才联网**，没有任何自动检查。
        ★ 请求走 :func:`ui.workers.run_async`（后台线程）——
          在按钮回调里直接 ``urlopen`` 的话，断网时要卡满 5 秒超时，
          期间窗口不重绘（``ui/workers.py`` 开头讲的就是这个）。
        ★ 下载走 :func:`ui.update_dialog.download_release`（后台线程 +
          模态进度条），**每一步都要用户点一下**才动：
          点「检查更新」才查、点「开始下载」才下、点「立即重启」才换。
          charter v1.8 第四节 ❌ 一栏里"自动更新/静默下载"依然禁止 ——
          这里没有任何"启动时顺手更新一下"的路径。
        """
        card = make_glass_card(object_name="GlassCard", reveal=True, tone="amber")
        box = QVBoxLayout(card)
        box.setContentsMargins(24, 20, 24, 20)
        box.setSpacing(10)

        title = QLabel("更新")
        title.setObjectName("H2")
        row = QHBoxLayout()
        row.addWidget(title, 1)
        self._ver_label = QLabel(f"v{CURRENT_VERSION}")
        self._ver_label.setObjectName("H3")
        row.addWidget(self._ver_label)
        row.addSpacing(12)

        self._update_btn = QPushButton("检查更新")
        self._update_btn.setObjectName("Ghost")
        self._update_btn.setMinimumHeight(38)
        self._update_btn.setMinimumWidth(110)
        self._update_btn.clicked.connect(self._do_check_update)
        row.addWidget(self._update_btn)
        box.addLayout(row)

        self._upd_status = QLabel("")
        self._upd_status.setObjectName("Muted")
        self._upd_status.setWordWrap(True)
        self._upd_status.setTextFormat(Qt.TextFormat.PlainText)
        self._upd_status.hide()
        box.addWidget(self._upd_status)
        self._release_btn = QPushButton("打开 GitHub 发布页")
        self._release_btn.setObjectName("Ghost")
        self._release_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(GITHUB_RELEASES_PAGE)))
        self._release_btn.hide()
        box.addWidget(self._release_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        return card

    def _set_update_status(self, text: str, *, error: bool = False) -> None:
        self._upd_status.setText(text)
        self._upd_status.setVisible(bool(text))
        self._release_btn.setVisible(error)
        self._upd_status.setObjectName("Danger" if error else "Muted")
        style = self._upd_status.style()
        style.unpolish(self._upd_status)
        style.polish(self._upd_status)

    def _do_check_update(self) -> None:
        """点「检查更新」：后台线程发一次请求，回来再动界面。"""
        if self._checking:
            return
        self._checking = True
        self._update_btn.setEnabled(False)
        self._update_btn.setText("检查中…")
        self._set_update_status("正在检查…")

        def _done(result: Any) -> None:
            self._checking = False
            self._update_btn.setEnabled(True)
            self._update_btn.setText("检查更新")
            self._apply_update_result(result)

        def _failed(exc: BaseException) -> None:
            # check_for_update 自己吞掉所有网络异常，走到这里说明是别的问题
            self._checking = False
            self._update_btn.setEnabled(True)
            self._update_btn.setText("检查更新")
            self._set_update_status(
                f"检查失败，请手动访问仓库。（{type(exc).__name__}）", error=True
            )

        run_async(self, check_for_update, on_done=_done, on_error=_failed)

    def _apply_update_result(self, result: UpdateCheck) -> None:
        """把检查结果落到界面上。**四种状态给四句不同的话**。

        ★ v1.8：发现新版本之后不再是"打开浏览器让你自己下"，
          而是走完整向导（选模块 → 下载 → 问重启）。charter v1.8 第四节
          把"更新下载"加进了白名单，第六节给了完整流程。
          **但"不自动下载"这条没变** —— 每一步都要用户点一下。
        """
        if result.status == STATUS_ERROR:
            self._set_update_status(result.detail, error=True)
            return
        self._set_update_status(result.detail)
        if not result.has_newer:
            return

        plan = plan_from_release(result, {"body": result.body})
        if not plan.has_main:
            # 发行版没给直链 → 老老实实退回"打开页面自己下"，
            # 不要假装能自动更新。
            answer = QMessageBox.question(
                self,
                "发现新版本",
                f"发现新版本 v{result.version}（当前 v{CURRENT_VERSION}）。\n\n"
                "这个发行版没有提供程序直链，需要到页面上手动下载。\n"
                "现在打开下载页吗？",
                QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Ok,
                QMessageBox.StandardButton.Ok,
            )
            if answer == QMessageBox.StandardButton.Ok:
                QDesktopServices.openUrl(QUrl(GITHUB_RELEASES_PAGE))
                self._set_update_status(
                    f"{result.detail} 已打开浏览器：{GITHUB_RELEASES_PAGE}"
                )
            return

        self._run_update_wizard(plan)

    def _run_update_wizard(self, plan: Any) -> None:
        """选择、下载、准备安装并确认重启。"""
        target = update_apply.current_exe()
        if target is not None and update_apply.is_installed_build(target):
            self._set_update_status(update_apply.INSTALLED_UPDATE_BLOCK_MESSAGE, error=True)
            QMessageBox.information(
                self,
                "安装版更新提示",
                "当前程序是安装版，不能使用单文件便携包原地替换主程序。\n\n"
                "请下载并运行新版安装向导完成升级；登录与成绩数据会保留。",
            )
            return

        chooser = ModuleChoiceDialog(plan, self)
        if chooser.exec() != chooser.DialogCode.Accepted:
            self._set_update_status("已取消：没有下载任何内容。")
            return

        self._set_update_status(f"正在下载 v{plan.version}…")
        destination = (
            update_apply.update_dir() / f"transcript-lens_v{plan.version}.exe"
        )
        root = self._store.root

        def prepare(path: Path) -> None:
            update_apply.prepare_update(path, target, plan.version, sha256=plan.main_sha256, root=root)

        downloaded = download_release(
            self, plan.main_url, destination,
            label=f"正在下载主程序 v{plan.version}",
            expected_sha256=plan.main_sha256,
            parts=plan.main_parts,
            expected_size=plan.main_bytes,
            prepare=prepare if target is not None else None,
        )
        if downloaded is None:
            self._set_update_status("更新未完成，可重新检查更新。", error=True)
            return

        # --- 选中的 AI 模型（可选，失败不影响主程序更新）-------------------
        for info in plan.selected(chooser.chosen_models()):
            path = download_release(
                self,
                info.url,
                model_dir(info.name) / (info.name + ".gguf"),
                label=f"正在下载 {info.label or info.name}"
                      + (f"（{info.size}）" if info.size else ""),
            )
            if path is None:
                self._set_update_status(
                    f"「{info.name}」没有下载完，主程序更新不受影响。", error=True
                )
                break

        if ask_restart(self, plan, Path(downloaded), root=root):
            # ★ 交接已经完成，**必须**退出 —— 不退出的话旧进程还占着
            #   exe 文件锁，bat 会重试 60 秒然后放弃。
            self._set_update_status("正在重启以完成更新…")
            app = QApplication.instance()
            if app is not None:
                app.quit()
        elif target is not None:
            self._set_update_status(f"v{plan.version} 已准备好，下次启动时完成安装。")
        else:
            self._set_update_status(f"v{plan.version} 已下载。")

    # ---------------------------------------------------------------- 导出
    def _do_full_encrypted_export(self) -> None:
        if not self._username:
            QMessageBox.warning(self, "还不知道是谁", "请先登录后再导出全量数据。")
            return
        if self.vault is None:
            QMessageBox.warning(self, "无法导出", "当前会话未挂载敏感资料库，请重新登录后再试。")
            return
        dialog = FullExportArchiveDialog(self, self._store, self._username, self.vault)
        accepted = bool(dialog.exec())
        result = dialog.result
        did_unlock = dialog.unlocked_vault
        dialog.deleteLater()
        if did_unlock:
            self._refresh_privacy_status()
            self.vault_state_changed.emit()
        if not accepted or result is None:
            return
        manifest = format_full_export_manifest(result)
        self._exp_status.setText(f"已导出全量加密归档 → {result.path}（覆盖 {result.students} 名学生）")
        self._exp_status.show()
        QMessageBox.information(self, "全量加密归档导出完成", manifest)

    def _do_full_deidentified_export(self) -> None:
        if not self._username:
            QMessageBox.warning(self, "还不知道是谁", "请先登录后再导出汇总报表。")
            return
        default_name = f"朝夕工作台_脱敏汇总_{date.today().isoformat()}.xlsx"
        raw_path, _filter = QFileDialog.getSaveFileName(
            self,
            "导出脱敏汇总报表",
            default_name,
            "Excel 工作簿 (*.xlsx)",
            "",
            QFileDialog.Option.DontConfirmOverwrite,
        )
        if not raw_path:
            return

        def invalid(message: str) -> None:
            self._exp_status.setText(f"无法导出脱敏汇总报表：{message}")
            self._exp_status.show()
            QMessageBox.warning(self, "导出目标无效", message)

        prepared = _prepare_export_destination(
            self,
            raw_path,
            REPORT_SUFFIX,
            store=self._store,
            on_invalid=invalid,
        )
        if prepared is None:
            return
        target, allow_overwrite = prepared

        self._full_report_btn.setEnabled(False)
        self._full_report_btn.setText("正在导出…")
        self._exp_status.setText("正在生成脱敏汇总报表…")
        self._exp_status.show()

        account = ExportAccount(store=self._store, username=self._username, vault=self.vault)

        def done(result: FullExportResult) -> None:
            self._full_report_btn.setEnabled(bool(self._username))
            self._full_report_btn.setText("脱敏汇总报表")
            manifest = format_full_export_manifest(result)
            self._exp_status.setText(f"已导出脱敏汇总报表 → {result.path}（生成 {result.students} 个随机代号）")
            self._exp_status.show()
            QMessageBox.information(self, "脱敏汇总报表导出完成", manifest)

        def failed(exc: BaseException) -> None:
            self._full_report_btn.setEnabled(bool(self._username))
            self._full_report_btn.setText("脱敏汇总报表")
            self._exp_status.setText(f"脱敏汇总报表导出失败：{exc}")
            self._exp_status.show()
            QMessageBox.critical(self, "导出失败", str(exc))

        run_async(
            self,
            lambda: export_deidentified_report(
                target,
                account_context=account,
                allow_overwrite=allow_overwrite,
            ),
            on_done=done,
            on_error=failed,
        )

    def _do_export(self, *, anonymized: bool) -> None:
        records: list[dict[str, Any]] = []
        if self._export_provider is not None:
            try:
                records = list(self._export_provider())
            except Exception as exc:  # noqa: BLE001 - 导出失败要说清楚
                QMessageBox.critical(self, "导出失败", str(exc))
                return
        if not records:
            QMessageBox.information(
                self,
                "还没有可导出的数据",
                "先在「智育分析」导入一份成绩表再来。",
            )
            return

        default_name = "成绩汇总_脱敏.xlsx" if anonymized else "成绩汇总.xlsx"
        path, _filter = QFileDialog.getSaveFileName(
            self, "导出到", default_name, "Excel 工作簿 (*.xlsx)"
        )
        if not path:
            return
        try:
            result = (
                export_anonymized_xlsx(records, path)
                if anonymized
                else export_plain_xlsx(records, path)
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "导出失败", f"{type(exc).__name__}: {exc}")
            self._exp_status.setText(f"导出失败：{exc}")
            self._exp_status.show()
            return

        self._exp_status.setText(f"已导出 {result.rows} 行 → {result.path}")
        self._exp_status.show()
        QMessageBox.information(self, "导出完成", f"已写到：\n{result.path}")

    def _open_knowledge(self):
        from ui.knowledge_dialog import KnowledgeDialog

        if self._username:
            KnowledgeDialog(self, self._store, self._username).exec()

    def _do_clear_student_data(self):
        if getattr(self, "data_bus", None) is not None and self.data_bus.busy:
            QMessageBox.information(self, "请稍候", "正在保存导入数据，请稍后再清除")
            return
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QLineEdit
        from core.workbench_cleanup import clear_all_student_data, clear_inventory
        from ui.workbench_widgets import TaskDialog, button, label, unlock

        if not unlock(self, self.vault, force=True):
            return
        self._refresh_privacy_status(emit_change=True)
        dialog = TaskDialog(self, "清除当前账户学生数据")
        dialog.setMinimumWidth(550)
        info = label("")
        info.setWordWrap(True)
        dialog.body.addWidget(info)
        flags = QCheckBox("同时删除奖学金名额")
        dialog.body.addWidget(flags)
        warning = label("清除后无法从本机托管副本恢复。请自行处理此前导出的文件。", "Muted")
        warning.setWordWrap(True)
        dialog.body.addWidget(warning)
        confirm = QLineEdit()
        confirm.setPlaceholderText("输入「清除学生数据」")
        dialog.body.addWidget(confirm)
        dialog.body.addWidget(dialog.status)

        def execute():
            if confirm.text().strip() != "清除学生数据":
                return
            quotas = flags.isChecked()

            def work():
                return clear_all_student_data(self._store, self._username, quotas=quotas)

            def done(report):
                if report["failed"]:
                    dialog.status.setText("部分文件仍存在，请检查后重试：\n" + "\n".join(report["failed"]))
                    return
                self._clr_status.setText(f"清除完成，共处理 {report['removed']} 个文件。")
                self._clr_status.show()
                self.student_data_cleared.emit()
                dialog.accept()
            dialog.execute(work, done, "正在清除当前账户的学生数据…")

        run = button("清除学生数据", execute, "Danger")
        run.setEnabled(False)
        dialog.body.addWidget(run)

        def ready(counts):
            info.setText("　".join(f"{name} {value}" for name, value in counts.items()))
            def allow():
                run.setEnabled(confirm.text().strip() == "清除学生数据" and not dialog._busy)
            QTimer.singleShot(2000, dialog, lambda: (confirm.textChanged.connect(allow), allow()))

        dialog.execute(lambda: clear_inventory(self._store, self._username, self.vault),
                       ready, "正在盘点当前账户…")
        dialog.exec()

    # ---------------------------------------------------------------- 删除成绩库
    def _do_clear(self) -> None:
        """「删除成绩库」—— **先盘点、再问、最后才删**。

        ★ v1.9.1 修的就是这里：原来的判据是"磁盘上有没有 ``grades.enc`` /
          ``tags.json.enc``"，而 v1.9 起成绩进了
          :class:`core.database.GradeHistoryDB`（``grade_history.json.enc``）——
          于是导入完成绩点这个按钮，界面说"库里本来就是空的"，
          而成长档案页明明有一整份名单。

        ★ 现在的判据只有一条：``library_inventory()`` 里 ``grade_rows`` 为空
          （= **``grade_history`` 表为空**）。

        ★ v1.9.2 再把判据收紧到「成绩历史表为空」：清完库之后即使磁盘上还
          残留快照文件，这里也必须说「没有成绩库」—— 否则就是那个旧 bug：
          界面说有名单、设置页说没数据。**聊天缓存**由
          :func:`core.database.clear_library` 一并清掉（确认弹窗已如实写明）。

        ★ 删除动作全在 :func:`core.database.clear_library` 里（数据层，可单测），
          这里只做三件事：问用户、调它、报结果。
        """
        if not self._username:
            QMessageBox.warning(self, "还不知道是谁", "请先登录。")
            return

        inventory = library_inventory(self._store, self._username)
        if not inventory.get("account"):
            QMessageBox.warning(self, "找不到账户", f"本机没有「{self._username}」。")
            return
        if not int(inventory.get("grade_rows") or 0):
            # ★ v1.9.2：判据 = ``grade_history`` 表为空（**不是**"磁盘上有没有
            #   文件"，也不是侧写/快照还剩几份）。清完库再点进设置页必须走到
            #   这里，不许再出现"界面说有名单、设置页说没数据"。
            self._clr_status.setText("没有成绩库：本账户还没有导入过成绩。")
            self._clr_status.show()
            QMessageBox.information(
                self, "没有成绩库",
                "本账户还没有导入过成绩，没有可删除的数据。",
            )
            return

        with_profiles = self._clear_profiles_box.isChecked()
        first = QMessageBox.question(
            self,
            "确认要删除吗",
            clear_confirm_text(inventory)
            + "\n\n删除后无法恢复，只能用原始成绩表重新导入。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if first != QMessageBox.StandardButton.Yes:
            self._clr_status.setText("已取消，什么都没删。")
            self._clr_status.show()
            return

        second = QMessageBox.warning(
            self,
            "最后确认",
            "这是不可撤销的操作。真的要删除吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if second != QMessageBox.StandardButton.Yes:
            self._clr_status.setText("已取消，什么都没删。")
            self._clr_status.show()
            return

        try:
            report = clear_library(
                self._store,
                self._username,
                with_profiles=with_profiles,
                with_generated=with_profiles,
            )
        except Exception as exc:  # noqa: BLE001 - 删失败要说清楚，不许静默
            QMessageBox.critical(self, "删除失败", f"{type(exc).__name__}: {exc}")
            self._clr_status.setText(f"删除失败：{exc}")
            self._clr_status.show()
            return

        text = clear_summary_text(report)
        self._clr_status.setText(
            text + "　相关页面（成长档案 / 智育分析）会重新读一次库。"
        )
        self._clr_status.show()
        if report.get("failed"):
            QMessageBox.warning(self, "部分文件没删掉", text)
        else:
            QMessageBox.information(self, "已删除", text)
        # ★ 数据层已经干净了，广播出去让别的页面 reload()（AGENTS §18）
        self.library_cleared.emit(
            int(report.get("grade_rows") or 0),
            int(report.get("profile_rows") or 0),
            len(list(report.get("files") or [])),
        )
