[Setup]
AppId={{ED219424-1E91-48F3-80AA-973CF7EFCCF0}
AppName=朝夕工作台
AppVersion={#AppVersion}
AppPublisher=朝夕工作台
AppPublisherURL=https://github.com/wuhaotian-door/transcript-lens
DefaultDirName={localappdata}\Programs\Transcript Lens
DefaultGroupName=朝夕工作台
DisableProgramGroupPage=yes
DisableWelcomePage=no
PrivilegesRequired=lowest
CreateUninstallRegKey=yes
MinVersion=10.0
ArchitecturesAllowed=x64compatible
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
UsePreviousAppDir=yes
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
Source: "{#AppFile}"; DestDir: "{app}"; DestName: "transcript-lens.exe"; Flags: ignoreversion
Source: "{#LicenseFile}"; DestDir: "{app}"; Flags: ignoreversion

[Tasks]
Name: "shell"; Description: "{cm:ShellIntegration}"; Flags: unchecked
Name: "shell\desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked dontinheritcheck

[InstallDelete]
; 覆盖升级时清理两个历史品牌的快捷方式。
Type: files; Name: "{userprograms}\成绩单透镜.lnk"
Type: files; Name: "{userdesktop}\成绩单透镜.lnk"
Type: files; Name: "{userprograms}\成绩透析镜.lnk"
Type: files; Name: "{userdesktop}\成绩透析镜.lnk"
Type: files; Name: "{userprograms}\成绩单透镜\成绩单透镜.lnk"
Type: files; Name: "{userprograms}\成绩透析镜\成绩透析镜.lnk"

[Icons]
Name: "{userprograms}\朝夕工作台"; Filename: "{app}\transcript-lens.exe"; WorkingDir: "{app}"; IconFilename: "{app}\ZhaoxiWorkbench-brand.ico"; Tasks: shell
Name: "{userdesktop}\朝夕工作台"; Filename: "{app}\transcript-lens.exe"; WorkingDir: "{app}"; IconFilename: "{app}\ZhaoxiWorkbench-brand.ico"; Tasks: shell\desktopicon

[Code]
procedure NotifyShellItem(EventId: LongWord; Flags: LongWord; Path: String; Reserved: LongWord);
  external 'SHChangeNotify@shell32.dll stdcall';

const
  UninstallKeyName = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{ED219424-1E91-48F3-80AA-973CF7EFCCF0}_is1';
  SessionManagerKey = 'SYSTEM\CurrentControlSet\Control\Session Manager';
  UninstallWaitStepMs = 250;
  UninstallWaitMaxSteps = 120; { 最多等待 30 秒完成二阶段卸载清理 }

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
    if TryReadInstallRecordFromRoot(HKCU64) or
       TryReadInstallRecordFromRoot(HKCU32) or
       TryReadInstallRecordFromRoot(HKLM64) or
       TryReadInstallRecordFromRoot(HKLM32) then
    begin
      Result := True;
      Exit;
    end;
  end
  else
  begin
    if TryReadInstallRecordFromRoot(HKCU) or
       TryReadInstallRecordFromRoot(HKLM) then
    begin
      Result := True;
      Exit;
    end;
  end;

  { 默认目录回退不得仅凭 unins000.exe 存在即执行：必须同时确认主程序与卸载数据文件归属本软件。 }
  DefaultLoc := NormalizeDirPath(ExpandConstant('{localappdata}\Programs\Transcript Lens'));
  if FileExists(AddBackslash(DefaultLoc) + 'transcript-lens.exe') and
     FileExists(AddBackslash(DefaultLoc) + 'unins000.exe') and
     FileExists(AddBackslash(DefaultLoc) + 'unins000.dat') then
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
  UninstDir, UninstFile, UninstDat, DefaultLoc: String;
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
    DefaultLoc := NormalizeDirPath(ExpandConstant('{localappdata}\Programs\Transcript Lens'));
    if (CompareText(TargetDir, DefaultLoc) <> 0) or
       (not FileExists(AddBackslash(TargetDir) + 'transcript-lens.exe')) then
    begin
      Reason := '未在注册表中找到旧版记录且无法确认默认目录归属，已禁止自动卸载。请手动卸载旧版本后重试。';
      Exit;
    end;
  end;

  Result := True;
end;

function IsOldAppRunning(): Boolean;
var
  ResultCode: Integer;
begin
  Result := False;
  if Exec(ExpandConstant('{cmd}'),
          '/C tasklist /FI "IMAGENAME eq transcript-lens.exe" /NH | find /I "transcript-lens.exe" >nul',
          '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
  begin
    Result := (ResultCode = 0);
  end;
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

function InitializeSetup(): Boolean;
var
  Msg: String;
  Answer: Integer;
  IsDowngrade: Boolean;
begin
  Result := True;
  RemovePrevious := False;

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
    Exit;
  end;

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
  UninstExe, TargetDir, VerifyReason, InstallDir: String;
  ResultCode: Integer;
begin
  if (CurStep = ssInstall) and RemovePrevious then
  begin
    if not ResolveAndVerifyUninstaller(UninstExe, TargetDir, VerifyReason) then
    begin
      MsgBox(VerifyReason, mbError, MB_OK);
      Abort;
    end;

    { 先卸载再装分支须要求用户正常退出旧程序，避免文件占用遗留待重启清理项。 }
    while IsOldAppRunning() do
    begin
      if MsgBox('检测到旧版朝夕工作台正在运行。请先正常退出旧程序，避免卸载时产生文件占用残留。' + #13#10#13#10 +
                '退出旧程序后点「重试」继续，或点「取消」中止安装。',
                mbError, MB_RETRYCANCEL) <> IDRETRY then
      begin
        Abort;
      end;
    end;

    ResultCode := -1;
    if not Exec(UninstExe, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '',
                SW_HIDE, ewWaitUntilTerminated, ResultCode) then
    begin
      MsgBox('无法启动旧版本卸载程序，安装已取消，旧版本未被删除。', mbError, MB_OK);
      Abort;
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
    if FileExists(ExpandConstant('{userprograms}\朝夕工作台.lnk')) then
      NotifyShellItem($00002000, $0005, ExpandConstant('{userprograms}\朝夕工作台.lnk'), 0);
    if FileExists(ExpandConstant('{userdesktop}\朝夕工作台.lnk')) then
      NotifyShellItem($00002000, $0005, ExpandConstant('{userdesktop}\朝夕工作台.lnk'), 0);
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpWelcome) and PreviousFound then
  begin
    if RemovePrevious then
      WizardForm.WelcomeLabel2.Caption :=
        '已检测到旧版本（' + VersionLabel() + '）。安装时将先卸载旧版本，再安装 v{#AppVersion}。' + #13#10#13#10 +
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
