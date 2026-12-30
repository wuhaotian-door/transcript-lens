# 朝夕工作台 · 分发与发版手册

> 面向维护者。看完这一页你就知道：**怎么发一版、文件放哪、
> 程序里那个「检查更新 → 下载 → 重启」是怎么跟发行版对接的。**
>
> 对应版本：v2.2.0（含 v2.2.x 阶段 4 分发策略）　　最后更新：2026-12-30

---

## 一、先看清楚：谁从哪拿什么

```
                        ┌─────────────────────────────────────┐
                        │  Gitee 仓库                          │
                        │  wuhaotiansystem/transcript-lens     │
                        └──────────────┬──────────────────────┘
                                       │
             ┌─────────────────────────┼─────────────────────────┐
             │                         │                         │
      ┌──────▼──────┐          ┌───────▼────────┐        ┌───────▼────────┐
      │ 源码          │          │ 发行版 Release  │        │ 发行版描述      │
      │ master 分支   │          │ （打 tag + 建） │        │ （markdown 正文）│
      └──────────────┘          └───────┬────────┘        └───────┬────────┘
                                        │                         │
                                        │ 只提供"版本号"            │ 提供"下载直链"
                                        │ tag_name                │ 主程序 / AI模型
                                        │                         │ sha256 / 体积
                                        └───────────┬─────────────┘
                                                    │
                          ┌─────────────────────────▼──────────────────────────┐
                          │  transcript-lens.exe（辅导员的机器）                 │
                          │                                                    │
                          │  ① 点「检查更新」                                    │
                          │     GET /releases/latest  → 404（还没发版时）        │
                          │     GET /releases         → [] 或 [最新那条]         │
                          │     比 tag_name 和 CURRENT_VERSION                  │
                          │                                                    │
                          │  ② 点「开始下载」                                    │
                          │     解析描述正文 → {"main": url, "ai_models": {...}} │
                          │     urllib.request 流式下到 %TEMP%\SGMS_Update\     │
                          │                                                    │
                          │  ③ 点「立即重启」（或下次启动自动接上）                │
                          │     备份旧 exe → 写 update.json → 生成 .bat → 退出   │
                          │     bat: 重试 copy → del 临时文件 → start 新 exe      │
                          └────────────────────────────────────────────────────┘
```

**三条边界**（charter v1.8 第四节）：

| 允许 | 条件 |
|---|---|
| 更新**检查** | 用户点「检查更新」，只读一次 Gitee 接口 |
| 更新**下载** | 用户点「开始下载」，只下他勾选的那几个文件 |
| AI 模型**下载** | 同上（走的是同一个下载器） |
| ❌ 自动更新 / 静默下载 | **永远不做**。启动时一次网络请求都不发 |
| ❌ telemetry / 埋点 / 崩溃上报 | 永远不做 |
| ❌ requests / httpx | 只用 `urllib.request` |

★ **文件本体不放 Gitee 的 release 附件里**（免费版对附件大小和流量都有限制），
而是放**网盘**，Gitee 的发行版描述里只贴**直链**。
程序只认描述里的链接，不关心文件实际存在哪。

### 日常使用与分发策略（方案 1A）

| 形态 | 产物 | 是否解包临时目录 | 权限清单 | 适用场景 |
|---|---|---|---|---|
| **安装向导版（日常使用主推）** | `release\朝夕工作台-<版本>-安装向导.exe`（由 `dist\installed\transcript-lens\` 的 onedir 载荷生成，安装到 `{autopf}\朝夕工作台`） | **否**（onedir 原地运行） | `requireAdministrator`（默认管理员启动） | 辅导员日常使用、首次安装或覆盖升级 |
| 绿色免安装便携版 | `release\朝夕工作台-<版本>-便携版.zip`（解压后运行 `transcript-lens\transcript-lens.exe`） | **否**（onedir 原地运行） | `asInvoker` | 需要免安装时优先选它；解压到任意可写目录即可，升级需手动替换新版 ZIP |
| 单文件便携版 | `release\朝夕工作台-<版本>.exe` | 是（固定解包到 `%LOCALAPPDATA%\SGMS_RunCache`，与 EXE 存放位置无关） | `asInvoker` | 单文件分发与在线更新替换；解包目录被策略拦截时改用安装向导版或绿色便携版 |

- **日常使用主推「安装向导版」**：`onedir` 零临时目录解包 + 默认管理员启动。安装目录位于受保护的 `{autopf}\朝夕工作台`，主程序内嵌 `requireAdministrator` 清单，双击即走 UAC 提权，不经过单文件版的临时目录解包路径。
- **单文件便携版**：`build_exe.ps1` 用 `--runtime-tmpdir $RuntimeTmpDir`（默认 `%LOCALAPPDATA%\SGMS_RunCache`）把单文件 EXE 的启动解包目录固定在当前用户的 `%LOCALAPPDATA%\SGMS_RunCache\_MEIxxxx`。**该解包目录与单文件 EXE 本身存放的盘符/目录无关**：把 EXE 移到非系统盘运行，启动时仍会解包到 `%LOCALAPPDATA%\SGMS_RunCache`，因此不能靠移动 EXE 绕开对解包目录的临时目录策略/安全软件拦截。若该目录被策略拦截（双击报 `Could not create temporary directory!`（无法创建临时目录）/ `Failed to create temporary directory`），请**改用安装向导版或绿色免安装便携版**。右键「以管理员身份运行」只在拦截源于当前用户对解包目录权限不足时可能有效；若拦截源于安全软件或组策略禁止在临时目录创建/执行文件，则管理员运行也无效，仍需改用 `onedir` 形态。维护者要改变单文件版的解包根目录，只能在构建时通过 `-RuntimeTmpDir` 指定新的可写路径并重新打包。
- **绿色免安装便携版（方案 1A）**：`build_exe.ps1 -Target release` 额外构建 `asInvoker` 的 onedir 目录并压成 `release\朝夕工作台-<版本>-便携版.zip`（同名 `.sha256`）。解压到任意可写目录（建议非系统盘，减少系统盘清理与权限策略影响），直接运行其中的 `transcript-lens\transcript-lens.exe`；无需安装，也不会自解包临时目录。
  - **免安装形态升级方式（手动替换 ZIP）**：绿色便携版解压后的程序目录包含 `_internal`，`core.update_apply.is_installed_build()` 会把含 `_internal`（或 `unins000.exe`/`unins000.dat`）的目录判定为安装版目录。应用内更新因此会拒绝用单文件便携包原地替换，并提示「下载并运行新版安装向导完成升级」。这条保护是**有意的**（防止把 onedir 程序目录换成单文件 EXE 后留下失配依赖），绿色便携版不支持应用内一键替换，升级按以下步骤手动完成：
    1. 从发行版下载新版 `朝夕工作台-<版本>-便携版.zip` 与同名 `.sha256`，用 `certutil -hashfile 朝夕工作台-<版本>-便携版.zip SHA256` 核对校验值；
    2. 完全退出正在运行的 `transcript-lens.exe`（确认任务管理器没有残留 `transcript-lens*` 进程）；
    3. 把新版 ZIP 解压到一个新的空目录，先运行新版确认可以正常启动；确认无误后关闭新版，再删除或改名旧便携目录，并把新目录放到原来的使用位置；
    4. 登录与成绩数据保存在 `%LOCALAPPDATA%\SGMS`，不随便携目录替换而变动；确认新版可用后再清理旧目录与旧 ZIP。

---

## 二、发版 SOP（六步）

### 第 1 步：改版本号（只改一行）

```python
# core/version.py
CURRENT_VERSION = "1.9"
```

★ **只改这一行。** 界面上所有版本号都从这里读，
`--selfcheck` 里有闸门会拦住任何写死在 `ui/` 里的版本号。

### 第 2 步：补迁移链的一跳

```python
# core/migrator.py
def _lift_1_8_to_1_9(data: dict[str, Any]) -> dict[str, Any]:
    """1.8 → 1.9：没有数据结构变化就原样返回。"""
    return data

_STEPS = (
    ("1.0", "1.6", _lift_1_0_to_1_6),
    ("1.6", "1.7", _lift_1_6_to_1_7),
    ("1.7", "1.8", _lift_1_7_to_1_8),
    ("1.8", "1.9", _lift_1_8_to_1_9),      # ← 新增这一跳
)
```

> ⚠️ **别省这一步。** 不补的话，老用户启动时会报
> `MigrationError: 没有从 v1.8 升级的路径` —— 实测踩过（v1.7 → v1.8 时）。

### 第 3 步：打包

```powershell
Get-Process -Name 'transcript-lens*' | Stop-Process -Force
Start-Sleep -Seconds 3          # 句柄释放有延迟，马上重打会被占用
.\build_exe.ps1 -Both
```

脚本会自己跑三道闸门，任何一道不过就直接中止：

1. **打包前**：源码 `--selfcheck`（数据链路 + 12 组策略闸门）；
2. **打包后**：`exe --selfcheck`；
3. **打包后**：`exe --bootcheck`（真实启动流程，退出码本身就是断言）。

`-Target release` 一次构建三份产物：单文件便携版、安装版 onedir 目录载荷（`dist\installed\transcript-lens\`，供安装向导使用）和绿色免安装便携目录（`dist\portable\transcript-lens\`，压成 `dist\portable\朝夕工作台-<版本>-便携版.zip`）。三份产物分别校验 UAC 清单资源（详见下方「日常使用与分发策略」）。

产物：

| 目标 | 路径 | 大小量级 | 给谁 |
|---|---|---|---|
| release 安装向导（日常使用主推） | `release\朝夕工作台-<版本>-安装向导.exe` | ~170MB | 首次安装或覆盖升级；onedir 零临时目录解包 + 默认管理员启动 |
| release 绿色免安装便携版 | `release\朝夕工作台-<版本>-便携版.zip` | ~170MB 压缩包 | 免安装使用；解压到非系统盘或任意可写目录直接运行 |
| release 单文件便携版 | `release\朝夕工作台-<版本>.exe` | ~170MB | 单文件分发/在线更新替换；解包目录固定为 `%LOCALAPPDATA%\SGMS_RunCache`（移动 EXE 不改变解包位置），该目录被策略拦截时改用安装向导版或绿色免安装便携版 |
| release 本地入口 | `dist\transcript-lens.exe` | ~170MB | 固定路径，供本地启动（与单文件发布包同源） |
| debug | `dist\transcript-lens-debug\` | ~680MB | 自己排查用（带控制台） |

发布包文件名从 `core/version.py` 读取版本号，例如 `朝夕工作台-2.2.0.exe`；绿色便携版压缩包为 `朝夕工作台-<版本>-便携版.zip`，二者均附带同名 `.sha256`。旧版本的发布包、安装向导与绿色便携版压缩包会在重新构建时从 `release\` 清理。
程序窗口、Windows 可执行文件和安装向导使用新版品牌图标。安装向导页顶部显示新版品牌图片，安装后的快捷方式指向安装目录独立的 ICO 文件。覆盖安装会通知 Windows 刷新受影响的文件。
单文件的解包目录由构建参数 `--runtime-tmpdir` 固定为当前用户的 `%LOCALAPPDATA%\SGMS_RunCache`，与单文件 EXE 存放位置无关。正常退出由启动器清理；应用可清理超期且确认进程退出的旧缓存。绿色免安装便携版为 onedir，不解包到临时目录。

> `dist/`、`build/`、`release/`、`*.spec` 都在 `.gitignore` 里。**绝不要 `git add` 它们** ——
> `build_exe.ps1` 最后一步会显式检查这一点。

### Windows 安装向导

先构建并验证 release 产物（安装版目录载荷、绿色便携版与单文件版），再用 [Inno Setup](https://jrsoftware.org/inno-setup/downloads) 打包。

```powershell
.\build_exe.ps1 -Target release
.\build_installer.ps1 -CompilerPath 'C:\Program Files (x86)\Inno Setup 6\ISCC.exe'
```

`-LanguageFile` 可传入 Inno Setup 对应版本的 `ChineseSimplified.isl`，用来生成中文向导。
安装包输出为 `release\朝夕工作台-<版本>-安装向导.exe`。适用于 64 位 Windows 10/11，
以管理员权限安装到 `{autopf}\朝夕工作台`（Program Files），主程序为 onedir 并内嵌 `requireAdministrator` 清单，默认管理员启动（双击触发 UAC），日常使用请优先选择安装向导版。向导默认安装程序文件，可选建开始菜单快捷方式；安装会登记到 Windows 应用列表，便于卸载和版本检测。
默认安装完成后，从安装目录启动 `transcript-lens.exe` 或运行 `unins000.exe` 卸载。
安装或运行遇到错误时，请右键点击对应的 EXE，选择「以管理员身份运行」。
卸载器只移除安装的程序文件和快捷方式，成绩库仍使用 `%LOCALAPPDATA%\SGMS`。

安装向导启动时会检测本机已有的同 AppId 安装：按 `HKCU64 → HKCU32 → HKLM64 → HKLM32`（32 位系统 `HKCU → HKLM`）顺序在同一注册表根与视图内原子读取 `DisplayVersion`、`InstallLocation`、`UninstallString` 等字段（禁止跨根混读），无记录时仅在默认安装目录同时存在主程序、`unins000.exe` 与 `unins000.dat` 才回退判定。
检测到同版或旧版本时，欢迎页会显示版本，并询问覆盖安装（推荐）或先卸载旧版本再全新安装。选择先卸载再装时：先核验卸载器路径特征、配套 `.dat`、目录一致性与程序/品牌归属（归属不明或卸载器缺失则禁止自动卸载并提示先手动卸载）；确认后若旧程序仍在运行会提示先正常退出旧程序；卸载返回 `0` 后会轮询核验旧安装记录、原卸载器与主程序均已彻底清理（防 Inno Setup 二阶段删卸载器竞争），并检查 `PendingFileRenameOperations` 确认目标路径无待重启删除残留。卸载或清理校验未通过会中止安装，不会继续覆盖旧版本。
检测到本机已安装更高版本时，交互模式会明确警示「旧版本程序可能无法打开已由新版迁移的本地成绩库」并需二次确认后方可继续；静默模式（`/SILENT` / `/VERYSILENT`）检测到降级则默认中止退出（返回非零退出码），禁止静默覆盖降级。上述过程均不改动 `%LOCALAPPDATA%\SGMS` 中的登录与成绩数据。

安装向导用于首次安装、覆盖升级，或先卸载旧版本后重新安装；单文件版不写安装记录，向导无法发现另行保存的单文件副本，升级时请直接替换同名 EXE。在线更新清单中的 `app` 仍指向可直接启动的单文件 EXE 或它的分片。安装版目录（onedir，主程序内嵌 requireAdministrator 清单）不会被应用内更新用 asInvoker 单文件便携包原地替换：检测到 `_internal` 目录或 `unins000.exe`/`unins000.dat` 时，更新界面与启动交接都会拒绝替换，并提示下载运行新版安装向导完成升级。绿色免安装便携版同样是 onedir（程序目录含 `_internal`），也会命中这条保护并显示安装向导提示；它不执行应用内单文件替换，升级请按上文「日常使用与分发策略（方案 1A）」手动下载并核对新版 `朝夕工作台-<版本>-便携版.zip` 后退出旧进程、解压替换。
更新清单应在相应程序附件可下载且校验值确认后修改。

#### 2.0.2（2026-12-02）本地同版重打包交付核对记录

- 构建基线：源码提交 `f3d7f06`（构建与验收日期 `2026-12-02`，版本号维持 `2.0.2`，未改动 `update/manifest.json`，在线更新清单仍指向 2026-11-30 已发布构建）。
- `dist/transcript-lens.exe` 与 `release/朝夕工作台-2.0.2.exe`：`168,450,711` 字节，SHA-256 = `8ca3f09c4f658123cd61f7e3dae029212005c99eeed90c58c00abc887f4a6dd2`。
- `release/朝夕工作台-2.0.2-安装向导.exe`：`169,296,299` 字节，SHA-256 = `1c9ce98f19f4a752e93c06106872f0da0045a71b3fd223c89b76a0def120f2de`。
- 2026-12-01 旧本地构建校验值（单文件 `5158603d0a06438f7979213a8568db694ab61be8c94c9445aa2589ce325276a2` / `168,445,835` 字节；安装向导 `afc7c5ff330da63d6fd09c2a18b58b2d1ef141bf142da371fd0e51f3c9104496` / `169,287,852` 字节）已被本次重打包取代并作废，交付前请以同名 `.sha256` 文件核验一致。

#### v2.1.0 待发布产物核对

v2.1.0 待发布构建基于提交 `aa01be9`。 `dist/transcript-lens.exe` 与分发用单文件 EXE 逐字节一致，三个产物各自的 `.sha256` 均与实算值吻合。

| 产物 | 字节数 | SHA-256 |
| --- | ---: | --- |
| `朝夕工作台-2.1.0.exe` | 168,612,344 | `eaa3ba39ca976f17418bf25351281ff5a6d881a1c41dffed40f72b07cc76a870` |
| `朝夕工作台-2.1.0-安装向导.exe` | 169,457,707 | `10f898d810db804ad66accbca12fa1aba99f6183b26578971902d7cf70b3284d` |

冻结单文件 EXE 的 `--selfcheck` 和 `--bootcheck` 均退出 0。按 #66 验收结论，Windows 150% DPI 真机常规与最大化像素抽检通过，侧栏无 emoji。

安装矩阵（#65）按方案 A 验收。用例 1–4 的干净安装、2.0.2 → 2.1.0 静默升级、同版本覆盖和静默降级拦截均通过实机验证。用例 11 采用默认路径安装后的 `--selfcheck`、`--bootcheck` 实机双通过及用例 02 的独立卸载清理日志收口。自定义路径安装及最终卸载未实跑。其余 6 项交互路径通过 Inno Setup 脚本静态等效验收。

实机取证记录的基线为 `6a4e7db`，候选包的构建基线为 `aa01be9`。两个提交的安装器配置和打包脚本一致。取证记录中已装主程序的 SHA-256 与 `dist/` 本地入口和 `release/` 分发单文件一致。

校验值已预填到 `update/manifest.json` 的 `_candidate`。公开附件上传后，使用实际下载直链核对字节数与 SHA-256，再更新在线更新所用的顶层字段。

#### v2.2.0 待发布产物核对

v2.2.0 待发布构建基于 `master` 提交 `294a32e`（已合入 v2.1.0 发布提交 `98d51b6` 与 `feat/v2.2.0`）。 `dist/transcript-lens.exe` 与分发用单文件 EXE 逐字节一致，各产物 `.sha256` 均与实算值吻合。

| 产物 | 字节数 | SHA-256 |
| --- | ---: | --- |
| `朝夕工作台-2.2.0.exe` | 168,799,506 | `921f574ae500c784d63b8fa9d5205af872b3074054eabf9100e09d3842dd149c` |
| `朝夕工作台-2.2.0-安装向导.exe` | 169,644,043 | `787d57792cdbeda217b3c5dc15d1b8c9b142e3292e5446ef3c7bab412d010ecf` |

冻结单文件 EXE 的 `--selfcheck`（`RESULT: ALL OK`）与 `--bootcheck`（`BOOTCHECK: ALL OK`）均退出 0，打包脚本 DLL 一致性校验通过，构建后无残留 `transcript-lens*` 进程。本轮未重新实跑安装矩阵与 Windows 150% DPI 真机像素验收，相关结论沿用 v2.1.0 记录。校验值已预填到 `update/manifest.json` 的 `_candidate`；公开附件上传后，使用实际下载直链核对字节数与 SHA-256，再更新在线更新所用的顶层字段。

#### 从无法自动更新的旧版过渡

1. 关闭旧版，包括卡在 100% 的下载窗口。取得包含更新修复的安装向导或单文件 EXE。
2. 用安装向导覆盖时，选择原程序所在目录。使用单文件时，将旧 EXE 另存作备份，再把新 EXE 放到旧程序位置并沿用原文件名。
3. 打开新版。若提示迁移，先确认备份，再用原账号登录并查看成长档案。

安装和覆盖操作针对程序目录。登录和成绩数据仍通过原 Windows 用户的 `%LOCALAPPDATA%\SGMS` 读取。
已安装同版本号的用户也可通过以上步骤换用修复后重新打包的程序。

### 第 4 步：打 tag + 建 Release

```powershell
git add -A
git commit -m "feat(v1.9): ..."
git tag v1.9
git push origin master
git push origin v1.9
```

然后**去 Gitee 网页上创建发行版**：

```
仓库 → 发行版 → 新建发行版
  标签版本：v1.9          ← 必须能解析出版本号
  发行版标题：v1.9
  发行版介绍：（见第 6 步）
```

> ⚠️⚠️ **打了 tag 不等于建了 Release。**
> 实测（2026-09-27）：仓库里没有任何发行版时，
> `/repos/.../releases/latest` 返回 **404**，`/releases` 返回 **`[]`**。
> 程序这时会说"仓库里还没有发布任何发行版" —— 那是**实话**，
> 但辅导员什么也更新不了。

### 第 5 步：上传文件到网盘

把 `release\朝夕工作台-<版本>.exe` 传到网盘（任选：蓝奏云 / 阿里云盘 / 奶牛快传 /
对象存储 / 自己的服务器），**拿到直链**。

| 要求 | 为什么 |
|---|---|
| **直链**，不是"需要点进去的分享页" | 程序要能直接 GET 到字节 |
| 不需要登录 / 提取码 | 同上 |
| 支持 `Range` 请求（断点续传） | 不支持也能下，只是中断后要重头来 |
| 单文件，别打包成 zip / 分卷 | 程序下载的是 exe 本身 |
| 大文件优先选**能长期有效**的 | 描述里的链接是给未来所有用户用的 |

AI 模型（`.gguf`）同样处理，**但可以单独放**（体积大、可选）。

### 第 6 步：在发行版描述里写上下载信息

**这一步决定「自动更新」能不能用。** 描述正文要按下面的格式写
（程序用 `core/updater.parse_release_body` 解析）：

````markdown
## v1.9 更新内容

- 修了什么什么
- 加了什么什么

### 下载

主程序
https://your-netdisk.example.com/transcript-lens-v1.9.exe
sha256: 3f2a1bcd...(64 位十六进制)
大小: 230MB

AI模型-1.5B
https://your-netdisk.example.com/qwen2.5-1.5b-instruct.gguf
sha256: aaaaaaaa...(64 位)
size: 1.2 GB

AI模型-3B
https://your-netdisk.example.com/qwen2.5-3b-instruct.gguf
````

**解析规则**（都实测过）：

| 你写的 | 程序认成 |
|---|---|
| `主程序` / `## 主程序` / `**主程序**` / `- 主程序` | 主程序那一节 |
| `AI模型-1.5B` / `AI 模型 - 3B` / `AI模型：Qwen` | 某个 AI 模块，名字就是 `1.5B` / `3B` / `Qwen` |
| `主程序: https://...` 写在同一行 | 也认 |
| 标题下面第一行是 URL | 就是那一节的链接 |
| `sha256: <64位>` / `SHA256 = <64位>` / 单独一行 64 位哈希 | 校验和 |
| `大小: 230MB` / `size: 1.2 GB` | 显示用的体积 |
| 整段是一段 JSON `{"main": "...", "ai_models": {...}}` | 也认 |

**不写 sha256 会怎样？** 不校验，照样能下（程序会跳过校验）。
**强烈建议写** —— 它是"下回来的文件确实是你要发的那个"的唯一证据。

**一个链接都不写会怎样？** 程序会退回老行为：弹一句
"这个发行版没有提供程序直链，需要到页面上手动下载"，然后打开浏览器。
不会报错，但自动更新那一步用不起来了。

---

## 二·五、分片发布（v1.8.1 起）

上面第二、五、六步是**网盘直链**那条老路线。v1.8.1 起主程序改走
**Gitee 发行版附件**，于是多了一种做法：**切片**。

**为什么切**：Gitee 社区版**单个附件上限 100MB**（GVP 200MB、单仓库附件总量 1G），
而 onefile exe 是 **240MB 量级** —— 整包传不上去。
发行版页面上自动生成的 `<标签>.zip` / `<标签>.tar.gz` 是**源码包**，不是 exe 附件。

**程序怎么拼**（`core.updater.download_parts()`，清单里写 `app.parts`）：

```
逐片下载 → 每片核自己的 sha256 → 按清单顺序拼接 → 核整体 sha256 与体积
        → 全程只写 <目标>.part，成功才 os.replace（失败/取消绝不动已有 exe）
```

清单里 `app.size` / `app.sha256` 指**整个 exe**，每一片有自己的 `url` / `size` / `sha256`；
`app.url` 在分片模式下**留空**。

★ **第一次升级必须手动拿包。** 老客户端（v1.8）**不认 `app.parts`**，
读到清单会判「缺 `app.url`」→ **安全退回**老的"发行版正文"路线（不会下错东西，
但分片下不了）。所以第一次装到分片版本，要把三片下下来按顺序拼：

```bat
copy /b part1+part2+part3 transcript-lens.exe
```

★ Gitee 附件直链**不认 `Range`**（带 `Range: bytes=0-0` 仍回 200 + 完整一片），
所以**片内**断点续传在这种托管上不生效，**整片级**续传仍然有效
（已校验过的片不发请求）。

> 📖 **完整操作步骤（改版本号 → 打包 → 切片 → 上传 → 填清单 → 挪标签 →
> 端到端验收 → 回滚方案 → 故障对照表）见 [`docs/RELEASE_SOP.md`](RELEASE_SOP.md)。**
> 本节只说"为什么切片、程序怎么拼"，操作细节一律不在这里重复。

---

## 三、AI 模型的分发策略

模型文件（GGUF）和主程序是**两条独立的线**，理由：

| | 主程序 | AI 模型 |
|---|---|---|
| 大小 | ~230MB | 1.2GB ~ 2.8GB |
| 必需性 | **必需** | **可选**（不下也能用全部功能） |
| 更新频率 | 每次发版 | 几乎不变（模型本身很稳定） |
| 放哪 | 网盘直链 | 网盘直链（可以不同网盘） |
| 程序里的位置 | 替换 exe | `%LOCALAPPDATA%\SGMS\models\<名字>\` |

**为什么模型不放程序目录**：

1. 1~3GB 进仓库不现实；
2. 打包成 exe 后程序目录常常不可写（`C:\Program Files\`）；
3. 数据目录本来就是"这台机器上属于本程序的东西"的家，模型和它同级最好解释。

**分发建议**：

* 在发行版描述里**列全**所有可用模型（名字 + 体积），
  程序会把它们显示成勾选框；
* 模型没更新时**不必**在新发行版里重复贴链接 ——
  但注意：程序只读**最新那个发行版**的描述，
  所以**要一直贴着**，否则老版本发行版里的模型链接会"消失"；
* 模型文件名请用 `.gguf` 结尾（程序靠扩展名认出"这是个模型"）；
* 给模型也写 `sha256` —— 大文件传坏的几率比小文件高得多。

**模型下载的安全机制**（和主程序同一套）：

```
下载 → models\temp\<名字>__<文件名>       （全程写 .part，中断可续传）
     → 校验 sha256（如果描述里给了）
     → 校验体积 >= 1MB（防网盘错误页）
     → 搬到 models\<名字>\<文件名>        （原子改名）
```

`installed_models()` 的判据是"目录里有一个**非空**的 `.gguf`" ——
所以下载中途断电不会让设置页显示一个装好的假模型。

---

## 四、发版检查清单

发之前逐条对一遍：

- [ ] `core/version.py` 的 `CURRENT_VERSION` 改成新版本了
- [ ] `core/migrator.py` 的 `_STEPS` 补了一跳（哪怕是空函数）
- [ ] `main.py --selfcheck` 全绿（**尤其那 12 组策略闸门**）
- [ ] `git status` 干净，`dist/` `build/` 没被 `git add`
- [ ] `Get-Process -Name 'transcript-lens*' | Stop-Process -Force` 之后再打包
- [ ] `build_exe.ps1 -Both` 两个目标都通过 selfcheck + bootcheck
- [ ] **Gitee 上建了发行版**（不是只打 tag）
- [ ] 发行版**描述里有 `主程序` + 直链**
- [ ] 描述里的 `sha256` 和实际文件对得上（`certutil -hashfile 文件 SHA256`）
- [ ] 下载链接**匿名可访问**（开个无痕窗口试一下）
- [ ] AI 模型的链接（如果有）也贴上了
- [ ] 拿一台**干净机器**（或新建 Windows 用户）跑一遍：
      能启动、能检查更新、能下载、能替换

### 验证替换真的成功了

在一台测试机上：

```powershell
# 1. 记下当前版本
.\transcript-lens.exe --selfcheck   # 看报告里的 CURRENT_VERSION

# 2. 走一遍「检查更新 → 开始下载 → 立即重启」

# 3. 确认新版本起来了
.\transcript-lens.exe --selfcheck

# 4. 确认备份存在
dir "$env:LOCALAPPDATA\SGMS\backup_exe"

# 5. 确认临时文件清干净了
dir "$env:TEMP\SGMS_Update"
```

第 5 步里**只应该剩 `apply_update.log`** ——
`update.json`、`apply_update.bat`、下载下来的 exe 都该被脚本删掉了。

---

## 五、出问题时的排查顺序

| 现象 | 先看哪 |
|---|---|
| 点检查更新报"检查失败" | 换台机器/手机热点试同一个链接；Gitee 接口可能限流 |
| 说"还没有发布任何发行版" | 仓库 → 发行版，确认**建的是发行版不是 tag** |
| 点开始下载没反应 | 描述里的直链是不是**分享页**而不是直链 |
| 下载总是失败 | 链接是不是需要登录 / 提取码；是不是跳转到了 HTML 页面 |
| 提示"文件太小，不是程序本体" | 直链返回的是网盘错误页 —— 链接过期了 |
| 提示"sha256 校验不一致" | 描述里的哈希贴错了，或者文件传坏了 |
| 点了立即重启但版本没变 | `%TEMP%\SGMS_Update\apply_update.log` |
| 重启后程序没自动打开 | 同上；替换是成功的，只是 `start` 那一步失败了，手动打开即可 |
| 备份失败、拒绝替换 | `%LOCALAPPDATA%\SGMS\` 所在磁盘满了 / 没写权限 |

---

## 六、相关代码与测试

| 环节 | 代码 |
|---|---|
| 版本号真源 | `core/version.py` |
| 检查更新 | `core/updater.check_for_update()` / `latest_release()` |
| 解析发行版描述 | `core/updater.parse_release_body()` |
| 流式下载（续传/取消/校验） | `core/updater.download_exe()` |
| 校验和 | `core/updater.verify_checksum()` |
| 备份 / 交接 / 替换脚本 | `core/update_apply.py` |
| 启动时应用待更新 | `main.run_pending_update()` |
| 更新向导界面 | `ui/update_dialog.py` |
| 设置页入口 | `ui/pages/settings_page.py` |
| 模型下载 | `core/ai/model_downloader.py` |

| 测试 | 覆盖 |
|---|---|
| `%TEMP%\tl_v18_test.py`（96 项） | 版本号 / Excel / 解析 / 校验 / 交接 / 模型 |
| `%TEMP%\tl_apply_probe.py`（17 项） | **真的把生成的 bat 跑一遍**，验证替换成功 |
| `%TEMP%\tl_download_probe.py`（24 项） | 本地 HTTP 服务器验证续传 / 忽略 Range / 取消 / 校验 |
| `%TEMP%\tl_v18_gate_test.py`（17 项） | **往真文件里注入违规**，验证闸门真的会 FAIL |
