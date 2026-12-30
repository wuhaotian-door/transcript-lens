"""完成回调、安装准备及 Windows 替换交接的回归测试。"""

import ctypes
import hashlib
import os
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from core import update_apply
from ui import update_dialog


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_download_completion_runs_installation_before_returning(app, monkeypatch, tmp_path):
    destination = tmp_path / "update.exe"
    events = []

    class RecordingDialog(update_dialog.DownloadProgressDialog):
        def show_installing(self):
            super().show_installing()
            assert self.windowTitle() == "正在安装更新"
            events.append("installing")

        def finish(self):
            super().finish()
            events.append("finished")

    def download(url, dest, progress, **kwargs):
        progress(0, 32)
        dest.write_bytes(b"new build")
        progress(32, 32)
        return dest

    def prepare(path):
        assert path == destination and path.read_bytes() == b"new build"
        events.append("prepared")

    monkeypatch.setattr(update_dialog, "download_exe", download)
    monkeypatch.setattr(update_dialog, "DownloadProgressDialog", RecordingDialog)
    result = update_dialog.download_release(
        None, "http://localhost/update.exe", destination, label="下载", prepare=prepare,
    )
    assert result == str(destination)
    assert events[-1] == "finished"
    assert set(events[:-1]) == {"installing", "prepared"}


def test_download_eta_does_not_count_resumed_bytes_as_current_speed(app, monkeypatch):
    now = 100.0
    monkeypatch.setattr(update_dialog.time, "monotonic", lambda: now)
    dialog = update_dialog.DownloadProgressDialog("下载")
    mb = 1024 * 1024
    dialog.on_progress(900 * mb, 1000 * mb)
    assert "预计剩余 计算中" in dialog.describe()
    now += 1
    dialog.on_progress(910 * mb, 1000 * mb)
    assert "10.0 MB/s" in dialog.describe()
    assert "预计剩余 9 秒" in dialog.describe()
    dialog.finish()


def test_backup_failure_leaves_program_and_handoff_untouched(monkeypatch, tmp_path):
    current = tmp_path / "current.exe"
    incoming = tmp_path / "incoming.exe"
    handoff = tmp_path / "update.json"
    current.write_bytes(b"old")
    incoming.write_bytes(b"new")

    def fail(*args, **kwargs):
        raise OSError("backup blocked")

    monkeypatch.setattr(update_apply, "backup_current_exe", fail)
    with pytest.raises(OSError, match="backup blocked"):
        update_apply.prepare_update(incoming, current, "9.9.9", json_path=handoff)

    assert current.read_bytes() == b"old"
    assert incoming.read_bytes() == b"new"
    assert not handoff.exists()
    assert not list(tmp_path.glob(".current.exe.update-*.tmp"))


@pytest.mark.skipif(os.name != "nt", reason="Windows executable handoff")
def test_pending_apply_uses_prepared_backup_and_independent_restart(monkeypatch, tmp_path):
    current = tmp_path / "当前 & 程序.exe"
    incoming = tmp_path / "incoming.exe"
    state = tmp_path / "update.json"
    log = tmp_path / "update.log"
    current.write_bytes(b"old")
    incoming.write_bytes(b"new")
    checksum = hashlib.sha256(b"new").hexdigest()
    update_apply.prepare_update(incoming, current, "9.9.9", root=tmp_path,
                                sha256=checksum, json_path=state)
    metadata = update_apply.read_pending_update(state)
    assert Path(metadata["backup_exe"]).read_bytes() == b"old"
    staged = Path(metadata["pending_exe"])
    assert staged.parent == current.parent and staged.read_bytes() == b"new"
    monkeypatch.setattr(update_apply, "current_exe", lambda: current)
    launched = []

    def popen(command, **kwargs):
        launched.append((command, kwargs))
        return SimpleNamespace(pid=1)

    result = update_apply.apply_pending_update(
        root=tmp_path, frozen=True, json_path=state, popen=popen,
        bat_path=tmp_path / "apply.bat", log_path=log,
    )
    assert result.handed_off
    assert len(launched) == 1
    _, args = launched[0]
    assert args["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    assert args["env"]["TL_UPDATE_TARGET"] == str(current)
    assert args["cwd"] == str(current.parent)
    assert current.read_bytes() == b"old"


@pytest.mark.parametrize("layout", ["onedir", "inno"])
def test_prepare_update_refuses_installed_build_target(tmp_path, layout):
    program = tmp_path / "installed"
    program.mkdir()
    target = program / "transcript-lens.exe"
    target.write_bytes(b"old installed")
    if layout == "onedir":
        (program / "_internal").mkdir()
    else:
        (program / "unins000.exe").write_bytes(b"unins")
        (program / "unins000.dat").write_bytes(b"dat")
    incoming = tmp_path / "incoming.exe"
    incoming.write_bytes(b"new portable")
    handoff = tmp_path / "update.json"

    with pytest.raises(RuntimeError, match="安装版"):
        update_apply.prepare_update(incoming, target, "9.9.9", json_path=handoff)

    assert target.read_bytes() == b"old installed"
    assert not handoff.exists()
    assert not list(program.glob(".transcript-lens.exe.update-*.tmp"))


def test_pending_apply_refuses_installed_build_and_clears_stale_handoff(monkeypatch, tmp_path):
    program = tmp_path / "installed"
    program.mkdir()
    target = program / "transcript-lens.exe"
    target.write_bytes(b"old installed")
    (program / "_internal").mkdir()
    staged = program / f".{target.name}.update-stale.tmp"
    staged.write_bytes(b"portable payload")
    state = tmp_path / "update.json"
    update_apply.write_pending_update(staged, target, "9.9.9", path=state)
    monkeypatch.setattr(update_apply, "current_exe", lambda: target)

    def unexpected_popen(*args, **kwargs):
        raise AssertionError("安装版目标不得启动替换脚本")

    result = update_apply.apply_pending_update(
        root=tmp_path, frozen=True, json_path=state,
        bat_path=tmp_path / "apply.bat", log_path=tmp_path / "apply.log",
        popen=unexpected_popen,
    )

    assert not result.handed_off
    assert "安装版" in result.detail
    assert target.read_bytes() == b"old installed"
    assert not state.exists()
    assert not staged.exists()


def test_portable_single_file_target_is_not_treated_as_installed(tmp_path):
    portable = tmp_path / "transcript-lens.exe"
    portable.write_bytes(b"portable")
    assert update_apply.is_installed_build(portable) is False


def test_settings_update_wizard_blocks_installed_build(monkeypatch, tmp_path):
    from ui.pages.settings_page import SettingsPage

    program = tmp_path / "installed"
    program.mkdir()
    target = program / "transcript-lens.exe"
    target.write_bytes(b"installed")
    (program / "_internal").mkdir()
    monkeypatch.setattr(update_apply, "current_exe", lambda: target)
    messages = []
    monkeypatch.setattr(
        "ui.pages.settings_page.QMessageBox.information",
        lambda *args, **kwargs: messages.append(args[2]),
    )

    class NoChooser:
        def __init__(self, *args, **kwargs):
            raise AssertionError("安装版不应进入单文件便携包下载向导")

    monkeypatch.setattr("ui.pages.settings_page.ModuleChoiceDialog", NoChooser)

    class Stub:
        def __init__(self):
            self.status = []

        def _set_update_status(self, text, *, error=False):
            self.status.append((text, error))

    stub = Stub()
    SettingsPage._run_update_wizard(stub, SimpleNamespace(version="9.9.9"))
    assert stub.status and "安装版" in stub.status[0][0]
    assert stub.status[0][1] is True
    assert messages and "安装向导" in messages[0]


def test_pending_from_same_version_cannot_override_manual_install(monkeypatch, tmp_path):
    current = tmp_path / "current.exe"
    stale = tmp_path / "stale.exe"
    state = tmp_path / "update.json"
    current.write_bytes(b"fixed")
    stale.write_bytes(b"published-old")
    update_apply.write_pending_update(stale, current, update_apply.CURRENT_VERSION, path=state)
    monkeypatch.setattr(update_apply, "current_exe", lambda: current)

    result = update_apply.apply_pending_update(frozen=True, json_path=state)
    assert not result.handed_off
    assert current.read_bytes() == b"fixed"
    assert not state.exists()


ROOT = Path(__file__).resolve().parents[1]
BUILD_SCRIPT = ROOT / "build_exe.ps1"
BUILD_INSTALLER_SCRIPT = ROOT / "build_installer.ps1"
INSTALLER_SCRIPT = ROOT / "installer" / "transcript-lens.iss"
DISTRIBUTION_DOC = ROOT / "docs" / "DISTRIBUTION.md"
SUMMARY_DOC = ROOT / "docs" / "DEV_SUMMARY.md"


def _read_bom_text(path: Path) -> str:
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), f"{path.name} 必须带 UTF-8 BOM"
    return raw.decode("utf-8-sig")


def _iss_sections(text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line.lower()
            sections[current] = []
            continue
        if current is not None:
            sections[current].append(line)
    return sections


def test_build_release_dual_mode_a3_manifests_and_assets():
    text = _read_bom_text(BUILD_SCRIPT)
    # 单文件便携版：--onefile + asInvoker（不得带 --uac-admin）
    assert "$portableMode = @('--onefile', '--windowed', '--runtime-tmpdir', $RuntimeTmpDir)" in text
    # 安装版目录：--onedir + --uac-admin（requireAdministrator）
    assert "'--onedir', '--windowed', '--uac-admin'" in text
    assert "'--distpath', $installedDistRoot" in text
    assert "'--workpath', $installedWork" in text
    assert "$extra = @('--uac-admin') + $extra" not in text
    assert "Invoke-UacManifestCheck -ExePath $portableExe -ExpectedLevel 'asInvoker'" in text
    assert "Invoke-UacManifestCheck -ExePath $installedExe -ExpectedLevel 'requireAdministrator'" in text
    assert "dist\\installed" in text
    # AGENTS.md §4d：PySide6 与 styles.qss 绝不能从包里丢失
    assert "'--exclude-module', 'PySide6'" not in text
    assert "'--add-data', 'ui/styles.qss;ui'" in text


def test_build_checks_embedded_manifests_and_guards_unelevated_selfcheck():
    text = _read_bom_text(BUILD_SCRIPT)
    assert "Test-ProcessElevated" in text
    assert "IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)" in text
    # 必须直接读取并解析 PE 的 RT_MANIFEST 启动清单资源（不能全 EXE 搜字节串）
    assert "RT_MANIFEST = 24" in text
    assert "LoadLibraryExW" in text
    assert "FindResourceW" in text
    assert "ET.fromstring(manifest)" in text
    assert "requestedExecutionLevel" in text
    assert "expected exactly one requestedExecutionLevel" in text
    assert "expected_level = '$ExpectedLevel'" in text
    assert "Assert-FrozenSelfCheckElevated" in text
    assert "if ($RequiresAdmin)" in text
    assert "if (-not (Test-ProcessElevated))" in text
    assert "WinError 740" in text
    assert "-SkipSelfCheck" in text
    assert "不能代替运行自检" in text


def test_build_release_plan_1a_green_portable_zip_and_uac_levels():
    text = _read_bom_text(BUILD_SCRIPT)
    # 方案 1A：release 额外构建 asInvoker 的 onedir 绿色便携目录并压缩为 ZIP。
    start = text.index("$portableDirMode = @(")
    block = text[start:text.index(")", start) + 1]
    assert "'--onedir', '--windowed'," in block
    assert "'--distpath', $portableDirRoot" in block
    assert "'--workpath', $portableDirWork" in block
    assert "--onefile" not in block and "--uac-admin" not in block
    assert "Invoke-UacManifestCheck -ExePath $portableDirExe -ExpectedLevel 'asInvoker'" in text
    assert "if (-not $SkipSelfCheck) { Invoke-FrozenExeChecks -Name 'transcript-lens' -ExePath $portableDirExe }" in text
    assert "Compress-Archive -LiteralPath $portableDirFolder -DestinationPath $portableZip -CompressionLevel Optimal" in text
    # ZIP 必须自检主程序与 _internal 依赖目录，防打空包
    assert "normalized = [name.replace('\\\\', '/') for name in names]" in text
    assert "name.endswith('/transcript-lens.exe') or name == 'transcript-lens.exe'" in text
    assert "if not any('/_internal/' in '/' + name for name in normalized):" in text
    # release 输出便携版 ZIP 与同名 .sha256，并清理旧版便携包
    assert "dist\\portable\\朝夕工作台-${version}-便携版.zip" in text
    assert "朝夕工作台-${version}-便携版.zip" in text
    assert "$releasePortableZip.sha256" in text
    assert "$isOldPortableZip" in text
    assert "朝夕工作台-*-便携版.zip.sha256" in text


def test_distribution_and_summary_cover_plan_1a_and_stage4():
    distribution = DISTRIBUTION_DOC.read_text(encoding="utf-8")
    assert "方案 1A" in distribution
    assert "日常使用主推" in distribution and "安装向导版" in distribution
    assert "零临时目录解包" in distribution and "默认管理员启动" in distribution
    assert "绿色免安装便携版" in distribution and "朝夕工作台-<版本>-便携版.zip" in distribution
    assert "单文件便携版" in distribution
    assert "无法创建临时目录" in distribution
    assert "改用安装向导版或绿色免安装便携版" in distribution
    # 单文件解包目录固定为 %LOCALAPPDATA%\SGMS_RunCache，移动 EXE 不能改变解包位置
    assert "固定为当前用户" in distribution or "固定解包到" in distribution
    assert "`%LOCALAPPDATA%\\SGMS_RunCache`" in distribution
    assert "与单文件 EXE 存放位置无关" in distribution or "与 EXE 存放位置无关" in distribution
    assert "建议放到非系统盘运行" not in distribution
    assert "受控系统盘请放非系统盘" not in distribution
    # 绿色便携版含 _internal 会命中 onedir 更新保护，需手动下载解压新版 ZIP 升级
    assert "_internal" in distribution and "is_installed_build" in distribution
    assert "手动替换 ZIP" in distribution and "手动下载" in distribution

    summary = SUMMARY_DOC.read_text(encoding="utf-8")
    assert "阶段 4" in summary and "方案 1A" in summary
    assert "绿色免安装便携" in summary
    assert "准备与首帧快照采集 ≤50ms" in summary and "单次切页总耗时 ≤260ms" in summary
    assert "200ms" in summary and "LOCK_TIMEOUT_MS = 1500" in summary
    assert "GitHub 首选" in summary and "Gitee" in summary and "自动回退" in summary
    assert "PartyMemberConflictError" in summary
    # 阶段 4 时延门槛必须带冷/热切页条件与实测结果，且不隐含已全部达标
    assert "冷/热切页取证" in summary and "150% DPI" in summary and "1280×820" in summary
    assert "182.2" in summary and "237.7" in summary and "尚未达标" in summary
    # 分发说明：单文件解包路径与 EXE 存放位置解耦，绿色便携版手动升级流程
    assert "不会改变解包位置" in summary or "不会改变解包目录" in summary
    assert "is_installed_build" in summary and "手动下载" in summary


def test_build_installer_script_defaults_to_installed_onedir_payload():
    text = _read_bom_text(BUILD_INSTALLER_SCRIPT)
    assert "dist\\installed\\transcript-lens" in text
    assert '"/DAppDir=$app"' in text
    assert '"/DAppFile=$app"' not in text
    assert "transcript-lens.exe" in text


def test_installer_b1_machine_wide_admin_layout_and_shellexec():
    text = _read_bom_text(INSTALLER_SCRIPT)
    sections = _iss_sections(text)
    setup = sections["[setup]"]
    assert any(line.lower() == "privilegesrequired=admin" for line in setup)
    assert not any("privilegesrequiredoverridesallowed" in line.lower() for line in setup)
    assert any(line == r"DefaultDirName={autopf}\朝夕工作台" for line in setup)
    assert any(line.lower() == "architecturesinstallin64bitmode=x64compatible" for line in setup)
    assert any(line.lower() == "usepreviousappdir=no" for line in setup)
    assert any(line.lower() == "disabledirpage=yes" for line in setup)

    files = sections.get("[files]", [])
    assert any(
        'Source: "{#AppDir}\\*"' in line
        and "recursesubdirs" in line.lower()
        and "createallsubdirs" in line.lower()
        for line in files
    )
    assert not any("{#AppFile}" in line for line in files)

    icons = sections.get("[icons]", [])
    assert len(icons) >= 2
    assert all('{app}\\transcript-lens.exe' in line for line in icons)
    assert all(
        'Name: "{commonprograms}' in line or 'Name: "{commondesktop}' in line
        for line in icons
    )

    run_line = next(
        (line for line in sections.get("[run]", []) if line.lower().startswith("filename:")),
        "",
    )
    assert run_line, "安装向导缺少 [Run] 主程序启动项"
    lowered = run_line.lower()
    assert 'filename: "{app}\\transcript-lens.exe"' in lowered
    assert "postinstall" in lowered
    assert "skipifsilent" in lowered
    assert "shellexec" in lowered


def test_installer_legacy_per_user_migration_and_cross_account_guard():
    text = _read_bom_text(INSTALLER_SCRIPT)
    # 同账户旧每用户安装：先以原用户非提权身份卸载旧版；全用户旧版才允许管理员上下文卸载
    assert "IsLegacyPerUserLocation(TargetDir)" in text
    legacy_pos = text.index("if IsLegacyPerUserLocation(TargetDir) then")
    original_pos = text.index("ExecAsOriginalUser(UninstExe", legacy_pos)
    elevated_pos = text.index("Exec(UninstExe", legacy_pos)
    assert original_pos < elevated_pos
    assert "绝不回退提权" in text
    assert "旧版本卸载程序" in text

    # 跨账户提权检测与明确提示（原登录用户 != 提权管理员）
    assert "ProbeOriginalUser" in text
    assert "切回原登录用户账户" in text
    assert "HasDefaultInstallFiles" in text
    assert "GetMachineInstallDir" in text
    assert "GetLegacyPerUserDir" in text
    # 探针必须由实际拉起的可信子进程核验自身令牌并以退出码返回结论：
    # Win32 令牌 API（用户 SID、TokenElevation、TokenIntegrityLevel Medium），
    # 不得依赖环境变量或 shell 输出，也不得做全系统进程快照匹配或终止其他进程。
    assert "OpenProcessToken@advapi32.dll" in text
    assert "GetTokenInformation@advapi32.dll" in text
    assert "TokenUserClass = 1" in text
    assert "TokenElevationClass = 20" in text
    assert "ProbeExitOk = 37" in text
    assert "ProbeExitOk = 0" not in text
    assert "ProbeExitCrossAccount = 11" in text
    assert "ProbeExitUnverified = 22" in text
    assert "ProbeProcessName" not in text
    assert "waitfor.exe" not in text.lower()
    assert "TerminateNewProcesses" not in text
    assert "TerminateProcess" not in text
    assert "EqualSid@advapi32.dll" not in text
    assert "%USERNAME%" not in text
    assert "whoami" not in text
    assert "tasklist" not in text
    assert "{cmd}" not in text
    assert "按同账户处理" not in text
    assert "ProbeOriginalUser() <> 0" in text
    assert "无法确认原登录用户处于非提权状态" in text

    helper_start = text.index("function ProbeHelperSource(): String;")
    helper_end = text.index("function BuildProbeCommand", helper_start)
    helper_block = text[helper_start:helper_end]
    assert "OpenProcessToken" in helper_block
    assert "GetTokenInformation" in helper_block
    assert "ConvertSidToStringSidW" in helper_block
    assert "TokenIntegrityLevelClass = 25" in helper_block
    assert "IntegrityMediumRid = 8192" in helper_block
    assert "Marshal.ReadInt32(elevBuf) != 0" in helper_block
    assert "rid != IntegrityMediumRid" in helper_block
    assert "private const int ProbeExitOk = 37" in helper_block
    assert "private const int ProbeExitCrossAccount = 11" in helper_block
    assert "private const int ProbeExitUnverified = 22" in helper_block
    assert "return ProbeExitOk;" in helper_block
    assert "return ProbeExitCrossAccount;" in helper_block
    assert "return ProbeExitUnverified;" in helper_block
    assert "return 0;" not in helper_block
    assert "StringComparison.OrdinalIgnoreCase" in helper_block

    command_start = text.index("function BuildProbeCommand")
    command_end = text.index("function ProbeOriginalUser", command_start)
    command_block = text[command_start:command_end]
    assert "$ErrorActionPreference = ''Stop''" in command_block
    assert "try { $src = '''" in command_block
    assert "Add-Type -TypeDefinition $src -Language CSharp;" in command_block
    assert "if ($null -eq $c)" in command_block
    assert "$n = [int]$c;" in command_block
    assert "IntToStr(ProbeExitOk)" in command_block
    assert "IntToStr(ProbeExitCrossAccount)" in command_block
    assert "IntToStr(ProbeExitUnverified)" in command_block
    assert "catch { exit ' + IntToStr(ProbeExitUnverified) + ' }" in command_block

    probe_start = text.index("function ProbeOriginalUser(): Integer;")
    probe_end = text.index("function StripLeadingV", probe_start)
    probe_block = text[probe_start:probe_end]
    assert "ReadCurrentUserToken(CurrentSidText, IsElevated)" in probe_block
    assert "ExpandConstant('{sys}\\WindowsPowerShell\\v1.0\\powershell.exe')" in probe_block
    assert "BuildProbeCommand(CurrentSidText)" in probe_block
    assert "ExecAsOriginalUser(PowerShellExe, ProbeCommand, '', SW_HIDE, ewWaitUntilTerminated, ResultCode)" in probe_block
    assert "EvaluateProbeExitCode(ResultCode)" in probe_block
    # 探针路径不得选择或终止任何其他进程（并发同名进程不受影响）
    for forbidden in (
        "CreateToolhelp32Snapshot",
        "Process32First",
        "OpenProcess(",
        "TerminateProcess",
        "CollectProcessIds",
        "ProcessIdInList",
        "BeforeList",
        "AfterList",
    ):
        assert forbidden not in probe_block
    assert "Result := 2;" in probe_block

    # 退出码判定只接受 37 -> 0；11 -> 1；其他（含默认 0/22/异常）一律 -> 2
    eval_start = text.index("function EvaluateProbeExitCode")
    eval_end = text.index("function ProbeHelperSource", eval_start)
    eval_block = text[eval_start:eval_end]
    assert "ProbeExitCode = ProbeExitOk" in eval_block
    assert "Result := 0;" in eval_block
    assert "ProbeExitCode = ProbeExitCrossAccount" in eval_block
    assert "Result := 1;" in eval_block
    assert "Result := 2;" in eval_block
    assert "ProbeExitUnverified" in eval_block
    assert "ProbeExitCode = 0" not in eval_block
    # 执行旧每用户卸载器前必须重新确认非提权令牌，失败即中止
    probe_block = text.index("ProbeOriginalUser() <> 0")
    legacy_block = text.index("if IsLegacyPerUserLocation(TargetDir) then")
    assert legacy_block < probe_block
    assert probe_block < text.index("ExecAsOriginalUser(UninstExe", legacy_block)
    # 新安装不再向每用户目录写快捷方式（旧版迁移由原用户卸载器清理）
    assert "{userprograms}" not in text
    assert "{userdesktop}" not in text


def test_installer_old_app_check_uses_direct_process_snapshot_without_shell():
    text = _read_bom_text(INSTALLER_SCRIPT)
    start = text.index("function IsOldAppRunning(var Running: Boolean): Boolean;")
    end = text.index("function HasPendingFileRenameForDir", start)
    block = text[start:end]
    # 直接枚举进程快照，不经 cmd/shell、不触发 AutoRun、不依赖 PATH 子命令
    assert "CollectProcessIds(OldAppProcessName, List)" in block
    assert "CreateToolhelp32Snapshot" in text
    assert "Exec(" not in block
    assert "{cmd}" not in block
    assert "tasklist" not in block
    assert "find " not in block.lower()
    # 枚举失败必须传播为 False（未知状态），不能当成成功空列表或仍在运行重试
    assert "Running := True;" in block
    assert "Result := False;" in block
    assert "Running := List.Count > 0;" in block
    assert "Result := True;" in block
    assert "按仍在运行处理" not in block

    collect_start = text.index("function CollectProcessIds")
    collect_end = text.index("function SidToString", collect_start)
    collect_block = text[collect_start:collect_end]
    assert "GetLastErrorValue()" in collect_block
    assert "ERROR_NO_MORE_FILES" in collect_block
    assert "Process32First 失败" in collect_block
    assert "Process32Next 失败，进程枚举不完整" in collect_block
    assert "Result := False;" in collect_block
    # Process32First 首次读不到条目（含 ERROR_NO_MORE_FILES）必须中止，只有 Process32Next 正常结束可接受
    first_fail_pos = collect_block.index("if not Process32First(Snapshot, Entry) then")
    first_fail_else = collect_block.index("else", first_fail_pos)
    first_fail_branch = collect_block[first_fail_pos:first_fail_else]
    assert "Result := True;" not in first_fail_branch
    assert "Process32First 失败" in first_fail_branch
    next_pos = collect_block.index("if not Process32Next(Snapshot, Entry) then", first_fail_pos)
    next_branch = collect_block[next_pos:next_pos + 700]
    assert "LastError = ERROR_NO_MORE_FILES" in next_branch
    assert "Done := True" in next_branch

    # 调用方在枚举失败时直接中止安装（静默模式不弹窗），未知状态绝不按已退出继续
    step_start = text.index("procedure CurStepChanged")
    step_block = text[step_start:]
    guard_pos = step_block.index("if not IsOldAppRunning(OldAppRunning) then")
    guard_segment = step_block[guard_pos:guard_pos + 700]
    assert "if not WizardSilent then" in guard_segment
    assert "无法完整枚举系统进程以确认旧版朝夕工作台是否正在运行" in guard_segment
    assert "Abort;" in guard_segment
    # 运行中重试循环在用户取消/中止后退出，不会无限空转
    retry_segment = step_block[guard_pos:guard_pos + 1400]
    assert "MB_RETRYCANCEL" in retry_segment
    assert "Abort;" in retry_segment
    assert "until not OldAppRunning;" in retry_segment


def test_installer_rejects_dir_override_and_requires_fixed_protected_target():
    text = _read_bom_text(INSTALLER_SCRIPT)
    assert "function ValidateInstallTarget(var ActualDir: String): Boolean;" in text
    assert "CompareText(ActualDir, GetMachineInstallDir()) = 0" in text
    assert "不支持使用 /DIR 或其它方式修改安装目录" in text
    # PrepareToInstall（{app} 已初始化）与写盘前（ssInstall）都必须校验固定受保护目标
    prepare_fn = text.index("function PrepareToInstall(var NeedsRestart: Boolean): String;")
    init_fn = text.index("function InitializeSetup(): Boolean;")
    step_fn = text.index("procedure CurStepChanged(CurStep: TSetupStep);")
    assert prepare_fn < init_fn < step_fn
    prepare_guard = text.index("if not ValidateInstallTarget(ActualDir) then", prepare_fn)
    assert prepare_guard < init_fn
    assert "不支持使用 /DIR 或其它方式修改安装目录" in text[prepare_guard:init_fn]
    # {app} 在 InitializeSetup 阶段不能展开，绝不在此阶段调用校验
    assert "ValidateInstallTarget" not in text[init_fn:step_fn]
    step_guard = text.index("if not ValidateInstallTarget(ActualDir) then", step_fn)
    assert "CurStep = ssInstall" in text[step_guard - 180:step_guard]
    # ssInstall 的目录校验必须在旧版卸载/写盘之前
    remove_previous_pos = text.index("if (CurStep = ssInstall) and RemovePrevious then")
    assert step_guard < remove_previous_pos


def test_installer_keeps_user_data_directory_untouched():
    text = _read_bom_text(INSTALLER_SCRIPT)
    # 成绩与登录数据位于 %LOCALAPPDATA%\SGMS，安装向导不得触碰
    assert "SGMS" not in text


def _extract_probe_helper_source(text: str) -> str:
    start = text.index("function ProbeHelperSource(): String;")
    end = text.index("function BuildProbeCommand", start)
    block = text[start:end]
    pieces = re.findall(r"'((?:[^']|'')*)'", block)
    assert pieces, "未能从安装脚本提取令牌探针源码"
    return "".join(piece.replace("''", "'") for piece in pieces)


def _current_token_identity() -> tuple[str, bool, int]:
    from ctypes import wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.GetTokenInformation.restype = wintypes.BOOL
    advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL

    token = wintypes.HANDLE()
    assert advapi32.OpenProcessToken(
        kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)
    ), f"OpenProcessToken 失败：{ctypes.get_last_error()}"
    try:
        def token_info(info_class: int) -> ctypes.Array:
            size = wintypes.DWORD(0)
            advapi32.GetTokenInformation(token, info_class, None, 0, ctypes.byref(size))
            assert size.value > 0, f"GetTokenInformation({info_class}) 大小查询失败"
            buf = ctypes.create_string_buffer(size.value)
            ret = wintypes.DWORD(0)
            assert advapi32.GetTokenInformation(
                token, info_class, buf, size.value, ctypes.byref(ret)
            ), f"GetTokenInformation({info_class}) 失败：{ctypes.get_last_error()}"
            return buf

        user_buf = token_info(1)
        sid_ptr = ctypes.cast(user_buf, ctypes.POINTER(ctypes.c_void_p))[0]
        sid_text = ctypes.c_void_p()
        assert advapi32.ConvertSidToStringSidW(sid_ptr, ctypes.byref(sid_text))
        try:
            sid = ctypes.wstring_at(sid_text.value)
        finally:
            kernel32.LocalFree(sid_text)

        elev_buf = token_info(20)
        elevated = ctypes.cast(elev_buf, ctypes.POINTER(wintypes.DWORD))[0] != 0

        int_buf = token_info(25)
        int_sid_ptr = ctypes.cast(int_buf, ctypes.POINTER(ctypes.c_void_p))[0]
        count = ctypes.string_at(int_sid_ptr, 2)[1]
        assert 1 <= count <= 15
        rid = ctypes.c_int32.from_address(int_sid_ptr + 8 + 4 * (count - 1)).value & 0xFFFFFFFF
        return sid, elevated, rid
    finally:
        kernel32.CloseHandle(token)


def _powershell_probe_path() -> Path:
    ps = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / (
        "WindowsPowerShell/v1.0/powershell.exe"
    )
    assert ps.is_file(), f"找不到 Windows PowerShell：{ps}"
    return ps


def _run_token_probe(source: str, expected_sid: str) -> int:
    ps = _powershell_probe_path()
    command = (
        '-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command '
        '"& { $ErrorActionPreference = \'Stop\'; try { $src = \'' + source + '\'; '
        'Add-Type -TypeDefinition $src -Language CSharp; '
        '$c = [TlTokenProbe]::Check(\'' + expected_sid + '\'); '
        'if ($null -eq $c) { exit 22; }; $n = [int]$c; '
        'if (($n -ne 37) -and ($n -ne 11) -and ($n -ne 22)) { exit 22; }; '
        'exit $n } catch { exit 22 } }"'
    )
    completed = subprocess.run(
        f'"{ps}" {command}',
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=60,
    )
    return completed.returncode


@pytest.mark.skipif(os.name != "nt", reason="Windows 令牌探针行为测试")
def test_installer_token_probe_helper_verifies_own_token_by_exit_code():
    text = _read_bom_text(INSTALLER_SCRIPT)
    raw_source = _extract_probe_helper_source(text)
    assert 'DllImport(\\"advapi32.dll\\"' in raw_source
    assert "TokenIntegrityLevelClass = 25" in raw_source
    assert "IntegrityMediumRid = 8192" in raw_source

    sid, elevated, rid = _current_token_identity()
    expected_same_account = 37 if (not elevated and rid == 0x2000) else 22
    assert _run_token_probe(raw_source, sid) == expected_same_account
    # 跨账户场景：探针自身令牌 SID 与期望 SID 不一致时固定返回 11
    assert _run_token_probe(raw_source, "S-1-5-21-0-0-0-1000") == 11
    # 非法期望 SID 时探针仍返回 SID 不一致，不因提权状态掩盖跨账户判定
    assert _run_token_probe(raw_source, "S-1-5-0") == 11


@pytest.mark.skipif(os.name != "nt", reason="Windows 令牌探针失败拒绝行为测试")
def test_installer_token_probe_wrapper_rejects_compile_call_and_default_zero_failures():
    text = _read_bom_text(INSTALLER_SCRIPT)
    raw_source = _extract_probe_helper_source(text)
    sid, _, _ = _current_token_identity()

    # Add-Type 编译失败：终止错误被捕获后返回 22，绝不回落为默认 0
    broken_compile = raw_source.replace(
        "public static class TlTokenProbe {",
        "public static class TlTokenProbe {{",
        1,
    )
    assert broken_compile != raw_source
    assert _run_token_probe(broken_compile, sid) == 22

    # 编译成功但类型调用失败（类型不存在）：捕获后返回 22
    missing_type = raw_source.replace(
        "public static class TlTokenProbe {",
        "public static class TlTokenProbeRenamed {",
        1,
    )
    assert missing_type != raw_source
    assert _run_token_probe(missing_type, sid) == 22

    # 探针返回默认 0 或未定义返回码：包装脚本必须拒绝并返回 22
    default_zero = raw_source.replace("return ProbeExitOk;", "return 0;", 1)
    assert "return 0;" in default_zero
    assert _run_token_probe(default_zero, sid) == 22

    unknown_code = raw_source.replace("return ProbeExitOk;", "return 99;", 1)
    assert "return 99;" in unknown_code
    assert _run_token_probe(unknown_code, sid) == 22
