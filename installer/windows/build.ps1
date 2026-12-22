# Builds dist\FridgeGateway-Setup-<version>.exe: one file holding the gateway, the dashboards, its own Python
# and the Windows service host. Needs internet the first time (python.org + PyPI); downloads are cached.
# Nothing is installed on the build PC. No admin needed.
#
#   powershell -ExecutionPolicy Bypass -File installer\windows\build.ps1
#
# -Version     defaults to proteox-control\version.txt, the one version shown by the setup, the gateway
#              (/healthz) and the dashboard (About, footer). A different -Version (CI dev builds) replaces it
#              everywhere in that build, so all three still match.
# -Python      a Python with pip used only to download the wheels (default: conda env fridge-gateway, then py -3)
# -TestBuild   no administrator manifest (for testing the wizard with /nosystem); writes to -Out
param(
    [string]$Version = "",
    [string]$PythonVersion = "3.13.17",
    [string]$Python = "",
    [switch]$TestBuild,
    [string]$Out = ""
)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.IO.Compression.FileSystem
$here  = $PSScriptRoot
$repo  = (Resolve-Path "$here\..\..").Path
if (-not $Version) { $Version = (Get-Content "$repo\version.txt" -TotalCount 1).Trim() }
$cache = "$here\cache"
$build = "$here\build"
$stage = "$build\stage"
$csc   = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $csc)) { $csc = "$env:WINDIR\Microsoft.NET\Framework\v4.0.30319\csc.exe" }
if (-not $Out) { $Out = "$here\dist\FridgeGateway-Setup-$Version.exe" }

# Gateway dependencies, pinned to the versions tested with the gateway (conda env, 2026-12).
$wheels = @("autobahn==26.11.2", "txaio==26.11.1", "cryptography==51.0.1", "cffi==2.1.1", "pycparser==3.12",
            "hyperlink==21.0.0", "idna==3.22", "cbor2==6.3.0", "msgpack==1.2.4", "ujson==6.1.0")

function Step($t) { Write-Host "== $t" -ForegroundColor Cyan }

if (-not $Python) {
    foreach ($c in "$env:LOCALAPPDATA\miniconda3\envs\fridge-gateway\python.exe", "C:\ProgramData\miniconda3\envs\fridge-gateway\python.exe") {
        if (Test-Path $c) { $Python = $c; break }
    }
}
New-Item -ItemType Directory -Force $cache, "$cache\wheels", (Split-Path $Out) | Out-Null

Step "Python $PythonVersion embeddable"
$embed = "$cache\python-$PythonVersion-embed-amd64.zip"
if (-not (Test-Path $embed)) {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -UseBasicParsing "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip" -OutFile $embed
}

Step "Wheels for Windows x64, Python 3.13"
$pipArgs = @("-m", "pip", "download", "--only-binary=:all:", "--platform", "win_amd64", "--python-version", "3.13",
             "--implementation", "cp", "--no-deps", "-d", "$cache\wheels", "--quiet") + $wheels
if ($Python) { & $Python @pipArgs } else { & py -3 @pipArgs }
if ($LASTEXITCODE -ne 0) { throw "pip download failed" }

Step "Stage"
if (Test-Path $build) { Remove-Item $build -Recurse -Force }
$py = "$stage\runtime\python"
New-Item -ItemType Directory -Force $py, "$py\Lib\site-packages", "$stage\backend\config", "$stage\web" | Out-Null
[IO.Compression.ZipFile]::ExtractToDirectory($embed, $py)
foreach ($w in Get-ChildItem "$cache\wheels\*.whl") {
    $name = $w.Name.Split("-")[0].ToLower().Replace("_", "-")
    if (-not ($wheels | Where-Object { $_.Split("=")[0].ToLower() -eq $name })) { continue }   # skip stale cache entries
    $tmp = "$build\whl\$($w.BaseName)"
    [IO.Compression.ZipFile]::ExtractToDirectory($w.FullName, $tmp)
    foreach ($d in Get-ChildItem $tmp -Directory -Filter "*.data") {          # wheel .data/purelib|platlib
        foreach ($sub in "purelib", "platlib") { if (Test-Path "$($d.FullName)\$sub") { Copy-Item "$($d.FullName)\$sub\*" $tmp -Recurse -Force } }
        Remove-Item $d.FullName -Recurse -Force
    }
    Copy-Item "$tmp\*" "$py\Lib\site-packages" -Recurse -Force
}
$pth = Get-ChildItem $py -Filter "python*._pth" | Select-Object -First 1
Set-Content -Encoding ascii $pth.FullName @(
    ($pth.BaseName + ".zip"), ".", "Lib\site-packages", "..\..\backend", "import site")

$robo = { param($src, $dst) robocopy $src $dst /E /NFL /NDL /NJH /NJS /NP /XD __pycache__ /XF *.pyc | Out-Null; if ($LASTEXITCODE -ge 8) { throw "copy $src failed" } }
& $robo "$repo\backend\fridge_gateway" "$stage\backend\fridge_gateway"
& $robo "$repo\backend\tools" "$stage\backend\tools"
& $robo "$repo\backend\config\systems" "$stage\backend\config\systems"
& $robo "$repo\backend\config\flow" "$stage\backend\config\flow"
& $robo "$repo\backend\config\states" "$stage\backend\config\states"
Copy-Item "$repo\backend\config\gateway.example.json" "$stage\backend\config"
Copy-Item "$repo\backend\README.md" "$stage\backend"
& $robo "$repo\web" "$stage\web"
Set-Content -Encoding ascii "$stage\version.txt" $Version

Step "Check the bundled Python"
& "$py\python.exe" -c "import sys, autobahn, txaio, cryptography, sqlite3, ssl, fridge_gateway.api, fridge_gateway.decs_direct; print('python', sys.version.split()[0], 'autobahn', autobahn.__version__)"
if ($LASTEXITCODE -ne 0) { throw "bundled Python check failed" }
Get-ChildItem $stage -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force

Step "Service host"
$icon = "$repo\web\assets\brand\px.ico"    # ProteoX mark: service exe, Setup.exe and the desktop shortcut
if (-not (Test-Path $icon)) { throw "missing $icon" }
& $csc /nologo /target:exe /optimize /out:"$stage\FridgeGatewayService.exe" /win32icon:"$icon" /reference:System.ServiceProcess.dll "$here\FridgeGatewayService.cs"
if ($LASTEXITCODE -ne 0) { throw "service host build failed" }

Step "Payload"
$zip = "$build\payload.zip"
[IO.Compression.ZipFile]::CreateFromDirectory($stage, $zip, [IO.Compression.CompressionLevel]::Optimal, $false)
Copy-Item "$stage\version.txt" "$build\version.txt"

Step "Setup"
$cargs = @("/nologo", "/target:winexe", "/optimize", "/out:$Out",
           "/resource:$zip,payload.zip", "/resource:$build\version.txt,version.txt", "/resource:$icon,px.ico", "/win32icon:$icon",
           "/reference:System.Windows.Forms.dll", "/reference:System.Drawing.dll", "/reference:System.IO.Compression.dll",
           "/reference:System.ServiceProcess.dll", "/reference:System.Web.Extensions.dll")
if (-not $TestBuild) { $cargs += "/win32manifest:$here\setup.manifest" }
& $csc @cargs "$here\Setup.cs"
if ($LASTEXITCODE -ne 0) { throw "setup build failed" }
$mb = [math]::Round((Get-Item $Out).Length / 1MB, 1)
Write-Host "Built $Out ($mb MB)" -ForegroundColor Green
