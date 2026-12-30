# GuitarTab Studio - Android offline APK build script (portable).
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File guitar-tab\android\build_apk.ps1
#
# Environment overrides:
#   GT_ANDROID_BUILD   build root (default: %LOCALAPPDATA%\AndroidBuild)
#   ANDROID_SDK_ROOT   Android SDK root (default: <build root>\sdk)
#   ANDROID_HOME       fallback SDK root
#   JAVA_HOME          JDK root (default: <build root>\jdk\<latest> or javac from PATH)
#   GT_ANDROID_VERSION_NAME / GT_ANDROID_VERSION_CODE  override manifest values

param(
    [string]$SdkRoot = $env:ANDROID_SDK_ROOT,
    [string]$BuildRoot = $env:GT_ANDROID_BUILD,
    [string]$JavaHome = $env:JAVA_HOME,
    [string]$VersionName = $env:GT_ANDROID_VERSION_NAME,
    [string]$VersionCode = $env:GT_ANDROID_VERSION_CODE
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path

if (-not $BuildRoot) {
    if ($env:ANDROID_BUILD_HOME) { $BuildRoot = $env:ANDROID_BUILD_HOME }
    elseif ($env:LOCALAPPDATA) { $BuildRoot = Join-Path $env:LOCALAPPDATA "AndroidBuild" }
    else { $BuildRoot = Join-Path $env:USERPROFILE "AndroidBuild" }
}
if (-not $SdkRoot) {
    if ($env:ANDROID_HOME) { $SdkRoot = $env:ANDROID_HOME }
    else { $SdkRoot = Join-Path $BuildRoot "sdk" }
}

$Dist = Join-Path (Split-Path -Parent $ProjectRoot) "dist"
$Manifest = Join-Path $ProjectRoot "AndroidManifest.xml"
$manifestText = Get-Content -Raw $Manifest

if (-not $VersionCode) {
    $VersionCode = [regex]::Match($manifestText, 'android:versionCode="([0-9]+)"').Groups[1].Value
}
if (-not $VersionName) {
    $VersionName = [regex]::Match($manifestText, 'android:versionName="([^"]+)"').Groups[1].Value
}
if (-not $VersionCode -or -not $VersionName) { throw "could not read versionCode/versionName from AndroidManifest.xml" }

$Platforms = Join-Path $SdkRoot "platforms"
if (Test-Path (Join-Path $Platforms "android-34")) {
    $AndroidJar = Join-Path $Platforms "android-34\android.jar"
} else {
    $Platform = Get-ChildItem $Platforms -Directory -ErrorAction Stop | Sort-Object Name -Descending | Select-Object -First 1
    if (-not $Platform) { throw "no Android platform found under $Platforms (install platforms;android-34)" }
    $AndroidJar = Join-Path $Platform.FullName "android.jar"
}

$BuildToolsDir = Join-Path $SdkRoot "build-tools"
$BuildTools = Get-ChildItem $BuildToolsDir -Directory -ErrorAction Stop | Sort-Object Name -Descending | Select-Object -First 1
if (-not $BuildTools) { throw "no build-tools found under $BuildToolsDir (install build-tools;34.0.0)" }
$BuildTools = $BuildTools.FullName
$Aapt2 = Join-Path $BuildTools "aapt2.exe"
$D8 = Join-Path $BuildTools "d8.bat"
$ZipAlign = Join-Path $BuildTools "zipalign.exe"
$ApkSigner = Join-Path $BuildTools "apksigner.bat"
$KeyStore = Join-Path $BuildRoot "debug.keystore"

if (-not $JavaHome) {
    $JdkFolder = Join-Path $BuildRoot "jdk"
    if (Test-Path $JdkFolder) {
        $Jdk = Get-ChildItem $JdkFolder -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending | Select-Object -First 1
        if ($Jdk) { $JavaHome = $Jdk.FullName }
    }
}
if (-not $JavaHome) {
    $JavacCommand = Get-Command javac.exe -ErrorAction SilentlyContinue
    if ($JavacCommand) { $JavaHome = Split-Path -Parent (Split-Path -Parent $JavacCommand.Source) }
}
if (-not $JavaHome) { throw "JDK not found. Set JAVA_HOME (JDK 17) or install one under $BuildRoot\jdk." }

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

$Www = Join-Path $ProjectRoot "assets\www"
Write-Host "==> stage www assets"
& (Join-Path $ProjectRoot "stage_www.ps1") -RepoRoot (Split-Path -Parent $ProjectRoot)
if (-not (Test-Path $Www)) { throw "staged www assets not found: $Www" }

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
& $Aapt2 link -o $BaseApk -I $AndroidJar --manifest $Manifest -R $ResZip --java $Gen --auto-add-overlay --min-sdk-version 24 --target-sdk-version 34 --version-code $VersionCode --version-name $VersionName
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

$OutApk = Join-Path $Dist ("GuitarTabStudio-android-{0}-offline.apk" -f $VersionName)
Write-Host "==> apksigner"
& $ApkSigner sign --ks $KeyStore --ks-key-alias androiddebugkey --ks-pass pass:android --key-pass pass:android --out $OutApk $Aligned
if ($LASTEXITCODE -ne 0) { throw "apksigner failed" }

Write-Host "==> verify"
& $ApkSigner verify --verbose $OutApk
& $Aapt2 dump badging $OutApk
$size = (Get-Item $OutApk).Length
$hash = (Get-FileHash -Algorithm SHA256 $OutApk).Hash.ToLowerInvariant()
Write-Host ("APK: {0} ({1} bytes)" -f $OutApk, $size)
Write-Host ("SHA256: {0}" -f $hash)
$sums = Join-Path $Dist "SHA256SUMS.txt"
$sumLines = @(("{0}  {1}" -f $hash, (Split-Path -Leaf $OutApk)))
# Keep checksums for sibling release artifacts (e.g. the standalone UI zip).
$uiZip = Join-Path $Dist "GuitarTabStudio-ui-standalone.zip"
if (Test-Path $uiZip) {
    $uiHash = (Get-FileHash -Algorithm SHA256 $uiZip).Hash.ToLowerInvariant()
    $sumLines += ("{0}  {1}" -f $uiHash, (Split-Path -Leaf $uiZip))
}
Set-Content -Path $sums -Value $sumLines -Encoding ASCII

# Keep the repository clean: staged www assets are reproducible.
if (Test-Path $Www) { Remove-Item $Www -Recurse -Force -ErrorAction SilentlyContinue }
