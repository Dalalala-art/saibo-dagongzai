# Offline tests. No installers will be downloaded or executed.
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\windows.ps1"

function Assert-True($Condition, $Label) {
    if (-not $Condition) { throw "Assertion failed: $Label" }
}
function Assert-Rejected([scriptblock]$Case) {
    try { & $Case | Out-Null } catch { return }
    throw "Expected rejection: $Case"
}
Assert-True ((Select-SaiboPlatform 9 17763 1) -eq 'Windows x64') 'Win 10 x64'
Assert-True ((Select-SaiboPlatform 9 22000 1) -eq 'Windows x64') 'Win 11 x64'
Assert-True ((Select-SaiboPlatform 12 22000 1) -match 'ARM64') 'Win 11 ARM64 emulation'
Assert-Rejected { Select-SaiboPlatform 12 19045 1 }
Assert-Rejected { Select-SaiboPlatform 9 15063 1 }
Assert-Rejected { Select-SaiboPlatform 0 22000 1 }
Assert-Rejected { Select-SaiboPlatform 9 22000 3 }
Write-Output 'PASS Win10 / Win11 / native ARM64 / unsupported hosts'

function New-TestRelease($Version, $Target = 'Windows-x64-Setup.exe') {
    $files = foreach ($ext in '', '.sha256') {
        $n = "SaiboStudio-$Version-$Target$ext"
        [PSCustomObject]@{
            name = $n
            state = 'uploaded'
            browser_download_url = "https://github.com/Dalalala-art/saibo-dagongzai/releases/download/v$Version/$n"
            digest = 'sha256:' + $('a' * 64)
        }
    }
    [PSCustomObject]@{
        tag_name = "v$Version"
        draft = $false
        prerelease = $false
        assets = $files
    }
}
$stable = New-TestRelease '1.1.0'
$older = New-TestRelease '1.0.9'
$mac = New-TestRelease '1.2.0' 'macOS-arm64.dmg'
$beta = New-TestRelease '9.0.0'
$beta.prerelease = $true
$draft = New-TestRelease '8.0.0'
$draft.draft = $true
function Invoke-RestMethod {
    param([string]$Uri, [switch]$UseBasicParsing, $TimeoutSec, $UserAgent)
    $base = 'https://api.github.com/repos/Dalalala-art/saibo-dagongzai/releases?per_page=100&page='
    if ($Uri -ceq ($base + '1')) { return @($mac) * 100 }
    if ($Uri -ceq ($base + '2')) { return @($older, $beta, $stable, $draft) }
    throw "Unexpected request $Uri"
}
$asset = Get-SaiboRelease
Assert-True ($asset.Name -ceq 'SaiboStudio-1.1.0-Windows-x64-Setup.exe') 'cross-release selection'
Assert-True ($asset.Digest -ceq ('a' * 64)) 'digest'
Assert-True ($asset.ChecksumDigest -ceq ('a' * 64)) 'sidecar digest'
$latest = New-TestRelease '1.10.0'
$previous = New-TestRelease '1.9.0'
Assert-True ((Select-SaiboAsset @($latest,$previous)).Version -eq '1.10.0') 'version ordering'
Assert-Rejected { Select-SaiboAsset @($mac,$draft,$beta) }
$invalid = New-TestRelease '1.2.0'
$invalid.assets[0].browser_download_url = 'https://example.org/wrong'
Assert-Rejected { Select-SaiboAsset @($stable,$invalid) }
$invalid = New-TestRelease '1.2.0'
$invalid.assets[0].digest = $null
Assert-Rejected { Select-SaiboAsset @($stable,$invalid) }
$invalid = New-TestRelease '1.2.0'
$invalid.assets += $invalid.assets[0]
Assert-Rejected { Select-SaiboAsset @($stable,$invalid) }
$invalid.assets = @($invalid.assets[0])
Assert-Rejected { Select-SaiboAsset @($stable,$invalid) }
Write-Output 'PASS official release selection / pagination / integrity metadata'

$folder = Join-Path ([IO.Path]::GetTempPath()) ("saibo-test-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $folder | Out-Null
try {
    $path = Join-Path $folder $asset.Name
    [IO.File]::WriteAllText($path, 'test fixture')
    $asset.Digest = (Get-FileHash -Algorithm SHA256 -LiteralPath $path).Hash.ToLowerInvariant()
    [IO.File]::WriteAllText("$path.sha256", "$($asset.Digest)  $($asset.Name)`r`n")
    $asset.ChecksumDigest = (Get-FileHash -Algorithm SHA256 -LiteralPath "$path.sha256").Hash.ToLowerInvariant()
    Assert-SaiboFiles $asset $path
    [IO.File]::AppendAllText($path, 'altered')
    Assert-Rejected { Assert-SaiboFiles $asset $path }
    [IO.File]::WriteAllText($path, 'test fixture')
    [IO.File]::AppendAllText("$path.sha256", 'altered')
    Assert-Rejected { Assert-SaiboFiles $asset $path }
} finally {
    Remove-Item -Force -Recurse -LiteralPath $folder
}
function Get-Process { return $true }
Assert-Rejected { Assert-SaiboDestination }
function Get-Process { return $null }
function Get-SaiboInstallation { return $true }
Assert-Rejected { Assert-SaiboDestination }
Write-Output 'PASS checksum / existing app / running project guards'
