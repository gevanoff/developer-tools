param(
    [string]$Python = 'python',
    [string]$OutputDirectory = (Join-Path $PSScriptRoot 'dist'),
    [string]$WorkDirectory = (Join-Path $env:TEMP 'MonitorWallpaperBuild')
)

$ErrorActionPreference = 'Stop'
& $Python -m PyInstaller --noconfirm --clean --onefile --name monitor-wallpaper `
    --distpath $OutputDirectory --workpath (Join-Path $WorkDirectory 'work') `
    --specpath $WorkDirectory --collect-submodules comtypes `
    --hidden-import pythoncom --hidden-import pywintypes `
    (Join-Path $PSScriptRoot 'monitor_wallpaper_cli.py')
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }
Write-Host "Built: $(Join-Path $OutputDirectory 'monitor-wallpaper.exe')"
