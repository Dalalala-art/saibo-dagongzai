# Test the installed files, including a non-ASCII path. No personal input or account.
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
$exe = (Get-ChildItem 'D:\dist' -Filter '*.exe').FullName
$root = 'D:\安装 验证\Studio'
$homeDir = "$env:LOCALAPPDATA\SaiboStudio"
$env:SAIBO_HOME=$homeDir
$env:PYTHONUTF8='1'
$env:PYTHONIOENCODING='utf-8'
$env:PYTHONDONTWRITEBYTECODE='1'
function Install-Release {
  $p=Start-Process -FilePath $exe -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR=`"$root`" /LOG=D:\install.log" -Wait -PassThru
  if ($p.ExitCode -ne 0) {Get-Content D:\install.log -Tail 16;throw "Installer returned $($p.ExitCode)"}
}
function Invoke-DesktopTest {
  $app = Start-Process -FilePath "$root\SaiboStudio.exe" -ArgumentList '--smoke-test' -Wait -PassThru
  if ($app.ExitCode -ne 0) {
    Get-Content "$homeDir\launcher.log" -Tail 18 -ErrorAction SilentlyContinue
    throw "Desktop test returned $($app.ExitCode)"
  }
  Write-Host 'Launcher and loopback health OK'
}
& "$PSScriptRoot\verify-update.ps1" -Setup $exe -Root $root -HomeDir $homeDir
Set-Location $root
Invoke-DesktopTest
$rt="$root\runtime"
$py="$rt\python\python.exe"
$env:CYBERSTUDIO_NODE_MODULES="$rt\node\node_modules"
$env:NODE_PATH=$env:CYBERSTUDIO_NODE_MODULES
$env:PLAYWRIGHT_BROWSERS_PATH="$rt\browser"
$env:PYTHONPATH="$root\赛博打工崽\workbench;$root\templates\medical-tablet"
$env:PATH="$rt\python;$rt\node;$rt\codex;$homeDir\tools\ffmpeg-9.1;$env:WINDIR\System32;$env:WINDIR"
& $py -B windows\start.py --verify
& $py -B tests\smoke.py
& $py -B tests\windows_files.py
& $py -B tests\windows_portal.py
& $py -B windows\start.py --verify-media
& $py -B tests\windows_render.py
Write-Host 'Real Windows render OK'
& $py -B tests/bundled_media.py
& $py -B tests/publishing.py
& $py -B tests/rough_media.py
& $py -B tests/rough_jobs.py
& $py -B tests/materials_builtin.py
& $py -B tests/cover_analysis.py
Set-Location 'D:\'
Set-Content "$homeDir\jobs\persistence.check" 'retained'
Install-Release
Invoke-DesktopTest
if ((Get-Content -LiteralPath "$homeDir\审片沉淀.md" -Raw).Trim() -ne '新版审片配置') {throw 'User review preferences overwritten'}
Write-Host 'Windows upgrade preserved existing review preferences across restarts'
# The synthetic old file is not owned by Inno. Remove our known fixture only,
# so the pre-existing uninstall test can also assert the program folder is gone.
$fixturePath = Join-Path $root '赛博打工崽\审片沉淀.md'
if ((Get-Content -LiteralPath $fixturePath -Raw).Trim() -ne '用户旧版审片配置') {throw 'Unexpected fixture change'}
Remove-Item -LiteralPath $fixturePath
$unins=Start-Process "$root\unins000.exe" -ArgumentList '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART' -Wait -PassThru
if ($unins.ExitCode -or (Test-Path "$root\SaiboStudio.exe") -or !(Test-Path "$homeDir\jobs\persistence.check")) {throw 'Uninstall or data retention failed'}
Write-Host 'Installation, repair and uninstall retention OK'
