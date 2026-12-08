param(
    [string]$OutputName = "KookMusicV3-portable-alpha1.14"
)

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$sharedEnvParent = Split-Path (Split-Path $repo -Parent) -Parent
$sharedEnv = (Resolve-Path (Join-Path $sharedEnvParent "env")).Path
$buildDependencyRoot = Join-Path $sharedEnv "packages\kookmusic-v3-build-py313"
$mediaManifest = Get-Content -LiteralPath (Join-Path $repo 'desktop\ffmpeg-runtime.json') -Raw | ConvertFrom-Json
$mediaRoot = Join-Path $sharedEnv ("components\ffmpeg\" + $mediaManifest.component_folder)
if (-not (Test-Path -LiteralPath $mediaRoot -PathType Container)) { throw 'Approved shared FFmpeg component is missing' }
$workRoot = Join-Path $sharedEnv "codex_temp-script\kookmusic-v3-portable-alpha114-20261208"
$workPath = Join-Path $workRoot "pyinstaller-work"
$tempPath = Join-Path $workRoot "tmp"
$pyinstallerCache = Join-Path $sharedEnv "cache\pyinstaller\kookmusic-v3"
$releaseRoot = Join-Path $repo "releases"
$releasePath = Join-Path $releaseRoot $OutputName
$bundlePath = Join-Path $releasePath "KookMusicV3"
$archivePath = Join-Path $releaseRoot "$OutputName.zip"
$hashPath = Join-Path $releaseRoot "$OutputName.sha256"
$readmePath = Join-Path $releasePath "README.txt"

if (-not (Test-Path -LiteralPath $buildDependencyRoot -PathType Container)) {
    throw "PyInstaller shared build dependency is missing: $buildDependencyRoot"
}
if (-not (Test-Path -LiteralPath (Join-Path $sharedEnv "dependency-inventory.json") -PathType Leaf)) {
    throw "Shared dependency inventory is missing."
}
if ((Test-Path -LiteralPath $releasePath) -or (Test-Path -LiteralPath $archivePath) -or (Test-Path -LiteralPath $hashPath)) {
    throw "Release destination already exists; choose a new OutputName to preserve prior artifacts."
}

$pythonCommand = Get-Command python -ErrorAction Stop
$python = $pythonCommand.Source
$version = & $python --version 2>&1
if ($LASTEXITCODE -ne 0 -or $version -notmatch "^Python 3\.13\.") {
    throw "Build requires the existing compatible Python 3.13 runtime; found: $version"
}

New-Item -ItemType Directory -Path $releasePath -Force | Out-Null
New-Item -ItemType Directory -Path $workPath -Force | Out-Null
New-Item -ItemType Directory -Path $tempPath -Force | Out-Null
New-Item -ItemType Directory -Path $pyinstallerCache -Force | Out-Null

$oldPythonPath = $env:PYTHONPATH
$oldTemp = $env:TEMP
$oldTmp = $env:TMP
$oldPyInstallerConfig = $env:PYINSTALLER_CONFIG_DIR
$oldMediaRoot = $env:KOOKMUSIC_BUILD_FFMPEG_DIR
try {
    $env:PYTHONPATH = $buildDependencyRoot
    $env:TEMP = $tempPath
    $env:TMP = $tempPath
    $env:PYINSTALLER_CONFIG_DIR = $pyinstallerCache
    $env:KOOKMUSIC_BUILD_FFMPEG_DIR = $mediaRoot
    $pyinstallerVersion = & $python -m PyInstaller --version
    if ($LASTEXITCODE -ne 0 -or $pyinstallerVersion.Trim() -ne "6.16.0") {
        throw "Build requires PyInstaller 6.16.0 in the shared target; found: $pyinstallerVersion"
    }
    $webStackVersions = & $python -c "import importlib.metadata as m; print('|'.join(m.version(n) for n in ('Flask','Werkzeug','Jinja2','requests')))"
    if ($LASTEXITCODE -ne 0 -or $webStackVersions.Trim() -ne "3.1.3|3.1.9|3.1.6|2.34.2") {
        throw "Portable Web stack versions do not match desktop/requirements-portable.txt: $webStackVersions"
    }
    Push-Location $repo
    try {
        & $python -m PyInstaller --noconfirm --clean --workpath $workPath --distpath $releasePath (Join-Path $repo "desktop\portable.spec")
        if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }
    } finally {
        Pop-Location
    }
} finally {
    $env:PYTHONPATH = $oldPythonPath
    $env:TEMP = $oldTemp
    $env:TMP = $oldTmp
    $env:PYINSTALLER_CONFIG_DIR = $oldPyInstallerConfig
    $env:KOOKMUSIC_BUILD_FFMPEG_DIR = $oldMediaRoot
}

$executable = Join-Path $bundlePath "KookMusicV3.exe"
if (-not (Test-Path -LiteralPath $executable -PathType Leaf)) {
    throw "Portable executable is missing: $executable"
}
$selfCheck = Start-Process -FilePath $executable -ArgumentList "--self-check" -WorkingDirectory $bundlePath -WindowStyle Hidden -Wait -PassThru
if ($selfCheck.ExitCode -ne 0) { throw "Frozen application self-check failed with exit code $($selfCheck.ExitCode)" }

$requiredPackageFiles = @(
    "_internal\LICENSE",
    "_internal\windows\ffmpeg\bin\ffmpeg.exe",
    "_internal\windows\ffmpeg\bin\ffprobe.exe",
    "_internal\windows\ffmpeg\LICENSE.txt",
    "_internal\windows\ffmpeg\ffmpeg-NOTICE.txt",
    "_internal\desktop\ui\index.html",
    "_internal\desktop\ui\app.css",
    "_internal\desktop\ui\app.js",
    "_internal\desktop\ui\playback-clock.js",
    "_internal\desktop\ui\mobile-model.js",
    "_internal\windows\static\js\favorites.js",
    "_internal\windows\static\css\favorites.css",
    "_internal\windows\static\vendor\manifest.json",
    "_internal\windows\static\vendor\README.md",
    "_internal\windows\static\vendor\bootstrap-5.3.0\LICENSE",
    "_internal\windows\static\vendor\bootstrap-icons-1.10.0\LICENSE.md",
    "_internal\windows\static\vendor\bootstrap-5.3.0\bootstrap.min.css",
    "_internal\windows\static\vendor\bootstrap-icons-1.10.0\bootstrap-icons.css",
    "_internal\windows\static\vendor\bootstrap-icons-1.10.0\fonts\bootstrap-icons.woff2"
)
foreach ($relativePath in $requiredPackageFiles) {
    $requiredPath = Join-Path $bundlePath $relativePath
    if (-not (Test-Path -LiteralPath $requiredPath -PathType Leaf)) {
        throw "Required product asset is missing: $relativePath"
    }
}

$sourceReadme = Join-Path $repo "docs\portable-testing.md"
$guide = (Get-Content -LiteralPath $sourceReadme -Raw).Split('## 本机验收与收尾')[0].TrimEnd()
Set-Content -LiteralPath $readmePath -Value $guide -Encoding utf8

$forbiddenNames = @(".env", "bootstrap-admin.json", "control.db", "edge_config.db", "edge-agent.dpapi", "local-settings.dpapi", "web-secret.dpapi")
$forbiddenExtensions = @(".log", ".db", ".sqlite", ".sqlite3", ".pem", ".pfx", ".p12", ".key", ".ppk", ".secret", ".dpapi", ".session", ".kmlogin")
$forbiddenDirectoryNames = @("Cookie", "userdata", "data", "logs", "credentials", "secrets")
$packageFiles = Get-ChildItem -LiteralPath $bundlePath -Recurse -File -Force
$packageDirectories = Get-ChildItem -LiteralPath $bundlePath -Recurse -Directory -Force
foreach ($item in $packageFiles) {
    if ($item.Name -in $forbiddenNames -or $item.Extension -in $forbiddenExtensions) {
        throw "Protected runtime-shaped file found in portable output: $($item.Name)"
    }
}
foreach ($item in $packageDirectories) {
    if ($item.Name -in $forbiddenDirectoryNames) {
        throw "Protected runtime directory found in portable output: $($item.Name)"
    }
}

Compress-Archive -LiteralPath (Join-Path $releasePath "KookMusicV3"), $readmePath -DestinationPath $archivePath -CompressionLevel Optimal
$archiveHash = (Get-FileHash -LiteralPath $archivePath -Algorithm SHA256).Hash.ToLowerInvariant()
Set-Content -LiteralPath $hashPath -Value "$archiveHash  $([IO.Path]::GetFileName($archivePath))" -Encoding ascii

Write-Output "Portable package: $archivePath"
Write-Output "SHA256: $archiveHash"
Write-Output "Folder: $bundlePath"
