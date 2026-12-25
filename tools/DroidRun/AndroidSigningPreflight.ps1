# Opt-in signing continuity. This file reads public certificate metadata only.
function Get-AndroidSigningPin {
    param([string]$ProjectRoot, [string]$GradleRoot)
    $roots = @($ProjectRoot, $GradleRoot)
    $paths = @($roots | ForEach-Object {
        [IO.Path]::GetFullPath((Join-Path $_ 'android-signing-pin.json'))
    } | Select-Object -Unique | Where-Object { Test-Path -LiteralPath $_ })
    if ($paths.Count -eq 0) { return $null }
    if ($paths.Count -ne 1) { throw 'Multiple signing pins; keep exactly one android-signing-pin.json.' }
    try {
        $pin = Get-Content -LiteralPath $paths[0] -Raw | ConvertFrom-Json
        if (@($pin.PSObject.Properties).Count -ne 2 -or
            ($pin.package -isnot [string]) -or ($pin.signerSha256 -isnot [string]) -or
            $pin.package -cnotmatch '^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$' -or
            $pin.signerSha256 -notmatch '^[a-f0-9]{64}$') { throw 'Invalid pin.' }
        return [pscustomobject]@{ Package = $pin.package; Signer = $pin.signerSha256.ToLowerInvariant() }
    } catch { throw 'Invalid android-signing-pin.json: expected package and signerSha256.' }
}

function Get-AndroidApkIdentity {
    param([string]$Apk, [string]$Inspector, [string]$Signer)
    $badging = Invoke-NativeCaptured -FilePath $Inspector -Arguments @('dump','badging',$Apk)
    $rows = @($badging.Output | Where-Object { $_ -cmatch '^package:' })
    if ($badging.ExitCode -ne 0 -or $rows.Count -ne 1) { throw 'APK package/version inspection failed; signing compatibility unknown.' }
    $packageMatch = [regex]::Match($rows[0], "\bname='([^']+)'")
    $codeMatch = [regex]::Match($rows[0], "\bversionCode='([0-9]+)'")
    $majorMatch = [regex]::Match($rows[0], "\bversionCodeMajor='([0-9]+)'")
    if (-not $packageMatch.Success -or -not $codeMatch.Success) { throw 'Could not establish APK package/version.' }
    $cert = Invoke-NativeCaptured -FilePath $Signer -Arguments @('verify','--print-certs',$Apk)
    $hashes = [regex]::Matches(($cert.Output -join "`n"), '(?im)^Signer #\d+ certificate SHA-256 digest:\s*([a-f0-9]{64})\s*$')
    if ($cert.ExitCode -ne 0 -or $hashes.Count -ne 1) { throw 'APK signature verification failed or signer is ambiguous.' }
    $version = [long]$codeMatch.Groups[1].Value
    if ($majorMatch.Success) { $version += ([long]$majorMatch.Groups[1].Value -shl 32) }
    return [pscustomobject]@{ Package=$packageMatch.Groups[1].Value; Signer=$hashes[0].Groups[1].Value.ToLowerInvariant(); Version=$version }
}

function Assert-AndroidSigningIdentity {
    param($Candidate, $Pin, $Installed)
    if ($Candidate.Package -cne $Pin.Package) { throw "APK package mismatch: expected $($Pin.Package), found $($Candidate.Package)." }
    if ($Candidate.Signer -cne $Pin.Signer) { throw "APK signer mismatch: expected $($Pin.Signer), found $($Candidate.Signer)." }
    if ($null -ne $Installed) {
        if ($Installed.Package -cne $Candidate.Package -or $Installed.Signer -cne $Candidate.Signer) {
            throw "Installed package/signer differs ($($Installed.Package), $($Installed.Signer)); no uninstall or data reset will be attempted."
        }
        if ($Candidate.Version -lt $Installed.Version) {
            throw "APK downgrade refused: installed versionCode $($Installed.Version), candidate $($Candidate.Version)."
        }
    }
}

function Invoke-AndroidSigningPreflight {
    param([string]$Apk, $Pin, [string]$Inspector, [string]$Signer, [string]$Adb, [string]$Serial)
    $candidate = Get-AndroidApkIdentity -Apk $Apk -Inspector $Inspector -Signer $Signer
    Assert-AndroidSigningIdentity -Candidate $candidate -Pin $Pin
    if (-not $Adb -or -not $Serial) { return 'APK signer pin verified; installed identity not checked (no selected device).' }
    $listing = Invoke-NativeCaptured -FilePath $Adb -Arguments @('-s',$Serial,'shell','pm','list','packages',$candidate.Package)
    if ($listing.ExitCode -ne 0 -or @($listing.Output | Where-Object { $_.Trim() -and $_ -cnotmatch '^package:' }).Count -ne 0) {
        throw 'Installed package status unknown; refusing pinned installation.'
    }
    if ($listing.Output -cnotcontains "package:$($candidate.Package)") { return 'APK signer pin verified; package is not installed.' }
    $paths = Invoke-NativeCaptured -FilePath $Adb -Arguments @('-s',$Serial,'shell','pm','path',$candidate.Package)
    $files = @($paths.Output | ForEach-Object { if ($_ -cmatch '^package:(.+)$') { $matches[1].Trim() } })
    if ($paths.ExitCode -ne 0 -or $files.Count -eq 0) { throw 'Installed APK path unknown; refusing pinned installation.' }
    $base = if ($files.Count -eq 1) { $files } else { @($files | Where-Object { $_ -cmatch '/base\.apk$' }) }
    $base = @($base)
    if ($base.Count -ne 1) { throw 'Installed base APK is ambiguous; refusing pinned installation.' }
    $directory = Join-Path ([IO.Path]::GetTempPath()) ('droidrun-signing-' + [guid]::NewGuid().ToString('N'))
    $local = Join-Path $directory 'installed.apk'
    New-Item -ItemType Directory -Path $directory | Out-Null
    try {
        $pull = Invoke-NativeCaptured -FilePath $Adb -Arguments @('-s',$Serial,'pull',$base[0],$local)
        if ($pull.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $local -PathType Leaf)) {
            throw 'Installed APK certificate/version unavailable; refusing pinned installation.'
        }
        $installed = Get-AndroidApkIdentity -Apk $local -Inspector $Inspector -Signer $Signer
        Assert-AndroidSigningIdentity -Candidate $candidate -Pin $Pin -Installed $installed
        return "APK signer and installed certificate verified; versionCode $($installed.Version) -> $($candidate.Version)."
    } finally {
        if (Test-Path -LiteralPath $local) { Remove-Item -LiteralPath $local -ErrorAction SilentlyContinue }
        Remove-Item -LiteralPath $directory -ErrorAction SilentlyContinue
    }
}
