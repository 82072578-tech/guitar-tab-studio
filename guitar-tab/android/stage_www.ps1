# GuitarTab Studio - stage web assets for the Android offline APK.
# Copies canonical frontend/backend/assets into android/assets/www and
# removes development-only test pages so they never enter the APK.
param(
    [string]$RepoRoot = ""
)

$ErrorActionPreference = "Stop"
$AndroidRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
if ([string]::IsNullOrWhiteSpace($RepoRoot)) {
    $RepoRoot = Split-Path -Parent $AndroidRoot
}
$Frontend = Join-Path $RepoRoot "frontend"
$Backend = Join-Path $RepoRoot "backend"
$Assets = Join-Path $RepoRoot "assets"
$Www = Join-Path $AndroidRoot "assets\www"

if (Test-Path $Www) { Remove-Item $Www -Recurse -Force }
foreach ($dir in @($Www, (Join-Path $Www "static"), (Join-Path $Www "backend"), (Join-Path $Www "assets"))) {
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
}

# 1) frontend (single source of truth)
$frontendFiles = @("styles.css", "app.js", "offline.js", "manifest.webmanifest", "demo.wav")
foreach ($name in $frontendFiles) {
    $source = Join-Path $Frontend $name
    if (-not (Test-Path $source)) { throw "missing frontend file: $source" }
    Copy-Item $source (Join-Path $Www "static\$name") -Force
}
Copy-Item (Join-Path $Frontend "index.html") (Join-Path $Www "index.html") -Force
foreach ($icon in @("icon-192.png", "icon-512.png", "icon-512-maskable.png", "apple-touch-icon.png")) {
    Copy-Item (Join-Path $Frontend $icon) (Join-Path $Www "static\$icon") -Force
}

# 2) backend modules (Pipeline sources used by Pyodide)
$backendFiles = @(
    "__init__.py", "constants.py", "frames.py", "denoise.py", "onset.py", "pitch.py", "tab.py", "techniques.py",
    "chords.py", "effects.py", "pipeline.py", "offline_entry.py",
    "audio_io.py", "transcribe.py", "benchmark.py",
    "pdf_export.py", "pdf_font.py"
)
foreach ($name in $backendFiles) {
    $source = Join-Path $Backend $name
    if (-not (Test-Path $source)) { throw "missing backend file: $source" }
    Copy-Item $source (Join-Path $Www "backend\$name") -Force
}

# 3) demo audio (electric + acoustic)
foreach ($demo in @("demo_riff.wav", "demo_acoustic.wav")) {
    Copy-Item (Join-Path $Assets $demo) (Join-Path $Www "assets\$demo") -Force
}

# 3.5) Pyodide runtime + numpy wheel (offline engine)
$PyodideSource = Join-Path $AndroidRoot "pyodide"
if (-not (Test-Path $PyodideSource)) { throw "missing Pyodide distribution: $PyodideSource" }
$PyodideTarget = Join-Path $Www "pyodide"
New-Item -ItemType Directory -Force -Path $PyodideTarget | Out-Null
Get-ChildItem $PyodideSource -File | Copy-Item -Destination $PyodideTarget -Force

# 4) remove development-only pages and golden data
foreach ($temp in @("test-pyodide.html", "test-offline.html", "test-golden.json")) {
    $path = Join-Path $Www $temp
    if (Test-Path $path) { Remove-Item $path -Force }
}

$files = Get-ChildItem $Www -Recurse -File
$total = ($files | Measure-Object -Property Length -Sum).Sum
Write-Host ("www ready: {0} files, {1:N1} MB" -f $files.Count, ($total / 1MB))
