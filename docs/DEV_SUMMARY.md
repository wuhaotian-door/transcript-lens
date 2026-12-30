# 朝夕工作台 · 开发总纲

> **开工前先读这一份。**
>
> 本文是项目全貌：现行规格 + 已关闭的业务规则 + 架构 + 版本演进史 + 测试清单。
> **施工细则**（每条规则的具体判据、踩过的坑、为什么这么定）在 `AGENTS.md`，
> 它是自动加载的，不用手动读。
>
> 本文由 `docs/` 里 5 份互相取代的旧文档合并而成（已删除，git 历史可查）：
> `SGMS_v1.3_Final_Spec.md`、`SGMS_v1.6_Dev_Charter.md`、
> `SGMS_v1.7_Dev_Charter.md`、`SGMS_v1.8_Dev_Charter.md`、
> `ACTIVATION_REMOVAL.md`。文末第 20 节有旧引用对照表。
>
> 对应版本：**v2.2.0**（`core/version.py` 的 `CURRENT_VERSION`）
> 最后更新：2026-12-29

---

## 零、这份文档怎么用

2.0.0 的实现顺序、数据保护和验收以[开发契约](朝夕工作台2.0-开发需求文档.md)为准。

### 0.1 三份文档的分工

| 文档 | 读者 | 什么时候读 | 装了什么 |
|---|---|---|---|
| **`docs/DEV_SUMMARY.md`**（本文） | 开发 Agent | **每次开工前** | 要做什么、已经定了什么、现在是什么样、去哪儿查 |
| `AGENTS.md` | 开发 Agent | 自动加载 + 写代码时对照 | 每条规则的**判据**、踩过的坑、为什么这么定 |
| `docs/UPDATE_GUIDE.md` | **辅导员**（使用者） | 用户遇到"更新/数据在哪/出问题"时 | 数据目录在哪、更新三步、10 条 FAQ |
| `docs/DISTRIBUTION.md` | **维护者** | **发版时** | 发版 SOP 六步、发行版描述格式、排错顺序 |

### 0.2 `docs/` 只允许白名单文件

被删掉的 5 份旧文档里，4 份是互相取代的规格（v1.3 Spec + v1.6 / v1.7 / v1.8
三份 charter：v1.3 被 v1.6 取代、v1.6 被 v1.7 取代、v1.7 被 v1.8 取代），
越堆越多、说法互相打架。
**不许再新增白名单之外的开发文档** —— 当前 `docs/` 白名单共 6 份，以 `main.DOCS_WHITELIST` 为准（`DEV_SUMMARY.md`、`UPDATE_GUIDE.md`、`DISTRIBUTION.md`、`RELEASE_SOP.md`、`SGMS_v1.9.2_Dev_Charter.md`、`朝夕工作台2.0-开发需求文档.md`）；新知识写进本文或 `AGENTS.md`。

`main._docs_gate_report()` 在 `--selfcheck` 里盯着这件事：`docs/` 下出现
白名单之外的文件就 FAIL；哪份文档提到已删除的旧文档名也 FAIL。

### 0.3 现在项目到哪一步了

**v2.0.0（含 r2 修订）已公开发布**（2.0.0 r2 源码提交 `d27ba90`，在线更新清单同步提交 `0b4a14f`，详见 §三十二与[朝夕工作台 2.0 开发契约](朝夕工作台2.0-开发需求文档.md)）。

v1.9 系列及 2.0.0 历次版本已完成以下主要能力：

| 项 | 落地位置 |
|---|---|
| 解析器表格干扰 Bug（统计列 / 末尾汇总行 / 大标题） | `core/parser.py`（唯一一次解冻，见 §7.4、§13.6） |
| 批量导入德育分 | `core/import_workers.py` + `ui/moral_import_dialog.py` + 奖学金页按钮（§二十一） |
| AI 模型中心与辅助模型分组 | `core/ai/model_registry.py` + `ui/model_center_dialog.py` + `ui/pages/model_center_page.py` |
| 更新器改走 `update/manifest.json` | `core/updater.py`（§6.3） |
| 朝夕工作台 2.0.0 全套能力（工作台、三路导入、敏感库、导师自核、规章 RAG、照片匹配） | `core/sensitive_vault.py`、`core/student_import.py`、`core/knowledge.py`、`core/photo_matching.py`、`ui/pages/`（§三十二） |
| 2.0.2 验收期迭代（对话回车、悬停零抖动、双边气泡、看板重排、党员发展占位、心理辅导） | `ui/widgets/chat_bubbles.py`、`ui/pages/party_page.py`、`core/psych_counseling.py`、`ui/psych_counseling_dialog.py`（§32.5） |
| 2.1.0 迭代（个人中心展示名、课表联动摇号、成绩透析排序、加密归档与脱敏汇总导出、工作台重布局） | `core/lottery.py`、`core/full_export.py`、`ui/pages/account_page.py`、`ui/pages/analysis_page.py`、`ui/pages/workbench_page.py`（§32.8） |
| 2.2.0 迭代（党员发展多支部、组织架构导入、导师自核积分与称号） | `core/party.py`、`core/party_branch_parser.py`、`core/mentor_points.py`、`ui/pages/party_page.py`、`ui/dialogs/party_branch_import_dialog.py`（§32.9） |
| 2.2.x 阶段 1 开屏与转场覆盖层动画 | `ui/startup_intro.py`、`ui/anim.py`、`ui/materials.py`、`ui/pages/settings_page.py`、`main.py`（§32.10） |
| 2.2.x 阶段 2 前端体验升级（党建组织树形下拉、摇号过渡动画、导师自测引导与连对庆祝） | `core/party.py`、`ui/pages/party_page.py`、`ui/pages/lottery_page.py`、`ui/mentor_practice_dialog.py`（§32.11） |

★ **升版本必须补迁移跳**（闸门在 `tests/test_version_migration.py`）：
程序版本号 `CURRENT_VERSION` 每次递增，都必须在 `core/migrator.py` 的 `_STEPS` 中补齐对应迁移跳，以免已安装用户启动或在线更新时缺少迁移路径。

后续开发（如 v2.0.1 维护版与进校部署前校准/压测）先以[朝夕工作台 2.0 开发契约](朝夕工作台2.0-开发需求文档.md)对照核查并确认范围。

---

## 一、课程分类与三口径

### 1.1 必修 / 限选 / 选修是**三个完全独立的类别**，绝不混同

真源是 `core/parser.py` 的枚举（写代码时照这个抄）：

```python
class Category(str, Enum):
    REQUIRED = "必修"
    LIMITED  = "限选"
    ELECTIVE = "选修"
    UNKNOWN  = UNKNOWN      # 提取失败，必须走人工确认
```

> ⚠️ 旧 charter（v1.6 / v1.7）第一节那张表里的 `required` / `limited_elective` /
> `free_elective` **不是真值**，是设计期的英文名，代码里从来没有过。
> 照抄那三个字符串会写出查不到的类别。

**任何把选修归入限选的逻辑都是 bug。** 这条不靠文档保证：
`main._category_policy_report()` 是一条会 FAIL 的行为门（AGENTS.md §19）。

### 1.2 三口径

| 口径 | 包含 | 用途 |
|---|---|---|
| ① 总加权 | 必修 + 限选 + 选修 | 全局总评 |
| ② 仅必修+限选 | 必修 + 限选 | 主修能力 |
| ③ 仅必修 | 仅必修 | 核心底线 |

### 1.3 界面上的口径筛选是**互斥三档**，不是自由勾选

界面上是三个互斥档位（全部 / 必修+限选 / 仅必修），按钮气泡和状态行明确标注
"选修不计入"。

> ⚠️ 旧 charter（v1.6 §6.4）写的是"三个独立 Toggle：必修 / 限选 / 选修，
> **可多选组合**，默认全选"。**那条做不到、也不做** —— 口径是算好的三份数字，
> 不是按行过滤；自由勾选组合得解冻 `core/calculator.py` 加口径（铁律 1 封板）。
> 为什么不这么干，见 AGENTS.md §10b。

**表头从 `SCOPE_COLUMNS` 推导，禁止手写元组**（铁律 7，踩过坑）。

---

## 二、技术栈

| 层 | 选择 | 备注 |
|---|---|---|
| 语言 | Python 3.13（开发机 Anaconda 3.13.9） | |
| GUI | `PySide6>=6.6` | **不用 PyQt6（GPL 传染）、不用 tkinter（已淘汰）** |
| 打包 | PyInstaller `--collect-all PySide6` | 单文件 exe |
| 加密 | PBKDF2 派生 + Fernet | 磁盘上只存 `.enc` |
| 邮箱 | `smtplib`（SMTP 465，网易 163） | 授权码存 AppData，**绝不硬编码** |
| Excel | `openpyxl`（.xlsx）/ `xlrd>=2.0.1`（.xls） | 见第七节，`xlrd<2.0` 是错的 |
| 联网 | `urllib.request`（标准库） | 唯一允许的联网方式 |
| AI | 本地 GGUF 预留 / 云端可选（用户主动） | v1.8 只到"下载 + 认得出来" |

**实测环境版本**（`.exe` 就是在这个组合上打出来的）：
pandas 2.3.3 · openpyxl 3.1.5 · xlrd 2.0.2 · cryptography 46.0.3 ·
PySide6 6.9.2 · PyInstaller 6.22.2。

---

## 三、铁律（10 条）

1. `core/calculator.py` / `core/parser.py` / `core/validator.py` / `tests/`
   **一个字符不许改**（封板；`main.FROZEN_FILE_SHA256` 封印四个文件的 sha256）
2. 密码 / 授权码 / 找回码 / 库密钥：**绝不 print、不回显、不进日志、不进异常**
3. 找回密码靠**注册时生成的 24 位找回码**；邮箱是找回码的存放处，不是重置通道
4. 索引键一律用**学号**，废弃纯姓名索引（同名学生绝不串数据）
5. **不发明未定义规则**（算错比不算危险）
6. 旧 tkinter 代码**全删**
7. 表头从 `SCOPE_COLUMNS` **推导**，禁止手写元组
8. **选修不归入限选**（selfcheck 行为门验证，违反即 FAIL）
9. `QLabel` 是纯文本、**不渲染 Markdown**，界面文案里不许出现 `**粗体**` 这类记号
10. **版本号唯一真源：`core/version.py` 的 `CURRENT_VERSION`** ——
    任何界面显示版本号必须从这里读

> 铁律 1 和"要修 Excel 引擎"曾经冲突过（第十节第七节都要动 `parser`），
> 解法是走 `**read_excel_kwargs` 扩展点，不动被封印的文件。见第七节。

---

## 四、联网红线

### ✅ 允许（**每一种都必须用户主动点**）

| 场景 | 条件 |
|---|---|
| SMTP 发邮件 | 找回密码流程，用户点"发送验证码" |
| 云端大模型 | 设置页手动开 + 手填 API Key，仅在点"深度评估"时调用 |
| 更新**检查** | 用户点"检查更新" → `urllib.request` 只读一次 Gitee 接口 |
| 更新**下载** | 用户点"开始下载"，只下他勾选的那几个文件 |
| AI 模型**下载** | 同上（走同一个下载器） |

### ❌ 禁止（永远是禁止）

- **自动更新 / 静默下载**
- **telemetry / 埋点 / 崩溃上报**
- `requests` / `httpx` 用于任何场景
- 激活码联网校验（整套激活码系统已删除，见第十六节）

**程序启动时一次网络请求都不发。** 这条由 `main._network_policy_report()` 守
（5 组检查，含"打包里见到 requests 就 FAIL"），细则见 AGENTS.md §13 / §21。

---

## 五、版本号管理

### 5.1 五个显示点，一个真源

| 位置 | 显示内容 | 来源 |
|---|---|---|
| 欢迎页 | "早上好，{用户名}" + 版本号小字 | `CURRENT_VERSION` |
| 登录窗口标题 | "朝夕工作台 v{CURRENT_VERSION}" | `CURRENT_VERSION` |
| 设置页"关于" | "朝夕工作台 v{CURRENT_VERSION}" | `CURRENT_VERSION` |
| 个人中心"关于" | 版本行 | `CURRENT_VERSION` |
| 更新弹窗 | "发现新版本 v{X}" | Gitee / GitHub 清单 |

### 5.2 修掉的旧 bug

v1.7 及之前有三处**写死了 `"v1.0"`**：`ui/login_window.py` 的 `APP_VERSION`、
`ui/splash.py` 的开屏版本号默认参数、`ui/pages/account_page.py` 的"关于"表。
三处都不报错，只是一直在说假话（程序是 1.8、界面写着 1.0）。

### 5.3 闸门

`main._version_source_report()` 两件事：**静态**用 `ast` 扫 `ui/` 下所有
字符串字面量，出现纯版本号字面量就 FAIL；**行为**把 `login_window.APP_VERSION`
等三个显示点真的读出来，必须等于 `f"v{CURRENT_VERSION}"`。

> ★ 用 `ast` 而不是 grep：注释里的 "charter v1.7 第七节"、文档字符串里引用的
> 旧文档名都是**引用**不是显示，grep 必然误报，而**误报的闸门最后一定会被
> 人关掉** —— 那比没有闸门更糟。

**铁律**：UI 里一个版本号字面量都不许有；升版本号必须**同时补迁移链一跳**
（见第十二节，v1.7 → v1.8 时漏补，实测报过 `MigrationError: 没有从 v1.7
升级的路径`）。

---

## 六、自动更新流程

### 6.1 全流程

```
点「检查更新」→ GET update/manifest.json 读 app 字段（url / size / sha256）
   ├─ 没有新版本 → 状态行"当前已是最新版本 (v1.9)"
   └─ 有新版本   → 弹窗（版本说明 + 模块勾选）
        → 点「开始下载」→ 进度条 / 速度 / 随时可取消
        → 下载完成 → 弹窗：
             ━━━━━━━━━━━━━━━━━━━━━━━
             ✅ 更新已完成（v1.9）
             是否立即重启应用完成更新？
             ━━━━━━━━━━━━━━━━━━━━━━━
             [稍后]  [立即重启]
```

**点「立即重启」**：备份当前 exe 到 `%LOCALAPPDATA%\SGMS\backup_exe\`
→ 写 `update.json` 到 `%TEMP%\SGMS_Update\` → 生成 `apply_update.bat`
→ `subprocess.Popen(bat)` → `sys.exit(0)`。

**点「稍后」**：关弹窗、标记"待重启"，**下次启动时检测并执行替换**
（不重新下载）。

### 6.2 替换机制

- bat 脚本：等待 2 秒 → `copy /Y` 新 exe 到目标路径 → del 临时文件
  → del `update.json` → `start` 新 exe
- **复制失败重试 60 次**（刚关掉的程序可能还占着文件几秒）
- **不热替换** —— 绝不尝试覆盖正在运行的 exe
- **备份失败就拒绝替换**（磁盘满/没权限 → 明确报错并放弃：
  宁可不更新，也不能让用户既没有新的、也没有旧的）
- 每一步都必须写日志到 `%TEMP%\SGMS_Update\apply_update.log`

四个"绝不"和 `.bat` 的 ASCII 约束见 AGENTS.md §26。

### 6.3 清单优先：`update/manifest.json` 才是下载配置

**v1.9 起 `check_for_update()` 先读清单**（`core/updater.fetch_manifest()`）：

```
GET https://gitee.com/wuhaotiansystem/transcript-lens/raw/master/update/manifest.json
{ "schema": 1, "app": { "version": "1.9", "url": "…", "size": 234567890,
                        "sha256": "…", "notes": "…", "published": "2026-10-08" } }
```

| 规则 | 判据 |
|---|---|
| 版本比较 | 一律用 `core/version.CURRENT_VERSION`（`check_for_update(current=…)` 可注入，给测试用） |
| `app` 缺 `url`/`size`/`sha256` 任一项 | `ManifestApp.usable == False` → 视为"清单没准备好"，**退回旧路线** |
| 清单 404 / 连不上 / JSON 坏 | 不报故障，**退回旧路线**（`source="release"`） |
| 两条路都走不通 | 才报"仓库里还没有发布任何发行版" |
| 结果来自哪条路 | `UpdateCheck.source` = `"manifest"` 或 `"release"`，界面据此显示直链与大小 |

★ **2026-10-10 起仓库里这份清单是"填好的"**（`version: 1.8.1`，`app` 三件套齐全，
指向 Gitee 发行版 `1.8.1` 的附件），不再是空模板。两个踩过的坑各留一句
（清单自己的 `_doc` 里写得更细）：

* **结构必须是顶层 `app`** —— 有人写成 `files.app` 那种嵌套结构，`parse_manifest()`
  直接给 `(None, '清单里没有 app 段')`：**清单路线静默失效**、退回老路线，
  清单里填的 url/size/sha256 一个都没生效，而界面上完全看不出来。
  判据现在在仓库里：`tests/test_manifest.py::test_仓库清单只允许空模板或完全填好`
  —— **半填也不许**（只有 url 没有 sha256 同样等于白填）。
* **直链里的标签名必须照抄真实标签** —— 本仓库标签是 `1.8.1`（**不带 `v` 前缀**），
  写成 `.../releases/download/v1.8.1/...` 一定 404；而且发行版页面上那两个
  `1.8.1.zip` / `1.8.1.tar.gz` 是 Gitee **自动生成**的源码包，
  **不等于**"已经上传了 exe 附件"。

**旧路线（Release 描述正文）保留但已 deprecated**：`parse_release_body()` 与
`latest_release()` 上面都标了 deprecated，`model_downloader.catalog_from_release()`
仍可用它取 AI 模型直链。文件本体**不放 Gitee 附件**（免费版有大小和流量限制），
放网盘、清单/描述里贴直链。

> ⚠️ **打了 tag 不等于建了 Release。** 仓库里没有任何发行版时，
> `/releases/latest` 返回 **404**、`/releases` 返回 **`[]`** —— 那是实话，
> **不是故障**（清单路线通的时候根本不会走到这里）。

> ★ 清单里 `url`/`size`/`sha256` 三个空着是**合法状态**：说明 Owner 还没把
> 网盘直链填进来。程序会给"清单还没填直链"的提示，不会拿一个空 url 去下载。

---

### 6.4 分片发布：包比 Gitee 附件上限大时怎么办（v1.8.1）

**硬限制**：Gitee 社区版**单个附件 ≤ 100MB**（官方帮助「创建 Release」页原文：
"单个附件不能超过 100M（GVP 项目 200M）"；配额页还写了单仓库附件总容量 1G）。
我们打出来的 onefile exe 是 **240MB 量级** —— **根本传不上去**。
发行版页面上那两个 `<标签>.zip` / `<标签>.tar.gz` 是 Gitee **自动生成的源码包**，
**不是** exe 附件（曾经就是被这一点误导过：清单里写了一条永远 404 的 exe 直链）。

所以 v1.8.1 起清单支持 `app.parts`：

| 字段 | 含义 |
|---|---|
| `app.size` / `app.sha256` | **整个 exe** 的字节数与哈希（两种模式含义相同） |
| `app.parts[]` | 顺序切好的每一片：`url` / `size` / `sha256`（每片自己的） |
| `app.url` | 分片模式下**留空**（单文件模式才填） |

程序端 `core.updater.download_parts()` 的保证（比单文件的 `download_exe` 只多不少）：

1. **逐片校验**：每片下完先核自己的 sha256，坏片当场丢弃、绝不混进拼接；
2. **顺序固定**：拼接顺序 = 清单里 `app.parts` 的顺序，不看文件名；
3. **整体再校验**：拼完核 `app.sha256` 与 `app.size`，任何一条不过都**不写目标文件**；
4. **只写 `<目标>.part`**，成功才 `os.replace` —— 失败/取消**绝不损坏已有 exe**；
5. **可续传**：每片缓存在 `<目标>.parts\partNN`，已校验过的片再点一次**连请求都不发**；
6. 成功之后清掉 `<目标>.parts\`。

**发版三步**（`tools/split_release.py` 是仓库里的工具，不是临时脚本）：

```powershell
python tools\split_release.py dist\transcript-lens.exe --parts 3 `
    --tag 1.8.1 --version 1.8.1 --notes "…" --out release
```

它逐片量体积（**超过 100MB 就要求你多切几片**，不让你"传上去再说"），
并打印可直接粘贴的 `app` 段；然后把每片传成发行版附件（网页拖拽，或
`POST /repos/{owner}/{repo}/releases/{release_id}/attach_files`），
最后**用 HEAD/Range 复查每条直链**能下、`Content-Length` 与清单一致。

★ 判据：`tests/test_updater_parts.py`（15 例，全程只打本机 `http.server`：
拼接逐字节一致 / 坏片拒绝且不动旧文件 / 缺片 / 整体体积与哈希对不上 /
取消保留缓存 / 续传不发请求 / 半截缓存要重下 / 下完清理缓存 /
Gitee 超限片 `usable=False`）+ `tests/test_manifest.py` 里的 `app.parts` 七例 +
`main._download_policy_lines()` 三条（静态必须有 `download_parts` 与
`ATTACHMENT_LIMIT_BYTES`；行为要"真跑一次失败的分片下载、目标文件逐字节未变"）。
验牙：`%TEMP%\tl_parts_gate_test.py` 把上限改小 / 把 `download_parts` 改名 /
让它一开始就清空目标文件 —— 三种注入都当场报红，还原后 sha256 一致、闸门重新全绿。

★ **2026-10-10 v1.8.1 真机实测**（首次走完整条链路，结论比设计更重要）：

* 三片都传上去了：附件 id `3358116` / `3358129` / `3358151`，各 80033189 字节；
  直链 `https://gitee.com/wuhaotiansystem/transcript-lens/releases/download/1.8.1/transcript-lens-v1.8.1.exe.partN`
  可下（**标签名是 `1.8.1`，不带 `v` 前缀**）。
* ★ **Gitee 附件直链不认 Range**：带 `Range: bytes=0-0` 去请求，回的是
  **HTTP 200 + 完整的 76MB**（不是 206）—— 所以 `download_exe` 的"**片内**断点续传"
  在这个托管上**不会生效**，它会按既定逻辑"服务器忽略 Range 就从 0 重下"（那条判据
  当初就是为这种服务器写的）。**整片级续传仍然有效**：`<目标>.parts\partNN`
  里已校验过的片**连请求都不发**。要真续传，得换支持 Range 的托管（网盘/对象存储）。
* 端到端复验（`%TEMP%\tl_verify_release.py`）：从三条**真实直链**下载 →
  `download_parts` 逐片校验 → 按清单顺序拼接 → 整体 sha256
  `bc58221ee32644d1b43bc4c0abbba5bc062d3ea9d61f8e32cc7eeb17a215e211` 与清单一致 →
  **拼出来的 exe 自己跑 `--selfcheck`，退出码 0、`RESULT: ALL OK`**。
  229MB 用时 **117s（≈2.0 MB/s）**。
* ★ 老客户端（v1.8，不认 `app.parts`）读到这份清单会判「缺 `app.url`」→
  **退回老的发行版正文路线**（安全降级，不会下错东西）；分片下载只对
  ≥ v1.8.1 的客户端生效。**第一次装 v1.8.1 得手动拿包**（三片下载后按顺序拼、
  或直接用拼好的那个 exe）。

---

## 七、Excel 导入引擎

### 7.1 事实：教务系统的 .xlsx 里有一大半其实是老格式

pandas **不看扩展名、看魔数**。一见 OLE2 头（Excel 97-2003 / BIFF）就去调
`xlrd` —— 没装就在导入 `.xlsx` 时弹出 `xlrd` 的错。这就是"导 .xlsx 却弹 xlrd
错"的真相（AGENTS.md §27b）。

### 7.2 三条落地

| 项 | 做法 |
|---|---|
| 引擎选择 | `core/excel_io.engine_for()` **按内容**选，不是按扩展名 |
| 依赖 | `requirements.txt` 里 **`xlrd>=2.0.1`**，见下 |
| 错误文案 | 友好弹窗，**不再显示原始 pip install 指令** |

### 7.3 ★ `xlrd` 必须 `>=2.0.1`

旧 charter（v1.8 §七）和任务书写的是 `xlrd<2.0`，**那是错的**，实测：

```
xlrd 1.2.0  →  ImportError: Pandas requires version '2.0.1' or newer of 'xlrd'
xlrd 2.0.2  →  正常读出
```

pandas 2.3.3 自带版本闸门（`pandas/io/excel/_xlrd.py`）。装 1.2.0 等于把
"缺 xlrd"换成了"xlrd 太老"，**错误信息里照样带着版本指令** —— 正好是 v1.8
要修掉的那个体验。

### 7.4 ★ 铁律 1 和"要修 parser"的冲突怎么解的

旧 charter（v1.8 §七）写"`core/parser.py`：`pd.read_excel(path,
engine='openpyxl')` 显式指定" —— 那要改被封印的文件，与铁律 1 直接冲突。

**解法**：`parser` 只多了一个 `**read_excel_kwargs` 透传扩展点，真正的引擎
决策在 `core/excel_io.py`。封印的 sha256 没变，铁律 1 没破。细则见
AGENTS.md §27d。

---

## 八、AI 模块

| 文件 | 状态 |
|---|---|
| `core/ai/model_downloader.py` | ✅ 实装：GGUF 从网盘下到 `models/`，续传 + sha256 + 体积底线 |
| `core/ai/model_registry.py` | ✅ v1.9 实装：读远端清单 → 分组 → 内存闸门 → 勾选计划 → 装/未装/待更新 |
| `core/ai/local_assistant.py` | 占位，**不实现推理** |
| `core/ai/cloud_adapter.py` | 占位，不实现 |

- 设置页 AI 区域：模型列表 + 下载进度 + 删除模型
- 模型落盘：`%LOCALAPPDATA%\SGMS\models\<名字>\<文件名>`
- `installed_models()` 的判据是"目录里有一个**非空**的 `.gguf" ——
  下载中途断电不会让设置页显示一个装好的假模型
- **`core/ai/` 零 HTTP import**，没有为模型下载放宽（下载走 `core/updater`
  那套 `urllib.request`）
- 不引入 `torch` / `transformers` 等依赖

> ★ **v1.8 只做到"把模型下载下来 + 认出来"，还没有接推理引擎。**
> 下完之后点「评估」仍然显示「模型已加载但未配置推理引擎」——
> 这是**诚实的状态说明**，不是故障。

### 8.1 模型中心（v1.9）

设置页「本地模型」那一行的**第一个**按钮是「模型中心」
（`ui/model_center_dialog.open_model_center(parent, *, on_installed=None)`）。

**数据源**：`core/ai/model_registry.GITEE_RAW_MODELS` =
`https://gitee.com/wuhaotiansystem/transcript-lens/raw/master/update/ai_models.json`
（仓库里 `update/ai_models.json` 就是它的模板；改清单要同时改仓库这份）。
清单形状：`{"schema": 1, "models": [ {id, name, group, size, sha256, url,
minRamGb, defaultCheck, …} ]}`。

| 环节 | 函数 | 判据 |
|---|---|---|
| 取清单 | `fetch_model_list(timeout=…)` | 走 `core.updater._get_json`（**本模块零 HTTP import**） |
| 解析 | `parse_model_list(payload)` | 逐条容错，坏字段收集成**中文警告**返回（`(models, warnings)`） |
| 合并本地 | `merged_with_local(models, dest_dir=None)` | **磁盘上有非空文件优先于账本**，状态为 `已装` / `未装` / `待更新` |
| 内存闸门 | `local_ram_gb()` / `check_memory(need_gb)` | 用 `GlobalMemoryStatusEx`；`need_gb <= 0` = 清单没声明 → 放行 |
| 默认勾选 | `default_checked(model)` | `defaultCheck=true` **且** 本机内存 ≥ `minRamGb` 才默认勾 |
| 下载计划 | `build_choices` / `group_choices` / `describe_download_plan` | 分组默认 `推荐`，本机已有的归 `本机已有` |

**落盘**：`installed_file(dest_dir=None)` = `default_models_dir()/installed.json`
（即 `%LOCALAPPDATA%\SGMS\models\installed.json`，schema 1），
`load_installed` / `save_installed` / `record_installed` / `forget_installed` 四个出口。

★ **`minRamGb` 写错不许静默放行**（v1.9 修）：`_memory_gb()` 认得出
`8` / `"8"` / `"8GB"` / `"8 g"` / `"8吉字节"`；写了但读不懂 → 内存按 0 处理
**并带一句中文警告**（"这条不会被内存拦住，请自己确认机器能不能跑"）。
理由：`check_memory` 对 `need <= 0` 是放行，两件事叠在一起会让 4GB 机器
把 3B 模型判成"够跑"。

**界面行为（`ui/model_center_dialog.py`）**：

| 规则 | 判据 |
|---|---|
| 分组显示 | `QTreeWidget`，`COLUMNS = ("名称","大小","状态")`，推荐组在前 |
| 内存不够的模型 | 复选框留着但**整行不可选**（`flags` 里**没有** `ItemIsEnabled`），不是悄悄隐藏 |
| **绝不自动下载** | 打开清单只读不写；下载必须用户点「下载选中」（延续 §21c） |
| 逐个下载 | 复用 `core.updater` 的下载器（续传 + sha256），**不重写** |
| 校验 | 先比 `size`（容差 `SIZE_TOLERANCE = 0.01`，下限 4096 字节）再比 `sha256`，**都对才写 `installed.json`** |
| 失败处理 | 自动重试 1 次 → 仍失败则**该行标红** + 给「复制链接到浏览器下载」按钮 |
| 线程 | 取清单与下载都走 `ui.workers.run_async`（§5b） |
| 装完回调 | `downloadFinished = Signal(list)` → 设置页 `_on_models_installed(ids)` 刷新模型列表 |

---

## 九、奖学金测算

### 9.1 公式（Owner 定死，不许改）

```
最终成绩 = 智育加权（必修＋限选）× 0.7 + 德育分 × 0.3
```

- 智育加权由 `calculator` 从学年必修与限选课程计算。
- 德育分为 0–100 分，保留原表小数，支持手工录入和批量导入。

### 9.2 数据组织

- 导入成绩表时**人工输入班级号**（非空，字母数字或短横线）
- 奖学金排名按班级与学年分组，学年为大一、大二、大三、大四。成绩、德育分和名额都按此归属保存。
- 智育可直接导入完整学年表，也可在上、下半学年数据齐备后按课程学分加权。仅导入单学期时可录入该学年德育分。
- 学生唯一键为学号。旧版班级快照保留，学年测算使用按年确认的成绩。

### 9.3 名额与特等

- 每班每学年独立配置一、二、三等奖名额，存 `class_{班级号}_y{1-4}_quota.json.enc`。
- **特等奖**：最终成绩进前 X 名 **且** 每门科目原始成绩 ≥ 90 分；
  不占一/二/三等名额；默认不叠加（设置页可选允许叠加）
- 特等校验遍历 `parser` 返回的 `courses` 列表，逐门判 `score >= 90`

### 9.4 输出

结果表：排名 | 姓名 | 学号 | 智育分 | 德育分 | 最终成绩 | 奖项 | 备注；
着色一等金、二等银、三等铜、特等紫；底部统计总人数/参测人数/各奖项实际与名额；
[导出结果] → Excel。

> ⚠️ 已知限制：**分数 > 100** 会被静默排除出加权分母但仍在 `course_scores` 里。
> 见第十七节。

---

## 十、界面规格

### 10.1 窗口

- 无边框：`FramelessWindowHint` + `WA_TranslucentBackground`
- 主容器 `QFrame`：圆角 12px + `QGraphicsDropShadowEffect`（`blurRadius=15`）
- 自定义标题栏：关闭 / 最小化 + 拖拽
- 全局字体：`Microsoft YaHei UI, 10`

四条硬约束（无边框窗口踩过的坑）见 AGENTS.md §4e；阴影挂整窗每次切页约
+40ms，见 §4j。

### 10.2 启动流程

```
启动 → 验证 session token
   ├─ 有效 → MainWindow + StartupIntro 覆盖层 → 主界面
   └─ 无效 → LoginWindow + LoginIntro 覆盖层 → 登录成功 → 登录窗淡出 → MainWindow + StartupIntro → 主界面
```

- **覆盖层动画（`ui/startup_intro.py`）**：开屏改由工作台或登录窗之上的覆盖层绘制，底层是已经显示的真实窗口。`StartupIntro` 以侧栏 34×34 品牌图标为唯一落点（`window.intro_anchor is window.brand_icon`），一叶入水、落锤定音、Logo 归位；`LoginIntro` 以晨光由左向右揭开登录表单。
- **时长与跳过**：`StartupIntro.duration_ms = 4250`、`LoginIntro.duration_ms = 1450`；点击或 Esc / Space / Enter 立即调用 `skip_to_end()`，另有 `duration_ms + 750ms` 兜底定时器。结束或异常都发 `finished` 并 `deleteLater`；绘制异常写 `intro` / `login_intro` 日志并直接收尾，不阻断启动。
- **外观开关**：`AppearancePrefs.startup_animation`（`ui_state.ini` 的 `appearance/startup_animation`，默认 `True`）。关闭后 `AppFlow.greet_then_main()` 直接显示工作台、`LoginWindow.run()` 跳过 `LoginIntro`；设置页「外观与动效」卡片的「开屏动画（登录页与工作台，点击可跳过）」可即时切换并持久化（`ui/pages/settings_page.py` 的 `_intro_box`），偏好按数据根隔离（`load_appearance_prefs(root)`）。
- **子页与表单转场**：`ui.anim.reveal_page()` 为同步切换的登录/注册页、智育/奖学金标签与学生详情进出提供 `_PageCover` 柔光幕布（支持点击原点水波 `origin` 与反向 `reverse`），全程零 `QGraphicsOpacityEffect`；主窗切页仍走 `StackSwitcher`。
- **旧模块保留**：`ui/splash.py` 的 `SplashScreen` 与 `ui/welcome.py` 的 `WelcomeWindow` 保留为独立组件（材质与称号回归仍在用），不在 `AppFlow` 启动链路中。`ui/welcome.py` 的 `HOLD_MS = 1500`、问候时段（**05:00-11:59 早上好 / 12:00-17:59 下午好 / 18:00-04:59 晚上好**）与 `"{时段}，{用户名}"` 文案仍是该独立组件的文档定义值（AGENTS.md §25c）。

★ **次序有讲究，两步都不许挪到开屏后面**（AGENTS.md §26g）：
`run_pending_update()` → `run_startup_migration()` → `flow.start()`。
"先换程序、再迁数据"这个次序是确定的。

Windows 分发版在启动动画前检查内置依赖和数据目录。可选 AI 组件在进入主界面后检查，
缺项时仅显示一次可关闭的安装提示。用户可随时从模型中心配置本地 AI。

### 10.3 切页

- `QStackedWidget` + 纯 `QPainter` 双快照叠化过渡（v2.2.x 阶段 4 起，`ui/anim.py`）：
  `SWITCH_DURATION_MS = 200`（`OutCubic`，旧页反向位移 ≤4px、新页进入位移 ≤12px，
  位移与叠化**只绘在 `_PageCover` 覆盖层上**，目标页 `setCurrentIndex` 后保持最终几何原地绘制）；
  关闭「启用轻呼吸动效」（`not is_breathing_enabled()`）时走极简无位移瞬切。
  **验收门槛**：① 页面切换准备与首帧快照采集开销 ≤50ms；② 单次切页总耗时（含 200ms 动画）
  ≤260ms；③ 保留 `LOCK_TIMEOUT_MS = 1500` 看门狗落位与防连点锁，严禁提前解锁规避指标。
  **冷/热切页实测（任务 #168，2026-12-30）**：150% DPI 离屏、1280×820、空工作台、每轮独立进程；
  首次冷切模型中心准备 182.2~237.7ms、总耗时 ≤254.0ms；热切与轻量页（返回工作台）准备
  20.1~75.9ms、总耗时 ≤225.9ms。② 单次切页总耗时 ≤260ms 在全部样本满足；① 准备与首帧快照采集
  ≤50ms 仅在部分热切/轻量页样本满足，首次冷切模型中心超过门槛（尚未全部达标），需负责人拍板
  首切口径或另立优化项，完整条件与数据见 §32.12。
  （2.0.2 时代的 `~137ms` / `≤165ms` 记录见 §32.4，已被阶段 4 的 200ms 视觉时长口径取代，见 §32.12。）
- 切页锁 + **看门狗 1500ms** 强制作废（`LOCK_TIMEOUT_MS`），
  看门狗必须把页面**落到位**，不是只解锁
- ★ **切页抖动正解是 `_PageCover` 幕布**，**不给页面挂透明度效果** ——
  `QGraphicsOpacityEffect` 会缓存源 pixmap，导致整页空白（AGENTS.md §4b / §17）

### 10.4 各页要点

| 页面 | 要点 |
|---|---|
| 智育分析 | 班级号输入 + [导入成绩表] + 学期下拉（8 学期）+ 互斥三档筛选 |
| 侧写辅导 | 左侧搜索框（实时过滤）+ 列表，右侧侧写卡片；意愿索引 = **学号** |
| 成长档案 | 学期时间轴 + 趋势 Δ + 定型/可救分区；数据来自 `core/archival.py` |
| 奖学金 | 见第九节 |
| 设置 | 邮箱找回 / AI 助手 / 更新 / 修改密码 |
| 个人中心 | 当前账号、切换账号、修改密码（需库密钥 + 验旧密码） |

搜索用 `findItems` + `MatchContains`。

**界面上"这个学生是谁"一律用学号做键**（`ui.intentions.student_key`、
`ui.flags.build_flags_by_index`），见 AGENTS.md §9。

---

## 十一、数据落盘与加密

### 11.1 目录

```
C:\Users\<系统用户>\AppData\Local\SGMS\
├── users.json                 账号索引（用户名、校验值；没有明文密码）
├── app.salt                   应用级密钥盐 ★ 别删，删了意愿/班级/档案全打不开
├── u_<uid 前 8 位>\
│   ├── grades.enc             加密后的成绩库
│   ├── tags.json.enc          发展意愿标签
│   ├── archive.json.enc       成长档案（学期时间轴）
│   ├── class_XX-1.json.enc    班级成绩快照
│   └── ...                    德育分、名额、AI 设置等
├── backup_exe\                更新时自动备份的旧程序
├── models\                    本地 AI 模型
└── backup_v{旧版本}_{时间戳}\  数据迁移前的完整备份
```

### 11.2 两条硬约束

1. **exe 与 AppData 物理分离** —— exe 放桌面或任意目录，打包时不可能夹带用户数据
2. **每个用户的密钥由其密码 PBKDF2 派生** —— 同一台电脑上用户 A 解不开用户 B 的库

### 11.3 仓库里永远不出现

`data/`、`*.db`、`*.enc`、`*.xlsx`（除 `tests/fixtures/fake_*.xlsx`）、
`.key`、真实激活码明文、**真实成绩**。仓库是**公开 + MIT** 的，这是硬约束。
打包与 commit 前跑白名单自检，命中任一即 abort 并报警。

`backup_exe\` 和 `models\` **在数据目录里、不在程序目录里**：程序可能装在
`C:\Program Files\`（普通用户写不进去），而 AI 模型有 1~3GB。

---

## 十二、数据迁移与版本保护

### 12.1 三个版本比较分支

| 情况 | 程序会做什么 |
|---|---|
| 数据版本**比程序旧** | 弹窗"检测到旧版数据 (v1.0)，是否迁移？" |
| 数据版本**和程序一致** | 什么都不弹，直接进主界面 |
| 数据版本**比程序新** | 弹窗"请先更新程序"，**绝不动用户数据** |

### 12.2 迁移流程

1. **先备份不可再生的数据**到 `backup_v{旧版本}_{时间戳}\`（`core/migrator.backup_vault()`）；
   数据目录不可写时使用持久备用位置，详见第二十九节
2. 再迁移 —— 链在 `core/migrator._STEPS`：
   `("1.0","1.6") → ("1.6","1.7") → ("1.7","1.8")`，
   每一跳**只写版本标记**，成绩/意愿/档案一个字节都不动
3. 告诉用户备份放在哪，建议重启
4. **失败自动回滚**（只回滚 `users.json` —— 整个迁移过程只改过这一个文件）

**备份失败就拒绝迁移**，绝不"先改了再说"。

### 12.3 版本标记的两个键

写盘时**两个键都写、值永远相同**，读取时哪个有值认哪个：

- `__vault_version__`（旧 charter 8.1 写的键名）
- `vault_version`（任务书写的键名）

理由：两边都是权威文档、说的不是一回事，**让实现去猜哪边赢的风险是"某次真
迁移把标记写到一个启动检测读不到的键上"** —— 而那正是版本保护唯一要防的事。
唯一写入点是 `core.version.stamp_vault_version()`，自检里有一条断言两键相等。

**没有版本标记的老库按 `v1.0` 算**（`DEFAULT_VAULT_VERSION`）。

### 12.4 约束

- 迁移前必须备份；备份默认放在数据目录**里面**，所以扫描数据目录时必须
  **排除 `backup_*` 本身**
- 版本降级（用新版 exe 开过旧库，再用旧版 exe 打开）→ 弹窗提示不兼容
- ★ 升版本号必须**同时补迁移链一跳**（哪怕空函数），否则老用户启动直接报
  `MigrationError: 没有从 v1.8 升级的路径`

**三层保护**：① 版本标记 → ② 迁移前强制备份 → ③ 失败自动回滚。

---

## 十三、导入解析规则

1. **三级提取**：正则抠 `学分\s*(\d+\.?\d*)` 与 `(必修|限选|选修|任选)`
   → 独立的权重行 → 都失败则标红进人工弹窗
2. **人工回显弹窗是强制环节，不能 skip**
3. **列数一致性校验**：某行成绩列数 < 课程列数 → **整行标红不参与计算**，
   弹窗提示"第 X 行可能错位"。**禁止静默吞行。**
4. **文本型数字强转 float**：`"85.000000"` → `85.0`；转不了 → 视为异常标黄
5. **校验锚点**：若表里有"所得学分"列，程序算出的总学分与锚点差 > 0.5
   → 弹窗警告

### 13.6 ★ 表格干扰的三类过滤（v1.9 新增，`core/parser.py`）

教务导出的成绩表里有一堆**不是学生成绩**的东西，以前会被当课程列或当学生吃进去。
现在 `parse_dataframe()` 有四个判据（都在 `core/parser.py`）：

| 干扰 | 判据 | 后果 |
|---|---|---|
| **统计列**（"不及格门数"/"平均分"/"总分"/"所得学分"/"平均学分绩"/"平均学分绩点"/"排名"） | `is_stat_header(header)` 查 `STAT_HEADER_KEYWORDS` | 该列**不算课程列**，也不参与"列数错位"判据；列号记进 `ParseResult.stat_columns` |
| **末尾汇总行**（"37人"/"470"/"不及格"/"18"…） | 先过 `SUMMARY_ROW_KEYWORDS` + `_SUMMARY_COUNT_RE`（`\d+\s*人`），再看姓名列 | 整行跳过，理由记进 `ParseResult.skipped_rows`，**不弹错位窗** |
| **合并单元格大标题** | `_row_is_title_like(row)`：只有首格有字、其余全空 | **不吃表头扫描预算**，直接跳过 |
| **半截行** | 学号/姓名全空、或成绩列数 < 课程列数 | 按原 §13.3 处理（整行标红、不参与计算） |

**每一处跳过都留一条中文 warning**（写进 `ParseResult.warnings`），
所以"这行为什么没了"永远能查到。测试见 `tests/test_parser_filters.py`（49 用例）。

> ★ **这是 `core/parser.py` 唯一一次解冻**（铁律 1 封的是 sha256）。
> 新哈希 `14ab62ab2b6fdcdd6cff6c59427263f940c0cbee6c02691b80788a4cde31e450`，
> 已同步进 `main.FROZEN_FILE_SHA256`（`main.py` 里那条注释写明"v1.9 解冻记录，
> 唯一一次，只动 parser.py"）。**下次再动就必须再走一遍这条路。**

**成绩处理规则（不变）**：

- 补考**不覆盖**原成绩
- 同名课出现两次（非补考）→ **取成绩高那次**，学分用那次的，不叠加不平均
- 空单元格 / `-` / `/` / `未选` / 纯空格 = **未选跳过**
- 数字 `0` = **缺考，必须计入加权**
- 学期合并：`[Σ(上成绩×上学分) + Σ(下成绩×下学分)] / [Σ上学分 + Σ下学分]`，
  **禁止**对两个学期的均分再取平均

**谈话提纲三段式**（本地模板，不调 AI 也能出）：
`【事实】` → `【行动】` → `【对标意愿=…】`。
调云端时 payload 只允许：`S 编号 + 均分 + 课程学分 + 分数区间 + 意愿标签`，
**禁止姓名、真学号、身份证**（`_network_policy_report()` 里有脱敏出口检查）。

---

## 十四、已关闭的业务规则（Owner 定死，不再讨论）

| 规则 | 最终决策 |
|---|---|
| 发展意愿标签 | 辅导员在 UI 手动勾选（保研/考研/就业/考公/留学/未定），存本地加密库；**v1 不做学生端、不做扫码** |
| 默认计算口径 | 只有三档，见第 1.2 节 |
| 纵向累计 | 按"学号 + 学期标签"**append**，支持大一到大四任意次追加 |
| 数据目录 | `C:\Users\<系统用户>\AppData\Local\SGMS\` |
| 分发形态 | 绿色 exe，**不写注册表、不装 C 盘** |
| 仓库 | `wuhaotiansystem/transcript-lens`，分支 **`master`**（**不要改成 main**） |
| 合并时 | 同名取高 |
| 补考 | 不覆盖原成绩 |
| **不做** | Web、服务端、多人在线协同、第三方登录（微信/QQ）、4.0 GPA 换算（保留接口）、图表可视化（v2） |

> ⚠️ 旧 v1.3 Spec 第 2 章还有一条"初始激活码 `SGMS-1ABCD-2026`，
> 换码只锁导入不清库" —— **整套激活码系统已在 v1.8.1 删除**，这一条作废。
> 见第十六节。

---

## 十五、仓库与提交约定

- 仓库：`https://gitee.com/wuhaotiansystem/transcript-lens.git`，**公开 + MIT**
- 分支：`master`（Gitee 初始化默认值，**不要改成 main**，避免和远程不同源）
- **单主干开发**：所有人只在 `master` 上 commit，不建 `develop`、不建 `feature/*`。
  需要存档时打 tag
- commit message 格式：`<模块>: <做了什么>`
  （例：`core: 实现加权计算器与三口径切换` / `ui: 完成导入页学期归属选择` /
  `docs: 更新规格说明`）
- **每次 commit 前必须跑一遍白名单校验**（见第 11.3 节）
- `dist/` `build/` `*.spec` `*.exe` 都在 `.gitignore` 里，**绝不 `git add`**
  （`build_exe.ps1` 最后一步会显式检查这一点）

### 现行 exe 产物

| 目标 | 路径 | 大小量级 | 给谁 |
|---|---|---|---|
| release（单文件） | `dist\transcript-lens.exe`、`release\朝夕工作台-2.2.0.exe` | 168,799,506 字节 | 直接运行或手工替换 |
| release（安装向导） | `release\朝夕工作台-2.2.0-安装向导.exe` | 169,644,043 字节 | 首次安装或覆盖升级 |
| debug | `dist\transcript-lens-debug\` | ~680MB | 自己排查用（带控制台） |

---

## 十六、版本演进史

| 版本 | 做了什么 | 当时的坑 / 备注 |
|---|---|---|
| v1.3 | 锁定技术规格；core 逻辑层 + tkinter 界面 | 仓库里还有 tkinter 时代的文件（已全删） |
| v1.6 | 成长档案 + 奖学金测算实装；修切页抖动；AI 骨架；**联网红线改"有条件放行"**；导入加学期下拉；类别独立行为门 | 切页 500→180ms、启动 6681→3055ms；表头统一 |
| — | 修欢迎页淡出回调销毁窗口导致的**静默崩溃 0xC0000409** | 必须 `QTimer.singleShot(0, window, on_done)` 延后一拍 |
| — | 界面文案去掉 Markdown 记号 | `QLabel` 是纯文本，`**` 会原样显示 |
| v1.7 | 更新检查（`urllib.request` 只读 Gitee）+ 数据迁移与版本保护；QLabel 文案铁律；UI 层拦 >100 分 | 加 `core/version.py` / `core/updater.py` / `core/migrator.py` |
| v1.8 | 自动更新器实装（可下载可替换，**但绝不自动**）+ 版本号全局同步 + Excel 老格式修复 + AI 模型下载器骨架 | 修掉三处硬编码 `"v1.0"` |
| v1.8.1 | **删除整套激活码系统**（提交 `9fea15f`） | 见下 |
| v1.8.2 | 5 份开发文档合并成**这一份总纲** + 「文档唯一真源」自检闸门（提交 `e2d7edd`） | 30 套件 runner 全绿；`docs/` 白名单机制生效 |
| v1.9 | 解析器表格干扰修复（`core/parser.py` 唯一一次解冻）+ 德育分批量导入 + AI 模型中心 + 更新器改走 `update/manifest.json` | 未发版；两段开发指令见 §二十二 |

### 16.1 激活码系统为什么删、删了什么

注册 → 登录 → 忘记密码是**唯一**的准入路径，**登录之后全部功能直接可用**。
激活码这一层不再承担任何职责：它锁的东西（导入）本来就是登录之后才可能做的
动作；成本（发码、回显、年度过期、年份比对、码表维护）全由 Owner 承担，
收益是零；用户还多一步"输码"，而**码在天上、程序在本地**，忘带就进不去。

**删掉的东西**：`core/activation.py`（675 行）、`config/activation.example.json`、
设置页的激活码卡片（`_do_activate()` / `_refresh_activation()`）、
`ui/main_window.py` 顶栏的"已激活"小圆点、`main.CHECK_MODULES` 里的
`core.activation`，以及四处注释/文档字符串里的"激活码"措辞。

★ **一个关键勘察结论：它其实没有真的拦住任何东西。**
动手前先查"谁在调用闸门"，结果是 `is_import_allowed` / `require_import` /
`is_gated` 在整个仓库里**零调用点**，`analysis_page._do_import()` 从头到尾
没问过激活状态。所以删除它**不会解锁任何东西**（本来就畅通），
对现有用户是**零行为变化**。

### 16.2 现在还有哪些"门"（只有三个）

| 门 | 什么时候出现 | 作用范围 |
|---|---|---|
| **注册** | 首次使用 | 必须填邮箱并验证（6 位验证码 / 10 分钟 / 最多 5 次 / 60 秒冷却） |
| **登录** | 每次启动（勾了"记住我"则 7 天内免密） | 解开本用户的库密钥 |
| **忘记密码** | 用户主动点 | 用**注册时生成**的 24 位找回码解出库密钥、设新密码 |

**加第四种准入机制之前先问 Owner。**

### 16.3 老机器上残留的 `activation.enc`

`%LOCALAPPDATA%\SGMS\activation.enc` 可能还在老用户机器上。**它是惰性的**
（新版本里没有任何一行代码读它、写它、删它），**我们刻意不删它** ——
删用户数据目录里的文件必须是用户主动的动作，写一段"启动时顺手删掉"是把一条
本来无害的遗留变成一个有风险的自动行为（路径解析错一次就是删错文件）。

### 16.4 不许复活：判据

`main._removed_gate_report()`，三层：

| 层 | 判据 |
|---|---|
| 文件层 | `core/activation.py` 与 `config/activation.example.json` **必须不存在** |
| 源码层 | `core/` `ui/` `ai/` 的 `.py` 里标识符不许含 `activation` / `activate` / `active_version` / `activated_year` 词根；字符串字面量不许出现"激活" |
| 接线层 | `CHECK_MODULES` 里不许再列出名字含 `activation` 的模块 |

**运行时**（`%TEMP%\tl_qt_drive.py`）：遍历主窗与登录窗的全部控件文字、输入框
占位符、气泡，出现"激活"二字即判失败 —— 静态自检只能证明"源码里没引用"，
证明不了"界面上真的不再向用户要码"。

★ **为什么用 `ast` 而不是 grep `activ`**：`book.active`（openpyxl）就在界面代码
里，一刀切搜字符串必然误报，**误报的闸门最后一定会被人关掉**。判据只认两类
东西：**AST 里的标识符**（注释根本不在 AST 里）和**非文档字符串的字面量**。
文档字符串里提到"激活"**不算违规**（那是该留下的历史记录）。

★ **词根是子串匹配，所以另配了一份"整名"白名单**：
`main._QT_API_IDENTIFIER_ALLOWLIST` 精确豁免 `QWidget.activateWindow()`
（Qt 公开 API，`ui/chat_dialog.open_chat` 用它把非模态窗口提到前台）——
`"activate" in "activatewindow"` 会命中它，正是上面说的那类误报。
★ 豁免的是**整名**、词根表一个字没删：`activate_window()` 照样 FAIL。
实测（v1.9 收尾）：注入 `_activation_probe = 1` → FAIL 并指名
`ui\chat_dialog.py:883`；注入 `def activate_window()` → FAIL 并指名
`ui\chat_dialog.py:885`；两次都按字节还原、sha256 与原始一致，闸门重新全绿。

### 16.5 ⚠️ 提交号 vs 程序版本号

提交前缀（`feat(v1.8.1)` / `docs(v1.8.2)` / `feat(v1.9)`）是**开发批次**的编号，
`CURRENT_VERSION` 是**程序**版本 —— 两者不是一回事，**但发版时必须让它们对上**。
两次不一致都记在案：

* 删激活码那批标的是 **v1.8.1**，当时 `CURRENT_VERSION` 仍是 `"1.8"` ——
  数据格式没变，升它会让所有 v1.8 用户的库凭空变成"比程序旧"、多弹一次
  没有必要的迁移提示，所以当时**刻意不升**；
* **2026-10-10 正式按 `v1.8.1` 发版**（提交 `e3b6e75`，标签 `1.8.1`）：
  `CURRENT_VERSION = "1.8.1"`。理由是**发版需要** ——
  `core.updater.is_newer(清单版本, CURRENT_VERSION)` 决定要不要提示更新，
  **清单里的版本号必须大于用户手上的版本号**，否则更新提示永远不出现。

★ 所以这次升版本号**不是**数据结构变化，迁移链里补的是
`("1.8", "1.8.1", _lift_1_8_to_1_8_1)` 这样一跳空迁移（`return data`）。
规矩仍是 AGENTS.md §23b：**每升一次 `CURRENT_VERSION`，`_STEPS` 就要多一跳**，
哪怕什么都没改。判据现在落在**仓库内**（`%TEMP%` 会被系统清理，靠不住）：
`tests/test_version_migration.py` 遍历 `known_data_versions()`，
任何一个旧版本迁不过来（断档 → `MigrationError`）就直接红。

### 16.6 ★ 2026-10-27 升到 v1.9（第二阶段）

v1.9 第二阶段补完**模型中心增强**（负载指示 / 卸载 / 复制链接）、
**AI 推理引擎**（`core/ai/inference.py`，llama-cpp-python 可选依赖、懒加载）、
**档案合并与成绩覆盖机制**（`core/database.py`）三件事，并按"发版需要"把
`CURRENT_VERSION` 从 `"1.8.1"` 抬到 `"1.9"` —— 改动只有两处：
`core/version.py` 的那一行，和 `core/migrator.py` 的 `_STEPS` 补一跳
`("1.8.1", "1.9", _lift_1_8_1_to_1_9)`。

★ 照旧是**空迁移**（`return data`）：v1.9 新增的两个加密载荷
（`grade_history.json.enc`、`student_profiles.json.enc`）都是**新建文件** ——
老库打开时读到"没有这个文件"就当成空，已有数据一个字节都不动；
`archive.json.enc` 的格式一个字没改，覆盖策略只决定**新导入**怎么写。

判据：`known_data_versions()` = `('1.0','1.6','1.7','1.8','1.8.1','1.9')`；
`--selfcheck` 的版本源闸门报「程序版本号对得上 v1.9（3 处：
`login_window.APP_VERSION` / `SplashScreen(version=)` / `account_page` 的"版本"）」。

---

## 十七、已知限制（记录在案，不是待办）

| # | 限制 | 为什么现在不修 |
|---|---|---|
| 1 | `parser` 把「专业选修」归到**限选** | 历史遗留，改动会动封板的 `parser`；行为门只保证"选修不归入限选"这条底线 |
| 2 | **分数 > 100** 会被静默排除出加权分母，但仍在 `course_scores` 里；特等判定用 `score is not None`，所以 101 分的笔误会**达标** | 修它要改 `calculator.py`（铁律 1 封板）。UI 层已有一道拦截，但数据层没修 |
| 3 | 欢迎页 1.5s 是**文档定义值**，不是性能结论 | 要动先问，不要凭手感调 |
| 4 | AI 本地模型推理与云端适配 | 本地 `llama-cpp-python` 推理后端已在 v1.9.5+ 接入，支持一键安装或跳过；云端大模型适配器仍保留骨架 |
| 5 | 云端大模型是**骨架**，未实装 | 同上 |
| 6 | 4.0 GPA 换算已实装（v1.9.7+） | 设置页提供六套预设与最多十套自定义分档/线性方案，详见个人中心与侧写页联动 |
| 7 | `/releases/latest` 在仓库没有发行版时返回 **404** | **不是故障**，是 Gitee 的正常行为；程序会照实说 |

---

## 十八、测试与闸门清单

### 18.1 `--selfcheck` 的 11 条闸门（`main.py`）

| 闸门函数 | 管什么 |
|---|---|
| `_credential_leak_report()` | 邮件授权码绝不进仓库 |
| `_frozen_files_report()` | 铁律 1 封印：4 个文件的 sha256 |
| `_removed_gate_report()` | 激活码系统不许复活（三层） |
| `_version_source_report()` | 版本号唯一真源（`ui/` 无字面量 + 行为读值） |
| `_excel_engine_report()` | Excel 引擎可用 + `xlrd>=2.0.1` + 文案不含 pip 指令 |
| `_apply_mechanism_report()` | 启动替换机制（下载只用 stdlib、失败不损坏已有文件） |
| `_network_policy_report()` | 联网红线 5 组检查 + 脱敏出口 |
| `_category_policy_report()` | 必修/限选/选修三类别独立（行为门） |
| `_version_migration_report()` | 版本标记（两键相等）+ 备份可用性 |
| `_docs_gate_report()` | **本文档唯一真源**：`docs/` 白名单 + 无死链接 + `AGENTS.md` 指向本文 |
| `_error_report_gate_report()` | **v1.9.3 补充**：错误弹窗复制报告（traceback / 日志路径 / 截断） |

跑法：`python main.py --selfcheck`；另有 `--bootcheck`（真实启动流程，
退出码本身就是断言）。

另外 `CHECK_MODULES`（`main.py:78`）在自检里逐个 `import` 一遍
（**v1.9 起 38 个模块**，新增 `ui.moral_import_dialog` / `ui.model_center_dialog` /
`core.import_workers` / `core.ai.model_registry`）—— 加新模块要顺手加进去。

### 18.2 回归套件

**pytest**（`python -m pytest tests/ -q`，runner 的第 1 个套件就是它）：

| 文件 | 管什么 | 用例 |
|---|---|---|
| `tests/test_calc.py` | 加权口径（**被封板的那个**） | 8 |
| `tests/test_parser_filters.py` | v1.9 三类表格干扰过滤 | 49 |
| `tests/test_import.py` | 批量导入德育分（校验四规则 / CSV / 落库） | 40 |
| `tests/test_model_registry.py` | 模型清单解析 / 内存闸门 / 装没装 / 勾选 | 109 |
| `tests/test_manifest.py` | `update/manifest.json` 优先 + 退回旧路线 + **仓库那份清单不许半填** + `app.parts` | 58 |
| `tests/test_updater_parts.py` | **分片下载与拼接**（逐片校验 / 顺序 / 整体校验 / 取消与续传，只打本机 http.server） | 15 |
| `tests/test_version_migration.py` | **版本链无断档**（§23b：升版本号必须补一跳）+ 迁移记账 | 19 |
| `tests/test_error_report.py` | **错误信息一键复制**：报告要素 / 超长截断 / Critical 弹窗长按钮 / 点完不关窗 / 未捕获异常钩子 | 9 |

（v1.9.3 全量实测 **887 passed**。加 `test_version_migration.py` 的原因见下。）

★ **`tests/test_version_migration.py` 是 2026-10-10 补的**：以前"升版本号要补迁移跳"
这条只有 `%TEMP%` 里的开发套件守着，而 **`%TEMP%` 会被系统清理** ——
那天实测 `tl_migrate_test.py`（连同 `tl_docs_gate_test.py` / `tl_noact_gate_test.py` /
`tl_category_gate_test.py` 等一批）已经**不见了**，`python %TEMP%\tl_migrate_test.py`
直接 `[Errno 2] No such file or directory`。
**规则落在仓库里才守得住**，所以把版本链的判据搬进了 pytest。

runner 是 `%TEMP%\tl_run_all.ps1`（**不在仓库里**，是本机开发工具；**v1.9 起 31 个套件**）。
⚠️ **2026-10-10 起它已经不完整**：套件文件被系统清理掉了一大半，
`tl_run_all.ps1` 自己还在但跑不起来 —— 所以**发版时的验证以仓库内为准**：
`python -m pytest tests/ -q` + `python main.py --selfcheck` + `--bootcheck`
+ `build_exe.ps1`（打包后自动跑这两个）。下面这段是它完整时的覆盖范围，留作记录：
覆盖四类：源码闸门（selfcheck / bootcheck）、策略闸门
（`tl_category_gate_test.py` / `tl_updater_gate_test.py` / `tl_v18_gate_test.py` /
`tl_noact_gate_test.py` / `tl_docs_gate_test.py`）、链路测试（`tl_migrate_test.py` / `tl_updater_test.py` /
`tl_semester_test.py` / `tl_scholarship_test.py` / `tl_v16_test.py` /
`tl_v18_test.py` / `tl_recovery_test.py` / `tl_regflow_test.py` / `tl_flow_test.py` /
`tl_cli_test.py`）、**GUI 与真实行为探针**（`tl_qt_drive.py` /
`tl_apply_probe.py` 真的把生成的 bat 跑一遍 / `tl_download_probe.py` 起本地
HTTP 服务器验续传 / `tl_boot_test.py` 三种启动模式 / `tl_visual_new.py` 量像素）。

★ runner 给**每个套件**都加了 300 秒硬超时（超时 → `taskkill /T /F` 杀整棵
进程树、记 `exit=124`，已经打出来的部分输出照常计数）。起因是 2026/9/30 实测：
`tl_updater_test.py` 的 4e 漏还原一个模块级桩，4b 于是真的弹了个**没人点的
模态框**，整个套件**静默挂死 40 分钟、一个字都不输出**，把后面 23 个套件全堵住，
而 runner 自己完全没法发现这件事。**一条挂死的用例不该能拖住整套回归。**

★ 这条超时**本身被证明会触发**（v1.9 实测）：`%TEMP%\tl_timeout_probe.ps1` 用 runner
里同一套 .NET 启进程代码，把上限压到 3 秒、去跑一个 `time.sleep(20)` 的进程 →
`timeout=True exit=124 elapsed=3.7s`（真被杀掉，不是只写在注释里）。
另注一个**已定性的计时异常**：2026/10/8 那次 31 套件全绿时，`cover` 一行 elapsed
报成 **4635.8s** 而 `exit=0`、20 条断言全过，当天系统事件日志里没有任何睡眠/唤醒
（Kernel-Power 42/107，最近一次是 10/7 01:24）—— 判断为调度/计时异常，不是产品
卡住、也不是超时没生效；真超时一定同时满足 `exit=124` + 进程被 `taskkill`。

### 18.3 测试纪律

- 测试打印 `[PASS] 标签` / `[FAIL] 标签`
- **替换了模块级符号就必须还原**（`finally:` 里恢复成原对象）。漏还原的下场
  不是"报错"而是**挂死**：`settings_page` 的 `check_for_update` 桩留着
  "body 里有直链"那一版，点「检查更新」就会走更新向导、弹一个没人点的模态框。
  同类事故见 AGENTS.md §26g（`tl_v18_test.py` 第一版没注入假 `Popen`，
  真把生成的 `.bat` 跑起来了）
- GUI 套件自带 `faulthandler.dump_traceback_later(120, exit=True)` 看门狗：
  挂死时会自己打出**每条线程的调用栈**再退出，而不是静静躺着
- **闸门必须被证明会 FAIL**：往真文件里注入违规 → 看它报红 → **逐字节还原并
  核对 sha256**（`tl_v18_gate_test.py` / `tl_noact_gate_test.py` 就是干这个的）
- GUI 验证不能只断言控件存在，要**量像素**；鼠标交互要用 `QTest.mouseMove()`
  真动鼠标
- 跑全套 runner 期间**不得并行跑 GUI 工作**
- 重建 exe 前必须
  `Get-Process -Name 'transcript-lens*' | Stop-Process -Force; Start-Sleep -Seconds 3`
- ★ **断言剪贴板的用例会栽在机器状态上，不是栽在代码上**（v1.9 实测）：
  `tl_qt_drive.py` 的「一键复制进了剪贴板」某次报 `0 字符`，控制组实验证明是
  **explorer 的剪贴板链卡死** —— 那一刻连纯 ctypes 的 `OpenClipboard`（不含本项目
  一行代码）都返回 err=5、PowerShell 的 `Set-Clipboard` 也抛「所请求的剪贴板操作失败」。
  **判定顺序：先跑控制组，再怀疑代码**（`taskkill /f /im explorer.exe` + 重启 explorer
  立刻重跑，同一套件「全部通过」）。跑全套 runner 前重启一次 explorer 当预飞，
  能避开这个假红。`tl_qt_drive.py` 里那条断言现在自带**环境探针**：先测
  `OpenClipboard`，开不了就打印 `[SKIP]` 并换成一条**与剪贴板无关**的替身判据
  （正文够长、值得复制），**不把实质一起跳掉**；探针能双向证明（重启 explorer 后
  同一条断言立刻真跑起来并「全部通过」，2026/10/8 实测）。

---

## 十九、开工 / 收工检查表

### 开工前

- [ ] 读过本文（尤其第三节铁律、第四节联网红线）
- [ ] 要动的东西**没在封板清单里**（`calculator` / `parser` / `validator` / `tests`）
- [ ] 知道这次改动**属于哪一版**，要不要升 `CURRENT_VERSION` + 补迁移链一跳
- [ ] 涉及界面 → 先看 AGENTS.md §4（Qt 踩坑 4a-4m）；涉及联网 → §13 / §21

### 收工前

- [ ] `python main.py --selfcheck` 全绿（**尤其那 10 条策略闸门**）
- [ ] 改了闸门 → **证明它会 FAIL**（注入 → 报红 → 逐字节还原 + 核对 sha256）
- [ ] `%TEMP%\tl_run_all.ps1` 全绿
- [ ] `git status` 干净，`dist/` `build/` 没被 `git add`
- [ ] 改过 UI 文案 → 跑 `tl_label_lint.py`（界面不许出现 Markdown 记号）
- [ ] 改了版本号 → `core/migrator._STEPS` 补了一跳；本文第 0 节的"对应版本"同步
- [ ] 要发版 → 走 `docs/DISTRIBUTION.md` 的六步 SOP

---

## 二十、旧引用对照表

旧文档已删除。如果看到老注释、老 commit、老对话里引用它们，按下表找：

> ★ **代码注释和文档字符串里还留着 120 多处 `charter 8.3` 这类旧编号引用 —— 那是有意的。**
> 它们是"这条规则当年出自哪里"的出处记录，`main._docs_gate_report()` 只判**文件名/路径**，
> 不判 "charter" 这个词。**更不要去批量替换**：v1.6 的 `6.x` 一节里既有 AI 骨架接口
> （现在 §八）又有欢迎页停留时长（现在 §10.2），**同一个旧编号在不同文件里指向不同的
> 新章节**，机械换名必然改错意思。要查就照下面这张表。

| 旧引用 | 现在看本文哪一节 |
|---|---|
| "Spec 第 9 章 / 11 条致命红线" | §三 铁律 + §十三 导入解析规则 |
| "charter v1.3 §一 仓库约定" | §十五 |
| "charter v1.3 §二 / §十 Owner 定死" | §十四 |
| "charter v1.3 §五 数据隔离" | §十一 |
| "charter v1.3 §六 导入解析铁律" | §十三 |
| "charter v1.3 §七 谈话提纲" | §十三 末尾 |
| "charter v1.6 §一 / v1.7 §一 / v1.8 §一 课程分类" | §一 |
| "charter v1.6 §二 / v1.7 §二 / v1.8 §二 技术栈" | §二 |
| "charter v1.6 §三 / v1.7 §三 / v1.8 §三 铁律" | §三 |
| "charter v1.6 §四 / v1.7 §四 / v1.8 §四 联网红线" | §四 |
| "charter v1.6 §5.x / v1.7 §五 奖学金" | §九 |
| "charter v1.6 §6.x / v1.7 §六 UI 架构" | §十 |
| "charter v1.7 §七 更新检查" | §六 |
| "charter v1.7 §八 / v1.8 §五 版本与迁移" | §五 + §十二 |
| "charter v1.8 §六 自动更新" | §六 |
| "charter v1.8 §七 Excel" | §七 |
| "charter v1.8 §八 AI 模块" | §八 |
| "charter v1.8 §九 禁止事项" | §三 + §四 + §十四 |
| `ACTIVATION_REMOVAL.md` | §十六 的 16.1-16.5 |
| "任务书 2.1 / 2.3 / 3.2 / 4" | 任务书是外部输入，不是本文档；其中的 `xlrd<2.0`（任务书 3.2）**是错的**，见 §7.3 |

---

## 二十一、批量导入德育分（v1.9 新模块）

**读者**：要改导入、要加一列新字段的人。**先读这一节，别重新发明一遍。**

| 文件 | 干什么 |
|---|---|
| `core/import_workers.py`（757 行） | 全部逻辑：读表 → 校验 → 预览计划 → 落库 → 错误 CSV → 批次台账。**一行 Qt 都不 import** |
| `ui/moral_import_dialog.py` | 预览弹窗（`MoralImportPreviewDialog.confirm(plan, parent)`） |
| `ui/pages/scholarship_page.py` | 德育分卡片的「批量导入」按钮 + 进度条 + 完成弹窗 |

### 21.1 流程（三步，每一步都能中止）

```
「批量导入」→ QFileDialog（.xlsx / .xls / .csv）
  → [后台] plan_import(path, known_classes=…, default_class=self.current_class)
  → 预览弹窗：能导 N 行 · 失败 K 行 · 跳过 M 行 + 前 5 行 + 全部警告
  → 用户点「确认导入」才 [后台] apply_plan(store, username, plan, batch_id=…)
  → 状态行 + 弹窗：成功 N 行 / 跳过 M 行 / 失败 K 行
```

**为什么分两步**：`plan_import` 只读不写库，用户能在**任何数据进库之前**看到
"哪几行会被丢掉、为什么"。取消 = 一个字节都没写。

### 21.2 判据（改之前先看这张表）

| 项 | 值 / 判据 |
|---|---|
| 表头识别 | `detect_columns(df)` 扫前 `HEADER_SCAN_ROWS = 10` 行，**命中 ≥ `HEADER_MIN_HITS = 2` 个关键字**才算表头；找不到 → `ImportFormatError`（界面文案"这份表读不进来"） |
| 四类坏行 | ① 学号重复（**同批内**，理由写"第 N 行已经出现过"）② 姓名为空 ③ 分值不是数字（理由带原值，如 `德育分「优秀」不是数字`）④ **班级不在已建班级里** |
| 坏行后果 | 收进 `plan.failures`，**不中断整批**，其余行照常导入 |
| 分值范围 | 0–100 分，学年导入保留小数。品行诚信与素质测评表按基本分与加扣分小计复算后，核对原表合计。 |
| 错误清单 | `export/import_errors_<batch_id>.csv`（`utf-8-sig` 带 BOM，Excel 打开不乱码）；**一行错都没有就不建文件** |
| 成功行落库 | `scholarship.save_moral()`，键为 `sid:<学号>`，每班每学年一个加密文件。 |
| 批次台账 | `BATCH_FILE = "moral_batches.json.enc"` |
| 批次号 | `new_batch_id()`；`record_batch()` 追加进台账，`load_batches()` 读回 |
| 一次上限 | `MAX_BATCH_RECORDS = 50` 条提示 |
| 进度 | `IMPORT_STEPS = 3`（选文件 / 读表 / 落库） |
| 引擎 | 复用 `core/excel_io.engine_for()` **按魔数**选引擎，不另写一遍 |

★ **`ImportPlan.failures` / `.skipped` / `.classes` 是 property，不是方法**
（写 `plan.failures()` 会 `TypeError`）。`plan_import(frame=…)` 传 DataFrame 时
必须是 `header=None` 形状（表头当**第一行数据**传），否则 `detect_columns` 认不出表头。

### 21.3 两个被测试逼出来的真 Bug（别改回去）

| Bug | 症状 | 正解 |
|---|---|---|
| 台账文件名叫 `moral_batches.json` | `save_user_json` → `save_encrypted` **当场拒绝**：`ValueError: 拒绝写入 'moral_batches.json'：应用级载荷只允许 .enc 后缀。明文 .json 一律不许落盘（Spec 红线 11）` | 必须叫 `.json.enc` |
| 班级校验写成 `elif known and raw_class not in known` | **一个班都没建过时静默放行**，德育分写进没有名单的班 —— 数据进库了，界面上谁也看不见 | 改成 `elif raw_class not in known`，空集合走专门文案"先在智育分析里把这个班的成绩导进来" |

---

## 二十二、v1.9 两段开发指令（原文归档 + 落地对照）

> **为什么留这一节**：这两段是 Owner 在 v1.9 下达的原始指令，按要求"合并进开发
> 总纲"。以后翻旧账（"当时到底要求了什么"）看这里，不用去翻对话记录。
> **本节是历史记录，不是待办清单** —— 落地情况看第 21 节和 §6.3 / §8.1 / §13.6。

### 22.1 指令一：SGMS v1.9 开发任务（三件事）

| 原文要求 | 落地 |
|---|---|
| 新文件 `core/import_workers.py`：读 Excel/CSV → 校验 → 落库 | ✅ §21.2 |
| 校验四规则：学号重复 / 姓名为空 / 分值非 float / 班级不在已建班级 | ✅ 四类坏行，理由各不相同 |
| 失败行写 `export/import_errors_<batch>.csv`，**不中断整批** | ✅ 无错不建文件 |
| 成功行带 `batch_id` 追加进德育分表 | ✅ 分数进 `save_moral`，批次元数据进 `moral_batches.json.enc`（**分数记录本身不加字段**，所以数据格式没变、不需要迁移） |
| UI：**设置页或主菜单**加"批量导入德育分"按钮 → 选文件 → 预览前 5 行 → QThread → 进度条 → "成功 N / 跳过 M / 失败 K" | ⚠️ **改落在奖学金测算页德育分卡片**（德育分本来就在那页，设置页放它反而不合直觉），其余照做；线程用 `ui.workers.run_async`（§5b 的统一出口），不自己 new `QThread` |
| 复用 `core/excel_io.py` 的魔数选引擎 | ✅ §21.2 最后一行 |
| 新文件 `core/ai/model_registry.py`：`fetch_model_list()` 读 Gitee raw 的 `update/ai_models.json`，返回 `list[dict]` | ✅ §8.1 |
| 本地已装模型读 `models/installed.json`（不存在则 `{}`） | ⚠️ 实际是 `%LOCALAPPDATA%\SGMS\models\installed.json`（`installed_file()`），且**磁盘上有文件优先于账本** |
| 新文件 `ui/model_center_dialog.py`：`QTreeWidget` 分组（推荐/高级）+ 复选框 + 名称/大小/状态 | ✅ 另加 `本机已有` 组 |
| 默认勾选 `defaultCheck=true` **且** 本机内存 ≥ `minRamGb` | ✅ 内存不够的**整行不可选**（不是隐藏） |
| 底部「下载选中」→ 逐个调 `core.updater` 的下载函数（复用） | ✅ |
| 每个文件校验 size + sha256，**一致才写 `installed.json`** | ✅ 容差 `SIZE_TOLERANCE = 0.01`（下限 4096 字节） |
| 失败顺序：自动重试 1 次 → 仍失败则**标红 + 复制链接到浏览器** | ✅ |
| **不允许自动下载**，必须用户点（延续 §21c） | ✅ 打开清单只读，探针实测 `downloaded == []` |
| `core/ai/model_downloader.py` 保持零 HTTP import | ✅ 5 个 `core/ai/*.py` 都被自检闸门扫 |
| `core/updater.check_for_update()` 先 GET `manifest.json` 拿 `app` 的 url/size/sha256 | ✅ §6.3 |
| 版本比较用 `core/version.CURRENT_VERSION` | ✅ 且 `current=` 可注入 |
| 原 Release 正文解析**保留但标 deprecated** | ✅ `parse_release_body()` / `latest_release()` |
| 下载主流程不变（临时文件 → 校验 → `update.json` → bat 替换） | ✅ §6.1 / §6.2 未动 |
| 硬约束：不引 requests/httpx/aiohttp、不接云端 SDK、必须 Range 续传 + SHA256、下载失败要有浏览器兜底、封板 sha256 硬校验保留 | ✅ 全部满足（parser.py 解冻后哈希已同步进 `main.FROZEN_FILE_SHA256`） |
| 自测：假 `ai_models.json` 放本地 http server 测勾选/下载/校验/写 `installed.json` | ✅ `tests/test_model_registry.py` 109 用例（只打 `127.0.0.1`） |
| 自测：坏 sha256 的假文件确认拒绝写入 | ✅ 同上 |
| 自测：德育分 30 行假数据含 3 行故意错，确认 errors.csv 正确 | ✅ `%TEMP%\tl_v19_ui_test.py`（27 行入、3 行出，三条理由各不相同） |
| 交付：跑 `tests/test_calc.py` 和新增 `tests/test_import.py` | ✅ 见 §18.2 全表 |
| 交付：**更新 AGENTS.md 新增 §30 模型中心、§31 批量导入** | ⚠️ §30 已被"激活码系统已删除"占用 → 实际落 **§31 / §32** |
| 交付：commit 带 **v1.9** 前缀，**不推 Gitee** | ✅ 提交 `e3b6e75`（当时按 Owner 要求没推）。**2026-10-10 Owner 改口"提交推送"，已推 master**；同一天按 **v1.8.1** 正式发版，`CURRENT_VERSION` 随之 1.8 → 1.8.1 —— 见 §16.5（提交号 ≠ 程序版本号；那次不升是"没有数据格式变化"，这次升是"发版需要，清单版本必须大于用户手上版本"） |

### 22.2 指令二：修复成绩导入解析器的表格干扰 Bug

| 原文要求 | 落地 |
|---|---|
| 识别并剔除"不及格门数 / 平均分 / 总分 / 所得学分 / 平均学分绩 / 平均学分绩点 / 排名"这类**统计列**，绝不能当成绩 | ✅ §13.6 第 1 行（`is_stat_header` + `STAT_HEADER_KEYWORDS`） |
| 过滤末尾统计行：含"人"（如"37人"）、"不及格"、纯汇总数值的行 | ✅ §13.6 第 2 行（`SUMMARY_ROW_KEYWORDS` + `_SUMMARY_COUNT_RE`） |
| 跳过表格顶部合并单元格大标题 | ✅ §13.6 第 3 行（`_row_is_title_like`，且**不吃表头扫描预算**） |
| 校验行完整性：必须有非空学号/姓名 + 合理成绩 | ✅ §13.6 第 4 行 + 原 §13.3 |
| 缺失关键字段的行**直接丢弃并记录日志** | ✅ 每处跳过都写 `ParseResult.warnings`（中文理由），列号进 `stat_columns`、行号进 `skipped_rows` |
| 硬约束：复用 `core/excel_io.py` 魔数选引擎，不重写读取 | ✅ `**read_excel_kwargs` 扩展点没动（§7.4） |
| 硬约束：不引新的第三方联网/解析库 | ✅ |
| 硬约束：**保持封板 sha256 硬校验，若改动需同步 `main.py` 里的哈希** | ✅ 改了 `core/parser.py` → 同步 `main.FROZEN_FILE_SHA256`（这是 parser 唯一一次解冻） |
| 自测：用含三类干扰的真实表/fixture 验证；跑通 942+ 测试全绿；打包后复测 | ✅ `tests/test_parser_filters.py` 49 例 + §18.2 全量；**frozen 复测见下** |
| 交付：改解析代码 + 测试用例 + commit（含修复说明） | ✅ |

> ★ **两段指令的收尾要求**："最后合并上述开发提示词到开发总纲里面" ——
> 就是本节。以后同类要求一律**并进本文**，`docs/` 只允许白名单里那四个文件（§0.2）。

## 二十三、施工细则的完整事故记录（AGENTS.md 各节"→ §二十三 N"的落点）

**这一节是 AGENTS.md 的档案柜**：施工细则里只留"规矩 + 一句为什么"，
事故现场、原始报错、实测数字、推导过程全部放这里。编号与 AGENTS.md 的
`→ §二十三 N` 指针一一对应（N = AGENTS.md 那一节的号）。

### 23.1 §1b 的完整命令与当时的报错原文

改完 `.ps1` 必须跑的两件事（照抄 `build_exe.ps1` 里现成的那一段）：

```powershell
# ① 补 BOM：头 3 个字节不是 EF BB BF 就补上（正文不动，只加 3 个字节）
$p = 'build_exe.ps1'
$b = [IO.File]::ReadAllBytes((Resolve-Path $p).Path)
if (-not ($b[0] -eq 0xEF -and $b[1] -eq 0xBB -and $b[2] -eq 0xBF)) {
    [IO.File]::WriteAllBytes((Resolve-Path $p).Path, ([byte[]](0xEF,0xBB,0xBF) + $b))
}

# ② 语法检查：不要靠"跑一下试试"，那要等几分钟
$err = $null
[void][System.Management.Automation.Language.Parser]::ParseFile(
    (Resolve-Path $p).Path, [ref]$null, [ref]$err)
if ($err.Count) { $err | % { "L$($_.Extent.StartLineNumber): $($_.Message)" } } else { "OK" }
```

**现场**：用 `edit` / `write` 工具改过 `build_exe.ps1` 之后，脚本在 PS 5.1 下
一次报出 **20 个解析错误**（`Unexpected token '{'` / `Missing closing '}'` 一类），
而文件在编辑器里看着完全正常。根因是无 BOM → 按 GBK 解码 → 中文错位 →
错位的尾字节吃掉相邻的 `{` `}` `\`。这是**第二次**踩同一个根因
（第一次是 `.bat` 里的中文注释，见 §23.12 / AGENTS.md §26b）。

### 23.2 §4c 三次"断言全绿、界面上却是坏的"事故

| 现象 | 真因 |
|---|---|
| 登录窗「忘记密码？」按钮看不见 | 登录窗写死 `820x500`，内容实际需要 639px |
| 表格「操作」列的按钮只剩半个字 | 行高 30px < 容器边距 12 + 按钮最小高 26 |
| 侧写辅导页整页空白 | 透明度效果缓存未失效（见 AGENTS.md §4b） |

三次都是**控件都在、文字都对、几何也对**，只有截图看得见。
所以判据是 `%TEMP%\tl_qt_drive.py`（真的截图 + 量像素），不是静态断言。

### 23.3 §4d 打包判据：源码自检绿**证明不了**包是好的

`--selfcheck` 跑的是**源码**，打包出来的 exe 坏掉它一条都报不出来。
唯一判据是 `dist\transcript-lens.exe --selfcheck` 与 `--bootcheck`
（`build_exe.ps1` 两个都跑，非 0 直接判失败）。

* 现场一：`--exclude-module PySide6`（tkinter 时代遗留）→ 整个 Qt 被排除 →
  exe 一启动就 `ModuleNotFoundError`，而源码自检全绿。
* 现场二：`ui/styles.qss` 是**数据文件**，没 `--add-data` 进包 → exe 里
  窗口能开、界面全白。

### 23.4 §4k 逐步推导与当时现场（本项目最会骗人的 bug）

**症状**：双击 exe → 开屏 → 打招呼 → **然后就没了**。界面不出来、点任务栏
也没反应、**没有任何报错**（`--windowed` 连 stdout 都没有），退出码
`0xC0000409`（STATUS_STACK_BUFFER_OVERRUN）。

**定位过程**：① `%TEMP%\tl_boot_test.py` 三个真实时序里只有 `auto`
（真的走完欢迎页淡出）会炸 → 锁定在"欢迎页淡出 + 销毁"这条路径；
② 加 `print` 一个都不输出 → 是**进程级**消失，不是 Python 异常；
③ `faulthandler` 也拿不到东西 → 是 C++ 侧踩空；
④ 最终确认是**两步 use-after-free**：动画的 parent 就是它作用的那个窗口
（`QPropertyAnimation(window, b"windowOpacity", window)`）；回调里
`AppFlow.welcome = None` 丢掉窗口最后一个 Python 引用 → 窗口当场析构 →
动画跟着没；Qt 发完 `finished` 之后 `QAbstractAnimationPrivate::setState`
还要继续用那个动画对象（注销统一计时器、处理 `deleteWhenStopped`）→ 踩空。

**试过但无效的修法**：把清理槽排成 `finished` 上的**第一个**槽 —— 照样崩。

**有效的修法**：回调**延后一拍**，并且用 `singleShot` 的 context 重载
（窗口先一步没了，这次回调会被自动跳过，不会去碰死对象）：

```python
anim.finished.connect(lambda: QTimer.singleShot(0, window, on_done))
```

**为什么 400 多项测试一条都没抓到**：那条路径**从来没被跑过** ——
测试为省 1.5 秒一律 `skip_to_end()`，这个 bug 只在"欢迎页**真的**淡出"
时才成立。所以两道闸门都别再拆掉：`%TEMP%\tl_boot_test.py`（`auto` /
`login` / `switch` 三个真实时序，每个**单独进程**，退出码即断言）和
`transcript-lens.exe --bootcheck`。

### 23.5 §4l 启动慢各变体的完整实测表

每个变体**单独起进程**测（排除"第一次创建原生窗口"那约 165ms 的账）：

| 变体 | `show()` 耗时 |
|---|---|
| `QSplashScreen` | 1028 ~ 1035 ms |
| 自绘 `QWidget`（现在用的） | 164 ~ 167 ms |

**差 865ms**，而且跟半透明 / 无边框 / 透明度**全都无关**。
开屏标题里的 📊 一个字 **241.7ms**（去掉只要 0.2ms）—— emoji 要现场加载
Segoe UI Emoji 做彩色字形合成；**已映射窗口**里的 emoji（侧栏 / 页标题）
不占启动时间。剩下的 **765ms 全黑**缘于开屏**先发 finished 再淡出**，
现在改成**先叫下一个窗口、再淡出自己**（`ui/splash.py._start_fade_out`，
打点脚本 `%TEMP%\tl_splash_trace.py`）。

启动到主窗可见：**6681ms → 3055ms**（`%TEMP%\tl_startup_time.py`）。

**预热三条规矩的现场**：第一版在 `run()` 之后紧接着做 600ms 同步预热，
结果**淡入动画冻在第一帧**（用户看到"点了没反应"）→ 改挂 `on_shown`；
第二版"干完活再计时"，欢迎页实际停留 `HOLD_MS + 600ms`（白等 600ms）
→ 改成 `HOLD_MS - spent`。因为扣时间，那 1500ms 里**含**主窗构造的 ~600ms，
不是 1500 + 600。

### 23.6 §8 打包后重新打包被文件锁挡住

报错原文：

```
PermissionError: [WinError 5] 拒绝访问: '...\dist\transcript-lens.exe'
```

onefile 的 exe 启动时会**再起一个子进程**（bootloader + 真正的应用）。
只 `Stop-Process` 父进程的话，子进程还活着、exe 文件还锁着，下一次打包就炸。
必须**按进程名**杀 + 等句柄释放：

```powershell
Get-Process -Name 'transcript-lens*' | Stop-Process -Force
Start-Sleep -Seconds 3
```

`build_exe.ps1` 的自检调 `--selfcheck` 跑这个 exe，自己不会锁文件 ——
**锁文件的只可能是手动启动的那一份**。另外：新建出来的 exe 第一次启动会被
Defender 全盘扫描，冷启动可能比之后慢好几倍，别把它当性能基准。

### 23.7 §13 五条闸门的完整抄录（`main._network_policy_report`）

1. **静态扫 `core/ai/*.py`**：源码里出现任何
   `import requests / httpx / urllib.request / socket / http.client / openai / anthropic`
   就 FAIL（正则只认真正的 import 语句，不认注释里提到的名字）。
2. **拿脏数据调一次 `redact_student`**：姓名 / 学号 / 身份证漏出去就 FAIL。
3. **打包里非白名单联网库**仍然不该在包里 —— 报错文案是
   "AI/更新都还是骨架，是不是有人偷偷加了依赖"，不再是"违反铁律"
   （这条只能查打包版，源码版什么都查不到）。
4. **更新检查三条**（`_updater_policy_lines`）：只用 stdlib（出现
   `requests/httpx/aiohttp/urllib3/openai/anthropic` 即 FAIL）/
   **import 期零网络**（把 `urllib.request.urlopen` 换成炸弹再重新 import
   一遍模块）/ `DEFAULT_TIMEOUT == 5`。
5. **更新下载三条**（`_download_policy_lines`）：只用 stdlib /
   源码必须含 `def download_parts(` 与 `ATTACHMENT_LIMIT_BYTES` /
   真跑一次失败下载，断言目标文件逐字节未变。

**为什么守卫要落在行为上**：原来那条"打包里见到 requests 就 FAIL"在有条件
放行之后语义已经错了，而且它只能查打包版。静态 grep 抓不住间接调用，
所以第 4 条用"重新 import"这种**行为**验证。

### 23.8 §17 两个色值与那句推导

带对照组校准的实测（`%TEMP%\tl_clean_probe.py`）：挂着 `QGraphicsOpacityEffect`
@1.0 与摘掉效果对比，**17.4% 的像素不同**、最大通道差 **240**；
同一坐标一边是 `#0f173b`、另一边是 `#ffffff`。

推导：挂上效果 → Qt 把整页渲染进**一张离屏 pixmap** → 那条路径上
**文字的光栅化方式不一样**（没有 ClearType，字形次像素取整也不同）→
动画跑完摘掉效果 → 整页**重新光栅化一遍** → 所有字都换了个画法，
视觉上就是"落定之后抖一下"。

顺带修掉的真竞态：原写法在 `setCurrentIndex` **之后**才
`set_opacity(new, 0.0)`，实测中间有 **6.27ms** 的窗口是新页已 current
但**没有效果** —— 任何一次落在那个窗口里的 paint 都会画出全不透明的一帧。

判据脚本 `%TEMP%\tl_cover_verify.py`：**落定后再等 1 秒，两帧必须逐像素相同**。

### 23.9 §19 引文出处的完整铺陈

总纲 §1.1 收录的原话：**"必修、限选、选修是三个完全独立的类别，绝不混同"**、
**"任何将选修归入限选的逻辑都是 bug"**；§一 的十节速查表里也单列了这一条。

界面侧的根因：上一版文档把"选修"写成"归限选"却**没人发现**，
因为按钮上只写"全部"，没人知道"全部"含不含选修 —— 所以现在按钮气泡、
状态行、表下说明三处都要把"这一档算了哪几类"写在明面上。

行为门样例（`main._category_policy_report()` 真算一遍）：

    高等数学(4学分)必修 = 80 ｜ 专业英语(2学分)限选 = 90 ｜ 音乐鉴赏(1学分)选修 = 100
    口径① 600/7 = 85.714286    口径② 500/6 = 83.333333    口径③ 320/4 = 80

验牙脚本 `%TEMP%\tl_category_gate_test.py`：把
`CalculationScope.REQUIRED_LIMITED.categories` 临时改成含选修 →
三条 FAIL 同时报出来（跑完按字节还原）。

### 23.10 §22b 为什么两个键都要写

键名在两份文档之间**对不上**：`__vault_version__`（总纲 §12.3 的值）与
`vault_version`（任务书 2.1 / 旧 v1.8 charter §1.1 两次给的值）。
让实现去猜哪边赢的风险是"某次真迁移把标记写到一个启动检测**读不到**的键上"；
成本只是两个 JSON 字段，收益是"谁读都对"。读取时**哪个有值认哪个**，
`--selfcheck` 断言两键都在且相等。

### 23.11 §23a 三处写死版本号的具体位置与症状

| 位置 | 症状 |
|---|---|
| `ui/login_window.py` 的 `APP_VERSION` | 登录窗左栏永远显示 `v1.0` |
| `ui/splash.py` 的 `version` 默认参数 | 开屏版本号永远 `v1.0` |
| `ui/pages/account_page.py` 的"关于"表 | 个人中心永远写着 `v1.0` |

三处**全都不报错**，只是一直在说假话（程序是 1.8、界面写着 1.0）。
**静态 grep 查不出来**：`ui/anim.py` 的注释里合法地写着"旧 charter v1.6
第 5.2 节"、`ui/pages/settings_page.py` 的文档字符串提到
`docs/DEV_SUMMARY.md`，一刀切地搜 `1.0` / `1.6` 全是误报 —— 所以闸门走
`ast`（只看字符串字面量、显式跳过文档字符串）。

验牙：往 `ui/splash.py` 注入一处 `version: str = "v1.0"`，立刻 FAIL 并指名
`ui\splash.py:183`（`%TEMP%\tl_v18_gate_test.py`）。

### 23.12 §26b 那条 `.bat` 的完整经过

第一版 `rem` 注释写了中文，被自己的断言逮住 —— 这不是洁癖：`cmd.exe` 按
**当前代码页逐字节**解码 bat，中文按 GBK 解错位后，错位配对的尾字节范围
（`0x40~0xFE`）正好包含 `"` 和 `\`，会把后面那句
`copy /Y "%SRC%" "%DST%"` 的**引号吃掉**，报出来的错完全看不出根因。
和 §23.1（`.ps1` 的 BOM）是同一个根因。

配套的两条：**路径不写进 bat**，走命令行参数 `%~1..%~4`（参数走 Windows 的
UTF-16 API，不受代码页影响）；复制要重试（`for /L %%i in (1,1,60)` 每秒重试，
60 次全失败 `goto :giveup`，旧 exe 原样留着）。

### 23.13 §30 删掉的四个文件 / 入口与三层判据的完整覆盖范围

* **文件层**：`core/activation.py`（675 行）、`config/activation.example.json`
  已删除；老机器上可能残留 `%LOCALAPPDATA%\SGMS\activation.enc` ——
  **它是惰性的**，没有任何代码读它，也**不许**写"启动时顺手删掉"那种代码。
* **入口层**：设置页那张激活卡片、主窗顶栏「● 已激活」小圆点已删除。
* **AST 源码层**：`core/` `ui/` `ai/` 里 0 处激活码标识符；`ui/` 的**界面文案**
  0 处「激活」（运行时遍历 `%TEMP%\tl_qt_drive.py`：主窗与登录窗全部控件文字、
  占位符、气泡）。
* **接线层**：`main.CHECK_MODULES` 里不出现 activation 相关模块。

用 `ast` 而不是 grep `activ` 的原因：`ui/pages/scholarship_page.py` 里有
openpyxl 的 `book.active`，一刀切地搜必然误报 —— **误报的闸门最后一定会被关掉**。
判据：`main._removed_gate_report()` + `%TEMP%\tl_noact_gate_test.py`
（24 项，注入违规会 FAIL，跑完逐字节还原）。
### 23.16 被删掉的叙述与实测原文（第 11 批：4k–25b）

**§4k 症状+推导**

症状：双击 exe → 开屏 → 打招呼 → **然后就没了**，界面不出来、点任务栏也没反应、
**没有任何报错**（`--windowed` 连 stdout 都没有），退出码 `0xC0000409`
（STATUS_STACK_BUFFER_OVERRUN）。

根因是两步 use-after-free：① 动画的 parent 就是它作用的那个窗口
（`QPropertyAnimation(window, b"windowOpacity", window)`）；② 回调里把窗口最后一个
Python 引用丢掉（`AppFlow.welcome = None`）→ 窗口当场析构 → 动画跟着没；
③ Qt 发完 `finished` 之后 `QAbstractAnimationPrivate::setState` 还要继续用那个动画对象
（注销统一计时器、处理 deleteWhenStopped）→ 踩空 → 进程直接消失。

**光把清理槽排到前面是不够的**（试过，照样崩）。

**为什么 400 多项测试一条都没抓到**：那条路径从来没被跑过 —— 测试为省 1.5 秒一律
`skip_to_end()`，这 bug 只在"欢迎页**真的**淡出"时才成立。

**§4l 实测**

实测（`%TEMP%\tl_splash_probe.py` / `tl_perf_bench.py`，带 `sleep(0.15)` 对照组校准）：
**跟动画时长、跟机器性能都无关**，是两笔一次性开销 —— `QSplashScreen` 慢 **865ms**
（164~167ms vs 1028~1035ms；每个变体单独起进程测，排除"第一次创建原生窗口"那笔；跟半透明 /
无边框 / 透明度全无关）；开屏标题里的 **emoji 一个字 241.7ms**（去掉只要 0.2ms，要现场加载
Segoe UI Emoji 做彩色字形合成）—— 只删开屏 pixmap 里的，**已映射窗口**里的 emoji（侧栏 /
页标题）不占启动时间；剩下 **765ms 全黑**缘于开屏**先发 finished 再淡出**，现在**先叫下一个
窗口、再淡出自己**（`ui/splash.py._start_fade_out`），量法见 `tl_splash_trace.py` 打点。

**§4l 预热**

第一版直接在 `run()` 之后跑预热：`run()` 只是把淡入动画 start 出去，那一刻窗口还一帧
没画，600ms 同步工作把淡入动画冻在第一帧 —— 用户看到"点了没反应"。第二版"干完活再计时"，
欢迎页实际停留 `HOLD_MS + 600ms`，白等 600ms。主窗构造约 600ms，`HOLD_MS` = 1500 里已经
含它。

**§5 两条**

为什么不能"发个新验证码就重置"：库密钥只在本地、只被密码包裹 —— 忘密码那天它已经解不
开了，"现在发一封邮件"发不出任何有用的东西。能解开它的只有**注册时**生成、并已用它包好
密钥的那一串码。个人中心「重新生成找回码」要再输一次密码，是因为生成需要库密钥，
顺带挡住"别人趁你没锁屏偷偷把找回码换成他的邮箱"。

**§5b**

直接 `sendmail()` 的后果：顺利时卡 1 秒；**网络不通时卡满 `SMTP_TIMEOUT` = 15 秒**，
期间窗口不重绘，Windows 可能弹"无响应"。回调仍在主线程执行，所以回调里碰控件是安全的。

**§6 举例**

代码与现象：`args = ["--mailcheck-send"]` 时 `"--mailcheck" in args` 是 **False**（列表的
`in` 比的是整个元素）→ 匹配不上任何分支 → 掉进最后的 GUI 分支把窗口开起来 → 命令行下表现
是「卡死、一个字都不输出、退出码永远拿不到」，而且源码和打包版**一样卡**，极难往参数解析
上想。

**§7**

第一版把报告攒到最后一次性写盘，于是"卡住"这个最需要诊断的情况恰好什么都看不到（实测就是
靠 `emit()` 定位到"根本没进 mailcheck 分支"）。

**§8**

onefile 的 exe 启动时会再起一个子进程（bootloader + 真正的应用），所以"按 PID 杀父进程"
杀不干净：子进程还活着，exe 文件还锁着，下一次打包立刻炸。必须按进程名杀
（`Get-Process -Name 'transcript-lens*' | Stop-Process -Force`），并等 3 秒让句柄释放。
报错原文：

```
PermissionError: [WinError 5] 拒绝访问: '...\dist\transcript-lens.exe'
```

**§9 四条**

上次手写表头漏了一个口径列，整体错位一格，「侧写」按钮正好压在「红标原因」的单元格上 ——
所以列下标必须从 `COLUMN_TITLES` 推导，不许出现手写元组。

**§10 旧规格**

旧规格（v1.3 Spec 与 v1.6 / v1.7 / v1.8 三份 charter）已全部合并进总纲并删除。旧的
「61 / 246 行」、「5.2 / 第 3 章 / 第 4 章」这类编号一律不再引用 —— 只认 `docs/DEV_SUMMARY.md`。

**§10b**

旧 charter 6.4 当年写的是"三个独立 Toggle：必修 / 限选 / 选修，可多选组合"（现在记在
总纲 §1.3）。按字面做成任意组合是做不到的：能算出什么数由 `CalculationScope` 决定
（`core/calculator.py`，**铁律一冻结**），`{限选}`、`{选修}`、`{限选,选修}` 没有对应口径；
要支持它们只能改封板文件（违反铁律一）或在界面里自己乘一遍加权（违反铁律五）。上一版把
"选修"写成"归限选"却没人发现，根因就是**按钮上只写"全部"**，没人知道"全部"含不含选修。

**§11 阈值**

它一度因为一次 **1513ms** 的抖动被调到 2500 —— 但那是**旧的 420ms 动画 + 首帧绘制重页面**
造成的。动画改成 0+130 之后一次切页中位 ~137ms，1500ms 已经是 10 倍余量。真正会出问题的
是"动画本来会正常结束、却被看门狗砍掉"，所以宁可宽不可紧。

**§12 规矩**

① 这轮有过一次所有数字都是 0.0ms 的假测量（没带对照组），差点据此改了错误的代码 ——
所以每次先跑 `time.sleep(0.2)` 确认量到的是 200ms 左右。② `tl_boot_test.py` 是被"写死
等待"坑坏的：这轮把链上每个时长都改了，所有 `pump(1600)` 式断言同时变成假绿或假红。

**§13 第1条**

五条判据的原文：

1. **静态扫 `core/ai/*.py`**，源码里出现任何
   `import requests/httpx/urllib.request/socket/http.client/openai/anthropic`
   就 FAIL（正则只认真正的 import 语句，不认注释里提到的名字）；
2. **拿脏数据调一次 `redact_student`**，看姓名/学号/身份证会不会漏出去；
3. 非白名单联网库**仍然**不该在包里 —— 但报错文案改成
   "AI/更新都还是骨架，是不是有人偷偷加了依赖"，不再是"违反铁律"；
4. **更新检查**三条（`_updater_policy_lines`，见第 21 节）；
5. **更新下载**三条（`_download_policy_lines`，见第 26 节）。

**§14 算术**

智育分是导入时 `core.calculator` 用口径①算好、存进 `class_{班级号}.json.enc` 的；
`core/scholarship.py` 只做"乘 0.7 / 加 德育×0.3 / 排序 / 截名额"—— 那几步是**奖项规则**的
算术，总纲 §9.1 给了公式，不算"自己发明算术"。

**§25b**

实测（2026-09-26）：张三高等数学 91 改成 101 之后 ——

```
口径② 从 85.052632 → 82.928571      （手算 1161/14 —— 5 个学分凭空少了）
total_credit 从 19 → 14
course_scores 里**仍然列着** ('高等数学', 101.0, 5.0)
```

后果是两边不一致：智育加权把那门课当没算，而奖学金特等奖「每门 ≥90」判的是
`score is not None`，于是**一个 101 的笔误会算作达标**。

### 23.17 被删掉的叙述与实测原文（第 11 批：16–33 节）

**§16**

意愿、德育分这类数据如果按密码级加密，自动登录进来就全是空的（库密钥解不开，只有
session token）。

**§18 信号**

刷新失败为什么只打日志不弹窗：数据已经存进去了，某一页没刷新出来是显示问题，
不该打断用户看成绩。

**§19 行为门**

验证方式：把 `CalculationScope.REQUIRED_LIMITED.categories` 临时改成含选修，三条 FAIL
会同时报出来（`%TEMP%\tl_category_gate_test.py`）。

**§19 遗留**

冻结的 `core/parser.py` 把"专业选修"归到限选，是因为多数培养方案的"专业选修课"就是限选课，
属校名别名；命中数打平时按 `必修 > 限选 > 选修` 取先出现的。真要改是 Owner 的事。

**§20b 代码**

两种写法的差别（第一版就是 ⛔ 那种）：

```python
self._archive = build_archive(parsed, self.term, source=name)                  # ⛔
self._archive = build_archive(parsed, self.term, archive=self._load_archive(),
                              source=name)                                     # ✓
```

**§20c**

第一版 `tl_semester_test.py` 就是因为没先 `store.register()` 建账户，"档案落盘"整条断言
假红。

**§21 判据**

验证方式：往 `core/updater.py` 里真注入违规，三条守卫都要报 FAIL，跑完按字节还原。

**§21b 状态**

四种状态各说什么话：

| 状态 | 界面 |
|---|---|
| `newer` | "发现新版本 vX，是否前往下载？" |
| `current` | "当前已是最新版本" |
| `no-release` | "…还没有发布任何发行版"（**接口通了**，只是没东西可下） |
| `error` | "检查失败，请手动访问仓库" |

**§21c 说辞**

v1.7 那版的原文是"绝不自动下载、绝不自动替换，只打开浏览器"—— 已被总纲 §四/§六 取代。

**§26b**

第一版 `rem` 注释写的中文被自己的断言逮住（`_apply_mechanism_report()` 要求 bat 全 ASCII）。

**§28**

这是"两条规则都不用让步"的写法：`core/ai/model_downloader.py` 只管"下到哪、叫什么、
装好没有"，网络那一步调 `core.updater.download_exe`。

**§29**

不进仓库的三条理由：1~3GB 进仓库是灾难；打包后程序目录常常只读；数据目录才是它的家。

**§29 4**

目录穿越的用例：`download(url, "../../evil")` 不该写到 models/ 外面去 —— `_safe_name()`
清洗目录名，`delete_model()` 再验一次"解析后仍在 models/ 里"。

**§30 为什么**

Owner 的决定：注册登录 + 邮箱找回密码已经跑通，登录即全部功能可用，不再需要第二道闸门。
删掉的四个文件 / 入口：`core/activation.py`（675 行）、`config/activation.example.json`、
设置页那张卡片、主窗顶栏「● 已激活」小圆点。

**§30 判据**

三层判据各管什么：文件层查激活码的残留文件与入口；AST 源码层查 `core/` `ui/` `ai/` 里的
激活码标识符（不用 grep `activ`，因为 `ui/pages/scholarship_page.py` 里有 openpyxl 的
`book.active`，一刀切搜必然误报）；`CHECK_MODULES` 接线层查自检模块有没有真的挂上。

**§31 三**

`tl_v19_ui_test.py` 桩掉了 `fetch_model_list` / `merged_with_local` / `download_exe`，
断言仍旧量像素（不只看控件在不在）。

**§33**

为什么不给自动清理：删用户数据必须是用户主动的动作（与第 30 节第 4 条同一条道理）。

### 23.15 被搬走的过程、推导与量法（同上，只留规则与判据的现场）

**§4a 代码块**

代码块原文：

```python
# ⛔ 卡片挂了阴影，就不要再让它淡入淡出
card.setGraphicsEffect(QGraphicsDropShadowEffect(...))
fade_in(card)          # 会抛 TypeError（ui/anim.py 故意拦下来）
```

`ui/anim.py` 的 `fade_in` 是故意拦下来的 —— 挂不上去比默默不生效好。

**§4c 三次事故**

三次"断言全绿、界面却是坏的"：

| 现象 | 真因 |
|---|---|
| 「忘记密码？」按钮看不见 | 登录窗写死 `820x500`，内容需要 639px |
| 表格「操作」列按钮只剩半个字 | 行高 30px < 容器边距 12 + 按钮最小高 26 |
| 侧写页整页空白 | 透明度效果缓存未失效（见 4b） |

量法一律是截图 + 像素比对（`%TEMP%\tl_qt_drive.py`），不是断言控件存在。

**§4d 起因**

两个坑的完整形状：

1. `build_exe.ps1` 里那条 `--exclude-module PySide6` 是 tkinter 时代的遗留。换成 PySide6
   之后忘了删，PyInstaller 把整个 Qt 排除 → **打出来的 exe 一启动就
   `ModuleNotFoundError`**，而源码自检全绿（自检跑的是源码，不是包）。
2. `ui/styles.qss` 是**数据文件**，必须 `--add-data` 进包，否则 exe 里窗口能开、界面全白。

判据是"打完包真的把 exe 跑起来"（`build_exe.ps1` 跑 exe 的 `--selfcheck` + `--bootcheck`），
不是看源码自检绿不绿。

**§4g 代码对照**

PySide6 的 `Qt.Edge` 继承 `Flag` 而不是 `IntFlag`，`int()` 直接抛 `TypeError`。
这个分支鼠标每动一下都会走到，于是异常从 `eventFilter` 里冒出来，Qt 只打一行
`Error calling Python override of QObject::eventFilter()` 就把它吞掉 ——
界面上表现是"边框光标永远不变"，日志里是一句看不懂的 TypeError。

**§4h 起因**

**为什么 76 项冒烟全没抓到**：那些用例都直接调背后的纯函数，不产生真实鼠标事件 ——
`eventFilter` 那条路径根本没被走过。所以 `tl_qt_drive.py` 里加了一步
`QTest.mouseMove()` 扫过四边四角，专门逼 `eventFilter` 跑一遍。

**§4i 举例与括号**

⛔ 六个单选里当前亮着"考研"，切到"还没选意愿的学生"时：

```python
for option, radio in buttons.items():
    radio.setChecked(option == "")        # "考研" 依然是亮的
```

用户看到的是"状态栏写着还没有选意愿、按钮却亮着上一个学生的志愿" —— 像串号，
其实是互斥组不肯取消当前项。

**§4j 括号**

测法：1900×1200 / 150% DPI，真开真关整窗阴影各跑一次取中位 —— 阴影开 523ms、关 483ms
（**+8%**）。Qt 缓存了效果的源 pixmap，所以淡入淡出不会每帧重新模糊整窗；会的话是 +1200ms
那一档。

**§5 两条**

**为什么"发个新验证码就重置"不行**：库密钥只在本地、只被密码包裹。忘密码那天，它已经
打不开了 —— 这时"再发一封邮件"发不出任何有用的东西。能解开它的只有**注册时**生成、
并当场用它包好库密钥的那一串 24 位码。**这个时序是命门**，任何"优化"都不能改它。

**§5b 举例**

`run_async` 是把阻塞调用挪出主线程的**唯一入口**（`ui/workers.py`）。直接在按钮回调里
`sendmail()` 的后果：顺利时卡 1 秒；**网络不通时卡满 `SMTP_TIMEOUT` = 15 秒**，期间窗口
不重绘，Windows 可能弹"无响应"。回调仍在主线程执行，所以回调里碰控件是安全的。

**§6 举例**

⛔ 踩过的写法：

```python
if "--mailcheck" in args:
    return run_mailcheck(send_test="--mailcheck-send" in args)
```

`args = ["--mailcheck-send"]` 时 `"--mailcheck" in args` 是 **False**（列表的 in 比的是
整个元素）→ `--mailcheck-send` 匹配不上任何分支 → 掉进最后的 GUI 分支把窗口开起来 →
命令行下表现是「卡死、一个字都不输出、退出码永远拿不到」。

**§7 长句**

第一版把报告攒到最后一次性写盘，于是"卡住"这个最需要诊断的情况恰好什么都看不到。
改成 `emit()` 每步立刻落盘 + `flush` 之后，一眼就能看出停在哪一步（实测就是靠它定位到
"根本没进 mailcheck 分支"）。

**§8 背景**

onefile 的 exe 启动时会再起一个子进程（bootloader + 真正的应用），所以"按 PID 杀父进程"
杀不干净：子进程还活着，exe 文件还锁着，下一次打包立刻炸。按进程名杀才干净。

**§11 阈值来历**

它一度因为一次 **1513ms** 的抖动被调到 2500 —— 但那是**旧的 420ms 动画 + 首帧绘制重页面**
造成的。动画改成 0+130 之后一次切页中位 ~137ms，1500ms 已经是 10 倍余量，够宽了。
真正会出问题的是"动画本来会正常结束、却被看门狗砍掉"，所以宁可宽不可紧。

**§13 第1条**

五条判据的原文：

1. **静态扫 `core/ai/*.py`**，源码里出现任何
   `import requests/httpx/urllib.request/socket/http.client/openai/anthropic`
   就 FAIL（正则只认真正的 import 语句，不认注释里提到的名字）；
2. **拿脏数据调一次 `redact_student`**，看姓名/学号/身份证会不会漏出去；
3. 非白名单联网库**仍然**不该在包里 —— 但报错文案改成
   "AI/更新都还是骨架，是不是有人偷偷加了依赖"，不再是"违反铁律"；
4. **更新检查**三条（`_updater_policy_lines`，见第 21 节）；
5. **更新下载**三条（`_download_policy_lines`，见第 26 节）。

**§14 特等**

特等奖三条口径的由来：① 门槛"每门 ≥ 90"判的是**原始成绩**，不是加权分；② **不占名额** ——
拿特等的人从名额池里移出去、后面的人往前补，否则一个班会出现"特等占掉一个一等名额"；
③ **默认不叠加** —— 勾了"允许叠加"才显示成 `特等+一等`，统计时**两边都数**（既算特等
人数、也算一等人数）。

**§17 4c 精简**

竞态的量法：在两个调用之间打点，实测存在 **6.27ms** 的窗口 —— 新页已经 current，但
`QGraphicsOpacityEffect` 还没挂上。任何一次 paint 落进这个窗口就会画出全不透明的一帧
（闪白）。改成先挂 0 再换页之后窗口消失。

**§19 真源句**

为什么真源只有两处：`core.parser.Category` 决定"一门课属于哪一类"，`CalculationScope.
categories` 决定"这一档口径允许计入哪几类" —— 除了这两个地方，代码里任何一处再判一次
类别，都是在制造第三个真源，迟早与这两处漂移。

**§26b 根因**

现场：第一版 bat 的 `rem` 注释写了中文，被 `main._apply_mechanism_report()` 的"全 ASCII"
断言当场逮住。届时的报错长得像 `copy /Y ... was unexpected at this time`，与中文注释**看
不出任何关系** —— 和 §1b（`.ps1` 少 BOM）是同一个根因：GBK 尾字节范围 `0x40~0xFE` 恰好
覆盖 `{` `}` `\` `"` 这些 ASCII 字符。

**§29 理由**

为什么不放仓库 `models/`：单模型 1~3GB 进仓库是灾难；打包后程序目录常常只读（装到
`Program Files` 时根本写不进去）；数据目录才是用户数据的家，也才能被备份/迁移逻辑一并
照顾到。

**§33 说明句**

为什么内存探不到要放行：探测失败的机器如果一律判 hard，界面上一条模型都勾不上 —— 闸门
变成了"看谁运气好"。反过来「显存未知」只按 0.7 倍判紧，因为显存与能不能加载关系更直接。

**§35 说明句**

为什么不做真 sqlite：红线 3 要求明文成绩任何时刻都不落盘，而 sqlite 的正文、WAL、临时
文件都是明文；逻辑表 API 保留"表名 / 字段 / 删除语义"这层手感，底层仍走应用级 `.enc`。

### 23.14 AGENTS.md 后半批搬来的现场

这一小节收 AGENTS.md 后半批瘦身时从正文里拿掉的"现场"，编号仍指 AGENTS.md 的那一节。

**§4c 第 4 条（截图与量像素）**：三次事故（登录窗「忘记密码？」被写死的 `820x500`
裁掉、表格「操作」列按钮只剩半个字、侧写页整页空白）全都是"控件都在、文字都对、
几何也对"，只有截图看得见 —— 所以判据是 `%TEMP%\tl_qt_drive.py` 真的截图 + 量像素，
不是静态断言。

**§4e 第 1 条（无边框窗必须显式透明）**：`styles.qss` 里那条 `QMainWindow { background }`
会把**整个窗口矩形**填成不透明 —— 连留给阴影的那圈边距也一起填，于是四个圆角外面
变成灰白方块，"无边框圆角"根本看不出来。补一条
`QMainWindow#FramelessWindow { background: transparent; }` 才修得掉。

**§10b（"全部"到底含不含选修）**：上一版文档把"选修"写成"归限选"却没人发现，
根因是**按钮上只写"全部"** —— 没人知道"全部"含不含选修。现在按钮气泡与状态行读
`scope_breakdown()`（`CalculationScope.categories`）、表下常驻说明用 `CALC_SCOPE_NOTE`，
三个位置都能一眼看出来。行为门见 §23.9。

**§11（看门狗只放锁的后果）**：只放锁不行 —— 动画还在跑，用户再点侧栏就是两段动画
抢同一个 opacity，界面会停在"侧栏亮着 A、内容还是 B"且**永不自愈**。阈值
`LOCK_TIMEOUT_MS` = 1500ms 的来历：原来因为一次 **1513ms** 的抖动被调到 2500，
但那是**旧的 420ms 动画 + 首帧绘制重页面**造成的；现在一次切页中位 **~137ms**，
1500ms 是 10 倍余量。量法与判据见 AGENTS.md §11。

**§12 两条量性能规矩的现场**：① 这轮有过一次**所有数字都是 0.0ms** 的假测量
（没带对照组），差点据此改了错误的代码 —— 所以每次先跑 `time.sleep(0.2)` 确认量到的
是 200ms 左右；"第一次创建原生窗口"约 **165ms**，在同一进程里连续测会把账算到第二个
变体头上，`tl_splash_probe.py` 就是为这个写成 `argv[1]` 选变体的。② `tl_boot_test.py`
是被"写死等待"坑坏的：这轮把链上每个时长都改了，所有 `pump(1600)` 式断言同时变成
假绿或假红 —— 一律改轮询 `wait_until(pred, timeout)`，确要断言"某件事发生过"就用
锁存器（spy/flag），不靠撞时机。

**§21b 四种状态的实测背景**：2026-09-27 实测，仓库公开可读（200），但 `/releases`
返回 `200 []`、`/releases/latest` 返回 **404** —— **一个发行版都没发过**。所以只打
`latest` 的话，在发布第一个发行版之前这功能永远只能报"检查失败"，而那不是实话。
另外：**列表非空但读不出版本号** ≠ "没有发行版"，第一版把这两种混成一种，界面上会说
"仓库里还没有发布任何发行版"，而仓库里明明挂着东西 —— 那是句假话。

**§21c 被取代的那句话**：v1.7 时这里写的是"绝不自动下载、绝不自动替换，只打开浏览器"；
总纲 §四 把"更新下载"加进白名单（第六节给了完整的下载 → 重启 → 替换流程）之后，
那段话已被取代 —— 现在只有"静默/自动下载"和"热替换"两件仍然禁止。

**§22a 为什么要排除备份目录**：备份按总纲 §12.2 的路径放在数据目录**里面**，
不排除备份目录的话每迁一次目录就翻一倍。

**§22b 为什么两个键都要写**：键名在两份文档之间**对不上**（`__vault_version__` 与
`vault_version`），让实现去猜哪边赢的风险是"某次真迁移把标记写到一个启动检测读不到的
键上"；成本只是两个 JSON 字段，收益是"谁读都对"。读取时哪个有值认哪个。

**§22c 回滚范围的现场**：迁移全程只动过 `users.json` 一个文件，所以回滚**只**恢复它 ——
整目录回滚会把备份之后新写的数据一起盖掉，那才是真的丢数据。

**§23b 忘了补那一跳的报错原文**：

```
MigrationError: 没有从 v1.7 升级的路径（已知：1.0, 1.6, 1.7, 1.8）
```

v1.7 → v1.8 时实测踩到 —— `--selfcheck` 的迁移检查当场 FAIL 拦住了。补一跳只要三行
（哪怕什么数据结构都没改，也写个 `return data` 的空函数）。

**§26f 为什么盯着启动次序**：`run_pending_update()` 必须最先跑，结论可能是"马上退出、
让 bat 去替换 exe"；它自己**不碰 Qt**（越早退出，exe 文件锁松得越快）。
`run_startup_migration()` 可能弹模态框，所以必须早于开屏。自动化环境用
`TL_SKIP_UPDATE=1` 跳过（和 `TL_SKIP_MIGRATION` 同套路）。

## 二十四、v1.9 二期三块功能：现行规格与判据

施工细则（`AGENTS.md`）的 §33 / §34 / §35 三节都写着"详见总纲 §二十四" —— 就是这一节。
细则说"不许违反什么"，这里说"现在到底是怎么规定的、拿什么判、文案逐字是什么"。
**签名与字段一律以磁盘代码为准**（下表行号是 v1.9 二期收尾时复核的）。

### 24.1 模型中心增强（细则 §33）

**一句话**：清单里的每个模型按"本机跑它轻不轻松"分三档，默认**只勾轻松的**；内存不够的行
**整行不可选**；卸载只有用户主动点才会发生。

#### 24.1.1 负载三档

| 档 | 常量 | 界面词 | 配色 | 含义 |
|---|---|---|---|---|
| 绿 | `LOAD_EASY = "easy"` | 轻松 | `#16A34A` | 内存与显存都够 |
| 橙 | `LOAD_TIGHT = "tight"` | 勉强 | `#D97706` | 内存只到最低要求的 70% 以上 |
| 红 | `LOAD_HARD = "hard"` | 困难 | `#DC2626` | 内存低于 70% 那条线 |

常量都在 `core/ai/model_registry.py`：`LOAD_EASY` / `LOAD_TIGHT` / `LOAD_HARD`、`LOAD_LABELS`、
`LOAD_COLORS`。★ 配色只给**纯色值**，界面不用 emoji —— 细则 4l 量过 emoji 的启动代价。

#### 24.1.2 判据的唯一实现

```python
_load_level_of(model, have_ram, have_vram) -> str     # core/ai/model_registry.py:866
```

判定顺序（**别在界面里再写第二份**）：

1. `need_ram = float(model.min_ram_gb or 0.0)`，`need_vram = _required_vram_gb(model)`；
2. `vram_ok`：没声明 `minVramGb` → 真；否则要求显存**探到了**且 ≥ 需求；
3. `ram_ok`：`have_ram is None` → **真**；否则 `have_ram + 1e-9 >= need_ram`；
4. `ram_ok and vram_ok` → `LOAD_EASY`；
5. 内存**探不到** → `LOAD_EASY`（见 24.1.3）；
6. `have_ram + 1e-9 >= need_ram * RAM_TIGHT_RATIO` → `LOAD_TIGHT`；
7. 否则 `LOAD_HARD`。

`RAM_TIGHT_RATIO = 0.7`（`core/ai/model_registry.py:133`）。

对外两个入口：`load_level(model, system=None, *, ram_gb=None, vram_gb=None)`（:918）与
`load_note(model, system=None, *, ram_gb=None, vram_gb=None)`（:957）。
**探测最多一次**，而且**不声明显存的条目不启 `nvidia-smi`**（省一次子进程）。

#### 24.1.3 "不知道"不许写成"是 0"

* **内存探不到 → 一律放行**（`have_ram is None` 判 easy）。理由：判成困难会让探测失败的机器
  **一条都勾不上**，功能直接不可用。
* **"显存未知" ≠ "内存未知"**：显存探不到时按 `RAM_TIGHT_RATIO = 0.7` 判，不按"没有显存"判。
* `load_note()` 照实写：内存没探到时写「未探测到本机内存 / 需要 N GB，按最低要求估算」，
  **不写 `0 GB`**。

#### 24.1.4 默认勾选：只认"轻松"

```python
default_checked(models, *, ram_gb=None, vram_gb=None) -> list[str]   # :770
```

★ **语义在 v1.9 二期有意改过**：以前是"清单里标了 `defaultCheck` **且**内存够"，
现在是"**本机跑它轻松**"。清单里的 `defaultCheck` 降级成「推荐」角标 —— 一个模型不会因为
标了它就在非轻松状态下被预勾。细则第 31 节那句旧话已被 §33 取代。

`ModelChoice`（`core/ai/model_registry.py:1020`）上的对应属性：`checked_by_default`
（`load_level == LOAD_EASY`）、`load_text`、`load_color`、`runnable`（easy 或 tight）、
`selectable`（＝`memory_ok`）、`status_text`。

#### 24.1.5 两条闸门别搞混

| 字段 | 管什么 | 不满足时界面怎么表现 |
|---|---|---|
| `memory_ok`（内存闸门） | 能不能**跑** | 该行 `flags` 里**没有 `ItemIsEnabled`** —— 整行不可选，不只是不勾（`ui/model_center_dialog.py:610-611`） |
| `load_level`（档位提示） | 跑起来**顺不顺** | tight 仍可勾；hard 行下载按钮置灰 + 气泡说明 |

内存闸门的兜底规则（`check_memory(model, *, ram_gb=None)`，:746）：`need <= 0` → 放行并说明
「这个模型没有声明内存要求」；探不到本机内存 → 放行并说明「没测到本机内存，先放行（装之前
自己看一眼内存）」。★ **`minRamGb` 写成 `"8GB"` 要认得出**；认不出必须给中文警告，
**不能退化成 0**（`need <= 0` 就放行等于没闸门）。

#### 24.1.6 卸载、重试、兜底

* **卸载只许用户主动点**：确认框文案逐字为
  `UNINSTALL_CONFIRM_TEXT = "卸载后将无法使用 AI 功能，确定？"`（`ui/model_center_dialog.py:116`，
  注释写明"一个字都不许改"）；确认后 `delete_model()` + `forget_installed()`。
* **绝不自动下载**；下载失败**重试 1 次**，仍失败 → 标红 +「复制链接」兜底（`_on_copy_link`）。
* 装没装好**以磁盘为准**：`installed.json` 只是账本，`merged_with_local()` 让磁盘上真有的
  `.gguf` 优先；写账本的门 = `size` 差在 `SIZE_TOLERANCE`（0.01，下限 4096 字节）以内**且**
  sha256 对得上。

#### 24.1.7 机器探测：`core/system_info.py`（零第三方依赖）

| API | 说明 |
|---|---|
| `memory_status() -> tuple[float, float] \| None`（:105） | `ctypes` 调 `GlobalMemoryStatusEx`（`_MEMORYSTATUSEX`，:84），返回（总量 GB，可用 GB） |
| `total_ram_gb()`（:129）/ `available_ram_gb()`（:139）/ `logical_cpu_count()`（:145） | 单项读数 |
| `gpu_infos(*, timeout=GPU_TIMEOUT_S)`（:221） | 起 `nvidia-smi`（`GPU_EXE`，:65；`GPU_TIMEOUT_S = 5.0`）查 `name,memory.total` |
| `discrete_gpu_vram_gb()`（:248） | 独显显存（GB）；没有独显给 `None` |
| `snapshot(*, force=False, probe_gpu=True)`（:332） | 带缓存的整机快照 → `SystemInfo`（`total_ram_gb` / `available_ram_gb` / `cpu_count` / `gpus` / `probed_gpu`） |
| `clear_cache()`（:359） | 清缓存（测试用） |
| `describe_system(*, probe_gpu=True)`（:365） | 给人看的一句话 |

**本机实测**（v1.9 二期收尾时）：`describe_system()` =「内存 15.4 GB，可用 4.4 GB，
24 个逻辑核，NVIDIA GeForce RTX 5070 Ti Laptop GPU（11.9 GB 显存）」；`snapshot()` =
`total_ram_gb = 15.376502990722656`、`available_ram_gb ≈ 4.4 ~ 4.6`（会浮动）、`cpu_count = 24`、
`gpus = (GPUInfo(name="NVIDIA GeForce RTX 5070 Ti Laptop GPU", vram_gb=11.9404296875, source="nvidia-smi"),)`。
★ 显存 11.94 GB = **12227 MiB**。

#### 24.1.8 判据

`tests/test_model_registry.py`（109 用例：清单解析、内存闸门、三档判定、账本合并）+
`tests/test_model_center_enhanced.py`（47 用例：默认勾选语义、困难行不可选、卸载确认、
失败重试与复制链接）+ `%TEMP%\tl_v19_ui_test.py`（假 `fetch_model_list` /
`merged_with_local` / `download_exe`，并且**量像素**）。

### 24.2 AI 推理引擎（细则 §34）

**一句话**：本地跑量化模型，**离线**、**零 HTTP import**；引擎不在就**明确说清楚** ——
绝不静默失败、绝不偷偷走云端。

#### 24.2.1 四条设计约束（模块文档字符串里就写着）

1. **全离线**：`main._network_policy_report` 静态扫 `core/ai/*.py`，出现真的 `urllib` /
   `requests` / `socket` / `http` import 就 FAIL；
2. **import 期绝不 import `llama_cpp`**：它是可选依赖，只有 `LocalModelEngine.load()` 里那句
   `_import_engine()` 会碰它，装不上就抛 `InferenceUnavailable`；
3. **引擎不可用绝不返回空串**：`generate()` / `stream()` 一律抛 `InferenceUnavailable`；
4. **零 Qt**。

#### 24.2.2 公开 API（`core/ai/inference.py`，`__all__` 就是这张表）

| 名字 | 位置 | 说明 |
|---|---|---|
| `ENGINE_MODULE = "llama_cpp"` | :59 | 可选依赖的模块名 |
| `DEFAULT_N_CTX = 2048` / `DEFAULT_MAX_TOKENS = 512` / `DEFAULT_TEMPERATURE = 0.7` | :63 / :66 / :69 | 默认参数 |
| `NO_ENGINE_MESSAGE` / `ENGINE_READY_MESSAGE` / `ENGINE_INSTALLED_MESSAGE` | :73 / :79 / :82 | 三句中文状态文案 |
| `USABLE_LEVEL_KEYS = frozenset({"easy", "tight"})` / `USABLE_LEVEL_WORDS = ("轻松", "勉强")` | :86 / :87 | 哪些档位算能跑 |
| `class InferenceUnavailable(RuntimeError)` | :101 | 唯一的失败类型 |
| `engine_available() -> tuple[bool, str]` | :114 | **只用 `importlib.util.find_spec` 探一探，不 import**；第二个返回值是中文原因 |
| `_import_engine()` | :140 | **全模块唯一碰 import 的地方** |
| `friendly_error(exc) -> str` | :165 | 翻成人话，**绝不含 pip / conda 这类包管理指令** |
| `class LocalModel` | :188 | `size_text`（:212）/ `usable`（:224）/ `display`（:239） |
| `list_local_models(dest_dir=None) -> list[LocalModel]` | :347 | 只列 easy / tight 的本地模型 |
| `class LocalModelEngine` | :416 | 见下 |

`LocalModelEngine`：`__init__(self, model_path, *, n_ctx=DEFAULT_N_CTX, n_threads=None, chat_format=None)`
（:430）；属性 `model_path`（:452）/ `is_loaded`（:457）/ `n_ctx`（:462）/ `chat_format`（:466）；
`load()`（:470，**幂等**）；
`generate(prompt, max_tokens=DEFAULT_MAX_TOKENS, temperature=DEFAULT_TEMPERATURE, *, stop=None) -> str`
（:514）；`stream(同签名) -> Iterator[str]`（:543，**立刻**判"没加载"，不拖到第一次 `next()`）；
`unload()`（:560）/ `close()`（:574）。

#### 24.2.3 界面（`ui/chat_dialog.py`）

| 项 | 值 |
|---|---|
| 入口 | 主窗 `ui/main_window.py:319` 的 `open_chat(self)`；档案页的「AI 侧写」也走它 |
| ★ 冻结接口 | `open_chat(parent, *, system_prompt=None, initial_prompt=None, prefer_model=None)`（`ui/chat_dialog.py:851`）—— **签名冻结，不许改** |
| 历史落盘 | `CHAT_HISTORY_FILE = "chat_history.json.enc"`（:78）—— 应用级加密（`core/user_store`），**明文不落盘**（红线 3）。任务书里写的 `cache/chat_history.json` 与红线冲突，**以红线为准** |
| 历史结构 | `HISTORY_SCHEMA = 1`（:81）；角色 `ROLE_USER = "user"` / `ROLE_ASSISTANT = "assistant"`（:96-97） |
| 上下文上限 | `MAX_CONTEXT_TURNS = 12`（:87）/ `MAX_PROMPT_CHARS = 4000`（:90）/ `MAX_TURNS_PER_DAY = 200`（:84） |
| 线程 | 生成跑在 `_ChatWorker(QThread)`（:191）里 —— 主线程不阻塞；提交入口 `submit(text) -> bool`（:674） |
| 引擎不可用时 | **窗口照样开**，只禁用输入，不弹一串模态框 |
| 导出 | `export_text`（:770）/ `history_as_text`（:791）/ `messages`（:805） |

★ 界面文案不许出现 Markdown 记号（细则第 24 节）—— 判据 `%TEMP%\tl_label_lint.py`。

#### 24.2.4 判据

`tests/test_inference.py`（44 用例：引擎缺失时的降级、懒 import（import 期不许出现
`llama_cpp`）、`generate` / `stream` 的失败都抛 `InferenceUnavailable`、不返回空串）。

### 24.3 档案合并与成绩覆盖（细则 §35）

**一句话**：v1.9 二期要"逻辑表"这套 API（表名、字段、删除语义），但**底层还是应用级加密的
JSON**，**不上明文 sqlite**（红线 3）。

#### 24.3.1 表、字段、主键

| 项 | 值 | 位置 |
|---|---|---|
| 成绩历史表 | `TABLE_GRADE_HISTORY = "grade_history"` | `core/database.py:77` |
| 学生档案表 | `TABLE_STUDENT_PROFILES = "student_profiles"` | `core/database.py:79` |
| 成绩历史落盘 | `GRADE_HISTORY_FILE = "grade_history.json.enc"` | :82 |
| 学生档案落盘 | `PROFILE_FILE = "student_profiles.json.enc"` | :83 |
| 字段 | `GRADE_HISTORY_FIELDS = ("student_id", "semester", "course_name", "score", "credit", "import_batch_id", "imported_at")` | :86 |
| 主键 | `GRADE_HISTORY_PK = ("student_id", "semester", "course_name")` | :96 |
| 覆盖 / 跳过 | `USE_OVERWRITE = "overwrite"` / `USE_SKIP = "skip"` | :99 / :100 |

★ `student_name` **只给弹窗显示用，不落库**（表里没有这一列）。

#### 24.3.2 `GradeHistoryDB.apply()` 的语义

```python
apply(records, *, semester, batch_id, policy=USE_OVERWRITE, on_conflict=None) -> dict[str, int]
# core/database.py:270
```

* 返回值三个键：`{"overwritten": n, "inserted": m, "skipped": k}`。`overwritten` 只数**真的删掉了
  旧记录**的行，`inserted` 只数**真的写进去了**的新行，`skipped` 数因为跳过策略没写的行；
* `on_conflict` 给了就**每个学生问一次**：`ConflictChooser = Callable[[list[ConflictQuestion]], dict[str, str]]`
  （:103），问题对象 `ConflictQuestion(student_id, student, semester, existing)`（:106）；
* ★ 回调**漏掉的学生按跳过处理**（最保守）；回调**抛异常 → 整批跳过，一个字都不写**；
* ★ **没有冲突的学生按 `policy` 直接写** —— 第一版这里写反了，导致"没有冲突的导入什么都不写"，
  `core/database.py:356` 附近的注释记着这个坑；
* `semester` / `batch_id` 空、`policy` 不认识 → 抛 `ValueError`；
* 其余 API：`rows`（:219）、`semester_rows(student_id, semester)`（:249）、
  `has_semester(...)`（:259）、`students_in(semester)`（:263）、`clear()`（:407，**只清
  `grade_history`**，班级快照与归档不动）。

#### 24.3.3 界面：四个按钮与那句结束文案

* 冲突弹窗（`ui/pages/analysis_page.py:371-373`）：「检测到学生 {姓名} 已有 {学期} 成绩，
  是否覆盖？」+ 四个按钮 **覆盖 / 跳过 / 全部覆盖 / 全部跳过**；
* 结束弹窗（`ui/pages/analysis_page.py:520-524`，逐字）：**「覆盖 N 条 / 新增 M 条 / 跳过 K 条」**
  （N / M / K 就是上面那三个计数）；
* 语义：**覆盖 = 删旧写新**；**跳过 = 保留旧记录、该行不导入**（不静默丢数据）。

★ 德育分批量导入那边是另一套文案（`core/import_workers.py` 的 `ImportSummary.as_text()`：
「成功 … 行（新增 … / 覆盖 …）」「跳过 … 行（其中空行 …）」），两处别互相抄。

#### 24.3.4 学生档案与档案页

`class ProfileStore`（`core/database.py:487`）：`side_text(student_id)`（:519）、
`all_profiles()`（:527）、`save_side_text(student_id, text)`（:532）、`current_username()`（:568）。

档案页两个标签页（`ui/pages/profile_page.py:759-760`）：
「**成绩明细**」（按学期折叠，学期顺序取自 `SEMESTER_ORDER`，**空 ≠ 0** —— 空格子就是空）
与「**总评与侧写**」（**只显示有真源的平均分 / 加权均分 / GPA / 排名**，没有真源就不编）。

「AI 侧写」按钮（`ui/pages/profile_page.py:1396`）：**懒 import** `open_chat()`，包在
`try/except` 里（没装引擎时只提示、不崩），侧写存进加密库；没登录时提示
「侧写暂时存不进加密库（没登录？）」（:1418）；空态提示
`SIDE_TEXT_EMPTY_HINT = "还没有侧写。点右上角的「AI 侧写」生成。"`（:145）。

★ **页面不许挂 `QGraphicsEffect`** —— 细则 4b（会缓存 pixmap、整页画成空白）与第 17 节
（切页抖动）都是实测过的。

#### 24.3.5 判据

`tests/test_grade_overwrite.py`（36 用例：覆盖 / 跳过 / 全部覆盖 / 全部跳过、冲突回调抛异常
时整批不写、主键去重、空参数报错）+ `tests/test_profile_merge.py`（28 用例：档案合并与两个
标签页的数据源）。

---

## 二十五、v1.9.1 紧急修复：现行规格与判据

v1.9.1 **不新增业务能力** —— 它把 v1.9 上线后暴露的七个问题修掉，顺手结清三笔旧账
（版本号 / 迁移跳、`CHECK_MODULES` 漏登记、`delete_user()` 的 `OSError`）。逐条的
现象 / 根因 / 修法 / 判据在仓库根 **`CHANGELOG_v1.9.1.md`**；**本节只记现行规格**。

**版本与迁移**：`core/version.py` 的 `CURRENT_VERSION` = **`"1.9.1"`**（1.9 → 1.9.1）；
`core/migrator.py` 的 `_STEPS` 补一跳 `("1.9", "1.9.1", _lift_1_9_to_1_9_1)` —— 函数体
只有 `return data`，照细则 **§23b**（**升版本就必须补一跳，哪怕数据结构没变**）。
老库**零转换**：`audit/grade_changes.json.enc` 与 `gpa_settings.json.enc` 都是**新建载荷**，
读到"没有这个文件"就当空。★ 界面里的版本号**一个字都没改** —— 三处全从 `core.version`
推导（细则 §23a / 铁律 10）。

### 25.0 ★ 规格例外：`grade_history` / 侧写走**应用级**加密（Owner 已拍板）

**这是一条正式记录的例外。它与细则 §16 那句「成绩绝不许往应用级里塞」冲突时，以本条为准。**

* 决定：**Owner 在 v1.9 二期拍板** —— 「**成绩加密方案 C：应用级加密 + 审计日志**」。
  `core/database.py` 的两份载荷 `grade_history.json.enc`（成绩历史库）与
  `student_profiles.json.enc`（学生侧写 / 总评与侧写）落在**应用级**（`core/user_store`），
  **不需要密码**即可读写。
* 为什么只能这样：档案页要"登录进来就能看历史"，而**自动登录只有 session token、没有
  密码**，库密钥解不开（§16 那条分工的同一条道理）—— 走密码级的话，自动登录的用户看到
  的是**空档案**。
* **例外只到这里为止**：§16 的旧底线对其余落点**照旧生效** —— 单次导入的 `grades`
  原始库、意愿标签等**仍然只走密码级**；不许拿这条当"成绩可以随便塞应用级"的通行证。
* 代价用**审计日志**抵（25.5）：应用级成绩库的每一次写 / 覆盖 / 删都留痕，
  且**只记"谁在什么时候动了哪条"，不记分数**。

### 25.1 模型中心：卡片流（细则 §33 的界面侧）

`ui/model_center_dialog.py` 从"表格 + 复选"改成**卡片流**：`ModelCard` +
`QScrollArea` + `QGridLayout`（**3 列**）、按 `group` 分组、悬浮**上移 2px + 阴影**、
点选 **2px `#0078D4` 边框**、已安装**绿徽章** + `×` 卸载、不可用行（🔴）**整行不可选**
并挂气泡说明、底部按钮「**下载选中（N）**」实时显示条数。

★ 数据侧规则**一个字没改**（细则 §33 仍然全量生效）：负载三档、默认**只勾 🟢**、
**内存探不到一律放行**、装没装**以磁盘为准**。

判据：`tests/test_model_center_card.py`（**36 用例**）—— 卡片结构 / 分组 / 选中态 /
徽章与卸载入口 / 🔴 不可选 + 气泡 / 按钮计数。

### 25.2 档案页第三标签页「AI 辅导」（细则 §34）

`ui/pages/profile_page.py:1299` `self._tabs.addTab(self._build_chat_pane(), "AI 辅导")`。
结构 = **学生卡 + 只读历史 + 输入区**；后台线程**流式**返回（工作线程契约与
`ui/chat_dialog.py` 一致 —— 它是 `ChatDialog` 的**姊妹实现**，见 25.9）。

* **系统提示词注入**：该学生的成绩 / 德育 / 侧写以 **JSON** 原样注入（不做自然语言摘要
  —— 数字与空值都保持原样，**空 ≠ 0** 在提示词里也是空）。
* **历史落盘**：`u_<uid>\cache\chat_history_<学号>.json.enc`
  （`CHAT_HISTORY_PREFIX = "chat_history_"`，:204）。★ 文件名**按学号**不按姓名
  （细则 §9：同名学生会串号）；**没学号**才退回一份共用文件。★ 明文聊天记录
  **绝不落盘**（红线 3）。
* **降级**：缺模型 → 「请先在模型中心下载模型」+ 跳转按钮；缺引擎 → 给**中文原因**
  （§34 的"明确降级，不许静默失败、不许偷偷走云端"）。
* 「总评与侧写」补全：**生成 → 可编辑 → 保存**闭环。

判据：`tests/test_profile_ai.py`（**33 用例**）。

### 25.3 单条删除（成绩 / 德育 / 侧写）

* 数据层（`core/database.py`）：`GradeHistoryDB.delete_record(student_id, semester,
  course_name)`（:500）、`delete_semester(student_id, semester)`（:520）、`clear()`（:488）
  —— **都返回删除行数**；`ProfileStore.clear_side_text(student_id)`（:898）、
  `clear_all()`（:918）。
* 确认文案：「**确定删除此条记录？此操作不可恢复。**」；删掉某学期**最后一条**成绩时
  追加「**该学期已无成绩，是否同时删除学期记录？**」（不追问就会留下一个点进去什么都没有
  的空学期壳）。

判据：`tests/test_grade_delete.py`（**74 用例**，含数据层 / 界面 / 审计 / GPA）。

### 25.4 「删除成绩库」：判据 + 接线（细则 §35）

* **判据只有一条**：`core.database.library_inventory()`（:993）返回的 **`has_data`**
  = `bool(grade_rows or profile_rows or files)`（:1066）—— **不算 `audit_rows`**
  （审计日志要留着，它本身就是"删过什么"的凭据）。旧的"拿文件名当判据"会说假话。
* **删除动作全在数据层**：`core.database.clear_library()`（:1070，可单测）；设置页只做
  `library_inventory()` → **两次确认** → `clear_library()`（`ui/pages/settings_page.py`
  :1055 / :1093），删完把清单如实报出来。
* **删完发信号** `library_cleared(int, int, int)`（`ui/pages/settings_page.py:144`，
  发在 :1113；三个数 = 成绩行数 / 侧写份数 / 文件数）。
* **主窗接线**：`ui/main_window.py:299` 连到 `_on_library_cleared`（:330）—— 用
  `getattr(target, name, None)` + `callable()` 探 `profile_page.show_no_data` /
  `archive_page.reload` / `scholarship_page.reload_classes`；刷新失败**只
  `traceback.print_exc()`、不弹窗**（§18：数据已经删干净了），并打一行汇总日志。
* **档案页的空钩子**：`ui/pages/profile_page.py:1114 show_no_data()` —— 名单是
  `set_roster()` 推进内存的，清库不会自己收回去；它显式清空名单 / 载荷 / 谈话状态并显示
  「暂无数据：成绩库已清空，先在「📊 智育分析」导入成绩表。」（**只动显示状态**，
  不碰 AI 辅导与侧写的既有逻辑）。
* ★ **智育分析页不接这个刷新**：它的表格是"本次导入的内存结果"，页面上没有"重新读库"
  的入口（`set_user()` 只清 `_archive` / `_grade_decisions`）。

### 25.5 审计日志 `audit/grade_changes.json.enc`

* `class GradeAuditLog`（`core/database.py:659`，`filename = AUDIT_FILE` :678）；
  `AUDIT_DIR = "audit"`（:120）、`AUDIT_FILE = f"{AUDIT_DIR}/grade_changes.json.enc"`
  （:122）、`TABLE_GRADE_AUDIT = "grade_audit"`。
* **字段**：`at` / `operation` / `student_id` / `semester` / `course_name` / `count`。
  `AUDIT_OPERATIONS = (OP_INSERT, OP_OVERWRITE, OP_DELETE)`（:131，不在白名单的 operation
  直接拒收）；`AUDIT_MAX_ENTRIES = 2000`（:124，超了砍最旧的）。
* ★★ **不记分数**：审计只回答"谁在什么时候动了哪条记录"，`score` **一个字节都不进**审计
  文件 —— 成绩本体只在成绩库里，审计是最小化的旁证（也是 25.0 那条规格例外的代价）。
* 写在**应用级**（`u_<uid>/audit/…json.enc`），所以 `delete_user()` 会连着它一起清（25.7）。
* ★ **坏了只降级为警告**：`record()` / `record_many()` 失败只 `warnings` 并返回
  `None` / `[]` —— **审计不许挡住用户删记录**；`changes()` 读到坏文件返回 `[]`。
* ★ **目前只写不读**：没有界面入口（`changes()` 是留给以后 / 脚本的只读查询 API，
  见 25.9 未做）。

### 25.6 GPA 换算方案（`core/gpa.py`）

设置页提供六套预设。原默认方案 `standard4` 显示为「细分 4.0（原方案）」，仍使用同一张换算表。

| 最低分（含） | 90 | 85 | 82 | 78 | 75 | 72 | 68 | 64 | 60 | 0 |
|---|---|---|---|---|---|---|---|---|---|---|
| 绩点 | 4.0 | 3.7 | 3.3 | 3.0 | 2.7 | 2.3 | 2.0 | 1.5 | 1.0 | 0.0 |

其他预设为标准 4.0 四档、标准 5.0 线性、4.3 制、WES 中国参考、五级制。
用户可创建、编辑和删除最多十个自定义方案，选择分档或线性规则并试算单科绩点。
分档下限严格递减且末档为 0，绩点随分数单调不减。线性结果在设置的上下限内。
等级映射适用于已有文字成绩的调用方及试算。现有成绩表导入仍要求数字成绩。

GPA 按计入课程的学分加权。空白成绩和无效学分跳过，实录 0 分以 0 绩点计入学分。
没有可计入的课程时显示空值。显示小数位数只影响界面和侧写文字。

每个账户的 `gpa_settings.json.enc` 保存方案 ID 和自定义规则，旧载荷可直接读取。
删除在用方案时，规则与默认选择一起保存。设置页保存成功后发送信号，
个人专属侧写和学期侧写用同一方案刷新数值并显示方案名。

测试覆盖旧档位、六套预设、校验边界、加密读写和两个侧写页的联动，
见 `tests/test_grade_delete.py` 和 `tests/test_gpa_schemes.py`。

### 25.7 附带修复（三笔旧账）

1. **`core/crypto_store.delete_user()`**（:835）：旧写法结尾 `user_dir.rmdir()` ——
   只要 `u_xxx/audit/` 子目录存在就抛
   `OSError: [WinError 145] 目录不是空的`，而且异常发生在 `save_users()` **之前**，
   结果是"**载荷删了、账户记录还在**"。现在按**深度倒序** `rglob`：目录 `rmdir()`、
   文件 `unlink()`，单个失败 `except OSError: continue`（删不掉的**不报成删掉了**）；
   最后 `user_dir.rmdir()` 包在 `try/except OSError: pass` 里（**清不掉空壳不算失败**，
   账户记录照样移除）。**签名与"删账户"语义未变。**
2. **`main.py` 的 `CHECK_MODULES` 补 `core.gpa`**（42 → **43** 项）—— 自检的模块导入闸门
   要能发现新模块坏了。
3. **版本号 + 迁移跳**（见本节开头）。

### 25.8 导入「核对提取结果」：QSplitter + `ui_state.ini`

* `ui/review_dialog.py`：横向 `QSplitter`，默认 `_DEFAULT_SIZES = (700, 300)`（≈ 0.70，:69），
  窗口初始 `_DEFAULT_SIZE = (1000, 700)`，单栏最小 `_MIN_PANE_WIDTHS = (280, 200)`（:72），
  `setStretchFactor(0, 7)` / `(1, 3)`；**右栏套 `QScrollArea` 自己滚动**；表头 `Interactive`
  + `minimumSectionSize = MIN_COLUMN_WIDTH = 72`（:60），初始列宽
  `_COLUMN_WIDTHS = (72, 260, 96, 84, 150, 150)`（:63）。
* 拖动位置**记在应用级 ini**：**`%LOCALAPPDATA%\SGMS\ui_state.ini`**，键
  **`grade_import/splitter_state`**（`SPLITTER_KEY` :75，`_STATE_FILE_NAME = "ui_state.ini"`
  :78，`state_path()` :106）—— 用 `QSettings(IniFormat)` **显式指路径**，
  **刻意不用注册表**（红线 2）。`saveState()` 在 :403，`restoreState()` 在 :381
  （读不出来 / 长度不对 → 退回 `_DEFAULT_SIZES`，:397）。

判据：`tests/test_import_review_ui.py`（**50 用例**）。

### 25.9 v1.9.1 判据汇总 / 两处差异 / 未做

| 测试文件 | 用例数 | 覆盖 |
|---|---|---|
| `tests/test_model_center_card.py` | **36** | 卡片流结构 / 分组 / 选中态 / 徽章 / 🔴 不可选 |
| `tests/test_profile_ai.py` | **33** | 档案页 AI 辅导 / 侧写闭环 |
| `tests/test_grade_delete.py` | **74** | 单条删除 / 删库判据 / 审计日志 / GPA |
| `tests/test_import_review_ui.py` | **50** | QSplitter / ini 落点 / 列宽 |

四份合计 **193** 用例（`--collect-only` 实测）。另跑
`main.py --selfcheck` → **RESULT: ALL OK**；
`pytest tests/test_version_migration.py tests/test_manifest.py tests/test_profile_merge.py -q`
→ **119 passed**。

**与任务书字面的两处差异（有意为之，不是漏做）**：

1. **GPA 落在新建的 `core/gpa.py`**，**没有**写进 `core/calculator.py` —— 后者是铁律 1 的
   封板文件（`main.FROZEN_FILE_SHA256`，细则 §27f），往里加一行就要解冻铁律 1。
2. 删掉的是**全局** AI 助手入口（主窗顶栏按钮 + `_open_chat_assistant`），
   **`ui/chat_dialog.py` 的 `ChatDialog` 类保留**为内部组件（细则 §34 的冻结接口
   `ui.chat_dialog.open_chat(...)` 签名不许改），档案页「AI 辅导」是它的**姊妹实现**
   —— 两者工作线程契约一致。

**未做 / 待定**（记录在案，不是待办清单）：

* **审计日志只写不读** —— 没有界面查看入口，`GradeAuditLog.changes()` 是留给以后 /
  脚本的只读 API。
* **模型中心的悬浮 / 阴影 / 点选边框未做人工鼠标验收** —— 目前只有结构断言 + 自动化像素
  断言（细则 4h 的"必须真的动鼠标"留给下一轮回归）。

## 二十六、v1.9.2：学生主档、两级档案页与一键装推理后端

这一版解决的是**"这个班有哪些学生"到底以谁为准**的问题，以及三个一直没闭环的入口：
档案页不能新增/删除学生、不能看单个学期的侧写、推理后端只能靠命令行手动装。

### 26.1 学生主档（`students.json.enc`）

* 唯一真源是 `core.database.StudentStore`，载荷 `students.json.enc`（应用级加密，第 16 节）。
  字段：`student_id`（`sid:<学号>`）、`name`、`class_name`、`note`、`archived`、`source`、
  `created_at` / `updated_at`。
* ★ **学号是标识不是约束**：写入口一律 `_student_id_of()` 补 `sid:` 前缀，读出来用
  `_bare_student_id()` 拆回去。两种写法混用会让同一个人在名单里出现两次（第 9 节同一条道理）。
* `add()` 撞学号抛 `DuplicateStudentError`（界面捕获后给中文提示，**不是**崩溃）；
  `update()` 只改姓名/班级/备注（要改学号必须走 26.2 的迁移）；
  `archive()` 只把 `archived` 置真（**数据一条不删**），`restore()` 反过来；
  `remove()` 才是真删（界面叫"彻底删除"）。
* **导入补档**：`upsert_import()` 没有就建、有就**只补空字段**（绝不用 Excel 里的名字
  覆盖辅导员手改过的名字）。
* 判据：`tests/test_student_crud.py`（37 项）。

### 26.2 改学号 = 全量迁移（`migrate_student_id`）

学号变了不是改一个字段，而是要把**七处**引用一起搬：

| # | 来源 | 怎么搬 |
|---|---|---|
| 1 | 成绩历史 `grade_history` | `GradeHistoryDB.rekey_student()` 重建主键；撞键（同学生同学期同课程）时保分高的一条、旧的丢并计数 |
| 2 | 总评侧写 `student_profiles.side_text` | `ProfileStore.move_student()` |
| 3 | 学期侧写 `student_profiles.semester_side` | 同上（一行一学期） |
| 4 | AI 聊天缓存 `cache/chat_history_<裸学号>.json.enc` | 文件改名（新名已存在则合并保留旧的） |
| 5 | 德育分 `class_<班>_moral.json.enc` 的 `scores` 键 | `_rename_key()` + 回写 |
| 6 | 意愿标签 `tags.json.enc` 的 `intentions` 键 | `_rename_nested()` |
| 7 | 班级快照 `class_<班>.json.enc` 里的学生键 | `rename_student_key()`（找不到就计 0，不算失败） |

* 返回 `StudentMigrationReport`（`grades` / `grade_dropped` / `profiles` / `chats` / `moral` /
  `intentions` / `files`，`total()` 与 `as_text()`），界面用它弹"迁了几条"。
* 审计记一条 `student_migrate`，`detail` 写旧学号→新学号（**不写分数**）。
* ★ 两个坑：① `ProfileStore` 在内存里有 `_cache`，**迁完必须重建实例**再读，否则读回旧键；
  ② 德育分与意愿的载荷是**嵌套字典**（`{"scores": {...}}` / `{"intentions": {...}}`），
  按顶层键改名等于什么都没改。

### 26.3 审计日志扩展

* `AUDIT_OPERATIONS` 由 3 种（`insert` / `overwrite` / `delete`）扩到 9 种：加上
  `student_add` / `student_edit` / `student_archive` / `student_restore` /
  `student_delete` / `student_migrate`（+ `semester_delete` 由 `delete_semester` 记）。
* 每条多一个 `detail` 字段（索引信息，如姓名、旧新学号）——★ **永远不写分数**
  （`tests/test_grade_delete.py` 有一条断言 `set(entry) == {at, operation, student_id,
  semester, course_name, count, detail}`，就是在守这条）。
* `AUDIT_MAX_ENTRIES = 2000` 封顶，超出丢最老的；日志损坏只警告、不清空。
* 已知：**没有界面查看器**，`GradeAuditLog.changes()` 是只读 API。

### 26.4 档案页两级视图

* `ui/pages/profile_page.py` 用 `QStackedWidget` 两层：第 0 层详情（左名单 + 右学生卡 +
  学期时间轴 + 三标签页），第 1 层学期侧写（`ui/pages/semester_side_profile.py`）。
* 名单数据来源**两级兜底**：`StudentBook.durable` 为真用主档；否则用 `set_roster()`
  推来的内存名单。★ 这一条是硬要求 —— 主档坏了不能把 v1.9.1 的名单一起弄没。
* 时间轴节点（`profile_shared.TermNode`）只列**成绩历史里真出现过的学期**，
  按 `_ordered_records()` 的顺序；点节点 = `open_semester(term)`。
* 主窗穿透：分析页双击 → `show_student()` → `ask_semester_and_open()` 弹选学期 → 第 1 层；
  清库 → `reset_view()` 把**两级都**复位（只复位一级会让用户切回去还看到上个学生的学期侧写）。
* ★ 仍然**不许挂 `QGraphicsOpacityEffect` / `QGraphicsDropShadowEffect`**（第 4b/17 节），
  三个新 UI 文件里对这两个名字只有文档字符串里的"禁止"说明。

### 26.5 清成绩库的判据与聊天缓存

* 界面判据改成 `library_inventory()["grade_rows"]`（= `grade_history` 表为空）。
  旧版查的是早已废弃的 `grades.enc`，于是出现"档案页有学生、设置页说没有成绩库"。
* `library_inventory()` 新增 `student_rows` 与 `chat_files`；`clear_library()` 在
  `with_profiles=True` 时顺带删 `cache/chat_history_*.json.enc`，并把它们写进
  `report["files"]`；`with_profiles=False` 时**保留**（谈话记录属于辅助数据）。
* 确认框必须如实写「· 该生的 AI 聊天缓存也会一并清除」——删了用户不知道是红线 3 的同类问题。

### 26.6 推理后端一键安装

* `core/ai/runtime_setup.py`（零 Qt、零 HTTP import）：`pip install --target
  %LOCALAPPDATA%\SGMS\runtime\site llama-cpp-python`，然后 `ensure_runtime_on_path()`；
  **绝不改系统 Python、不写注册表**。
* 默认带 `-i https://mirrors.aliyun.com/pypi/simple/`（`PIP_EXTRA_INDEX`）：
  国内直连 PyPI 基本必然超时（`INSTALL_TIMEOUT = 600`）。
* `find_system_python()` 只认"能跑起来"的解释器（`_probe_python` 真跑一次），
  依次试 `sys.executable` / `python` / `py -3` / 常见安装目录；**全都不是硬编码猜测**。
* 安装线程 `BackendInstallThread` 可以取消（`cancel()` 置位 + 杀进程树），
  逐行回调给界面滚动日志（最多 2000 行）；失败给中文原因 + `install_command_text()` 复制命令。
* `ui/widgets/backend_setup.py` 的三态卡片是**唯一**安装入口（AGENTS §36）；
  它 import 失败时模型中心照常打开（按"可用"处理，不误报"未安装"）。

### 26.7 判据与闸门

* 新增测试：`tests/test_student_crud.py`（37）、`tests/test_archive_navigation.py`（62）、
  `tests/test_runtime_setup.py`（41）、`tests/test_profile_navigation.py`（16）；
  `tests/test_grade_delete.py` 从 74 增至 77（聊天缓存三条）。
* `main.CHECK_MODULES` 增加 `ui.pages.profile_shared`、`ui.pages.semester_side_profile`、
  `ui.widgets`、`ui.widgets.backend_setup`、`core.ai.runtime_setup`。
* 封板四文件 sha256 **未变**；`--selfcheck` 全绿；`known_data_versions()` 到 `"1.9.2"`。

### 26.8 并发开发的两条教训

* ★ **同一个文件只能有一个写者**。这一版里 `ui/pages/profile_page.py` 同时被
  "档案页重构"和"集成接线"两个子代理认领，结果集成代理先落地了一整套两级视图（含
  `SemesterSideProfilePage`），重构代理读到旧版后准备从头重写 —— 差点把已完成的实现覆盖掉。
  **正确做法**：先由主控把目标文件落到磁盘（哪怕只有接口骨架），子代理只补测试或在**互斥**
  的文件上工作。
* ★ **契约先落磁盘再并行**。`core.ai.runtime_setup` 被两个代理各写了一套 API
  （`install()` vs `BackendInstallThread` + `backend_status()`），最后靠主控裁决保留一套、
  并让 `ui/model_center_dialog.py` 用 `try/except` 探测两端 —— 这种"探测兜底"只能是过渡，
  版本发布前必须收敛成单一契约（本版已收敛到 `runtime_setup`）。

## 二十七、v1.9.3：启动可靠性（日志 / 备份 / 登录 / 淡入 / 单文件解包）

v1.9.2 发出去之后，现场报回来四个症状。四个都不是"功能没做"，而是
**出错的时候不吭声**：程序要么卡在某个中间态，要么弹一句用户看不懂的英文。
所以这一版的主题只有一个 —— **把"静默失败"改成"要么成功，要么说清为什么"**。

### 27.1 四个症状与根因

| 症状（用户原话） | 根因 | 修法 |
|---|---|---|
| 「输入账户密码无法进入程序只会显示正在校验密码 PBKDF2 派生中」 | `_do_login` 只 `except` 了 `CryptoError` 家族；密码通过之后 `_handle_remember` / `_leave` 里任何别的异常都从按钮槽里**冒出去**。`--windowed` 的 exe 没有 stderr，Qt 那行 traceback 等于丢进黑洞，界面就永久停在「PBKDF2 派生中」 | 密码通过之后的每一步整体 `except Exception`：落日志（含完整 traceback）+ 弹窗 + 状态改回 + **解锁 `_leaving` 允许重试** |
| 「密码错误倒是可以正常显示」 | 同上 —— 错密码走的是 `WrongPasswordError` 分支，本来就有文案。**这条反而证明程序没崩，是"对的那条路"缺兜底** | —— |
| 「旧版迁移数据报异常但不影响程序打开」 | `backup_vault()` 对整个数据目录 `copytree`，而现场有 1.1 GB 模型 + 两份 GB 级历史备份；拷贝期间被占用就整次迁移失败（旧数据没坏，所以程序照常打开） | 备份**跳过** `models` / `runtime` / `logs` / `cache`（都可重建），并给出"备份了什么、为什么快"的说明 |
| 「点击运行 exe 显示 cannot create tempdirctor」 | PyInstaller 单文件启动器要先把自己解包到 `%TEMP%\`；本机的安全策略拦这一步（同一个 hello-world 单文件包同样失败） | 打包加 `--runtime-tmpdir "."`：**解到 exe 自己所在目录**，不碰 `%TEMP%` |
| 「登录界面有多余线条」 | 未定位（见 27.6 的说明） | 圆角半径按"父级描边 1px → 子级小 1px"统一；**需要用户截图才能精准修** |

### 27.2 运行期日志：`core/applog.py`

零依赖、不联网，只做四件事：

* `write(tag, message)` —— 关键步骤各写一行（`boot` / `login` / `flow` / `migrate` / `prewarm` / `crash`）。
* `install_excepthook()` —— 未捕获异常先落盘，**再**交给原来的钩子（开发时照样看得见栈）。
* `install_faulthandler()` —— 线程栈 dump 到 `logs/fault.log`，真卡死时能取证。
* `tail(lines)` —— 错误弹窗里直接给用户看最后几行。

★ 三条硬约束：

1. **日志永远不许抛**。写不进去（目录只读、磁盘满、路径是个文件）一律 `except Exception: pass` ——
   日志把程序搞崩就荒唐了。
2. 位置固定在 `<数据根>/logs/app.log`（默认 `%LOCALAPPDATA%\SGMS\logs\`），超过 512 KB 滚成 `.1`。
3. **不进备份**（见 27.3）—— 它是恢复过程里最该被覆盖的东西之一。

### 27.3 迁移备份：可重建的目录不该拖慢甚至拖死迁移

`backup_vault()` 原来只跳过"已有的备份"和 `*.tmp`。现场数据目录里：

* `models/` 1.1 GB（一个 1.5B 的 gguf）；
* 每个历史备份各 1.1 GB（`backup_v1.8.1_*` / `backup_v1.9_*`）。

于是"点一次迁移"要拷 GB 级数据，几十秒起步，中途被杀软扫一下就可能失败。
现在 `SKIP_DIR_NAMES = {"models", "runtime", "logs", "cache"}` 一律不进备份 ——
它们**都能重建**（重新下载模型 / 重装后端 / 日志本来就可丢 / 缓存随时可清），
而真正不可再生的 `users.json`、`app.salt`、`u_*/`（成绩、档案、侧写、主档）一个字都不省。

★ 判据：`tests/test_startup_robustness.py::test_备份跳过可重建的大目录` 造一个"像真的"
数据目录（五个目录各放一个 payload），断言备份里**没有**这四个目录、而核心密文**逐字节相同**。

### 27.4 登录：密码对了也必须能进得去

`ui/login_window._do_login()` 现在的结构：

```
校验密码 → [三种 CryptoError 分支：原有文案]
        → 密码通过：写一行登录日志
        → try: _handle_remember() + _leave()
          except Exception: 落完整 traceback + 状态改红 + 弹窗（附日志路径）+ 解锁重试
```

另外 `_leave()` 里挂了 `LEAVE_FAILSAFE_MS = 1600` 的看门狗：淡出动画如果因为任何原因
不回调（窗口被隐藏、显示器休眠、动画对象被回收），`_force_leave()` 会把 `logged_in` **补发一次**
（且只发一次 —— `_left` 标志位保证幂等）。

★ 判据（`tests/test_startup_robustness.py`，5 条）：密码通过后人为让 `_handle_remember` 抛
`RuntimeError` → 不许发 `logged_in`、`_leaving` 必须复位、状态行与弹窗都要有、日志里要有 traceback；
错密码的既有行为不许被改坏；正常路径发一次；看门狗在"动画不回调"时补发一次、在正常路径上不重复发。

### 27.5 主窗淡入：透明度卡在 0 也是"进不去"

`ui/main_window` 构造时 `setWindowOpacity(0.0)`，靠 `show_and_fade_in()` 的 200ms 动画拉回 1。
动画被任何东西打断（最小化、远程桌面、合成器抽风），窗口就是**"已显示但全透明"** ——
用户看到的是"点了登录，程序没出来"。

现在多了一个 `FADE_IN_FAILSAFE_MS = 900` 的看门狗：到点 `windowOpacity() < 0.99` 就直接补成 1，
并写一行 `flow` 日志（"淡入看门狗介入：opacity=0.00"）。900ms 是动画时长的 4 倍多，正常路径碰不到。

### 27.6 单文件 exe 解包失败：`--runtime-tmpdir` 的实测结论

现场：双击 `dist\transcript-lens.exe` 弹一个标题为 **Error** 的原生对话框，进程随即消失。
用控制台版单文件包（`-ShowConsole`）接住 stderr，逐字是：

```
[PYI-19100:ERROR] Could not create temporary directory!
```

★ 这是 **PyInstaller 启动器**在 Python 起来之前报的错，应用层完全插不上手 ——
所以要修的是"解包到哪"。

实测矩阵（同一个 exe，只改 TEMP / 解包根）：

| 解包位置 | 结果 |
|---|---|
| `%TEMP%\` | ✗ `Could not create temporary directory!`（exit -1） |
| 用户目录根、桌面、`AppData\Local\*` | ✗ 同上 |
| **项目目录树内**（`dist\_tmp`、`<repo>\_MEI*`） | ✓ 正常（exit 0） |
| **`--runtime-tmpdir "."`（解到 exe 所在目录）** | ✓ **在 `%TEMP%` 和用户目录根都是 exit 0** |

对照组：同样条件下一个 8 MB 的 hello-world 单文件 exe 报**一模一样**的错 ——
与本项目代码、打包参数无关，是本机策略在拦"未签名程序在常见目录创建解包目录"。

所以 `build_exe.ps1` 的 release / console 目标现在固定带 `--runtime-tmpdir $RuntimeTmpDir`
（默认 `"."`，见脚本 `.NOTES`）。★ 两个边界必须记住：

1. 参数里的相对路径是相对**启动时的工作目录**。双击时 CWD 就是 exe 所在目录（Explorer 的行为），
   所以正常双击没问题；但从别的目录命令行启动、或快捷方式把"起始位置"改到别处，就会落到那个目录。
2. **不支持环境变量**（写 `%TEMP%` 会被当字面量），而且**上级目录必须已存在** ——
   指 `_tmp` 这种不存在的子目录会直接失败（实测）。

### 27.7 判据清单

| 文件 | 覆盖 |
|---|---|
| `tests/test_startup_robustness.py`（10 条） | 日志落盘/读回/不可写不炸/滚动；备份跳过四目录且核心密文逐字节一致；登录口令通过后异常被兜住、错密码行为不变、看门狗补发且幂等 |
| `tests/test_version_migration.py` | 版本链 `1.0 → 1.9.3` 九跳齐全 |
| `main.py --selfcheck` | `core.applog` 已进 `CHECK_MODULES`（50 个），docs 白名单 5 份 |
| `build_exe.ps1 -Both` + exe `--selfcheck` / `--bootcheck` | 打包与启动时序 |

### 27.8 未完成 / 待用户确认

* **登录界面「多余线条」没有定位到**。离屏渲染在 100% 和 150% DPI 下都拍过：
  深色品牌区、1px `#E2E8F0` 描边、14px 阴影留白、分隔线（248px 宽 1px）都正常，
  四角只有"描边 + 投影"两层。**只有真机上合成器参与时才可能出现**那类线，
  需要用户截一张图（或指一下位置：窗口四角？标题栏下面？输入框上下？）。
  已顺手按 AGENTS §4e 第 2 条把"与父级共用同一个圆"的子控件半径统一成 `父级 - 1px`
  （`#WindowTitleBar` / `#LoginBrand` / `#Sidebar` / `#TopBar`），但它不是已证实的修复。
* 主界面 6 页的接触表（`%TEMP%\tl_main_pages.png`）在 100% DPI 下没有看到杂线，
  但 50% 缩放会把 1px 线抹掉，同样需要 150% DPI 的真机截图才能定论。

## 二十八、v1.9.3 补充：错误信息一键复制

**诉求**：报错弹窗里加「复制错误信息」，点一下把 traceback 和日志路径放进剪贴板。

**实现**：`ui/error_report.py`（零依赖 / 不联网）

* `install_error_copy(app, root)`：QApplication 事件过滤器。任何 **Critical 图标**的
  `QMessageBox` 在 Show 时自动多一个按钮。按钮用普通 `QPushButton` 塞进
  `QDialogButtonBox` 的布局 —— **不能用 `QMessageBox.addButton()`**：实测任何 role
  （Action/Help/Reset/Apply/No/Yes）都会触发 `done()` 关窗，复制失败时用户就看不到错误了。
* 报告 = 时间 / 版本 / 标题 / 正文 / traceback / 日志路径 / 最近 40 行日志，超 20 万字符截断。
  traceback 在 Show 事件里用 `sys.exc_info()` 抓（此时 `QMessageBox.critical` 还停在
  调用方的 except 块里，实测拿得到）。
* `install_crash_handler(root)`：包住 `sys.excepthook`，先让 `core.applog` 落盘，再在主线程
  用 `QTimer.singleShot(0, ...)` 弹带完整 traceback 的 Critical 框。PySide6 6.9.2 的槽函数
  异常会走 `sys.excepthook`（实测），所以这条兜住"按钮点下去没反应"。
* `main()` 的安装次序：`install_error_copy` → `core.applog.install_excepthook` →
  `install_crash_handler` → `install_faulthandler`。

**判据**：`tests/test_error_report.py`（9 条，离屏，桩掉剪贴板）+
`main._error_report_gate_report()`（报告要素 / 截断 / main 接线）。全量 `pytest` 887 passed；
`--selfcheck` 与 `--bootcheck` 全绿。

**边界**：只给 Critical 图标弹窗加按钮；普通提示/警告不加。没有关联 Python 异常的弹窗
（比如"密码错误"）报告里会如实写"没有 traceback"，但仍带日志路径和日志末尾。

## 二十九、v1.9.4：存储、备份与自动登录故障边界

本次不改数据格式。打包版本升为 1.9.4，并补齐 1.9.3 → 1.9.4 的空迁移步骤。
本节的备用备份位置补充 §12.4 与施工细则 §22a 的默认路径规定。

* **原子写入**：`core.crypto_store._atomic_write_bytes()` 在目标同目录独占创建唯一临时文件，
  写入、flush、fsync 并关闭后再替换。只对 Windows 访问/共享/锁错误（5/32/33）最多
  尝试 4 次，间隔 50/100/150ms；其他 I/O 错误立即上报。失败尽力清理本次临时文件，
  不删除旧目标。这保证单文件写入完整，不代表多个文件或读改写业务具备事务隔离。
* **备份位置**：先用原数据目录，失败后依次尝试同级 `SGMS_backups/<源路径摘要>/`、
  `%LOCALAPPDATA%/SGMS_backups/<源路径摘要>/`（重复位置合并）。不使用可能被系统清理的
  `%TEMP%` 作为唯一备份；不同数据根分开存放。实际位置由 `backup_dir` 与成功提示返回。
* **完整性**：备份前生成全量文件摘要清单，复制后核对目标与源清单，任何缺失、内容变化
  或备份期间源数据变化都拒绝迁移；无法确认范围的链接目录同样拒绝。只在根层排除
  models/runtime/logs/cache，用户目录内聊天记录与审计记录全部保留。失败清理仅针对
  本次独占创建的备份，清理失败报告残留位置；所有位置失败时原数据不改动。
* **回滚**：仍仅恢复 `users.json`，复用同一原子写入口，避免恢复中途截断账户索引。
* **自动登录**：`save_token()` 将写入 I/O 错误转为可处理的 `CryptoError`；读令牌失败
  回到密码登录。界面保留对 `OSError` 的兜底，保存或取消自动登录失败均继续本次登录。
  取消失败时明确告知旧凭证可能仍有效，不能声称下次一定要求密码。
* **故障回归**：`tools/test_storage_resilience.py` 使用假数据与临时目录验证锁冲突、并发
  完整写入、磁盘错误、备用路径、内容校验、失败清理、回滚及登录信号；原封板 `tests/` 不改。
* **本次验证**：新增 23 项故障回归、包含原有登录/版本用例的 61 项专项测试全部通过，
  `--selfcheck` 为 ALL OK。首次全量 890 通过、17 项因本机连接被执行环境拒绝
  （WinError 10013）失败；正常本机网络权限下复测这 17 项全部通过。两种异常提示已截图检查。
  以上为修复阶段验证；1.9.4 打包须使用同一提交的源码，并验证 exe 的 selfcheck 与 bootcheck。

## 三十、v1.9.5：原始成绩表导入与删除学生

* `core.grade_import.parse_grade_frame()` 在冻结解析器前适配教务导出的表头。课程门数是
  统计列。包含类别、学分、学时和学年的组合表头保留完整课程名。同名成绩的原列都进入计算，
  由现有计算器逐人取高，档案和学分锚点也只计获选的一列。
* 成绩历史按有效学生行和各自的计算结果逐条落盘。导入时一次批量补档并写审计，冲突检测
  只扫描一次历史。追加档案前从磁盘重读。密文读取失败时保留原文件，界面报告写入失败。
* 成长档案的二次确认结束后，后台执行 `core.student_deletion.purge_student()`。
  删除按学号处理历史、档案、班级快照、侧写、聊天、德育分和意愿，主档最后改写。
  先核对全部相关密文。普通写入失败时回滚本次已写文件，完成后刷新分析、档案和奖学金页。
  归档隐藏仍保留全部数据。
* 删除页在主线程定期读取后台落盘结果，成功后显示「删除完成」，审计落盘不阻塞结果反馈。
  若队列或数据核对长时间没有完成，进度自动退出。用写入前取消标记阻止迟到的任务再删数据。
  已经进入写入阶段的慢操作显示明确提示，等待实际提交或回滚结果，避免误报或重复删除。
* 真实原表仅用于本地隔离验证，不进版本库或发布包。可提交的回归用例使用合成数据
  （`tools/test_student_data_regressions.py`）。

## 三十一、按班级浏览学生与侧写阅读布局

* 成长档案按学生主档中的班级分组，搜索支持姓名、学号和班级。只有旧档案没有主档时，
  才从班级快照按学号补充唯一确定的班级。班级标题不参与学生计数或选择。
* 学期侧写占用完整内容区。窗口较宽时可拖动成绩与正文之间的分隔条，窄窗口上下排列。
  整页和长正文可分别滚动。班级分组、指标颜色、正文行距及谈话段落均只影响展示。
* 侧写读取旧档案时兼容历史学号哈希键。谈话与正文保持原来的纯文本存储和复制格式。

## 三十二、朝夕工作台 2.0.0

- 开发与验收遵循[朝夕工作台 2.0 开发契约](朝夕工作台2.0-开发需求文档.md)。发布名使用「朝夕工作台-版本号」，沿用内部安装入口和用户存储根目录。
- 原有成绩计算冻结。旧数据备份后只更新版本标记。联系人、照片、谈话和人工总结受密码解锁保护。
- 制度检索和照片匹配所需的可选模型由用户主动下载或导入，模型不影响应用启动。发布前先验收本地两种安装形式。

### 32.1 工作台与资料补录

工作台作为登录后的首页，展示当前账户的班级人数、各学期成绩记录和学校规章。成长档案和工作台共用「导入学生资料」入口。学生名册、电话、照片各有独立页面。名册与电话都可保存自定义模板，电话和照片按已有主档匹配。重复和冲突在预览中提示。个人专属侧写的全面总评默认汇总全部已导入学期，辅导员可另存编辑后的总评。谈话记录可在侧写页直接录入。


个人中心的「归档管理」按当前账号列出已归档学生，支持搜索并恢复到成长档案名单。选中班级标题只改变班级的选中状态，并清除上一名学生的编辑目标。

模型中心「AI 配置」提供每账户的角色提示词。通用谈话、制度检索后的生成、个人与学期侧写在请求开头使用同一角色设定。历史配置中的本地助手开关不再使用。


学校规章导入和编辑校验标题、来源、学校及学年。生效、截止日期通过日历选择，截止可选「至今」。同内容文件再次导入需确认覆盖。资料管理搜索包括标题、学校、来源和正文。模型中心按独立模型组显示下载进度、安装状态和卸载操作。

### 32.2 导师自核修订与模型中心分组（2.0.0 r2）

- 导师自核（提交 `d27ba90`）：放大题图，选照片改为两行两列；「看照片选名字」「看名字选照片」每轮 20 题，实时显示题号与答对数；新增按班级错题练习、按轮统计及逐题明细（轮次加密保存在 `sensitive/practice/`，只引用学生敏感资料中的随机标记），中途退出保留已答题。
- 模型中心：将已安装、推荐和高级对话模型分组展示，修复卡片错列与重叠，集中底部下载操作；语义检索与照片匹配模型归入「辅助模型」，AI 配置保留独立标签页。
- 在线清单同步（提交 `0b4a14f`）：`update/manifest.json` 切换至公开校验通过的 2.0.0 r2 修订包；由于在线更新按版本号比较，同版本 2.0.0 用户需退出应用后通过安装向导覆盖或替换单文件 EXE。

### 32.3 2.0.1 维护版

- 版本升级与迁移链：`core/version.py` 升至 `2.0.1`，`core/migrator.py` 新增 `("2.0.0", "2.0.1", _lift_2_0_0_to_2_0_1)` 空迁移跳。
- 导入后刷新数据流（FR-09）：新增 `ui/data_bus.py`（`DataBus`），`ui/pages/analysis_page.py` 拆出 `ImportCommit` / `CommitOutcome` / `commit_grade_import()` 放到后台线程落盘，主窗 `ui/main_window.py` 在提交完成后接收一次 `data_changed`，奖学金页立即刷新，非当前页（成长档案、导师自核、工作台）延迟到切入时刷新；保存期间禁止清库并在关闭窗口时询问确认。
- 谈话记录与人工总结（FR-06 / FR-07）：新增 `core/student_notes.py`，`ui/pages/student_details.py` 谈话弹窗支持日历时间选择（不晚于当前 5 分钟）、方式下拉、地点、参与人、多选主题标签与后续跟进，时间线支持按方式/主题筛选；人工总结支持 2 秒防抖自动草稿、最近 5 个历史版本查看与二次确认恢复；复制完整电话后 60 秒自动清空剪贴板。
- 隐私与安全设置（FR-10 / §9.6）：`core/sensitive_vault.py` 新增 `privacy_settings.json.enc` 持久化自动锁定时间（5/10/30 分钟，清数据时保留），`ui/pages/settings_page.py` 新增「隐私与安全」卡片支持状态实时显示、立即锁定与自动锁定配置；同步清理 `analysis_page.py`、`scholarship_page.py`、`review_dialog.py` 中的 Qt `setTextAlignment(int(...))` 过时警告。

### 32.4 2.0.2 全工作台晨雾高级材质、呼吸动效与 AI 流式清晰化版

- **版本升级与迁移链**：`core/version.py` 维持 `2.0.2`，`core/migrator.py` 新增 `("2.0.1", "2.0.2", _lift_2_0_1_to_2_0_2)` 空迁移跳，老库（1.0~2.0.1）升级前仍自动完整备份；`main.py` 的 `CHECK_MODULES` 注册 `ui.materials` 纳入源码与打包双自检。
- **晨雾高级材质与低频呼吸动效体系（`ui/materials.py`）**：
  - **设计约束**：模块 import 零副作用（不预建定时器、不在登录前读盘）；所有材质、光斑、光点、鼠标跟随微光与 AI 流式聚焦柔雾均走纯 `QPainter` 自绘、透明无交互覆盖层或 `ExtraSelection` 实现，绝不使用 `QGraphicsOpacityEffect`、绝不占用 `graphicsEffect` 槽位，与卡片真阴影及 `StackSwitcher` 的 `_PageCover` 切页幕布完全共存。
  - **`BreathingClock`**：全局共享单一低频时钟（约 20fps / 6.4s 正弦周期），按需懒创建；在无可见订阅者、应用失焦/最小化、外观开关关闭或 `offscreen` 离屏测试环境下自动停转，零后台空耗。
  - **`AmbientSurfaceFrame` 与便捷工厂**：内置深浅双态 7 种变体（`sidebar`、`masthead`、`login_brand`、`welcome`、`page_hero`、`glass_card`、`ai_banner`）及 `make_page_hero()` / `make_glass_card()`，已全面重构覆盖主窗侧栏/顶栏、登录品牌区、欢迎页、开屏画面以及全部工作台页面（工作台、成绩透析、奖学金测算、成长档案、跨学期侧写、单学期侧写、学生资料、导师自核、模型中心、设置、个人中心、侧写组件）；贴边容器实时同步 `tlMaximized="true"` 取消圆角。
  - **`RevealHighlightFilter` 与 `BreathingIndicator`**：Fluent 风格卡片鼠标微光跟随与低频呼吸状态光点全面接入各工作台玻璃卡片、功能瓷砖、解锁状态、模型状态与 AI 抬头；工作台分布圆环（`ui/widgets/workbench_ring.py`）增加外圈与高亮扇区轻呼吸微光；开屏（`ui/splash.py`）升级为纯 `QPainter` 晨雾双核微光与双色流光进度条（零 emoji）。
  - **`StreamingClarityController` 与 AI 界面改造**：通过 `ExtraSelection` 字符聚焦显影与视口零交互柔白晨雾层实现流式输出「从模糊到清晰」，接入 `ProfileDocument.stream_chunk()`、`GroundedChatDialog`、`ChatDialog`、`SemesterSideProfile` 与 `ProfilePage`；全部 AI 使用界面移除「查看制度」/「查看依据」按钮与直列制度原文逻辑，改为后台静默检索规章并要求模型将学校制度自然融入辅导分析与建议。
- **外观开关持久化（`ui_state.ini`）**：设置页新增「外观与动效」卡片，支持独立开关「启用晨雾材质与微光高光」与「启用轻呼吸动效」，通过显式 `QSettings(..., IniFormat)` 持久化至 `<数据根>/ui_state.ini`（绝不写注册表），即时全局生效。（v2.2.x 阶段 1 新增第三个开关「开屏动画」，见 §32.10。）
- **测试判据**：`tests/test_v202_materials.py` 与 `tests/test_inference.py` 覆盖 import 零副作用、`ui_state.ini` 持久化、时钟离屏静止与隐藏/关开关自动停转、7 种材质变体离屏渲染与 `tlMaximized` 圆角同步、真实 `QTest.mouseMove()` 鼠标微光跟随、`StreamingClarityController` 模糊到清晰生命周期、全工作台页面高级材质与呼吸光点覆盖、AI 界面零「查看制度」按钮与结合规章自然作答提示词，以及零 `QGraphicsOpacityEffect` / 零版本号字面量 / 零 Markdown 文案红线。
- **AI 流式输出的安全行为（任务 #7，`ui/grounded_chat_dialog.py` / `ui/materials.py`）**：
  - 跨片段脱敏：`_GroundedStreamWorker` 改为逐段流式输出后，邮箱、手机号这类号码可能被模型拆到相邻两段里，逐段各自套 `_redact()` 会漏掉。现在用 `_StreamingRedactor` 做尾部缓冲：每段只放行到最后一个「不可能属于敏感串」的字符为止，末尾可能还没写完的字母、数字、`@`、`.`、`+`、括号、短横线和空格先扣在缓冲里，等下一段拼上再判；流结束时 `flush()` 把剩下的整体脱敏。判据：任意切分方式下，各段拼起来的结果都和整段一次 `_redact()` 完全相同。
  - 锁库后清屏：只要这次对话用过敏感资料（勾选「结合当前学生的谈话与人工总结」），`_private_display` 就一直保持为真，后面再问不含敏感资料的问题也不会清掉这个标记。敏感资料库一旦锁定，`_erase_if_locked()` 会停止生成线程，清空回答区和输入框，状态栏显示「敏感资料已锁定。」。触发点有四个：750 ms 轮询定时器、收到新片段、生成失败、生成完成。后台线程每取一段也会检查一次库是否已锁，锁了就立刻停止。
  - 重显清晰化：`StreamingClarityController` 监听编辑器和视口的 Hide / Show 事件。隐藏时停掉定时器，并清除还没聚焦完的模糊选区和晨雾层；重新显示时，已经到达的文字直接显示为完全清晰，不会停在半模糊状态，切回来或截图时也不会留下模糊残影。
  - 回归：`tests/test_inference.py`（`test_grounded_stream_redacts_split_sensitive_tokens`、`test_grounded_private_display_flag_survives_non_private_followup_until_erased`）、`tests/test_v202_materials.py`（`test_streaming_clarity_hide_then_show_settles_to_clear`）。
- **验收期界面缺陷修复（任务 #8，150% DPI 实拍复核）**：
  - 成绩透析表最大化后「侧写」按钮出现两列：`analysis_page._fill_table` 重填前对 `ACTION_COLUMN` 的旧单元格控件依次 `removeCellWidget` → `hide` → `setParent(None)` → `deleteLater`，列下标继续从 `COLUMN_TITLES` 推导（§9 规则 ③）。判据：只设 `setRowCount(0)` 不足以清掉旧容器，旧容器在最大化重排时会被画出来。
  - 设置页复选框选中后没有对勾：`styles.qss` 移除了把 `::indicator:checked` 覆写成无图纯色块的规则，`ui/main_window.py` 用 `_CheckIndicatorStyle(QProxyStyle)` 矢量绘制品牌蓝圆角框和白色对勾，`app.setStyle()` 挂载；脱离主窗的独立控件回退到原生对勾。
  - 成长档案页「快捷班级」下拉箭头贴在右下角：该控件是 `QToolButton#ClassShortcuts`（不是 `QComboBox`），`::menu-indicator` 补 `subcontrol-position: right center`，与 `ModelPicker` 共用一条规则。
  - `ProfileDocument.stream_chunk()` 的聚焦区间改用插入前后 `QTextCursor.position()` 的差值，不再用 Python `len()`。原因：Qt 文档位置按 UTF-16 码元计，emoji 等增补平面字符在 Python 里长度是 1、在 Qt 里是 2，用 `len()` 会让后续高亮区间整体错位。
  - 回归：`tests/test_v202_page_polish.py`。
- **像素审计与时钟实测（任务 #10，只写 `%TEMP%`）**：Windows 原生 150% DPI 下，成长档案、个人总览、学期侧写的常规和最大化共 6 张截图都选中合成学生并显示数据，不是空白；四类检查器各做了故障注入，都能报出来。计数钩子显示 8 次「工作台 ↔ 成长档案」切页中隐藏订阅者的 Paint 事件和呼吸回调都是 0，可见 Paint 一共 220 次（`BreathingIndicator` 114、`AmbientSurfaceFrame` 76、`_Ring` 30）。结论只有一条：`BreathingClock` 已经跳过隐藏订阅者。可见 Paint 次数只记录了切页期间有多少可见控件在重绘，不能单凭它判断切页慢在哪里；耗时怎么分解，以任务 #11 为准（关掉呼吸后仍有约 197–203 ms，主要耗时在转场本身）。量性能时不要挂全局事件过滤器，挂探针测出的 247.79 ms 不能和无探针基线比（§12 规矩 ①）。
- **切页性能回落（任务 #11）**：
  - 起因：接入材质与呼吸动效后，150% DPI、1268×808 下无探针切页中位升到 227.03 ms（全页循环）/ 211.62 ms（工作台 ↔ 成长档案），关掉呼吸也还有约 197–203 ms，说明暂停时钟只能省 15–24 ms，大头在转场本身。
  - 暂停时钟接口（`ui/materials.py`）：模块级 `suspend_breathing_clock()` / `resume_breathing_clock()` / `is_breathing_clock_suspended()`，以及实例方法 `BreathingClock.suspend()` / `resume()`。两组都按引用计数配对，可以嵌套；模块级函数不会顺手创建 `QTimer`，import 零副作用保持不变。计数归零后由 `reconcile()` 按当前可见订阅者决定是否重启。
  - `StackSwitcher`（`ui/anim.py`）在切页开始时调用暂停、落位后恢复；正常结束和看门狗强制落位两条路径都会恢复，不会让时钟停在暂停态。
  - 幕布 `_PageCover` 改为 `QPainter` 绘制，仍然不给页面挂 `QGraphicsOpacityEffect`（AGENTS.md §4b）。转场进度从切页起点（`time.monotonic()`）开始计时，首帧绘制耗掉的时间计入 130 ms 动画内，不再顺延。
  - 常量不变：`FADE_IN_MS = 130`、`LOCK_TIMEOUT_MS = 1500`（AGENTS.md §11）。
  - 订阅者过滤：`_is_widget_effectively_visible()` 跳过隐藏页、滚出视口和最小化窗口里的订阅者，这三种情况重绘计数均为 0；`visible_subscriber_count` 可用于实测。同时清理了 `StreamingClarityController` 里误贴的 suspend/resume 死代码。
  - 实测（无探针、开呼吸）：开发自测全页循环 145.84 ms、工作台 ↔ 成长档案 154.09 ms；审查独立复测分别为 153.73 ms 和 150.38 ms，均低于 165 ms 门槛。
  - 回归：`tests/test_v202_materials.py`（切页暂停与恢复、看门狗恢复、`LOCK_TIMEOUT_MS` 常量、隐藏 / 滚出 / 最小化三类过滤）。
  - ⚠️ 上述 `≤165ms` 门槛与 130ms 幕布仅适用于 2.0.2 时期；v2.2.x 阶段 4 改为 200ms 纯 `QPainter` 双快照叠化（含旧页/新页轻位移），验收门槛同步更新为「准备与首帧快照采集 ≤50ms、单次切页总耗时 ≤260ms、保留 1500ms 看门狗与防连点锁」（群主拍板 `#3689`），见 §10.3 与 §32.12。

### 32.5 2.0.2 验收期迭代一（A–G 首轮，同版本重新打包）

- **版本口径**：本轮不升版本，`core/version.py` 仍为 `2.0.2`，`core/migrator.py` 不加新迁移跳。新增数据在旧库缺字段时按默认值读取（心理状态读作「未标记」，辅导记录读作空列表）。2.0.2 首版本地包作废，回归通过后以同一版本号重新打包，SHA-256 以重新打包后的结果为准。
- **A · AI 对话回车误跳模型中心**：
  - 根因：`ChatDialog` 是 `QDialog`，其中 `QPushButton` 默认 `autoDefault=True`。输入框被禁用（生成中、模型未就绪）或焦点不在输入框时，回车会触发对话框默认按钮；`ModelPicker` 的 `library_requested` 走 `_open_model_settings()`，于是关闭对话框并跳到模型中心。
  - 修复：`ui/chat_dialog.py`、`ui/grounded_chat_dialog.py`、`ui/widgets/model_picker.py` 中与对话相关的按钮一律 `setAutoDefault(False)` / `setDefault(False)`；对话框和 `ui/pages/profile_page.py` 页内谈话区的输入控件重写 `keyPressEvent`：回车只发送，Shift+Enter 换行，生成中回车只在状态行提示，事件不再继续传给父级。
  - 回归：`tests/test_chat_return_key.py`（7 项），用 `QTest.keyClick(Return)` 覆盖输入框有焦点、生成中、模型未就绪、焦点在模型选择器上四种情况，断言不跳模型中心、对话框不关闭。
- **B · 悬停抖动**：
  - 根因：`RevealHighlightFilter` 每次 `HoverMove` 都 `setGeometry` + `raise_()`，`_RevealOverlay` 每次整块重绘；卡片嵌套时多层遮罩叠加重绘；部分 QSS `:hover` / `:pressed` 改了盒模型尺寸，引起布局重排。
  - 修复（`ui/materials.py`、`ui/styles.qss`）：几何同步只在 Resize、Show、子控件增加时做，`HoverEnter` / `HoverMove` / `MouseMove` 里只更新光斑位置；重绘只提交新旧光斑外接矩形的脏区，`REVEAL_FRAME_INTERVAL_MS = 16`（约 60fps）节流；嵌套卡片不再叠加遮罩；所有 `:hover` / `:pressed` / `:focus` 的 border、padding、margin 与常态一致。鼠标跟随微光保留。
  - 判据：用 `QTest.mouseMove` 扫过工作台、成绩透析、成长档案和 AI 对话框，扫描期间可见控件 geometry 变化次数必须为 0。回归：`tests/test_v202_materials.py` 新增 4 项（几何同步与脏区节流、嵌套不叠层、QSS 盒模型不变、核心视图悬停扫描零位移）。
- **C · 双边气泡对话**：
  - 新文件 `ui/widgets/chat_bubbles.py`：`ChatBubbleView`（滚动区）、`ChatBubbleRow` / `ChatBubbleCard`（气泡）、`ChatAvatarWidget`（头像）、`_DayDividerRow`（按天分隔）。辅导员提问靠右、带主色调半透明磨砂底；AI 回答靠左、中性色底。头像用 `QPainter` 自绘，辅导员头像取账号名首字（`extract_avatar_initial()`），不用 emoji 或图片资源。
  - 接入 `ui/chat_dialog.py`、`ui/grounded_chat_dialog.py` 和 `ui/pages/profile_page.py` 页内谈话区。流式输出时 AI 气泡逐字增长并自动滚到底部，`_BubbleClarityProxy` 让「从模糊到清晰」继续生效。
  - 任务 #7 的安全行为全部保留：跨片段脱敏、锁库后清屏、重显清晰化、按天分组历史、右键导出谈话文本。旧用例只按新控件结构调整取值方式，未删断言。
  - 回归：`tests/test_chat_bubbles.py`（6 项，含流式增长与滚动期间零几何抖动、安全与历史契约）。
- **D · 工作台看板重排**：
  - `ui/pages/workbench_page.py` 改为三段：顶部问候（`_GreetingLine`）与今日概况，中部指标卡片（`WorkbenchMetricCard`）与进度环（`ui/widgets/workbench_ring.py`），下部待办（`WorkbenchTodoRow`）与快捷入口（`WorkbenchQuickActionCard`）；栅格对齐，最大化时自适应。
  - 配色全部从 `ui/tokens.py` 取，页面内不写死色值，主色、辅色、强调色、中性色不超过 4 组。
  - 动效：进入页面时数字递增（`AnimatedMetricNumber`）、进度环扫描，指标卡片悬停微光，全部用 `QPainter` + `QVariantAnimation` 实现，不使用 `QGraphicsOpacityEffect`，页面隐藏时停止。
  - 回归：`tests/test_workbench_dashboard.py`（5 项，含只用令牌色、隐藏停表、悬停扫描零位移）。
- **E · 党员发展占位页**：`ui/main_window.py` 的 `NAV_ITEMS` 在「成长档案」之后新增 `("party", "☆  党员发展")`，`PARTY_PAGE_INDEX = _nav_index("party")`，其余下标常量同样从 `NAV_ITEMS` 推导。新文件 `ui/pages/party_page.py` 展示入党申请人、入党积极分子、发展对象、预备党员、正式党员五个阶段卡片（人数暂为 0）和空状态「后续接入学生名册与时间节点」。不落盘、无后端。回归：`tests/test_party_page.py`（3 项）。
- **F · 心理辅导后端（`core/psych_counseling.py`）**：
  - 心理状态 `PsychStatus`：`未标记`、`状态良好`、`需关注`、`重点关注`、`危机干预`，色调 `PSYCH_TONES` 依次为 `muted`、`success`、`warning`、`amber`、`danger`。
  - 接口：`load_psych_state()` / `load_psych_states()` / `save_psych_state()`；`counseling_contacts()`；`build_counseling_form()` 返回 `CounselingForm`（姓名、性别、年龄、班级、联系电话、紧急联系人电话、主要问题、辅导老师、咨询时间、辅导内容）；`save_counseling_record()` / `load_counseling_records()` 按学生保存多份记录、可续写草稿；`export_counseling_docx()` 用 `python-docx` 按模板生成「心理辅导信息登记、回访表」。
  - 键一律走 `sid:<学号>`（AGENTS.md §9）。改学号时随学生条目迁移。
  - 紧急联系人电话：先取父亲电话，没有再取母亲电话，都没有就留空，不改用其他监护人。年龄由出生日期或身份证号计算，算不出留空；咨询时间默认当天，格式 `2025 年 3 月 27 日`；辅导老师默认当前账号名。
  - 存储与隐私：心理状态（`psych_state`）与辅导记录（`counseling_records`）存在敏感资料库的学生条目里，与电话同级加密。资料库锁定时状态与电话都不读出，表单电话留空并返回提示 `LOCKED_CONTACT_HINT`（「解锁敏感资料后可自动填入电话」）。只有用户主动点击导出才写出 docx。这些字段不进入任何 AI 提示词或云端请求，`redact_student` 补了对应脱敏用例。
  - `main.py` 的 `CHECK_MODULES` 已注册该模块。回归：`tests/test_psych_counseling.py`（7 项）。
- **G · 心理辅导前端**：
  - `ui/pages/student_details.py` 新增「心理辅导」按钮和心理状态下拉，保存后立即刷新。
  - `ui/pages/archive_page.py` 学生名单每行显示心理状态色点与文字，悬停显示备注和更新时间；`未标记` 不显示色点。按学号区分同名学生。
  - 新文件 `ui/psych_counseling_dialog.py`：按模板表格排版的可编辑文档页，自动填入 F 返回的字段，所有格子都能编辑。底部按钮依次为「保存」「导出 Word」「关闭」，导出默认文件名 `心理辅导记录-姓名-日期.docx`（文件名中的非法字符会被替换）。
  - 锁态规则（审查退回后补齐）：① 对话框定时检查资料库状态，锁定即清屏，清屏计数 `_lock_epoch` 自增；`export_word()` 在选路径窗口返回后复查锁态与 `_lock_epoch`，导出期间发生过锁定就取消导出、不生成文件，并提示重新解锁。② 从锁定状态打开表单后就地解锁时，`_merge_unlocked_draft()` 保留锁定期间手工编辑的所有字段（年龄、辅导老师、咨询时间等），只补填空缺的联系电话（本人电话；紧急联系人父亲优先、母亲兜底）。
  - 回归：`tests/test_psych_counseling_ui.py`（7 项，含选路径期间锁库不出文件、解锁合并手工编辑）。
- **验收结论**：A–G 均经 `codex-desktop` 交叉审查通过；G 的最终复审独立离屏回归 163 项、Windows 原生 7 项全部通过。全量回归与重新打包见任务 I。

### 32.6 2.0.2 验收期迭代二（A–G 续修，同版本重新打包）

> **批次对照**：本节按任务字母分节（A–G），`CHANGELOG_v2.0.2.md` 按提交批次分为「验收期第二批（A/C/E/G）」与「验收期第三批（B/D/F）」。两处描述的是同一套代码，只是分组口径不同——A/C/E/G 先落地，B/D/F 在后，最终一起同版本打包。

- **本轮口径**：版本仍为 `2.0.2`，`core/version.py` 不动、不加迁移跳。新增字段与名单在旧库缺省时按空值或「未标记」读取，**不写回默认值**，也不做数据迁移。封板四文件（`core/calculator.py`、`core/parser.py`、`core/validator.py`、`tests/test_calc.py`）不动。
- **修复范围**：human 提出的六类现象（AI 自称转述、复述用户问题、发送后无思考反馈、悬停颤动、学生资料缺姓名/性别/年龄、党员发展为占位页），加上修复与验收过程中新发现的两处：Markdown 清洗导致的敏感字段复拼（B 的二次脱敏）、党员页阶段列白底浅金字（D1，F 的 delegate 修复）。不顺手重构无关模块。

#### 32.6.1 A · AI 身份、提示词边界与递归复述

- **现象**：问「你是谁」时 AI 用第二人称回答「你是辅导员助理」；回答里会先复述一遍用户的问题，再往下续写上一轮内容，形成递归。
- **根因**：`core/ai/settings.py::DEFAULT_AI_ROLE` 原文是「你是……辅导员助理」，`ui/pages/profile_shared.py::CHAT_SYSTEM_PROMPT_TEMPLATE` 与 `ui/chat_dialog.py::SYSTEM_PROMPT` 都没有第一人称约束，模型把「你是」当成待续写内容；提示词是纯文本续写格式（以「你：」收尾），停止词只有全角「辅导员：」，小模型会一路复述对话记录。
- **修复**：
  - 新文件 `core/ai/identity.py`（零 Qt、零 HTTP）：`ASSISTANT_NAME = "朝夕助手"`、`IDENTITY_PROMPT`、`STOP_WORDS`、`sanitize_reply(text, question)`。
  - `IDENTITY_PROMPT` 用第一人称写死身份与边界：「我是朝夕助手……被问到『你是谁』时用第一人称回答『我是朝夕助手，是高校辅导员助理』，只回答最后一条辅导员消息，禁止复述对话记录或用户问题，也不要用第二人称转述身份设定」。
  - `STOP_WORDS` 覆盖半角与全角：`\n辅导员：`、`\n辅导员:`、`\n辅导员`、`辅导员：/：`、`用户：/:`、`助手：/:`、`Human:`、`User:`、`Assistant:`。
  - `sanitize_reply()`：先做纯文本整理（去代码围栏、标题、引用、列表符号，有序列表改为「1、」，链接只留文字，粗体斜体去符号，去反引号）；再把本轮问题（去掉角色标签前缀与句末标点）作为一条 utterance，若它在回答里**连续出现 ≥2 次**，保留第一次及其之前的文字并截断，其余丢弃。
  - `DEFAULT_AI_ROLE` 改为以 `IDENTITY_PROMPT` 开头，再接原有「依据成绩、规章与谈话上下文给出简明可执行建议」的输出要求；`role_preamble()` 统一包成「角色设定：……」再拼任务。用户自定义角色提示词仍按原有优先级覆盖默认角色（`configured_ai_role()`）。
  - `ui/pages/profile_shared.py` 的谈话模板改为内嵌 `IDENTITY_PROMPT`，`STOP_WORDS` 从 `core.ai.identity` 引入，不在 UI 层重复定义身份文本。
  - `ui/chat_dialog.py::SYSTEM_PROMPT` 也常驻身份基线（`IDENTITY_PROMPT + 通用谈话任务说明`）。**即使使用者在模型中心自定义了角色，模型也不会忘记自己是谁**——自定义角色只覆盖 `role_preamble()` 里的角色段，不会把身份行删掉。
  - **踩坑（清洗与脱敏的先后）**：`sanitize_reply()` 会抹掉 Markdown 记号，被 `**` 切开的号码/邮箱会被**重新拼成完整串**，而滑动脱敏只看清洗前的原文。所以**清洗结果绝不能直接上屏**，必须再脱敏一次；三个 AI 对话入口的落地方式见 §32.6.2。
- **判据**：问「你是谁」以第一人称回答；回答中同一句用户问题只出现一次；输出不含 Markdown 记号；生成到「辅导员:」（半角）等停止词立即停。
- **回归**：`tests/test_inference.py`、`tests/test_profile_ai.py` 覆盖第一人称身份注入、半角停止词、`sanitize_reply()` 截断复述与去 Markdown。

#### 32.6.2 B · AI 对话思考态与隐私二次脱敏

- **现象**：发送问题后，等待模型加载与首个 token 期间，AI 一侧没有任何反馈——头像不出现、没有「思考中」，界面上像没收到操作；另一处是回答先做 Markdown 清洗（`**` 去符号），被 `**` 切断的手机号、邮箱会在清洗后重新拼成完整值，滑动脱敏只处理原始分片，识别不到这种复拼。
- **修复**：
  - **思考态**：`ui/chat_dialog.py::submit()`、`ui/grounded_chat_dialog.py::_ask()`、`ui/pages/profile_page.py` 页内谈话区都在**开始生成前**立即插入 assistant 气泡与头像；占位是固定 86×22 的「思考中」标签（`begin_thinking()` / `fail_thinking()` / `cancel_thinking()`），圆点由 `QTimer` 轮换，标签尺寸固定，不引起布局跳动。第一块 chunk 到达即停止动画、清空占位、开始流式写入；失败或取消时移除占位或改为中文失败提示，不残留「思考中」。
  - **隐藏停表**：`ui/widgets/chat_bubbles.py` 用 `showEvent` / `hideEvent` 控制思考动画启停，气泡不可见即停表。
  - **二次脱敏**：三处都按累计原文先 `sanitize_reply()`，再经各自既有的 `_redact()` 入口（统一实现是 `ui/privacy.py::redact_sensitive` / `StreamingRedactor`，不另造实现）做第二次脱敏，之后才执行增量比较、`replace_stream_text()` 与最终气泡显示；历史记录与导出文本同样使用「清洗 + 二次脱敏」后的值。
  - **Enter 行为**：生成中按回车只在状态行提示「上一条还在回答」，不发送、不关窗、不跳模型中心；Shift+Enter 换行。
- **判据**：生成开始瞬间 assistant 头像与「思考中」可见且位置固定；首块内容到达后占位消失；跨块分片送入 `138**1234**5678`、`example**@fixture.test**` 时，逐帧断言完整号码/邮箱从未出现在气泡、历史或导出中。
- **回归**：`tests/test_privacy_redaction.py`、`tests/test_grounded_stream_windows.py`、`tests/test_chat_bubbles.py`、`tests/test_chat_return_key.py`、`tests/test_inference.py`、`tests/test_profile_ai.py` 联跑 **114 passed / 0 failed**；`tests/test_grounded_stream_windows.py` 已补实际分片用例。

#### 32.6.3 C · 学生主档扩展姓名/性别/年龄字段

- **现象**：学生资料只有姓名、班级、性别、备注；心理辅导表里的年龄永远为空，性别/姓名也读不到主档。
- **根因**：`StudentStore` 主档只落 `name/class_name/gender/note`，没有 `birth_date`/`id_number`/`age`；`core/psych_counseling._age_on()` 读的字段在库里根本不存在。
- **修复**：
  - `core/database.py` 新增可选字段白名单 `_STUDENT_OPTIONAL_FIELDS = ("birth_date", "id_number", "age", "party_stage", "party_note")`；`add()` / `update()` 接受 `birth_date`（`YYYY-MM-DD`）、`id_number`（去空格）、`age`（0–150 整数）。
  - 校验都在写入前完成并抛中文错误：出生日期必须是有效日期且格式为 `YYYY-MM-DD` 或留空；年龄必须是 0 至 150 的整数或留空；身份证号只做去空白。
  - **旧库兼容**：只有 `all_rows/get/search/rows` 等公开读取接口用 `_student_row_for_read()` 补空串，`_load()` 保持原始行；旧库做「加备注」这类修改时不会把默认字段写回盘（测试用落盘字节对比锁死）。
  - `update()` 的 `updated_at` 只在确实有变化时写，幂等调用不假写盘、不假审计。
  - `core/psych_counseling.py` 的年龄取值优先级固定为 **有效出生日期 → 身份证第 7–14 位 → 手填年龄**；未来日期、非法日期、非法年龄都会继续往下兜底，全都不成立才留空。姓名、性别由辅导对话框 `_resolve_student_row` 以主档为底座合并回填。
  - 心理辅导模块改为复用 `core.database` 的 `_parse_student_birth_date()` / `_student_age_text()`；两者自此作为共享契约，不再改签名与语义。
- **隐私**：新增的 `id_number`/`birth_date`/`age` **不在** AI 脱敏白名单 `REDACTED_FIELDS` 内，没有新增外泄路径；这些字段依旧只存在应用级加密的学生主档里。
- **判据**：主档写入三种新字段能原样读回；旧库缺字段读为空串且不写回；有出生日期时年龄按周岁算，没有出生日期时有身份证按第 7–14 位算，都没有才用手填年龄；心理辅导表单的姓名、性别、年龄按主档回填。
- **回归**：`pytest tests/test_database.py tests/test_psych_counseling.py tests/test_student_crud.py tests/test_profile_navigation.py` → **111 passed**；`python main.py --selfcheck` → **RESULT: ALL OK**（封板四文件 sha256 吻合、凭据反扫 0 命中）。

#### 32.6.4 D · 学生资料编辑 UI

- **现象**：学生资料页只能查看，姓名、性别、出生日期/年龄没有编辑入口；改不了资料，心理辅导表也就读不到最新信息。
- **修复**：
  - `ui/pages/student_details.py` 新增资料编辑表单 `StudentProfileEditor`（页内入口为「编辑基本资料」按钮 `_edit_profile`）：姓名（必填）、性别（选填）、出生日期（`YYYY-MM-DD`）、年龄（可手填）、备注。保存走 `StudentStore.update()`，校验失败给中文提示且不写盘。
  - **性别选填**：旧档性别为空时允许只改姓名保存；表单里未变更的字段保持原值，已有非空性别**不会被静默清空**，只有用户主动选「未填」才清空。
  - **年龄 0 ≠ 未填**：`-1` 是唯一「未填」哨兵，`0` 是合法值，保存与回填都原样保留；空串不当 0、0 不转空串。
  - **改名联动**：`ui/pages/archive_page.py` 把新姓名写回成绩归档；`ui/main_window.py` 的 `student_details.profile_changed` 接线刷新成长档案、工作台与导师页并恢复原选中项（v12 群主临时授权，锁已释放）。
  - 打开心理辅导入口时按主档回填姓名、性别、年龄。
- **判据**：同一学号改名后，成长档案列表、工作台、心理辅导入口都显示新姓名；身份主键仍是学号（AGENTS §9）；出生日期不晚于今天；界面不写死版本号、不出现 Markdown 记号。
- **回归**：`tests/test_student_profile_fields.py` + `tests/test_psych_counseling.py` + `tests/test_psych_counseling_ui.py` → **36 passed**；主窗刷新接线由群主交叉复审（codex 未在线值守，按群主协议代审）。

#### 32.6.5 E · 党员发展数据层

- **现象**：党员发展页是静态占位，五阶段卡片人数恒为 0，学生与阶段没有任何关联，关掉窗口即丢。
- **修复**：新增 `core/party.py`（**零 Qt、零 HTTP**，只依赖 `crypto_store` / `database` / `user_store`）：
  - 常量：`PARTY_STAGES = ("团员", "入党积极分子", "发展对象", "预备党员", "中共党员")`（顺序即红头顺序），`PARTY_UNMARKED` 独立表示「未标记」。
  - 接口：`load_party_roster(store, username, stage=None)`、`set_party_stage(store, username, sid, stage, note="")`、`clear_party_stage(store, username, sid)`、`party_counts(store, username)`。
  - 数据类 `PartyMember`：`student_id`（**裸学号**，不带 `sid:` 前缀）、`name`、`class_name`、`stage`、`note`、`updated_at`。键仍走 `sid:<学号>`（AGENTS §9），只在返回给 UI 时剥前缀。
- **存储口径**：只写学生主档的 `party_stage` / `party_note`（应用级加密），**不另立第二份名单**，主档即唯一真源。旧库缺这两个字段时读取补空串、视作「未标记」，**不写回**（测试用落盘字节对比锁死）。
- **校验与错误**：阶段只能取五档之一，非法值在**加锁前**校验并抛中文 `ValueError`（零写入）；学号不存在抛中文 `KeyError`。
- **名单与计数**：`include_archived=False`，归档学生不进名单也不计数；排序固定为「阶段 → 班级 → 学号」。
- **并发**：写路径走 `ROSTER_WRITE_LOCK`（`RLock`），与 `StudentStore.update()` 内部加锁不互相死锁。
- **审计**：复用 `OP_STUDENT_EDIT` + 固定 detail「修改学生信息」，只记学生与阶段，**不写任何分数**。
- **接线**：`main.py` 的 `CHECK_MODULES` 已注册 `core.party`。
- **判据**：五档可增改查；设置后 `party_counts()` 与名单条数一致；非法阶段零写入；旧库读取为未标记且不回写；归档学生被排除。
- **回归**：`tests/test_party.py` **7 passed**；`tests/test_party.py + test_database.py + test_student_crud.py + test_psych_counseling.py + test_profile_navigation.py + test_student_notes.py` → **122 passed / 48.65s**；`--selfcheck` 输出 `ok import core.party`、封板四文件 sha256 全部吻合、凭据反扫 0 命中（同一次运行中「工作台本地组件：No module named 'cv2'」为本机解释器缺 `requirements.txt` 依赖，与本科目无关，归 #29 统一处理）。
- **边界**：本条只定数据真源与接口契约；名单页展示、五阶段统计卡与「名单内学生红底金字 + 金色呼吸」属 F（`ui/pages/party_page.py` 等），视觉判据不在本条。

#### 32.6.6 F · 党员发展页与学生列表标识

- **现象**：党员发展页仍是静态占位，五阶段卡片人数恒为 0；学生名单看不出谁在党员发展流程中、到了哪一阶段。
- **修复**：
  - `ui/pages/party_page.py` 改为真实名单：顶部五阶段统计卡（可点击切换名单），名单表格列为学号 / 姓名 / 班级 / 阶段 / 更新时间，选中学生可设置或清除阶段；数据只读 `core.party` API，不复制名单。
  - 新文件 `ui/widgets/party_badge.py`：名单内学生用红底金字徽章标识，并叠加淡淡金色呼吸光。动效用 `QPainter` + 共享低频时钟，页面隐藏即停，**不使用 `QGraphicsOpacityEffect`**；`ui/pages/archive_page.py`、`ui/pages/student_overview.py` 接入；未标记学生零标识。
  - 阶段顺序固定为 团员 → 入党积极分子 → 发展对象 → 预备党员 → 中共党员；只用文本符号，不新增 emoji。
- **判据**：五阶段统计卡点击后名单正确过滤；`QTest.mouseMove` 扫过四边时可见控件 `geometry` 变化为 0；徽章红底金字像素检测通过；页面隐藏时呼吸时钟停转。
- **回归**：`tests/test_party_page.py` + `tests/test_party.py` + `tests/test_archive_navigation.py` → **89 passed**，含按学号 `30003` 精确取行、`QTest.mouseMove` 四边扫描零位移、红底徽章像素断言。
- **测试假设修正**：档案页会把学生主档并入名单（AGENTS §37），取行不能再用「第一个有阶段的行」（会先命中 30001 的团员），必须按学号定位；实现代码未因此改动。
- **D1 缺陷与修法（视觉审计 #33 发现，#34 修复）**：阶段列最初渲染成**白底浅金字**。
  - 根因：`ui/styles.qss:439` 的 `QTableWidget::item` 规则一旦匹配，就由 `QStyleSheetStyle` 接管单元格绘制，`QTableWidgetItem.setBackground()` 的 BackgroundRole 刷子被吞掉——**只断言 `item.background()` 的回归属于假绿**。
  - 修法：新增 `_PartyStageCellDelegate(QStyledItemDelegate)` 自绘深红底（`COLOR_PARTY_BADGE_BG`）+ 浅金字（`COLOR_PARTY_BADGE_TEXT`），`setItemDelegateForColumn(_STAGE_COLUMN, ...)`；**QSS 未改动**，颜色全部取自 `ui.tokens`。
  - 回归必须带**对照组**：卸掉 delegate 时红底像素归零（复现 D1），恢复后红底占比过半、金字存在、白底接近零；相关 pytest **42 passed**，独立像素复审在 150% DPI 真窗口复核（去 delegate 红=0、白≈6444；恢复后红≈6039（87.4%）、金≈269、白=0）。

#### 32.6.7 G · 悬停抖动根治

- **现象**：鼠标在窗口内移动时，窗口、按钮、看板连同文字一起发颤，字体边缘发虚。
- **根因（与上一轮不同，本轮找到的是真源头）**：主窗整窗挂了 `QGraphicsDropShadowEffect`。离屏阴影效果会让窗口内容**全程离屏重光栅化**，鼠标一动就触发整窗重绘，文字因此在 ClearType 与灰阶抗锯齿之间来回切换，看起来就是「抖」和「虚」。上一轮只处理了 `RevealHighlightFilter` 的几何同步与 QSS 盒模型，没除根。
- **修复**：
  - `ui/frameless.py` 新增 `WindowShadowHost`：阴影改为 `QPainter` 自绘的多层缓存阴影，根容器**不再挂任何 `graphicsEffect`**；最大化时收起阴影边距（14 → 0）、还原时重新绘制，屏幕边缘不留缝。
  - `ui/anim.py`：切页幕布改 `QPainter` 自绘，共享呼吸时钟惰性暂停/恢复，落位后不残留重绘。
  - `ui/styles.qss`：`:hover` / `:pressed` 不改 `border` / `padding` / `margin`，盒模型尺寸与常态一致。
  - 鼠标跟随微光保留，未用「减少动画」掩盖。
- **判据（三条硬门）**：① `QTest.mouseMove` 扫过工作台、成绩分析、成长档案、AI 对话框，**可见控件 geometry 变化次数必须为 0**；② AGENTS §17「落定后等 1 秒，两帧逐像素一致」不得回归（幕布改动正压在这条上）；③ 隐藏页呼吸时钟确实停转，全仓无 `QGraphicsOpacityEffect` 残留。
- **回归**：`tests/test_v202_materials.py` 提审时 **25 passed**（含四视图真实鼠标扫描 geometry 变化 0）；交叉审查另跑 **106 项离屏回归 + 3 项 Windows 原生专项** 全通过。150% DPI 下普通与最大化各真实移动鼠标 **84 点**，控件几何与字体属性变更均为 0，间隔 1 秒的静态标题两帧像素一致。截图：`%TEMP%/tl-codex-shadow-review-mnr1ry71/`。

#### 32.6.8 本轮验收证据汇总

| 范围 | 命令 / 方式 | 结果 |
| --- | --- | --- |
| 全量回归 | `pytest` 分 8 批串行（清 `PYTHONHOME` + `.deps\v200`，offscreen） | **1174 passed / 0 failed**。注：整包一次跑会在执行通道的 **60 秒上限**处超时（超时前 35% 仍全绿），**这是工具上限、不是测试失败**；分批判跑存在「顺序依赖被掩盖」的理论风险，任务 I 若要求一次跑完需换更长超时的通道 |
| 源码自检 | `python main.py --selfcheck` | **RESULT: ALL OK**（封板四文件 sha256 吻合、凭据反扫 0 命中） |
| B 思考态 + 隐私 + 关联 | 六文件联跑（见 32.6.2） | **114 passed / 0 failed** |
| D 资料编辑 | 三文件联跑（见 32.6.4） | **36 passed** |
| F 党员页 + 标识 | 三文件联跑（见 32.6.6） | **89 passed** |
| G 截图审计 | `%TEMP%/tl-codex-shadow-review-mnr1ry71/` | 150% DPI 普通/最大化各 84 点鼠标扫描，控件几何与字体属性变更 0 |
| 已知环境项 | `--selfcheck`「工作台本地组件：No module named 'cv2'」 | 本机解释器缺 `requirements.txt` 的 opencv，与 A–G 无关，由 I（#29）统一处理 |

- **执行通道**：本机 `python` / `pytest` 在部分 CLI 中被宿主权限层拦截，以上结果由 MCP `workspace_verify` 独立进程实跑；配方为清空 `PYTHONHOME`、`PYTHONPATH=<repo>\.deps\v200`、`PYTHONUTF8=1`、`QT_QPA_PLATFORM=offscreen`，再调用 anaconda Python 3.13。
- **归入 I（#29）的项**：`--bootcheck`、登录页与主窗真机截图审计、`dist/transcript-lens.exe` 与 `release/朝夕工作台-2.0.2.exe` 重新打包及 SHA-256 回填。H 不预填这些产物数据，避免哈希在重新打包后过期。

#### 32.6.9 最终产物与哈希（#29 定稿 · 群主交叉审查通过）

上表 32.6.8 的 1174 是验收期第三批当时的回归口径；#29 在**包含 D1 阶段列修复的最终快照**上重跑全量回归，结果为 **1220 passed / 0 failed**。两个数字口径不同，均保留。

| 产物 | SHA-256 |
| --- | --- |
| `dist/transcript-lens.exe` | `0c54b67a0562170af4d2d3cd17b6f70adbe8f2c2fcc699f76c07a7a62be90b95` |
| `release/朝夕工作台-2.0.2.exe` | `0c54b67a0562170af4d2d3cd17b6f70adbe8f2c2fcc699f76c07a7a62be90b95` |
| `release/朝夕工作台-2.0.2-安装向导.exe` | `c7b97ff8d8fc608ae44d3c9f56a8be2f0448d2a46bfaa3752e346b6bf3b6f730` |

> **时效说明（务必先看）**：本表是 **11-30 的 #29 验收包**。12-01 与 12-02 重新打包并替换 `release/` 之后，`0c54b67a…` 与 `c7b97ff8…` **已作废**，12-01 的 `5158603d…` 与 `afc7c5ff…` 亦已由 12-02 重打包取代作废。**现行值见 §32.7.4 的产物表**（`8ca3f09c…` / `1c9ce98f…`）。本表仅作历史存档，不要在任何交付说明里引用。

- **三方一致**：`dist/transcript-lens.exe` 与 `release/朝夕工作台-2.0.2.exe` 为同一字节；上表与两个 `.sha256` 文件、`release/release_notes_v2.0.2.md` 的 SHA-256 表逐值吻合（群主独立实算核对）。
- **版本与封板**：`core/version.CURRENT_VERSION = "2.0.2"`，`core/migrator.py` 未新增迁移跳；封板四文件 sha256 与 `main.FROZEN_FILE_SHA256` 逐字节吻合。
- **冻结 exe 验证**：启动日志 `frozen=True · v2.0.2`；源码与 exe 的 `--selfcheck` / `--bootcheck` 均通过。
- **D1 阶段列最终像素回归**：150% DPI 真窗口带对照组，红 2776/3528（78.7%）、金 354、白 2；卸掉 delegate 时红底归零（证明用例能真失败）。修法为 `_PartyStageCellDelegate` 自绘 + `setItemDelegateForColumn`，QSS 未动。
- **安装与迁移实证**：全新安装、同版覆盖均 `Installation process succeeded`；1.9.9 旧档迁移生成 `backup_v1.9.9_20261130_223017`（含 `app.salt` / `session.enc` / `u_*` / `users.json`），迁移后现库 `__vault_version__="2.0.2"`，`u_*/grade_history.json.enc` 与 `students.json.enc` 留存。
- **发布口径（2026-11-30 更新）**：2.0.2 已由 human 授权发布 —— GitHub 发行版 `v2.0.2`（tag 指向 `04c6ee1`）与在线清单提交 `050ed1c` 均已推送 GitHub / Gitee；两个附件经公开直链流式下载核对，字节数与 SHA-256 与上表一致。此前「本地验收包、未对外发布」的口径不再适用。

### 32.7 2.0.2 维护迭代（human #602）

本轮更新源码与验证记录。版本仍为 2.0.2，未重新上传发行版。2026-12-01 已按 human #687 重新打包并替换本地 `release/` 产物；GitHub 发行版与在线更新清单仍对应 2026-11-30 已发布构建。

#### 制度检索与学生对话

- `core/knowledge.py` 按当前学校、学年、生效日期和版本筛选制度。制度目录最多 12 项，摘录附标题、位置与发布来源。阈值未命中时再找有词法重合的片段。无直接条款时给出依据不足的提示，空库和读取失败各有说明。词法检索适用于界面线程，语义检索在后台线程运行。
- `ui/grounded_chat_dialog.py`、`ui/pages/profile_page.py` 的提示词引导助手给出一句结论、3 到 5 条有执行人和时限的步骤、可使用的沟通话术、待核实材料与风险。基于制度的建议引用标题，未匹配到条款时给出常规处理办法。
- 两处学生 AI 入口按账号和学号共用加密记录 `cache/chat_history_<学号>.json.enc`。载荷为 `{"schema": 1, "turns": [{"role": "user", "text": "…", "time": "…"}]}`，最多保留最近 400 条消息。用户问题和助手回复脱敏后写入。关闭并重开学生资料的对话窗口，或由成长档案的「全学期 AI 分析」进入，可回看同一学生的记录。

#### 党员发展与日期控件

- `core/database.py`、`core/party.py` 在加密学生主档增加 `party_year`（连续两年）和 `party_since`（有效日期且不晚于今天）。旧行缺字段时读取为空。支持按学号批量标记和清除，整批校验后一次写入，沿用修改学生信息的审计。学年从 9 月起算，可选最近 8 个学年。
- `ui/pages/party_page.py` 提供全部名册和五个阶段页，同班学生集中展示。行首「选择」勾选列点击即多选（无需 Ctrl），勾选状态与表格选择模型双向同步；「选择」表头可全选 / 取消全选；选中行绘制蓝色呼吸圆角描边（见 §32.7.2）。支持批量保存和清除。保存须选学年，除团员外须选正式确立日期。红底金字圆角徽章采用共享呼吸时钟。
- `ui/pages/student_details.py`、`ui/widgets/date_input.py` 和 `ui/styles.qss` 统一生日和正式确立日期的下拉日历，以及下拉列表的外观。共享日期控件绘制品牌色箭头和圆角边框，谈话时间与制度日期复用同一实现。生日可保留为空，日历最大日期为当天。

#### 验收

| 范围 | 结果 |
| --- | --- |
| 全量 pytest | 收集 1251 项（含 `tools/` 的 44 项），11 批全部通过，0 失败、0 跳过 |
| 源码自检与真实启动 | `RESULT: ALL OK` 和 `BOOTCHECK: ALL OK`，封板四文件 SHA-256 吻合 |
| 静态检查 | 最终核对 177 个文件。扫描 65 处新增界面文案，未发现 Markdown 标记、emoji、「激活」或写死版本号 |
| Windows 150% DPI | 登录窗、主窗 8 个导航页、6 个党员发展 Tab、可滚动到达的批量操作栏、生日日历、学生资料与成长档案的 AI 历史均已截图。294 个鼠标扫描点未出现几何位移或悬停重算 |
| AI 验收口径 | 使用合成制度、学生和流式回复核验提示词、加密写入和跨入口回显。截图中的答复来自合成推理 |

群主复核（2026-12-01）：最终快照 `pytest --collect-only` 收集 1252 项（含 `tools/` 的 44 项），比 11 批全量时多 1 项，即日期控件收尾新增用例，已包含在上述 44 项专项复验中并通过。群主独立复跑制度检索、党员、党员页、学生资料与两处 AI 链路相关用例两批（各 52 项，学生资料 13 项重复计入）及 `main.py --selfcheck`，全部通过。

日期控件收尾复验以最终快照为准。党员阶段、党员页和学生资料三组共 44 项通过，最终源码自检再次通过。两处输入框右下区域均测得 26 个品牌色箭头像素、69 个主题边框像素、0 个深灰系统边框像素，点击右侧箭头均弹出日历。近景分别见 `birth-date-control.png` 和 `party-since-control.png`。

截图和日志在 `%TEMP%/tl_v202_q_task43/`。关键文件为 `login.png`、`party-0.png` 至 `party-5.png`、`party-batch-actions.png`、`birth-calendar.png`、`student-ai-restored.png`、`archive-ai-restored.png` 和 `pytest-batches.json`。

#### 32.7.1 2026-12-01 同版本号维护重打包（human #687）

- **背景**：human #687 要求重新打包并替换 `release/` 旧产物。版本仍锁 `2.0.2`，未新增迁移跳，未重新上传 GitHub 发行版或在线清单。
- **构建**：`build_exe.ps1 -Target release` 源码自检 `RESULT: ALL OK`，打包后 DLL 一致性校验通过；`build_installer.ps1` 用 Inno Setup 编译成功（`Successful compile`）。
- **exe 验证**：新 `dist/transcript-lens.exe` 直接执行 `--selfcheck` 得 `RESULT: ALL OK`（RC=0），`--bootcheck` 得 `BOOTCHECK: ALL OK`（RC=0，主窗 `isVisible`、`opacity=1.000`）。计划任务上下文运行单文件 exe 会以 -1 退出且不写报告，旧发布包做对照组同样复现，属本机单文件解包上下文限制；直接执行正常。
- **产物与哈希（2026-12-01 旧包，已被 §32.7.4 取代并作废）**：

| 产物 | 字节数 | SHA-256 |
| --- | --- | --- |
| `dist/transcript-lens.exe` | 168,445,835 | `5158603d0a06438f7979213a8568db694ab61be8c94c9445aa2589ce325276a2` |
| `release/朝夕工作台-2.0.2.exe` | 168,445,835 | `5158603d0a06438f7979213a8568db694ab61be8c94c9445aa2589ce325276a2` |
| `release/朝夕工作台-2.0.2-安装向导.exe` | 169,287,852 | `afc7c5ff330da63d6fd09c2a18b58b2d1ef141bf142da371fd0e51f3c9104496` |

- **与旧包的区别**：上表仅作 **12-01** 构建历史存档，现已被 **2026-12-02** 重打包产物取代并作废（见 **§32.7.4**）。11-30 的 #29 包为 `0c54b67a…`，三者版本号同为 `2.0.2` 但字节不同——**引用哈希时必须带构建日期**，否则会把不同构建的包混为一谈。旧版单文件 exe 已按 §40 清理，`update/manifest.json` 未改动。

#### 32.7.2 2026-12-01 党员发展页多选与选中描边（human #753）

- **现象**：human 反馈党员发展模块「鼠标点击一次只能选择一个、没有选中效果」，批量操作实际只能用 Ctrl / Shift 连选，且 QSS 选中底色与白底只差一档，多选后肉眼几乎看不出来。
- **修复**（`ui/pages/party_page.py`）：
  - `COLUMN_TITLES` 新增行首「选择」列（`SELECT_COLUMN`），`_PartyRosterTable.mousePressEvent` 拦截该列按下事件，点击即切换勾选、**不再清空其他行**；分组头行 `NoItemFlags` 不参与勾选。
  - 勾选列与 `QItemSelectionModel` 双向同步：勾选 → `Select | Rows`；Ctrl / Shift 连选 → `sync_selection_checks()` 把勾选框刷成一致。批量栏仍以 `selected_sids()` 为唯一判据。
  - 「选择」表头单击 = 全选本页，再单击 = 清空；`_RosterPage.selection_changed` 信号负责刷新「已选 N 人」（表头路径是静默选择，不会发 `itemSelectionChanged`）。
  - 选中行由 `_PartyRosterTable.paintEvent` 在 `super().paintEvent()` 之后绘制整行蓝色圆角描边 + 淡色填充，透明度随共享低频时钟相位变化；**只用 QPainter，不挂 QGraphicsEffect**（AGENTS §4b / §17）。帧的左右边界按可见列范围计算，分组头行不画。
  - 批量栏新增提示「勾选行首方框即可多选，也可按 Ctrl / Shift 点击整行」。
- **判据**（`tests/test_party_page.py`）：新增 1 项用例覆盖——不按 Ctrl 连点两行得到 2 人选中；Ctrl 点整行后勾选框同步打勾；选中行顶边条带蓝色描边像素 > 40，未选中行同条带为 0；把共享时钟相位拨到 0 / 1 时描边像素颜色必须不同（证明是呼吸框而非静态框）；「选择」表头两次点击完成全选 / 清空。
- **回归**：`tests/test_party_page.py` **15 passed**；相关数据层与档案页联跑 **150 passed**；全量 **1253 passed / 0 failed**（12 批串行，含 `tools/` 44 项）；`main.py --selfcheck` = `RESULT: ALL OK`。
- **版本边界**：仍为 `2.0.2`，未新增迁移跳、未重新打包、未改动 `dist/`、`release/` 与在线清单。

#### 32.7.3 2026-12-02 安装向导旧版检测、卸载升级与降级防护（human #749 / #50）

- **背景**（human #749）：旧版安装向导仅靠覆盖文件安装，不主动告知已有版本、不支持「先卸载再重装」，也缺少降级风险提示。
- **实现与审校加固**（`installer/transcript-lens.iss`）：
  - **同源注册表绑定与归属校验**：`TryReadInstallRecordFromRoot` 按 `HKCU64 → HKCU32 → HKLM64 → HKLM32`（32 位系统 `HKCU → HKLM`）顺序在同一注册表根与视图原子读取 `DisplayVersion`、`InstallLocation`（或 `Inno Setup: App Path`）、`UninstallString`（或 `QuietUninstallString`）、`DisplayName` 与 `Publisher`，严禁跨 HKCU/HKLM 或 32/64 位视图混读回退。无注册表记录时，仅在默认目录同时存在 `transcript-lens.exe`、`unins000.exe` 与 `unins000.dat` 时回退判定。`ResolveAndVerifyUninstaller` 核验 `unins*.exe` 命名、同名 `.dat`、目录一致性及程序/品牌标识；归属不明或卸载器缺失时禁止自动卸载，明确提示用户先手动卸载。
  - **先退出旧程序与二阶段清理轮询**：检测到同版或旧版时询问「覆盖安装（推荐）」或「先卸载旧版本，再全新安装」。选择先卸载再装进入 `ssInstall` 后，`IsOldAppRunning()` 检出 `transcript-lens.exe` 运行中则要求用户正常退出旧程序（重试/取消），避免文件占用遗留待重启清理项；静默卸载返回 `0` 后，`WaitForUninstallCleanup` 轮询最长 30 秒（120 × 250ms）核验旧卸载注册表项已移除、原卸载器与主程序已清理（防 Inno Setup 6.7.4 二阶段删卸载器竞争），`HasPendingFileRenameForDir` 再校验 `PendingFileRenameOperations` 无涉及旧目录或目标安装目录的待重启删除残留。两种安装路径均不改动 `%LOCALAPPDATA%\SGMS` 数据。
  - **降级防护口径**：`WizardSilent` 静默模式检测到本机版本高于当前安装包时默认中止退出（返回非零退出码），严禁跳过版本校验静默覆盖降级；交互模式明确警示「旧版本程序可能无法打开已由新版迁移的本地成绩库」，须用户二次确认后方可继续。
- **文档与验收边界**：阶段 A（锁定提交 `f3d7f06`）已同步 `README.md`、`README.en.md`、`docs/DISTRIBUTION.md`、`manual/使用说明书.md`、`CHANGELOG_v2.0.2.md` 与 `release/release_notes_v2.0.2.md`；`transcript-lens.iss` 已通过 Inno Setup 6.7.4 `ISCC` 编译验证（exit 0）。全量安装包矩阵验收、前端抽检、重打包及新校验值回填已于阶段 B1/B2/C 完成（见 §32.7.4），版本号维持 `2.0.2`。

#### 32.7.4 2026-12-02 同版本号维护重打包与全场景验收（#54 / #55 / #56）

- **构建基线**：源码锁定提交 `f3d7f061f114cbde1e3b65859276d5018112c638`（`f3d7f06`），构建与验收日期 `2026-12-02`。版本号维持 `2.0.2`，`core/migrator.py` 不加迁移跳，封板四文件未动，`update/manifest.json` 未改动（在线更新仍对应 2026-11-30 已发布构建）。
- **现行产物与哈希**（已取代 §32.7.1 的 2026-12-01 旧包 `5158603d…` / `afc7c5ff…`）：

| 产物 | 字节数 | SHA-256 |
| --- | --- | --- |
| `dist/transcript-lens.exe` | 168,450,711 | `8ca3f09c4f658123cd61f7e3dae029212005c99eeed90c58c00abc887f4a6dd2` |
| `release/朝夕工作台-2.0.2.exe` | 168,450,711 | `8ca3f09c4f658123cd61f7e3dae029212005c99eeed90c58c00abc887f4a6dd2` |
| `release/朝夕工作台-2.0.2-安装向导.exe` | 169,296,299 | `1c9ce98f19f4a752e93c06106872f0da0045a71b3fd223c89b76a0def120f2de` |

- **阶段 B1（#54 · 安装矩阵与冻结 exe 自检）**：`dist/`、`release/` 单文件包与安装后 `transcript-lens.exe` 三处逐字节一致；冻结 exe `--selfcheck` = `RESULT: ALL OK`（RC=0），`--bootcheck` = `BOOTCHECK: ALL OK`（RC=0）。隔离宿主机矩阵完成 11 项全场景测试（干净安装、静默升级、同版覆盖、静默降级中止、交互降级二次确认、交互取消退出、卸载器目录不一致阻断、卸载器缺失阻断、旧程序运行中阻断、先卸载再全新安装、自定义路径安装 + 装后自检 + 卸载清理宿主机 HKCU 零残留），隔离 `SGMS` 的 `users.json` 与 `u_00aef139/grades.enc` 逐字节零损毁。
- **阶段 B2（#55 · 冻结包前端 150% DPI 抽检）**：冻结包 `ui/styles.qss` 与 11 个 UI 核心模块字节码 100% 吻合 `f3d7f06`；45 项前端守卫及 `test_v202_materials.py` + `test_party_page.py`（41 项）全通过；150% DPI 真机常规与最大化（`tlMaximized="true"`）抽检通过（行首品牌蓝对勾、多选蓝呼吸描边、阶段列红底金字胶囊未回退 D1、确立日期日历星期头无裁切、主窗切页与悬停零抖动/零空白残留，残留进程为 0）。
- **阶段 C（#56 · 产物替换、三方一致与全量回归）**：本地 `dist/` 与 `release/` 已替换为上述现行产物并清理混淆旧包；`dist/transcript-lens.exe.sha256`、`release/*.sha256`、`CHANGELOG_v2.0.2.md`、`docs/DEV_SUMMARY.md`、`docs/DISTRIBUTION.md`、`README.md` / `README.en.md`、`release/release_notes_v2.0.2.md` 三方哈希一致；全量 pytest 分批回归 **1254 passed / 0 failed**（`tests/` 1210 + `tools/` 44）；`main.py --selfcheck` = `RESULT: ALL OK`（`docs/` 白名单 6 文件通过）。

---

### 32.8 v2.1.0 迭代（个人中心重构、摇号课表、分析排序、全量导出与仪表盘重布局）

本轮将 `core/version.py` 的 `CURRENT_VERSION` 升格为 **`2.1.0`**，并在 `core/migrator.py` 补齐 `2.0.2 -> 2.1.0` 迁移跳（新数据载荷按需懒创建，零破坏旧库）。封板四文件（`core/calculator.py`、`core/parser.py`、`core/validator.py`、`tests/test_calc.py`）零改动。

#### 五项核心能力落地位置

| 项 | 核心实现 | 测试覆盖 |
|---|---|---|
| 1. 个人中心展示名解耦与悬浮大块卡片重构 | `core/crypto_store.py`、`ui/pages/account_page.py`、`ui/main_window.py`、`ui/welcome.py`、`ui/pages/workbench_page.py` | `tests/test_display_name.py`、`tests/test_account_page.py` |
| 2. 摇号选人关联课表（`.enc` 加密与统一抽签接口） | `core/lottery.py`、`core/database.py`、`core/student_deletion.py`、`ui/pages/lottery_page.py` | `tests/test_lottery.py`、`tests/test_lottery_page.py` |
| 3. 智育分析页表头一键点击排序（禁用 `setSortingEnabled`，`_view_order` 稳定重排） | `ui/pages/analysis_page.py` | `tests/test_analysis_sort.py` |
| 4. 程序设置页一键导出全部数据（加密归档 / 脱敏汇总报表 + 原子防覆盖提交） | `core/full_export.py`、`core/exporter.py`、`ui/pages/settings_page.py` | `tests/test_full_export.py` |
| 5. 仪表盘重布局（一键选人 / 今日待办 / 心灵预警圆环图 + 锁库即时清空） | `ui/pages/workbench_page.py`、`ui/widgets/workbench_ring.py`、`ui/workbench_widgets.py`、`core/workbench_cleanup.py` | `tests/test_workbench_dashboard.py` |

#### 阶段 4A 源码基线验收（Commit 1 预检）

- **全量回归**：`pytest` 分 5 批执行（清 `PYTHONHOME` + `PYTHONPATH=.deps\v200`，offscreen），总计 **1330 passed / 0 failed**（`tests/` 1286 项 + `tools/` 44 项）；`tests/test_v202_materials.py` 已将 `lottery_page` 纳入全页高级材质、呼吸动效与零 `QGraphicsOpacityEffect` 守卫（25 passed）。
- **源码自检与真机启动**：`main.py --selfcheck` = `RESULT: ALL OK`（封板四文件 SHA-256 全部吻合、凭据反扫 0 命中、`docs/` 严格 6 文件白名单通过、无死链接、`ui/` 0 处版本号字面量）；`main.py --bootcheck` = `BOOTCHECK: ALL OK`（主窗 `isVisible()`、`opacity=1.000`）。

#### 阶段 4B / 4C 构建与验收记录

v2.1.0 待发布构建基于提交 `aa01be9`。

| 产物 | 字节数 | SHA-256 |
| --- | ---: | --- |
| `dist/transcript-lens.exe` | 168,612,344 | `eaa3ba39ca976f17418bf25351281ff5a6d881a1c41dffed40f72b07cc76a870` |
| `朝夕工作台-2.1.0.exe` | 168,612,344 | `eaa3ba39ca976f17418bf25351281ff5a6d881a1c41dffed40f72b07cc76a870` |
| `朝夕工作台-2.1.0-安装向导.exe` | 169,457,707 | `10f898d810db804ad66accbca12fa1aba99f6183b26578971902d7cf70b3284d` |

- **冻结包与界面验收**。冻结单文件 EXE 的 `--selfcheck` 和 `--bootcheck` 均退出 0。按 #66 验收结论，Windows 150% DPI 真机常规与最大化像素抽检通过，侧栏无 emoji。
- **三方预回填**。`dist/transcript-lens.exe` 与分发用单文件 EXE 逐字节一致，三个产物各自的 `.sha256` 均与实算值吻合。 `update/manifest.json` 的 `_candidate` 段记录本地验收值。发布附件上传并通过公开直链校验后，再更新面向客户端的顶层 `version`、`published` 和 `app`。
- **安装矩阵**。安装矩阵（#65）按方案 A 验收。用例 1–4 的干净安装、2.0.2 → 2.1.0 静默升级、同版本覆盖和静默降级拦截均通过实机验证。用例 11 采用默认路径安装后的 `--selfcheck`、`--bootcheck` 实机双通过及用例 02 的独立卸载清理日志收口。自定义路径安装及最终卸载未实跑。其余 6 项交互路径通过 Inno Setup 脚本静态等效验收。
- **安装取证与构建基线**。实机取证记录的基线为 `6a4e7db`，候选包的构建基线为 `aa01be9`。两个提交的安装器配置和打包脚本一致。取证记录中已装主程序的 SHA-256 与 `dist/` 本地入口和 `release/` 分发单文件一致。 证据归档位于 `build/_matrix_tmp/evidence-65-auto/task65-evidence.zip`。

---

### 32.9 v2.2.0 迭代（党员发展多支部、组织架构导入、导师自核积分与称号）

本轮将 `core/version.py` 的 `CURRENT_VERSION` 升格为 **`2.2.0`**，并在 `core/migrator.py` 补齐 `2.1.0 -> 2.2.0` 迁移跳（多支部与练习积分新载荷按需创建，零破坏旧库）。封板四文件（`core/calculator.py`、`core/parser.py`、`core/validator.py`、`tests/test_calc.py`）零改动。隔离工作树 `朝夕工作台-v220`（`feat/v2.2.0`）已干净合入最新 `master`（含 v2.1.0 发布提交 `98d51b6`）。

#### 主要能力落地位置

| 项 | 核心实现 | 测试覆盖 |
|---|---|---|
| 1. 党员发展多支部工作区（空态悬浮卡、支部导航、五阶段时间轴、按班分组名册、本地搜索、批量设立） | `core/party.py`、`ui/pages/party_page.py`、`ui/widgets/party_timeline.py`、`ui/widgets/party_badge.py` | `tests/test_party_branches.py`、`tests/test_party_page.py`、`tests/test_v220_party_widgets.py` |
| 2. 党建组织架构批量导入（离线解析多级文本、歧义项默认不勾选、人工确认后落盘） | `core/party_branch_parser.py`、`ui/dialogs/party_branch_import_dialog.py` | `tests/test_party_branch_parser.py`、`tests/test_v220_party_import_dialog.py` |
| 3. 多支部数据生命周期与导出（学号改删/班级清理/一键清理联动、加密归档、脱敏报表仅输出匿名支部汇总计数） | `core/database.py`、`core/party.py`、`core/student_deletion.py`、`core/workbench_cleanup.py`、`core/full_export.py` | `tests/test_party_lifecycle.py`、`tests/test_party_export.py` |
| 4. 导师自核积分与称号（每日配额与倍率、完美奖励、幂等结算、积分与称号同载荷原子写入、Lv.1–Lv.6 称号与展示名替换） | `core/mentor_practice.py`、`core/mentor_points.py`、`core/sensitive_vault.py`、`ui/mentor_practice_dialog.py`、`ui/pages/mentor_page.py`、`ui/welcome.py` | `tests/test_mentor_practice.py`、`tests/test_mentor_practice_settlement.py`、`tests/test_mentor_points.py`、`tests/test_mentor_title_ui.py`、`tests/test_mentor_practice_ui.py` |
| 5. 界面与动效适配（个人中心、成长档案、工作台、主窗与欢迎页；纯 `QPainter` 与共享低频呼吸时钟，零 graphics effect） | `ui/pages/account_page.py`、`ui/pages/archive_page.py`、`ui/pages/student_overview.py`、`ui/pages/workbench_page.py`、`ui/main_window.py`、`ui/tokens.py`、`ui/materials.py` | `tests/test_party_page.py`、`tests/test_mentor_title_ui.py`、`tests/test_v202_materials.py` |

#### 隔离验证

- **定向回归**：9 份关键测试（版本迁移、支部解析/存储/生命周期/脱敏导出、积分结算、页面隔离、组织架构导入弹窗、称号界面）共 **189 passed / 0 failed**；补充关联回归 7 份（练习与积分、党员页、组织架构控件、全量导出、导师实践与称号界面、页面材质）共 **111 passed / 0 failed**。
- **源码自检**：在隔离工作树加载 `.deps\v200` 运行 `python main.py --selfcheck`，结果 `RESULT: ALL OK`（封板四文件 SHA-256 吻合、`docs/` 严格 6 文件白名单通过、`ui/` 版本号一致为 v2.2.0）。
- **打包与产物**：在 `master`（`294a32e`）执行 `build_exe.ps1 -Target release` 与 `build_installer.ps1`，生成 `release/朝夕工作台-2.2.0.exe` 与 `release/朝夕工作台-2.2.0-安装向导.exe` 及同名 `.sha256`。打包脚本内置的源码自检、冻结单文件 EXE `--selfcheck`（`RESULT: ALL OK`）与 `--bootcheck`（`BOOTCHECK: ALL OK`）均通过，DLL 一致性校验通过，构建后无 `transcript-lens*` 残留进程。

| 产物 | 字节数 | SHA-256 |
| --- | ---: | --- |
| `dist/transcript-lens.exe` | 168,799,506 | `921f574ae500c784d63b8fa9d5205af872b3074054eabf9100e09d3842dd149c` |
| `朝夕工作台-2.2.0.exe` | 168,799,506 | `921f574ae500c784d63b8fa9d5205af872b3074054eabf9100e09d3842dd149c` |
| `朝夕工作台-2.2.0-安装向导.exe` | 169,644,043 | `787d57792cdbeda217b3c5dc15d1b8c9b142e3292e5446ef3c7bab412d010ecf` |

- **三方预回填**：`dist/transcript-lens.exe` 与分发用单文件 EXE 逐字节一致，三个产物各自的 `.sha256` 均与实算值吻合；`update/manifest.json` 的 `_candidate` 段已更新为 `2.2.0`（`source_commit` = `294a32e`），`CHANGELOG_v2.2.0.md`、`docs/DEV_SUMMARY.md`、`docs/DISTRIBUTION.md` 与 `release/release_notes_v2.2.0.md` 的字节数与 SHA-256 一致。
- **发布边界**：v2.2.0 仍处候选发布态，顶层在线更新字段 `version` / `published` / `app` 保持已发布的 2.0.2 不变；公开附件上传并通过直链校验后再更新，并执行打标与双端推送。

---

### 32.10 v2.2.x 阶段 1 开屏与转场覆盖层动画（任务 #129 / #130）

- **新版开屏覆盖层（`ui/startup_intro.py`）**：
  - `StartupIntro` 挂在 `MainWindow` 上（`host=MainWindow`、`anchor=window.intro_anchor`），以侧栏 34×34 品牌图标为唯一落点，绘制山脊、晨光、飞鸟与落锤水波；`duration_ms = 4250`，落锤 `strike()` 负责震动衰减。
  - `LoginIntro` 继承同一绘制基类，`duration_ms = 1450`，以晨光由左向右揭开登录/注册表单。
  - 两者均为普通子控件覆盖层（零 `QGraphicsOpacityEffect`），点击、Esc / Space / Enter 与 `duration_ms + 750ms` 兜底均可跳过；结束或异常发 `finished`、`deleteLater` 并恢复锚点图标，绘制异常写 `intro` / `login_intro` 日志后收尾。
  - `main.py`：`AppFlow.start()` 先验证 session token，有效则 `greet_then_main()` 直接构建并显示 `MainWindow` 后播放 `StartupIntro`，无效则 `show_login()`；旧的 `_after_splash()` / `_prewarm_main()` / `_after_welcome()` / `_retiring_splash` 链路移除，模块头部启动顺序注释同步为新链路。`CHECK_MODULES` 登记 `ui.startup_intro`（自检共 62 个模块）。`run_bootcheck()` 断言同步为「外观偏好已隔离（开屏动画默认开启）」「有效令牌直接进入工作台动画」「动画结束、主窗可用」「未显示旧版开屏」「开屏覆盖层已清理」「侧栏品牌图标已恢复 34x34」；运行期把 `TL_UI_STATE` 指向临时 `work/ui_state.ini` 以隔离外层偏好，并在 `finally` 还原原环境变量。
- **外观偏好开关（`ui/materials.py` / `ui/pages/settings_page.py`）**：
  - `AppearancePrefs` 新增第三项 `startup_animation`，`INTRO_KEY = "appearance/startup_animation"` 持久化到 `<数据根>/ui_state.ini`（默认 `True`）；`set_appearance_prefs(startup_animation=...)` 即时更新全局状态。
  - 设置页「外观与动效」新增 `_intro_box`「开屏动画（登录页与工作台，点击可跳过）」，切换即 `_save_intro()` 落盘并在状态行提示。
  - 关闭后 `AppFlow.greet_then_main()` 直接显示工作台、`LoginWindow.run()` 跳过 `LoginIntro`；重新开启后下一次启动生效。
- **转场与主窗锚点（`ui/anim.py` / `ui/main_window.py` / `ui/login_window.py`）**：
  - `ui.anim.reveal_page(stack, origin=None, reverse=False)` 导出并复用 `_PageCover` 幕布：登录/注册切换带点击原点水波（420ms），智育/奖学金标签、学生详情进出与返回带方向光带；重复切换立即清理旧幕布并移除事件过滤器，栈缩放时幕布跟随并清理。
  - `MainWindow.brand_icon`（34×34）同时作为 `intro_anchor`；顶栏不保留独立占位图标，`StartupIntro` 结束后恢复侧栏 34×34 品牌图标。
- **兼容性回归收口（任务 #130）**：
  - 定向排查仓库内对 `AppFlow`、`SplashScreen`、`WelcomeWindow`、`AppearancePrefs`、`startup_animation` 的测试引用：旧欢迎页、材质与称号测试继续覆盖独立组件 `WelcomeWindow` / `SplashScreen`，语义无需改动；新增 `tests/test_startup_intro.py` 覆盖落锤曲线、点击/Esc/等待跳过、登录各路由（不勾选记住、记住、过期令牌、关闭动画）、登录/注册与工作台子页柔光幕布、单 Logo 锚点 34×34 与像素尺寸、`reveal_page` 导出与事件过滤器清理、无 `_data_root` 时绘制异常兜底，以及 `CHECK_MODULES` 含 `ui.startup_intro` 与 `_live_startup_intro()` 覆盖层清理探测。
  - 定向回归（`QT_QPA_PLATFORM=offscreen`，加载 `.deps\v200`）：`tests/test_startup_intro.py`、`tests/test_v202_materials.py`、`tests/test_account_page.py`、`tests/test_startup_robustness.py`、`tests/test_v199_first_run_and_overview.py`、`tests/test_v202_page_polish.py`、`tests/test_mentor_title_ui.py` 共 **70 passed / 0 failed**。
  - 源码自检：`python main.py --selfcheck` 在临时副本按群主拍板的 #131 命名整改（`branch_activated` → `branch_selected` 等 9 处）后为 `RESULT: ALL OK`（`CHECK_MODULES` 62 个模块含 `ui.startup_intro`；主工作树全树复跑待 #131 落地该整改——该句为阶段 1 收口时点记录，#131 落地后的主工作树全树自检结果见 §32.11）。真实启动检查：`python main.py --bootcheck` → `BOOTCHECK: ALL OK`（自动登录 → 工作台动画 → 主窗可见、不透明、未残留旧版开屏、`StartupIntro` 已清理、侧栏 34×34 品牌图标已恢复；建 app 到主窗可见 5.51s）。另以内容为 `startup_animation=false` 的临时 `ui_state.ini` 预设 `TL_UI_STATE` 复跑 `--bootcheck`，结果仍为 `BOOTCHECK: ALL OK` 且原偏好文件逐字节未变，验证外层偏好隔离生效。

---

### 32.11 v2.2.x 阶段 2 前端体验升级（党建组织树形下拉 / 摇号过渡动画 / 导师自测引导与连对庆祝）

- **党建组织树形下拉（任务 #131，`core/party.py` / `ui/pages/party_page.py`）**：
  - `core/party.py` 新增 `PartyOrgNode`、`split_org_path()`、`build_party_org_tree()`、`flatten_party_org_tree()`：按 `org_path` 包含关系构建多级党组织树并保持支部输入顺序；同一路径前缀自动合并为同一个上级分组节点，`org_path` 为空的孤立支部直接置顶层，不同上级下的同名支部分别挂载并保留独立 `branch_id`；真实支部的完整路径恰好是另一支部上级前缀时合并为同一节点（兼任上级，既可选又含子节点）；异常情况下同路径不同 `branch_id` 保留两个独立节点避免丢失数据。
  - `ui/pages/party_page.py` 新增 `PartyOrgComboBox` 与 `_PartyOrgTreeDelegate`：纯 `QPainter` 绘制层级缩进、展开箭头、选中勾与「N 个支部」计数；纯上层分组节点只保留展开/收起、不可选中，真实支部节点（含兼任上级、带子节点的支部）可点击选中并发出 `branch_selected`（信号命名沿用 #131 整改，不再使用 `branch_activated`）；带子节点的节点支持箭头独立折叠/展开，设置当前支部时自动展开祖先路径，重置/登出时清理节点映射与当前选中。
  - 回归（`tests/test_party_page.py`）：新增组织树层级隔离与兼任上级节点构建、下拉纯分组不可选/兼任上级支部可选/箭头点击展开与折叠断言。
- **摇号选人纯 QPainter 过渡动画（任务 #143，`ui/pages/lottery_page.py`）**：
  - 新增 `_compute_roll_frame_state()` 与 `_LotteryRollCanvas`：总时长 1800ms 的纯 `QPainter` 过渡时间轴（0–160ms 入场淡入/纵向展开、160–900ms 线性高速滚动、900–1500ms 以 OutQuart 为主混合减速、1500–1660ms 定格峰值（文字放大与副标题淡入）、1660–1800ms OutBack 回弹落定，1560–1800ms 叠加主色扩散脉冲），不使用 `QGraphicsOpacityEffect` 与硬编码十六进制色值。
  - 减速定格期间显示候选滚轮，支持点击/按钮跳过；防连点：动画播放中点击抽取不重复发起，`_preview` 与同名学生身份按学号区分；关闭动画（减弱动效偏好）时直接走原落盘抽取路径。
  - 容错与清理：页面隐藏、子页关闭、登出或锁库时停止定时器并安全释放画布；预览候选失败时保留抽中卡片、唯一落盘记录与「候选预览失败」提示，清空旧候选表与旧人数胶囊并置为「可抽人数待刷新」，刷新恢复后自动清理提示并恢复按钮。
  - 回归（`tests/test_lottery_page.py`）：新增时间轴自然结束与离屏像素、跳过/防连点/同名身份、隐藏与子页关闭清理/减弱动效、零硬编码色值与闸门合规、待落盘名册日志恢复、预览失败降级等用例。
- **导师自测测前引导与连对粒子庆祝（任务 #144，`ui/mentor_practice_dialog.py`）**：
  - 测前倒计时改为三段纯 `QPainter` 淡入淡出引导（`INTRO_STAGE_TEXTS = ("测试要开始了", "准备好了吗？", "开始")`，`INTRO_STAGE_DURATIONS_MS = (1050, 1050, 900)`，共 3000ms）：前两段淡入上移/缩放，末段「开始」爆发回弹并叠加径向光晕、扩散细环与文字微震；按钮为「跳过引导」与「关闭练习」：仅自然结束或点「跳过引导」进入答题页，关闭练习/关闭窗口/锁库不进入答题而走清理退出路径；各路径均只触发一次并安全清理定时器与画布、恢复呼吸时钟。
  - 答题过程新增连对庆祝：`compute_trailing_correct_streak()` 从 `round["answers"]` 末尾统计连对，`streak_celebration_spec()` 在连对 2 次触发 24 粒 550ms 双侧彩花、连对 3 次及逢 5 倍数触发 48 粒 850ms 彩花+双侧放射烟花；粒子使用 20 槽色板与几何形状，`WA_TransparentForMouseEvents` 不阻塞答题，与页 2 结算 26 粒 1600ms 粒子物理隔离，答错或重开重置连对计数并响应减弱动效。
  - 回归（`tests/test_mentor_practice_ui.py`）：覆盖三段引导顺序与清理、离屏像素与 150% DPI、减弱动效、连对彩花/烟花触发与重置等断言。
- **阶段 2 收口验证基线（任务 #145，主工作树，加载 `.deps\v200`）**：
  - 定向回归（`QT_QPA_PLATFORM=offscreen`）：`tests/test_party_page.py`、`tests/test_lottery_page.py`、`tests/test_mentor_practice_ui.py`、`tests/test_startup_intro.py` 共 **60 passed / 0 failed**。
  - 源码自检：`python main.py --selfcheck` → `RESULT: ALL OK`（封板四文件 SHA-256 吻合、`docs/` 6 文件白名单通过、`_removed_gate_report` 全绿）。
  - 真实启动检查：`python main.py --bootcheck` → `BOOTCHECK: ALL OK`（自动登录 → 工作台动画 → 主窗可见且不透明、未显示旧版开屏、`StartupIntro` 已清理、侧栏品牌图标 34×34 已恢复；建 app 到主窗可见 5.28s）。

---

### 32.12 v2.2.x 阶段 4：方案 1A 启动/便携策略、党建界面重塑、丝滑切页与校园网双源更新

阶段 4（路线「阶段 4 · 党建界面重塑、丝滑切页动效、校园网双源更新与启动优化」）覆盖任务 #163–#170，版本仍为 `2.2.0`，不新增 `docs/` 白名单外文件。

- **方案 1A 启动与分发策略（任务 #168，`build_exe.ps1` / `docs/DISTRIBUTION.md`）**：
  - `-Target release` 产出三份产物：① 单文件便携版（onefile + asInvoker，解包到 `%LOCALAPPDATA%\SGMS_RunCache`）；② 安装版目录载荷（`dist\installed\transcript-lens\`，onedir + `--uac-admin`，内嵌 `requireAdministrator` 清单，供 Inno Setup 安装到 `{autopf}\朝夕工作台`）；③ 新增绿色免安装便携目录（`dist\portable\transcript-lens\`，`--onedir --windowed` + asInvoker，零临时目录解包），压成 `dist\portable\朝夕工作台-<版本>-便携版.zip` 并复制到 `release\`，同步生成同名 `.sha256`，重新构建时清理旧版便携包。
  - 三份产物分别用 PE `RT_MANIFEST` 资源校验清单级别（单文件与绿色便携目录 `asInvoker`，安装版目录 `requireAdministrator`）；绿色便携目录同样跑 `--selfcheck`/`--bootcheck`，ZIP 内容校验必须包含主程序 `transcript-lens.exe` 与 `_internal` 依赖目录。`build_exe.ps1` 保持 UTF-8 BOM，PowerShell 5.1 解析 0 错误。
  - 分发口径（`docs/DISTRIBUTION.md`）：**日常使用主推安装向导版**（onedir 零临时目录解包 + 默认管理员启动）；单文件便携版的解包目录由 `build_exe.ps1` 的 `--runtime-tmpdir`（默认 `%LOCALAPPDATA%\SGMS_RunCache`）固定，**与单文件 EXE 存放的盘符/目录无关**，把 EXE 移到非系统盘不会改变解包位置；若该解包目录被安全软件/临时目录策略拦截（`Could not create temporary directory!`），应改用安装向导版或绿色免安装便携版。绿色免安装便携版为 onedir（含 `_internal`），会被 `core.update_apply.is_installed_build()` 判为安装版目录、应用内更新拒绝单文件原地替换并提示安装向导；其升级方式为手动下载并核对新版 `朝夕工作台-<版本>-便携版.zip` 后退出旧进程、解压替换（步骤见 `docs/DISTRIBUTION.md`）。
- **党建旧版待迁入与界面重塑（任务 #164 / #165 / #170，`core/party.py` / `ui/pages/party_page.py` / `ui/dialogs/party_branch_import_dialog.py`）**：
  - 旧版待迁入口径统一：新增 `LegacyPartyRecord`、`legacy_pending_records()` 与 `PartyWorkspace.legacy_records`，`load_party_workspace`、页面横幅与导入弹窗共用同一真源；缺少学号（`name:` 键）记录保留并标记 `missing_sid`，不再出现“提示 N 条但点开空无一物”。
  - 界面移除「全部名册」，改为底部/空阶段「新增成员」入口与 `PartyAddMembersDialog`（在册学生搜索、班级筛选、跨筛选保选、单选/多选、目标阶段、现有支部状态提示与学年度/确立日期校验），提交后刷新名册与阶段计数。
  - 批量写入锁内原子防覆盖（#170）：`core/party.py` 新增并导出 `PartyMemberConflictError(ValueError)`（携带 `conflict_student_ids` / `existing_student_ids` / `archived_student_ids` / `branch_id`），`set_party_stage_bulk()` 新增默认 `False` 的 `reject_existing`、`require_active` 关键字参数；在 `ROSTER_WRITE_LOCK` 临界区内、落盘与审计之前完成非归档与当前支部防覆盖复核，任一冲突整批零落盘；旧主档路径（`branch_id=None`）传参数显式抛 `ValueError`。
  - 旧版横幅与页 0 空态统一按 `migratable_count > 0` 显隐：仅剩缺学号记录时彻底隐藏待迁入横幅并恢复常规空态；手动打开导入弹窗仍可在明细表查看缺学号条目及原因。
- **丝滑纯 `QPainter` 切页过渡（任务 #166，`ui/anim.py` / `ui/main_window.py`）**：
  - `StackSwitcher` 改为 **200ms `OutCubic` 双快照叠化 + 轻微方向位移**（旧页反向位移 ≤4px、新页进入位移 ≤12px，`SWITCH_DURATION_MS = 200` / `SWITCH_OLD_SHIFT_PX = 4.0` / `SWITCH_NEW_SHIFT_PX = 12.0`），叠化与位移只绘在 `_PageCover` 覆盖层上，目标页 `setCurrentIndex` 后保持最终几何原地绘制，零 `QGraphicsOpacityEffect`、零真实页面几何位移；每次切页绑定唯一请求标识（token），过期回调与快照被拒绝清理；关闭「启用轻呼吸动效」（`not is_breathing_enabled()`）时走无位移瞬切。
  - **验收门槛（群主拍板 `#3689`）**：① 页面切换准备与首帧快照采集 ≤50ms；② 单次切页总耗时 ≤260ms（含 200ms 动画）；③ 保留 `LOCK_TIMEOUT_MS = 1500` 看门狗落位与防连点锁，严禁提前解锁规避指标。同步修订 §10.3 / §32.4，旧 ≤165ms 口径作废。
  - **时延门槛冷/热切页取证（任务 #168 复审补充）**：取证条件为 150% DPI 离屏（`QT_QPA_PLATFORM=offscreen`、`QT_SCALE_FACTOR=1.5`）、1280×820 逻辑窗口、空工作台（无成绩/档案数据）、每轮独立进程；冷切 = 主窗可见后首次进入模型中心（页 6），热切 = 返回工作台（页 0）后再次进入模型中心。指标取 `StackSwitcher.last_prepare_ms`（受理点击 → 双快照采集完成）与 `last_transition_ms`（受理点击 → 200ms 动画落定）。本机两轮实测（准备/总耗时）：第 1 轮冷切模型中心 237.7/254.0ms、返回工作台 23.4/211.1ms、热切模型中心 75.9/209.6ms；第 2 轮冷切模型中心 203.5/233.9ms、返回工作台 20.1/212.0ms、热切模型中心 32.1/212.1ms。独立审查同条件两轮抽测：冷切模型中心准备 182.2ms、热切准备 44.8ms，所有样本总耗时 ≤224.3ms。结论：② 单次切页总耗时 ≤260ms 在全部样本满足（最大 254.0ms）；① 准备与首帧快照采集 ≤50ms 仅在已预热的轻量页/部分热切样本满足（返回工作台 20.1~23.4ms、审查热切 44.8ms），模型中心首次冷切 182.2~237.7ms 且本机第 1 轮热切也出现 75.9ms，均超过 50ms 门槛，**尚未达标**；需负责人决定是否将 ≤50ms 限定到热切/轻量页，或另立模型中心首次构建优化项。现有 `tests/test_startup_intro.py` 的 200/250/120ms 与 450ms 断言只作防超时看门，不构成 ≤50ms / ≤260ms 门槛取证。
- **选人去跳过与导师自测升级动效（任务 #167，`ui/pages/lottery_page.py` / `ui/mentor_practice_dialog.py`）**：
  - 选人页彻底移除「跳过动画」按钮、底部占位、左键跳过与 `Esc`/`Space`/`Return`/`Enter` 主动跳过快捷键；保留 1800ms 5 阶段纯 `QPainter` 滚动定格、动画期防连点、减弱动效直接落位，以及隐藏/切子页/登出/关闭窗口的内部强制收尾。
  - 导师自测：测前倒计时为 3000ms 四拍递增（3/2/1/开始，700/700/700/900ms，基准字号 48/64/82/96px，弹性缩放与递进光环）；连对升级为 2 连彩花（24 粒/550ms）、3 连烟花（48 粒/850ms）、5 连及倍数烟花+金色光波+连击徽标；结算为四档互斥（`first_max` 1800ms > `level_up` 1400ms > `perfect` 900ms > `normal` 650ms），首次满级/晋级有专属庆典，已满级重打不重播首满庆典；保留测前「跳过引导」按钮；全程零 emoji、零硬编码十六进制色值、零 `QGraphicsOpacityEffect`。
- **校园网双源更新与模型下载容错（任务 #164 / #169，`core/updater.py` / `core/ai/model_downloader.py` / `ui/model_center_dialog.py` / `update/manifest.json`）**：
  - 更新检查与下载顺序按负责人拍板为 **GitHub 首选、Gitee 备用自动回退**：短超时内 GitHub 不可达时自动无感回退读取 Gitee 清单及镜像/分片；`check_latest_version` / `check_for_update` 对外行为保持兼容。
  - 清单支持多镜像 URL（`urls`/`mirrors`）与 Gitee 100MB 分片（`parts`）自动切换、有限次断流/瞬时错误重试，全程只写 `.part` 并验 SHA-256 后原子替换，失败不损坏已有文件；报错文案区分主/备源失败原因；成功落位只清理下载器自建的 `.part` / `.part.src` 记录，保留相邻无关文件；恢复断点前校验来源记录，归属不明从零开始。
  - `core/ai/model_downloader.py` 严守零 HTTP import（复用 `core.updater`），模型多镜像回退与容错；模型中心把模型声明的 `expected_sha256` 与完整多源传入 `download_exe`，坏镜像在 `.part` 阶段即被拦截并自动切换备用镜像，已有模型与安装账本受保护。
- **阶段 4 收口验证（任务 #168）**：
  - 定向回归（`QT_QPA_PLATFORM=offscreen`，加载 `.deps\v200`）：党建核心+界面、更新/清单/模型下载、切页动画、选人、导师自测共 21 份测试分两批运行，**547 passed / 0 failed**。后端/网络/党建核心 14 份 425 项（`tests/test_party.py`、`test_party_branches.py`、`test_party_legacy_pending.py`、`test_party_lifecycle.py`、`test_party_export.py`、`test_party_branch_parser.py`、`test_update_install.py`、`test_manifest.py`、`test_updater_mirrors.py`、`test_updater_parts.py`、`test_update_tls.py`、`test_model_downloader_mirrors.py`、`test_model_center_enhanced.py`、`test_model_registry.py`）；界面/动效/选人/导师自测 7 份 122 项（`tests/test_party_page.py`、`test_v220_party_import_dialog.py`、`test_v220_party_widgets.py`、`test_startup_intro.py`、`test_v202_materials.py`、`test_lottery_page.py`、`test_mentor_practice_ui.py`）。
  - 源码自检：`python main.py --selfcheck` → `RESULT: ALL OK`（`_docs_gate_report` 6 文件白名单通过）；真实启动检查：`python main.py --bootcheck` → `BOOTCHECK: ALL OK`（自动登录 → 主窗可见且不透明、未显示旧版开屏、`StartupIntro` 已清理、侧栏品牌图标 34×34 已恢复）。
  - 本次未重新执行完整 release 打包（按任务约束不覆盖 `release\` 正式产物）；`build_exe.ps1` 通过 PowerShell 5.1 语法解析 0 错误与 UTF-8 BOM 校验，绿色便携版 ZIP 压缩与内容校验逻辑用临时目录探针验证通过，正式构建由后续打包流程执行。
  - 阶段 4 时延门槛取证补记：冷/热切页实测条件、两轮样本与适用边界已写入本节「时延门槛冷/热切页取证」；结论为总耗时 ≤260ms 全部样本满足、准备 ≤50ms 仅部分热切/轻量页满足，模型中心首次冷切 182.2~237.7ms 尚未达标，留待负责人拍板口径或另立优化任务。
  - 复审修复后复跑（2026-12-30）：`tests/test_update_install.py` **22 passed / 0 failed**；`python main.py --selfcheck` → `RESULT: ALL OK`（`docs/` 白名单 6 文件、无死链接）；`python main.py --bootcheck` → `BOOTCHECK: ALL OK`；`build_exe.ps1` 保留 UTF-8 BOM 且 PowerShell 5.1 解析 0 错误。
