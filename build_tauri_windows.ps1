param(
  [string]$Python = ".venv\Scripts\python.exe"
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$HostLine = (& rustc -vV | Select-String "^host: ").ToString()
$Target = $HostLine.Substring(6).Trim()
if ($Target -notin @("x86_64-pc-windows-msvc", "aarch64-pc-windows-msvc")) {
  throw "Run this script on supported Windows x64 or arm64."
}
if (-not (Test-Path $Python)) { $Python = "python" }
New-Item -ItemType Directory -Force src-tauri\binaries | Out-Null
& $Python scripts/fetch_llama_runtime.py
if ($LASTEXITCODE -ne 0) { throw "Failed to stage the verified llama.cpp runtime." }
& $Python -m PyInstaller --noconfirm --clean --onefile --console `
  --add-data "config.example.json;." `
  --add-data "scripts;scripts" `
  --add-data "tara/model_adapters;tara/model_adapters" `
  --collect-data certifi `
  --specpath src-tauri `
  --workpath src-tauri/target/pyinstaller `
  --name "tara-worker-$Target" scripts/tara-worker.py `
  --distpath src-tauri/binaries
if ($LASTEXITCODE -ne 0) { throw "Failed to build the Tara worker sidecar." }
Push-Location frontend
npm ci --no-audit --no-fund
Pop-Location
Push-Location src-tauri
..\frontend\node_modules\.bin\tauri.cmd build
if ($LASTEXITCODE -ne 0) { throw "Tauri Windows build failed." }
Pop-Location
