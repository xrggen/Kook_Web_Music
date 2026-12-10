param([string]$OutputName='KookMusicClientEdge-0.1.0-alpha.3')
# Required closeout: docs/release-workflow.md -> env/configs/workflows/post-release-env-cleanup.md.
$ErrorActionPreference='Stop'
if ($OutputName -notmatch '^[A-Za-z0-9_.-]+$') { throw 'Invalid output name' }
$repo=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$shared=(Resolve-Path (Join-Path (Split-Path (Split-Path $repo -Parent) -Parent) 'env')).Path
$dependencies=Join-Path $shared 'packages\kookmusic-v3-build-py313'
$scratch=Join-Path $shared ('codex_temp-script\client-edge-fixed-cloud-20261210\build-'+$OutputName)
$release=Join-Path $repo ('releases\'+$OutputName)
$archive=$release+'.zip'
if ((Test-Path -LiteralPath $release) -or (Test-Path -LiteralPath $archive)) { throw 'Destination already exists' }
if (-not (Test-Path -LiteralPath (Join-Path $shared 'dependency-inventory.json'))) { throw 'Shared inventory missing' }
if (-not (Test-Path -LiteralPath $dependencies)) { throw 'Compatible shared build dependencies missing' }
$python='C:\Program Files\Python313\python.exe'
$prior=@{PYTHONPATH=$env:PYTHONPATH;TEMP=$env:TEMP;TMP=$env:TMP;TMPDIR=$env:TMPDIR;PYINSTALLER_CONFIG_DIR=$env:PYINSTALLER_CONFIG_DIR;PYTHONDONTWRITEBYTECODE=$env:PYTHONDONTWRITEBYTECODE}
try {
    New-Item -ItemType Directory -Path $scratch,(Join-Path $scratch 'tmp'),$release -Force | Out-Null
    $env:PYTHONPATH=$dependencies
    $env:PYTHONDONTWRITEBYTECODE='1'
    $env:TEMP=$env:TMP=$env:TMPDIR=Join-Path $scratch 'tmp'
    $env:PYINSTALLER_CONFIG_DIR=Join-Path $shared 'cache\pyinstaller\kookmusic-client-edge'
    $version=& $python -B -m PyInstaller --version
    if ($LASTEXITCODE -ne 0 -or $version.Trim() -ne '6.16.0') { throw 'Expected shared PyInstaller 6.16.0' }
    Push-Location $repo
    try { & $python -B -m PyInstaller --noconfirm --distpath $release --workpath (Join-Path $scratch 'work') client_edge\portable.spec }
    finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
    & $python -B (Join-Path $repo 'scripts\check_client_edge_bundle.py') (Join-Path $release 'KookMusicClientEdge')
    if ($LASTEXITCODE -ne 0) { throw 'Bundle verification failed' }
    $readme=@'
gen Music - Windows Cloud Client 0.1.0 alpha 3

解压后运行 KookMusicClientEdge\KookMusicClientEdge.exe。
需要 Windows 10/11 x64 及 Microsoft Edge WebView2 Runtime。
Cloud 服务及账号认证已内置；填写 Cloud 用户名和密码，选择授权机器人、服务器与 KOOK 语音频道。
本程序仅发送云端控制命令，不托管 Bot，不播放本地音频，不启动 Node/FFmpeg/API 服务。
保持登录使用当前 Windows 用户的 DPAPI，不保存密码。
默认数据目录：%LOCALAPPDATA%\genMusic\client-edge；与 Edge 分开。
关闭本程序不停止远端播放。更新服务尚未接入。
'@
    Set-Content -LiteralPath (Join-Path $release 'README.txt') -Value $readme -Encoding utf8
    Compress-Archive -LiteralPath (Join-Path $release 'KookMusicClientEdge'),(Join-Path $release 'README.txt') -DestinationPath $archive -CompressionLevel Optimal
    $hash=(Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
    Set-Content -LiteralPath ($release+'.sha256') -Value ($hash+'  '+$OutputName+'.zip') -Encoding ascii
    Write-Output ('Release: '+$archive)
    Write-Output ('SHA256: '+$hash)
} finally {
    foreach ($name in $prior.Keys) { Set-Item -LiteralPath ('Env:'+ $name) -Value $prior[$name] }
}
