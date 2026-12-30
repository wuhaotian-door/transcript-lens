<#
.SYNOPSIS
    把图形界面入口 (main.py) 打包成 exe。

.DESCRIPTION
    打包产物全部落在 dist/ 与 build/ 里，两者和 *.spec 都已被 .gitignore 拦下
    （红线 11 的延伸：exe 属于构建产物，绝不允许 git add 进仓库）。

    两个目标：

    * ``debug``   —— onedir + 控制台。**开发/自测用**：启动快、能看见 traceback，
                     出问题时改一行重打只要几十秒。
    * ``release`` —— 同时产出三份（A3 安全双模式 + 方案 1A 绿色便携目录）：
                    1) 单文件便携版 ``dist\transcript-lens.exe``（onefile + 窗口版，
                       asInvoker 清单，不请求管理员权限；启动时解包到
                       %LOCALAPPDATA%\SGMS_RunCache\_MEIxxxx），并复制到 release/；
                    2) 安装版目录载荷 ``dist\installed\transcript-lens\``（onedir +
                       --uac-admin，内嵌 requireAdministrator 清单），供 Inno Setup
                       安装到受保护的 {autopf}\朝夕工作台（日常使用主推，零临时目录解包）；
                    3) 绿色免安装便携目录 ``dist\portable\transcript-lens\``（onedir +
                       窗口版，asInvoker 清单，零临时目录解包），压缩为
                       ``dist\portable\朝夕工作台-<版本>-便携版.zip`` 并复制到 release/。

    打完自动跑一次 ``--selfcheck``（不弹窗，只把"假数据 → 解析 → 算分 → 锚点校验"
    跑一遍），失败就报错退出。**不要跳过这一步** —— pandas / openpyxl 这类库有一堆
    延迟导入，界面能开、一点"解析并核对"才 ModuleNotFoundError 是打包最常见的坑。

.EXAMPLE
    powershell -File build_exe.ps1                  # 打 debug 版并自检
    powershell -File build_exe.ps1 -Target release  # 打单文件窗口版并自检
    powershell -File build_exe.ps1 -Both            # 两个都打

    # ★ 单文件窗口版一旦启动就崩，你是看不到任何报错的：
    #   --windowed 的 exe 属于 GUI 子系统，没有 stdout/stderr，
    #   PyInstaller 的启动错误只会弹一个标题为 "Error" 的原生对话框
    #   （用 Start-Process 调用时，脚本会一直卡在那个看不见的弹窗上）。
    #   排查时用这个：同样的单文件包，但带控制台，错误直接打在屏幕上。
    powershell -File build_exe.ps1 -Target release -ShowConsole

.NOTES
    ★ 已知环境限制：如果当前 shell 跑在受限的文件沙箱里（例如只有工作区可写），
      **单文件 exe 在本机跑不起来** —— PyInstaller 的 onefile 启动器要先把自己
      解包到临时目录，那一步会被拦掉，报
      ``[PYI-xxxx:ERROR] Failed to create parent directory structure``
      或 ``Failed to extract``，然后静默卡住。这是环境限制，不是打包配置的问题：
      同样条件下一个 8MB 的 hello-world 单文件 exe 也会以同样的方式失败。
      沙箱内请用 ``-Target debug``（onedir，不需要自解包，可完整验证）；
      单文件包请在沙箱外双击验证，或加 ``-SkipSelfCheck`` 只产出不验证。

      ★ 实测补充（2026-10-30，本机）：这条限制**不只发生在沙箱里**。用计划任务以当前用户
      身份运行单文件 exe，仍报 ``[PYI-xxxx:ERROR] Could not create temporary directory!``；
      连一个 8MB 的 hello-world 单文件 exe 也一样（同样的报错、同样的退出码 -1）。
      把 TEMP 指到**本项目目录树内**（如 ``dist\_tmp``）就正常（自检 ALL OK，退出码 0），
      指到 %TEMP%、桌面、用户目录根一律失败。结论：**本机安全软件/沙箱策略在拦**，
      不是打包配置问题。

      Windows 运行时解包到当前用户的 LOCALAPPDATA\SGMS_RunCache。
      PyInstaller 启动器在运行时展开路径并创建目录，正常退出后删除本次解包目录。
      应用启动后另行清理有本应用标记的陈旧目录，保留仍由活动进程使用的目录。

      ★ UAC：release 的单文件便携版与绿色免安装便携目录保持 asInvoker；安装版目录通过
      --uac-admin 内嵌 requireAdministrator 清单。三份产物都会读取 PE 的 RT_MANIFEST
      资源校验清单级别。安装版目录运行自检（--selfcheck / --bootcheck）必须在**已提权的
      管理员终端**里执行：非提权终端直接拉起会触发 UAC 或 WinError 740。若当前终端未提权，
      会在运行安装版自检前明确报错退出（不会静默跳过），可改用管理员终端重跑，或先
      -SkipSelfCheck 打包后再手动提权自检。

      ★ 方案 1A：日常使用主推安装向导版（onedir 零临时目录解包 + 默认管理员启动）。
      单文件便携版的解包目录固定为 %LOCALAPPDATA%\SGMS_RunCache（与 EXE 存放位置无关），
      若该目录被安全软件/临时目录策略拦截，请改用安装向导版；需要免安装时优先分发
      绿色便携目录 ZIP（onedir，不需要自解包；其 _internal 会命中 onedir 更新保护，
      应用内更新提示安装向导，升级需手动下载并解压新版便携 ZIP）。
#>
param(
    [ValidateSet('debug', 'release')]
    [string]$Target = 'debug',
    [switch]$Both,
    #: release 也带控制台（产物叫 transcript-lens-console.exe），用来查启动崩溃
    [switch]$ShowConsole,
    [switch]$SkipSelfCheck,
    # Windows PyInstaller 启动器在目标电脑展开 LOCALAPPDATA。
    [string]$RuntimeTmpDir = '%LOCALAPPDATA%\SGMS_RunCache'
)

$ErrorActionPreference = 'Stop'
$OutputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

# ★ 还得让**子进程**也说 UTF-8。
#   `[Console]::OutputEncoding` 只管 PowerShell 自己这一侧的编码；被管道接住的
#   python 会去猜 stdout 的编码，猜到的往往是系统 ANSI（本机 GBK）——
#   于是它写 UTF-8 的字节、我们按 UTF-8 解，中文全变乱码
#   （打包日志里那段"源码自检"就是这么糊掉的，而报告文件本身是好的）。
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'
$env:PYTHONHOME = $null

$Root = $PSScriptRoot
Set-Location $Root

$DepsDir = Join-Path $Root '.deps\v200'
if (Test-Path $DepsDir) {
    if ($env:PYTHONPATH) {
        if (($env:PYTHONPATH -split ';') -notcontains $DepsDir) {
            $env:PYTHONPATH = "$DepsDir;$($env:PYTHONPATH)"
        }
    }
    else {
        $env:PYTHONPATH = $DepsDir
    }
}

$VenvPython = Join-Path $Root '.venv\Scripts\python.exe'
$CondaPython = Join-Path $env:USERPROFILE 'anaconda3\python.exe'
if (Test-Path $VenvPython) {
    $PythonExe = $VenvPython
}
else {
    $defaultOk = $false
    try {
        & python -c 'import sys, PySide6; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>$null | Out-Null
        $defaultOk = ($LASTEXITCODE -eq 0)
    }
    catch {
        $defaultOk = $false
    }
    if ($defaultOk) {
        $PythonExe = 'python'
    }
    elseif (Test-Path $CondaPython) {
        $PythonExe = $CondaPython
    }
    else {
        $PythonExe = 'python'
    }
}

$PythonDir = (& $PythonExe -B -c "import os, sys; print(os.path.dirname(os.path.abspath(sys.executable)))").Trim()
if ($LASTEXITCODE -ne 0 -or -not $PythonDir) {
    throw '无法定位构建用 Python 目录'
}
$PinDirs = @(
    $PythonDir,
    (Join-Path $PythonDir 'Library\bin'),
    (Join-Path $PythonDir 'DLLs'),
    (Join-Path $PythonDir 'Scripts')
) | Where-Object { Test-Path $_ }
$ExistingPath = ($env:PATH -split ';') | Where-Object { $_ -and ($PinDirs -notcontains $_) }
$env:PATH = (@($PinDirs) + @($ExistingPath)) -join ';'

# --- 跑外部命令的小工具 -----------------------------------------------------
#
# ★ 坑：PyInstaller 把日志写到 **stderr**，而在 $ErrorActionPreference='Stop' 下
#   PowerShell 会把原生命令的 stderr 当成终止性错误，脚本直接死在 `python ...` 这一行，
#   exe 明明打了一半却被判失败。所以这里显式把 stderr 当普通文本收下来。
function Invoke-Native {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$CommandLine)

    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $CommandLine[0] @($CommandLine[1..($CommandLine.Count - 1)]) 2>&1 |
            ForEach-Object {
                if ($_ -is [System.Management.Automation.ErrorRecord]) { Write-Host $_.ToString() }
                else { Write-Host $_ }
            }
        return $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prev
    }
}

# --- 判断当前 PowerShell 是否已提权（release EXE 内嵌 requireAdministrator）---
function Test-ProcessElevated {
    try {
        $principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
        return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    }
    catch {
        return $false
    }
}

# --- 打包前自检：源码都不跑通，打出来的 exe 一定更跑不通 ---------------------
Write-Host '=== 1/4 打包前：源码自检 ===' -ForegroundColor Cyan
if ((Invoke-Native $PythonExe -B main.py --selfcheck) -ne 0) {
    throw '源码自检失败，先修好再打包'
}

# Windows 文件属性和安装向导统一读取版本源。
$version = & $PythonExe -B -c 'from core.version import CURRENT_VERSION; print(CURRENT_VERSION)'
if ($LASTEXITCODE -ne 0 -or $version -notmatch '^\d+\.\d+\.\d+$') { throw '读取构建版本失败' }
$versionTuple = ($version -replace '\.', ',') + ',0'
$versionDir = (New-Item -ItemType Directory -Force -Path (Join-Path $Root 'build')).FullName
$versionResource = Join-Path $versionDir 'workbench-version.txt'
@"
VSVersionInfo(
    ffi=FixedFileInfo(filevers=($versionTuple), prodvers=($versionTuple), mask=0x3f,
                      flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0,0)),
    kids=[
        StringFileInfo([StringTable('080404B0', [
            StringStruct('FileDescription', '朝夕工作台'),
            StringStruct('ProductName', '朝夕工作台'),
            StringStruct('FileVersion', '$version'),
            StringStruct('ProductVersion', '$version'),
            StringStruct('OriginalFilename', 'transcript-lens.exe')
        ])]),
        VarFileInfo([VarStruct('Translation', [2052,1200])])
    ]
)
"@ | Set-Content -LiteralPath $versionResource -Encoding UTF8

# --- 共享参数 ---------------------------------------------------------------
$Common = @(
    '-m', 'PyInstaller',
    '--noconfirm',
    '--clean',
    '--log-level', 'WARN',
    '--version-file', $versionResource,

    # 假数据必须进包：界面上的两个演示按钮直接读它们（tests/ 本身不进包）
    '--add-data', 'tests/fixtures/fake_grades.xlsx;tests/fixtures',
    '--add-data', 'tests/fixtures/fake_grades_with_anchor.xlsx;tests/fixtures',

    # ★ 全局样式表也必须进包 —— 它同样**不是 .py**，是数据文件。
    #   漏了的话 exe 里窗口能开、界面全白（main.load_stylesheet 读不到会返回空串，
    #   自检里有一条专门查这个文件在不在）。
    '--add-data', 'ui/styles.qss;ui',
    '--icon', 'ui/assets/brand/app_icon_2.0.ico',
    '--add-data', 'ui/assets/brand/app_icon_2.0.ico;ui/assets/brand',

    # pandas 是延迟 import openpyxl 的，静态分析看不到，必须显式带上
    '--hidden-import', 'openpyxl',
    '--hidden-import', 'openpyxl.styles',
    '--hidden-import', 'openpyxl.worksheet._writer',
    '--hidden-import', 'pandas._libs.tslibs.base',

    # ★ v1.8：老格式 .xls 的读取引擎。和 openpyxl 一样是**延迟 import** ——
    #   pandas 在 ExcelFile(engine="xlrd") 那一刻才 import 它，
    #   PyInstaller 的静态分析看不见。漏了的话表现是最难查的那种：
    #   源码里跑得好好的、exe 里一导老格式成绩表就报"缺少读取组件"。
    '--hidden-import', 'xlrd',
    # openpyxl 带一堆数据文件（样式表、主题），--collect-all 一起收进来
    '--collect-all', 'openpyxl',
    '--collect-data', 'certifi',

    # 让 PyInstaller 找得到 ui / core / ai 这三个顶层包
    '--paths', '.',

    # ★★ 这一段是**必须**的，漏了会出现最阴险的那种 bug：
    #
    # 旧版 ui/app.py 用 `__import__(f"ui.{item.module}", ...)` 动态加载页面，模块名是
    # 拼出来的，PyInstaller 的静态分析**看不见**。而 _instantiate() 遇到 ImportError
    # 会优雅降级成"本页尚未实现"占位页 —— 于是 exe 能正常打开、导航能点、
    # 每一页却都是空白占位，**一个报错都不弹**。
    #
    # 第一次打包就中了：ui.import_page / ui.result_page / ui.profile_page /
    # ui.auth_page / ui.settings_page / core.exporter / core.activation /
    # ai.local_template 全都没进包。是 `--selfcheck` 把这 8 个 ModuleNotFoundError
    # 揪出来的 —— 光看窗口一点异常都发现不了。
    #
    # 新版 UI 改成了**静态 import**（`from ui.page_academic import build_academic_page`），
    # 静态分析本来就看得见。这里的 --collect-submodules 保留，理由是同样的：
    # 这三个包以后每加一个文件都不用回来改打包脚本，天然不会腐烂。
    '--collect-submodules', 'ui',
    '--collect-submodules', 'core',
    '--collect-submodules', 'ai',

    # ★ PySide6 用 PyInstaller 自带的 hook 就够了（它知道 Qt 插件在哪）。
    #   曾经这里写的是 `--collect-all ttkbootstrap` —— 那是 tkinter 时代的遗留，
    #   换成 PySide6 之后整块删掉。
    #
    # ★★ 但有个**致命**的坑：下面 --exclude-module 那一串里原本排掉了 PySide6
    #    （因为当时界面是 tkinter，Qt 是废重量）。换成 PySide6 之后如果忘了删那条，
    #    PyInstaller 会把整个 Qt 排除掉，打出来的 exe 一启动就 ModuleNotFoundError,
    #    **而源码自检照样全绿** —— 因为自检跑的是源码不是包。已经删掉了。

    # 明确排掉的东西。这一长串不是洁癖，是**必须**的：
    #
    # Anaconda base 环境里装了 ~500 个包。PyInstaller 分析时会顺着 hook 链把
    # pandas → numpy → 各种"可选集成"一路捡进来，最后把 skimage / sklearn /
    # astropy / statsmodels / plotly / panel / dask / sphinx 整套科研全家桶都拖进
    # 分析图。第一次打包就是这么卡了 18 分钟以上、exe 也白胖几百 MB。
    #
    # ★ sympy / gmpy2 / mpmath 尤其要排：sympy 会拉 gmpy2，而 gmpy2 的 DLL 在这台
    #   机器的 conda 环境里起不来（STATUS_ENTRYPOINT_NOT_FOUND 0xc0000139）。
    #   分析阶段一 import 就崩，日志里刷 "Windows fatal exception"。
    #
    # ★ requests / urllib3 / httpx / aiohttp 也排掉是**故意的**：本项目铁律是
    #   "不联网"。把网络库整个从包里拿掉之后，"不会偷偷发请求"就不再靠自觉，
    #   而是**包里根本没有能发请求的东西**。自检里有一条专门验证这件事。

    # 测试 / 文档 / notebook
    '--exclude-module', 'pytest',
    '--exclude-module', 'tests',
    '--exclude-module', '_pytest',
    '--exclude-module', 'sphinx',
    '--exclude-module', 'sphinxcontrib',
    '--exclude-module', 'docutils',
    '--exclude-module', 'pygments',
    '--exclude-module', 'markdown',
    '--exclude-module', 'mistune',
    '--exclude-module', 'IPython',
    '--exclude-module', 'jupyter',
    '--exclude-module', 'notebook',
    '--exclude-module', 'nbconvert',
    '--exclude-module', 'nbformat',

    # 科研全家桶（与成绩单加权一分钱关系都没有）
    '--exclude-module', 'sympy',
    '--exclude-module', 'mpmath',
    '--exclude-module', 'gmpy2',
    '--exclude-module', 'matplotlib',
    '--exclude-module', 'scipy',
    '--exclude-module', 'sklearn',
    '--exclude-module', 'skimage',
    '--exclude-module', 'astropy',
    '--exclude-module', 'statsmodels',
    '--exclude-module', 'patsy',
    '--exclude-module', 'plotly',
    '--exclude-module', 'panel',
    '--exclude-module', 'bokeh',
    '--exclude-module', 'holoviews',
    '--exclude-module', 'dask',
    '--exclude-module', 'distributed',
    '--exclude-module', 'numba',
    '--exclude-module', 'llvmlite',
    '--exclude-module', 'numexpr',
    '--exclude-module', 'bottleneck',
    '--exclude-module', 'h5py',
    '--exclude-module', 'pyarrow',
    '--exclude-module', 'tables',
    '--exclude-module', 'imageio',
    '--collect-all', 'cv2',
    '--collect-binaries', 'onnxruntime',
    '--add-data', 'licenses/workbench;licenses/workbench',
    # ★ PIL / Pillow 曾经被排掉、后来又放行（ttkbootstrap 时代它要加载 PNG 素材）。
    #   现在换成 PySide6，Pillow 不再是界面依赖 —— 但**不再排它**：
    #   排掉它收益很小（几 MB），而 pandas 的某些可选路径会 import 它，
    #   排掉之后可能变成运行时才炸的 ImportError。留着不动。

    # 界面：**只用 PySide6**（铁律九）。别的 GUI 框架一律不进包。
    #   ⚠ 这里**绝对不能**再出现 PySide6 —— 那会把整个 Qt 排除，
    #     打出来的 exe 一启动就 ModuleNotFoundError。
    '--exclude-module', 'qtpy',
    '--exclude-module', 'PyQt5',
    '--exclude-module', 'PyQt6',        # 铁律：不引入 PyQt6，只用 PySide6
    '--exclude-module', 'PySide2',
    '--exclude-module', 'wx',
    '--exclude-module', 'tkinter',      # 旧界面已全部删除，不再需要

    # 网络：不打包 = 物理上发不出请求
    '--exclude-module', 'requests',
    '--exclude-module', 'urllib3',
    '--exclude-module', 'httpx',
    '--exclude-module', 'aiohttp',
    '--exclude-module', 'chardet',
    '--exclude-module', 'charset_normalizer',
    '--exclude-module', 'tornado',
    '--exclude-module', 'zmq',
    '--exclude-module', 'anyio',
    '--exclude-module', 'sniffio',
    '--exclude-module', 'websockets',

    # 其它与本项目无关的
    '--exclude-module', 'psutil',
    '--exclude-module', 'fsspec',
    '--exclude-module', 'bcrypt',
    '--exclude-module', 'argon2',
    '--exclude-module', 'sqlalchemy',
    '--exclude-module', 'MySQLdb',
    '--exclude-module', 'psycopg2',
    '--exclude-module', 'pydoc',
    '--exclude-module', 'doctest'
)

function Invoke-UacManifestCheck {
    param(
        [Parameter(Mandatory = $true)][string]$ExePath,
        [Parameter(Mandatory = $true)][ValidateSet('asInvoker', 'requireAdministrator')][string]$ExpectedLevel
    )
    # ★ 直接读取 EXE 的 RT_MANIFEST 资源并解析 XML，确认唯一 requestedExecutionLevel 节点。
    #   不能对整个 EXE 搜字节串：那无法证明命中的是实际生效的启动清单资源。
    $uacCheck = @"
import ctypes
import xml.etree.ElementTree as ET
from pathlib import Path

exe = Path(r'''$ExePath''')
expected_level = '$ExpectedLevel'
expected_ui_access = 'false'
LOAD_LIBRARY_AS_DATAFILE = 0x00000002
RT_MANIFEST = 24
RESOURCE_ID = 1

kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
kernel32.LoadLibraryExW.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_uint32]
kernel32.LoadLibraryExW.restype = ctypes.c_void_p
kernel32.FindResourceW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
kernel32.FindResourceW.restype = ctypes.c_void_p
kernel32.SizeofResource.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
kernel32.SizeofResource.restype = ctypes.c_uint32
kernel32.LoadResource.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
kernel32.LoadResource.restype = ctypes.c_void_p
kernel32.LockResource.argtypes = [ctypes.c_void_p]
kernel32.LockResource.restype = ctypes.c_void_p
kernel32.FreeLibrary.argtypes = [ctypes.c_void_p]
kernel32.FreeLibrary.restype = ctypes.c_int


def resource_id(value: int) -> ctypes.c_void_p:
    return ctypes.c_void_p(value)


module = kernel32.LoadLibraryExW(str(exe), None, LOAD_LIBRARY_AS_DATAFILE)
if not module:
    raise SystemExit(f'LoadLibraryExW failed: {ctypes.get_last_error()}')
try:
    handle = kernel32.FindResourceW(module, resource_id(RESOURCE_ID), resource_id(RT_MANIFEST))
    if not handle:
        raise SystemExit('RT_MANIFEST resource #1 not found in EXE')
    size = kernel32.SizeofResource(module, handle)
    if not size:
        raise SystemExit('RT_MANIFEST resource is empty')
    loaded = kernel32.LoadResource(module, handle)
    pointer = kernel32.LockResource(loaded) if loaded else None
    if not pointer:
        raise SystemExit('failed to load RT_MANIFEST resource')
    manifest = ctypes.string_at(pointer, size)
finally:
    kernel32.FreeLibrary(module)

root = ET.fromstring(manifest)
levels = []
for elem in root.iter():
    if elem.tag.rsplit('}', 1)[-1] != 'requestedExecutionLevel':
        continue
    levels.append((elem.get('level'), elem.get('uiAccess')))
if len(levels) != 1:
    raise SystemExit(f'expected exactly one requestedExecutionLevel, got {levels}')
level, ui_access = levels[0]
if level != expected_level or ui_access != expected_ui_access:
    raise SystemExit(f'unexpected requestedExecutionLevel: level={level!r} uiAccess={ui_access!r} (expected {expected_level!r}/{expected_ui_access!r})')
print(f'UAC manifest resource OK: level={level} uiAccess={ui_access}')
"@
    $uacCheck | & $PythonExe -B - | ForEach-Object { Write-Host $_ }
    if ($LASTEXITCODE -ne 0) { throw "打包产物 UAC 清单校验失败（期望 $ExpectedLevel）：$ExePath" }
}

function Assert-FrozenSelfCheckElevated {
    param([Parameter(Mandatory = $true)][string]$ExePath)
    # ★ 提权版产物在非管理员终端直接 Start-Process 会弹 UAC 或抛 WinError 740，
    #   在无人值守构建里表现为卡死或假失败。这里显式拦截并给出可执行指引，绝不静默跳过。
    if (-not (Test-ProcessElevated)) {
        throw ("打包产物已内嵌 requireAdministrator 清单，当前 PowerShell 未以管理员身份运行：" +
               "直接拉起 EXE 会触发 UAC 或 WinError 740，无法完成 --selfcheck/--bootcheck。" +
               '请用“以管理员身份运行”重开 PowerShell 后重新执行本脚本；或先用 -SkipSelfCheck 打包，' +
               '再到管理员终端手动运行 "' + $ExePath + ' --selfcheck" 与 "' + $ExePath + ' --bootcheck"。' +
               '已完成的 manifest 静态校验不能代替运行自检。')
    }
}

function Invoke-FrozenExeChecks {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$ExePath,
        [switch]$RequiresAdmin
    )
    if ($RequiresAdmin) {
        Assert-FrozenSelfCheckElevated -ExePath $ExePath
    }
    Write-Host "=== 打包后自检：$Name --selfcheck ===" -ForegroundColor Cyan
    # ★ exe 必须在**专用空临时目录**里跑：实测本机 %TEMP%（约 2000 个条目）下，
    #   单文件 exe 每次解包都以 -1 退出、连报告都不写；换成一个新建的空目录立刻
    #   正常（RESULT: ALL OK）。所以这里给 exe 单开一个 build\_selfcheck_tmp。
    $exeTmp = Join-Path (Join-Path (Get-Location) 'build') '_selfcheck_tmp'
    New-Item -ItemType Directory -Force -Path $exeTmp | Out-Null
    $savedTemp = $env:TEMP
    $savedTmp = $env:TMP
    $env:TEMP = $exeTmp
    $env:TMP = $exeTmp
    $report = Join-Path $exeTmp 'transcript-lens-selfcheck.txt'
    Remove-Item $report -Force -ErrorAction SilentlyContinue   # 免得读到上一次的旧报告

    # ★ 必须用 Start-Process 而不是 `& $exe`：--windowed 的 exe 属于 GUI 子系统，
    #   用 & 调用 PowerShell **不会等它跑完**，退出码也拿不到。
    #
    # ★ 必须带超时：窗口版 exe 启动期一崩，PyInstaller 只会弹一个标题为 "Error"
    #   的原生对话框，而 --windowed 没有控制台 —— 那个框在无人值守的脚本里
    #   永远不会被点掉，脚本就永久卡死（第一次打 release 就卡在这儿，
    #   表现是"进程活着、CPU 0%、什么都不发生"）。
    # ★ 必须带超时：单文件 exe 卡在"解包阶段"时不会有任何输出，
    #   窗口版更只会弹一个标题为 "Error" 的原生对话框 —— 在无人值守的脚本里
    #   那个框永远不会被点掉，脚本就永久卡死（第一次打 release 就卡在这儿，
    #   表现是"进程活着、CPU 0%、什么都不发生"）。
    $proc = Start-Process -FilePath $ExePath -ArgumentList '--selfcheck' -PassThru -WindowStyle Hidden
    $finished = $true
    try { Wait-Process -Id $proc.Id -Timeout 300 -ErrorAction Stop }
    catch { $finished = $false }

    if (-not $finished) {
        Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        Get-Process $Name -ErrorAction SilentlyContinue |
            Stop-Process -Force -ErrorAction SilentlyContinue
        throw ("exe 自检超时 300s —— 单文件 exe 卡住基本等于**解包阶段就失败了**。" +
               "用 -ShowConsole 重打一个带控制台的版本，真实报错会直接打在屏幕上：" +
               "  .\build_exe.ps1 -Target release -ShowConsole")
    }

    $proc.Refresh()
    $code = $proc.ExitCode

    if (-not (Test-Path $report)) {
        # 兜底：打包后的 exe 拿不到可用的 %TEMP% 时，main.run_selfcheck() 会退到
        # “当前目录 → exe 所在目录”落盘（见那里注释）。三处都看一眼，免得报告
        # 其实写出来了、脚本却只认 %TEMP% 一个位置而误判成“没找到报告”。
        foreach ($alt in @((Join-Path (Get-Location) 'transcript-lens-selfcheck.txt'),
                           (Join-Path (Split-Path $ExePath) 'transcript-lens-selfcheck.txt'))) {
            if (Test-Path $alt) { $report = $alt; break }
        }
    }
    if (Test-Path $report) {
        Write-Host "--- exe 自检报告 ---"
        Get-Content $report -Encoding UTF8 | ForEach-Object { Write-Host $_ }
    }
    else {
        Write-Host "!! 没找到自检报告 $report" -ForegroundColor Red
    }
    if ($code -ne 0) { throw "exe 自检失败（退出码 $code），看上面的报告" }
    Write-Host "exe 自检通过" -ForegroundColor Green

    # --- ★ 真实启动流程自检 ---
    #
    # --selfcheck 是**无窗口**的：它把数据链路跑通了，但一行 GUI 代码都没碰。
    # 而 --windowed 的 exe 没有 stdout/stderr —— 界面代码一旦在启动路径上
    # 崩掉（不是 Python 异常，是 0xC0000409 那种直接把进程抹掉），
    # 用户看到的就是"打完招呼就没反应了"，开发者这边一个字都拿不到。
    #
    # 踩过一次：欢迎页淡出 → 销毁窗口 → 动画被一起销毁 → Qt 发完 finished
    # 还在用那个动画对象 → 进程消失。**当时 400 多项测试全绿、源码自检全绿、
    # 两个 exe 都"自检通过"** —— 因为它栽在一条从来没被跑过的路径上。
    Write-Host "=== 打包后：$Name --bootcheck（真实启动流程）===" -ForegroundColor Cyan
    $bootReport = Join-Path $exeTmp 'transcript-lens-bootcheck.txt'
    Remove-Item $bootReport -Force -ErrorAction SilentlyContinue
    $boot = Start-Process -FilePath $ExePath -ArgumentList '--bootcheck' -PassThru -WindowStyle Hidden
    $bootDone = $true
    try { Wait-Process -Id $boot.Id -Timeout 180 -ErrorAction Stop }
    catch { $bootDone = $false }

    if (-not $bootDone) {
        Stop-Process -Id $boot.Id -Force -ErrorAction SilentlyContinue
        Get-Process $Name -ErrorAction SilentlyContinue |
            Stop-Process -Force -ErrorAction SilentlyContinue
        throw "exe --bootcheck 超时 180s（启动流程卡住了）"
    }
    $boot.Refresh()
    if (Test-Path $bootReport) {
        Write-Host "--- exe 启动流程报告 ---"
        Get-Content $bootReport -Encoding UTF8 | ForEach-Object { Write-Host $_ }
    }
    else {
        Write-Host "!! 没找到启动流程报告 $bootReport" -ForegroundColor Red
    }
    # ★ 退出码是关键：崩溃（0xC0000409）会是一个很大的负数
    if ($boot.ExitCode -ne 0) {
        throw "exe --bootcheck 失败（退出码 $($boot.ExitCode)）—— 启动流程有问题，看上面的报告"
    }
    Write-Host "exe 启动流程自检通过" -ForegroundColor Green

    # 收工：临时目录与两个环境变量都还原（否则后面的打包步骤会继续用它）
    $env:TEMP = $savedTemp
    $env:TMP = $savedTmp
    $cleanupRoot = [IO.Path]::GetFullPath((Join-Path $Root 'build')) + [IO.Path]::DirectorySeparatorChar
    $cleanupTarget = [IO.Path]::GetFullPath($exeTmp)
    if (-not $cleanupTarget.StartsWith($cleanupRoot, [StringComparison]::OrdinalIgnoreCase)) {
        throw "自检临时目录不在本次 build 目录内，已停止清理：$cleanupTarget"
    }
    Remove-Item -LiteralPath $cleanupTarget -Recurse -Force -ErrorAction SilentlyContinue
}

function Build-One {
    param([ValidateSet('debug', 'release')][string]$Kind)

    if ($Kind -eq 'debug') {
        $name = 'transcript-lens-debug'
        $extra = @('--onedir', '--console')
        Write-Host "`n=== 打包 debug -> dist\$name\$name.exe ===" -ForegroundColor Cyan
        # 注意别用 $args 当变量名：那是 PowerShell 的自动变量
        $pyArgs = $Common + $extra + @('--name', $name, 'main.py')
        if ((Invoke-Native $PythonExe @pyArgs) -ne 0) { throw 'PyInstaller 打包失败（debug）' }
        $exe = Join-Path $Root "dist\$name\$name.exe"
        if (-not (Test-Path $exe)) { throw "没找到打包产物：$exe" }

        # onedir 的体积要看整个目录，光看那个 launcher 小 exe 会严重低估
        $folder = Get-ChildItem (Split-Path $exe) -Recurse -File
        $sizeMb = [math]::Round(($folder | Measure-Object Length -Sum).Sum / 1MB, 1)
        Write-Host "产物：$exe" -ForegroundColor Green
        Write-Host "      整个目录 $sizeMb MB（$($folder.Count) 个文件）" -ForegroundColor Green

        Invoke-UacManifestCheck -ExePath $exe -ExpectedLevel 'asInvoker'
        if (-not $SkipSelfCheck) { Invoke-FrozenExeChecks -Name $name -ExePath $exe }
        return $exe
    }

    # --- release 模式 A3 双产物 ---
    # 1) 单文件便携版：--onefile，不启用 --uac-admin（asInvoker），用于直接分发；
    # 2) 安装版目录：--onedir + --uac-admin（requireAdministrator），供 Inno Setup
    #    安装到受保护的 {autopf}\朝夕工作台，避免用户可写目录中提权解包的风险。
    if ($ShowConsole) {
        # 诊断用：单文件便携版带控制台，启动期的报错能直接看见
        $portableName = 'transcript-lens-console'
        $portableMode = @('--onefile', '--console', '--runtime-tmpdir', $RuntimeTmpDir)
    }
    else {
        $portableName = 'transcript-lens'
        $portableMode = @('--onefile', '--windowed', '--runtime-tmpdir', $RuntimeTmpDir)
    }

    Write-Host "`n=== 打包 release 单文件便携版（asInvoker）-> dist\$portableName.exe ===" -ForegroundColor Cyan
    $portableArgs = $Common + $portableMode + @('--name', $portableName, 'main.py')
    if ((Invoke-Native $PythonExe @portableArgs) -ne 0) { throw 'PyInstaller 打包失败（release 单文件便携版）' }
    $portableExe = Join-Path $Root "dist\$portableName.exe"
    if (-not (Test-Path $portableExe)) { throw "没找到打包产物：$portableExe" }
    $sizeMb = [math]::Round((Get-Item $portableExe).Length / 1MB, 1)
    Write-Host "产物：$portableExe  ($sizeMb MB，单文件便携版)" -ForegroundColor Green

    $dllCheck = @"
import hashlib
from pathlib import Path
from PyInstaller.archive.readers import CArchiveReader

exe_path = r'''$portableExe'''
python_dir = Path(r'''$PythonDir''')
search_dirs = [python_dir, python_dir / 'Library' / 'bin', python_dir / 'DLLs']
reader = CArchiveReader(exe_path)
toc_map = {name.lower(): name for name in reader.toc}
checked = []
for dll in ('msvcp140.dll', 'vcruntime140.dll', 'vcruntime140_1.dll', 'sqlite3.dll'):
    key = toc_map.get(dll)
    if not key:
        raise SystemExit(f'missing expected runtime DLL in exe TOC: {dll}')
    packed_sha = hashlib.sha256(reader.extract(key)).hexdigest()
    expected_hashes = []
    for base in search_dirs:
        candidate = base / dll
        if candidate.is_file():
            expected_hashes.append((str(candidate), hashlib.sha256(candidate.read_bytes()).hexdigest()))
    if expected_hashes and not any(packed_sha == h for _, h in expected_hashes):
        sources = ', '.join(f'{p}={h[:12]}' for p, h in expected_hashes)
        raise SystemExit(f'DLL mismatch for {dll}: packed={packed_sha[:12]} expected one of [{sources}]')
    checked.append(f'{dll}={packed_sha[:12]}')
print('DLL check OK: ' + ', '.join(checked))
"@
    $dllCheck | & $PythonExe -B - | ForEach-Object { Write-Host $_ }
    if ($LASTEXITCODE -ne 0) { throw '打包产物 DLL 一致性校验失败（release 单文件便携版）' }

    Invoke-UacManifestCheck -ExePath $portableExe -ExpectedLevel 'asInvoker'
    if (-not $SkipSelfCheck) { Invoke-FrozenExeChecks -Name $portableName -ExePath $portableExe }

    # 安装版目录载荷：只允许在受保护的安装目录中运行；带 requireAdministrator 清单。
    $installedDistRoot = Join-Path $Root 'dist\installed'
    $installedWork = Join-Path $Root 'build\installed_work'
    $installedExe = Join-Path $installedDistRoot 'transcript-lens\transcript-lens.exe'
    if (Test-Path -LiteralPath $installedDistRoot) {
        Remove-Item -LiteralPath $installedDistRoot -Recurse -Force
    }
    if (Test-Path -LiteralPath $installedWork) {
        Remove-Item -LiteralPath $installedWork -Recurse -Force
    }
    $installedMode = @(
        '--onedir', '--windowed', '--uac-admin',
        '--distpath', $installedDistRoot,
        '--workpath', $installedWork
    )
    Write-Host "`n=== 打包 release 安装版目录（requireAdministrator）-> dist\installed\transcript-lens\transcript-lens.exe ===" -ForegroundColor Cyan
    $installedArgs = $Common + $installedMode + @('--name', 'transcript-lens', 'main.py')
    if ((Invoke-Native $PythonExe @installedArgs) -ne 0) { throw 'PyInstaller 打包失败（release 安装版目录）' }
    if (-not (Test-Path -LiteralPath $installedExe)) { throw "没找到安装版目录产物：$installedExe" }
    $installedFolder = Get-ChildItem (Split-Path $installedExe) -Recurse -File
    $installedSizeMb = [math]::Round(($installedFolder | Measure-Object Length -Sum).Sum / 1MB, 1)
    Write-Host "安装版载荷：$installedDistRoot\transcript-lens（$installedSizeMb MB，$($installedFolder.Count) 个文件）" -ForegroundColor Green

    Invoke-UacManifestCheck -ExePath $installedExe -ExpectedLevel 'requireAdministrator'
    if (-not $SkipSelfCheck) { Invoke-FrozenExeChecks -Name 'transcript-lens' -ExePath $installedExe -RequiresAdmin }

    # 方案 1A 绿色免安装便携目录：onedir + --windowed，不启用 --uac-admin（asInvoker）。
    # 与安装版目录（requireAdministrator）分别构建，清单互不复用；onedir 不需要运行时自解包，
    # 放到非系统盘或任意可写目录解压即可直接运行，避免系统盘受控策略拦截 onefile 临时目录。
    $portableDirRoot = Join-Path $Root 'dist\portable'
    $portableDirWork = Join-Path $Root 'build\portable_work'
    foreach ($stale in @($portableDirRoot, $portableDirWork)) {
        if (Test-Path -LiteralPath $stale) {
            Remove-Item -LiteralPath $stale -Recurse -Force
        }
    }
    $portableDirMode = @(
        '--onedir', '--windowed',
        '--distpath', $portableDirRoot,
        '--workpath', $portableDirWork
    )
    Write-Host "`n=== 打包 release 绿色免安装便携目录（asInvoker）-> dist\portable\transcript-lens\transcript-lens.exe ===" -ForegroundColor Cyan
    $portableDirArgs = $Common + $portableDirMode + @('--name', 'transcript-lens', 'main.py')
    if ((Invoke-Native $PythonExe @portableDirArgs) -ne 0) { throw 'PyInstaller 打包失败（release 绿色便携目录）' }
    $portableDirExe = Join-Path $portableDirRoot 'transcript-lens\transcript-lens.exe'
    if (-not (Test-Path -LiteralPath $portableDirExe)) { throw "没找到绿色便携目录产物：$portableDirExe" }
    $portableDirFolder = Split-Path -Path $portableDirExe -Parent
    $portableDirFiles = Get-ChildItem -LiteralPath $portableDirFolder -Recurse -File
    $portableDirSizeMb = [math]::Round(($portableDirFiles | Measure-Object Length -Sum).Sum / 1MB, 1)
    Write-Host "绿色便携目录：$portableDirFolder（$portableDirSizeMb MB，$($portableDirFiles.Count) 个文件）" -ForegroundColor Green

    Invoke-UacManifestCheck -ExePath $portableDirExe -ExpectedLevel 'asInvoker'
    if (-not $SkipSelfCheck) { Invoke-FrozenExeChecks -Name 'transcript-lens' -ExePath $portableDirExe }

    $portableZip = Join-Path $portableDirRoot "朝夕工作台-${version}-便携版.zip"
    if (Test-Path -LiteralPath $portableZip) {
        Remove-Item -LiteralPath $portableZip -Force
    }
    Compress-Archive -LiteralPath $portableDirFolder -DestinationPath $portableZip -CompressionLevel Optimal
    $zipCheck = @"
import zipfile
from pathlib import Path

zip_path = Path(r'''$portableZip''')
with zipfile.ZipFile(zip_path) as archive:
    names = archive.namelist()
    normalized = [name.replace('\\', '/') for name in names]
    if not any(name.endswith('/transcript-lens.exe') or name == 'transcript-lens.exe' for name in normalized):
        raise SystemExit('便携版 ZIP 缺少主程序 transcript-lens.exe')
    if not any('/_internal/' in '/' + name for name in normalized):
        raise SystemExit('便携版 ZIP 缺少 _internal 依赖目录')
    print(f'便携版 ZIP 校验 OK: {len(names)} 个条目')
"@
    $zipCheck | & $PythonExe -B - | ForEach-Object { Write-Host $_ }
    if ($LASTEXITCODE -ne 0) { throw "绿色便携版 ZIP 校验失败：$portableZip" }
    Write-Host "便携版压缩包：$portableZip" -ForegroundColor Green

    return @($portableExe, $installedExe, $portableZip)
}
Write-Host "`n=== 2/4 打包 ===" -ForegroundColor Cyan
if ($Both) {
    $built = @()
    $built += Build-One -Kind debug
    $built += Build-One -Kind release
}
else {
    $built = @(Build-One -Kind $Target)
}

# --- 红线 11：确认构建产物真的被 git 忽略 --------------------------------
Write-Host "`n=== 3/4 红线 11：构建产物必须被 git 忽略 ===" -ForegroundColor Cyan
foreach ($probe in @('dist/', 'build/', 'release/', 'transcript-lens.spec')) {
    git check-ignore -q $probe
    if ($LASTEXITCODE -eq 0) {
        Write-Host "  已忽略  $probe" -ForegroundColor Green
    }
    else {
        throw "$probe 没有被 .gitignore 拦住 —— 严禁把 exe 提交进仓库"
    }
}

if (($Both -or $Target -eq 'release') -and -not $ShowConsole) {
    $releaseDir = Join-Path $Root 'release'
    New-Item -ItemType Directory -Path $releaseDir -Force | Out-Null
    $releaseExe = Join-Path $releaseDir "朝夕工作台-${version}.exe"
    Copy-Item -LiteralPath (Join-Path $Root 'dist\transcript-lens.exe') -Destination $releaseExe -Force
    $sha = (Get-FileHash -LiteralPath $releaseExe -Algorithm SHA256).Hash.ToLowerInvariant()
    $shaLine = "$sha  朝夕工作台-${version}.exe`n"
    [IO.File]::WriteAllText("$releaseExe.sha256", $shaLine, (New-Object System.Text.UTF8Encoding $false))

    # 本地入口 dist\transcript-lens.exe 与分发包同源，校验文件同步写入，避免残留旧版哈希
    $distExe = Join-Path $Root 'dist\transcript-lens.exe'
    $distSha = (Get-FileHash -LiteralPath $distExe -Algorithm SHA256).Hash.ToLowerInvariant()
    $distShaLine = "$distSha  transcript-lens.exe`n"
    [IO.File]::WriteAllText("$distExe.sha256", $distShaLine, (New-Object System.Text.UTF8Encoding $false))

    # 方案 1A 绿色免安装便携目录压缩包（onedir，零临时目录解包）
    $distPortableZip = Join-Path $Root "dist\portable\朝夕工作台-${version}-便携版.zip"
    if (-not (Test-Path -LiteralPath $distPortableZip)) { throw "没找到绿色便携版压缩包：$distPortableZip" }
    $releasePortableZip = Join-Path $releaseDir "朝夕工作台-${version}-便携版.zip"
    Copy-Item -LiteralPath $distPortableZip -Destination $releasePortableZip -Force
    $zipSha = (Get-FileHash -LiteralPath $releasePortableZip -Algorithm SHA256).Hash.ToLowerInvariant()
    $zipShaLine = "$zipSha  朝夕工作台-${version}-便携版.zip`n"
    [IO.File]::WriteAllText("$releasePortableZip.sha256", $zipShaLine, (New-Object System.Text.UTF8Encoding $false))

    Get-ChildItem -LiteralPath $releaseDir -Force | ForEach-Object {
        if ($_.PSIsContainer -and $_.Name -like '*-备份') {
            Remove-Item -LiteralPath $_.FullName -Recurse -Force
        }
        elseif (-not $_.PSIsContainer) {
            $name = $_.Name
            $isOldPortable = ($name -like '朝夕工作台-*.exe' -or $name -like '朝夕工作台-*.exe.sha256') -and
                             ($name -notlike '*-安装向导.exe*') -and
                             ($name -ne "朝夕工作台-${version}.exe") -and
                             ($name -ne "朝夕工作台-${version}.exe.sha256")
            $isOldPortableZip = ($name -like '朝夕工作台-*-便携版.zip' -or $name -like '朝夕工作台-*-便携版.zip.sha256') -and
                                ($name -ne "朝夕工作台-${version}-便携版.zip") -and
                                ($name -ne "朝夕工作台-${version}-便携版.zip.sha256")
            if ($isOldPortable -or $isOldPortableZip) {
                Remove-Item -LiteralPath $_.FullName -Force
                Write-Host "  已清理旧版产物  $name" -ForegroundColor Yellow
            }
        }
    }
    $built += @($releaseExe, $releasePortableZip)
}

Write-Host "`n=== 4/4 完成 ===" -ForegroundColor Cyan
$built | ForEach-Object { Write-Host "  $_" }
Write-Host "`n提示：dist/、build/ 与 release/ 已被忽略，不要 git add 它们。" -ForegroundColor Yellow
