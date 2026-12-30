[Setup]
AppId={{ED219424-1E91-48F3-80AA-973CF7EFCCF0}
AppName=朝夕工作台
AppVersion={#AppVersion}
AppPublisher=朝夕工作台
AppPublisherURL=https://github.com/wuhaotian-door/transcript-lens
DefaultDirName={autopf}\朝夕工作台
DefaultGroupName=朝夕工作台
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableWelcomePage=no
PrivilegesRequired=admin
CreateUninstallRegKey=yes
MinVersion=10.0
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#ReleaseDir}
OutputBaseFilename=朝夕工作台-{#AppVersion}-安装向导
SetupIconFile={#AppIcon}
WizardImageFile={#WizardBrand}
WizardSmallImageFile={#WizardSmallBrand}
WizardImageStretch=no
WizardImageBackColor=$3B2610
UninstallDisplayIcon={app}\ZhaoxiWorkbench-brand.ico
WizardStyle=modern
Compression=lzma2/fast
SolidCompression=yes
CloseApplications=yes
CloseApplicationsFilter=transcript-lens.exe
RestartApplications=no
; 安装目录固定为全用户受保护目录，不继承旧版每用户路径
UsePreviousAppDir=no
UsePreviousTasks=yes

[Languages]
#ifdef ChineseLanguageFile
Name: "zh"; MessagesFile: "{#ChineseLanguageFile}"
#else
Name: "en"; MessagesFile: "compiler:Default.isl"
#endif

[CustomMessages]
#ifdef ChineseLanguageFile
zh.ShellIntegration=添加开始菜单快捷方式
zh.OpenAfterSetup=点击「完成」退出安装向导。之后可打开下方的程序，或使用安装时添加的开始菜单快捷方式。
#else
en.ShellIntegration=Add a Start menu shortcut
en.OpenAfterSetup=Click Finish to close Setup. Then open the program below, or use the Start menu shortcut if you added one.
#endif

[Files]
Source: "{#AppIcon}"; DestDir: "{app}"; DestName: "ZhaoxiWorkbench-brand.ico"; Flags: ignoreversion
Source: "{#AppDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#LicenseFile}"; DestDir: "{app}"; Flags: ignoreversion

[Tasks]
Name: "shell"; Description: "{cm:ShellIntegration}"; Flags: unchecked
Name: "shell\desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked dontinheritcheck

[Icons]
Name: "{commonprograms}\朝夕工作台"; Filename: "{app}\transcript-lens.exe"; WorkingDir: "{app}"; IconFilename: "{app}\ZhaoxiWorkbench-brand.ico"; Tasks: shell
Name: "{commondesktop}\朝夕工作台"; Filename: "{app}\transcript-lens.exe"; WorkingDir: "{app}"; IconFilename: "{app}\ZhaoxiWorkbench-brand.ico"; Tasks: shell\desktopicon

[Run]
; 主程序内嵌 requireAdministrator 清单：必须用 shellexec 交给 Shell 拉起（可正常弹 UAC），
; 直接 CreateProcess 会报 WinError 740。
Filename: "{app}\transcript-lens.exe"; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,朝夕工作台}"; Flags: nowait postinstall skipifsilent shellexec

[Code]
procedure NotifyShellItem(EventId: LongWord; Flags: LongWord; Path: String; Reserved: LongWord);
  external 'SHChangeNotify@shell32.dll stdcall';

const
  UninstallKeyName = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{ED219424-1E91-48F3-80AA-973CF7EFCCF0}_is1';
  SessionManagerKey = 'SYSTEM\CurrentControlSet\Control\Session Manager';
  UninstallWaitStepMs = 250;
  UninstallWaitMaxSteps = 120; { 最多等待 30 秒完成二阶段卸载清理 }

const
  TH32CS_SNAPPROCESS = $00000002;
  ERROR_NO_MORE_FILES = 18;
  TOKEN_QUERY = $00000008;
  TokenUserClass = 1;
  TokenElevationClass = 20;
  ProcessEntrySize = 296;
  OldAppProcessName = 'transcript-lens.exe';
  { 原登录用户令牌探针（独立可信进程）退出码：37（专用非零成功码）通过；11 跨账户；22 无法确认。
    任何默认 0、缺失或异常退出码均视为无法确认并中止安装。 }
  ProbeExitOk = 37;
  ProbeExitCrossAccount = 11;
  ProbeExitUnverified = 22;

type
  { 32 位 Inno Setup 运行时下的 Win32 PROCESSENTRY32A 结构布局 }
  TProcessEntry32 = record
    dwSize: LongWord;
    cntUsage: LongWord;
    th32ProcessID: LongWord;
    th32DefaultHeapID: LongWord;
    th32ModuleID: LongWord;
    cntThreads: LongWord;
    th32ParentProcessID: LongWord;
    pcPriClassBase: LongInt;
    dwFlags: LongWord;
    szExeFile: array[0..259] of AnsiChar;
  end;
  TTokenSidBuffer = record
    Sid: LongWord;
    Attributes: LongWord;
    Data: array[0..255] of Byte;
  end;
  TElevationBuffer = record
    TokenIsElevated: LongWord;
  end;
  TProcessIdList = record
    Items: array[0..255] of LongWord;
    Count: Integer;
  end;

function CreateToolhelp32Snapshot(Flags, ProcessId: LongWord): LongWord;
  external 'CreateToolhelp32Snapshot@kernel32.dll stdcall';
function Process32First(Snapshot: LongWord; var Entry: TProcessEntry32): BOOL;
  external 'Process32First@kernel32.dll stdcall';
function Process32Next(Snapshot: LongWord; var Entry: TProcessEntry32): BOOL;
  external 'Process32Next@kernel32.dll stdcall';
function GetLastErrorValue(): LongWord;
  external 'GetLastError@kernel32.dll stdcall';
function OpenProcessToken(ProcessHandle, DesiredAccess: LongWord; var TokenHandle: LongWord): BOOL;
  external 'OpenProcessToken@advapi32.dll stdcall';
function GetCurrentProcessHandle(): LongWord;
  external 'GetCurrentProcess@kernel32.dll stdcall';
function CloseProcessHandle(ObjectHandle: LongWord): BOOL;
  external 'CloseHandle@kernel32.dll stdcall';
function ReadProcessMemoryValue(ProcessHandle, BaseAddress: LongWord; var Buffer: LongWord; Size: LongWord; var BytesRead: LongWord): BOOL;
  external 'ReadProcessMemory@kernel32.dll stdcall';
function GetTokenInformationSid(TokenHandle: LongWord; InfoClass: LongWord; var Buffer: TTokenSidBuffer; BufferLen: LongWord; var ReturnLen: LongWord): BOOL;
  external 'GetTokenInformation@advapi32.dll stdcall';
function GetTokenInformationElev(TokenHandle: LongWord; InfoClass: LongWord; var Buffer: TElevationBuffer; BufferLen: LongWord; var ReturnLen: LongWord): BOOL;
  external 'GetTokenInformation@advapi32.dll stdcall';

var
  PreviousFound: Boolean;
  PreviousFromRegistry: Boolean;
  PreviousRootKey: Integer;
  PreviousVersion: String;
  PreviousLocation: String;
  PreviousUninstallCmd: String;
  PreviousDisplayName: String;
  PreviousPublisher: String;
  RemovePrevious: Boolean;

function VersionLabel(): String;
begin
  if PreviousVersion = '' then
    Result := '版本未知'
  else
    Result := 'v' + PreviousVersion;
end;

function NormalizeDirPath(const Path: String): String;
begin
  Result := RemoveBackslashUnlessRoot(Trim(RemoveQuotes(Path)));
end;

function GetMachineInstallDir(): String;
begin
  Result := NormalizeDirPath(ExpandConstant('{autopf}\朝夕工作台'));
end;

function GetLegacyPerUserDir(): String;
begin
  Result := NormalizeDirPath(ExpandConstant('{localappdata}\Programs\Transcript Lens'));
end;

{ 即使 DisableDirPage=yes 隐藏了目录页，Inno Setup 仍接受命令行 /DIR= 覆盖 app 目录。
  这里校验实际安装目标必须严格等于固定受保护的全用户安装目录。 }
function ValidateInstallTarget(var ActualDir: String): Boolean;
begin
  ActualDir := NormalizeDirPath(ExpandConstant('{app}'));
  Result := (ActualDir <> '') and (CompareText(ActualDir, GetMachineInstallDir()) = 0);
end;

function HasDefaultInstallFiles(const Dir: String): Boolean;
begin
  Result := (Dir <> '') and
            FileExists(AddBackslash(Dir) + 'transcript-lens.exe') and
            FileExists(AddBackslash(Dir) + 'unins000.exe') and
            FileExists(AddBackslash(Dir) + 'unins000.dat');
end;

function IsLegacyPerUserLocation(const Dir: String): Boolean;
var
  NormDir: String;
begin
  NormDir := NormalizeDirPath(Dir);
  Result := (NormDir <> '') and (CompareText(NormDir, GetMachineInstallDir()) <> 0);
end;

function ProcessEntryName(const Entry: TProcessEntry32): String;
var
  Index: Integer;
  Raw: AnsiString;
begin
  Raw := '';
  Index := 0;
  while (Index < 260) and (Entry.szExeFile[Index] <> #0) do
  begin
    Raw := Raw + Entry.szExeFile[Index];
    Index := Index + 1;
  end;
  Result := String(Raw);
end;

function CollectProcessIds(const TargetExe: String; var List: TProcessIdList): Boolean;
var
  Snapshot: LongWord;
  Entry: TProcessEntry32;
  LastError: LongWord;
  Done: Boolean;
begin
  Result := False;
  List.Count := 0;
  Snapshot := CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
  if Snapshot = $FFFFFFFF then
  begin
    LastError := GetLastErrorValue();
    Log('进程快照创建失败，无法枚举 ' + TargetExe + '（错误 ' + IntToStr(LastError) + '）。');
    Exit;
  end;
  try
    Entry.dwSize := ProcessEntrySize;
    if not Process32First(Snapshot, Entry) then
    begin
      { 首次读不到条目（包括 ERROR_NO_MORE_FILES）可能表示快照无进程信息，一律视为枚举失败。
        只有 Process32Next 返回 FALSE 且错误为 ERROR_NO_MORE_FILES 才表示正常结束。 }
      LastError := GetLastErrorValue();
      Log('Process32First 失败，无法枚举 ' + TargetExe + '（错误 ' + IntToStr(LastError) + '）。');
    end
    else
    begin
      Result := True;
      Done := False;
      while not Done do
      begin
        if CompareText(ProcessEntryName(Entry), TargetExe) = 0 then
        begin
          if List.Count < 256 then
          begin
            List.Items[List.Count] := Entry.th32ProcessID;
            List.Count := List.Count + 1;
          end
          else
          begin
            Log('匹配进程数量超过上限，无法完整枚举 ' + TargetExe + '。');
            Result := False;
            Done := True;
          end;
        end;
        if not Done then
        begin
          Entry.dwSize := ProcessEntrySize;
          if not Process32Next(Snapshot, Entry) then
          begin
            LastError := GetLastErrorValue();
            if LastError = ERROR_NO_MORE_FILES then
              Done := True
            else
            begin
              Log('Process32Next 失败，进程枚举不完整 ' + TargetExe + '（错误 ' + IntToStr(LastError) + '）。');
              Result := False;
              Done := True;
            end;
          end;
        end;
      end;
    end;
  finally
    CloseProcessHandle(Snapshot);
  end;
end;

function SidToString(SidValue: LongWord): String;
var
  Head1, Head2, SubAuth, BytesRead: LongWord;
  Revision, SubCount, Index, Authority: LongWord;
begin
  Result := '';
  if not ReadProcessMemoryValue(GetCurrentProcessHandle(), SidValue, Head1, 4, BytesRead) then
    Exit;
  if BytesRead <> 4 then
    Exit;
  if not ReadProcessMemoryValue(GetCurrentProcessHandle(), SidValue + 4, Head2, 4, BytesRead) then
    Exit;
  if BytesRead <> 4 then
    Exit;
  Revision := Head1 and $FF;
  SubCount := (Head1 shr 8) and $FF;
  if (Revision <> 1) or (SubCount > 15) then
  begin
    Log('当前用户 SID 结构无效。');
    Exit;
  end;
  if ((Head1 shr 16) and $FFFF) <> 0 then
  begin
    Log('当前用户 SID 授权机构超出支持范围。');
    Exit;
  end;
  { IdentifierAuthority 为 6 字节大端：低 32 位由 Head2 的 4 个字节反序还原 }
  Authority := ((Head2 and $FF) shl 24) or (((Head2 shr 8) and $FF) shl 16) or
               (((Head2 shr 16) and $FF) shl 8) or ((Head2 shr 24) and $FF);
  Result := 'S-' + IntToStr(Revision) + '-' + IntToStr(Authority);
  for Index := 0 to SubCount - 1 do
  begin
    if not ReadProcessMemoryValue(GetCurrentProcessHandle(), SidValue + 8 + 4 * Index,
                                  SubAuth, 4, BytesRead) then
    begin
      Result := '';
      Exit;
    end;
    if BytesRead <> 4 then
    begin
      Result := '';
      Exit;
    end;
    Result := Result + '-' + IntToStr(SubAuth);
  end;
end;

{ 读取当前（提权）安装进程令牌的用户 SID 字符串与提升状态。
  只用于确认安装进程已提权，并作为原登录用户探针的期望账户 SID。 }
function ReadCurrentUserToken(var SidText: String; var IsElevated: Boolean): Boolean;
var
  TokenHandle: LongWord;
  UserSid: TTokenSidBuffer;
  Elevation: TElevationBuffer;
  ReturnLen: LongWord;
  Ok: Boolean;
begin
  Result := False;
  SidText := '';
  IsElevated := False;
  TokenHandle := 0;
  if not OpenProcessToken(GetCurrentProcessHandle(), TOKEN_QUERY, TokenHandle) then
  begin
    Log('打开当前安装进程令牌失败。');
    Exit;
  end;
  try
    Ok := True;
    if not GetTokenInformationSid(TokenHandle, TokenUserClass, UserSid, 264, ReturnLen) then
    begin
      Log('GetTokenInformation(TokenUser) 失败。');
      Ok := False;
    end;
    if Ok then
    begin
      if not GetTokenInformationElev(TokenHandle, TokenElevationClass, Elevation, 4, ReturnLen) then
      begin
        Log('GetTokenInformation(TokenElevation) 失败。');
        Ok := False;
      end;
    end;
    if Ok then
    begin
      SidText := SidToString(UserSid.Sid);
      if SidText = '' then
      begin
        Log('无法将当前安装进程用户 SID 转为字符串。');
        Ok := False;
      end
      else
      begin
        IsElevated := Elevation.TokenIsElevated <> 0;
        Result := True;
      end;
    end;
  finally
    CloseProcessHandle(TokenHandle);
  end;
end;

{ 退出码映射：
  37 (ProbeExitOk) = 探针完成全部校验且为同账户未提权（TokenIsElevated=0、完整性级别 Medium 0x2000）；
  11 (ProbeExitCrossAccount) = 用户 SID 与当前提权账户不一致（跨账户提权）；
  其他（含默认 0、22、缺失与异常退出码）一律视为无法确认原登录用户为非提权。 }
function EvaluateProbeExitCode(ProbeExitCode: Integer): Integer;
begin
  if ProbeExitCode = ProbeExitOk then
  begin
    Result := 0;
  end
  else if ProbeExitCode = ProbeExitCrossAccount then
  begin
    Log('原登录用户令牌用户 SID 与当前提权账户不一致（跨账户提权）。');
    Result := 1;
  end
  else
  begin
    if ProbeExitCode = ProbeExitUnverified then
      Log('原登录用户令牌探针返回无法确认（编译/载入/类型调用失败、仍提权或完整性级别不是 Medium）。')
    else
      Log('原登录用户令牌探针异常退出（退出码 ' + IntToStr(ProbeExitCode) + '），无法确认令牌状态。');
    Result := 2;
  end;
end;

{ 可信探针源码：在 PowerShell 进程中通过 Win32 令牌 API 直接核验该进程自身令牌：
  用户 SID（ConvertSidToStringSidW）须与传入的期望 SID 相同，TokenElevation 须为 0，
  TokenIntegrityLevel 的 RID 须为 Medium(8192/0x2000)。完成全部校验才返回专用非零成功码
  37；11 为跨账户；22 为无法确认；任何异常路径均不得返回成功码。
  DllImport 等 C# 字符串里的双引号用 \" 转义，以通过 Windows 命令行传递给 PowerShell。 }
function ProbeHelperSource(): String;
begin
  Result :=
    'using System; using System.Runtime.InteropServices; public static class TlTokenProbe { ' +
    'private const int TokenUserClass = 1; private const int TokenElevationClass = 20; ' +
    'private const int TokenIntegrityLevelClass = 25; private const int IntegrityMediumRid = 8192; ' +
    'private const int ProbeExitOk = 37; private const int ProbeExitCrossAccount = 11; ' +
    'private const int ProbeExitUnverified = 22; ' +
    '[DllImport(\"advapi32.dll\", SetLastError = true)] private static extern bool OpenProcessToken(IntPtr h, uint access, out IntPtr token); ' +
    '[DllImport(\"advapi32.dll\", SetLastError = true)] private static extern bool GetTokenInformation(IntPtr token, int infoClass, IntPtr buffer, int length, out int returnLength); ' +
    '[DllImport(\"advapi32.dll\", SetLastError = true)] private static extern bool ConvertSidToStringSidW(IntPtr sid, out IntPtr stringSid); ' +
    '[DllImport(\"kernel32.dll\")] private static extern IntPtr GetCurrentProcess(); ' +
    '[DllImport(\"kernel32.dll\")] private static extern IntPtr LocalFree(IntPtr h); ' +
    '[DllImport(\"kernel32.dll\")] private static extern bool CloseHandle(IntPtr h); ' +
    'public static int Check(string expectedSid) { ' +
    'IntPtr token = IntPtr.Zero; if (!OpenProcessToken(GetCurrentProcess(), 8, out token)) return ProbeExitUnverified; ' +
    'try { int len = 0; GetTokenInformation(token, TokenUserClass, IntPtr.Zero, 0, out len); if (len <= 0) return ProbeExitUnverified; ' +
    'IntPtr userBuf = Marshal.AllocHGlobal(len); try { ' +
    'if (!GetTokenInformation(token, TokenUserClass, userBuf, len, out len)) return ProbeExitUnverified; ' +
    'IntPtr sid = Marshal.ReadIntPtr(userBuf); IntPtr sidText = IntPtr.Zero; ' +
    'if (!ConvertSidToStringSidW(sid, out sidText)) return ProbeExitUnverified; string actual = null; ' +
    'try { actual = Marshal.PtrToStringUni(sidText); } finally { if (sidText != IntPtr.Zero) LocalFree(sidText); } ' +
    'if (actual == null) return ProbeExitUnverified; ' +
    'if (!string.Equals(actual, expectedSid, StringComparison.OrdinalIgnoreCase)) return ProbeExitCrossAccount; ' +
    '} finally { Marshal.FreeHGlobal(userBuf); } ' +
    'IntPtr elevBuf = Marshal.AllocHGlobal(4); try { ' +
    'if (!GetTokenInformation(token, TokenElevationClass, elevBuf, 4, out len)) return ProbeExitUnverified; ' +
    'if (Marshal.ReadInt32(elevBuf) != 0) return ProbeExitUnverified; } finally { Marshal.FreeHGlobal(elevBuf); } ' +
    'GetTokenInformation(token, TokenIntegrityLevelClass, IntPtr.Zero, 0, out len); if (len <= 0) return ProbeExitUnverified; ' +
    'IntPtr intBuf = Marshal.AllocHGlobal(len); try { ' +
    'if (!GetTokenInformation(token, TokenIntegrityLevelClass, intBuf, len, out len)) return ProbeExitUnverified; ' +
    'IntPtr intSid = Marshal.ReadIntPtr(intBuf); int count = Marshal.ReadByte(intSid, 1); ' +
    'if (count < 1 || count > 15) return ProbeExitUnverified; ' +
    'int rid = Marshal.ReadInt32(intSid, 8 + 4 * (count - 1)); if (rid != IntegrityMediumRid) return ProbeExitUnverified; ' +
    '} finally { Marshal.FreeHGlobal(intBuf); } return ProbeExitOk; ' +
    '} catch { return ProbeExitUnverified; } finally { CloseHandle(token); } } }';
end;

{ PowerShell 侧严格失败处理：任何编译/载入/类型调用/空值/未知返回码错误一律退出 22，
  只有探针明确返回 37/11/22 才透传退出码；普通错误默认退出码 0 与缺失值绝不会被当作成功。 }
function BuildProbeCommand(const ExpectedSid: String): String;
begin
  Result := '-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command ' +
            '"& { $ErrorActionPreference = ''Stop''; try { $src = ''' + ProbeHelperSource() + '''; ' +
            'Add-Type -TypeDefinition $src -Language CSharp; ' +
            '$c = [TlTokenProbe]::Check(''' + ExpectedSid + '''); ' +
            'if ($null -eq $c) { exit ' + IntToStr(ProbeExitUnverified) + '; }; ' +
            '$n = [int]$c; ' +
            'if (($n -ne ' + IntToStr(ProbeExitOk) + ') -and ($n -ne ' + IntToStr(ProbeExitCrossAccount) +
            ') -and ($n -ne ' + IntToStr(ProbeExitUnverified) + ')) { exit ' + IntToStr(ProbeExitUnverified) + '; }; ' +
            'exit $n } catch { exit ' + IntToStr(ProbeExitUnverified) + ' } }"';
end;

{ 探测原登录用户令牌状态。返回：
  0 = 同账户（用户 SID 相等）且确认为未提权（TokenElevated=0 且完整性级别 Medium 0x2000），
      即探针明确返回专用非零成功码 37；
  1 = 原登录用户 SID 与当前提权账户不一致（UAC 中输入了其他管理员凭据），探针返回 11；
  2 = 无法确认原登录用户为非提权（探针启动/核验失败、默认 0 或异常退出码，或探针仍带提权令牌）。

  校验绑定到 ExecAsOriginalUser 实际拉起的独立可信探针：固定 System32 路径的
  Windows PowerShell（不经过 cmd/shell，禁用配置文件），由探针进程核验自身令牌后以
  退出码返回结论，安装向导同步等待并读取该退出码；不做全系统进程快照匹配，也不终止
  任何其他进程（并发同名进程不受影响）。只有返回 0（探针明确返回专用成功码 37）才允许继续，
  1 和 2 一律中止安装。 }
function ProbeOriginalUser(): Integer;
var
  PowerShellExe, CurrentSidText, ProbeCommand: String;
  IsElevated: Boolean;
  ResultCode: Integer;
begin
  Result := 2;
  if not IsAdminInstallMode then
  begin
    Log('不是管理员安装模式，无法校验原登录用户令牌。');
    Exit;
  end;
  if not ReadCurrentUserToken(CurrentSidText, IsElevated) then
    Exit;
  if not IsElevated then
  begin
    Log('当前安装进程令牌未提权，无法校验原登录用户令牌。');
    Exit;
  end;

  PowerShellExe := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
  if not FileExists(PowerShellExe) then
  begin
    Log('找不到系统令牌校验程序：' + PowerShellExe);
    Exit;
  end;
  ProbeCommand := BuildProbeCommand(CurrentSidText);
  ResultCode := -1;
  if not ExecAsOriginalUser(PowerShellExe, ProbeCommand, '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
  begin
    Log('无法以原登录用户身份启动令牌校验程序。');
    Exit;
  end;
  Log('原登录用户令牌探针退出码：' + IntToStr(ResultCode));
  Result := EvaluateProbeExitCode(ResultCode);
end;

function StripLeadingV(const Ver: String): String;
begin
  Result := Trim(Ver);
  if (Length(Result) > 1) and ((Result[1] = 'v') or (Result[1] = 'V')) then
    Result := Copy(Result, 2, Length(Result) - 1);
end;

function CompareVersions(A, B: String): Integer;
var
  PA, PB, NA, NB: Integer;
begin
  A := StripLeadingV(A);
  B := StripLeadingV(B);
  Result := 0;
  while (A <> '') or (B <> '') do
  begin
    PA := Pos('.', A);
    if PA > 0 then
    begin
      NA := StrToIntDef(Copy(A, 1, PA - 1), 0);
      A := Copy(A, PA + 1, Length(A));
    end
    else
    begin
      NA := StrToIntDef(A, 0);
      A := '';
    end;
    PB := Pos('.', B);
    if PB > 0 then
    begin
      NB := StrToIntDef(Copy(B, 1, PB - 1), 0);
      B := Copy(B, PB + 1, Length(B));
    end
    else
    begin
      NB := StrToIntDef(B, 0);
      B := '';
    end;
    if NA < NB then
    begin
      Result := -1;
      Exit;
    end;
    if NA > NB then
    begin
      Result := 1;
      Exit;
    end;
  end;
end;

function ExtractExecutablePath(const CmdLine: String): String;
var
  S, LowerS: String;
  P: Integer;
begin
  S := Trim(CmdLine);
  Result := '';
  if S = '' then
    Exit;

  if S[1] = '"' then
  begin
    Delete(S, 1, 1);
    P := Pos('"', S);
    if P > 0 then
      Result := Trim(Copy(S, 1, P - 1))
    else
      Result := Trim(S);
    Exit;
  end;

  LowerS := LowerCase(S);
  P := Pos('.exe', LowerS);
  if P > 0 then
    Result := Trim(Copy(S, 1, P + 3))
  else
    Result := S;
end;

function IsKnownBrandText(const Text: String): Boolean;
var
  LowerText: String;
begin
  LowerText := LowerCase(Trim(Text));
  Result := (Pos('朝夕工作台', Text) > 0) or
            (Pos('成绩单透镜', Text) > 0) or
            (Pos('成绩透析镜', Text) > 0) or
            (Pos('transcript lens', LowerText) > 0) or
            (Pos('zhaoxi', LowerText) > 0);
end;

function IsPathInsideOrEqual(const CandidatePath, BaseDir: String): Boolean;
var
  NormCand, NormBase: String;
begin
  Result := False;
  NormCand := LowerCase(NormalizeDirPath(CandidatePath));
  NormBase := LowerCase(NormalizeDirPath(BaseDir));
  if (NormCand = '') or (NormBase = '') then
    Exit;
  if NormCand = NormBase then
  begin
    Result := True;
    Exit;
  end;
  NormBase := AddBackslash(NormBase);
  Result := Copy(NormCand, 1, Length(NormBase)) = NormBase;
end;

function TryReadInstallRecordFromRoot(RootKey: Integer): Boolean;
var
  Ver, Loc, Uninst, DispName, Pub: String;
begin
  Result := False;
  if not RegKeyExists(RootKey, UninstallKeyName) then
    Exit;

  Ver := '';
  Loc := '';
  Uninst := '';
  DispName := '';
  Pub := '';

  { 同源原子读取：所有字段均来自同一个注册表根与视图，禁止跨 HKCU/HKLM 混读回退。 }
  RegQueryStringValue(RootKey, UninstallKeyName, 'DisplayVersion', Ver);
  if not RegQueryStringValue(RootKey, UninstallKeyName, 'InstallLocation', Loc) then
    RegQueryStringValue(RootKey, UninstallKeyName, 'Inno Setup: App Path', Loc);
  if not RegQueryStringValue(RootKey, UninstallKeyName, 'UninstallString', Uninst) then
    RegQueryStringValue(RootKey, UninstallKeyName, 'QuietUninstallString', Uninst);
  RegQueryStringValue(RootKey, UninstallKeyName, 'DisplayName', DispName);
  RegQueryStringValue(RootKey, UninstallKeyName, 'Publisher', Pub);

  Ver := Trim(Ver);
  Loc := NormalizeDirPath(Loc);
  Uninst := Trim(Uninst);
  DispName := Trim(DispName);
  Pub := Trim(Pub);

  if (Ver = '') and (Loc = '') and (Uninst = '') then
    Exit;

  PreviousFound := True;
  PreviousFromRegistry := True;
  PreviousRootKey := RootKey;
  PreviousVersion := Ver;
  PreviousLocation := Loc;
  PreviousUninstallCmd := Uninst;
  PreviousDisplayName := DispName;
  PreviousPublisher := Pub;
  Result := True;
end;

function ReadPreviousInstall(): Boolean;
var
  DefaultLoc: String;
begin
  PreviousFound := False;
  PreviousFromRegistry := False;
  PreviousRootKey := 0;
  PreviousVersion := '';
  PreviousLocation := '';
  PreviousUninstallCmd := '';
  PreviousDisplayName := '';
  PreviousPublisher := '';

  if IsWin64 then
  begin
    if TryReadInstallRecordFromRoot(HKLM64) or
       TryReadInstallRecordFromRoot(HKLM32) or
       TryReadInstallRecordFromRoot(HKCU64) or
       TryReadInstallRecordFromRoot(HKCU32) then
    begin
      Result := True;
      Exit;
    end;
  end
  else
  begin
    if TryReadInstallRecordFromRoot(HKLM) or
       TryReadInstallRecordFromRoot(HKCU) then
    begin
      Result := True;
      Exit;
    end;
  end;

  { 默认目录回退不得仅凭 unins000.exe 存在即执行：必须同时确认主程序与卸载数据文件归属本软件。 }
  DefaultLoc := GetMachineInstallDir();
  if HasDefaultInstallFiles(DefaultLoc) then
  begin
    PreviousFound := True;
    PreviousFromRegistry := False;
    PreviousLocation := DefaultLoc;
    PreviousUninstallCmd := AddBackslash(DefaultLoc) + 'unins000.exe';
    Result := True;
    Exit;
  end;

  DefaultLoc := GetLegacyPerUserDir();
  if HasDefaultInstallFiles(DefaultLoc) then
  begin
    PreviousFound := True;
    PreviousFromRegistry := False;
    PreviousLocation := DefaultLoc;
    PreviousUninstallCmd := AddBackslash(DefaultLoc) + 'unins000.exe';
    Result := True;
    Exit;
  end;

  Result := False;
end;

function ResolveAndVerifyUninstaller(var UninstExe, TargetDir, Reason: String): Boolean;
var
  UninstDir, UninstFile, UninstDat: String;
  HasAppMarker, HasBrandMarker: Boolean;
begin
  Result := False;
  UninstExe := ExtractExecutablePath(PreviousUninstallCmd);
  TargetDir := PreviousLocation;
  Reason := '';

  if (UninstExe = '') or (not FileExists(UninstExe)) then
  begin
    Reason := '没有找到旧版本的卸载程序，无法先卸载旧版本。请手动卸载旧版本后重新运行本安装向导。';
    Exit;
  end;

  UninstDir := NormalizeDirPath(ExtractFileDir(UninstExe));
  UninstFile := LowerCase(ExtractFileName(UninstExe));
  if (Copy(UninstFile, 1, 5) <> 'unins') or
     (Copy(UninstFile, Length(UninstFile) - 3, 4) <> '.exe') then
  begin
    Reason := '检测到的卸载程序路径不符合本软件安装特征，为避免误操作已取消自动卸载。请先手动卸载旧版本后重试。';
    Exit;
  end;

  UninstDat := ChangeFileExt(UninstExe, '.dat');
  if not FileExists(UninstDat) then
  begin
    Reason := '旧版本卸载程序缺少配套数据文件，无法确认其归属。请先手动卸载旧版本后再重新运行本安装向导。';
    Exit;
  end;

  if TargetDir = '' then
    TargetDir := UninstDir
  else if CompareText(UninstDir, TargetDir) <> 0 then
  begin
    Reason := '旧版本注册表中的安装目录与卸载程序所在目录不一致，为避免误删其他程序已取消自动卸载。请先手动卸载旧版本后重试。';
    Exit;
  end;

  HasAppMarker := FileExists(AddBackslash(TargetDir) + 'transcript-lens.exe') or
                  FileExists(AddBackslash(TargetDir) + 'ZhaoxiWorkbench-brand.ico');

  if PreviousFromRegistry then
  begin
    HasBrandMarker := IsKnownBrandText(PreviousDisplayName) or IsKnownBrandText(PreviousPublisher);
    if (not HasAppMarker) and (not HasBrandMarker) then
    begin
      Reason := '无法确认旧版本卸载程序归属（缺少程序文件与品牌标识），已禁止自动卸载。请手动卸载旧版本后重试。';
      Exit;
    end;
  end
  else
  begin
    if not HasDefaultInstallFiles(TargetDir) then
    begin
      Reason := '未在注册表中找到旧版记录且无法确认默认目录归属，已禁止自动卸载。请手动卸载旧版本后重试。';
      Exit;
    end;
  end;

  Result := True;
end;

{ 直接枚举进程快照检查旧版程序是否在运行，不经过 cmd/shell，不触发 AutoRun，也不依赖 PATH。
  返回 False 表示枚举未能完整完成（此时调用方必须中止安装，不能把未知状态当作已退出）。 }
function IsOldAppRunning(var Running: Boolean): Boolean;
var
  List: TProcessIdList;
begin
  Running := True;
  Result := False;
  if not CollectProcessIds(OldAppProcessName, List) then
  begin
    Log('无法完整枚举进程快照确认旧版程序是否运行，按未知状态中止安装。');
    Exit;
  end;
  Running := List.Count > 0;
  Result := True;
end;

function HasPendingFileRenameForDir(const DirPath: String): Boolean;
var
  RawValue, Line, CleanLine: String;
  P: Integer;
  HasValue: Boolean;
begin
  Result := False;
  if NormalizeDirPath(DirPath) = '' then
    Exit;

  RawValue := '';
  if IsWin64 then
    HasValue := RegQueryMultiStringValue(HKLM64, SessionManagerKey, 'PendingFileRenameOperations', RawValue)
  else
    HasValue := RegQueryMultiStringValue(HKLM, SessionManagerKey, 'PendingFileRenameOperations', RawValue);

  if (not HasValue) or (RawValue = '') then
    Exit;

  while RawValue <> '' do
  begin
    P := Pos(#13#10, RawValue);
    if P > 0 then
    begin
      Line := Copy(RawValue, 1, P - 1);
      Delete(RawValue, 1, P + 1);
    end
    else
    begin
      Line := RawValue;
      RawValue := '';
    end;

    CleanLine := Trim(Line);
    if Copy(CleanLine, 1, 2) = '\!' then
      Delete(CleanLine, 1, 2);
    if Copy(CleanLine, 1, 4) = '\??\' then
      Delete(CleanLine, 1, 4);

    if (CleanLine <> '') and IsPathInsideOrEqual(CleanLine, DirPath) then
    begin
      Result := True;
      Exit;
    end;
  end;
end;

function WaitForUninstallCleanup(const UninstExe, TargetDir: String): Boolean;
var
  Step: Integer;
  MainExe: String;
  RegRemoved, FilesRemoved: Boolean;
begin
  MainExe := AddBackslash(TargetDir) + 'transcript-lens.exe';
  Result := False;

  for Step := 0 to UninstallWaitMaxSteps do
  begin
    if PreviousFromRegistry then
      RegRemoved := not RegKeyExists(PreviousRootKey, UninstallKeyName)
    else
      RegRemoved := True;

    FilesRemoved := (not FileExists(UninstExe)) and (not FileExists(MainExe));

    if RegRemoved and FilesRemoved then
    begin
      Result := True;
      Exit;
    end;

    if Step < UninstallWaitMaxSteps then
      Sleep(UninstallWaitStepMs);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ActualDir: String;
begin
  Result := '';
  // B1：安装目录固定为受保护的 {autopf}\朝夕工作台，拒绝 /DIR 等任何覆盖。
  // 注意 {app} 在 InitializeSetup 阶段尚未初始化，必须在 PrepareToInstall 校验。
  if not ValidateInstallTarget(ActualDir) then
  begin
    Result := '本安装向导只允许安装到固定受保护目录：' + GetMachineInstallDir() + #13#10 +
              '检测到的实际安装目录为：' + ActualDir + #13#10#13#10 +
              '不支持使用 /DIR 或其它方式修改安装目录，安装已中止。';
    Log('安装目标目录不在固定受保护目录内，安装中止：' + ActualDir);
  end;
end;

function InitializeSetup(): Boolean;
var
  Msg: String;
  Answer: Integer;
  IsDowngrade: Boolean;
  ProbeResult: Integer;
begin
  Result := True;
  RemovePrevious := False;

  // B1：若通过 UAC 输入了其他管理员账户凭据，原登录用户 != 提权管理员，
  // user* / localappdata 与旧版按用户安装都无法可靠归属，直接中止并给出明确指引。
  // 探针失败或无法确认非提权（例如安装向导由已提权进程启动）同样 fail-closed 中止。
  ProbeResult := ProbeOriginalUser();
  if ProbeResult = 1 then
  begin
    Msg := '检测到当前安装向导是通过其他管理员账户凭据提权的。' + #13#10#13#10 +
           '为避免把旧版按用户安装的程序与快捷方式归属到提权账户，本安装向导要求使用原登录用户账户提权。' + #13#10 +
           '请切回原登录用户账户，先运行旧版卸载程序移除旧版（若已安装），再重新运行本安装向导。' + #13#10#13#10 +
           '安装已中止，未改动任何程序文件与登录成绩数据。';
    if WizardSilent then
      Log('检测到跨账户提权，静默模式中止安装。')
    else
      MsgBox(Msg, mbError, MB_OK);
    Result := False;
    Exit;
  end;
  if ProbeResult <> 0 then
  begin
    Msg := '无法确认原登录用户处于非提权状态（可能是从已提权的终端或进程启动本安装向导，或令牌校验失败）。' + #13#10#13#10 +
           '为避免把旧版按用户安装的程序与快捷方式归属到管理员账户，本安装向导要求从普通桌面会话直接启动。' + #13#10 +
           '请关闭本向导并在资源管理器中直接运行本安装程序；若已安装旧版，请先以原登录用户手动运行旧版卸载程序移除旧版后再重新安装。' + #13#10#13#10 +
           '安装已中止，未改动任何程序文件与登录成绩数据。';
    if WizardSilent then
      Log('无法确认原登录用户为非提权，静默模式中止安装。')
    else
      MsgBox(Msg, mbError, MB_OK);
    Result := False;
    Exit;
  end;

  if not ReadPreviousInstall() then
    Exit;

  IsDowngrade := (PreviousVersion <> '') and (CompareVersions(PreviousVersion, '{#AppVersion}') > 0);

  if WizardSilent then
  begin
    { 静默模式检测到降级默认中止退出（返回非零退出码），严禁跳过版本校验静默覆盖降级。 }
    if IsDowngrade then
    begin
      Log('检测到本机已安装更高版本（v' + PreviousVersion + '），静默模式禁止降级到 v{#AppVersion}，安装中止。');
      Result := False;
      Exit;
    end;
    { 静默升级旧每用户安装同样先卸载旧版，避免遗留双份程序与快捷方式。 }
    if IsLegacyPerUserLocation(PreviousLocation) then
      RemovePrevious := True;
    Exit;
  end;

  if IsDowngrade then
  begin
    Msg := '检测到本机已安装更高版本的朝夕工作台（v' + PreviousVersion + '）。' + #13#10 +
           '继续安装会把程序降级为 v{#AppVersion}。' + #13#10 +
           '请注意：旧版本程序可能无法打开已由新版迁移的本地成绩库。' + #13#10#13#10 +
           '是否仍要继续降级安装？';
    if MsgBox(Msg, mbConfirmation, MB_YESNO or MB_DEFBUTTON2) <> IDYES then
    begin
      Result := False;
      Exit;
    end;
    Msg := '请再次确认：即将把本机程序从 v' + PreviousVersion + ' 降级为 v{#AppVersion}。' + #13#10 +
           '若本地成绩库已由新版迁移，旧版本程序可能无法打开。' + #13#10#13#10 +
           '确认继续降级安装吗？';
    if MsgBox(Msg, mbConfirmation, MB_YESNO or MB_DEFBUTTON2) <> IDYES then
    begin
      Result := False;
      Exit;
    end;
  end;

  if IsLegacyPerUserLocation(PreviousLocation) then
  begin
    Msg := '检测到本机已安装旧版朝夕工作台（' + VersionLabel() + '，按用户安装）。' + #13#10#13#10 +
           '新版本将安装到全用户程序目录：' + GetMachineInstallDir() + #13#10 +
           '安装前会以原登录用户身份（非提权）运行旧版卸载程序移除旧版，登录与成绩数据不受影响。' + #13#10#13#10 +
           '点「是」继续；点「否」退出安装。';
    if MsgBox(Msg, mbConfirmation, MB_YESNO or MB_DEFBUTTON1) <> IDYES then
    begin
      Result := False;
      Exit;
    end;
    RemovePrevious := True;
    Exit;
  end;

  if IsDowngrade then
    Exit;

  Msg := '检测到本机已安装朝夕工作台（' + VersionLabel() + '）。' + #13#10#13#10 +
         '点「是」：覆盖安装到 v{#AppVersion}（推荐）。保留开始菜单快捷方式，登录与成绩数据不受影响。' + #13#10 +
         '点「否」：先卸载旧版本，再全新安装。只删除旧版程序文件，登录与成绩数据不受影响。' + #13#10 +
         '点「取消」：退出安装。';
  Answer := MsgBox(Msg, mbConfirmation, MB_YESNOCANCEL);
  if Answer = IDCANCEL then
  begin
    Result := False;
    Exit;
  end;
  RemovePrevious := (Answer = IDNO);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  UninstExe, TargetDir, VerifyReason, InstallDir, ActualDir: String;
  ResultCode: Integer;
  OldAppRunning: Boolean;
begin
  if CurStep = ssInstall then
  begin
    // 写盘前再次核对实际目标目录，防止安装阶段被任何方式重定向到固定目录之外。
    if not ValidateInstallTarget(ActualDir) then
    begin
      Log('ssInstall 阶段安装目标目录校验失败：' + ActualDir);
      if not WizardSilent then
        MsgBox('安装目标目录不是固定受保护目录：' + ActualDir + #13#10 +
               '本安装向导只允许安装到 ' + GetMachineInstallDir() + '，安装已中止。', mbError, MB_OK);
      Abort;
    end;
  end;

  if (CurStep = ssInstall) and RemovePrevious then
  begin
    if not ResolveAndVerifyUninstaller(UninstExe, TargetDir, VerifyReason) then
    begin
      MsgBox(VerifyReason, mbError, MB_OK);
      Abort;
    end;

    { 先卸载再装分支须要求用户正常退出旧程序，避免文件占用遗留待重启清理项。
      进程枚举失败时无法确认旧程序状态，直接中止安装，绝不按已退出继续。 }
    repeat
      if not IsOldAppRunning(OldAppRunning) then
      begin
        if not WizardSilent then
          MsgBox('无法完整枚举系统进程以确认旧版朝夕工作台是否正在运行。' + #13#10 +
                 '为避免在未知状态下覆盖安装，安装已中止。请重启电脑后重试，或手动卸载旧版本后重新安装。',
                 mbError, MB_OK);
        Abort;
      end;
      if OldAppRunning then
      begin
        if MsgBox('检测到旧版朝夕工作台正在运行。请先正常退出旧程序，避免卸载时产生文件占用残留。' + #13#10#13#10 +
                  '退出旧程序后点「重试」继续，或点「取消」中止安装。',
                  mbError, MB_RETRYCANCEL) <> IDRETRY then
        begin
          Abort;
        end;
      end;
    until not OldAppRunning;

    { 旧每用户安装的卸载器位于用户可写目录，绝不能在本安装向导的提权上下文中执行：
      先重新确认原登录用户令牌确实非提权，再以 ExecAsOriginalUser 运行；
      探针或启动失败都直接中止并引导手动卸载，绝不回退提权。
      仅全用户受保护安装目录中的旧卸载器才允许以管理员上下文运行（文件受管理员 ACL 保护）。 }
    ResultCode := -1;
    if IsLegacyPerUserLocation(TargetDir) then
    begin
      if ProbeOriginalUser() <> 0 then
      begin
        MsgBox('无法确认可以原登录用户非提权身份运行旧版本卸载程序（原登录用户令牌校验未通过）。' + #13#10 +
               '安装已取消，旧版本未被删除。请从普通桌面会话重新运行本安装向导，或先以原登录用户手动运行旧版卸载程序完成卸载后重试。', mbError, MB_OK);
        Abort;
      end;
      if not ExecAsOriginalUser(UninstExe, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '',
                  SW_HIDE, ewWaitUntilTerminated, ResultCode) then
      begin
        MsgBox('无法以当前登录用户身份启动旧版本卸载程序，安装已取消，旧版本未被删除。请先手动运行旧版卸载程序完成卸载后重试。', mbError, MB_OK);
        Abort;
      end;
    end
    else
    begin
      if not Exec(UninstExe, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '',
                  SW_HIDE, ewWaitUntilTerminated, ResultCode) then
      begin
        MsgBox('无法启动旧版本卸载程序，安装已取消，旧版本未被删除。请先手动运行旧版卸载程序完成卸载后重试。', mbError, MB_OK);
        Abort;
      end;
    end;
    if ResultCode <> 0 then
    begin
      MsgBox('旧版本卸载失败（退出码 ' + IntToStr(ResultCode) + '），安装已取消；请手动运行旧版卸载程序完成卸载后重试。', mbError, MB_OK);
      Abort;
    end;

    { 防 Inno Setup 二阶段删卸载器竞争：轮询核验旧卸载记录与关键文件彻底清理完毕。 }
    if not WaitForUninstallCleanup(UninstExe, TargetDir) then
    begin
      MsgBox('旧版本卸载尚未完成清理（旧安装记录或关键程序文件仍存在），为避免安装冲突已中止安装。请稍候确认卸载完成或手动卸载后重试。', mbError, MB_OK);
      Abort;
    end;

    InstallDir := NormalizeDirPath(ExpandConstant('{app}'));
    if HasPendingFileRenameForDir(TargetDir) or HasPendingFileRenameForDir(InstallDir) then
    begin
      MsgBox('系统检测到安装目录仍有待重启清理的文件残留（PendingFileRenameOperations）。请先重启电脑后再重新运行本安装向导，避免新装文件在重启时被误删。', mbError, MB_OK);
      Abort;
    end;
  end;

  if CurStep = ssPostInstall then
  begin
    { SHCNE_UPDATEITEM, SHCNF_PATHW }
    NotifyShellItem($00002000, $0005, ExpandConstant('{app}\transcript-lens.exe'), 0);
    NotifyShellItem($00002000, $0005, ExpandConstant('{app}\ZhaoxiWorkbench-brand.ico'), 0);
    if FileExists(ExpandConstant('{commonprograms}\朝夕工作台.lnk')) then
      NotifyShellItem($00002000, $0005, ExpandConstant('{commonprograms}\朝夕工作台.lnk'), 0);
    if FileExists(ExpandConstant('{commondesktop}\朝夕工作台.lnk')) then
      NotifyShellItem($00002000, $0005, ExpandConstant('{commondesktop}\朝夕工作台.lnk'), 0);
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpWelcome) and PreviousFound then
  begin
    if RemovePrevious then
      WizardForm.WelcomeLabel2.Caption :=
        '已检测到旧版本（' + VersionLabel() + '）。安装时将先卸载旧版本，再安装 v{#AppVersion} 到全用户目录。' + #13#10#13#10 +
        WizardForm.WelcomeLabel2.Caption
    else
      WizardForm.WelcomeLabel2.Caption :=
        '已检测到旧版本（' + VersionLabel() + '）。安装时将覆盖升级到 v{#AppVersion}，登录与成绩数据保留。' + #13#10#13#10 +
        WizardForm.WelcomeLabel2.Caption;
  end;
  if (CurPageID = wpFinished) and not WizardSilent then
  begin
    WizardForm.FinishedLabel.Caption :=
      CustomMessage('OpenAfterSetup') + #13#10 + #13#10 +
      ExpandConstant('{app}\transcript-lens.exe');
    WizardForm.AdjustLabelHeight(WizardForm.FinishedLabel);
  end;
end;
