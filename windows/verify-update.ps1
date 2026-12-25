# CI-only. Make a minimal, older installation in the disposable builder.
# Its fake Python process exercises the same Job Object / stdout / exit protocol.
param([string]$Setup, [string]$Root, [string]$HomeDir)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
if ($env:GITHUB_ACTIONS -ne 'true' -or $Root -ne 'D:\安装 验证\Studio') { throw 'Windows runner only' }
$fixture = Join-Path $env:RUNNER_TEMP 'saibo-upgrade'
$old = "$fixture\old"
$compiler = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
$version = '1.5.0'
$from = '1.4.0'
New-Item -Type Directory -Path "$old\windows","$old\runtime\python" -Force | Out-Null
Copy-Item "$PSScriptRoot\Studio.ico" "$old\windows\Studio.ico"
Set-Content "$old\windows\start.py" '# offline handoff fixture'
Set-Content "$old\Windows使用说明.txt" 'Test fixture'
@'
using System;
using System.Diagnostics;
class Fixture {
    static int Main() {
        System.Threading.Thread.Sleep(500);
        int id = Int32.Parse(Environment.GetEnvironmentVariable("SAIBO_LAUNCHER_PID"));
        using (var app = Process.GetProcessById(id))
            if (app.ProcessName != "SaiboStudio") return 2;
        Console.WriteLine(Environment.GetEnvironmentVariable("TEST_HANDOFF"));
        return Int32.Parse(Environment.GetEnvironmentVariable("TEST_EXIT"));
    }
}
'@ | Set-Content "$fixture\fake.cs" -Encoding ascii
& $compiler /nologo /target:exe /platform:x64 "/out:$old\runtime\python\python.exe" "$fixture\fake.cs"
(Get-Content "$PSScriptRoot\Launcher.cs" -Raw -Encoding utf8).Replace($version,$from) |
    Set-Content -Encoding utf8BOM "$fixture\Launcher.cs"
& $compiler /nologo /target:winexe /platform:x64 "/win32icon:$old\windows\Studio.ico" /define:UPDATE_PROOF /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /codepage:65001 "/out:$old\SaiboStudio.exe" "$fixture\Launcher.cs" "$PSScriptRoot\StudioUpdate.cs"
(Get-Content "$PSScriptRoot\setup.iss" -Raw -Encoding utf8).Replace($version,$from) |
    Set-Content -Encoding utf8BOM "$fixture\old.iss"
& "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" /Qp "/DStage=$old" "/O$fixture" "$fixture\old.iss"
$oldSetup = "$fixture\SaiboStudio-$from-Windows-x64-Setup.exe"
$p = Start-Process $oldSetup -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR=`"$Root`"" -PassThru -Wait
if ($p.ExitCode) { throw 'Fixture install failed' }
$nonce = [guid]::NewGuid().ToString('N')
$stage = "$HomeDir\updates\$nonce"
New-Item -ItemType Directory -Path $stage -Force | Out-Null
$name = "SaiboStudio-$version-Windows-x64-Setup.exe"
$expected = (Get-FileHash -Algorithm SHA256 -LiteralPath $Setup).Hash.ToLowerInvariant()
$line = "SAIBO_UPDATE $nonce $version $expected"
$job = [guid]::NewGuid().ToString('N')
$checks = @{}
foreach ($path in @("jobs\jobs\$job\state.json",'jobs\uploads\fixture\source.dat','exports\saved.dat',
        'media\doctor_bgm\user-track.dat','media\doctor_sfx\user-sfx.dat','tools\keep.dat',
        'models\keep.dat')) {
    $dest = Join-Path $HomeDir $path
    New-Item -ItemType Directory -Path (Split-Path $dest) -Force | Out-Null
    if (Test-Path -LiteralPath $dest) { throw "Unexpected preexisting file $path" }
    $text = if ($path.EndsWith('state.json')) {
        @{ id=$job; status='saved'; historical=$true; parts=@{}; title='测试项目' } | ConvertTo-Json
    } else { "Personal data sentinel $path" }
    Set-Content -LiteralPath $dest -Encoding utf8NoBOM -Value $text
    $checks[$dest] = (Get-FileHash -Algorithm SHA256 -LiteralPath $dest).Hash
}
$legacy = Join-Path $Root '赛博打工崽\审片沉淀.md'
New-Item -ItemType Directory -Path (Split-Path $legacy) -Force | Out-Null
Set-Content -LiteralPath $legacy -Encoding utf8NoBOM -Value '用户旧版审片配置'
$checks[$legacy] = (Get-FileHash -LiteralPath $legacy).Hash
$checks[(Join-Path $HomeDir '审片沉淀.md')] = $checks[$legacy]
function Test-Handoff([string]$Data, [int]$Code, [int]$ExpectedExit) {
    $env:TEST_HANDOFF = $Data
    $env:TEST_EXIT = [string]$Code
    $p = Start-Process -FilePath "$Root\SaiboStudio.exe" -ArgumentList '--smoke-test' -PassThru
    if (!$p.WaitForExit(60000) -or $p.ExitCode -ne $ExpectedExit) {
        Get-Content "$HomeDir\launcher.log" -Tail 25 -ErrorAction SilentlyContinue
        throw "Fixture exit $($p.ExitCode), expected $ExpectedExit"
    }
    if ($ExpectedExit -and (Test-Path "$stage\SaiboStudio.Update.exe")) { throw 'Unsafe handoff accepted' }
}
Set-Content "$stage\$name" 'bad digest'
Test-Handoff $line 0 3
Test-Handoff "$line`n$line" 77 1
Test-Handoff ($line.Replace($nonce,'..\outside')) 77 1
Test-Handoff ($line.Replace($version,$from)) 77 1
Test-Handoff $line 77 1
Copy-Item -LiteralPath $Setup -Destination "$stage\$name" -Force
Test-Handoff $line 77 0
Remove-Item Env:TEST_HANDOFF, Env:TEST_EXIT
$finish = (Get-Date).AddMinutes(6)
do {
    Start-Sleep -Seconds 1
    $log = Get-Content "$HomeDir\launcher.log" -Encoding utf8 -Raw
    if ($log.Contains('更新未完成：')) { break }
    if ($log.Contains("更新后已启动 Windows $version") -and !(Test-Path "$stage\$name")) { break }
} while ((Get-Date) -lt $finish)
if (!$log.Contains("更新后已启动 Windows $version") -or !$log.Contains('本机服务就绪。') -or (Test-Path "$stage\$name")) {
    Get-Content "$HomeDir\launcher.log" -Tail 25
    throw 'Did not complete a verified update and fresh launch'
}
if ((Get-Content -LiteralPath "$stage\origin-test.bin" -Stream Zone.Identifier -Raw) -notmatch 'ZoneId=3') {
    throw 'Internet marker missing'
}
if ((Get-FileHash "$Root\SaiboStudio.exe").Hash -ne (Get-FileHash 'D:\stage\SaiboStudio.exe').Hash) {
    throw 'The running target does not match the packaged binary'
}
foreach ($file in $checks.Keys) {
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash -ne $checks[$file]) { throw "Changed user file $file" }
}
Write-Host "PASS: fixture $from to packaged $version, job handoff, guards, update, health, restart, data retention"
Set-Content -LiteralPath "$HomeDir\审片沉淀.md" -Encoding utf8NoBOM -Value '新版审片配置'
Write-Host 'Legacy review migrated without changing original'
