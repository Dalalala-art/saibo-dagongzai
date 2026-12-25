# Invoked only in a disposable Windows builder. No machine-wide setup.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$ProgressPreference = 'SilentlyContinue'
if (!$env:STUDIO_CACHE -or (Test-Path "$env:STUDIO_CACHE\runtime")) {throw 'Set STUDIO_CACHE to an empty directory'}
$rt = "$env:STUDIO_CACHE\runtime"
$licenses = "$rt\notices"
$work = "$env:RUNNER_TEMP\assemble"
New-Item -ItemType Directory -Force $licenses,$work,"$rt\node" | Out-Null
function Get-VerifiedFile($uri,$dest,$expected) {
  curl.exe -fsSL --retry 3 --retry-delay 3 --proto '=https' --proto-redir '=https' "$uri" -o "$dest"
  if ((Get-FileHash -Algorithm SHA256 $dest).Hash -ne $expected) {throw "Checksum mismatch for $uri"}
}

Write-Host 'Preparing Python for x64 and bundled wheels'
nuget install python -Version 3.12.10 -OutputDirectory $work -Source 'https://api.nuget.org/v3/index.json' -NonInteractive -ExcludeVersion -DirectDownload -NoCache -Verbosity quiet
Move-Item "$work\python\tools" "$rt\python"
$python = "$rt\python\python.exe"
& $python -m ensurepip --default-pip
& $python -m pip install --disable-pip-version-check --no-compile --only-binary=:all: --no-cache-dir --quiet 'numpy==2.2.6' 'Pillow>=11,<13' 'faster-whisper>=1.2,<2' 'opencv-python-headless==4.12.0.88' 'pillow-heif>=1.0,<2'
& $python -m pip freeze --all | Set-Content -Encoding utf8 "$licenses\python-wheels.txt"
# Collect upstream notices in addition to the wheel metadata in site-packages.
Get-ChildItem "$rt\python" -File -Filter 'LICENSE*' | Copy-Item -Destination $licenses
$redist = Get-ChildItem "$env:ProgramFiles\Microsoft Visual Studio\2022" -Recurse -Directory -Filter 'Microsoft.VC143.CRT' -ErrorAction SilentlyContinue | Where-Object { $_.FullName -match '\\x64\\Microsoft.VC143.CRT$' -and $_.FullName -notmatch 'onecore|Spectre' } | Sort-Object FullName -Descending | Select-Object -First 1
if ($redist) {
  Copy-Item "$($redist.FullName)\*.dll" "$rt\python" -Force
} else {throw 'Missing redistributable VC runtime'}
Write-Host 'Preparing Node.js and isolated Playwright Chromium'
$node = (Get-Command node.exe).Source
Copy-Item $node "$rt\node\node.exe"
$nv = & $node -v
curl.exe -fsSL --retry 3 "https://raw.githubusercontent.com/nodejs/node/$nv/LICENSE" -o "$licenses\Node-LICENSE.txt"
npm.cmd install --prefix "$rt\node" --no-audit --no-fund --ignore-scripts playwright@1.60.0
$env:PLAYWRIGHT_BROWSERS_PATH="$rt\browser"
& "$rt\node\node.exe" "$rt\node\node_modules\playwright\cli.js" install chromium --only-shell
Write-Host 'Preparing Codex including the Windows command runner'
$cx='https://github.com/openai/codex/releases/download/rust-v0.180.0/codex-npm-win32-x64-0.180.0.tgz'
Get-VerifiedFile $cx "$work\codex.tgz" 'a268036769577a16341c3adfa83671ad659d18e955f8293ef803ef8ada7774ed'
tar -xzf "$work\codex.tgz" -C "$work"
$cli=Get-ChildItem "$work\package" -Recurse -File -Filter 'codex.exe' | Select-Object -First 1
if (!$cli) {Get-ChildItem "$work\package" -Recurse | Select-Object -First 40; throw 'Codex executable not found'}
Copy-Item $cli.Directory.FullName "$rt\codex" -Recurse
$rg=Get-ChildItem "$work\package" -Recurse -File -Filter 'rg.exe' | Select-Object -First 1
if ($rg) {Copy-Item $rg.FullName "$rt\codex\rg.exe" -Force}
foreach ($item in 'LICENSE','NOTICE') {
  curl.exe -fsSL --retry 3 "https://raw.githubusercontent.com/openai/codex/rust-v0.180.0/$item" -o "$licenses\Codex-$item.txt"
}
Get-ChildItem "$rt\codex" -Name
Get-ChildItem "$rt" -Recurse -File | Measure-Object -Property Length -Sum
