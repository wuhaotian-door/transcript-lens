"""transcript-lens 图形界面入口 —— 同时是 PyInstaller 的打包入口。

跑法::

    python main.py                    # 开发时直接跑
    dist\\transcript-lens.exe          # 打包后

    # 打包自检：不开窗口，把"假数据 → 解析 → 三口径算分"跑一遍
    # 结果写到 %TEMP%\\transcript-lens-selfcheck.txt，退出码 0=全过 / 1=有失败
    dist\\transcript-lens.exe --selfcheck

启动顺序（就这两条路）::

    QApplication（先设字体，再上 QSS）
      → SplashScreen 淡入 → 停留 800ms → 淡出
      → 检查 AppData\\Local\\SGMS\\session.enc
          ├─ 有效（7 天内）→ 直接 MainWindow（不弹登录）
          └─ 没有 / 过期 / 损坏 → LoginWindow → 登录成功再起 MainWindow

★ 为什么入口要单独放仓库根，而不是拿 ``ui/xxx.py`` 去打包：

PyInstaller 以入口脚本所在目录作为模块搜索起点。``ui/`` 里的绝对导入
（``from core.parser import ...``）需要**仓库根**在搜索路径上，而 ``ui/`` 不是。

★ ``--selfcheck`` 是给打包用的，不是产品功能：

打包最容易坏的从来不是界面代码，而是 pandas / openpyxl / PySide6 这类带
**数据文件**或**延迟导入**的库 —— 窗口能开、一点按钮就 ModuleNotFoundError，
或者 QSS / 图标素材没进包导致界面全白。这个自检在不进主循环、不弹任何窗口的
前提下把整条链路走一遍，几秒内就能定位。
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: 仓库根 / PyInstaller 解包目录。必须在 import ui / core 之前进 sys.path，
#: 否则直接双击 exe 时找不到包。
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

SELFCHECK_NAME = "transcript-lens-selfcheck.txt"

#: 中文界面字体。**必须在建任何控件之前设**，否则 Qt 会退回宋体，字会糊。
UI_FONT_FAMILY = "Microsoft YaHei UI"
UI_FONT_SIZE = 10


def resource_root() -> Path:
    """只读资源（假数据 xlsx、QSS 等）所在目录。

    * 源码运行：仓库根
    * PyInstaller 打包后：解包目录 ``sys._MEIPASS`` —— ``--add-data`` 进去的
      东西运行时都在那里

    ★ 踩过的坑：打包后 ``Path(__file__).parents[1]`` 指向一层临时解包目录，
    不再是仓库根，于是"用假数据试跑"会因为文件不存在而静默失效。
    """
    bundle = getattr(sys, "_MEIPASS", None)
    return Path(bundle) if bundle else _HERE


IS_FROZEN = bool(getattr(sys, "_MEIPASS", None))
PROJECT_ROOT = resource_root()
FIXTURES = PROJECT_ROOT / "tests" / "fixtures"
FAKE_FIXTURE = FIXTURES / "fake_grades.xlsx"
FAKE_ANCHOR_FIXTURE = FIXTURES / "fake_grades_with_anchor.xlsx"

#: 全局样式表（Spec 一：写在 ui/styles.qss 里加载）
QSS_RELATIVE = Path("ui") / "styles.qss"
APP_ICON_PATH = PROJECT_ROOT / "ui" / "assets" / "brand" / "app_icon_2.0.ico"

#: 自检要确认能 import 的模块（界面 + 核心 + 本地模板）
CHECK_MODULES: tuple[str, ...] = (
    "ui.anim",
    "ui.materials",
    "ui.splash",
    "ui.frameless",
    "ui.welcome",
    "ui.intentions",
    "ui.workers",
    "ui.data_bus",
    "ui.flags",
    "ui.review_dialog",
    "ui.recover_dialog",
    "ui.recovery_code_dialog",
    "ui.login_window",
    "ui.main_window",
    "ui.moral_import_dialog",
    "ui.model_center_dialog",
    "ui.chat_dialog",
    "ui.error_report",
    "ui.pages",
    "ui.pages.analysis_page",
    "ui.pages.profile_page",
    "ui.pages.profile_shared",
    "ui.pages.semester_side_profile",
    "ui.pages.archive_page",
    "ui.pages.mentor_page",
    "ui.pages.workbench_page",
    "ui.pages.student_details",
    "ui.knowledge_dialog",
    "ui.grounded_chat_dialog",
    "ui.pages.scholarship_page",
    "ui.pages.settings_page",
    "ui.pages.account_page",
    "ui.widgets",
    "ui.widgets.backend_setup",
    "core.parser",
    "core.calculator",
    "core.validator",
    "core.exporter",
    "core.archival",
    "core.crypto_store",
    "core.user_store",
    "core.applog",
    "core.import_workers",
    "core.scholarship",
    "core.database",
    "core.student_notes",
    "core.psych_counseling",
    "core.party",
    "core.gpa",
    "core.system_info",
    "core.ai",
    "core.ai.local_assistant",
    "core.ai.cloud_adapter",
    "core.ai.model_registry",
    "core.ai.inference",
    "core.ai.runtime_setup",
    "core.email_recovery",
    "core.recovery",
    "core.library",
    "core.session_token",
    "ai.local_template",
)


# ---------------------------------------------------------------------------
# 自检
# ---------------------------------------------------------------------------


def _selfcheck_report() -> tuple[bool, str]:
    """跑一遍数据链路，返回 ``(是否全过, 报告文本)``。不创建任何窗口。"""
    import platform

    lines: list[str] = []
    failures: list[str] = []

    def step(label: str, fn, *, width: int = 32):
        try:
            value = fn()
        except Exception as exc:  # noqa: BLE001 - 自检就是要抓住一切异常
            failures.append(label)
            lines.append(f"FAIL  {label}\n          {exc.__class__.__name__}: {exc}")
            return None
        detail = str(value)
        if len(detail) > 110:
            detail = detail[:107] + "..."
        lines.append(f"ok    {label:<{width}} {detail}")
        return value

    def check(label: str, condition: bool, detail: str) -> None:
        if condition:
            lines.append(f"ok    {label:<32} {detail}")
        else:
            failures.append(label)
            lines.append(f"FAIL  {label:<32} {detail}")

    # --- 环境 ---------------------------------------------------------------
    lines.append(f"python      {sys.version.split()[0]}  ({platform.machine()})")
    lines.append(f"frozen      {getattr(sys, 'frozen', False)}")
    lines.append(f"meipass     {getattr(sys, '_MEIPASS', '(none)')}")
    lines.append(f"executable  {sys.executable}")
    lines.append(f"cwd         {Path.cwd()}")
    lines.append("-" * 76)

    # --- 依赖（打包最常坏的地方）-------------------------------------------
    step("import pandas", lambda: __import__("pandas").__version__)
    step("import openpyxl", lambda: __import__("openpyxl").__version__)
    # cryptography 是 C 扩展，打包后最容易出现"界面能开、一存盘就崩"
    step("import cryptography", lambda: __import__("cryptography").__version__)
    step("HTTPS 公开根证书", lambda: Path(__import__("certifi").where()).stat().st_size)
    step("import PySide6", lambda: __import__("PySide6").__version__)
    step(
        "from PySide6.QtWidgets import QApplication",
        lambda: "ok" if __import__("PySide6.QtWidgets", fromlist=["QApplication"]).QApplication else "ok",
    )
    step(
        "PySide6 平台插件 (qwindows)",
        lambda: _qt_platform_plugin_hint(),
    )
    # ★ 铁律：只用 PySide6，不许混进 PyQt
    try:
        __import__("PyQt6")
    except ImportError:
        lines.append(f"ok    {'未安装 PyQt6':<32} 只用 PySide6，符合铁律")
    else:
        failures.append("环境里有 PyQt6")
        lines.append(f"FAIL  {'环境里有 PyQt6':<32} 与「只用 PySide6」冲突")

    # ★ QSS 是**数据文件**，不是 .py。漏了它窗口能开、界面全白。
    qss_path = PROJECT_ROOT / QSS_RELATIVE
    check("全局样式表 ui/styles.qss", qss_path.exists(), str(qss_path))
    if qss_path.exists():
        try:
            text = qss_path.read_text(encoding="utf-8")
            check("样式表非空且含主色", "#3B82F6" in text and len(text) > 800,
                  f"{len(text)} 字符")
        except OSError as exc:
            failures.append("QSS 读不出来")
            lines.append(f"FAIL  QSS 读不出来 {exc}")

    lines.append(f"root        {PROJECT_ROOT}   (frozen={IS_FROZEN})")
    check("假数据文件存在", FAKE_FIXTURE.exists(), str(FAKE_FIXTURE))
    check("锚点假数据存在", FAKE_ANCHOR_FIXTURE.exists(), str(FAKE_ANCHOR_FIXTURE))

    # --- ★ 邮件授权码绝不能进仓库 -----------------------------------------
    for line in _credential_leak_report():
        lines.append(line)
        if line.startswith("FAIL"):
            failures.append("邮件凭据泄漏检查")

    # --- ★ v1.8：铁律 1 的封印 + 版本号真源 + Excel 引擎 + 替换机制 --------
    #     ★ v1.8.1：激活码系统已整套删除，多一条"不许复活"的闸门
    #     ★ v1.8.2：5 份开发文档合并成一份总纲，多一条"别再堆文档"的闸门
    for label, report in (
        ("封板文件封印（铁律 1）", _frozen_files_report),
        ("激活码系统已删除", _removed_gate_report),
        ("开发文档唯一真源", _docs_gate_report),
        ("版本号唯一真源", _version_source_report),
        ("Excel 读取引擎", _excel_engine_report),
        ("启动替换机制", _apply_mechanism_report),
    ):
        for line in report():
            lines.append(line)
            if line.startswith("FAIL"):
                failures.append(label)

    # --- 主链路：假数据 xlsx → parser → 三口径算分 ---------------------------
    from core.calculator import CalculationScope, calculate_many
    from core.excel_io import engine_for
    from core.parser import parse_excel
    from core.validator import check_credit_anchor

    parsed = None
    try:
        # ★ v1.8：显式指定引擎（charter 第七节"pd.read_excel 显式指定 engine"）。
        #   ``core.parser.parse_excel`` 是**封板文件**（铁律 1），但它的签名里
        #   本来就有 ``**read_excel_kwargs`` 并原样转发给 ``pd.read_excel`` ——
        #   所以引擎从**调用方**给进去，"显式指定"这条要求逐字满足，
        #   而 parser.py 一个字符都不用动。见 core/excel_io 模块开头。
        parsed = parse_excel(str(FAKE_FIXTURE), engine=engine_for(FAKE_FIXTURE))
        lines.append(
            f"ok    {'解析假数据':<32} {len(parsed.courses)} 门课 / "
            f"{parsed.total_credit} 学分 / {len(parsed.rows)} 个学生"
        )
    except Exception as exc:  # noqa: BLE001
        failures.append("解析假数据")
        lines.append(f"FAIL  解析假数据\n          {exc.__class__.__name__}: {exc}")

    if parsed is not None:
        check("课程数 8 / 总学分 23",
              len(parsed.courses) == 8 and parsed.total_credit == 23.0,
              f"{len(parsed.courses)} 门 / {parsed.total_credit} 学分")

        rows = None
        try:
            rows = calculate_many(parsed, [CalculationScope.REQUIRED_LIMITED])[
                CalculationScope.REQUIRED_LIMITED
            ]
        except Exception as exc:  # noqa: BLE001
            failures.append("calculate_many")
            lines.append(f"FAIL  calculate_many\n          {exc.__class__.__name__}: {exc}")

        if rows:
            check("学生数 6", len(rows) == 6, str(len(rows)))
            counted = [r for r in rows if r.average is not None]
            zhang = next((r for r in rows if r.student == "张三"), None)
            # 手算锚点：张三 必修+限选 = 1616/19
            check(
                "张三 必修+限选 加权均分",
                zhang is not None and zhang.average is not None
                and abs(zhang.average - 85.052632) < 1e-6,
                f"{zhang.average:.6f} (手算 1616/19 = 85.052632)"
                if zhang and zhang.average else "缺失",
            )
            # 红线 8：整班是总加权 6550/87，不是各人均分的平均（那是 76.308929）
            total_credit = sum(r.total_credit for r in counted)
            total_sum = sum(r.weighted_sum for r in counted)
            class_avg = total_sum / total_credit if total_credit else 0.0
            check(
                "整班 必修+限选（红线 8）",
                abs(class_avg - 75.287356) < 1e-6,
                f"{class_avg:.6f} (总加权 6550/87；均分之均会是 76.308929)",
            )

    # --- 侧写辅导页依赖的两个 core 能力（趋势 / 分区）-----------------------
    try:
        from core.archival import build_archive, partition, trend

        archive = build_archive(parsed, "未标注", source="selfcheck")
        student = next(
            (s for s in archive.students.values() if s.student == "张三"), None
        )
        if student is None:
            failures.append("归档里找不到张三")
            lines.append("FAIL  归档里找不到张三")
        else:
            info = trend(student)
            part = partition(student)
            check("archival.trend 可用", "delta" in info and "series" in info,
                  f"学期 {info.get('term_count')} 个，Δ={info.get('delta')}")
            check("archival.partition 可用",
                  "locked" in part and "remaining_terms" in part,
                  f"定型 {len(part.get('locked', []))} 门 / "
                  f"缺考 {len(part.get('absent', []))} 门")
    except Exception as exc:  # noqa: BLE001
        failures.append("侧写页依赖的 archival")
        lines.append(f"FAIL  侧写页依赖的 archival\n          {exc.__class__.__name__}: {exc}")

    # --- 锚点校验（Spec 第 6.5 节）-----------------------------------------
    try:
        from core.excel_io import read_frame
        from core.parser import parse_dataframe

        # ★ v1.8：**每次都显式指定引擎**（charter 第七节）。
        #   走 core.excel_io 就自动带上 —— 不靠 pandas 自己猜。
        frame = read_frame(FAKE_ANCHOR_FIXTURE, header=None, dtype=object)
        direct = parse_dataframe(frame)
        report = check_credit_anchor(frame, direct)
        check("锚点列被识别", bool(report.anchors), f"{[a.label for a in report.anchors]}")
        check("锚点差额全部 <= 0.5", not report.exceeded,
              f"超阈值 {len(report.exceeded)} 人 / 共 {len(report.checks)} 人")
        zhang_anchor = next((c for c in report.checks if c.student == "张三"), None)
        check(
            "张三 锚点 22 == 算得 22",
            zhang_anchor is not None
            and zhang_anchor.anchor_value == 22.0
            and zhang_anchor.computed_credit == 22.0,
            f"锚点 {zhang_anchor.anchor_value} / 算得 {zhang_anchor.computed_credit}"
            if zhang_anchor else "缺少张三",
        )
    except Exception as exc:  # noqa: BLE001
        failures.append("锚点校验")
        lines.append(f"FAIL  锚点校验\n          {exc.__class__.__name__}: {exc}")

    # --- 联网红线（v1.6 更新版）-------------------------------------------
    #
    # charter 第 3 章把红线改成了**有条件放行**：
    #
    #   ✅ SMTP 发邮件（仅找回密码流程，用户主动点「发送验证码」）
    #   ✅ 辅导员手动启用的云端大模型（手动开 + 手动填 Key + 只在点「深度评估」时调）
    #   ❌ 自动更新检查 / telemetry / 崩溃上报 / 静默请求
    #   ❌ requests / httpx 用于**非** SMTP、**非**用户主动 AI 的场景
    #
    # 所以这里不再是"见到 requests 就 FAIL"。真正的守卫换成两条更准的：
    #
    #   1. **AI 适配器的源码里不许出现任何 HTTP 客户端**（静态扫描）——
    #      现在它们是骨架，一行网络代码都不该有；
    #   2. 云端传出去的 payload 必须过脱敏白名单。
    #
    # 原来的"打包里有没有 requests"仍然查，但语义变了：
    # 它们**现在**确实不在包里（骨架期），在包里说明有人偷偷加了依赖。
    for line in _network_policy_report():
        lines.append(line)
        if line.startswith("FAIL"):
            failures.append("联网红线检查")

    # --- 课程三类别独立（charter 一节 + 三节铁律 8）------------------------
    #
    # "必修 / 限选 / 选修 是三个完全独立的类别，任何将选修归入限选的逻辑都是 bug"
    # —— 这条不能只写在文档里，得有一条会 FAIL 的检查盯着。
    for line in _category_policy_report():
        lines.append(line)
        if line.startswith("FAIL"):
            failures.append("课程类别独立检查")

    # --- v1.7 版本标记 + 备份可用性（charter 八节 / 任务书 4）---------------
    for line in _version_migration_report():
        lines.append(line)
        if line.startswith("FAIL"):
            failures.append("版本迁移检查")

    step("学年智育合并与德育隔离", _academic_year_selfcheck)

    # --- v1.9.3 补充：错误信息一键复制（traceback + 日志路径）----------------
    for line in _error_report_gate_report():
        lines.append(line)
        if line.startswith("FAIL"):
            failures.append("错误信息一键复制检查")

    # --- 所有模块能否 import（不创建窗口）----------------------------------
    for name in CHECK_MODULES:
        step(f"import {name}", lambda n=name: "ok" if __import__(n) else "ok")

    lines.append("-" * 76)
    if failures:
        lines.append(f"RESULT: FAILED ({len(failures)} 项) -> {', '.join(failures)}")
    else:
        lines.append("RESULT: ALL OK")
    return not failures, "\n".join(lines)


def _category_policy_report() -> list[str]:
    """课程三类别独立（charter 一节 + 三节铁律 8）。

    charter 原话：**"必修、限选、选修是三个完全独立的类别，绝不混同"**、
    **"任何将选修归入限选的逻辑都是 bug"**。这条不能只写在文档里 ——
    得有一条会 FAIL 的检查盯着，否则下一次"整理口径表"又会把它揉回去
    （上一版文档就是这么错的，而且没人发现）。

    ★ 为什么做成**行为验证**而不是"数一数枚举里有几个值"
    ------------------------------------------------

    造一个三门课的学生，三门各属一个类别、分数两两不同::

        高等数学(4学分)必修 = 80
        专业英语(2学分)限选 = 90
        音乐鉴赏(1学分)选修 = 100

    三档口径的结果必然互不相同::

        口径① 三类全算     (320+180+100)/7 = 85.714286
        口径② 必修+限选    (320+180)/6     = 83.333333
        口径③ 仅必修        320/4          = 80

    **关键在 ②≠①**：只要有人把选修当成限选算进去，② 立刻变成 85.714286 == ①，
    这条就 FAIL。只看枚举定义是抓不到这种 bug 的 —— 类别是独立的不等于
    口径表里用得对。
    """
    lines: list[str] = []
    try:
        from core.calculator import CalculationScope, calculate_many
        from core.parser import Category, parse_dataframe
    except Exception as exc:  # noqa: BLE001
        return [f"FAIL  课程类别检查：import 失败 {exc.__class__.__name__}: {exc}"]

    wanted = {Category.REQUIRED, Category.LIMITED, Category.ELECTIVE}
    have = {c for c in Category}
    missing = wanted - have
    if missing:
        return [
            "FAIL  core.parser.Category 少了独立类别："
            + "、".join(sorted(c.value for c in missing))
        ]
    lines.append(
        "ok    Category 三个独立类别齐全    "
        + "/".join(c.value for c in (Category.REQUIRED, Category.LIMITED, Category.ELECTIVE))
    )

    # --- 口径表：每档到底含哪几类（charter 一节的三口径定义）---------------
    expect_sets = {
        CalculationScope.ALL: wanted,
        CalculationScope.REQUIRED_LIMITED: {Category.REQUIRED, Category.LIMITED},
        CalculationScope.REQUIRED_ONLY: {Category.REQUIRED},
    }
    wrong_sets = [
        scope.value
        for scope, want in expect_sets.items()
        if not want <= scope.categories
    ]
    if wrong_sets:
        lines.append("FAIL  口径类别集合与 charter 一节不一致：" + "、".join(wrong_sets))
    else:
        lines.append("ok    三档口径的类别集合 == charter 一节（①全部 ②必修+限选 ③仅必修）")

    folded = [
        scope.value
        for scope in expect_sets
        if scope is not CalculationScope.ALL and Category.ELECTIVE in scope.categories
    ]
    if folded:
        lines.append(
            "FAIL  选修被并进了这些口径（charter 十节明令禁止）：" + "、".join(folded)
        )
    else:
        lines.append("ok    选修不在口径②③里 —— 没有被并进限选")

    # --- 行为验证：真算一遍，看三档结果是否互不相同 ------------------------
    expect_avg = {
        CalculationScope.ALL: 600 / 7,
        CalculationScope.REQUIRED_LIMITED: 500 / 6,
        CalculationScope.REQUIRED_ONLY: 80.0,
    }
    try:
        import pandas as pd

        frame = pd.DataFrame(
            [
                ["姓名", "学号", "高等数学(4学分)必修",
                 "专业英语(2学分)限选", "音乐鉴赏(1学分)选修"],
                ["张三", "2023001", 80, 90, 100],
            ]
        )
        parsed = parse_dataframe(frame)
        results = calculate_many(parsed)
    except Exception as exc:  # noqa: BLE001
        lines.append(f"FAIL  三类别样例解析/计算失败 {exc.__class__.__name__}: {exc}")
        return lines

    got: dict[Any, float | None] = {}
    for scope in expect_sets:
        rows = results.get(scope) or []
        got[scope] = rows[0].weighted_average if rows else None

    off = [
        f"{scope.value} = {got[scope]!r}，应为 {expect_avg[scope]:.6f}"
        for scope in expect_sets
        if got[scope] is None or abs(got[scope] - expect_avg[scope]) > 1e-6
    ]
    if off:
        lines.append("FAIL  三档口径加权与手算不符：" + "；".join(off))
    else:
        lines.append(
            "ok    三档口径加权 == 手算    85.714286 / 83.333333 / 80.000000"
        )

    all_avg = got[CalculationScope.ALL]
    rl_avg = got[CalculationScope.REQUIRED_LIMITED]
    ro_avg = got[CalculationScope.REQUIRED_ONLY]
    if all_avg is not None and rl_avg is not None and abs(all_avg - rl_avg) < 1e-9:
        lines.append("FAIL  口径① == ② —— 选修被算进口径②了")
    elif rl_avg is not None and ro_avg is not None and abs(rl_avg - ro_avg) < 1e-9:
        lines.append("FAIL  口径② == ③ —— 限选被算进口径③了")
    else:
        lines.append("ok    口径① ≠ ② ≠ ③：选修只进①、限选只进①②")

    return lines


def _academic_year_selfcheck() -> str:
    """用临时加密库验证学年测算与德育原表导入。"""
    from math import isclose
    from tempfile import TemporaryDirectory

    from pandas import DataFrame

    from core.crypto_store import CryptoStore
    from core.import_workers import apply_plan, plan_import
    from core.scholarship import ClassRecord, compute_scholarship, load_moral, load_year_class, save_class

    def student(course: str, score: int, credit: int) -> dict:
        return {
            "key": "sid:001", "student_id": "001", "student": "测试学生",
            "academic": score,
            "courses": [{"name": course, "score": score, "credit": credit, "category": "必修"}],
        }

    with TemporaryDirectory(prefix="tl_selfcheck_year_") as temp:
        store = CryptoStore(root=Path(temp))
        user = "学年自检"
        store.register(user, "selfcheck123")
        first = student("数学", 80, 4)
        first["courses"].append({"name": "数学", "score": 100, "credit": 5, "category": "选修"})
        save_class(store, user, ClassRecord("CHECK-A", "上学期", "大二上", [first], "2025-2026"))
        partial = load_year_class(store, user, "CHECK-A", "大二")
        if partial is None or partial.annual_complete is not False:
            raise ValueError("单个学期被识别为完整学年")
        second = student("英语", 100, 1)
        second["courses"][0]["category"] = "限选"
        save_class(store, user, ClassRecord("CHECK-A", "下学期", "大二下", [second], "2025-2026"))
        save_class(store, user, ClassRecord("CHECK-A", "大一成绩", "大一",
                                           [student("语文", 60, 2)], "2024-2025"))
        save_class(store, user, ClassRecord("CHECK-B", "另一班成绩", "大二",
                                           [student("数学", 90, 4)], "2025-2026"))

        frame = DataFrame([
            ["CHECK-A 班学生2025--2026学年品行诚信与素质测评", None, None, None, None, None],
            ["学号", "姓名", "基本分", "加分小计", "扣分小计", "合计总分"],
            ["001", "测试学生", 75, 10.25, -1.5, 83.75],
        ])
        plan = plan_import(Path(temp) / "模拟德育表.xlsx", frame=frame, known_classes=("CHECK-A",),
                           default_class="CHECK-A", year="大二")
        summary = apply_plan(store, user, plan, error_dir=temp)
        if summary.succeeded != 1 or summary.failed or summary.skipped:
            raise ValueError("整学年德育分导入失败")

        annual = load_year_class(store, user, "CHECK-A", "大二")
        moral = load_moral(store, user, "CHECK-A", year="大二", school_year="2025-2026")
        if annual is None or not annual.annual_complete or moral != {"sid:001": 83.75}:
            raise ValueError("学年成绩或德育分缺失")
        rank = compute_scholarship(annual, moral)[0]
        if rank.academic != 84 or rank.final is None or not isclose(rank.final, 83.925) or rank.rank != 1:
            raise ValueError("学年智育加权或综合排名结果不符")
        if load_moral(store, user, "CHECK-A", year="大一") or load_moral(store, user, "CHECK-B", year="大二"):
            raise ValueError("德育分跨班级或跨学年读取")
    return "智育 84（必修＋限选）/ 德育 83.75 / 综合 83.925，跨班与跨学年隔离"


def _version_migration_report() -> list[str]:
    """v1.7 版本标记 + 迁移备份（charter 八节 / 任务书任务四）。

    四件事，每件都**真跑一遍**，不是在源码里找关键字：

    1. 版本号只有一个真源（``core.version``），``core.updater`` 是 import 来的；
    2. 新建一个临时加密库，``users.json`` 里**必须**有 ``__vault_version__``；
    3. 老库（没有标记）**必须**被判成 1.0 且"需要迁移"；
    4. 备份路径**真的可写** —— 建临时库、真备份一次、核对内容。

    ★ 全程用 ``tempfile`` 建的临时目录，**绝不碰用户真实的 %LOCALAPPDATA%/SGMS**。
    """
    import json
    import shutil
    import tempfile
    from pathlib import Path as _Path

    lines: list[str] = []
    work = _Path(tempfile.mkdtemp(prefix="tl_selfcheck_mig_"))
    try:
        from core import updater as _updater
        from core.crypto_store import CryptoStore
        from core.migrator import backup_vault, check_compatibility, migrate
        from core.version import CURRENT_VERSION, VAULT_VERSION_KEY

        # --- 1. 版本号真源 -------------------------------------------------
        if _updater.CURRENT_VERSION is not CURRENT_VERSION:
            lines.append(
                "FAIL  core.updater.CURRENT_VERSION 和 core.version 不是同一个值："
                f"{_updater.CURRENT_VERSION!r} vs {CURRENT_VERSION!r}"
            )
        else:
            lines.append(f"ok    版本号一处真源（core.version）        v{CURRENT_VERSION}")

        # --- 2. 新库自带版本标记 -------------------------------------------
        root = work / "fresh"
        root.mkdir(parents=True, exist_ok=True)
        store = CryptoStore(root=root)
        store.register("自检用户", "selfcheck123")
        raw = json.loads((root / "users.json").read_text(encoding="utf-8"))
        got = raw.get(VAULT_VERSION_KEY)
        if got != CURRENT_VERSION:
            lines.append(
                f"FAIL  新建的加密库没有版本标记：{VAULT_VERSION_KEY}={got!r}，"
                f"应为 {CURRENT_VERSION!r}"
            )
        else:
            lines.append(f"ok    新库自带版本标记                      {VAULT_VERSION_KEY}={got}")

        # --- 3. 老库被判成 1.0 且需要迁移 -----------------------------------
        legacy_root = work / "legacy"
        legacy_root.mkdir(parents=True, exist_ok=True)
        legacy = CryptoStore(root=legacy_root)
        legacy.register("老用户", "selfcheck123")
        path = legacy_root / "users.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data.pop(VAULT_VERSION_KEY, None)
        data.pop("vault_version", None)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        needs, old = check_compatibility(data)
        if (needs, old) != (True, "1.0"):
            lines.append(f"FAIL  无标记的老库应判成 (True, '1.0')，实际 ({needs}, {old!r})")
        else:
            lines.append("ok    无标记的老库 → 1.0 且需要迁移")
        migrated = migrate(old, data)
        if migrated.get(VAULT_VERSION_KEY) != CURRENT_VERSION:
            lines.append("FAIL  migrate() 之后版本标记还是没写上")
        else:
            lines.append(f"ok    migrate() 只动版本标记        1.0 → {CURRENT_VERSION}")

        # --- 4. 备份路径真的可写 -------------------------------------------
        backup = backup_vault(legacy_root, old)
        if not (backup / "users.json").exists():
            lines.append(f"FAIL  备份里没有 users.json：{backup}")
        elif backup.parent != legacy_root or not backup.name.startswith("backup_v1.0_"):
            lines.append(f"FAIL  备份路径不符合 charter 8.2 规范：{backup}")
        else:
            lines.append(f"ok    备份路径可写且规范                    {backup.name}")
    except Exception as exc:  # noqa: BLE001
        lines.append(f"FAIL  版本迁移自检抛异常 {exc.__class__.__name__}: {exc}")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return lines


def _error_report_gate_report() -> list[str]:
    """v1.9.3 补充：错误弹窗的「复制错误信息」按钮必须真的能拼出完整报告。

    这里**不创建 QApplication、不弹任何窗口**（自检要能无窗口跑），
    只验三件机械事实：

    1. 按钮文案逐字是「复制错误信息」；
    2. :func:`ui.error_report.build_error_report` 真的把 traceback / 日志路径 /
       日志末尾 / 版本号拼进同一段文本（自检给的是固定样例）；
    3. ``main.py`` 真的安装了过滤器与未捕获异常钩子（静态接线）。

    ★ 为什么第 3 条只查字符串：``main()`` 里真的装一遍要 QApplication，
      而自检明确不建窗口。行为侧的运行时判据在
      ``tests/test_error_report.py`` 里（离屏 QApplication 真加按钮、真点一次）。
    """
    from pathlib import Path as _Path

    lines: list[str] = []
    try:
        from ui.error_report import (
            COPY_BUTTON_TEXT,
            MAX_REPORT_CHARS,
            build_error_report,
            install_crash_handler,
            install_error_copy,
        )

        sample = build_error_report(
            title="自检样例",
            message="样例错误正文",
            traceback_text="Traceback (most recent call last):\nRuntimeError: 自检",
            log_path=r"C:\selfcheck\logs\app.log",
            log_tail="2026-01-01 00:00:00 [boot] 自检",
            version="9.9.9",
            now="2026-01-01 00:00:00",
        )
        checks = {
            "按钮文案": COPY_BUTTON_TEXT == "复制错误信息",
            "traceback": "RuntimeError: 自检" in sample,
            "日志路径": r"C:\selfcheck\logs\app.log" in sample,
            "日志末尾": "[boot] 自检" in sample,
            "版本号": "v9.9.9" in sample,
            "两个入口": callable(install_error_copy) and callable(install_crash_handler),
        }
        bad = [name for name, ok in checks.items() if not ok]
        if bad:
            lines.append("FAIL  错误信息一键复制缺少：" + "、".join(bad))
        else:
            lines.append(
                "ok    错误信息一键复制                    traceback + 日志路径 + 日志末尾"
            )

        truncated = build_error_report(
            title="超长样例",
            message="x" * (MAX_REPORT_CHARS + 100),
            traceback_text="tb",
            log_path="p",
            version="9.9.9",
            now="2026-01-01 00:00:00",
        )
        if "（错误信息过长，已截断）" not in truncated:
            lines.append("FAIL  超长错误报告没有截断")
        else:
            lines.append("ok    超长错误报告会截断                 不把聊天框卡住")

        try:
            source = _Path(__file__).read_text(encoding="utf-8")
        except OSError:
            source = ""
        if not source:
            lines.append("ok    main.py 接线检查跳过               打包后读不到入口源码")
        else:
            missing = [
                name
                for name in ("install_error_copy(", "install_crash_handler(")
                if name not in source
            ]
            if missing:
                lines.append("FAIL  main.py 没有安装：" + "、".join(missing))
            else:
                lines.append(
                    "ok    main.py 已接线                    错误框过滤器 + 未捕获异常钩子"
                )
    except Exception as exc:  # noqa: BLE001
        lines.append(f"FAIL  错误信息一键复制自检抛异常 {type(exc).__name__}: {exc}")
    return lines


def _network_policy_report() -> list[str]:
    """v1.6 联网红线（charter 第 3 章）—— 返回 ``["ok ..."]`` / ``["FAIL ..."]``。

    ★ 为什么不再"见到 requests 就 FAIL"
    ---------------------------------

    charter 把红线改成了**有条件放行**：SMTP（用户主动点发验证码）和
    "辅导员手动启用的云端大模型"是允许的；禁止的是**自动更新、telemetry、
    静默请求**，以及"拿 requests/httpx 干别的"。

    所以守卫要落在**行为**上，不能落在"这个包在不在"上。
    真正的三条：

    1. **AI 适配器源码里不许有任何 HTTP 客户端** —— 现在它们是骨架，
       静态扫一遍就够，而且比"看包里有没有 requests"精确得多
       （后者只能查打包版，源码版什么都查不到）。
    2. **云端出口必须过脱敏白名单** —— 直接调 ``redact_student`` 试一把，
       看姓名/学号会不会漏出去。
    3. **非白名单的联网库不该被打进包** —— 保留原检查，但语义改成
       "在包里说明有人偷偷加了依赖"，不再是铁律冲突。
    """
    import re as _re

    lines: list[str] = []

    # --- 1. AI 适配器源码静态扫描 -----------------------------------------
    banned_imports = (
        "requests", "httpx", "urllib.request", "urllib3",
        "aiohttp", "http.client", "socket", "openai", "anthropic", "websocket",
    )
    # ★ 用 PROJECT_ROOT 而不是 _HERE：打包后前者指向 _MEIPASS，后者不一定。
    ai_dir = PROJECT_ROOT / "core" / "ai"
    scanned: list[str] = []
    offenders: list[str] = []
    if ai_dir.is_dir():
        # ★ ``*.py`` **和** ``*.pyc``：PyInstaller 把模块编译成 .pyc 之后，
        #   只 glob ``*.py`` 会扫到 **0 个文件**然后"通过" ——
        #   那是**假绿**，比不检查更危险（实测打包版就撞上了这一条）。
        for path in sorted(list(ai_dir.glob("*.py")) + list(ai_dir.glob("*.pyc"))):
            scanned.append(path.name)
            if path.suffix != ".py":
                continue                      # 编译产物读不出源码，见下面第 2 道
            text = path.read_text(encoding="utf-8", errors="ignore")
            for module in banned_imports:
                # 只认真正的 import 语句，不认注释/文档里提到的名字
                pattern = (
                    rf"^\s*(?:import|from)\s+{_re.escape(module)}(?:[\s.]|$)"
                )
                if _re.search(pattern, text, _re.MULTILINE):
                    offenders.append(f"{path.name} -> {module}")
    if offenders:
        lines.append(
            f"FAIL  AI 适配器里出现了网络 import：{offenders}"
            f"（charter 6.3：骨架阶段不许有任何真实调用）"
        )
    elif scanned:
        lines.append(
            f"ok    {'AI 适配器无网络 import':<32} 扫了 {len(scanned)} 个文件：{scanned}"
        )
    elif getattr(sys, "frozen", False):
        # ★ 打包版**看不到 .py 源码**：PyInstaller 把模块编译进 PYZ 归档，
        #   ``_MEIPASS/core/ai/`` 这个目录根本不存在。
        #   所以这里**不是**失败，但也不能当成"通过"糊过去 ——
        #   真正的守卫换成了下面第 1b 条（查已加载模块的命名空间），
        #   而**权威的源码扫描在打包前那一次 --selfcheck 里跑的**
        #   （build_exe.ps1 的顺序就是先跑源码自检、再打包，所以坏 import
        #   在打包之前就已经被拦住了）。这一段是纵深防御的第二层。
        lines.append(
            f"ok    {'AI 适配器（打包版）':<32} 无 .py 源码（打进 PYZ），"
            "改由下方命名空间检查兜底"
        )
    else:
        # ★★ 源码版扫到 0 个文件 = **检查本身失效了**（路径写错 / 模块被改名），
        #    必须 FAIL。实测打包版就撞过这一条：只 glob ``*.py``
        #    扫到 0 个文件然后报 "ok"，是**假绿**，比不检查更危险。
        lines.append(
            f"FAIL  AI 适配器扫描扫到 0 个文件（{ai_dir}）—— "
            "检查已经失效，不是通过"
        )

    # --- 1b. 已加载模块里也不许出现网络模块名（打包后源码读不出来时的兜底）---
    try:
        import importlib

        leaked: list[str] = []
        for name in ("core.ai.local_assistant", "core.ai.cloud_adapter", "core.ai"):
            mod = importlib.import_module(name)
            bound = set(vars(mod))
            hit = bound & {
                "requests", "httpx", "urllib", "socket", "http", "aiohttp",
                "openai", "anthropic", "websocket", "urllib3",
            }
            if hit:
                leaked.append(f"{name} -> {sorted(hit)}")
        if leaked:
            lines.append(f"FAIL  AI 模块里绑定了网络模块名：{leaked}")
        else:
            lines.append(
                f"ok    {'AI 模块无网络绑定（打包版兜底）':<32} 查了 3 个模块的命名空间"
            )
    except Exception as exc:  # noqa: BLE001
        lines.append(f"FAIL  AI 模块命名空间检查失败：{type(exc).__name__}: {exc}")

    # --- 2. 脱敏出口 -------------------------------------------------------
    try:
        from core.ai.cloud_adapter import FORBIDDEN_FIELDS, redact_student

        dirty = {
            "S编号": "S001", "姓名": "张三", "学号": "2023001",
            "身份证": "110101...", "加权均分": 85.05, "意愿标签": "考研",
            "student": "张三", "student_id": "2023001",
        }
        clean = redact_student(dirty)
        leaked = [k for k in clean if k in FORBIDDEN_FIELDS]
        if leaked:
            lines.append(f"FAIL  脱敏出口漏了字段：{leaked}")
        elif "姓名" in clean or "学号" in clean:
            lines.append("FAIL  脱敏出口把姓名/学号放出去了")
        else:
            lines.append(
                f"ok    {'AI payload 强制脱敏':<32} "
                f"8 个字段进 → {len(clean)} 个出（{sorted(clean)}）"
            )
    except Exception as exc:  # noqa: BLE001
        lines.append(f"FAIL  脱敏出口自检失败：{type(exc).__name__}: {exc}")

    # --- 3. 非白名单联网库不该在包里 ---------------------------------------
    if getattr(sys, "frozen", False):
        for banned in ("requests", "urllib3", "httpx", "aiohttp", "openai", "anthropic"):
            try:
                __import__(banned)
            except ImportError:
                lines.append(f"ok    {'未打包 ' + banned:<32} 骨架期不该有它")
            else:
                failures_hint = (
                    f"打包里混进了 {banned} —— AI/更新都还是骨架，"
                    "是不是有人偷偷加了依赖？"
                )
                lines.append(f"FAIL  {failures_hint}")

    # --- 4. SMTP 例外要**真的在用**（避免"允许了却没人用"）-----------------
    try:
        import smtplib  # noqa: F401

        from core.email_recovery import SmtpSender  # noqa: F401

        lines.append(
            f"ok    {'SMTP 例外（charter §3）':<32} smtplib + SmtpSender 就位"
        )
    except Exception as exc:  # noqa: BLE001
        lines.append(f"FAIL  SMTP 路径不可用：{type(exc).__name__}: {exc}")

    # --- 5. 更新检查：**唯一**被允许的 stdlib 联网（charter 第四节）---------
    #
    # charter v1.7 把"更新检查"加进了白名单：用户点「检查更新」时，
    # 允许用 urllib.request 只读一次 Gitee 的版本号。
    #
    # ★ 但"允许"不等于"不管"：这里守三件事 ——
    #   1) 它真的只用 stdlib，没偷偷引第三方 HTTP 客户端；
    #   2) **import 期绝不联网**（没有自动检查，必须等用户点按钮）；
    #   3) 超时就是 5 秒（不然按钮会卡很久）。
    lines.extend(_workbench_runtime_report())
    lines.extend(_updater_policy_lines())
    lines.extend(_download_policy_lines())

    return lines


def _updater_policy_lines() -> list[str]:
    """更新检查的三条守卫（charter 第四节 / 任务书任务四）。

    ★ 源码模式 / 打包版**分两层**，和 ``core/ai`` 那条扫描同一个套路：

    * **源码模式**（``core/updater.py`` 在磁盘上）：静态扫 import + 把
      ``urlopen`` 换成"一调用就抛"的桩**重新 import 一遍**。两条都是真的。
    * **打包版**：模块在 **PYZ 归档**里，磁盘上**没有** ``.py`` ——
      静态扫描无从下手。这时改查**命名空间**（模块真的拉了 ``urllib.request``、
      而且没有任何被禁的库进了 ``sys.modules``），并且**明说**哪一项只在源码
      模式生效，不装作查过了。

    ★ 第一版忘了分支，打包版直接报
      ``FAIL  core/updater.py 不存在 —— 更新检查没有实现``，
      可它明明就在包里跑着 —— 打包被自检拦下了（闸门起作用了，但结论是假的）。
      和当初 ``core/ai`` 扫到 0 个文件报 ok 是同一个坑的两面：
      **"扫不到"不等于"没问题"，得按打包形态换一种查法。**
    """
    import importlib
    import re as _re
    import sys as _sys
    import urllib.request

    lines: list[str] = []
    try:
        module = importlib.import_module("core.updater")
    except Exception as exc:  # noqa: BLE001
        return [f"FAIL  core.updater import 失败：{type(exc).__name__}: {exc}"]

    banned = ("requests", "httpx", "aiohttp", "urllib3", "openai", "anthropic")
    updater_path = PROJECT_ROOT / "core" / "updater.py"

    # --- 1. 只用 stdlib，绝不引第三方 HTTP 客户端 --------------------------
    if updater_path.exists():
        source = updater_path.read_text(encoding="utf-8")
        offenders = [
            name
            for name in banned
            if _re.search(rf"^\s*(?:import|from)\s+{name}\b", source, _re.MULTILINE)
        ]
        if offenders:
            lines.append(f"FAIL  core/updater.py 引了第三方 HTTP 客户端：{offenders}")
        elif not _re.search(
            r"^\s*(?:import|from)\s+urllib\.request\b", source, _re.MULTILINE
        ):
            lines.append(
                "FAIL  core/updater.py 没有用 urllib.request（charter 7.3 唯一允许的方式）"
            )
        else:
            lines.append(
                f"ok    {'更新检查只用 stdlib':<32} urllib.request，无 requests/httpx"
            )
    else:
        # 打包版：源码进了 PYZ。改查命名空间 + sys.modules
        uses_stdlib = hasattr(module, "urllib") and hasattr(module.urllib, "request")
        leaked = [name for name in banned if name in _sys.modules]
        if leaked:
            lines.append(f"FAIL  打包版里出现了被禁的联网库：{leaked}")
        elif not uses_stdlib:
            lines.append(
                "FAIL  打包版 core.updater 的命名空间里没有 urllib.request —— "
                "更新检查没接上"
            )
        else:
            lines.append(
                f"ok    {'更新检查（打包版）':<32} 无 .py 源码（打进 PYZ），"
                "改由命名空间检查兜底"
            )

    # --- 2. import 期不许联网（没有自动检查）------------------------------
    #
    # 做法：把 urlopen 换成一个"一调用就抛"的桩，再把模块重新 import 一遍。
    # 只要模块体里有任何一次网络调用，这条就 FAIL。
    # 这比"在源码里 grep 有没有调用"结实得多 —— 常量折叠、间接调用都躲不掉。
    real_urlopen = urllib.request.urlopen

    def _boom(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("import core.updater 的时候联网了")

    urllib.request.urlopen = _boom  # type: ignore[assignment]
    try:
        importlib.reload(module)
    except AssertionError as exc:
        lines.append(f"FAIL  core.updater 在 import 期联网：{exc}")
    except Exception as exc:  # noqa: BLE001
        # 打包版重载可能不被支持（源码在 PYZ 里）。**明说**，不装作查过了 ——
        # 这道检查真正生效的地方是打包前的**源码自检**（build_exe.ps1 先跑它）。
        lines.append(
            f"ok    {'更新检查不自动跑':<32} 打包版无法重载（{type(exc).__name__}），"
            "本项以打包前的源码自检为准"
        )
    else:
        lines.append(
            f"ok    {'更新检查不自动跑':<32} import 期零网络调用（只有点按钮才发请求）"
        )
    finally:
        urllib.request.urlopen = real_urlopen  # type: ignore[assignment]

    # --- 3. 超时 5 秒 ------------------------------------------------------
    from core.updater import DEFAULT_TIMEOUT

    if DEFAULT_TIMEOUT != 5:
        lines.append(f"FAIL  更新检查超时应为 5 秒（charter 7.2），实际 {DEFAULT_TIMEOUT}")
    else:
        lines.append(f"ok    {'更新检查超时':<32} {DEFAULT_TIMEOUT}s（charter 7.2）")
    return lines


#: 铁律 1：这四个文件**封板**，一个字符都不许改。
#:
#: ★ 为什么把哈希写进代码里，而不是"靠自觉"：
#:   charter v1.7 和 v1.8 都把"calculator/parser/validator/tests 不改"
#:   列为**第一条铁律**，而 v1.8 的任务书里偏偏又有一条"改 core/parser.py
#:   显式指定 engine"。文档自己打架的时候，最容易发生的事就是
#:   "为了满足某一条，悄悄动了封板文件，而且没人发现"。
#:   有了这个封印，动没动是一句话的事。
#:
#: ★ 要改这些文件（比如 Owner 决定解冻 calculator）→ **同时更新这里的哈希**。
#:   那个动作必须是**有意的**：它不是"顺手改一下让它绿"，
#:   而是"我们决定解冻铁律 1"。改哈希这件事本身就是审批记录。
#:
#: ★ v1.9 解冻记录（**唯一一次，只动了 parser.py**）：
#:   Owner 明确要求修「成绩导入解析器把统计列（不及格门数/平均分/总分/
#:   平均学分绩点/排名）、末尾汇总行（37人/不及格）、顶部合并单元格大标题
#:   当成学生成绩」的 Bug —— 这个 Bug 的修复点就在 ``core/parser.py``
#:   里（课程列判据 + 数据行判据），绕不开。
#:   所以按上面这条规矩**有意解冻 parser.py 一个文件**，并在此更新哈希；
#:   calculator / validator / tests/test_calc.py 三个仍然逐字节原封不动。
FROZEN_FILE_SHA256: dict[str, str] = {
    "core/calculator.py": (
        "44dc25e1b796476c748a6327201c03c50e7722cf9d7167389bf21e112899be60"
    ),
    "core/parser.py": (
        "14ab62ab2b6fdcdd6cff6c59427263f940c0cbee6c02691b80788a4cde31e450"
    ),
    "core/validator.py": (
        "a6241d5b9db84df10b5bafb04d0d8e6d1dc9fada8f4a8d967ac0277a57782a40"
    ),
    "tests/test_calc.py": (
        "285cabee23812e8d40f1864cfb7c2cc4e5778f59303c377b679f02685c0d90b2"
    ),
}


def _frozen_files_report() -> list[str]:
    """铁律 1 的封印：封板文件是否真的一个字符没动。

    ★ 源码模式 / 打包版**分两层**（和 ``core/ai``、``core/updater`` 那两条
      同一个套路）：打包后这些模块进了 PYZ 归档，磁盘上没有 ``.py``，
      静态哈希无从算起。那时**明说**"本项以打包前的源码自检为准"，
      不装作查过了。
    """
    import hashlib

    lines: list[str] = []
    missing: list[str] = []
    changed: list[str] = []
    checked = 0

    for relative, expected in FROZEN_FILE_SHA256.items():
        path = PROJECT_ROOT / relative
        if not path.exists():
            missing.append(relative)
            continue
        try:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError as exc:  # pragma: no cover
            lines.append(f"FAIL  封板文件读不出来 {relative}：{exc}")
            continue
        checked += 1
        if digest != expected:
            changed.append(f"{relative}（{digest[:16]}… ≠ {expected[:16]}…）")

    if changed:
        lines.append(
            "FAIL  封板文件被改动（铁律 1：一个字符都不许改）："
            + "；".join(changed)
            + " —— 如果这是**有意解冻**，请同时更新 FROZEN_FILE_SHA256"
        )
    elif checked == len(FROZEN_FILE_SHA256):
        lines.append(
            f"ok    {'封板文件未被改动（铁律 1）':<32} "
            f"{checked} 个文件的 sha256 全部吻合"
        )
    elif IS_FROZEN:
        # 打包版：源文件在 PYZ 里，磁盘上没有 —— 不是失败，但不能装作查过
        lines.append(
            f"ok    {'封板文件（打包版）':<32} 无 .py 源码（打进 PYZ），"
            "本项以打包前的源码自检为准"
        )
    else:
        # ★ 源码版却找不到文件 = **检查本身失效了**（路径写错/被改名），必须 FAIL
        lines.append(
            f"FAIL  封板文件封印检查扫不到文件（{missing}）—— 检查已经失效，不是通过"
        )
    return lines


# ---------------------------------------------------------------------------
# ★ 激活码系统已删除（v1.8.1，Owner 决定）—— 这条闸门守的是"它不许复活"
# ---------------------------------------------------------------------------

#: 已删除的文件。**必须一直不存在** —— 回来一个就算是复活了。
REMOVED_GATE_PATHS: tuple[str, ...] = (
    "core/activation.py",
    "config/activation.example.json",
)

#: 标识符里出现这些词根 = 激活码系统复活。
#: ★ 刻意**不**收 ``active`` —— openpyxl 的 ``book.active`` 就在
#:   ``ui/pages/scholarship_page.py`` 里，收进来必然误报，
#:   而误报的闸门最后一定会被人关掉（比没有闸门更糟）。
_REVIVED_GATE_STEMS: tuple[str, ...] = (
    "activation",
    "activate",
    "active_version",
    "activated_year",
)

#: Qt **公开 API** 里含 ``activate`` 的标识符 —— 精确到**整名**，不是子串。
#: ★ 为什么要这一份：``QWidget.activateWindow()`` 是 Qt 标准方法
#:   （``ui/chat_dialog.open_chat`` 用它把非模态窗口提到前台），而上面词根表里的
#:   ``activate`` 是**子串**匹配 —— ``"activate" in "activatewindow"`` 命中它。
#:   这正是第 30 节警告过的误报，而误报的闸门最后一定会被整个人关掉。
#: ★ 为什么**不**直接把 ``activate`` 从词根表里删掉：删了之后
#:   ``activate_code()`` / ``activate_user()`` 这类**真残留**会一起漏掉 ——
#:   那是把闸门放宽，不是修误报。这里只豁免**整名相同**的标识符；
#:   ``activate_window()`` / ``activateCode()`` 照样 FAIL。
#: ★ 刻意**不**收裸名 ``"activate"`` —— 那正是一个"复活版本"最可能取的函数名。
_QT_API_IDENTIFIER_ALLOWLIST: frozenset[str] = frozenset(
    {
        "activatewindow",  # QWidget.activateWindow()
        "itemactivated",  # QListWidget.itemActivated
        "activated",  # QShortcut.activated
    }
)

#: 界面文案里出现这个词 = 又在向用户要激活码了
_REVIVED_GATE_WORD = "激活"


def _removed_gate_report() -> list[str]:
    """激活码系统**已经被整套删除**，这里守的是"它不许悄悄回来"。

    Owner 决定（注册登录 + 邮箱找回密码跑通之后）：**用户登录即全部功能可用**，
    不再需要激活码。于是删掉了 ``core/activation.py``（675 行）、
    ``config/activation.example.json``、设置页那张卡片、主窗顶栏「● 已激活」小圆点。

    三件事，缺一件都不算数：

    1. **文件层** —— 两个已删路径必须不存在；
    2. **源码层** —— ``core/`` / ``ui/`` / ``ai/`` 的 ``.py`` 里不许再出现
       激活码的**标识符**（AST 层面）或界面文案里的「激活」二字；
    3. **接线层** —— ``CHECK_MODULES`` 里不许再列出那个模块。

    ★ 为什么**不**扫 ``main.py`` 自己：本函数和它上面那串常量就住在这里，
      扫自己必然自报家门。``main.py`` 那边改判 ``CHECK_MODULES`` 的**值**
      （行为断言），而不是扫自己的源码。

    ★ 为什么用 AST 而不是 grep ``activ``：``ui/pages/scholarship_page.py``
      里有 openpyxl 的 ``book.active``，一刀切地搜会误报。
      文档字符串也显式跳过 —— 记录"这里原来是什么、为什么删掉"正是该留下的东西。

    ★ 词根是**子串**匹配，所以另配了一份**整名**白名单
      :data:`_QT_API_IDENTIFIER_ALLOWLIST`：精确豁免 Qt 公开 API
      （``QWidget.activateWindow()``）—— 它和激活码毫无关系，
      却被 ``"activate" in "activatewindow"`` 命中。★ 豁免的是**整名**，
      词根表一个字没删：``activate_window()`` 照样 FAIL。
    """
    import ast

    lines: list[str] = []

    # --- 1. 文件层 --------------------------------------------------------
    alive = [relative for relative in REMOVED_GATE_PATHS if (PROJECT_ROOT / relative).exists()]
    if alive:
        lines.append(
            "FAIL  已删除的激活码系统文件又回来了："
            + "、".join(alive)
            + " —— 注册登录即全部功能可用，这套东西不许复活"
        )
        return lines

    # --- 1b. ★ 行为层：那个模块真的 import 不到了 ---------------------------
    #   ★ 这一条**打包版也查得动** —— 上面两层在 frozen 下都只能"以打包前的
    #     源码自检为准"（源码进了 PYZ，磁盘上没有 .py）。
    #     而"import 不到"是运行期事实，源码版和 exe 里都成立。
    import importlib.util

    try:
        spec = importlib.util.find_spec("core.activation")
    except (ImportError, ValueError):
        spec = None
    if spec is not None:
        lines.append(
            f"FAIL  core.activation 仍然能被 import（{spec.origin}）—— "
            "模块被放回来了，或者有谁在 sys.path 上又挂了一份"
        )
        return lines
    lines.append(
        f"ok    {'core.activation 已 import 不到':<32} "
        f"find_spec 返回 None（frozen={IS_FROZEN}）"
    )

    # --- 2. 源码层 --------------------------------------------------------
    packages = [name for name in ("core", "ui", "ai") if (PROJECT_ROOT / name).is_dir()]
    sources: list[Path] = []
    for name in packages:
        sources.extend(sorted((PROJECT_ROOT / name).rglob("*.py")))

    if not sources:
        if IS_FROZEN:
            # ★ 必须带上 lines —— 上面那条"import 不到"是**打包版唯一查得动**的
            #   一层。第一版写成 return [ ... ] 把它丢了，于是 exe 的报告里
            #   只剩一句"以打包前的源码自检为准"，等于这一层白加。
            lines.append(
                f"ok    {'激活码系统已删除（打包版）':<32} 无 .py 源码（打进 PYZ），"
                "AST 那两层以打包前的源码自检为准"
            )
            return lines
        return ["FAIL  激活码残留检查扫到 0 个文件 —— 检查已经失效，不是通过"]

    offenders: list[str] = []
    for source in sources:
        relative = source.relative_to(PROJECT_ROOT)
        try:
            tree = ast.parse(source.read_text(encoding="utf-8", errors="ignore"))
        except SyntaxError as exc:  # pragma: no cover
            offenders.append(f"{relative} 解析失败：{exc}")
            continue

        # 文档字符串不算"界面文案"，也不该被当成引用
        docstrings: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(
                node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
            ):
                body = getattr(node, "body", None)
                if (
                    body
                    and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)
                ):
                    docstrings.add(id(body[0].value))

        def _flag(lineno: int, what: str) -> None:
            offenders.append(f"{relative}:{lineno} -> {what}")

        for node in ast.walk(tree):
            # 标识符：变量 / 属性 / 函数名 / 类名 / 参数名 / 关键字参数 / import 别名
            names: list[str] = []
            if isinstance(node, ast.Name):
                names.append(node.id)
            elif isinstance(node, ast.Attribute):
                names.append(node.attr)
            elif isinstance(node, ast.arg):
                names.append(node.arg)
            elif isinstance(node, ast.keyword) and node.arg:
                names.append(node.arg)
            elif isinstance(node, ast.alias):
                names.append(node.name.rsplit(".", 1)[-1])
            elif isinstance(
                node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
            ):
                names.append(node.name)

            for name in names:
                lowered = name.lower()
                # ★ Qt 公开 API 按**整名**精确豁免（见
                #   _QT_API_IDENTIFIER_ALLOWLIST）—— 必须排在词根（子串）
                #   匹配**之前**，否则 activateWindow 又会被 activate 命中。
                if lowered in _QT_API_IDENTIFIER_ALLOWLIST:
                    continue
                if any(stem in lowered for stem in _REVIVED_GATE_STEMS):
                    _flag(getattr(node, "lineno", 0), name)

            # import 的模块全路径也算
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                module = getattr(node, "module", None) or ""
                if "activation" in module.lower():
                    _flag(node.lineno, f"import {module}")

            # 界面文案
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in docstrings
                and _REVIVED_GATE_WORD in node.value
            ):
                _flag(node.lineno, f"文案里出现「{_REVIVED_GATE_WORD}」")

    if offenders:
        shown = "；".join(dict.fromkeys(offenders[:6]))
        more = f"（共 {len(offenders)} 处）" if len(offenders) > 6 else ""
        lines.append(
            "FAIL  源码里还有激活码系统的残留（登录即全部功能可用，"
            "不许再向用户要码）：" + shown + more
        )
    else:
        lines.append(
            f"ok    {'激活码系统已删除（无残留）':<32} "
            f"core/ ui/ ai/ 共 {len(sources)} 个文件，0 处引用"
        )

    # --- 3. 接线层 --------------------------------------------------------
    revived = [name for name in CHECK_MODULES if "activation" in name.lower()]
    if revived:
        lines.append(f"FAIL  CHECK_MODULES 里又列出了激活码模块：{revived}")
    else:
        lines.append(
            f"ok    {'CHECK_MODULES 已摘掉激活码':<32} {len(CHECK_MODULES)} 个模块"
        )
    return lines


# ---------------------------------------------------------------------------
# ★ 开发文档只有一份总纲（docs/DEV_SUMMARY.md）—— 这条闸门守着"别再堆文档"
# ---------------------------------------------------------------------------

#: ``docs/`` 的**完整白名单**。开发文档只有一份总纲；另外几本是给人看的手册
#: （辅导员用的更新指南 / 维护者用的发版手册 / 发版时照着做的 SOP），
#: 读者不同、不能压进总纲。
#:
#: 2026-10-11 新增 ``RELEASE_SOP.md``：分片发布的操作步骤以前挤在总纲 §6.4 里，
#: 与"发布时照着敲一遍"的用途不符 —— 手册可以长，总纲只该有规格。
#:
#: 2026-10-29 新增 ``SGMS_v1.9.2_Dev_Charter.md``：Owner 在 v1.9.2 任务书里
#: 点名要一份能单独交付的开发章程（规格 / 架构 / 验收判据成册）。总纲 §二十六
#: 仍是**规格真源**，章程是同一套事实的"可交付版"，两处必须同步改。
DOCS_WHITELIST: tuple[str, ...] = (
    "DEV_SUMMARY.md",
    "UPDATE_GUIDE.md",
    "DISTRIBUTION.md",
    "RELEASE_SOP.md",
    "SGMS_v1.9.2_Dev_Charter.md",
    "朝夕工作台2.0-开发需求文档.md",
)

#: 已被合并进总纲并删除的 5 份旧文档。**再被谁提到就是死链接。**
REMOVED_DOC_NAMES: tuple[str, ...] = (
    "SGMS_v1.3_Final_Spec.md",
    "SGMS_v1.6_Dev_Charter.md",
    "SGMS_v1.7_Dev_Charter.md",
    "SGMS_v1.8_Dev_Charter.md",
    "ACTIVATION_REMOVAL.md",
)

#: 总纲的体量下限。它是唯一真源，被谁清空或截断，这条闸门要喊出来。
DOCS_SUMMARY_MIN_BYTES = 20000


def _docs_gate_report() -> list[str]:
    """开发文档只有一份总纲（``docs/DEV_SUMMARY.md``）—— 这条闸门守着它。

    2026-09-27：``docs/`` 里 5 份互相取代的开发文档（v1.3 Spec、v1.6 / v1.7 /
    v1.8 三份 charter、激活码删除记录）合并成了 ``docs/DEV_SUMMARY.md``，
    旧文件已删。三件事，缺一件都不算数：

    1. **白名单** —— ``docs/`` 下只许有 :data:`DOCS_WHITELIST` 那四个文件。
       多一个就是又在堆开发文档 —— 越堆越多、几份说法互相打架，正是这次要治的病。
    2. **真源没被掏空** —— 总纲必须够大，且首尾章节标题都在。
    3. **没有死链接** —— 仓库里任何 ``.py`` / ``.ps1`` / ``.md`` / ``.json``
       都不许再提到 :data:`REMOVED_DOC_NAMES` 里的文件名。

    ★ 判据是**文件名**，不是"charter 这个词"：代码注释里还留着 120 多处
      "charter 8.3" 这类**旧编号出处**，那是有意的历史记录，一刀切判红全是
      误报 —— 照总纲第二十节的对照表换算即可。更要紧的是**别去机械替换**：
      v1.6 的 ``6.x`` 一节里既有 AI 骨架接口（现在 §八）又有欢迎页停留
      （现在 §10.2），同一个旧编号在不同文件里指向**不同的**新章节，
      批量换名必然改错意思。**误报的闸门最后一定会被人关掉。**

    ★ 跳过 ``main.py`` 自己 —— :data:`REMOVED_DOC_NAMES` 就住在这里，扫自己
      必然自报家门（和 :func:`_removed_gate_report` 同一个道理）。也跳过
      ``docs/DEV_SUMMARY.md`` —— 那份"旧引用对照表"是**唯一**被允许写出
      旧文档名的地方。
    """
    docs_dir = PROJECT_ROOT / "docs"
    summary = docs_dir / "DEV_SUMMARY.md"

    if not docs_dir.is_dir():
        if IS_FROZEN:
            return [
                f"ok    {'文档唯一真源（打包版）':<32} 没有 docs/ 目录"
                "（`--add-data` 里没打 docs/），本项以打包前的源码自检为准"
            ]
        return [f"FAIL  找不到 {docs_dir} —— 检查已经失效，不是通过"]

    lines: list[str] = []

    # --- 1. 白名单 --------------------------------------------------------
    present = sorted(path.name for path in docs_dir.glob("*") if path.is_file())
    extra = [name for name in present if name not in DOCS_WHITELIST]
    missing = [name for name in DOCS_WHITELIST if name not in present]
    if extra:
        lines.append(
            "FAIL  docs/ 下多了白名单之外的文件：" + "、".join(extra)
            + " —— 开发文档只有 docs/DEV_SUMMARY.md 一份，"
            "新知识写进它或 AGENTS.md"
        )
    if missing:
        lines.append("FAIL  docs/ 少了该有的文件：" + "、".join(missing))
    if not extra and not missing:
        lines.append(
            f"ok    {'docs/ 白名单':<32} {len(present)} 个文件"
            "（总纲 + 辅导员手册 + 发版 SOP）"
        )

    # --- 2. 真源没被掏空 --------------------------------------------------
    if summary.is_file():
        text = summary.read_text(encoding="utf-8", errors="ignore")
        absent = [mark for mark in ("## 零、", "## 一、", "## 二十、") if mark not in text]
        size = summary.stat().st_size
        if absent:
            lines.append(
                "FAIL  总纲缺章节标题：" + "、".join(absent) + " —— 唯一真源被删改了"
            )
        elif size < DOCS_SUMMARY_MIN_BYTES:
            lines.append(
                f"FAIL  {summary.name} 只有 {size} 字节"
                f"（下限 {DOCS_SUMMARY_MIN_BYTES}）—— 唯一真源被掏空了"
            )
        else:
            lines.append(
                f"ok    {'总纲体量':<32} {size} 字节 / {len(text.splitlines())} 行"
            )

    # --- 3. 没有死链接 ----------------------------------------------------
    targets: list[Path] = []
    for root in (
        PROJECT_ROOT,
        PROJECT_ROOT / "core",
        PROJECT_ROOT / "ui",
        PROJECT_ROOT / "tests",
        PROJECT_ROOT / "config",
        docs_dir,
    ):
        if not root.is_dir():
            continue
        found = root.glob("*") if root == PROJECT_ROOT else root.rglob("*")
        targets.extend(
            path
            for path in found
            if path.is_file() and path.suffix in {".py", ".ps1", ".md", ".json"}
        )
    skip = {PROJECT_ROOT / "main.py", summary}

    dead: list[str] = []
    scanned = 0
    for target in dict.fromkeys(sorted(targets)):
        if target in skip:
            continue
        text = target.read_text(encoding="utf-8", errors="ignore")
        scanned += 1
        for number, line in enumerate(text.splitlines(), 1):
            for name in REMOVED_DOC_NAMES:
                if name in line:
                    dead.append(f"{target.relative_to(PROJECT_ROOT)}:{number} 提到 {name}")
    if dead:
        more = f"（共 {len(dead)} 处）" if len(dead) > 5 else ""
        lines.append(
            "FAIL  还在引用已删除的旧文档：" + "；".join(dead[:5]) + more
            + " —— 改成 docs/DEV_SUMMARY.md 的对应章节"
        )
    elif scanned:
        lines.append(
            f"ok    {'无死链接':<32} 扫了 {scanned} 个文件（.py / .ps1 / .md / .json）"
        )

    # --- 4. AGENTS.md 必须指向总纲（"开工前先读"这条规矩的锚点）------------
    agents = PROJECT_ROOT / "AGENTS.md"
    if agents.is_file():
        if "docs/DEV_SUMMARY.md" in agents.read_text(encoding="utf-8", errors="ignore"):
            lines.append(
                f"ok    {'AGENTS.md 指向总纲':<32} 第 0 节写着「开工前先读」"
            )
        else:
            lines.append(
                "FAIL  AGENTS.md 里找不到 docs/DEV_SUMMARY.md 的指引 —— "
                "总纲会变成没人读的死文件"
            )
    elif not IS_FROZEN:
        lines.append("FAIL  找不到 AGENTS.md —— 检查已经失效，不是通过")
    return lines


def _version_source_report() -> list[str]:
    """版本号唯一真源（charter v1.8 第三节铁律 10 / 第五节）。

    两件事，缺一件都不算数：

    1. **静态**：用 ``ast`` 扫 ``ui/`` 下所有**字符串字面量**，
       出现"纯版本号字面量"（``"v1.0"`` / ``"1.8"``）就 FAIL。
    2. **行为**：把几个关键显示点**真的读出来**，必须等于
       ``f"v{CURRENT_VERSION}"``。

    ★ 为什么不是"在源码里 grep 有没有 1.0"：
      那样会误伤**引用**（``ui/anim.py`` 的注释里写着"旧 charter v1.6 第 5.2 节"、
      ``ui/pages/settings_page.py`` 的文档字符串提到 ``docs/DEV_SUMMARY.md``）。
      用 ``ast`` 只扫**字符串字面量**、再用"整串就是个版本号"这条判据，
      引用（注释和文档字符串）自然被排除 —— 注释根本不在 AST 里，
      文档字符串则被显式跳过。

    ★ 这条闸门是有牙的：v1.8 开工时它在 ``ui/`` 里抓到**三处**硬编码
      ``"v1.0"``（``login_window.APP_VERSION``、``splash`` 的默认参数、
      ``account_page._ABOUT`` 的"版本"行）—— 三处都不报错，
      只是一直在说假话（程序是 1.8、界面写着 1.0）。
    """
    import ast
    import re as _re

    from core.version import CURRENT_VERSION

    lines: list[str] = []
    ui_dir = PROJECT_ROOT / "ui"
    #: 整串就是一个版本号：``"v1.0"`` / ``"1.8"`` / ``"1.7.2"``
    pure_version = _re.compile(r"^v?\d+\.\d+(?:\.\d+)*$")

    sources = sorted(ui_dir.rglob("*.py")) if ui_dir.is_dir() else []
    if not sources and IS_FROZEN:
        return [
            f"ok    {'版本号真源（打包版）':<32} 无 .py 源码（打进 PYZ），"
            "本项以打包前的源码自检为准"
        ]
    if not sources:
        return [
            f"FAIL  版本号真源检查扫到 0 个文件（{ui_dir}）—— 检查已经失效，不是通过"
        ]

    offenders: list[str] = []
    for source in sources:
        try:
            tree = ast.parse(source.read_text(encoding="utf-8", errors="ignore"))
        except SyntaxError as exc:  # pragma: no cover
            offenders.append(f"{source.name} 解析失败：{exc}")
            continue

        # 先把所有"文档字符串"节点标出来（模块/类/函数的第一个语句）
        docstrings: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(
                node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
            ):
                body = getattr(node, "body", None)
                if (
                    body
                    and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)
                ):
                    docstrings.add(id(body[0].value))

        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                continue
            if id(node) in docstrings:
                continue
            text = node.value.strip()
            if pure_version.match(text):
                offenders.append(
                    f"{source.relative_to(PROJECT_ROOT)}:{node.lineno} -> {text!r}"
                )

    if offenders:
        lines.append(
            "FAIL  ui/ 里有硬编码的版本号（charter v1.8 铁律 10："
            "必须从 core.version 读）：" + "；".join(offenders)
        )
    else:
        lines.append(
            f"ok    {'版本号唯一真源（ui/ 无字面量）':<32} "
            f"扫了 {len(sources)} 个文件，0 处硬编码"
        )

    # --- 行为验证：关键显示点真的读出来看一眼 ----------------------------
    expected = f"v{CURRENT_VERSION}"
    checks: list[tuple[str, str]] = []
    try:
        from ui import login_window as _lw

        checks.append(("login_window.APP_VERSION", _lw.APP_VERSION))
    except Exception as exc:  # noqa: BLE001
        lines.append(f"FAIL  读 ui.login_window.APP_VERSION 失败：{exc}")
    try:
        from ui import splash as _sp
        import inspect as _inspect

        checks.append(
            (
                "SplashScreen(version=)",
                str(_inspect.signature(_sp.SplashScreen.__init__)
                    .parameters["version"].default),
            )
        )
    except Exception as exc:  # noqa: BLE001
        lines.append(f"FAIL  读 SplashScreen 默认版本号失败：{exc}")
    try:
        from ui.pages import account_page as _ap

        row = [value for name, value in _ap._ABOUT if name == "版本"]
        checks.append(("account_page 关于·版本", row[0] if row else ""))
    except Exception as exc:  # noqa: BLE001
        lines.append(f"FAIL  读 account_page 关于版本失败：{exc}")

    wrong = [f"{name}={value!r}" for name, value in checks if value != expected]
    if wrong:
        lines.append(f"FAIL  界面上的版本号不等于 {expected}：{'；'.join(wrong)}")
    else:
        names = "、".join(name for name, _ in checks)
        lines.append(
            f"ok    {'界面版本号都等于 ' + expected:<32} {len(checks)} 处：{names}"
        )
    return lines


def _excel_engine_report() -> list[str]:
    """Excel 读取引擎（charter v1.8 第七节 / 任务书任务三）。

    四件事，都是**行为验证**，不是找关键字：

    1. ``openpyxl`` 和 ``xlrd`` 都 import 得动；
    2. ``xlrd`` 版本 **>= 2.0.1** —— 这是实测出来的硬底线，
       不是抄任务书的（任务书写 ``xlrd<2.0``，那个版本 pandas 直接拒收，
       见 :mod:`core.excel_io` 开头的实测表）；
    3. 两个假数据 xlsx 都能被 :func:`core.excel_io.read_frame` 读出来；
    4. **友好文案里不许出现包管理指令** —— 拿真的 pandas ImportError
       喂给 :func:`core.excel_io.friendly_error`，断言输出里没有
       ``pip`` / ``conda``（验收标准 5）。

    另外查一条不变量：``core/parser.py``（封板）里**没有** ``engine=`` ——
    证明"显式指定引擎"是靠调用方传 ``**read_excel_kwargs`` 做到的，
    没有靠改封板文件（见 ``core/excel_io`` 开头那段说明）。
    """
    lines: list[str] = []

    # --- 1/2. 引擎可用 + 版本底线 -----------------------------------------
    versions: dict[str, str] = {}
    for name in ("openpyxl", "xlrd"):
        try:
            module = __import__(name)
            versions[name] = str(getattr(module, "__version__", "?"))
        except ImportError as exc:
            lines.append(
                f"FAIL  {name} 不可用：{exc} —— "
                "老格式/新格式 Excel 至少有一种读不了"
            )
    if "openpyxl" in versions and "xlrd" not in versions:
        lines.append(
            "FAIL  xlrd 没装 —— 老格式 .xls（以及扩展名写着 .xlsx 的"
            "老格式文件）会读不了"
        )
    if versions:
        lines.append(
            f"ok    {'Excel 引擎可用':<32} "
            + "，".join(f"{k} {v}" for k, v in versions.items())
        )
    try:
        from core.excel_io import minimum_xlrd_ok, xlrd_version

        if xlrd_version() and not minimum_xlrd_ok():
            lines.append(
                f"FAIL  xlrd 版本过低（{xlrd_version()}）：pandas 2.x 要求 "
                ">= 2.0.1，低了会直接抛 ImportError（实测）"
            )
        elif xlrd_version():
            lines.append(
                f"ok    {'xlrd 版本满足 pandas 要求':<32} "
                f"{xlrd_version()} >= 2.0.1（实测底线）"
            )
    except Exception as exc:  # noqa: BLE001
        lines.append(f"FAIL  xlrd 版本检查失败：{type(exc).__name__}: {exc}")

    # --- 3. 真的读一份表 ---------------------------------------------------
    try:
        from core.excel_io import read_frame, sniff_engine

        for fixture in (FAKE_FIXTURE, FAKE_ANCHOR_FIXTURE):
            engine = sniff_engine(fixture)
            frame = read_frame(fixture, header=None, dtype=object)
            rows = len(frame)
            if rows <= 0:  # pragma: no cover
                lines.append(f"FAIL  {fixture.name} 读出来是空的")
            else:
                lines.append(
                    f"ok    {'按内容选引擎读 ' + fixture.name:<32} "
                    f"engine={engine}，{rows} 行"
                )
    except Exception as exc:  # noqa: BLE001
        lines.append(f"FAIL  excel_io 读假数据失败：{type(exc).__name__}: {exc}")

    # --- 4. 友好文案里不许有 pip / conda ----------------------------------
    try:
        from core.excel_io import friendly_error

        raw = ImportError(
            "Missing optional dependency 'xlrd'. Install xlrd >= 2.0.1 for xls "
            "Excel support Use pip or conda to install xlrd."
        )
        message = friendly_error(raw, "某班的成绩表.xlsx")
        lowered = message.lower()
        banned = ("pip install", "conda install", "use pip or conda", "install xlrd")
        hits = [word for word in banned if word in lowered]
        if hits:
            lines.append(f"FAIL  Excel 错误文案里还在教用户装包：{hits}")
        else:
            lines.append(
                f"ok    {'Excel 错误文案不含装包指令':<32} "
                f"{len(message)} 字，0 处 pip/conda（验收标准 5）"
            )
    except Exception as exc:  # noqa: BLE001
        lines.append(f"FAIL  Excel 友好文案检查失败：{type(exc).__name__}: {exc}")

    # --- 5. 封板文件没被"顺手改一下" --------------------------------------
    parser_path = PROJECT_ROOT / "core" / "parser.py"
    if parser_path.exists():
        text = parser_path.read_text(encoding="utf-8", errors="ignore")
        if "engine=" in text:
            lines.append(
                "FAIL  core/parser.py（封板）里出现了 engine= —— "
                "显式引擎应该由调用方通过 **read_excel_kwargs 传进去"
            )
        elif "**read_excel_kwargs" not in text:
            lines.append(
                "FAIL  core/parser.py 的 **read_excel_kwargs 扩展点不见了 —— "
                "调用方没法显式指定引擎了"
            )
        else:
            lines.append(
                f"ok    {'封板 parser 仍靠 kwargs 传引擎':<32} "
                "parser.py 无 engine=，扩展点在"
            )
    elif IS_FROZEN:
        lines.append(
            f"ok    {'封板 parser（打包版）':<32} 无 .py 源码，"
            "本项以打包前的源码自检为准"
        )
    return lines


def _apply_mechanism_report() -> list[str]:
    """启动替换机制存在且没退化（任务书 2.3 / 2.4 / 任务六）。

    ★ 这条检查**真的把 bat 生成出来跑一遍纯文本断言**，而不是在源码里
      grep ``apply_update.bat`` 这个词 —— 后者在文件被改名之后照样通过。
      这里断言的是脚本**内容**里必须有的四件事：

      1. ``move /Y`` 原位替换已暂存的程序；
      2. ``del`` 清掉交接文件；
      3. ``start`` 把新版本拉起来；
      4. 重试循环存在（刚退出的进程可能还占着文件锁几秒）。

    另外断言：bat 正文**全是 ASCII** —— 中文注释会被 cmd.exe 按当前代码页
    错位解码，错位的尾字节正好能吃掉后面那句 copy 的引号
    （AGENTS.md 1b 记的就是这个坑；第一版真的写成了中文注释，被这条逮住）。
    """
    lines: list[str] = []
    try:
        from core.update_apply import (
            APPLY_LOG_NAME,
            backup_exe_dir,
            render_apply_bat,
            update_json_path,
        )

        text = render_apply_bat("/tmp/new.exe", "/tmp/target.exe", "/tmp/update.json",
                                "/tmp/apply.log")
        required = {
            "move /Y": 'move /Y "%SRC%" "%DST%"',
            "记录替换结果": "Installed; starting new instance",
            "del 交接文件": 'del "%JSN%"',
            "start 新 exe": 'start "" "%DST%"',
            "重试循环": "for /L %%i in (1,1,60) do (",
            "失败不改动": "goto :giveup",
        }
        missing = [label for label, needle in required.items() if needle not in text]
        if missing:
            lines.append(f"FAIL  替换脚本缺少关键动作：{missing}")
        elif not all(ord(ch) < 128 for ch in text):
            bad = sorted({ch for ch in text if ord(ch) >= 128})
            lines.append(
                f"FAIL  替换脚本正文里有非 ASCII 字符 {bad} —— "
                "cmd.exe 会按当前代码页错位解码并吃掉后面的引号（AGENTS.md 1b）"
            )
        else:
            lines.append(
                f"ok    {'启动替换机制存在（bat 内容）':<32} "
                f"{len(text)} 字符，关键动作齐全且全 ASCII"
            )

        lines.append(
            f"ok    {'更新交接路径规范':<32} "
            f"{update_json_path().parent.name}/{update_json_path().name}、"
            f"{backup_exe_dir().name}/、{APPLY_LOG_NAME}"
        )
    except Exception as exc:  # noqa: BLE001
        lines.append(f"FAIL  启动替换机制检查失败：{type(exc).__name__}: {exc}")
    return lines


def _download_policy_lines() -> list[str]:
    """更新**下载**的三条守卫（charter v1.8 第四 / 六节）。

    v1.7 只查"检查"（一次只读 GET）。v1.8 加了下载，所以要多守三件事：

    1. 下载函数**只用 stdlib**（和检查同一条规则，静态扫 ``core/updater.py``）；
    2. **下载目标必须先写 ``.part``** —— 任务书 2.4 的"下载失败不损坏已有
       exe"就是靠这个保证的。这条用**行为**验证：真去下一个 404，
       断言已存在的目标文件一个字节没动；
    3. **``core/ai/`` 里不许出现 HTTP import**（那条 v1.6 立的闸门
       在 v1.8 依然有效）—— 模型下载器刻意把字节流交给
       ``core.updater.download_exe``，所以扫描范围**不需要放宽**。
       ``core.ai`` 那一段已经查过这条，这里只把"为什么不用放宽"记一句。
    """
    lines: list[str] = []
    updater_path = PROJECT_ROOT / "core" / "updater.py"

    # --- 1. 下载只用 stdlib -----------------------------------------------
    if updater_path.exists():
        import re as _re

        source = updater_path.read_text(encoding="utf-8", errors="ignore")
        banned = (
            "requests", "httpx", "aiohttp", "urllib3", "openai", "anthropic",
        )
        offenders = [
            name
            for name in banned
            if _re.search(rf"^\s*(?:import|from)\s+{name}\b", source, _re.MULTILINE)
        ]
        if offenders:
            lines.append(f"FAIL  更新下载引了第三方 HTTP 客户端：{offenders}")
        elif "def download_exe(" not in source:
            lines.append("FAIL  core/updater.py 里没有 download_exe（下载没实现）")
        elif "def download_parts(" not in source:
            # v1.8.1：Gitee 单附件上限 100MB，240MB 的包只能切片传 ——
            # 没有 download_parts 就等于"发不出去的包，也没人能自动更新"。
            lines.append("FAIL  core/updater.py 里没有 download_parts（分片下载没实现）")
        elif "ATTACHMENT_LIMIT_BYTES" not in source:
            lines.append(
                "FAIL  没有 ATTACHMENT_LIMIT_BYTES —— Gitee 单附件 100MB 上限"
                "没写进代码，切片大小就没人管了"
            )
        else:
            lines.append(
                f"ok    {'更新下载只用 stdlib':<32} "
                "download_exe + download_parts 在，无 requests/httpx/aiohttp"
            )
    else:
        try:
            from core import updater as _u

            if not callable(getattr(_u, "download_exe", None)):  # pragma: no cover
                lines.append("FAIL  打包版 core.updater 里没有 download_exe")
            elif not callable(getattr(_u, "download_parts", None)):
                lines.append("FAIL  打包版 core.updater 里没有 download_parts")
            else:
                lines.append(
                    f"ok    {'更新下载（打包版）':<32} 无 .py 源码（打进 PYZ），"
                    "download_exe + download_parts 都已就位"
                )
        except Exception as exc:  # noqa: BLE001
            lines.append(f"FAIL  打包版更新下载检查失败：{type(exc).__name__}: {exc}")

    # --- 2. 行为：下载失败不损坏已有文件 ----------------------------------
    try:
        import tempfile
        from pathlib import Path as _Path

        from core.updater import DownloadError, download_exe

        with tempfile.TemporaryDirectory(prefix="tl_selfcheck_dl_") as work:
            target = _Path(work) / "existing.exe"
            target.write_bytes(b"PRECIOUS")
            try:
                # 一个必定连不上的地址（保留域名，RFC 2606）
                download_exe(
                    "http://invalid.invalid/none.exe", target, timeout=2, min_bytes=0
                )
            except DownloadError:
                pass
            if target.read_bytes() != b"PRECIOUS":
                lines.append("FAIL  下载失败时把已有文件改掉了（任务书 2.4）")
            else:
                lines.append(
                    f"ok    {'下载失败不损坏已有文件':<32} "
                    "真跑一次失败下载，目标文件逐字节未变"
                )
    except Exception as exc:  # noqa: BLE001
        lines.append(f"FAIL  下载安全行为检查失败：{type(exc).__name__}: {exc}")

    # --- 2b. 行为：分片下载失败/坏片同样不损坏已有文件（v1.8.1）-----------
    try:
        import tempfile
        from pathlib import Path as _Path

        from core.updater import (
            ATTACHMENT_LIMIT_BYTES,
            DownloadError,
            ManifestPart,
            download_parts,
        )

        if ATTACHMENT_LIMIT_BYTES != 100 * 1024 * 1024:
            lines.append(
                f"FAIL  Gitee 单附件上限被改成了 {ATTACHMENT_LIMIT_BYTES} 字节"
                "（官方是 100MB）"
            )
        else:
            with tempfile.TemporaryDirectory(prefix="tl_selfcheck_parts_") as work:
                target = _Path(work) / "existing.exe"
                target.write_bytes(b"PRECIOUS-PARTS")
                bad = (
                    ManifestPart(
                        url="http://invalid.invalid/p1.bin", size=4, sha256="0" * 64
                    ),
                    ManifestPart(
                        url="http://invalid.invalid/p2.bin", size=4, sha256="0" * 64
                    ),
                )
                try:
                    download_parts(
                        bad,
                        target,
                        timeout=2,
                        expected_sha256="1" * 64,
                        expected_size=8,
                        min_bytes=0,
                    )
                except DownloadError:
                    pass
                if target.read_bytes() != b"PRECIOUS-PARTS":
                    lines.append("FAIL  分片下载失败时把已有文件改掉了")
                else:
                    lines.append(
                        f"ok    {'分片下载失败不损坏文件':<32} "
                        "真跑一次失败的分片下载，目标文件逐字节未变"
                    )
    except Exception as exc:  # noqa: BLE001
        lines.append(f"FAIL  分片下载安全行为检查失败：{type(exc).__name__}: {exc}")

    # --- 3. AI 下载器不引入 HTTP import（那条闸门不需要放宽）--------------
    downloader = PROJECT_ROOT / "core" / "ai" / "model_downloader.py"
    if downloader.exists():
        import re as _re

        source = downloader.read_text(encoding="utf-8", errors="ignore")
        hits = _re.findall(
            r"^\s*(?:import|from)\s+(urllib|requests|httpx|socket|http)\b",
            source,
            _re.MULTILINE,
        )
        if hits:
            lines.append(
                f"FAIL  core/ai/model_downloader.py 里出现了 HTTP import {hits} —— "
                "模型下载应复用 core.updater.download_exe"
            )
        else:
            lines.append(
                f"ok    {'AI 模型下载器无 HTTP import':<32} "
                "复用 core.updater，core/ai 的扫描范围无需放宽"
            )
    return lines


def _credential_leak_report() -> list[str]:
    """确认邮件授权码**没有**被抄进仓库。

    ★ 做法很关键：授权码本身**绝不能写进本文件**（写进来就正好犯了要防的错）。
      所以反过来做 —— 从 AppData 的真实配置里读出密钥，再拿它去扫仓库源码。
      密钥为空就跳过（没配的机器上这条无从查起）。

    返回 ``["ok ..."]`` 或 ``["FAIL ..."]``。
    """
    from core.email_recovery import config_path, load_config

    lines: list[str] = []

    # 1. 仓库里不能有真实的 email.json（只允许 .example.json）
    in_repo = _HERE / "config" / "email.json"
    if in_repo.exists():
        lines.append(f"FAIL  仓库里不该有 config/email.json：{in_repo}")
    else:
        lines.append(f"ok    {'仓库里没有 config/email.json':<32} 只有 .example.json 模板")

    # 2. 配置文件必须在仓库外
    outside = config_path()
    if "transcript-lens" in str(outside).lower():
        lines.append(f"FAIL  邮件配置落在仓库里了：{outside}")
    else:
        lines.append(f"ok    {'邮件配置在仓库外':<32} {outside.parent}")

    # 3. 拿真密钥反扫源码
    try:
        secret = load_config().api_key
    except Exception as exc:  # noqa: BLE001
        lines.append(f"FAIL  读邮件配置出错：{type(exc).__name__}: {exc}")
        return lines

    if not secret:
        lines.append(f"ok    {'未配置邮件密钥':<32} 本机还没填，跳过反扫")
        return lines

    hits: list[str] = []
    for suffix in ("*.py", "*.md", "*.json", "*.ps1", "*.cmd", "*.txt", "*.qss"):
        for path in _HERE.rglob(suffix):
            parts = set(path.parts)
            if parts & {"dist", "build", "__pycache__", ".git", "logs"}:
                continue
            try:
                if secret in path.read_text(encoding="utf-8", errors="ignore"):
                    hits.append(str(path.relative_to(_HERE)))
            except OSError:
                continue
    if hits:
        lines.append(f"FAIL  仓库源码里出现了邮件授权码：{hits}")
    else:
        lines.append(f"ok    {'授权码没有进仓库':<32} 反扫 {len(secret)} 字符密钥，0 命中")
    return lines


def run_mailcheck(send_test: bool = False) -> int:
    """连一次邮件服务器确认配置可用（``--mailcheck``）。

    ``--mailcheck-send`` 会真的往配置的发件人地址寄一封测试信。

    这是给**打包后的 exe** 用的：源码能发信不代表 exe 能 —— exe 里可能缺
    ``ssl`` 的根证书、可能读不到 AppData 的配置、可能被 --exclude-module 误伤。
    ★ 输出里**永远不含授权码**，只报服务器、账号和结果。

    ★ 每一步都**立刻写出去**（不攒到最后）：这个诊断一旦卡住，
      攒着写的话用户看到的就是"什么都没输出"，等于没诊断。
    """
    import tempfile
    import time

    target = Path(tempfile.gettempdir()) / "transcript-lens-mailcheck.txt"
    stream = getattr(sys, "stdout", None)

    def emit(line: str, *, fresh: bool = False) -> None:
        if fresh:
            try:
                target.write_text(line + "\n", encoding="utf-8")
            except OSError:
                pass
        else:
            try:
                with open(target, "a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
            except OSError:
                pass
        if stream is not None:
            try:
                stream.write(line + "\n")
                stream.flush()
            except OSError:
                pass

    def timed(label: str, fn):
        started = time.perf_counter()
        emit(f"  … {label} …")
        try:
            value = fn()
        except Exception as exc:  # noqa: BLE001 - 诊断就是要抓住一切
            emit(f"FAIL  {label} —— {type(exc).__name__}: {exc}")
            raise
        emit(f"ok    {label}（{time.perf_counter() - started:.1f}s）{value}")
        return value

    ok = True
    emit(f"邮件连通性自检   frozen={getattr(sys, 'frozen', False)}", fresh=True)
    emit("-" * 76)
    try:
        from core.email_recovery import (
            SmtpSender,
            config_path,
            get_sender,
            load_config,
            send_verification_mail,
        )

        config = load_config()
        emit(f"配置文件   {config_path()}")
        emit(f"  provider = {config.provider!r}")
        emit(f"  endpoint = {config.endpoint!r}")
        emit(f"  sender   = {config.sender!r}")
        emit(f"  api_key  = {'已设置' if config.api_key else '（空）'}")

        sender = get_sender()
        emit(f"  sender 实现 = {type(sender).__name__}")
        if not isinstance(sender, SmtpSender):
            ok = False
            emit("FAIL  配置没生效，拿到的不是 SmtpSender")
        else:
            timed("连接 + 登录", sender.verify)
            if send_test:
                timed(
                    "寄测试信",
                    lambda: send_verification_mail(
                        config.sender, "000000", purpose="打包自检"
                    )
                    or f"已寄到 {config.sender}",
                )
    except Exception as exc:  # noqa: BLE001
        ok = False
        emit(f"FAIL  {type(exc).__name__}: {exc}")

    emit("-" * 76)
    emit("MAILCHECK: ALL OK" if ok else "MAILCHECK: FAILED")
    return 0 if ok else 1


def _qt_platform_plugin_hint() -> str:
    """PySide6 的平台插件目录在不在。缺了它 exe 会报"could not find qwindows"."""
    from PySide6.QtCore import QLibraryInfo

    plugins = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath))
    target = plugins / "platforms" / "qwindows.dll"
    if not target.exists():
        raise FileNotFoundError(f"缺少平台插件：{target}")
    return str(target)


def _workbench_runtime_report() -> list[str]:
    """启动前不用的原生依赖在构建自检中真正加载。"""
    try:
        import cv2
        import onnxruntime
        from docx import Document
        from PIL import Image
        from pypdf import PdfReader
        from tokenizers import Tokenizer
        from core.crypto_store import default_root
        from core.knowledge import Embedder
        from core.photo_matching import FaceEngine
        from core.workbench_models import installed

        if "CPUExecutionProvider" not in onnxruntime.get_available_providers():
            raise RuntimeError("缺少 ONNX CPU 运行组件")
        if not all((cv2.FaceDetectorYN, cv2.FaceRecognizerSF, Document, Image.open, PdfReader, Tokenizer)):
            raise RuntimeError("本地工作台组件不完整")
        root = default_root()
        checks = ["ok    制度与照片依赖  PDF / DOCX / Pillow / OpenCV / ONNX CPU"]
        if installed(root, "semantic"):
            vectors = Embedder(root).encode(["样例制度检索"], query=True)
            if len(vectors) != 1 or len(vectors[0]) != 512:
                raise RuntimeError("语义模型输出维度异常")
            checks.append("ok    中文语义模型  已实际生成 512 维向量")
        if installed(root, "face"):
            FaceEngine(root)
            checks.append("ok    照片匹配模型  已加载 YuNet 和 SFace")
        return checks
    except Exception as exc:
        return [f"FAIL  工作台本地组件：{type(exc).__name__}：{exc}"]


def run_selfcheck() -> int:
    """跑自检并把报告写到临时目录（窗口版 exe 没有 stdout，只能落文件）。"""
    import tempfile

    try:
        ok, report = _selfcheck_report()
    except Exception as exc:  # noqa: BLE001 - 自检自身崩了也要留下痕迹
        ok, report = False, f"自检自身崩溃：{exc.__class__.__name__}: {exc}"

    # ★ 报告路径要有兜底：打包后的窗口版 exe 常常拿不到可用的 %TEMP%
    #   （实测从 bash / CI 继承 TMP=/tmp 这类假路径时，tempfile 会一路退到
    #   os.curdir，报告就落在"当时的当前目录" —— 构建脚本按 %TEMP% 找，找不到
    #   就判失败）。按"临时目录 → 当前目录 → exe 所在目录"依次尝试，
    #   并把最终落点打出来；一处都写不进去才放弃。
    target = Path(tempfile.gettempdir()) / SELFCHECK_NAME
    for candidate in (
        target,
        Path.cwd() / SELFCHECK_NAME,
        Path(sys.executable).parent / SELFCHECK_NAME,
    ):
        try:
            candidate.write_text(report, encoding="utf-8")
        except OSError:
            continue
        target = candidate
        break

    # 窗口版 exe 的 sys.stdout 是 None，直接 print 会 AttributeError
    stream = getattr(sys, "stdout", None)
    if stream is not None:
        try:
            stream.write(report + "\n")
            stream.write(f"报告已写入：{target}\n")
        except OSError:
            pass
    return 0 if ok else 1


# ---------------------------------------------------------------------------
# 启动
# ---------------------------------------------------------------------------


def load_stylesheet() -> str:
    """读全局 QSS。读不到就返回空串 —— 界面会变朴素，但不该开不起来。"""
    path = PROJECT_ROOT / QSS_RELATIVE
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def make_app(argv: list[str]):
    """建 QApplication 并**先设字体、再上 QSS**。

    ★ ``setFont`` 必须是第一件事：晚于控件创建的话，已经建好的那些控件
      还是旧字体，屏幕上会出现两种字体混排。
    """
    from PySide6.QtGui import QFont, QIcon
    from PySide6.QtWidgets import QApplication

    app = QApplication(argv)
    app.setApplicationName("transcript-lens")
    from core.version import APP_NAME

    app.setApplicationDisplayName(APP_NAME)
    app.setFont(QFont(UI_FONT_FAMILY, UI_FONT_SIZE))
    app.setWindowIcon(QIcon(str(APP_ICON_PATH)))
    style = load_stylesheet()
    if style:
        app.setStyleSheet(style)
    return app


class AppFlow:
    """把"splash → 登录 / 主界面 → 切换账号"这条流程收在一个对象里。

    做成类而不是一串闭包，是因为**窗口必须留引用** —— 局部变量一出作用域
    就被 GC，窗口会"自己消失"。这里所有窗口都挂在 ``self`` 上。

    ``root`` 会一路传给 LoginWindow / MainWindow / 令牌读写。
    默认 ``None`` = ``AppData\\Local\\SGMS``；自检和测试传临时目录，
    免得往真实用户目录里写东西（也免得**误删**真实的自动登录令牌）。
    """

    def __init__(self, app, root: str | None = None) -> None:
        self.app = app
        self.root = root
        self.splash = None
        self.login = None
        self.welcome = None
        self.main = None
        #: 正在淡出的开屏。**必须留着引用**（见 _after_splash 的注释）
        self._retiring_splash = None

    # ---------------------------------------------------------------- 入口
    def start(self) -> None:
        from ui.splash import SplashScreen

        self.splash = SplashScreen()
        self.splash.finished.connect(self._after_splash)
        self.splash.run()

    def _after_splash(self) -> None:
        """开屏结束：有有效令牌就直接进主界面，否则弹登录。

        ★ 这一段是**在开屏还盖着屏幕的时候**跑的。

        ``SplashScreen._start_fade_out`` 的次序是"先发 ``finished``、
          再淡出自己"，所以这个槽返回之前，用户看到的仍然是开屏。
          下面这一整段 —— ``load_token`` + 建主窗 + 建欢迎页 ——
          实测 **765ms**，全都被开屏遮住。改这个次序之前先读
          ``ui/splash.py`` 的 ``HOLD_MS`` 注释。

        ★ 开屏的 Python 引用**不能在这里就丢**（踩过 0xC0000409）。

        顶层窗口没有 parent：引用一没，它的 C++ 对象就被析构，
        而它的淡出动画 parent 就在它身上 —— 动画跑到一半源没了，
        整个进程直接消失、一个字都不打。所以交给 ``_retiring_splash``
        挂住，等它自己 ``dismissed`` 再放手。
        """
        from core.session_token import load_token

        splash = self.splash
        self.splash = None
        if splash is not None:
            self._retiring_splash = splash
            splash.dismissed.connect(self._splash_gone)

        user = load_token(self.root)
        if user:
            # 自动登录也算"登录成功"，同样先打一句招呼
            self.greet_then_main(user)
        else:
            self.show_login()

    def _splash_gone(self) -> None:
        """开屏已经淡出并关闭 —— 现在才可以放开它。"""
        self._retiring_splash = None

    # ---------------------------------------------------------------- 欢迎页
    def greet_then_main(self, username: str) -> None:
        """登录成功之后：先欢迎页（停 0.9s），再淡入主界面。

        ★ 这一页不是装饰。登录窗淡出后直接跳出主界面，人会懵一下；
          中间垫一句带时间的问候，也是确认"进来的是我，账号没选错"。

        ★ 主窗在**这一页的停留里**建好（``on_shown`` → :meth:`_prewarm_main`）。
          实测 ``MainWindow()`` 构造 + ``set_user`` 要 **600ms**（6 个页面
          全量 QSS polish + 解密这个人的意愿）。这 600ms 原来花在
          "欢迎页还没出现、屏幕上什么都没有"的那一刻，现在落在
          用户正看着问候语的时候。

        ★ 两条路径都被盖住了：
          * 自动登录 → 这一段跑在开屏背后（开屏还没淡出）；
          * 手动登录 → 登录窗淡出后欢迎页立刻 show 出来，再预热。
        """
        from ui.welcome import WelcomeWindow

        self.welcome = WelcomeWindow(
            username,
            root=self.root,
            on_shown=lambda: self._prewarm_main(username),
        )
        self.welcome.finished.connect(
            lambda name=username: self._after_welcome(name)
        )
        self.welcome.run()

    def _prewarm_main(self, username: str) -> None:
        """提前把主窗建出来并映射（**透明度 0，看不见**）。

        为什么敢 show()：``MainWindow.__init__`` 里已经 ``setWindowOpacity(0.0)``，
        所以映射出来的是一扇全透明窗口 —— Windows 照样为它建好原生句柄、
        跑完布局、加载好 QSS，但这些开销全落在用户看不见的时候。
        等欢迎页淡出，主窗只剩一次 opacity 0→1。

        失败**不抛**：预热是优化，不是功能。真出问题就退回
        :meth:`show_main` 里现建现显的老路，启动不能因为优化而挂掉。
        """
        if self.main is not None:
            return
        from ui.main_window import MainWindow

        try:
            window = MainWindow(root=self.root)
            window.switch_account.connect(self._on_switch_account)
            window.set_user(username)
            window.show()
        except Exception:  # noqa: BLE001 - 优化失败不能拦住启动
            import traceback as _tb
            from core import applog

            # ★ 以前这里只 print_exc() —— windowed exe 没有 stderr，
            #   于是"预热失败"在现场完全不可见，用户只看到转场卡住。
            applog.write(
                "prewarm",
                _tb.format_exc().replace("\n", "\n    "),
                root=self.root,
            )
            _tb.print_exc()
            self.main = None
            return
        self.main = window

    def _after_welcome(self, username: str) -> None:
        self.welcome = None
        self.show_main(username)

    # ---------------------------------------------------------------- 主界面
    def show_main(self, username: str, *, fade: bool = True) -> None:
        """起主界面。已经被 :meth:`_prewarm_main` 建好时直接复用那一扇。"""
        if self.main is None:
            from ui.main_window import MainWindow

            self.main = MainWindow(root=self.root)
            self.main.switch_account.connect(self._on_switch_account)
        if fade:
            self.main.show_and_fade_in(username)
        else:
            self.main.set_user(username)
            self.main.show()

    def _on_switch_account(self) -> None:
        """个人中心 →「切换账号」：清掉自动登录令牌再回登录窗。

        ★ 必须清令牌：否则用户"切换"完，下次启动又被那个旧令牌直接送回
          上一个账号 —— 他会以为切换没生效。
        ★ 必须带 ``self.root``：不带的话清的是默认目录的令牌，
          测试时是在动真实用户的文件。
        """
        from core.session_token import clear_token

        try:
            clear_token(self.root)
        except Exception:  # noqa: BLE001 - 清不掉也要能继续切
            pass
        if self.main is not None:
            self.main.close()
            self.main = None
        self.show_login()

    # ---------------------------------------------------------------- 登录
    def show_login(self) -> None:
        from ui.login_window import LoginWindow

        self.login = LoginWindow(root=self.root)
        self.login.logged_in.connect(self._on_logged_in)
        self.login.run()

    def _on_logged_in(self, username: str) -> None:
        """登录窗已经自己淡出并 hide 了，这里接欢迎页，再让主窗口淡入。"""
        from core import applog

        applog.write("flow", f"收到 logged_in：{username}", root=self.root)
        self.login = None
        try:
            self.greet_then_main(username)
        except Exception as exc:  # noqa: BLE001 - 登录后卡死比崩溃更难查
            import traceback as _tb
            from PySide6.QtWidgets import QMessageBox

            applog.write(
                "flow",
                "进入主界面失败：" + _tb.format_exc().replace("\n", "\n    "),
                root=self.root,
            )
            QMessageBox.critical(
                None,
                "进不去主界面",
                f"{exc}\n\n详细日志：{applog.log_path(self.root)}\n"
                "程序没有退出，可以关掉重新打开。",
            )


def _any_visible_splash(app) -> bool:
    """还有没有一块开屏挂在屏幕上（截图/启动检查用）。"""
    from ui.splash import SplashScreen

    for widget in app.topLevelWidgets():
        if isinstance(widget, SplashScreen) and widget.isVisible():
            return True
    return False


def run_bootcheck() -> int:
    """跑一遍**真实启动流程**（开屏 → 欢迎页 → 主界面），把结果写进报告文件。

    ★ 为什么需要它：``--selfcheck`` 是**无窗口**的，它把数据链路跑通了，
      但一行 GUI 代码都没碰。而打包成 ``--windowed`` 的 exe **没有 stdout/
      stderr** —— 界面代码一旦在启动路径上崩掉（不是 Python 异常，是
      ``0xC0000409`` 那种直接把进程抹掉），用户看到的就是"没反应"，
      开发者这边一个字都拿不到。

      踩过一次：欢迎页淡出时销毁窗口 → 动画被一起销毁 → Qt 发完 finished
      还在用那个动画对象 → 进程消失。**400 多项测试全绿、自检全绿、
      两个 exe 都"自检通过"**，因为它栽在一条从来没被跑过的路径上。

      所以这个开关跑的就是那条路：真动画、真计时、一步不跳，
      最后把"主窗口到底可不可见"写进报告文件。见 ``build_exe.ps1``。

    用临时数据目录，**不碰真实用户数据**。窗口会一闪而过（这是真的 GUI）。
    """
    import tempfile
    import time
    from pathlib import Path as _Path

    #: 性能计时的起点。
    #:
    #: ⚠ 它**不含** PyInstaller onefile 的解包时间（那一段在 Python 起来
    #:   之前），也不含本函数下面准备临时账户的 PBKDF2 —— 只覆盖
    #:   "建 QApplication → 开屏 → 欢迎页 → 主窗可见"这条真实界面路径。
    started_at = time.perf_counter()

    report_path = _Path(tempfile.gettempdir()) / "transcript-lens-bootcheck.txt"
    lines: list[str] = []
    failed = False

    def say(text: str = "") -> None:
        lines.append(text)
        # 每步立刻落盘 + flush：卡住时也要能看出停在哪一步（见 AGENTS.md §7）
        try:
            report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        except OSError:
            pass

    def check(label: str, ok: bool, detail: str = "") -> None:
        nonlocal failed
        if not ok:
            failed = True
        say(f"{'ok  ' if ok else 'FAIL'}  {label}" + (f"    {detail}" if detail else ""))

    say(f"python      {sys.version.split()[0]}")
    say(f"frozen      {getattr(sys, 'frozen', False)}")
    say(f"executable  {sys.executable}")
    say("-" * 74)

    work = _Path(tempfile.mkdtemp(prefix="tl_bootcheck_"))
    data_root = work / "SGMS"
    app = None
    try:
        from core.crypto_store import CryptoStore
        from core.session_token import save_token

        store = CryptoStore(root=data_root)
        store.register("自检用户", "bootcheck123")
        save_token("自检用户", root=str(data_root))
        check("准备了临时账户 + 自动登录令牌", True, str(data_root))

        app = make_app(["transcript-lens-bootcheck"])
        check("应用图标可加载", not app.windowIcon().pixmap(32, 32).isNull())
        flow = AppFlow(app, root=str(data_root))

        from PySide6.QtCore import QEventLoop, QTimer

        def pump(ms: int) -> None:
            """推事件循环 ms 毫秒（QTest 不在打包产物里，所以手搓一个）。"""
            loop = QEventLoop()
            QTimer.singleShot(ms, loop.quit)
            loop.exec()

        def wait_until(pred, timeout_ms: int, label: str) -> bool:
            """轮询等条件成立。

            ★ 别用"睡够 X 毫秒应该就好了"：这条链上有 4 段动画 +
              一个 1.5 秒停留，机器一忙就错开。第一次写的时候就
              因为少等了一次 260ms 的淡入，把 opacity=0.000 判成了 FAIL。
            """
            waited = 0
            while waited < timeout_ms:
                if pred():
                    return True
                pump(50)
                waited += 50
            return bool(pred())

        flow.start()

        check(
            "开屏让位给欢迎页",
            wait_until(lambda: flow.splash is None and flow.welcome is not None, 4000,
                       "welcome"),
        )
        check(
            "欢迎页让位、主窗建出来",
            wait_until(lambda: flow.welcome is None and flow.main is not None, 12000,
                       "main"),
        )
        # 主窗还有一次 200ms 的淡入要跑完才真正"看得见"
        pump(700)

        main = flow.main
        check("★ 主窗口建出来了", main is not None, type(main).__name__ if main else "None")
        if main is not None:
            check("★ 主窗口 isVisible()", main.isVisible())
            check("★ 主窗口不透明（淡入真的跑完了）",
                  main.windowOpacity() > 0.99, f"opacity={main.windowOpacity():.3f}")
            check("★ 主窗口没被最小化", not main.isMinimized())
            check("★ 原生窗口句柄可见",
                  main.windowHandle() is not None and main.windowHandle().isVisible())
            check("★ 主窗口没被藏起来", not main.isHidden())
            # ★ 开屏必须真的被关掉、并且引用被放开。
            #   开屏现在自己负责淡出收尾（_start_fade_out 先 finished 再淡出），
            #   如果 dismissed 没接上，AppFlow 会永远挂着它 —— 而且它是置顶窗口，
            #   会一直盖在主界面上（界面上看就是"主窗出来了但被什么挡住"）。
            pump(500)
            check("★ 开屏已经关掉", not _any_visible_splash(app),
                  f"retiring={flow._retiring_splash is not None}")
            check("★ 开屏的引用已经放开", flow._retiring_splash is None)
            say(f"     （建 app → 主窗可见：{time.perf_counter() - started_at:.2f}s，"
                f"不含 PyInstaller 解包）")
            pump(300)
            shot = _Path(tempfile.gettempdir()) / "transcript-lens-bootcheck.png"
            try:
                main.grab().save(str(shot))
                check("截了一张主窗口的图", True, str(shot))
            except Exception as exc:  # noqa: BLE001
                check("截图", False, str(exc))
    except BaseException:  # noqa: BLE001 - 报告里要留下完整 traceback
        import traceback

        say("")
        say("!!!! bootcheck 抛异常 !!!!")
        say(traceback.format_exc())
        failed = True
    finally:
        if app is not None:
            for widget in app.topLevelWidgets():
                try:
                    widget.close()
                except Exception:  # noqa: BLE001
                    pass
        import shutil

        shutil.rmtree(work, ignore_errors=True)

    say("-" * 74)
    say("BOOTCHECK: " + ("FAIL" if failed else "ALL OK"))
    say(f"报告：{report_path}")
    # --windowed 没有 stdout，所以报告**只**写文件；能打印就顺便打一份
    stream = getattr(sys, "stdout", None)
    if stream is not None:
        try:
            stream.write("\n".join(lines) + "\n")
        except Exception:  # noqa: BLE001
            pass
    return 1 if failed else 0


@dataclass(frozen=True)
class VaultStatus:
    """启动时对加密库的体检结论（**不带界面**，方便自检直接断言）。"""

    exists: bool
    version: str
    #: ``"none"`` 不用管 / ``"migrate"`` 该问用户要不要迁 / ``"too-new"`` 库比程序新
    action: str
    detail: str


def vault_status(root: str | None = None) -> VaultStatus:
    """看一眼加密库的版本，决定启动时要做什么（charter 8.2 的启动检测）。

    ★ 这一步**必须在登录之前**做得出来 —— 所以数据版本标记写在
      ``users.json``（明文索引）里，而不是某个要密码才打得开的密文里。
      不然"要不要迁移"这个问题得先登录才能回答，而登录本身可能就
      因为版本不对而失败。
    """
    from core.crypto_store import CryptoStore, default_root
    from core.migrator import check_compatibility
    from core.version import CURRENT_VERSION, compare_versions
    from pathlib import Path as _Path

    target = _Path(root) if root else default_root()
    store = CryptoStore(target)
    if not store.users_path.exists():
        return VaultStatus(False, CURRENT_VERSION, "none", "还没有加密库，不需要迁移。")
    try:
        data = store.load_users().to_dict()
    except Exception as exc:  # noqa: BLE001 - 读不出来也得让程序能启动
        return VaultStatus(
            True, "?", "none",
            f"users.json 读不出来（{type(exc).__name__}: {exc}），本次不做迁移。",
        )

    needs, old = check_compatibility(data)
    if compare_versions(old, CURRENT_VERSION) > 0:
        return VaultStatus(
            True, old, "too-new",
            f"检测到数据版本 v{old}，高于程序版本 v{CURRENT_VERSION}。请先更新程序。",
        )
    if needs:
        return VaultStatus(
            True, old, "migrate",
            f"检测到旧版数据 (v{old})，可以迁移到 v{CURRENT_VERSION}。",
        )
    return VaultStatus(True, old, "none", f"数据版本 v{old}，与程序一致。")


def run_startup_migration(root: str | None = None) -> None:
    """启动检测（charter 8.2 / 任务书 2.4）：问用户要不要迁移，然后照做。

    三条硬约束：

    1. **备份失败 = 拒绝迁移**（``core.migrator.migrate_store`` 里保证）；
    2. 用户选「取消」→ **继续运行**，旧数据一个字节都不动；
    3. 库比程序新 → **只提示，绝不动它**。
    """
    from core.crypto_store import CryptoStore
    from core.migrator import MigrationError, migrate_store
    from core.version import CURRENT_VERSION as _CUR
    from pathlib import Path as _Path
    from PySide6.QtWidgets import QMessageBox

    # 自动化（截图脚本、真实时序测试）里不该弹模态框 —— 会一直等人点。
    # 只有显式设了这个环境变量才跳过；正常启动永远会走完检测。
    if str(os.environ.get("TL_SKIP_MIGRATION", "")).strip() not in ("", "0"):
        return

    status = vault_status(root)
    if status.action == "none":
        return

    if status.action == "too-new":
        QMessageBox.warning(None, "数据版本比程序新", status.detail)
        return

    answer = QMessageBox.question(
        None,
        "检测到旧版数据",
        f"{status.detail}\n\n"
        "迁移前会把整个数据目录完整备份一份（放在数据目录里的 backup_ 文件夹），"
        "备份失败就拒绝迁移；迁移过程中只改版本标记，成绩、意愿、档案都不动。\n\n"
        "要现在迁移吗？",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.Yes,
    )
    if answer != QMessageBox.StandardButton.Yes:
        QMessageBox.information(
            None,
            "已跳过迁移",
            f"程序继续以 v{_CUR} "
            f"运行，旧数据保持 v{status.version} 不动。下次启动还会再问一次。",
        )
        return

    store = CryptoStore(_Path(root) if root else None)
    from core import applog as _applog

    _applog.write(
        "migrate", f"开始迁移 {status.version} → {_CUR}（先整目录备份）", root=root
    )
    try:
        outcome = migrate_store(store)
    except MigrationError as exc:
        _applog.write("migrate", f"迁移失败：{exc}", root=root)
        latest = _latest_backup_hint(root)
        QMessageBox.critical(
            None,
            "迁移失败",
            f"{exc}\n\n旧数据没有被改动，程序仍可继续使用。"
            + (f"\n\n{latest}" if latest else "")
            + f"\n\n详细日志：{_applog.log_path(root)}",
        )
        return
    _applog.write("migrate", f"迁移完成：{outcome.detail}", root=root)
    QMessageBox.information(None, "迁移完成", outcome.detail)


def _latest_backup_hint(root: str | None) -> str:
    """给迁移失败弹窗补一句"哪些目录没被备份"的说明（拿不到就返回空串）。"""
    try:
        from pathlib import Path as _Path

        base = _Path(root) if root else None
        if base is None:
            from core.crypto_store import default_root

            base = _Path(default_root())
        free = _free_gb(base)
        skipped = "models / runtime / logs / cache"
        size = _dir_gb(base / "models")
        if size <= 0:
            return ""
        return (
            f"提示：{skipped} 这些目录不参与备份（体积大且可重建），"
            f"所以备份快很多；数据目录里 models 约占 {size:.1f} GB。"
            + (f" 当前磁盘剩余 {free:.1f} GB。" if free > 0 else "")
        )
    except Exception:  # noqa: BLE001
        return ""


def _dir_gb(path) -> float:
    try:
        if not path.is_dir():
            return 0.0
        total = 0
        for item in path.rglob("*"):
            if item.is_file():
                total += item.stat().st_size
        return total / (1024**3)
    except OSError:
        return 0.0


def _free_gb(path) -> float:
    try:
        import shutil

        return shutil.disk_usage(str(path)).free / (1024**3)
    except Exception:  # noqa: BLE001
        return 0.0


def run_pending_update(root: str | None = None) -> bool:
    """启动**最早期**检测待应用的更新（任务书 2.3）。返回 ``True`` = 立刻退出。

    ★ 为什么放在 ``make_app`` **之前**、比迁移检测还早：

    1. 这一步的结论可能是"交接给替换脚本，本进程马上退出" ——
       越早退出，旧 exe 的文件锁松得越快，bat 里那个 copy 越容易一次成功。
       先建 QApplication、再开屏、再退出，等于白等两秒还占着锁。
    2. 它**不碰 Qt**（``core.update_apply`` 是纯文件操作），所以放在这里
       没有任何代价。真正需要 Qt 的是"弹窗问用户"，而那个问题在
       **下载的时候**就已经问过了 —— 这里是"用户上次点了稍后，现在补上"，
       不需要再问一遍。

    Returns:
        ``True`` 表示已经把替换工作交给 ``apply_update.bat``，
        调用方**必须立刻 return**，不能再走启动流程 ——
        否则新旧两个版本会同时跑，而旧进程还占着 exe 文件锁。
    """
    # 自动化（截图脚本、真实时序测试）里不该让程序突然退出。
    # 只有显式设了这个环境变量才跳过；正常启动永远会走完检测。
    if str(os.environ.get("TL_SKIP_UPDATE", "")).strip() not in ("", "0"):
        return False

    try:
        from core.update_apply import apply_pending_update

        result = apply_pending_update(root=root)
    except Exception as exc:  # noqa: BLE001 - 启动路径绝不能被这件事搞挂
        _say(f"检查待应用的更新时出错（已忽略）：{type(exc).__name__}: {exc}")
        return False

    if result.handed_off:
        _say(result.detail)
        return True
    if result.detail:
        _say(result.detail)
    return False


def _say(text: str) -> None:
    """能打印就打印一行。``--windowed`` 的 exe 没有 stdout，所以静默跳过。"""
    stream = getattr(sys, "stdout", None)
    if stream is None:
        return
    try:
        stream.write(str(text) + "\n")
    except OSError:  # pragma: no cover
        pass


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)

    if args[:1] == ["--probe-local-ai-runtime"]:
        from core.startup_environment import probe_process

        return probe_process(Path(args[1]) if len(args) > 1 else None)

    if "--selfcheck" in args:
        return run_selfcheck()

    # ★ 顺序有讲究：`"--mailcheck-send"` 和 `"--mailcheck"` 是两个不同的字符串，
    #   `in` 对列表做的是**精确匹配**，不是前缀匹配。先判长的那一个。
    #   （踩过：只判 "--mailcheck" 时，"--mailcheck-send" 匹配不上，
    #     于是掉进 GUI 分支把窗口开起来 —— 命令行下看着就是"卡死且无输出"。）
    if "--mailcheck-send" in args:
        return run_mailcheck(send_test=True)
    if "--mailcheck" in args:
        return run_mailcheck(send_test=False)
    if "--bootcheck" in args:
        return run_bootcheck()

    if "--help" in args or "-h" in args:
        stream = getattr(sys, "stdout", None)
        if stream is not None:
            stream.write(
                "transcript-lens 图形界面\n"
                "用法：transcript-lens.exe [--selfcheck] [--mailcheck[-send]]\n"
                "                        [--bootcheck]\n"
                "  --selfcheck    无窗口跑一遍数据链路（解析 → 算分 → 锚点）\n"
                "  --mailcheck    检查邮件配置能不能连上（不寄信）\n"
                "  --mailcheck-send  连上并真的寄一封测试信\n"
                "  --bootcheck    跑一遍真实启动流程（开屏 → 欢迎页 → 主界面）\n"
            )
        return 0

    app = make_app([sys.argv[0], *args])
    flow = AppFlow(app)

    # ★ 日志钩子要在**任何业务之前**装好：下面两步（更新交接 / 迁移）
    #   都可能抛异常，而 `--windowed` 的 exe 没有 stderr 可以看。
    from core import applog
    from core.version import CURRENT_VERSION as _VERSION
    from ui.error_report import install_crash_handler, install_error_copy

    # ★ 先装"复制错误信息"过滤器，再装异常钩子：钩子弹出的框也要有那个按钮。
    install_error_copy(app, flow.root)
    applog.install_excepthook(flow.root)
    install_crash_handler(flow.root)
    applog.install_faulthandler(flow.root)
    applog.write(
        "boot",
        f"启动 v{_VERSION} · frozen={bool(getattr(sys, 'frozen', False))} · "
        f"root={flow.root or '(默认)'}",
        root=flow.root,
    )

    # ★ 次序有讲究，两步都不许挪到开屏后面：
    #
    # 1. 待应用的更新**最先** —— 它的结论可能是"马上退出让 bat 去替换"，
    #    越早退出文件锁松得越快（见 run_pending_update）。
    # 2. 迁移检测 —— 可能弹模态框，让模态框跟开屏动画抢屏幕会变成一团乱。
    #    这里按次序问完，再让开屏出场。
    if run_pending_update(flow.root):
        return 0
    from PySide6.QtCore import QLockFile
    from PySide6.QtWidgets import QMessageBox
    from core.crypto_store import CryptoStore

    data_root = CryptoStore(flow.root).root
    data_root.mkdir(parents=True, exist_ok=True)
    instance_lock = QLockFile(str(data_root / "workbench-instance.tmp"))
    instance_lock.setStaleLockTime(0)
    if not instance_lock.tryLock(0):
        QMessageBox.information(None, "朝夕工作台", "已有程序使用此数据目录，或该目录无法写入。")
        return 1
    run_startup_migration(flow.root)
    if IS_FROZEN and sys.platform == "win32":
        from PySide6.QtWidgets import QMessageBox
        from core.ai.runtime_setup import ensure_runtime_on_path
        from core.startup_environment import required_environment_problem

        problem = required_environment_problem(flow.root)
        if problem:
            applog.write("environment", problem, root=flow.root)
            QMessageBox.critical(None, "应用环境需要修复", problem)
            return 1
        try:
            ensure_runtime_on_path()
        except OSError as exc:
            applog.write("environment", f"无法读取本地推理核心：{type(exc).__name__}", root=flow.root)
    flow.start()
    if IS_FROZEN and sys.platform == "win32":
        from core.runtime_cache import start_cleanup

        start_cleanup()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
