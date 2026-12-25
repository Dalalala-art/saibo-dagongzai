# Windows PowerShell 5.1+. No administrator privileges required.
[CmdletBinding(DefaultParameterSetName='Install')]
param(
    [Parameter(ParameterSetName='Platform')][switch]$PlatformOnly,
    [Parameter(ParameterSetName='Resolve')][switch]$ResolveOnly
)
$ErrorActionPreference = 'Stop'
$Repository = 'Dalalala-art/saibo-dagongzai'

function Select-SaiboPlatform([int]$Cpu, [int]$Build, [int]$ProductType) {
    if ($ProductType -ne 1 -or $Build -lt 17763) { throw 'Windows 10 (1809) or 11 required.' }
    if ($Cpu -eq 9) { return 'Windows x64' }
    if ($Cpu -eq 12 -and $Build -ge 22000) { return 'Windows 11 ARM64 (x64 emulation)' }
    throw 'No compatible installer for this Windows architecture.'
}

function Get-SaiboPlatform {
    if ($env:OS -ne 'Windows_NT') { throw 'Run on Windows only.' }
    # The architecture of the PowerShell process can differ from the CPU.
    $os = Get-CimInstance -ClassName Win32_OperatingSystem
    $cpu = Get-CimInstance -ClassName Win32_Processor | Select-Object -First 1
    return Select-SaiboPlatform $cpu.Architecture $os.BuildNumber $os.ProductType
}

function Select-SaiboAsset($Releases) {
    $candidates = foreach ($r in $Releases) {
        if ($r.draft -or $r.prerelease -or $r.tag_name -cnotmatch '\Av[0-9]+\.[0-9]+\.[0-9]+\z') { continue }
        $ver = $r.tag_name.Substring(1)
        $name = "SaiboStudio-$ver-Windows-x64-Setup.exe"
        $pair = @($r.assets | Where-Object { $_.name -ceq $name -or $_.name -ceq "$name.sha256" })
        if ($pair.Count) {
            [PSCustomObject]@{ Version = [version]$ver; Name = $name; Pair = $pair; Tag = $r.tag_name }
        }
    }
    $best = $candidates | Sort-Object Version -Descending | Select-Object -First 1
    if (-not $best) { throw 'No stable Windows x64 release found.' }
    $url = "https://github.com/$Repository/releases/download/$($best.Tag)/$($best.Name)"
    $hashes = foreach ($suffix in '', '.sha256') {
        $hit = @($best.Pair | Where-Object { $_.name -ceq ($best.Name + $suffix) })
        if ($hit.Count -ne 1 -or $hit[0].state -cne 'uploaded' -or
            $hit[0].browser_download_url -cne ($url + $suffix) -or
            $hit[0].digest -cnotmatch '\Asha256:([a-f0-9]{64})\z') {
            throw 'Incomplete or unverified GitHub release assets.'
        }
        $hit[0].digest.Substring(7)
    }
    return [PSCustomObject]@{
        Version = $best.Tag.Substring(1)
        Name = $best.Name
        Url = $url
        Digest = $hashes[0]
        ChecksumDigest = $hashes[1]
    }
}

function Get-SaiboRelease {
    $releases = @()
    $page = 1
    do {
        $uri = "https://api.github.com/repos/$Repository/releases?per_page=100&page=$page"
        $batch = Invoke-RestMethod -Uri $uri -UseBasicParsing -TimeoutSec 60 -UserAgent 'SaiboStudio-installer'
        $releases += $batch
        $page++
    } while ($batch.Count -eq 100)
    return Select-SaiboAsset $releases
}

function Assert-SaiboFiles($Asset, [string]$Path) {
    if ((Split-Path -Leaf $Path) -cne $Asset.Name) { throw 'Unexpected installer name.' }
    $sidecar = "$Path.sha256"
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $sidecar).Hash -ne $Asset.ChecksumDigest) {
        throw 'Checksum file digest mismatch.'
    }
    $expected = "$($Asset.Digest)  $($Asset.Name)"
    $line = [IO.File]::ReadAllText($sidecar)
    if ($line -cne $expected -and $line -cne "$expected`n" -and $line -cne "$expected`r`n") {
        throw 'Incorrect checksum or filename in checksum file.'
    }
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash -ne $Asset.Digest) {
        throw 'Installer digest mismatch.'
    }
}

function Get-SaiboInstallation {
    foreach ($base in 'SOFTWARE', 'SOFTWARE\WOW6432Node') {
        $key = "HKCU:\$base\Microsoft\Windows\CurrentVersion\Uninstall\DalalalaArt.SaiboStudio_is1"
        if (Test-Path -LiteralPath $key) { return Get-ItemProperty -LiteralPath $key }
    }
}

function Assert-SaiboDestination {
    if (Get-Process -Name SaiboStudio -ErrorAction SilentlyContinue) {
        throw 'Save your projects and quit SaiboStudio before installation.'
    }
    if ((Get-SaiboInstallation) -or (Test-Path -LiteralPath "$env:LOCALAPPDATA\Programs\SaiboStudio")) {
        throw 'Existing installation preserved. Confirm your upgrade plan before continuing.'
    }
}

function Install-SaiboStudio {
    $platform = Get-SaiboPlatform
    Write-Output $platform
    if ($PlatformOnly) { return }
    if (-not $ResolveOnly) { Assert-SaiboDestination }
    $asset = Get-SaiboRelease
    Write-Output "v$($asset.Version)" $asset.Url "SHA-256 $($asset.Digest)"
    if ($ResolveOnly) { return }

    $folder = Join-Path ([IO.Path]::GetTempPath()) ("saibo-" + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $folder | Out-Null
    $path = Join-Path $folder $asset.Name
    try {
        $ProgressPreference = 'SilentlyContinue'
        Invoke-WebRequest -UseBasicParsing -Uri "$($asset.Url).sha256" -OutFile "$path.sha256" -TimeoutSec 60
        Invoke-WebRequest -UseBasicParsing -Uri $asset.Url -OutFile $path -TimeoutSec 3600
        Assert-SaiboFiles $asset $path
        # Keep SmartScreen enabled, including when the downloader omits Mark of the Web.
        if (-not (Get-Item -LiteralPath $path -Stream Zone.Identifier -ErrorAction SilentlyContinue)) {
            Set-Content -LiteralPath $path -Stream Zone.Identifier -Encoding Ascii -Value "[ZoneTransfer]`r`nZoneId=3"
        }
        Assert-SaiboDestination
        $setup = Start-Process -FilePath $path -WorkingDirectory $folder -PassThru
        # Wait for Setup only. Its optional post-install launcher can stay open.
        $setup.WaitForExit()
        if ($setup.ExitCode -ne 0) { throw "Setup stopped, exit code $($setup.ExitCode)." }
        $installed = Get-SaiboInstallation
        if ($installed.DisplayVersion -ne $asset.Version -or -not $installed.InstallLocation -or
            -not (Test-Path -LiteralPath (Join-Path $installed.InstallLocation 'SaiboStudio.exe') -PathType Leaf)) {
            throw 'Installation could not be verified. Check the setup window and installation folder.'
        }
        Write-Output "Installed v$($asset.Version) in $($installed.InstallLocation)"
    } finally {
        Remove-Item -Force -Recurse -LiteralPath $folder
    }
}

if ($MyInvocation.InvocationName -ne '.') { Install-SaiboStudio }
