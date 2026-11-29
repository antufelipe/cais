# Builds the Cais Windows installer (dist\Cais-Setup-<version>.exe).
#
# Layout of the installed app:
#   {app}\runtime\   official Python "embeddable" distribution + site-packages (no system Python needed)
#   {app}\app\       app.py, co\, static\, toolkit\, assets\
# The app is NOT frozen (PyInstaller etc.): it starts real python.exe/pythonw.exe for the tunnel MCP
# server, the cais:// protocol handler, Claude Code hooks and the optional voice packages (pip).
#
# Requirements: Windows 10/11 x64, a host Python with the SAME major.minor as -PythonVersion
# (used only to pip-install the dependencies into the runtime), Inno Setup 6 (ISCC.exe).
#
# Usage (from the repository root):
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -PythonVersion 3.14.7 -SkipInstaller
param(
    [string]$PythonVersion = "3.14.7",
    [string]$Iscc = "",
    [switch]$SkipInstaller
)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$work = Join-Path $PSScriptRoot ".work"
$cache = Join-Path $work "cache"
$stage = Join-Path $work "stage"
$runtime = Join-Path $stage "runtime"
$appDir = Join-Path $stage "app"
$dist = Join-Path $root "dist"

function Step([string]$msg) { Write-Host "==> $msg" -ForegroundColor Cyan }

# Version: single source of truth is co/__init__.py
$verLine = Select-String -Path (Join-Path $root "co\__init__.py") -Pattern '__version__\s*=\s*"([^"]+)"'
if (-not $verLine) { throw "__version__ not found in co/__init__.py" }
$version = $verLine.Matches[0].Groups[1].Value
$parts = $PythonVersion.Split(".")
$minor = "$($parts[0]).$($parts[1])"
$tag = "$($parts[0])$($parts[1])"
Step "Cais $version with Python $PythonVersion"

# 1. Host Python with the same major.minor (wheels must match the runtime ABI)
$hostPy = $null
foreach ($cand in @(@("py", "-$minor"), @("python"))) {
    try {
        $v = & $cand[0] @($cand | Select-Object -Skip 1) -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -eq 0 -and $v -eq $minor) { $hostPy = $cand; break }
    } catch { }
}
if (-not $hostPy) { throw "Need a host Python $minor (py -$minor or python on PATH)." }
function HostPy { & $hostPy[0] @($hostPy | Select-Object -Skip 1) @args; if ($LASTEXITCODE -ne 0) { throw "host python failed: $args" } }

# 2. Clean stage, fetch the embeddable distribution
if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
New-Item -ItemType Directory -Force -Path $cache, $runtime, $appDir, $dist | Out-Null
$zipName = "python-$PythonVersion-embed-amd64.zip"
$zip = Join-Path $cache $zipName
if (-not (Test-Path $zip)) {
    Step "Downloading $zipName from python.org"
    Invoke-WebRequest -Uri "https://www.python.org/ftp/python/$PythonVersion/$zipName" -OutFile $zip -UseBasicParsing
}
Write-Host ("    SHA256 " + (Get-FileHash $zip -Algorithm SHA256).Hash)
Expand-Archive -Path $zip -DestinationPath $runtime -Force

# 3. python3XX._pth: stdlib zip, runtime, site-packages, the app folder; enable site
$pth = Join-Path $runtime "python$tag._pth"
if (-not (Test-Path $pth)) { throw "$pth not found (unexpected embeddable layout)" }
Set-Content -Path $pth -Encoding ascii -Value @("python$tag.zip", ".", "Lib\site-packages", "..\app", "import site")

# 4. Dependencies (runtime only: httpx is for the test suite) + pip (the voice feature installs on demand)
Step "Installing dependencies into the runtime"
$site = Join-Path $runtime "Lib\site-packages"
$req = Join-Path $work "requirements-runtime.txt"
Get-Content (Join-Path $root "requirements.txt") | Where-Object { $_ -notmatch '^\s*httpx' } | Set-Content -Encoding ascii $req
HostPy -m pip install --disable-pip-version-check --no-warn-script-location --target $site -r $req pip

# 5. App files
Step "Copying the app"
Copy-Item (Join-Path $root "app.py"), (Join-Path $root "hook_entry.py"), (Join-Path $root "LICENSE") $appDir
foreach ($d in @("co", "static", "toolkit", "assets")) {
    Copy-Item -Recurse (Join-Path $root $d) (Join-Path $appDir $d)
}
Get-ChildItem $stage -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force

# 6. Smoke test with the bundled runtime only
Step "Smoke test"
$py = Join-Path $runtime "python.exe"
& $py -c "import fastapi, uvicorn, winpty, webview, co.server; import co; print('ok', co.__version__)"
if ($LASTEXITCODE -ne 0) { throw "smoke test failed" }
if (-not (Test-Path (Join-Path $runtime "pythonw.exe"))) { throw "pythonw.exe missing from runtime" }

# 7. Installer
if ($SkipInstaller) { Step "Stage ready at $stage (installer skipped)"; exit 0 }
if (-not $Iscc) {
    $Iscc = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
        (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"),
        (Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe")
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $Iscc) { throw "ISCC.exe (Inno Setup 6) not found; install it (winget install JRSoftware.InnoSetup) or pass -Iscc." }
Step "Compiling installer"
& $Iscc "/DAppVersion=$version" "/DStage=$stage" "/O$dist" (Join-Path $PSScriptRoot "cais.iss")
if ($LASTEXITCODE -ne 0) { throw "ISCC failed" }
$out = Join-Path $dist "Cais-Setup-$version.exe"
Write-Host ("    " + $out + "  " + [math]::Round((Get-Item $out).Length / 1MB, 1) + " MB")
Write-Host ("    SHA256 " + (Get-FileHash $out -Algorithm SHA256).Hash)
