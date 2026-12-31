param(
  [string]$Python = ".venv\Scripts\python.exe"
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$RepoDriveLetter = [System.IO.Path]::GetPathRoot($PSScriptRoot).Substring(0, 1)
$RepoDrive = Get-PSDrive -Name $RepoDriveLetter -ErrorAction SilentlyContinue
if ($RepoDrive -and $RepoDrive.DisplayRoot -like "*DavWWWRoot*") {
  throw "Build from a local NTFS copy; npm cannot reliably create native package files on the UTM WebDAV share."
}

$HostLine = (& rustc -vV | Select-String "^host: ").ToString()
$Target = $HostLine.Substring(6).Trim()
if ($Target -notin @("x86_64-pc-windows-msvc", "aarch64-pc-windows-msvc")) {
  throw "Run this script on supported Windows x64 or arm64."
}
$NodeCommand = Get-Command node.exe -ErrorAction SilentlyContinue
$NpmCommand = Get-Command npm.cmd -ErrorAction SilentlyContinue
if (-not $NodeCommand -or -not $NpmCommand) {
  throw "Install Node.js LTS, reopen PowerShell, then rerun this script."
}
& $NodeCommand.Source scripts/update-csp.mjs
if ($LASTEXITCODE -ne 0) { throw "Failed to update Tara's content security policy." }
if (-not (Test-Path $Python)) {
  $BasePython = Get-Command python -ErrorAction SilentlyContinue
  if (-not $BasePython) { throw "Install native Windows Python 3.14, reopen PowerShell, then rerun this script." }
  $VenvRoot = Join-Path $env:LOCALAPPDATA "TaraSI\windows-build-venv"
  $Python = Join-Path $VenvRoot "Scripts\python.exe"
  if (-not (Test-Path $Python)) {
    New-Item -ItemType Directory -Force (Split-Path $VenvRoot -Parent) | Out-Null
    & $BasePython.Source -m venv $VenvRoot
    if ($LASTEXITCODE -ne 0) { throw "Failed to create the local Windows build environment." }
  }
}
$PythonArch = (& $Python -c "import platform; print(platform.machine().lower())").Trim()
if ($LASTEXITCODE -ne 0) { throw "The configured Python interpreter could not start." }
if ($Target -eq "aarch64-pc-windows-msvc" -and $PythonArch -notin @("arm64", "aarch64")) {
  throw "Tara's ARM64 worker requires native ARM64 Python; detected $PythonArch."
}
& $Python -m pip install --disable-pip-version-check -r (Join-Path $PSScriptRoot "requirements-dev.txt")
if ($LASTEXITCODE -ne 0) { throw "Failed to install Tara's Windows build dependencies." }
$ConfigExample = Join-Path $PSScriptRoot "config.example.json"
$ScriptsDirectory = Join-Path $PSScriptRoot "scripts"
$ModelAdaptersDirectory = Join-Path $PSScriptRoot "tara\model_adapters"
$SpecDirectory = Join-Path $PSScriptRoot "src-tauri"
$PyInstallerWork = Join-Path $SpecDirectory "target\pyinstaller"
$SidecarOutput = Join-Path $SpecDirectory "binaries"
New-Item -ItemType Directory -Force src-tauri\binaries | Out-Null
& $Python scripts/fetch_llama_runtime.py
if ($LASTEXITCODE -ne 0) { throw "Failed to stage the verified llama.cpp runtime." }
& $Python -m PyInstaller --noconfirm --clean --onefile --console `
  --add-data "$ConfigExample;." `
  --add-data "$ScriptsDirectory;scripts" `
  --add-data "$ModelAdaptersDirectory;tara/model_adapters" `
  --add-data "$PSScriptRoot/tara/video_rules_data;tara/video_rules_data" `
  --add-data "$PSScriptRoot/tara/fonts;tara/fonts" `
  --collect-data certifi `
  --specpath $SpecDirectory `
  --workpath $PyInstallerWork `
  --name "tara-worker-$Target" scripts/tara-worker.py `
  --distpath $SidecarOutput
if ($LASTEXITCODE -ne 0) { throw "Failed to build the Tara worker sidecar." }
Push-Location frontend
& $NpmCommand.Source ci --no-audit --no-fund
if ($LASTEXITCODE -ne 0) { throw "Failed to install Tara's frontend dependencies." }
Pop-Location
Push-Location src-tauri
..\frontend\node_modules\.bin\tauri.cmd build
if ($LASTEXITCODE -ne 0) { throw "Tauri Windows build failed." }
Pop-Location
$ReleaseDirectory = Join-Path $PSScriptRoot "src-tauri\target\release"
& $Python scripts/stage_windows_llama_runtime.py --release-dir $ReleaseDirectory
if ($LASTEXITCODE -ne 0) { throw "Failed to stage the verified llama.cpp runtime beside Tara." }
