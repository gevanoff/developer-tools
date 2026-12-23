# Project discovery, display names, and refresh scope for the dashboard.
# No Windows Forms, so it can be tested under PowerShell 7 on Linux. The Linux
# dashboard has the same rules in android_build_install_linux/projects.py.
. (Join-Path $PSScriptRoot 'AndroidBuildBackends.ps1')

$script:DroidRunSkippedFolders = @('.git', '.gradle', '.godot', '.idea', 'build', 'node_modules', 'out', '.venv', 'venv')
$script:DroidRunNameLimit = 80

function Test-DroidRunBuildRoot {
    param([string]$Path)
    return Test-AndroidBuildRootMarker -Path $Path
}

function Get-DroidRunChildFolders {
    param([string]$Path)
    @(Get-ChildItem -LiteralPath $Path -Directory -Force -ErrorAction SilentlyContinue |
        Where-Object {
            $_.Name -notin $script:DroidRunSkippedFolders -and
            -not ($_.Attributes -band [IO.FileAttributes]::ReparsePoint)
        } | Sort-Object Name)
}

function Test-DroidRunAndroidManifest {
    param([string]$Root, [int]$MaxDepth = 4)
    $queue = New-Object System.Collections.Queue
    $queue.Enqueue(@{ Path = $Root; Depth = 0 })
    $seen = 0
    while ($queue.Count -gt 0 -and $seen -lt 600) {
        $node = $queue.Dequeue()
        $seen++
        if (Test-Path -LiteralPath (Join-Path $node.Path 'AndroidManifest.xml') -PathType Leaf) { return $true }
        if ($node.Depth -ge $MaxDepth) { continue }
        foreach ($child in Get-DroidRunChildFolders -Path $node.Path) {
            $queue.Enqueue(@{ Path = $child.FullName; Depth = $node.Depth + 1 })
        }
    }
    return $false
}

function Get-DroidRunProjectKind {
    # Returns Kind, Note (why it may not build yet), and Recommended (pre-checked).
    param([string]$Root)
    if (Test-Path -LiteralPath (Join-Path $Root 'android-build-install.json') -PathType Leaf) {
        try { $config = Get-AndroidBuildConfig -Root $Root }
        catch {
            return [pscustomobject]@{ Kind = 'Custom build'; Note = 'Its build configuration has errors; fix it in Settings.'; Recommended = $false }
        }
        $kind = switch ("$($config.backend)".ToLowerInvariant()) { 'godot' { 'Godot' } 'gradle' { 'Gradle' } default { 'Custom build' } }
        return [pscustomobject]@{ Kind = $kind; Note = ''; Recommended = $true }
    }
    if (Test-Path -LiteralPath (Join-Path $Root 'project.godot') -PathType Leaf) {
        $presets = @()
        try { $presets = @(Get-GodotAndroidPresets -Root $Root) } catch { $presets = @() }
        if ($presets.Count -gt 0) { return [pscustomobject]@{ Kind = 'Godot'; Note = ''; Recommended = $true } }
        return [pscustomobject]@{ Kind = 'Godot'; Note = 'No Android export preset yet (Project > Export in Godot).'; Recommended = $false }
    }
    if (-not (Test-DroidRunAndroidManifest -Root $Root)) {
        return [pscustomobject]@{ Kind = 'Gradle'; Note = 'No Android app module found (no AndroidManifest.xml).'; Recommended = $false }
    }
    if (-not (Test-AndroidGradleWrapper -Root $Root)) {
        if (Get-AndroidInstalledGradle) {
            return [pscustomobject]@{ Kind = 'Gradle'; Note = 'No Gradle wrapper; builds use the Gradle installed on PATH.'; Recommended = $true }
        }
        return [pscustomobject]@{ Kind = 'Gradle'; Note = 'No Gradle wrapper, and no Gradle installed on PATH.'; Recommended = $false }
    }
    return [pscustomobject]@{ Kind = 'Gradle'; Note = ''; Recommended = $true }
}

function Find-DroidRunProjects {
    # Build roots at or beneath Folder (deeper than build selection, which stops at
    # two levels). A root is not searched further. When nothing is beneath, the
    # nearest enclosing root (up to four levels up) is offered instead.
    param(
        [Parameter(Mandatory = $true)][string]$Folder,
        [int]$MaxDepth = 4,
        [int]$FolderLimit = 4000
    )

    $start = [IO.Path]::GetFullPath($Folder)
    if ($start.Length -gt ([IO.Path]::GetPathRoot($start)).Length) {
        $start = $start.TrimEnd([IO.Path]::DirectorySeparatorChar, [IO.Path]::AltDirectorySeparatorChar)
    }
    $found = New-Object System.Collections.Generic.List[string]
    $queue = New-Object System.Collections.Queue
    $queue.Enqueue(@{ Path = $start; Depth = 0 })
    $visited = 0
    $truncated = $false
    while ($queue.Count -gt 0) {
        $node = $queue.Dequeue()
        $visited++
        if ($visited -gt $FolderLimit) { $truncated = $true; break }
        if (Test-DroidRunBuildRoot -Path $node.Path) { $found.Add($node.Path); continue }
        if ($node.Depth -ge $MaxDepth) { continue }
        foreach ($child in Get-DroidRunChildFolders -Path $node.Path) {
            $queue.Enqueue(@{ Path = $child.FullName; Depth = $node.Depth + 1 })
        }
    }

    $outside = $false
    if ($found.Count -eq 0) {
        $parent = Split-Path -Parent $start
        for ($level = 0; $level -lt 4 -and $parent; $level++) {
            if (Test-DroidRunBuildRoot -Path $parent) { $found.Add($parent); $outside = $true; break }
            $parent = Split-Path -Parent $parent
        }
    }

    $candidates = foreach ($root in $found) {
        $info = Get-DroidRunProjectKind -Root $root
        $relative = if ($outside) { $root }
            elseif ($root -eq $start) { '.' }
            else { $root.Substring($start.Length).TrimStart([IO.Path]::DirectorySeparatorChar, [IO.Path]::AltDirectorySeparatorChar) }
        [pscustomobject]@{
            Path = $root
            Relative = $relative
            Kind = $info.Kind
            Note = $info.Note
            Recommended = $info.Recommended
            Outside = $outside
        }
    }
    $sorted = @($candidates | Sort-Object { $_.Relative.ToLowerInvariant() })
    return [pscustomobject]@{ Root = $start; Candidates = $sorted; Truncated = $truncated }
}

function ConvertTo-DroidRunName {
    # Collapse whitespace, drop control characters, and cap the length.
    param([AllowNull()][AllowEmptyString()][string]$Name)
    $text = [regex]::Replace("$Name", '[\x00-\x1f\x7f]', ' ')
    $text = ([regex]::Replace($text, '\s+', ' ')).Trim()
    if ($text.Length -gt $script:DroidRunNameLimit) { $text = $text.Substring(0, $script:DroidRunNameLimit).TrimEnd() }
    return $text
}

function Get-DroidRunProjectNameData {
    # Explicit overrides and persisted automatic names are separate; old files
    # with just "names" keep their previous meaning.
    param([Parameter(Mandatory = $true)][string]$NamesPath)
    $data = @{ Names = @{}; Defaults = @{} }
    if (-not (Test-Path -LiteralPath $NamesPath -PathType Leaf)) { return $data }
    try { $json = Get-Content -LiteralPath $NamesPath -Raw -Encoding UTF8 | ConvertFrom-Json } catch { return $data }
    if ($null -eq $json -or $json -isnot [pscustomobject]) { return $data }
    foreach ($kind in @('Names', 'Defaults')) {
        $section = $json.($kind.ToLowerInvariant())
        if ($null -eq $section -or $section -isnot [pscustomobject]) { continue }
        foreach ($property in $section.PSObject.Properties) {
            $value = ConvertTo-DroidRunName -Name "$($property.Value)"
            if ($value) { $data[$kind][$property.Name.ToLowerInvariant()] = $value }
        }
    }
    return $data
}

function Save-DroidRunProjectNameData {
    param([hashtable]$Data, [string]$NamesPath)
    $json = [ordered]@{}
    foreach ($kind in @('Names', 'Defaults')) {
        $ordered = [ordered]@{}
        foreach ($entry in ($Data[$kind].GetEnumerator() | Sort-Object Name)) { $ordered[$entry.Name] = $entry.Value }
        $json[$kind.ToLowerInvariant()] = [pscustomobject]$ordered
    }
    $parent = Split-Path -Parent $NamesPath
    if ($parent -and -not (Test-Path -LiteralPath $parent)) { New-Item -ItemType Directory -Path $parent -Force | Out-Null }
    $temp = "$NamesPath.tmp"
    [pscustomobject]$json | ConvertTo-Json -Depth 3 | Set-Content -LiteralPath $temp -Encoding UTF8
    Move-Item -LiteralPath $temp -Destination $NamesPath -Force
}

function Get-DroidRunProjectNames {
    param([Parameter(Mandatory = $true)][string]$NamesPath)
    $data = Get-DroidRunProjectNameData -NamesPath $NamesPath
    $names = $data.Defaults.Clone()
    foreach ($entry in $data.Names.GetEnumerator()) { $names[$entry.Key] = $entry.Value }
    return $names
}

function Get-DroidRunProjectName {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [hashtable]$Names,
        [string]$NamesPath
    )
    if ($null -eq $Names) {
        if (-not $NamesPath) { return Split-Path -Leaf $Path }
        $Names = Get-DroidRunProjectNames -NamesPath $NamesPath
    }
    $key = "$Path".ToLowerInvariant()
    if ($Names.ContainsKey($key)) { return $Names[$key] }
    return Split-Path -Leaf $Path
}

function Get-DroidRunRepositoryName {
    # Local Git commands only, no network or shell evaluation. A checkout that
    # has been renamed still uses the repository name from its origin.
    param([Parameter(Mandatory = $true)][string]$Path)
    $git = Get-Command git -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    $folder = Split-Path -Leaf $Path
    if (-not $git) { return $folder }
    try {
        $top = @(& $git.Source -C $Path rev-parse --show-toplevel 2>$null)
        if ($LASTEXITCODE -ne 0 -or $top.Count -ne 1 -or -not $top[0]) { return $folder }
    } catch { return $folder }
    $rootName = Split-Path -Leaf ([string]$top[0])
    try {
        $origin = @(& $git.Source -C $Path remote get-url origin 2>$null)
        if ($LASTEXITCODE -eq 0 -and $origin.Count -eq 1 -and $origin[0]) {
            $base = ([string]$origin[0]).TrimEnd('/', '\').Replace('\', '/') -split '[/:]'
            $leaf = $base[-1] -replace '(?i)\.git$', ''
            $leaf = ConvertTo-DroidRunName -Name $leaf
            if ($leaf) { return $leaf }
        }
    } catch { }
    if ($rootName) { return $rootName }
    return $folder
}

function Initialize-DroidRunProjectNames {
    # Resolve names at add time only. Existing names and reserved defaults are
    # never renumbered, even if another project is subsequently removed.
    param([string[]]$Paths, [string[]]$Existing = @(), [string]$NamesPath)
    $data = Get-DroidRunProjectNameData -NamesPath $NamesPath
    $used = @{}
    foreach ($entry in @($data.Names.Values) + @($data.Defaults.Values)) { $used[[string]$entry] = $true }
    foreach ($path in $Existing) {
        $used[(Get-DroidRunProjectName -Path $path -NamesPath $NamesPath)] = $true
    }
    $changed = $false
    foreach ($path in $Paths) {
        $key = $path.ToLowerInvariant()
        if ($data.Defaults.ContainsKey($key) -or $data.Names.ContainsKey($key)) { continue }
        $base = ConvertTo-DroidRunName -Name (Get-DroidRunRepositoryName -Path $path)
        if (-not $base) { $base = 'Project' }
        $name = $base
        $number = 2
        while ($used.ContainsKey($name)) {
            $suffix = " $number"
            $prefix = $base.Substring(0, [Math]::Min($base.Length, $script:DroidRunNameLimit - $suffix.Length)).TrimEnd()
            $name = "$prefix$suffix"
            $number++
        }
        $data.Defaults[$key] = $name
        $used[$name] = $true
        $changed = $true
    }
    if ($changed) { Save-DroidRunProjectNameData -Data $data -NamesPath $NamesPath }
}

function Get-DroidRunDefaultProjectName {
    param([string]$Path, [string]$NamesPath)
    $data = Get-DroidRunProjectNameData -NamesPath $NamesPath
    $key = $Path.ToLowerInvariant()
    if ($data.Defaults.ContainsKey($key)) { return $data.Defaults[$key] }
    return Split-Path -Leaf $Path
}

function Set-DroidRunProjectName {
    # Empty or automatic name removes only the override; it cannot discard the
    # persisted repository-derived name or its uniqueness suffix.
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [AllowEmptyString()][string]$Name,
        [Parameter(Mandatory = $true)][string]$NamesPath
    )
    $value = ConvertTo-DroidRunName -Name $Name
    $defaultName = Get-DroidRunDefaultProjectName -Path $Path -NamesPath $NamesPath
    $data = Get-DroidRunProjectNameData -NamesPath $NamesPath
    $key = $Path.ToLowerInvariant()
    if (-not $value -or $value -ceq $defaultName) { $data.Names.Remove($key) } else { $data.Names[$key] = $value }
    Save-DroidRunProjectNameData -Data $data -NamesPath $NamesPath
    if ($value) { return $value }
    return $defaultName
}

function Get-DroidRunRefreshTargets {
    # Selected projects in list order; every project when nothing is selected.
    param([string[]]$Projects = @(), [string[]]$Selected = @())
    $subset = @($Projects | Where-Object { $project = $_; @($Selected | Where-Object { $_ -ieq $project }).Count -gt 0 })
    # Callers wrap the result in @() so a single project stays an array.
    if ($subset.Count -gt 0) { return $subset }
    return @($Projects)
}

function Get-DroidRunProjectsToCheck {
    # The saved projects named in Only, in saved order; every project when Only is empty.
    # Unlike Get-DroidRunRefreshTargets, an Only list that matches nothing checks nothing.
    param([string[]]$Projects = @(), [string[]]$Only = @())
    if (@($Only).Count -eq 0) { return @($Projects) }
    return @($Projects | Where-Object { $project = $_; @($Only | Where-Object { $_ -ieq $project }).Count -gt 0 })
}

function Get-DroidRunRefreshLabel {
    param([int]$SelectedCount)
    if ($SelectedCount -le 0) { return 'Re&fresh All' }
    if ($SelectedCount -eq 1) { return 'Re&fresh Selected' }
    return "Re&fresh $SelectedCount Selected"
}
