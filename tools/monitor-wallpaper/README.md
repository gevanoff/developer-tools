# Monitor Wallpaper

Assign different images to Windows monitors, remember them by Windows monitor device path, and restore them after display changes. This utility targets Windows 10 and 11, runs in the signed-in user's interactive session, and does not require administrator rights. It uses `IDesktopWallpaper`, not the global `SystemParametersInfo` wallpaper API.

## Install and run

Install Python 3.11 or newer, then from this directory:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m monitor_wallpaper list
```

Use the installed Python version in place of `3.11` if needed. The equivalent entry point is `python monitor_wallpaper_cli.py`; the packaged executable accepts the same arguments.

```powershell
# Indices are zero based and may change; copy a full device path for a durable ID.
python -m monitor_wallpaper list
python -m monitor_wallpaper set --monitor 0 --image 'C:\Pictures\Mountain Ω.png' --fit fill
python -m monitor_wallpaper set --monitor '\\?\DISPLAY#MODEL#INSTANCE#{GUID}' --image 'C:\Pictures\Other image.jpg'
python -m monitor_wallpaper save
python -m monitor_wallpaper restore
python -m monitor_wallpaper apply-config 'C:\Pictures\wallpapers.json'
python -m monitor_wallpaper span --image 'C:\Pictures\Panorama.png'
python -m monitor_wallpaper watch
python -m monitor_wallpaper watch --stop
python -m monitor_wallpaper gui
```

`set` remembers the new assignment and snapshots the other attached displays. `apply-config` remembers the supplied mapping after a successful application. `save` snapshots the current assignments; all three preserve previously saved entries for displays that are currently missing. If a display is missing during `restore`, it is skipped and its entry remains in the config. Invalid or unreadable images produce an error and the corresponding existing wallpaper is left in place. If an assignment fails, the global fit is not changed and an imported configuration is not saved. Other valid assignments may already have been applied; the operation is not transactional.

The saved configuration and log are `%APPDATA%\MonitorWallpaper\config.json` and `%APPDATA%\MonitorWallpaper\log.txt`. A sample configuration is:

```json
{
  "version": 1,
  "position": "fill",
  "wallpapers": {
    "\\\\?\\DISPLAY#MODEL#INSTANCE#{GUID}": "C:\\Pictures\\Mountain Ω.png"
  }
}
```

Use the actual device path from `list`. Paths in an imported config may be relative to that JSON file; they are saved as absolute paths. `position` can be omitted, `null`, or `center`, `tile`, `stretch`, `fit`, `fill`, or `span`.

## Fit, spanning, and display changes

Windows exposes wallpaper fit as one **system-wide** setting. Specifying `--fit` changes it for every display, even though the image assignment targets one display. `--fit span` is Windows' native single-image span mode; the separate `span` command instead generates one image per attached monitor, sets the shared fit to `stretch`, and remembers the original source. The source is center-cropped to fill the bounding rectangle of the virtual desktop, including negative coordinates and gaps. The watcher regenerates the crops from that source when the topology changes. Crop files are kept under `%APPDATA%\MonitorWallpaper\span`; they are not automatically deleted because Windows or an older configuration may still refer to them. A later `save` or individual `set` snapshots the literal current images and clears automatic re-cropping.

`watch` starts a hidden background process for the current user and applies an existing config at startup. It then debounces display and monitor-device notifications for approximately 1.5 seconds. `watch --foreground` keeps it in the current console; `watch --stop` asks the background process to exit. Start it manually after sign-in; no startup entry is installed. An invisible top-level window receives Windows broadcasts and forwards them to a message-only window, because message-only windows do not receive broadcasts. COM is initialized independently on the worker thread.

Windows can include detached monitors in the wallpaper enumeration; they appear as detached with an empty rectangle. Device paths distinguish identical monitor models, but Windows may issue a different path after hardware, port, adapter, or driver changes. Remote Desktop may present a different monitor topology or temporarily suppress wallpaper behavior. While a lock notification is active, new work is deferred until unlock; a change already in progress may finish. If there are no attached monitors or Windows rejects a change, the config is retained and the error is logged. Display coordinates use per-monitor DPI awareness; mixed-DPI and rotated setups should still be checked on the target hardware.

Setting wallpapers may replace a Windows slideshow or solid-color background. The utility saves image paths and the global fit, not slideshow configuration or solid colors. Windows may reject image formats it cannot use even when Pillow can read them. The watcher is a user process, not a service; it cannot apply a wallpaper when no suitable interactive user session is available.

## Tests and single-file build

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\build.ps1 -Python (Resolve-Path .\.venv\Scripts\python.exe)
.\dist\monitor-wallpaper.exe list
```

The executable is a local build artifact and is not committed to the repository. The tests use mock desktop objects for configuration/application behavior and generated images for crop geometry; they do not prove physical monitor reconnection or visual display output.
