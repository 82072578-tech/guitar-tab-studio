# GuitarTab Studio - Android offline APK build script.
# Usage: powershell -ExecutionPolicy Bypass -File guitar-tab\android\build_apk.ps1
param(
    [string]$SdkRoot = "C:\Users\82072\AppData\Local\AndroidBuild\sdk",
    [string]$BuildRoot = "C:\Users\82072\AppData\Local\AndroidBuild"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Dist = Join-Path (Split-Path -Parent $ProjectRoot) "dist"
$AndroidJar = Join-Path $SdkRoot "platforms\android-34\android.jar"
$BuildTools = Join-Path $SdkRoot "build-tools\34.0.0"
$Aapt2 = Join-Path $BuildTools "aapt2.exe"
$D8 = Join-Path $BuildTools "d8.bat"
$ZipAlign = Join-Path $BuildTools "zipalign.exe"
$ApkSigner = Join-Path $BuildTools "apksigner.bat"
$KeyStore = Join-Path $BuildRoot "debug.keystore"
$JdkRoot = Join-Path $BuildRoot "jdk"
$JavaHome = Get-ChildItem $JdkRoot -Directory -ErrorAction Stop | Sort-Object Name -Descending | Select-Object -First 1 | ForEach-Object { $_.FullName }
$env:JAVA_HOME = $JavaHome
$env:PATH = "$JavaHome\bin;$env:PATH"

foreach ($missing in @($AndroidJar, $Aapt2, $D8, $ZipAlign, $ApkSigner)) {
    if (-not (Test-Path $missing)) { throw "missing build component: $missing" }
}
$Javac = Join-Path $JavaHome "bin\javac.exe"
$KeyTool = Join-Path $JavaHome "bin\keytool.exe"
foreach ($tool in @($Javac, $KeyTool)) {
    if (-not (Test-Path $tool)) { throw "missing JDK tool: $tool" }
}

$Work = Join-Path $BuildRoot "apk-work"
if (Test-Path $Work) { Remove-Item $Work -Recurse -Force }
New-Item -ItemType Directory -Force $Work, $Dist | Out-Null

Write-Host "==> stage www assets"
& (Join-Path $ProjectRoot "stage_www.ps1") -RepoRoot (Split-Path -Parent $ProjectRoot)

$ResZip = Join-Path $Work "res.zip"
$BaseApk = Join-Path $Work "base.apk"
$Aligned = Join-Path $Work "aligned.apk"
$Gen = Join-Path $Work "gen"
$Classes = Join-Path $Work "classes"
$Dex = Join-Path $Work "dex"
New-Item -ItemType Directory -Force $Gen, $Classes, $Dex | Out-Null

Write-Host "==> aapt2 compile"
& $Aapt2 compile --dir (Join-Path $ProjectRoot "res") -o $ResZip
if ($LASTEXITCODE -ne 0) { throw "aapt2 compile failed" }

Write-Host "==> aapt2 link"
& $Aapt2 link -o $BaseApk -I $AndroidJar --manifest (Join-Path $ProjectRoot "AndroidManifest.xml") -R $ResZip --java $Gen --auto-add-overlay --min-sdk-version 24 --target-sdk-version 34 --version-code 4 --version-name "2.2"
if ($LASTEXITCODE -ne 0) { throw "aapt2 link failed" }

Write-Host "==> javac"
$Sources = @(Join-Path $Gen "com\guitartab\studio\R.java")
$Sources += Get-ChildItem (Join-Path $ProjectRoot "java\com\guitartab\studio") -Filter *.java | ForEach-Object { $_.FullName }
& $Javac -encoding UTF-8 -source 8 -target 8 -Xlint:-options -classpath $AndroidJar -d $Classes @Sources
if ($LASTEXITCODE -ne 0) { throw "javac failed" }

Write-Host "==> d8"
$ClassFiles = Get-ChildItem (Join-Path $Classes "com\guitartab\studio") -Filter *.class -Recurse | ForEach-Object { $_.FullName }
& $D8 --lib $AndroidJar --min-api 24 --output $Dex @ClassFiles
if ($LASTEXITCODE -ne 0) { throw "d8 failed" }

Write-Host "==> add classes.dex and www assets"
Add-Type -AssemblyName System.IO.Compression.FileSystem
$Zip = [System.IO.Compression.ZipFile]::Open($BaseApk, 'Update')
try {
    [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($Zip, (Join-Path $Dex "classes.dex"), "classes.dex") | Out-Null
    $Www = Join-Path $ProjectRoot "assets\www"
    $WwwLen = $Www.Length + 1
    Get-ChildItem $Www -Recurse -File | ForEach-Object {
        $rel = $_.FullName.Substring($WwwLen) -replace '\\', '/'
        $entry = "assets/www/" + $rel
        [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($Zip, $_.FullName, $entry, [System.IO.Compression.CompressionLevel]::Optimal) | Out-Null
    }
} finally {
    $Zip.Dispose()
}
if (-not $?) { throw "failed to add payload" }

Write-Host "==> zipalign"
& $ZipAlign -f 4 $BaseApk $Aligned
if ($LASTEXITCODE -ne 0) { throw "zipalign failed" }

if (-not (Test-Path $KeyStore)) {
    Write-Host "==> create debug keystore"
    & $KeyTool -genkeypair -keystore $KeyStore -storepass android -alias androiddebugkey -keypass android -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=Android Debug,O=Android,C=US" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "keytool failed" }
}

$OutApk = Join-Path $Dist "GuitarTabStudio-android-2.2-offline.apk"
Write-Host "==> apksigner"
& $ApkSigner sign --ks $KeyStore --ks-key-alias androiddebugkey --ks-pass pass:android --key-pass pass:android --out $OutApk $Aligned
if ($LASTEXITCODE -ne 0) { throw "apksigner failed" }

Write-Host "==> verify"
& $ApkSigner verify --verbose $OutApk
& $Aapt2 dump badging $OutApk
$size = (Get-Item $OutApk).Length
Write-Host ("APK: {0} ({1} bytes)" -f $OutApk, $size)
