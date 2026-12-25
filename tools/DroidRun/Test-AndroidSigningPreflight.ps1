$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'AndroidSigningPreflight.ps1')
function Assert-Throws([scriptblock]$Action, [string]$Pattern) {
    try { & $Action | Out-Null } catch { if ($_.Exception.Message -match $Pattern) { return }; throw }
    throw "Expected failure: $Pattern"
}
$pin = [pscustomobject]@{ Package='com.example.app'; Signer=('a' * 64) }
$good = [pscustomobject]@{ Package=$pin.Package; Signer=$pin.Signer; Version=2 }
$pinDir = Join-Path ([IO.Path]::GetTempPath()) ('droidrun test pin ' + [guid]::NewGuid().ToString('N'))
$pinFile = Join-Path $pinDir 'android-signing-pin.json'
New-Item -ItemType Directory -Path $pinDir | Out-Null
try {
    if ($null -ne (Get-AndroidSigningPin -ProjectRoot $pinDir -GradleRoot $pinDir)) { throw 'expected absent pin' }
    @{package=$pin.Package;signerSha256=$pin.Signer.ToUpperInvariant()} | ConvertTo-Json | Set-Content -LiteralPath $pinFile
    $loaded = Get-AndroidSigningPin -ProjectRoot $pinDir -GradleRoot $pinDir
    if ($loaded.Package -cne $pin.Package -or $loaded.Signer -cne $pin.Signer) { throw 'pin not normalized' }
    Set-Content -LiteralPath $pinFile -Value '{}'
    Assert-Throws { Get-AndroidSigningPin -ProjectRoot $pinDir -GradleRoot $pinDir } 'Invalid'
} finally {
    if (Test-Path -LiteralPath $pinFile) { Remove-Item -LiteralPath $pinFile }
    Remove-Item -LiteralPath $pinDir
}
Assert-AndroidSigningIdentity -Candidate $good -Pin $pin -Installed $good
Assert-Throws { Assert-AndroidSigningIdentity -Candidate ([pscustomobject]@{Package='com.other.app';Signer=$pin.Signer;Version=2}) -Pin $pin } 'package mismatch'
Assert-Throws { Assert-AndroidSigningIdentity -Candidate ([pscustomobject]@{Package=$pin.Package;Signer=('b'*64);Version=2}) -Pin $pin } 'signer mismatch'
Assert-Throws { Assert-AndroidSigningIdentity -Candidate $good -Pin $pin -Installed ([pscustomobject]@{Package=$pin.Package;Signer=$pin.Signer;Version=3}) } 'downgrade'
$script:installedSigner = $pin.Signer
$script:installedVersion = 2
$script:listingCode = 0
$script:present = $true
function Invoke-NativeCaptured {
    param([string]$FilePath, [string[]]$Arguments)
    if ($FilePath -eq 'aapt') {
        $code = if ($Arguments[-1] -eq 'candidate with spaces.apk') { 2 } else { $script:installedVersion }
        return [pscustomobject]@{ ExitCode=0; Output=@("package: name='$($pin.Package)' versionCode='$code'") }
    }
    if ($FilePath -eq 'apksigner') {
        $cert = if ($Arguments[-1] -eq 'candidate with spaces.apk') { $pin.Signer } else { $script:installedSigner }
        return [pscustomobject]@{ ExitCode=0; Output=@("Signer #1 certificate SHA-256 digest: $cert") }
    }
    if ($Arguments -contains 'list') {
        $result = if ($script:present) { @("package:$($pin.Package)") } else { @() }
        return [pscustomobject]@{ExitCode=$script:listingCode; Output=$result}
    }
    if ($Arguments -contains 'path') { return [pscustomobject]@{ExitCode=0;Output=@('package:/data/app/base.apk','package:/data/app/split.apk')} }
    if ($Arguments -contains 'pull') { Set-Content -LiteralPath $Arguments[-1] -Value 'synthetic'; return [pscustomobject]@{ExitCode=0;Output=@()} }
    throw "Unexpected native call: $FilePath $Arguments"
}
$argsMap = @{ Apk='candidate with spaces.apk'; Pin=$pin; Inspector='aapt'; Signer='apksigner'; Adb='adb'; Serial='serial' }
if ((Invoke-AndroidSigningPreflight @argsMap) -notmatch 'installed certificate verified') { throw 'expected installed pin match' }
$script:installedSigner='b'*64
Assert-Throws { Invoke-AndroidSigningPreflight @argsMap } 'Installed package/signer'
$script:installedSigner=$pin.Signer
$script:installedVersion=3
Assert-Throws { Invoke-AndroidSigningPreflight @argsMap } 'downgrade'
$script:listingCode=1
Assert-Throws { Invoke-AndroidSigningPreflight @argsMap } 'unknown'
$script:listingCode=0
$script:present=$false
if ((Invoke-AndroidSigningPreflight @argsMap) -notmatch 'not installed') { throw 'expected new installation' }
$argsMap.Serial=''
if ((Invoke-AndroidSigningPreflight @argsMap) -notmatch 'no selected device') { throw 'expected no-device status' }
Write-Host 'Android signing preflight synthetic tests passed.'
