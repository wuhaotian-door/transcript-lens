"""「AI 谈话助手」对话框（v1.9 第二阶段 C3）。

一句话：**左边看谈话、右边打字、上面挑模型**，全部离线跑在本机。

★ 五条设计约束（改这个文件之前先读）
====================================

1. **明文成绩绝不落盘**。谈话记录按日期分组，写进**应用级加密库**：
   ``%LOCALAPPDATA%\\SGMS\\u_<uid>\\chat_history.json.enc``
   （``core.user_store.save_user_json``）。任务书原文写的是
   ``cache/chat_history.json``，那与"磁盘上只有密文"的红线冲突 ——
   **以红线为准**，所以落盘位置改到加密库里，磁盘上只有 ``.enc``。
2. **不许在主线程里同步阻塞**。加载模型要几秒、生成要几十秒，
   全部丢进 :class:`_ChatWorker`（``QThread``）；主线程只在信号回调里碰控件
   （AGENTS.md 第 5b / 21a 节：请求必须走后台线程，否则窗口"无响应"）。
3. **引擎不可用时界面照开**：顶部一行中文说明、输入区禁用，
   **不弹一串模态框**（弹窗会把自动化探针的看门狗跑满）。
4. **界面文案不许有 Markdown 记号、不许有版本号字面量**
   （AGENTS.md 第 24 / 23a 节）：这些都是纯文本 QLabel，``**`` 会原样显示。
5. :func:`open_chat` 是**冻结接口** —— D 任务（侧写页）只按这个签名调用，
   改签名前先跟它商量：

       open_chat(parent, *, system_prompt=None, initial_prompt=None,
                 prefer_model=None) -> ChatDialog

   它内部完成：建对话 → 把 ``initial_prompt`` 填进上下文并**自动开始生成** →
   ``show()`` 出来（**非模态**，侧写页不用等它）。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ui.materials import AmbientSurfaceFrame, BreathingIndicator, make_glass_card
from ui.privacy import redact_sensitive as _redact
from ui.widgets.chat_bubbles import ChatBubbleView
from ui.academic_context import AcademicContext
from ui.widgets.model_picker import CORE_MISSING_HINT, ModelPicker

from core.ai.identity import (
    IDENTITY_PROMPT,
    STOP_WORDS as IDENTITY_STOP_WORDS,
    sanitize_reply,
)
from core.ai.settings import role_preamble
from core.ai.inference import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_TEMPERATURE,
    InferenceUnavailable,
    LocalModel,
    LocalModelEngine,
    engine_available,
    friendly_error,
    list_local_models,
)

__all__ = [
    "CHAT_HISTORY_FILE",
    "ChatDialog",
    "SYSTEM_PROMPT",
    "open_chat",
]

#: 通用谈话任务说明。★ 身份兜底：``IDENTITY_PROMPT`` 用**第一人称**说明
#: 「我是朝夕助手……」，即使用户在模型中心自定义了角色，模型也不会忘记
#: 自己是谁（human #322：AI 曾自称"你是助手"）。默认角色仍由
#: ``role_preamble()`` 在 worker 里再前置一次 —— 重复是可接受的冗余。
SYSTEM_PROMPT = (
    IDENTITY_PROMPT
    + "请根据对话上下文提供谈话提纲、评语润色或侧写分析等专业建议。"
)

#: 谈话记录的文件名。放在用户自己的加密目录 ``u_<uid>/`` 下，
#: 后缀必须是 ``.enc`` —— ``save_encrypted`` 会当场拒绝写成 .json
#: （AGENTS.md 第 32 节踩过这一条）。
CHAT_HISTORY_FILE = "chat_history.json.enc"

#: 载荷结构版本。将来改结构时靠它迁移。
HISTORY_SCHEMA = 1

#: 每天最多留多少轮。聊天记录会越积越多，落盘文件必须有个上限。
MAX_TURNS_PER_DAY = 200

#: 拼提示词时最多带最近多少轮（多了会撑爆 n_ctx=2048 的上下文窗口）。
MAX_CONTEXT_TURNS = 12

#: 提示词的字符上限（双保险：一轮很长时按字符再裁一次）。
MAX_PROMPT_CHARS = 4000

#: 生成时的停止串：模型一旦开始复述对话记录 / 扮演对方就停。
#: 真源是 core.ai.identity，覆盖全角/半角冒号与辅导员、用户、助手、Human、Assistant；
#: ui 层再补「\n你：」—— 提示词正是以「你：」收尾，模型很容易接着再写一遍。
STOP_WORDS = IDENTITY_STOP_WORDS + ("\n你：", "\n你:")

#: 谈话记录里的两种角色。存盘用英文键（结构稳定），显示才翻成中文。
ROLE_USER = "user"
ROLE_ASSISTANT = "assistant"

_SPEAKER = {ROLE_USER: "辅导员", ROLE_ASSISTANT: "你"}


def _clean_reply(text: str, question: str) -> str:
    """累计原文 → 复述/Markdown 清洗 → **再次脱敏**（#24 v12）。

    ``sanitize_reply()`` 抹掉 ``**`` 会把 ``138**1234**5678``、
    ``example**@fixture.test**`` 重新拼成完整字段；滑动脱敏看的是清洗**之前**
    的原文，识别不到这种跨标记组合。流式、收尾、入历史三处统一走这份值，
    保证界面上没有、历史与导出里也没有。
    """
    return _redact(sanitize_reply(text, question))

#: 线程还在跑、但对话框已经关掉时，**必须**留个引用给它 ——
#: 一个还在运行的 ``QThread`` 被 Python 回收会让进程直接消失
#: （AGENTS.md 第 4k 节那类 use-after-free 的同族问题）。
_LIVE_WORKERS: set[QThread] = set()


def _now() -> datetime:
    return datetime.now()


def _day_key(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d")


def _clock(moment: datetime) -> str:
    return moment.strftime("%H:%M:%S")


# ---------------------------------------------------------------------------
# 历史：读、写、归一化（**只走应用级加密库**）
# ---------------------------------------------------------------------------


def _normalize_history(payload: Any) -> dict[str, list[dict[str, str]]]:
    """把磁盘上读回来的载荷收敛成 ``{日期: [轮次, ...]}``。

    坏数据一律**丢掉那一部分**而不是抛异常：谈话记录是便利数据，
    坏掉不该让对话框打不开。
    """
    days: dict[str, list[dict[str, str]]] = {}
    if not isinstance(payload, Mapping):
        return days
    raw_days = payload.get("days")
    if not isinstance(raw_days, Mapping):
        return days
    for day, turns in raw_days.items():
        if not isinstance(turns, list):
            continue
        clean: list[dict[str, str]] = []
        for turn in turns:
            if not isinstance(turn, Mapping):
                continue
            text = str(turn.get("text") or "").strip()
            if not text:
                continue
            role = str(turn.get("role") or "")
            clean.append(
                {
                    "role": ROLE_ASSISTANT if role == ROLE_ASSISTANT else ROLE_USER,
                    "text": text,
                    "time": str(turn.get("time") or ""),
                    "model": str(turn.get("model") or ""),
                }
            )
        if clean:
            days[str(day)] = clean[-MAX_TURNS_PER_DAY:]
    return days


def _coerce_prompt(value: Any) -> str:
    """把 ``initial_prompt`` 变成一段可以直接进提示词的纯文本。

    ★ 允许调用方（侧写页）传一份**学生字典**：那就**必须**先过
      :func:`core.ai.cloud_adapter.redact_student`（白名单制）——
      侧写页那份原料里带着姓名和学号，明文姓名进提示词是铁律
      （AGENTS.md 第 9 节）。拿不到那个函数时**一个字都不输出**，
      宁可少说，也不能漏。
    """
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, Mapping):
        try:
            from core.ai.cloud_adapter import redact_student
        except Exception:  # noqa: BLE001 - 脱敏函数不在就整段放弃
            return ""
        clean = redact_student(value)
        return "、".join(f"{key}：{item}" for key, item in clean.items())
    if isinstance(value, (list, tuple)):
        parts = [_coerce_prompt(item) for item in value]
        return "；".join(part for part in parts if part)
    return str(value).strip()


# ---------------------------------------------------------------------------
# 后台生成
# ---------------------------------------------------------------------------


class _ChatWorker(QThread):
    """在子线程里"加载模型 + 逐块取字"。

    ★ 为什么非要线程：``load()`` 要几秒（1~3 GB 的模型），``stream()`` 一次
      几十秒。放在主线程里，窗口不重绘、Windows 会弹"无响应"。
    ★ 信号是跨线程的（Qt 自动排队），所以回调里碰控件是安全的。
    """

    #: 新的一块文本（可能是一两个 token）
    chunk = Signal(str)
    #: 失败了，附一句**中文人话**（已经翻过、抹掉包管理指令）
    failed = Signal(str)

    def __init__(
        self,
        engine: Any,
        prompt: str,
        *,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        temperature: float = DEFAULT_TEMPERATURE,
        stop: Sequence[str] | None = None,
        academic_context: AcademicContext | None = None,
        question: str = "",
        preamble: str = "",
    ) -> None:
        super().__init__()
        self._engine = engine
        self._prompt = prompt
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._stop = tuple(stop or ())
        self._academic_context = academic_context
        self._question = question
        self._preamble = preamble
        self._cancelled = False
        #: 已经吐出来的整段回答（**线程侧**自己攒，见 :meth:`ChatDialog._record_partial`）
        self._answer = ""

    def cancel(self) -> None:
        """请求停止（主线程调用）。流循环每块之间查一次。"""
        self._cancelled = True
        self.requestInterruption()

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    @property
    def answer(self) -> str:
        """线程侧攒下的回答原文（半途停下时也已经有一段）。"""
        return self._answer

    def run(self) -> None:  # pragma: no cover - 线程体，靠界面测试覆盖
        engine = self._engine
        try:
            engine.load()
        except InferenceUnavailable as exc:
            self.failed.emit(str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(friendly_error(exc))
            return
        try:
            prompt = self._preamble + self._prompt
            if self._academic_context is not None:
                prompt = self._academic_context.render(
                    self._prompt, self._question, engine.n_ctx - self._max_tokens - 16, engine.count_tokens,
                    preamble=self._preamble,
                )
            for piece in engine.stream(
                prompt,
                self._max_tokens,
                self._temperature,
                stop=self._stop or None,
            ):
                if self._cancelled or self.isInterruptionRequested():
                    break
                self._answer += piece
                self.chunk.emit(piece)
        except InferenceUnavailable as exc:
            if not self._cancelled:
                self.failed.emit(str(exc))
        except Exception as exc:  # noqa: BLE001
            if not self._cancelled:
                self.failed.emit(friendly_error(exc))


# ---------------------------------------------------------------------------
# 对话框
# ---------------------------------------------------------------------------


class ChatInputEdit(QTextEdit):
    """支持多行打字、Enter 快捷发送与 Shift+Enter 换行的聊天输入框。

    兼容 QLineEdit 的调用契约（text / setText / clear / setMaxLength / returnPressed）。
    """

    returnPressed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptRichText(False)
        self.setMinimumHeight(64)
        self.setMaximumHeight(110)
        self._max_length = 0
        self.textChanged.connect(self._enforce_max_length)

    def setMaxLength(self, length: int) -> None:  # noqa: N802 - 兼容 QLineEdit 契约
        self._max_length = max(0, int(length))
        self._enforce_max_length()

    def _enforce_max_length(self) -> None:
        if self._max_length <= 0:
            return
        plain = self.toPlainText()
        if len(plain) <= self._max_length:
            return
        cursor = self.textCursor()
        pos = min(cursor.position(), self._max_length)
        self.blockSignals(True)
        self.setPlainText(plain[: self._max_length])
        cursor = self.textCursor()
        cursor.setPosition(pos)
        self.setTextCursor(cursor)
        self.blockSignals(False)

    def text(self) -> str:
        return self.toPlainText()

    def setText(self, text: str) -> None:
        value = str(text or "")
        if self._max_length > 0:
            value = value[: self._max_length]
        self.setPlainText(value)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                super().keyPressEvent(event)
            else:
                event.accept()
                self.returnPressed.emit()
            return
        super().keyPressEvent(event)


class ChatDialog(QDialog):
    """AI 谈话助手：左边看记录、右边打字、上面挑模型。

    Args:
        parent: 父窗口。**非模态**打开（``show()``），所以家长照常能用。
        store / username: 谈话记录落盘用。不给就从 ``parent`` 上取
            （主窗有 ``_store`` / ``_username``）；再取不到就只留内存，
            聊天照常，只是关掉窗口就不留记录。
        engine: 注入一个引擎（测试用）。给了它就忽略下拉框里的模型。
        models: 注入模型清单（测试用）。不给就扫磁盘。
        system_prompt: 覆盖系统提示词。不给就用 :data:`SYSTEM_PROMPT`。
        prefer_model: 想优先选中的模型名（命不中就退回第一个）。

    ★ 引擎不可用 / 没有可用的模型时，这个窗口**照样打开**：
      顶部一行中文说明、输入区禁用，不弹任何模态框。
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        store: Any = None,
        username: str = "",
        engine: Any = None,
        models: Sequence[LocalModel] | None = None,
        system_prompt: str | None = None,
        prefer_model: str | None = None,
        academic_context: AcademicContext | None = None,
    ) -> None:
        super().__init__(parent)
        self._academic_context = academic_context
        self.setWindowTitle("全学期 AI 分析" if academic_context else "AI 谈话助手")
        self.setWindowFlag(Qt.WindowType.WindowMinimizeButtonHint, True)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.resize(980, 640)
        self.setMinimumSize(640, 480)

        self._store = store if store is not None else getattr(parent, "_store", None)
        self._username = username or str(getattr(parent, "_username", "") or "")
        self._settings_store = self._store
        if academic_context is not None:
            self._store = None
        self._injected_engine = engine
        self._system_prompt = (system_prompt or SYSTEM_PROMPT).strip()

        self._models: list[LocalModel] = list(models) if models is not None else []
        self._choices: list[LocalModel] = []
        self._engine: Any = None
        self._worker: _ChatWorker | None = None
        self._days: dict[str, list[dict[str, str]]] = {}
        self._streaming = False
        # 上一次生成失败的原因。_on_worker_finished 会在收尾时把它重新贴上状态行 ——
        # 不然 _refresh_availability() 的一句"可以开始谈话"会把错误说明当场抹掉，
        # 用户只看到输入区又亮了，却不知道刚才为什么没答上来。
        self._last_error = ""
        # 这一轮回答是否已经在记录框里"落笔"了（流式显示时只在第一块写一次说话人）
        self._answer_open = False
        # 跨分片复述清洗：累计原文、当前问题、已经显示出去的清洗结果
        self._question_text = ""
        self._raw_answer = ""
        self._shown_answer = ""

        self._build()
        if models is None:
            self._scan_models()
        else:
            self._apply_models()
        self._load_history()
        self._render_history()
        self._refresh_availability(prefer_model)

    # ---------------------------------------------------------------- 搭界面
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        banner = AmbientSurfaceFrame("ai_banner", object_name="AiBanner")
        banner_row = QHBoxLayout(banner)
        banner_row.setContentsMargins(20, 15, 20, 15)
        banner_row.setSpacing(12)
        banner_col = QVBoxLayout()
        banner_col.setSpacing(4)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        self._live_dot = BreathingIndicator("primary", size=12)
        title_row.addWidget(self._live_dot)
        head = QLabel(self.windowTitle())
        head.setObjectName("AiBannerTitle")
        title_row.addWidget(head)
        title_row.addStretch(1)
        banner_col.addLayout(title_row)

        if self._academic_context is not None:
            context = self._academic_context
            sub_text = (
                f"已接入 {len(context.courses)} 个学期的 {context.course_count} 条课程记录，"
                "支持指定学期或课程进行流式分析。"
            )
        else:
            sub_text = "本地离线流式对话，支持多轮学业辅导与谈心提纲梳理。"
        description = QLabel(sub_text)
        description.setObjectName("AiBannerSub")
        description.setWordWrap(True)
        banner_col.addWidget(description)
        banner_row.addLayout(banner_col, 1)

        self._live_pill = QLabel("本地流式就绪")
        self._live_pill.setObjectName("AiLivePill")
        banner_row.addWidget(self._live_pill, 0, Qt.AlignmentFlag.AlignTop)
        root.addWidget(banner)

        history_card = make_glass_card(object_name="GlassCard", reveal=False)
        history_box = QVBoxLayout(history_card)
        history_box.setContentsMargins(10, 10, 10, 10)
        self.history_view = ChatBubbleView(
            user_name=self._username,
            default_assistant_name="朝夕助手",
        )
        self.history_view.setReadOnly(True)
        self.history_view.setMinimumHeight(240)
        self.history_view.setPlaceholderText("在这里输入学业辅导或谈心问题，AI 将以双边对话气泡流式回复。")
        self.history_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.history_view.customContextMenuRequested.connect(self._history_menu)
        history_box.addWidget(self.history_view, 1)
        root.addWidget(history_card, 1)

        input_container = make_glass_card(object_name="Card", reveal=True, tone="primary")
        input_container.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        input_box = QVBoxLayout(input_container)
        input_box.setContentsMargins(14, 12, 14, 12)
        input_box.setSpacing(8)

        self.input_edit = ChatInputEdit(input_container)
        self.input_edit.setObjectName("chatInputEdit")
        self.input_edit.setMinimumHeight(56)
        self.input_edit.setMaximumHeight(84)
        self.input_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.input_edit.setFixedHeight(74)
        self.input_edit.setPlaceholderText("输入消息（Enter 发送，Shift+Enter 换行）")
        self.input_edit.returnPressed.connect(self._on_send_clicked)
        self.input_edit.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.input_edit.customContextMenuRequested.connect(self._input_menu)
        input_box.addWidget(self.input_edit)

        self.status_label = QLabel("")
        self.status_label.setObjectName("Muted")
        self.status_label.setWordWrap(False)
        self.status_label.setMinimumHeight(20)

        action_row = QHBoxLayout()
        action_row.setSpacing(10)
        self.model_combo = QComboBox(self)
        self.model_combo.hide()
        self.model_combo.currentIndexChanged.connect(self._on_model_changed)

        self._model_picker = ModelPicker(self)
        self._model_picker.model_selected.connect(self._pick_model)
        self._model_picker.library_requested.connect(self._open_model_settings)
        action_row.addWidget(self._model_picker)
        action_row.addWidget(self.status_label, 1)

        self.backend_setup_btn = QPushButton("下载推理核心")
        self.backend_setup_btn.setObjectName("Primary")
        self.backend_setup_btn.setMinimumHeight(34)
        self.backend_setup_btn.setAutoDefault(False)
        self.backend_setup_btn.setDefault(False)
        self.backend_setup_btn.clicked.connect(self._open_backend_setup)
        action_row.addWidget(self.backend_setup_btn)

        self.send_button = QPushButton("发送")
        self.send_button.setObjectName("Primary")
        self.send_button.setMinimumHeight(34)
        self.send_button.setMinimumWidth(88)
        self.send_button.setAutoDefault(False)
        self.send_button.setDefault(False)
        self.send_button.clicked.connect(self._on_send_clicked)
        action_row.addWidget(self.send_button)

        input_box.addLayout(action_row)
        root.addWidget(input_container)

        for btn in self.findChildren(QPushButton):
            btn.setAutoDefault(False)
            btn.setDefault(False)

    def _history_menu(self, position) -> None:
        menu = self.history_view.createStandardContextMenu()
        menu.addSeparator()
        action = menu.addAction("导出谈话文本…", self._on_export_clicked)
        action.setEnabled(bool(self._history_turns()))
        menu.exec(self.history_view.viewport().mapToGlobal(position))

    def _input_menu(self, position) -> None:
        menu = self.input_edit.createStandardContextMenu()
        menu.addSeparator()
        prompts = menu.addMenu("常用提问")
        for title, text in (
            ("学业谈话提纲", "请为该生梳理一份本学期的学业谈话提纲，分点给出建议。"),
            ("挂科辅导建议", "针对该生存在不及格科目的情况，请给出具体的谈心谈话指导策略。"),
            ("评语润色修改", "请针对该生的综合表现提供一段温暖、中肯、有针对性的期末评语。"),
            ("未来发展指导", "请结合该生的成绩分布与学业表现，给出后续发展规划建议。"),
        ):
            prompts.addAction(title, lambda _checked=False, value=text: self._insert_prompt(value))
        menu.exec(self.input_edit.viewport().mapToGlobal(position))

    def _pick_model(self, model) -> None:
        index = next((i for i, choice in enumerate(self._choices) if choice is model), -1)
        if index >= 0:
            self.model_combo.setCurrentIndex(index)

    def _open_model_settings(self) -> None:
        parent = self.parentWidget()
        request = getattr(parent, "model_settings_requested", None)
        navigate = getattr(parent.window(), "_go_model_center", None) if parent else None
        if callable(navigate):
            if self.close():
                if request is not None:
                    request.emit()
                else:
                    navigate()
        else:
            self._open_model_center()

    def _insert_prompt(self, text: str) -> None:
        if not self.input_edit.isEnabled():
            return
        current = self.input_edit.text().strip()
        if current:
            self.input_edit.setText(f"{current}\n{text}")
        else:
            self.input_edit.setText(text)
        self.input_edit.setFocus()

    def _open_backend_setup(self) -> None:
        try:
            from ui.widgets.backend_setup import open_backend_setup
            open_backend_setup(self)
        except Exception:
            pass
        self._scan_models()
        self._refresh_availability()

    def _open_model_center(self) -> None:
        try:
            from ui.model_center_dialog import open_model_center
            open_model_center(self, on_installed=self._on_models_installed)
        except Exception:
            pass
        self._scan_models()
        self._refresh_availability()

    def _on_models_installed(self, _downloaded: list[str]) -> None:
        self._scan_models()
        self._refresh_availability()

    # ------------------------------------------------------------ 模型清单
    def _scan_models(self) -> None:
        """扫磁盘上真的装好了的模型（拿不到清单就是空表，不报错）。"""
        try:
            self._models = list_local_models()
        except Exception:  # noqa: BLE001 - 清单坏了不该让对话框打不开
            self._models = []
        self._apply_models()

    def _apply_models(self) -> None:
        """填下拉框：**只列跑得动的**（拿不到负载等级就列全部已装）。"""
        previous = self.model()
        self._choices = [model for model in self._models if getattr(model, "usable", True)]

        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        if self._choices:
            for model in self._choices:
                self.model_combo.addItem(model.display, model.name)
        else:
            self.model_combo.addItem("（没有可用的本地模型）", "")
        if previous is not None:
            self._select(previous.name)
        self.model_combo.blockSignals(False)
        self.model_combo.setEnabled(bool(self._choices))
        self._on_model_changed(self.model_combo.currentIndex())

    def _select(self, prefer_model: str | None) -> None:
        """按名字挑一个模型；命不中就选第一个（任务书：退回默认）。"""
        if not self._choices:
            return
        wanted = (prefer_model or "").strip().lower()
        index = 0
        if wanted:
            for position, model in enumerate(self._choices):
                names = {model.name.lower(), (model.label or "").lower(), model.path.name.lower()}
                if wanted in names or any(wanted in name for name in names if name):
                    index = position
                    break
        self.model_combo.setCurrentIndex(index)

    def model(self) -> LocalModel | None:
        """当前选中的模型（没有就是 ``None``）。"""
        index = self.model_combo.currentIndex()
        if 0 <= index < len(self._choices):
            return self._choices[index]
        return None

    def _engine_for_current(self) -> Any:
        """当前该用哪个引擎：注入的优先，否则按选中的模型建一个常驻实例。"""
        if self._injected_engine is not None:
            return self._injected_engine
        model = self.model()
        if model is None:
            raise InferenceUnavailable(
                "还没有可用的本地模型。请先在「模型中心」里下载一个，再回来谈话。"
            )
        engine = self._engine
        if engine is not None and getattr(engine, "model_path", None) == model.path:
            return engine
        if engine is not None:
            try:
                engine.unload()
            except Exception:  # noqa: BLE001 - 换模型时释放失败不该拦住谈话
                pass
        self._engine = (
            LocalModelEngine(model.path, n_ctx=4096) if self._academic_context is not None
            else LocalModelEngine(model.path)
        )
        return self._engine

    def _on_model_changed(self, _index: int) -> None:
        """切换时释放旧模型并刷新当前模型按钮。"""
        self._model_picker.set_models(self._choices, self.model())
        if self._injected_engine is not None:
            return
        engine = self._engine
        if engine is None:
            return
        current = self.model()
        if current is not None and getattr(engine, "model_path", None) == current.path:
            return
        try:
            engine.unload()
        except Exception:  # noqa: BLE001
            pass
        self._engine = None

    # ------------------------------------------------------------ 可用状态
    def _refresh_availability(self, prefer_model: str | None = None) -> None:
        engine_ready, reason = engine_available()
        engine_ready = engine_ready or self._injected_engine is not None
        if prefer_model:
            self._select(prefer_model)
        busy = self._streaming
        usable = engine_ready and bool(self._choices)
        if not engine_ready:
            message = CORE_MISSING_HINT
        elif not self._choices:
            message = "已安装的模型负载过高，请选择较小的模型。" if self._models else "请在模型中心下载模型。"
        else:
            message = ""

        self.status_label.setText(message)
        self.status_label.setToolTip(reason if not engine_ready else "")
        self.status_label.setVisible(True)
        self._model_picker.set_models(self._choices, self.model())
        self._model_picker.setVisible(engine_ready)
        self._model_picker.setEnabled(not busy)
        self.backend_setup_btn.setVisible(not engine_ready)
        self.send_button.setVisible(engine_ready)
        self.send_button.setEnabled(usable and not busy)
        self.input_edit.setEnabled(usable and not busy)

    # ---------------------------------------------------------------- 历史
    def _history_turns(self) -> list[dict[str, str]]:
        """按日期顺序摊平的谈话记录。"""
        turns: list[dict[str, str]] = []
        for day in sorted(self._days):
            turns.extend(self._days[day])
        return turns

    def _load_history(self) -> None:
        """从加密库读回谈话记录（读不到就是空表，不报错）。"""
        self._days = {}
        if self._store is None or not self._username:
            return
        try:
            from core.user_store import load_user_json

            payload = load_user_json(self._store, self._username, CHAT_HISTORY_FILE, {})
        except Exception:  # noqa: BLE001 - 便利数据，读不出来就当没有
            return
        self._days = _normalize_history(payload)

    def _save_history(self) -> bool:
        """把谈话记录加密落盘。返回"真的写下去了没有"。"""
        if self._store is None or not self._username:
            return False
        try:
            from core.user_store import save_user_json

            save_user_json(
                self._store,
                self._username,
                CHAT_HISTORY_FILE,
                {"schema": HISTORY_SCHEMA, "days": self._days},
            )
        except Exception:  # noqa: BLE001 - 存不下不该打断谈话
            return False
        return True

    def _remember(self, role: str, text: str) -> None:
        """把一轮记进内存（按日期分组）。"""
        moment = _now()
        turn = {
            "role": role,
            "text": text,
            "time": _clock(moment),
            "model": self.model_combo.currentData() or "",
        }
        bucket = self._days.setdefault(_day_key(moment), [])
        bucket.append(turn)
        if len(bucket) > MAX_TURNS_PER_DAY:
            del bucket[: len(bucket) - MAX_TURNS_PER_DAY]

    def _render_history(self) -> None:
        """把记录画进双边气泡对话区（按天分组，纯文本，不带任何 Markdown 记号）。"""
        self.history_view.clear()
        for day in sorted(self._days):
            self.history_view.append_day_divider(day)
            for turn in self._days[day]:
                role = ROLE_ASSISTANT if turn.get("role") == ROLE_ASSISTANT else ROLE_USER
                speaker = _SPEAKER.get(role, "辅导员")
                clock = turn.get("time") or ""
                self.history_view.append_message(
                    role,
                    turn.get("text", ""),
                    speaker=speaker,
                    time_text=clock,
                    plain_time=clock,
                )
        self.history_view.scroll_to_bottom()

    def _print_line(self, text: str) -> None:
        """开始新的谈话段落，后续流式输出继续写入该段。"""
        tone = "assistant" if text.startswith(f"{_SPEAKER[ROLE_ASSISTANT]}：") else "user"
        self.history_view.append_entry(text, tone)

    def _append_text(self, text: str) -> None:
        """在记录框末尾**续写**一段（不换行）—— 流式逐字渐显聚焦用。"""
        self.history_view.stream_chunk(text, start_entry=False)

    def _stream_answer(self, piece: str) -> None:
        """把刚吐出来的一块接到"你："那一行后面，驱动从模糊到清晰显影。

        ★ 第一块才写说话人、才换行；后面的块一律**原地续写** —— 每块都换行的话，
          界面上会变成一列竖着的单字，而且"你好呀"这种连续词再也拼不起来。

        ★ 复述清洗必须在**累计原文**上做（#379 ②）：只看单块的话，模型把
          用户问题拆到两个 chunk 里重复时，界面上照样会多出一遍。清洗结果
          若是已显示文本的前缀延伸就只续写增量；被截短（识别出复述）就整段重建。
        """
        if not piece:
            return
        self._raw_answer += piece
        clean = _clean_reply(self._raw_answer, self._question_text)
        if not clean:
            return
        if not self._answer_open:
            self._answer_open = True
            self.history_view.stream_chunk(
                clean,
                start_entry=True,
                prefix=f"{_SPEAKER[ROLE_ASSISTANT]}：",
                tone="assistant",
            )
            self._shown_answer = clean
            return
        if clean.startswith(self._shown_answer):
            delta = clean[len(self._shown_answer):]
            if delta:
                self._append_text(delta)
                self._shown_answer = clean
            return
        self.history_view.replace_stream_text(clean)
        self._shown_answer = clean

    def _finalize_answer(self, worker: _ChatWorker | None) -> None:
        """收尾前把气泡同步到**清洗后的终值**（排队 chunk 可能还没派发）。

        以线程侧攒的 ``worker.answer`` 为准；再用累计原文兜底。
        """
        raw = str(getattr(worker, "answer", "") or "") if worker is not None else ""
        if not raw:
            raw = self._raw_answer
        clean = _clean_reply(raw, self._question_text).strip()
        if not clean or clean == self._shown_answer:
            return
        if not self._answer_open:
            self._answer_open = True
            self.history_view.stream_chunk(
                clean,
                start_entry=True,
                prefix=f"{_SPEAKER[ROLE_ASSISTANT]}：",
                tone="assistant",
            )
        else:
            self.history_view.replace_stream_text(clean)
        self._shown_answer = clean

    def _record_partial(self, worker: _ChatWorker | None) -> None:
        """把某个 worker 已经吐出来的回答记进历史（半途停下的那部分也算）。

        ★ 记的是**线程侧**攒的那份（``worker.answer``）：窗口关闭时排队的
          ``chunk`` 信号可能还没派发到主线程，只有线程自己那份是完整的。
          ``_ChatWorker.run()`` 结束前不会被回收，所以这里读到的是终值。
        ★ 入历史前同样过 ``sanitize_reply`` —— 否则界面上干净了，下一轮
          提示词和导出的谈话文本里还带着复述。
        """
        if worker is None:
            return
        raw = (worker.answer or "").strip()
        if not raw:
            return
        answer = _clean_reply(raw, self._question_text).strip()
        if not answer:
            return
        self._remember(ROLE_ASSISTANT, answer)

    # ------------------------------------------------------------ 提示词
    def _build_prompt(self) -> str:
        """系统提示词 + 最近若干轮 → 一段纯文本提示词。"""
        turns = self._history_turns()
        recent = turns[-(MAX_CONTEXT_TURNS + 1): -1] if len(turns) > 0 else []
        lines = [self._system_prompt, "", "下面是谈话记录（辅导员 = 用户，你 = 助手）："]
        body: list[str] = []
        for turn in recent:
            speaker = "辅导员" if turn.get("role") == ROLE_USER else "你"
            body.append(f"{speaker}：{turn.get('text', '')}")
        if turns:
            body.append(f"辅导员：{turns[-1].get('text', '')}")
        blob = "\n".join(body)
        if len(blob) > MAX_PROMPT_CHARS:
            blob = blob[-MAX_PROMPT_CHARS:]
            blob = blob.split("\n", 1)[-1]
        lines.append(blob)
        lines.append("")
        lines.append("请用中文、分点回答，不要输出 Markdown 记号。")
        lines.append("你：")
        return "\n".join(lines)

    # ---------------------------------------------------------------- 发送
    def _is_generating(self) -> bool:
        return bool(self._streaming or (self._worker is not None and self._worker.isRunning()))

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt 的命名
        """拦截冒泡到对话框层的回车，防止误触发默认按钮或跳转到模型中心。"""
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            if self._is_generating():
                self.status_label.setText("上一条还在回答，等它写完再来。")
                self.status_label.show()
            return
        super().keyPressEvent(event)

    def _on_send_clicked(self) -> None:
        if self._is_generating():
            self.status_label.setText("上一条还在回答，等它写完再来。")
            self.status_label.show()
            return
        text = self.input_edit.text().strip()
        if not text:
            return
        self.input_edit.clear()
        self.submit(text)

    def submit(self, text: str) -> bool:
        """把一段文字当用户输入发出去，并开始生成。

        :func:`open_chat` 的 ``initial_prompt`` 走的就是这条路。

        Returns:
            True 表示已经开始生成；False 表示这次没发出去
            （引擎不可用 / 正在回答 / 文字是空的）。
        """
        text = (text or "").strip()
        if not text:
            return False
        if self._is_generating():
            self.status_label.setText("上一条还在回答，等它写完再来。")
            self.status_label.show()
            return False
        if not self.input_edit.isEnabled():
            # 引擎不可用：状态行上已经有中文说明了，这里不再弹窗
            return False

        try:
            engine = self._engine_for_current()
        except InferenceUnavailable as exc:
            self.status_label.setText(str(exc))
            self.status_label.show()
            return False

        self._question_text = text
        self._raw_answer = ""
        self._shown_answer = ""
        self._remember(ROLE_USER, text)
        self._print_line(f"辅导员：{text}")
        # ★ 开始生成前就把 AI 气泡 + 头像摆出来，并挂「思考中」占位 ——
        #   模型加载 / 首 token 可能要等几秒，不能这段时间界面毫无反应。
        self.history_view.begin_thinking(speaker=_SPEAKER[ROLE_ASSISTANT])
        prompt = self._build_prompt()

        self._streaming = True
        self._answer_open = False
        self._live_dot.set_tone("amber")
        self._live_pill.setText("正在流式生成…")
        self.send_button.setEnabled(False)
        self.input_edit.setEnabled(False)
        self.status_label.setText("正在生成，请稍候…")
        self.status_label.show()
        self._model_picker.setEnabled(False)

        worker = _ChatWorker(
            engine,
            prompt,
            max_tokens=DEFAULT_MAX_TOKENS,
            temperature=DEFAULT_TEMPERATURE,
            stop=STOP_WORDS,
            academic_context=self._academic_context,
            question=text,
            preamble=role_preamble(self._settings_store, self._username),
        )
        worker.chunk.connect(self._on_chunk)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(self._on_worker_finished)
        self._worker = worker
        worker.start()
        return True

    def _on_chunk(self, piece: str) -> None:
        if not self._streaming:
            return
        self._stream_answer(piece)

    def _on_failed(self, message: str) -> None:
        self._streaming = False
        self._last_error = message or "这次生成没有成功，可以再试一次。"
        # 还在「思考中」就整行移除（中文原因由状态行显示）；已有半截正文则保留。
        self.history_view.cancel_thinking()
        self.status_label.setText(self._last_error)
        self.status_label.show()
        self.status_label.setObjectName("Warn")
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)

    def _on_worker_finished(self) -> None:
        """生成结束：把已经拿到的那部分记进历史、写盘、恢复输入区。"""
        finished_worker = self.sender()
        if isinstance(finished_worker, QThread) and finished_worker is not self._worker:
            # ★ 上一轮线程迟到的收尾回调：它已经让位给新的一轮了，这里什么都别动 ——
            # 否则会把新一轮的 worker 当成"跑完了"回收掉，输入区也会被错误地解锁。
            finished_worker.deleteLater()
            return

        worker = self._worker
        self._worker = None
        if worker is not None:
            worker.deleteLater()

        self._streaming = False
        self._finalize_answer(worker)
        self.history_view.finish_stream()
        self._live_dot.set_tone("success")
        self._live_pill.setText("本地流式就绪")
        # ★ 助手那一轮也要进历史（含半途失败时已经拿到的那部分）——
        #   否则记录里只剩辅导员自己说的话，换个窗口打开就像在自问自答。
        self._record_partial(worker)
        self._save_history()
        self._refresh_availability()
        if self._last_error:
            # 失败原因比"可以开始谈话"重要，压在可用状态之后贴上去
            self.status_label.setText(self._last_error)
            self.status_label.show()
            self.status_label.setObjectName("Warn")
            self.status_label.style().unpolish(self.status_label)
            self.status_label.style().polish(self.status_label)
            self._last_error = ""
        if self.input_edit.isEnabled():
            self.input_edit.setFocus()

    # ---------------------------------------------------------------- 导出
    def _on_export_clicked(self) -> None:
        self.export_text()

    def export_text(self) -> str | None:
        """导出整份谈话记录到用户选的位置。返回写出的路径（取消返回 ``None``）。"""
        turns = self._history_turns()
        if not turns:
            self.status_label.setText("还没有谈话记录可以导出。")
            return None
        body = self.history_as_text()
        default = str(Path.home() / f"谈话记录_{_now().strftime('%Y%m%d')}.txt")
        path, _filter = QFileDialog.getSaveFileName(
            self, "导出谈话记录", default, "文本文件 (*.txt)"
        )
        if not path:
            return None
        try:
            Path(path).write_text(body, encoding="utf-8")
        except OSError as exc:
            self.status_label.setText(f"导出失败：{exc.strerror or '这个位置写不进去'}。")
            return None
        self.status_label.setText(f"已导出到 {path}")
        return path

    def history_as_text(self) -> str:
        """整份记录翻成纯文本（按日期分组，导出的就是它）。"""
        lines: list[str] = []
        for day in sorted(self._days):
            lines.append(f"== {day} ==")
            for turn in self._days[day]:
                speaker = _SPEAKER.get(turn.get("role", ""), "辅导员")
                clock = turn.get("time") or ""
                stamp = f"（{clock}）" if clock else ""
                lines.append(f"{speaker}{stamp}：{turn.get('text', '')}")
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    # ---------------------------------------------------------------- 收尾
    def messages(self) -> list[dict[str, str]]:
        """摊平后的谈话记录（测试与调用方读它，别去碰 ``_days``）。"""
        return self._history_turns()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt 的命名
        """关窗：停掉还在跑的生成、把记录写盘。"""
        self._stop_worker()
        self._save_history()
        super().closeEvent(event)

    def _stop_worker(self, wait_ms: int = 3000) -> None:
        """请求停止后台生成，并等它收尾。

        ★ 等不到**也不许销毁它** —— 一个还在运行的 ``QThread`` 被回收会让
          进程直接消失（AGENTS.md 第 4k 节同族）。这种情况下把它交给
          模块级集合留着，跑完自动移除。
        """
        worker = self._worker
        self._worker = None
        self._streaming = False
        # 停掉生成时不允许留下一个永远「思考中」的气泡
        self.history_view.cancel_thinking()
        if worker is None:
            return
        worker.cancel()
        if not worker.isRunning():
            self._record_partial(worker)
            worker.deleteLater()
            return
        if worker.wait(wait_ms):
            # 线程真的停了：它自己攒的那份回答已经是终值，记下来别丢
            self._record_partial(worker)
            worker.deleteLater()
            return
        self._record_partial(worker)
        _LIVE_WORKERS.add(worker)

        def _drop(finished_worker: QThread = worker) -> None:
            _LIVE_WORKERS.discard(finished_worker)

        worker.finished.connect(_drop)


# ---------------------------------------------------------------------------
# 冻结接口（D 任务只认这一个）
# ---------------------------------------------------------------------------


def open_chat(
    parent: QWidget | None = None,
    *,
    system_prompt: str | None = None,
    initial_prompt: str | None = None,
    prefer_model: str | None = None,
) -> ChatDialog:
    """打开「AI 谈话助手」（**非模态**）。

    Args:
        parent: 父窗口（一般是主窗）。谈话记录从它身上取 ``_store`` / ``_username``。
        system_prompt: 覆盖系统提示词；不给就用 :data:`SYSTEM_PROMPT`。
        initial_prompt: 预置的一段话（例如侧写页刚生成好的提纲）。
            给了它就**立刻开始生成**，用户打开窗口就能看到回答在往外冒。
            允许传一份学生字典 —— 会先过 ``redact_student`` 脱敏。
        prefer_model: 想优先选中的模型名；命不中就退回第一个可用的。

    Returns:
        已经 ``show()`` 出来的对话框。**非模态**：调用方不必等它关闭。
    """
    dialog = ChatDialog(
        parent,
        system_prompt=system_prompt,
        prefer_model=prefer_model,
    )
    text = _coerce_prompt(initial_prompt)
    if text:
        dialog.submit(text)
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    return dialog
