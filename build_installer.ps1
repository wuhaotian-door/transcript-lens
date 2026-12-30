param(
    [string]$CompilerPath = 'ISCC.exe',
    [string]$Payload = (Join-Path $PSScriptRoot 'dist\installed\transcript-lens'),
    [string]$OutputDirectory = (Join-Path $PSScriptRoot 'release'),
    [string]$LanguageFile = '',
    [string]$Python = 'python'
)

$ErrorActionPreference = 'Stop'
$env:PYTHONHOME = $null

$Root = $PSScriptRoot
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

if ($Python -eq 'python') {
    $VenvPython = Join-Path $Root '.venv\Scripts\python.exe'
    $CondaPython = Join-Path $env:USERPROFILE 'anaconda3\python.exe'
    if (Test-Path $VenvPython) {
        $Python = $VenvPython
    }
    else {
        $defaultOk = $false
        try {
            & python -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>$null | Out-Null
            $defaultOk = ($LASTEXITCODE -eq 0)
        }
        catch {
            $defaultOk = $false
        }
        if (-not $defaultOk -and (Test-Path $CondaPython)) {
            $Python = $CondaPython
        }
    }
}

$compiler = Get-Command $CompilerPath -CommandType Application -ErrorAction SilentlyContinue
if (-not $compiler -and $CompilerPath -eq 'ISCC.exe') {
    foreach ($candidate in @(
        (Join-Path $Root '.tl_tmp\inno-6.7.4\compiler\ISCC.exe'),
        'C:\Program Files (x86)\Inno Setup 6\ISCC.exe',
        (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe')
    )) {
        if (Test-Path -LiteralPath $candidate) {
            $compiler = Get-Item -LiteralPath $candidate
            break
        }
    }
}
if (-not $compiler) {
    throw "找不到 Inno Setup 编译器：$CompilerPath"
}
$compilerExe = if ($compiler.PSObject.Properties['Source']) { $compiler.Source } else { $compiler.FullName }

if (-not (Test-Path -LiteralPath $Payload -PathType Container)) {
    throw "找不到安装版目录载荷：$Payload（请先运行 build_exe.ps1 -Target release 生成 dist\installed\transcript-lens）"
}
$app = (Resolve-Path -LiteralPath $Payload).Path
if (-not (Test-Path -LiteralPath (Join-Path $app 'transcript-lens.exe') -PathType Leaf)) {
    throw "安装版目录载荷缺少 transcript-lens.exe：$app"
}
$output = (New-Item -ItemType Directory -Path $OutputDirectory -Force).FullName
$script = Join-Path $PSScriptRoot 'installer\transcript-lens.iss'
if (-not $LanguageFile) {
    $defaultIsl = Join-Path $Root '.tl_tmp\inno-6.7.4\ChineseSimplified.isl'
    if (Test-Path -LiteralPath $defaultIsl) {
        $LanguageFile = $defaultIsl
    }
}
if ($LanguageFile) {
    $LanguageFile = (Resolve-Path -LiteralPath $LanguageFile).Path
}

Push-Location $PSScriptRoot
try {
    $version = & $Python -B -c 'from core.version import CURRENT_VERSION; print(CURRENT_VERSION)'
    if ($LASTEXITCODE -ne 0 -or $version -notmatch '^\d+\.\d+\.\d+$') {
        throw '无法读取软件版本。'
    }

    $compilerArgs = @(
        "/DAppVersion=$version",
        "/DAppDir=$app",
        "/DReleaseDir=$output",
        "/DAppIcon=$(Join-Path $PSScriptRoot 'ui\assets\brand\app_icon_2.0.ico')",
        "/DWizardBrand=$(Join-Path $PSScriptRoot 'ui\assets\brand\app_icon_2.0_128.png')",
        "/DWizardSmallBrand=$(Join-Path $PSScriptRoot 'ui\assets\brand\app_icon_2.0_48.png')",
        "/DLicenseFile=$(Join-Path $PSScriptRoot 'LICENSE')"
    )
    if ($LanguageFile) {
        $compilerArgs += "/DChineseLanguageFile=$LanguageFile"
    }
    & $compilerExe @compilerArgs $script
    if ($LASTEXITCODE -ne 0) { throw '安装向导编译失败。' }
    $installer = Join-Path $output "朝夕工作台-${version}-安装向导.exe"
    $sha = (Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash.ToLowerInvariant()
    $shaLine = "$sha  朝夕工作台-${version}-安装向导.exe`n"
    [IO.File]::WriteAllText("$installer.sha256", $shaLine, (New-Object System.Text.UTF8Encoding $false))

    Get-ChildItem -LiteralPath $output -Force | ForEach-Object {
        if ($_.PSIsContainer -and $_.Name -like '*-备份') {
            Remove-Item -LiteralPath $_.FullName -Recurse -Force
        }
        elseif (-not $_.PSIsContainer) {
            $name = $_.Name
            $isOldInstaller = ($name -like '朝夕工作台-*-安装向导.exe' -or $name -like '朝夕工作台-*-安装向导.exe.sha256') -and
                              ($name -ne "朝夕工作台-${version}-安装向导.exe") -and
                              ($name -ne "朝夕工作台-${version}-安装向导.exe.sha256")
            if ($isOldInstaller) {
                Remove-Item -LiteralPath $_.FullName -Force
                Write-Host "  已清理旧版安装向导  $name" -ForegroundColor Yellow
            }
        }
    }

    Get-Item -LiteralPath $installer
}
finally {
    Pop-Location
}
