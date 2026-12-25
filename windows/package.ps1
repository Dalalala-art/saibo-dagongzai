$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$stage = 'D:\stage'
$out = 'D:\dist'
New-Item -ItemType Directory -Path $stage,$out | Out-Null
git archive -o D:\studio.zip HEAD
7z.exe x D:\studio.zip "-o$stage" -y -bd | Out-Null
Copy-Item "$env:STUDIO_CACHE\runtime" "$stage\runtime" -Recurse
Copy-Item ".\windows\Windows使用说明.txt" "$stage\Windows使用说明.txt"
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /platform:x64 /win32icon:windows\Studio.ico /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /codepage:65001 "/out:$stage\SaiboStudio.exe" windows\Launcher.cs windows\StudioUpdate.cs
# Force Unicode interpretation for the installer strings, regardless of the host locale.
Get-Content -Raw -Encoding utf8 windows/setup.iss | Set-Content -Encoding utf8BOM D:\setup.iss
& "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" /Qp "/DStage=$stage" "/O$out" D:\setup.iss
$exe = (Get-ChildItem $out -Filter '*.exe').FullName
$hash = (Get-FileHash -Algorithm SHA256 $exe).Hash.ToLower()
"$hash  $(Split-Path $exe -Leaf)" | Set-Content -Encoding ascii "$exe.sha256"
Write-Host "Installer SHA256 $hash"
