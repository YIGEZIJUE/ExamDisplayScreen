# 一键打包 v5
# 用法：
#   powershell -ExecutionPolicy Bypass -File .\build.ps1
#   powershell -File .\build.ps1 -Name ExamDisplayScreen_v5 -Dist "D:\开学大礼包"
#   powershell -File .\build.ps1 -Mode onedir          # 免解包的文件夹版（受限电脑用）
#
# 说明：单文件版默认把解包目录放到 %LOCALAPPDATA%\ExamDisplayScreen\runtime，
# 而不是系统 %TEMP%。某些学校电脑的普通账户没有可用的 TEMP，改用用户目录即可正常启动。
param(
    [string]$Name = "",
    [string]$Dist = "",
    [ValidateSet("onefile", "onedir")]
    [string]$Mode = "onefile",
    [string]$RuntimeDir = '%LOCALAPPDATA%'
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($Dist)) {
    $Dist = Split-Path $root -Parent
}
$buildDir = Join-Path $root "build"

Write-Host "==> 检查依赖" -ForegroundColor Cyan
python -c "import PySide6" 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "未安装 PySide6，请先运行: pip install -r requirements.txt"
}
python -c "import PyInstaller" 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "未安装 PyInstaller，请先运行: pip install -r requirements-dev.txt"
}

$version = (python -c "import sys; sys.path.insert(0, r'$root'); from app.version import __version__; print(__version__)").Trim()
if ($LASTEXITCODE -ne 0 -or -not $version) { throw "读取 app/version.py 失败" }
if ([string]::IsNullOrWhiteSpace($Name)) { $Name = "ExamDisplayScreen_v" + ($version -split '\.')[0] }

if (-not (Test-Path (Join-Path $root "assets\app.ico"))) {
    throw "缺少 assets/app.ico，请先运行: python tools\make_icon.py"
}

Write-Host "==> 运行测试（离屏）" -ForegroundColor Cyan
Push-Location $root
try {
    $oldQt = $env:QT_QPA_PLATFORM
    $env:QT_QPA_PLATFORM = "offscreen"
    python -m unittest discover -s tests
    if ($LASTEXITCODE -ne 0) { throw "测试未通过，已停止打包" }
} finally {
    if ($null -eq $oldQt) { Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue } else { $env:QT_QPA_PLATFORM = $oldQt }
    Pop-Location
}

Write-Host "==> 生成版本资源" -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path $buildDir | Out-Null
$exeName = if ($Mode -eq "onefile") { "$Name.exe" } else { "$Name.exe" }
python (Join-Path $root "tools\make_version_info.py") (Join-Path $buildDir "version_info.txt") $exeName
if ($LASTEXITCODE -ne 0) { throw "生成版本资源失败" }

Write-Host "==> 打包 $Name（$Mode，版本 $version） -> $Dist" -ForegroundColor Cyan
$pyArgs = @(
    "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
    "--name", $Name,
    "--icon", (Join-Path $root "assets\app.ico"),
    "--version-file", (Join-Path $buildDir "version_info.txt"),
    "--add-data", "$(Join-Path $root 'assets');assets",
    "--distpath", $Dist,
    "--workpath", $buildDir,
    "--specpath", $buildDir
)
if ($Mode -eq "onefile") {
    $pyArgs += @("--onefile", "--runtime-tmpdir", $RuntimeDir)
} else {
    $pyArgs += "--onedir"
}
$pyArgs += (Join-Path $root "main.py")

Push-Location $root
try {
    python @pyArgs
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller 失败" }
} finally {
    Pop-Location
}

if ($Mode -eq "onefile") {
    $exe = Join-Path $Dist "$Name.exe"
    if (Test-Path $exe) {
        $size = [math]::Round((Get-Item $exe).Length / 1MB, 1)
        Write-Host "==> 完成：$exe ($size MB)" -ForegroundColor Green
    } else {
        throw "未找到产物：$exe"
    }
} else {
    $dir = Join-Path $Dist $Name
    if (Test-Path $dir) {
        foreach ($doc in @("README.md", "LICENSE", "THIRD_PARTY_NOTICES.md")) {
            $src = Join-Path $root $doc
            if (Test-Path $src) { Copy-Item $src (Join-Path $dir $doc) -Force }
        }
        $size = [math]::Round((Get-ChildItem $dir -Recurse -File | Measure-Object Length -Sum).Sum / 1MB, 1)
        Write-Host "==> 完成：$dir（文件夹版，$size MB，整体拷贝给用户即可）" -ForegroundColor Green
    } else {
        throw "未找到产物：$dir"
    }
}
