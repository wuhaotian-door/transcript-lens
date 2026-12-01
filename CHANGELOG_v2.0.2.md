# v2.0.2 变更日志

本版本在 2.0.1 全部稳定性与业务功能基础上，对全工作台页面进行「晨雾高级材质 + 呼吸动效 + 精致排版」视觉重构，全面升级各 AI 界面的流式「从模糊到清晰」渐显聚焦体验与结合规章的自然作答方式，并补齐 `2.0.1 → 2.0.2` 版本迁移链路。

---

## 主要变更

- **晨雾高级材质与低频呼吸动效引擎（`ui/materials.py`）**：
  - 新增 `BreathingClock` 全局共享低频时钟（约 20fps、6.4 秒平滑呼吸周期），按需懒创建；窗口失焦、最小化、页面隐藏、关闭开关或离屏测试环境下自动停转，几乎零后台资源消耗。
  - 新增 `AmbientSurfaceFrame` 全套深浅双态材质容器：涵盖深色晨雾（`sidebar` / `masthead` / `login_brand` / `welcome` / `ai_banner`）与浅色晨雾页头、晨雾琉璃卡片（`page_hero` / `glass_card`），并提供 `make_page_hero()` / `make_glass_card()` 快捷构造，纯 `QPainter` 自绘柔和双核光斑、顶部晨曦亮线与 1px 琉璃描边；不占 `graphicsEffect` 槽位，贴边容器自动同步 `tlMaximized="true"` 取消最大化圆角。
  - 新增 `RevealHighlightFilter` 卡片鼠标微光跟随（透明无交互覆盖层绘制柔和径向光晕与边框流光）与 `BreathingIndicator` 轻呼吸状态光点。
  - 新增 `StreamingClarityController` 与 `attach_streaming_clarity()`（零 `QGraphicsOpacityEffect` 占用）：通过 `ExtraSelection` 字符聚焦显影与视口零交互柔白晨雾层，使 AI 流式生成的文字自然呈现「从模糊到清晰」的聚焦落笔效果，不修改纯文本内容、不影响选中与复制，所有片段聚焦完成后自动停转定时器，关闭呼吸动效后即刻静默。
  - 严格遵守 PySide6 渲染铁律：全程零 `QGraphicsOpacityEffect` 挂页/挂卡片，切页沿用 `_PageCover` 纯色幕布无抖动方案。
- **全工作台页面高级材质重构与呼吸动效排版**：
  - 精修 `ui/tokens.py` 与 `ui/styles.qss`（琉璃玻璃卡、浅色晨雾页头、深海晨曦 AI 抬头、选中态透光蓝条与微标层级）。
  - 主窗侧栏/顶栏与成绩透析合并页头（`ui/main_window.py`）、登录窗品牌区（`ui/login_window.py`）、欢迎页卡片（`ui/welcome.py`）、开屏画面（`ui/splash.py`）以及全部工作台页面——**工作台**（`workbench_page.py` + `workbench_ring.py`）、**成绩透析**（`analysis_page.py`）、**奖学金测算**（`scholarship_page.py`）、**成长档案**（`archive_page.py`）、**跨学期个人专属侧写**（`student_overview.py`）、**单学期侧写**（`semester_side_profile.py`）、**学生资料与谈话时间线**（`student_details.py`）、**导师自核**（`mentor_page.py`）、**模型中心**（`model_center_page.py`）、**设置**（`settings_page.py`）、**个人中心**（`account_page.py`）与**侧写档案组件**（`profile_page.py`）——全部重构为高级材质页头与琉璃卡片排版，并在状态、解锁、模型与 AI 入口等适当位置配置低频呼吸光点。
- **全 AI 使用界面升级（流式模糊到清晰 + 结合规章自然作答）**：
  - `ui/widgets/profile_reading.py` 的 `ProfileDocument` 统一挂载 `StreamingClarityController`，提供 `stream_chunk()` / `finish_stream()` / `reset_stream_clarity()` 接口。
  - `ui/grounded_chat_dialog.py`（AI 学业辅导）、`ui/chat_dialog.py`（本地 AI 谈话助手）、`ui/pages/semester_side_profile.py`（单学期 AI 侧写）及 `ui/pages/profile_page.py`（AI 侧写与 AI 辅导）全部接入深海晨曦材质或玻璃卡片、实时呼吸生成指示灯与流式「从模糊到清晰」输出。
  - 删除所有 AI 使用界面的「查看制度」/「查看依据」按钮与直接罗列制度原文的展示逻辑；`GroundedChatDialog` 改为在后台静默检索学校规章并在提示词中明确要求将学校制度要求自然融入分析与辅导建议中，而非直接摘抄或罗列条文。
- **设置页「外观与动效」开关（`ui/pages/settings_page.py`）**：
  - 提供独立开关「启用晨雾材质与微光高光」与「启用轻呼吸动效」，即时生效并持久化至本地 `ui_state.ini`（显式 `IniFormat`，不写注册表）。
- **版本号与迁移链**：
  - 维持 `core/version.py` 为 `2.0.2`，`core/migrator.py` 补齐 `2.0.1 → 2.0.2` 迁移跳，确保 1.0 至 2.0.1 全部旧数据自动备份并平滑升级；`main.py` 的 `CHECK_MODULES` 注册 `ui.materials`。
- **专项回归测试**：
  - 扩展 `tests/test_v202_materials.py` 与 `tests/test_inference.py`，全面覆盖 7 种材质变体离屏渲染、`StreamingClarityController` 模糊到清晰完整状态机、全工作台页面材质与呼吸动效覆盖、AI 界面零「查看制度」按钮与结合规章自然作答提示词、以及零 `QGraphicsOpacityEffect` / 零版本号字面量 / 零 Markdown 文案红线。

## 验收期修复

- **成绩透析**：修复窗口最大化后表格「侧写」按钮出现两列的问题。重新填表前会先移除并销毁上一轮的操作列控件。
- **设置**：修复复选框选中后只显示色块、没有对勾的问题。现在选中态显示品牌蓝圆角框和白色对勾。
- **成长档案**：「快捷班级」下拉箭头改为垂直居中，不再贴在右下角。
- **AI 流式输出**：聚焦显影区间按 Qt 的 UTF-16 位置计算。回答里出现 emoji 等特殊字符时，后面的高亮不会再错位。
- **AI 流式输出安全**：
  - 跨片段脱敏：新增 `_StreamingRedactor` 尾部缓冲。邮箱、手机号等被模型拆到相邻两段时，也会在显示前隐去；任意切分方式下，拼接结果与整段脱敏完全相同。
  - 锁库后清屏：对话里用过敏感资料后，只要敏感资料库锁定，就立刻停止生成，清空回答区和输入框。后面再问不含敏感资料的问题，这条保护也不会失效。
  - 重显清晰化：AI 回答区被隐藏后再显示时，已经到达的文字直接显示为清晰，不会停在半模糊状态或留下模糊残影。
- **切页性能**：接入晨雾材质后切页变慢（150% DPI 下中位约 227 ms），现已回落到约 146–154 ms。切页期间暂停共享呼吸时钟，落位后自动恢复；隐藏页、滚出视口和最小化窗口里的控件不再跟着时钟重绘。切页幕布改为 `QPainter` 绘制，转场从切页开始计时，130 ms 动画时长和 1500 ms 看门狗保持不变。
- **回归**：新增 `tests/test_v202_page_polish.py`。150% DPI 下实拍复核了成长档案、个人总览、学期侧写的常规和最大化窗口，都能正常显示学生数据。

## 验收期迭代（同版本重新打包）

本轮不升版本，也不加迁移跳。旧数据缺少新字段时按默认值读取。2.0.2 首版本地包作废，回归通过后以同一版本号重新打包。

- **AI 对话回车**：修复在 AI 对话框输入问题后按回车，没有发送反而跳到模型中心的问题。对话相关按钮都不再响应回车默认触发；回车只发送，Shift+Enter 换行，生成中按回车只在状态行提示。覆盖 AI 谈话助手、AI 学业辅导和侧写页内谈话区。
- **悬停不再抖动**：鼠标在窗口内移动时，卡片、按钮和看板不再跟着抖动。微光遮罩只在尺寸变化或显示时同步位置，重绘只刷新光斑经过的区域并限制在约 60fps；嵌套卡片不再叠加多层遮罩；按钮悬停、按下时边框和内边距保持不变。鼠标跟随微光保留。
- **双边气泡对话**：AI 对话改为左右两侧气泡。辅导员提问在右侧，带主色调磨砂玻璃底；AI 回答在左侧，中性色底。气泡外侧显示圆形头像，辅导员头像取账号名首字。流式输出时 AI 气泡逐字增长并自动滚到底部。跨片段脱敏、锁库后清屏、按天分组历史和右键导出谈话文本都保留。
- **工作台看板**：重新排为三段：顶部问候与今日概况，中部关键指标卡片和进度环，下部待办与快捷入口；最大化时自动适配。配色统一取自界面令牌。进入页面时数字递增、进度环扫描，切走后动画停止。
- **党员发展**：侧栏在「成长档案」之后新增「党员发展」，先提供占位页，展示入党申请人、入党积极分子、发展对象、预备党员、正式党员五个阶段（学生名单已在第三批接入，见下文）。
- **心理辅导**：
  - 学生资料页新增「心理辅导」按钮和心理状态标记（未标记、状态良好、需关注、重点关注、危机干预）。成长档案学生名单每行显示状态色点和文字，悬停可看备注和更新时间；未标记的学生不显示色点。
  - 「心理辅导」打开可编辑的「心理辅导信息登记、回访表」，自动填入姓名、性别、班级、联系电话、紧急联系人电话、辅导老师和当天日期，所有格子都能修改。年龄只在学生资料里有有效的出生日期或身份证号时自动计算，否则留空由老师手填。紧急联系人电话先取父亲电话，没有再取母亲电话。可保存多份记录、续写草稿，也可导出 Word，默认文件名为「心理辅导记录-姓名-日期.docx」。
  - 心理状态和辅导记录在应用内只存在加密的敏感资料库里，资料库锁定时电话不自动填入，并提示先解锁。选择导出位置期间如果资料库被锁定，本次导出自动取消、不生成文件。锁定状态下手工填写的内容在解锁后保留，只补齐空缺的电话。
  - 主动导出的 Word 文档是普通未加密文件，不受应用内加密保护，需由使用者自行妥善保管。
  - 这些内容不会进入任何 AI 提示词或云端请求。
- **回归**：新增 `tests/test_chat_return_key.py`、`tests/test_chat_bubbles.py`、`tests/test_workbench_dashboard.py`、`tests/test_party_page.py`、`tests/test_psych_counseling.py`、`tests/test_psych_counseling_ui.py`；`tests/test_v202_materials.py` 增加悬停零位移扫描等 4 项。

## 验收期第二批（同版本重新打包）

本轮同样不升版本、不加迁移跳，版本号仍为 `2.0.2`。旧库缺少新字段时按空值或「未标记」读取，不写回默认值。这一批只修使用者实际遇到的六类问题。

### 修复

- **AI 不再用第二人称转述身份**：问「你是谁」时，回答改为第一人称「我是朝夕助手，是高校辅导员助理」，不再出现「你是辅导员助理」这类转述。身份与边界统一写在新文件 `core/ai/identity.py`，默认角色提示词、谈话模板与本地谈话助手共用同一份文本，不在各处重复定义。
- **AI 不再复述问题、不再递归续写**：提示词明确「只回答最后一条辅导员消息，禁止复述对话记录或用户问题」；生成停止词从只有全角「辅导员：」扩展到 `辅导员`、`用户`、`助手`、`Human`、`User`、`Assistant` 的全角、半角与换行写法共 15 条；输出侧新增 `sanitize_reply()`，同一句用户问题连续出现两次以上时只保留第一次并截断后续，同时去掉 Markdown 记号。
- **悬停抖动根治（本轮找到真源头）**：上一轮只处理了微光覆盖层的几何同步，本轮确认真正的源头是主窗整窗挂了 `QGraphicsDropShadowEffect`——离屏阴影让窗口内容全程离屏重光栅化，鼠标一动就整窗重绘，文字在 ClearType 与灰阶抗锯齿之间来回切换，表现就是「抖」和「字发虚」。现在阴影改为 `ui/frameless.py::WindowShadowHost` 用 `QPainter` 自绘的多层缓存阴影，根容器不再挂任何 `graphicsEffect`；最大化收起阴影边距、还原时重绘。切页幕布同样改自绘，并惰性暂停/恢复共享呼吸时钟。鼠标跟随微光保留。

### 新增

- **学生主档可保存出生日期、身份证号与手填年龄**：`add()` / `update()` 以字段白名单方式扩展 `birth_date`（`YYYY-MM-DD`）、`id_number`、`age`（0–150 整数）。写入前校验，出错给中文提示。旧库缺这些字段时只在读取副本补空串，不会把默认值写回盘。
- **心理辅导自动填表的年龄来源固定三段**：先取有效的出生日期算周岁，没有就用身份证第 7–14 位算，再没有才用手填年龄，三者都不成立才留空。姓名、性别改为从学生主档回填。
- **党员发展数据层（`core/party.py`）**：五阶段固定为「团员 → 入党积极分子 → 发展对象 → 预备党员 → 中共党员」，`未标记` 为独立状态、不进名单。名单与计数只读学生主档的 `party_stage` / `party_note`（应用级加密，唯一真源，不另立名单）；旧库缺字段读取为未标记、不写回；非法阶段在加锁前抛中文错误、零写入；归档学生不计入；排序为「阶段 → 班级 → 学号」；变更写审计但不写分数。`main.py` 已注册该模块。

### 验证记录

| 范围 | 命令 / 方式 | 结果 |
| --- | --- | --- |
| A/C 关联回归 | `pytest tests/test_database.py tests/test_psych_counseling.py tests/test_student_crud.py tests/test_profile_navigation.py` | 111 passed |
| E 党员数据层 | `pytest tests/test_party.py` | 7 passed |
| E 六文件联跑 | `pytest tests/test_party.py tests/test_database.py tests/test_student_crud.py tests/test_psych_counseling.py tests/test_profile_navigation.py tests/test_student_notes.py` | 122 passed / 48.65s |
| G 悬停抖动 | `pytest -q tests/test_v202_materials.py`（含真实 `QTest.mouseMove` 扫描） | 25 passed；交叉审查另跑 106 项离屏 + 3 项 Windows 原生专项全通过 |
| G 真机判定 | 150% DPI，普通与最大化各真实移动鼠标 84 点 | 控件几何与字体属性变更 0；间隔 1 秒静态标题两帧像素一致 |
| 源码自检 | `python main.py --selfcheck` | RESULT: ALL OK（封板四文件 sha256 吻合、凭据反扫 0 命中） |
| 已知环境项 | `--selfcheck` 的「工作台本地组件：No module named 'cv2'」 | 本机解释器未装 `requirements.txt` 的 opencv，与 A–G 无关，由 I 统一处理 |
| 旧库兼容 | `tests/test_database.py`、`tests/test_party.py` 落盘字节对比 | 旧库做无关修改时不写回新字段 |

## 验收期第三批（同版本重新打包）

本轮同样不升版本、不加迁移跳，`core/version.py` 仍为 `2.0.2`，`core/migrator.py` 不加新迁移跳；旧库缺字段按空值或「未标记」读取，不写回默认值。本批补齐 AI 对话思考态与隐私二次脱敏、学生资料编辑入口、党员发展真实名单与学生标识。

### 修复

- **AI 对话立即出现头像与「思考中」**：发送后不再空白等待。assistant 气泡与头像在开始生成前就插入，固定尺寸的「思考中」标签轮换圆点，首块内容到达即切换为流式输出；失败或取消不留占位。回车仍然只发送，Shift+Enter 换行，生成中按回车只在状态行提示。
- **Markdown 清洗后的隐私二次脱敏**：回答先做复述截断与去 Markdown 记号，再对清洗后的文本做一次敏感信息脱敏，最后才显示。手机号、邮箱即使被 `**` 切断或跨分片输出，也不会在气泡、历史记录或导出文本里复拼成完整值。
- **党员页阶段列红底金字（审计缺陷 D1）**：审计发现阶段列渲染成白底浅金字。根因是 `ui/styles.qss` 的 `QTableWidget::item` 规则一旦匹配就由 `QStyleSheetStyle` 接管单元格绘制，`QTableWidgetItem.setBackground()` 的背景刷子被吞掉——只断言 `item.background()` 的回归会假绿。改为 `QStyledItemDelegate` 自绘深红底与浅金字，`QSS` 未改动，颜色取自界面令牌；像素回归带对照组：卸掉 delegate 时红底归零，证明用例能真失败。

### 新增

- **学生资料可编辑**：学生资料页新增姓名、性别、出生日期、年龄与备注编辑。姓名必填、性别选填；旧档性别为空时允许只改姓名保存，已有非空性别不会被静默清空；年龄 `0` 是合法值，与「未填」严格区分。保存后成长档案、工作台、导师页与心理辅导表立即使用新资料；身份仍以学号为主键，改名不会串号。
- **党员发展真实名单**：党员发展页改为五个阶段统计卡 + 真实学生名单，可点击切换名单、为选中学生设置阶段。档案页与学生总览中，名单内学生显示红底金字徽章与低频金色呼吸光；未标记学生不显示标识。呼吸动画在页面隐藏时停止。

### 验证记录

| 范围 | 命令 / 方式 | 结果 |
| --- | --- | --- |
| 全量回归 | `pytest` 分 8 批串行（清 `PYTHONHOME`、`PYTHONPATH=.deps\v200`、offscreen） | **1174 passed / 0 failed**。注：整包一次跑会在执行通道的 60 秒上限处超时（超时前 35% 仍全绿），**这是工具上限不是测试失败**，故改为分批判跑 |
| 源码自检 | `python main.py --selfcheck` | **RESULT: ALL OK**（封板四文件 sha256 吻合、凭据反扫 0 命中） |
| B 思考态 + 隐私二次脱敏 | `tests/test_privacy_redaction.py`、`test_grounded_stream_windows.py`、`test_chat_bubbles.py`、`test_chat_return_key.py`、`test_inference.py`、`test_profile_ai.py` 联跑 | **114 passed / 0 failed** |
| D 资料编辑 UI | `tests/test_student_profile_fields.py`、`test_psych_counseling.py`、`test_psych_counseling_ui.py` 联跑 | **36 passed** |
| F 党员页与标识 | `tests/test_party_page.py`、`test_party.py`、`test_archive_navigation.py` 联跑 | **89 passed**（含真实鼠标四边扫描、红底徽章像素断言） |
| D1 阶段列像素 | 150% DPI 真窗口，带对照组 | 卸掉 delegate：红=0、白≈6444；恢复后：红≈6039（87.4%）、金≈269、白=0；悬停 geometry 变化 0；相关 pytest **42 passed** |
| G 截图审计 | 150% DPI 普通与最大化各真实移动鼠标 84 点 | 控件几何与字体属性变更 0；间隔 1 秒两帧像素一致；截图 `%TEMP%/tl-codex-shadow-review-mnr1ry71/` |

复跑方式：在命令行会话里先**清空 `PYTHONHOME`**（本机全局值指向 Python 3.8，会污染其它解释器），把项目根目录下的 `.deps\v200` 加入 `PYTHONPATH`，再用 Anaconda 的解释器运行 pytest；离屏跑时设 `QT_QPA_PLATFORM=offscreen`。

`--bootcheck`、登录页与主窗真机截图审计、重新打包与 SHA-256 回填归任务 I（#29）执行。

### 最终产物与哈希（#29 定稿）

上表的 1174 是验收期第三批当时的回归口径；#29 在**包含 D1 阶段列修复的最终快照**上重跑了一次全量回归，结果为 **1220 passed / 0 failed**，两个数字各有口径，均保留。

| 产物 | SHA-256 |
| --- | --- |
| `dist/transcript-lens.exe` | `0c54b67a0562170af4d2d3cd17b6f70adbe8f2c2fcc699f76c07a7a62be90b95` |
| `release/朝夕工作台-2.0.2.exe` | `0c54b67a0562170af4d2d3cd17b6f70adbe8f2c2fcc699f76c07a7a62be90b95` |
| `release/朝夕工作台-2.0.2-安装向导.exe` | `c7b97ff8d8fc608ae44d3c9f56a8be2f0448d2a46bfaa3752e346b6bf3b6f730` |

> **时效说明**：本表是 11-30 的 #29 验收包，`0c54b67a…` 与 `c7b97ff8…` 已被后续重打包取代并**作废**；2026-12-01 包亦已作废，最新现行值见文末「2026-12-02 同版本号维护重打包与全场景验收（#54 / #55 / #56）」。引用前先确认是哪一次构建，别把同号不同字节的包混为一谈。

- `dist/transcript-lens.exe` 与 `release/朝夕工作台-2.0.2.exe` 为**同一字节**，上表与两个 `.sha256` 文件及 `release/release_notes_v2.0.2.md` 的校验表三方一致。
- 版本仍为 `2.0.2`，`core/migrator.py` 未新增迁移跳；封板四文件 sha256 与 `main.FROZEN_FILE_SHA256` 逐字节吻合。
- 冻结 exe 启动日志为 `frozen=True · v2.0.2`，`--selfcheck` 与 `--bootcheck` 均通过。
- D1 阶段列最终像素回归（150% DPI 真窗口，带对照组）：红 2776/3528（78.7%）、金 354、白 2；卸掉 delegate 时红底归零。
- 安装验证：全新安装、同版覆盖均成功；1.9.9 旧档迁移生成 `backup_v1.9.9_20261130_223017`（含 `app.salt` / `session.enc` / `u_*` / `users.json`），迁移后现库 `__vault_version__="2.0.2"`，成绩与档案密文留存。
- **2026-11-30 已发布**：源码与在线清单已推送 GitHub / Gitee；GitHub 发行版 `v2.0.2` 的附件 `zhaoxi-workbench-2.0.2.exe` 与 `zhaoxi-workbench-2.0.2-setup.exe` 已上传，公开直链流式下载核对的字节数与 SHA-256 与上表一致。原「本地验收包、未对外发布」口径到此结束。

### 维护迭代（human #602）

版本仍为 2.0.2，未重新上传发行版。2026-12-01 已按 human #687 重新打包并替换本地 `release/` 产物；GitHub 发行版与在线更新清单仍对应 2026-11-30 已发布构建。

- `core/knowledge.py` 与学生 AI 界面先检索本机有效制度，再组织结论、步骤、沟通话术、材料和风险。找不到直接条款时提示依据不足。
- `ui/grounded_chat_dialog.py` 与 `ui/pages/profile_shared.py` 启用按学号加密留存。重新打开学生资料和成长档案的 AI 界面都可看到该学生的历史。
- `core/party.py`、`core/database.py` 与 `ui/pages/party_page.py` 支持按班级查看、按阶段分页、批量保存及清除。支持学年度和确立日期，圆角红金徽章带呼吸光晕。
- `ui/pages/student_details.py`、`ui/widgets/date_input.py`、`ui/styles.qss` 将生日改为可清空的下拉日历，并为共享日期控件使用品牌色箭头与统一的圆角边框。
- 全量 1251 项分 11 批通过，源码自检与启动检查均通过。150% DPI 核验 8 个导航页、6 个阶段 Tab 和两处 AI 历史入口。294 个鼠标扫描点无几何位移。日期控件修订后 44 项专项通过，源码自检复过。生日和确立日期均未检出深灰系统边框像素，点击箭头可弹出日历。截图和日志见 `%TEMP%/tl_v202_q_task43/`，AI 界面使用合成回复验证。

### 2026-12-01 同版本号维护重打包（human #687）

- **构建**：`build_exe.ps1 -Target release` 源码自检 `RESULT: ALL OK`，打包后 DLL 一致性校验通过；`build_installer.ps1` 用 Inno Setup 编译成功（`Successful compile`）。
- **exe 验证**：新 `dist/transcript-lens.exe` 直接执行 `--selfcheck` 得 `RESULT: ALL OK`（RC=0），`--bootcheck` 得 `BOOTCHECK: ALL OK`（RC=0，主窗 `isVisible`、`opacity=1.000`）。注：计划任务上下文运行单文件 exe 会以 -1 退出且不写报告，用旧发布包做对照组同样复现，属本机单文件解包上下文限制，与本次构建无关；直接执行正常。
- **产物与哈希（2026-12-01 旧包，已被 2026-12-02 重打包取代并作废）**：

| 产物 | 字节数 | SHA-256 |
| --- | --- | --- |
| `dist/transcript-lens.exe` | 168,445,835 | `5158603d0a06438f7979213a8568db694ab61be8c94c9445aa2589ce325276a2` |
| `release/朝夕工作台-2.0.2.exe` | 168,445,835 | `5158603d0a06438f7979213a8568db694ab61be8c94c9445aa2589ce325276a2` |
| `release/朝夕工作台-2.0.2-安装向导.exe` | 169,287,852 | `afc7c5ff330da63d6fd09c2a18b58b2d1ef141bf142da371fd0e51f3c9104496` |

- 以上 2026-12-01 校验值已由 2026-12-02 重打包产物取代，现行值见下文「2026-12-02 同版本号维护重打包与全场景验收（#54 / #55 / #56）」。`update/manifest.json` 未改动，在线更新仍指向 2026-11-30 已发布附件。

### 2026-12-01 党员发展页多选与选中描边（human #753）

- `ui/pages/party_page.py`：名册表新增行首「选择」列，点击即勾选 / 取消，无需 Ctrl；勾选与选择模型双向同步，Ctrl / Shift 连选也会同步打勾；「选择」表头单击可全选本页，再单击清空。
- 选中行由 `_PartyRosterTable.paintEvent` 按共享低频时钟相位绘制蓝色圆角呼吸描边与淡色填充（QPainter，不挂 QGraphicsEffect）；未选中行同位置无蓝色描边。
- 批量栏新增提示「勾选行首方框即可多选，也可按 Ctrl / Shift 点击整行」。
- 回归：`tests/test_party_page.py` 15 passed（新增 1 项，含勾选多选、Ctrl 同步、描边像素、相位差与表头全选）；全量 1253 passed / 0 failed；`main.py --selfcheck` = `RESULT: ALL OK`。
- 版本仍为 2.0.2，未升版、未重新打包、未上传发行版。

### 2026-12-02 安装向导旧版检测、卸载升级与降级防护（human #749 / #50）

- `installer/transcript-lens.iss`：
  - **同源注册表绑定与归属校验**：按 `HKCU64 → HKCU32 → HKLM64 → HKLM32`（32 位系统 `HKCU → HKLM`）顺序在同一注册表根与视图内原子读取旧版记录（`DisplayVersion`、`InstallLocation`、`UninstallString`、`DisplayName`、`Publisher`），禁止跨根混读回退；无注册表记录时仅在默认安装目录同时存在 `transcript-lens.exe`、`unins000.exe` 与 `unins000.dat` 才回退判定。自动卸载前校验 `unins*.exe` 与同名 `.dat`、目录一致性及程序/品牌标识，归属不明时禁止自动卸载并提示手动卸载。
  - **覆盖安装与先卸载再装**：检测到已有同版或旧版时提供「覆盖安装（推荐）」与「先卸载旧版本，再全新安装」；选择先卸载再装时，先检测 `transcript-lens.exe` 运行状态并要求用户正常退出旧程序，卸载返回 `0` 后轮询核验旧注册表项、原卸载器与主程序彻底清理完毕（防 Inno Setup 二阶段自删竞争），并检查 `PendingFileRenameOperations` 确认无目标路径待重启清理残留。两种方式均不改动 `%LOCALAPPDATA%\SGMS` 登录与成绩数据。
  - **降级防护口径**：静默模式（`/SILENT` / `/VERYSILENT`）检测到本机版本高于安装包时默认中止退出（返回非零退出码），禁止静默覆盖降级；交互模式明确警示「旧版本程序可能无法打开已由新版迁移的本地成绩库」，需二次确认后方可继续。
- 文档同步：`README.md`、`README.en.md`、`docs/DISTRIBUTION.md`、`manual/使用说明书.md`、`docs/DEV_SUMMARY.md`、`release/release_notes_v2.0.2.md`（阶段 A 锁定提交 `f3d7f06`，新校验值已于阶段 C 统一回填）。
- 验证：Inno Setup 6.7.4 `ISCC` 隔离编译通过（exit 0）；全量安装包矩阵验收、前端抽检与重打包已于 2026-12-02 完成，版本号维持 `2.0.2`。

### 2026-12-02 同版本号维护重打包与全场景验收（#54 / #55 / #56）

- **构建基线**：源码锁定提交 `f3d7f061f114cbde1e3b65859276d5018112c638`（`f3d7f06`），构建与验收日期 `2026-12-02`。版本号维持 `2.0.2`，`core/migrator.py` 不加迁移跳，封板四文件未动，`update/manifest.json` 未改动（在线更新仍对应 2026-11-30 已发布构建）。
- **现行产物与哈希**（已取代 2026-12-01 旧包 `5158603d…` / `afc7c5ff…`）：

| 产物 | 字节数 | SHA-256 |
| --- | --- | --- |
| `dist/transcript-lens.exe` | 168,450,711 | `8ca3f09c4f658123cd61f7e3dae029212005c99eeed90c58c00abc887f4a6dd2` |
| `release/朝夕工作台-2.0.2.exe` | 168,450,711 | `8ca3f09c4f658123cd61f7e3dae029212005c99eeed90c58c00abc887f4a6dd2` |
| `release/朝夕工作台-2.0.2-安装向导.exe` | 169,296,299 | `1c9ce98f19f4a752e93c06106872f0da0045a71b3fd223c89b76a0def120f2de` |

- **安装矩阵与前端验收**：
  - 阶段 B1（#54）：11 项全场景安装矩阵实测全绿（干净安装、静默升级、同版覆盖、静默降级中止、交互降级二次确认、交互取消退出、卸载器目录不一致阻断、卸载器缺失阻断、旧程序运行中阻断、先卸载再全新安装、自定义路径安装 + 卸载清理宿主机 HKCU 零残留）；隔离 `SGMS` 的 `users.json` 与 `u_00aef139/grades.enc` 逐字节零损毁；`dist/`、`release/` 与安装后 `transcript-lens.exe` 三处逐字节一致，冻结 exe `--selfcheck` / `--bootcheck` 退出码均为 0。
  - 阶段 B2（#55）：冻结包 `ui/styles.qss` 与 11 个 UI 核心模块字节码 100% 吻合 `f3d7f06`；45 项前端守卫及 `test_v202_materials.py` + `test_party_page.py`（41 项）全通过；150% DPI 真机常规与最大化抽检全过（行首品牌蓝对勾、多选蓝呼吸描边、阶段列红底金字未回退 D1、确立日期日历无裁切、悬停与切页零抖动/零空白残留）。
  - 阶段 C（#56）：全量 pytest 分批回归 **1254 passed / 0 failed**（`tests/` 1210 + `tools/` 44）；源码 `main.py --selfcheck` = `RESULT: ALL OK`（`docs/` 白名单 6 文件、封板四文件 sha256 吻合、凭据反扫 0 命中）；三方哈希（`dist` / `release` / `.sha256` / 5 处文档）完全一致。
