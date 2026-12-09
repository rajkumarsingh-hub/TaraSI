$ErrorActionPreference = "Stop"

# Smoke-test the exact llama.cpp build bundled by Tara on Windows ARM64.
# This tests the local runtime and text/image API, not Tara's model installer UI.
$repo = Split-Path -Parent $PSScriptRoot
$work = Join-Path $env:TEMP "tara-step9-llama-smoke"
$null = New-Item -ItemType Directory -Force $work
$runtimeArchive = Join-Path $work "llama-b13098-bin-win-cpu-arm64.zip"
$runtimeHash = "8e8131c5b144923c0365bd4df0ce2eb5d4b7a274904196e2a6108f2940180b69"
$runtimeUrl = "https://github.com/ggml-org/llama.cpp/releases/download/b13098/llama-b13098-bin-win-cpu-arm64.zip"
$licensePath = Join-Path $work "LICENSE"
$licenseSha = "94f29bbed6a22c35b992c5c6ebf0e7c92f13b836b90f36f461c9cf2f0f1d010d"
$licenseUrl = "https://raw.githubusercontent.com/ggml-org/llama.cpp/b13098/LICENSE"
$downloadDir = Join-Path $work "downloads"
$null = New-Item -ItemType Directory -Force $downloadDir
$modelPath = Join-Path $downloadDir "SmolVLM-256M-Instruct-Q8_0.gguf"
$projectorPath = Join-Path $downloadDir "mmproj-SmolVLM-256M-Instruct-Q8_0.gguf"
$modelUrl = "https://huggingface.co/ggml-org/SmolVLM-256M-Instruct-GGUF/resolve/main/SmolVLM-256M-Instruct-Q8_0.gguf"
$projectorUrl = "https://huggingface.co/ggml-org/SmolVLM-256M-Instruct-GGUF/resolve/main/mmproj-SmolVLM-256M-Instruct-Q8_0.gguf"

function Get-Sha256([string]$Path) {
  return (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLowerInvariant()
}

if (-not (Test-Path $runtimeArchive) -or (Get-Sha256 $runtimeArchive) -ne $runtimeHash) {
  Invoke-WebRequest -Uri $runtimeUrl -OutFile $runtimeArchive
}
if ((Get-Sha256 $runtimeArchive) -ne $runtimeHash) { throw "Pinned llama.cpp archive SHA-256 mismatch." }

foreach ($file in @(
  @{ Path = $modelPath; Url = $modelUrl; Sha = "2a31195d3769c0b0fd0a4906201666108834848db768af11de1d2cef7cd35e65" },
  @{ Path = $projectorPath; Url = $projectorUrl; Sha = "7e943f7c53f0382a6fc41b6ee0c2def63ba4fded9ab8ed039cc9e2ab905e0edd" }
)) {
  if (-not (Test-Path $file.Path) -or (Get-Sha256 $file.Path) -ne $file.Sha) {
    Invoke-WebRequest -Uri $file.Url -OutFile $file.Path
  }
  if ((Get-Sha256 $file.Path) -ne $file.Sha) { throw "SHA-256 mismatch for $($file.Path)." }
}

$extract = Join-Path $work "runtime-extracted"
if (Test-Path $extract) { Remove-Item -Recurse -Force $extract }
$null = New-Item -ItemType Directory -Force $extract
Expand-Archive -LiteralPath $runtimeArchive -DestinationPath $extract
$serverSource = Get-ChildItem -Path $extract -Filter "llama-server.exe" -File -Recurse | Select-Object -First 1
if (-not $serverSource) { throw "llama-server.exe was not found in the verified archive." }
if (-not (Test-Path $licensePath) -or (Get-Sha256 $licensePath) -ne $licenseSha) {
  Invoke-WebRequest -Uri $licenseUrl -OutFile $licensePath
}
if ((Get-Sha256 $licensePath) -ne $licenseSha) { throw "Pinned llama.cpp MIT license SHA-256 mismatch." }
if (-not (Test-Path (Join-Path $serverSource.DirectoryName "LICENSE-LLVM-OpenMP"))) {
  throw "The runtime archive's LLVM OpenMP license notice is missing."
}
$serverDir = Join-Path $work "runtime"
$null = New-Item -ItemType Directory -Force $serverDir
Copy-Item -Path (Join-Path $serverSource.DirectoryName "*") -Destination $serverDir -Recurse -Force
Copy-Item -LiteralPath $licensePath -Destination (Join-Path $serverDir "LICENSE") -Force
$serverExe = Join-Path $serverDir "llama-server.exe"
if (-not (Test-Path $serverExe)) { throw "Could not stage llama-server.exe and its runtime libraries." }

$stdout = Join-Path $work "llama-server.stdout.log"
$stderr = Join-Path $work "llama-server.stderr.log"
$argList = @(
  "--model", "`"$modelPath`"", "--mmproj", "`"$projectorPath`"",
  "--host", "127.0.0.1", "--port", "11435", "--ctx-size", "2048"
)
$server = Start-Process -FilePath $serverExe -ArgumentList $argList -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr
try {
  $ready = $false
  for ($attempt = 0; $attempt -lt 240; $attempt++) {
    if ($server.HasExited) { throw "llama-server exited early; inspect $stderr" }
    try {
      $health = Invoke-RestMethod -Uri "http://127.0.0.1:11435/health" -TimeoutSec 3
      if ($health.status -eq "ok") { $ready = $true; break }
    } catch { }
    Start-Sleep -Seconds 1
  }
  if (-not $ready) { throw "llama-server did not become ready; inspect $stderr" }

  $chatBody = @{
    model = "smolvlm-256m-q8"
    messages = @(@{ role = "user"; content = "Reply with only the result of 2 + 2." })
    max_tokens = 24
    stream = $false
  } | ConvertTo-Json -Depth 8
  $chat = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:11435/v1/chat/completions" -ContentType "application/json" -Body $chatBody -TimeoutSec 180
  $chatText = [string]$chat.choices[0].message.content
  if ([string]::IsNullOrWhiteSpace($chatText)) { throw "Text inference returned an empty answer." }

  $imagePath = Join-Path $repo "assets\tara-stars.iconset\icon_256x256.png"
if (-not (Test-Path $imagePath)) { throw "Expected Tara test image missing: $imagePath" }
  $imageData = [Convert]::ToBase64String([IO.File]::ReadAllBytes($imagePath))
  $visionBody = @{
    model = "smolvlm-256m-q8"
    messages = @(@{
      role = "user"
      content = @(
        @{ type = "text"; text = "Describe the main colors in this image in one short sentence." },
        @{ type = "image_url"; image_url = @{ url = "data:image/png;base64,$imageData" } }
      )
    })
    max_tokens = 64
    stream = $false
  } | ConvertTo-Json -Depth 10
  $vision = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:11435/v1/chat/completions" -ContentType "application/json" -Body $visionBody -TimeoutSec 180
  $visionText = [string]$vision.choices[0].message.content
  if ([string]::IsNullOrWhiteSpace($visionText)) { throw "Vision inference returned an empty answer." }

  [pscustomobject]@{
    Runtime = "llama.cpp b13098 Windows ARM64 CPU"
    ModelSha256 = Get-Sha256 $modelPath
    ProjectorSha256 = Get-Sha256 $projectorPath
    ChatReply = $chatText.Trim()
    VisionReply = $visionText.Trim()
    Result = "PASS"
  } | Format-List
} finally {
  if ($server -and -not $server.HasExited) { Stop-Process -Id $server.Id -Force }
}
