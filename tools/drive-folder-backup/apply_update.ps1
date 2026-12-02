$ErrorActionPreference = 'Stop'
$target = $env:DFB_TARGET
$stage = $env:DFB_STAGE
$backup = "$target.previous.exe"
$replaced = $false
function Get-VerifiedHash([string] $path) {
    $algorithm = [Security.Cryptography.SHA256]::Create()
    try {
        $reader = [IO.File]::Open($path, [IO.FileMode]::Open, [IO.FileAccess]::Read,
                                 ([IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete))
        try { [BitConverter]::ToString($algorithm.ComputeHash($reader)).Replace('-', '') }
        finally { $reader.Dispose() }
    } finally { $algorithm.Dispose() }
}
try {
    if ([IO.Path]::GetDirectoryName($target) -cne [IO.Path]::GetDirectoryName($stage) -or
        [IO.Path]::GetFileName($stage) -cnotmatch '^\.DriveFolderBackup-[a-z0-9_]+\.next$') {
        throw 'Unexpected update location.'
    }
    $metadata = [Diagnostics.FileVersionInfo]::GetVersionInfo($stage)
    $numericVersion = '{0}.{1}.{2}' -f $metadata.FileMajorPart,$metadata.FileMinorPart,$metadata.FileBuildPart
    if ($numericVersion -cne $env:DFB_VERSION) {
        throw 'The executable version does not match the release tag.'
    }
    $deadline = [Diagnostics.Stopwatch]::StartNew()
    do {
        if ((Get-VerifiedHash $stage) -ne $env:DFB_NEW_SHA) {
            throw 'The staged update did not match the verified checksum.'
        }
        if ((Get-VerifiedHash $target) -ne $env:DFB_OLD_SHA) {
            throw 'The current executable changed before the update could be installed.'
        }
        try {
            [IO.File]::Replace($stage, $target, $backup)
            $replaced = $true
        } catch [IO.IOException] {
            if ($deadline.Elapsed.TotalSeconds -ge 20) { throw }
            [Threading.Thread]::Sleep(350)
        }
    } until ($replaced)
    $env:DFB_TARGET = $env:DFB_STAGE = $env:DFB_NEW_SHA = $env:DFB_OLD_SHA = $env:DFB_VERSION = $null
    Start-Process -FilePath $target -WorkingDirectory ([IO.Path]::GetDirectoryName($target))
} catch {
    $message = if ($replaced) {
        'The update was installed but could not reopen. Open the app again or restore the previous executable.'
    } else {
        'The update could not be installed. Reopen the app and check for updates again.'
    }
    try {
        $shell = New-Object -ComObject WScript.Shell
        [void] $shell.Popup("$message`n$($_.Exception.Message)", 15, 'Drive Folder Backup', 16)
    } catch { }
    exit 1
} finally {
    if ($stage -and [IO.Path]::GetDirectoryName($target) -ceq [IO.Path]::GetDirectoryName($stage) -and
        [IO.Path]::GetFileName($stage) -cmatch '^\.DriveFolderBackup-[a-z0-9_]+\.next$') {
        try { [IO.File]::Delete($stage) } catch { }
    }
}
