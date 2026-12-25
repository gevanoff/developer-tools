# Drive Folder Backup

Windows 11 GUI for backing up **multiple arbitrary local directories** to **Google Drive**, without moving the originals into Drive's desktop sync folder. Stores a persistent folder list and an individual remote destination for each selected directory. No Python packages or Google Cloud project are required.

The approved Cloud Copy icon appears on the Windows app window and on newly built portable executables. Drive Folder Backup does not run in the system tray.

## Run the portable Windows app

On Windows 11 x64, double-click `DriveFolderBackup.exe`. It includes Python, Tk and rclone; there is no install or administrator step. Keep the EXE in a writable folder you control. The bundled engine uses your existing rclone configuration and the app keeps the same local settings as the source launcher. You still need to configure and authorize a Google Drive remote once.

Use **Help → Check for Updates**. The app asks before downloading or changing anything, requires an immutable app release with a matching GitHub SHA-256 and byte count, and does not install while a backup or rclone setup is in progress. It replaces the executable in place, keeps the previous executable beside it (`DriveFolderBackup.exe.previous.exe`), and restarts. To roll back, close all copies, save the current file under a different name, and rename the previous executable to `DriveFolderBackup.exe`. The updater never changes backup selections, rclone configuration, or Drive files.

## Run from source: prerequisites

- Windows 11 with **Python 3.11+** installed (including `tkinter` and the `pyw` launcher).
- [rclone](https://rclone.org/install/) on `PATH`, or `rclone.exe` in the same directory as `drive_backup.py`.
- An rclone Google Drive remote configured interactively (`rclone config`: `n` for new remote, storage `drive`, complete browser login). The GUI's **Configure...** button opens the same configuration flow in a separate console. **Refresh** discovers only remotes of type `drive`.

Google authentication and credentials are entirely managed by rclone; this app does not request or store passwords or OAuth tokens. The ChatGPT Google Drive connection is **not** shared with locally running applications.

## Run from source

Double-click `Launch.vbs`, or run this from PowerShell for visible error messages:

```powershell
py -3 .\drive_backup.py
```

Add one or more folders, select the Drive remote and destination root (default `Workstation Backups`), then use **Preview (no changes)** or **Back Up Now**. A console-free GUI requires `pyw.exe` to be available; if the silent launcher appears not to start, use the PowerShell command to see the error.

## Schedule a daily backup (Windows 11)

1. Open the app under the Windows account with access to the source folder and an authorized rclone remote. Select the remote and destination. Highlight **exactly one** source folder, then choose **Schedule → Add Daily Backup**. For other folders, add a separate job for each. Unlike **Back Up Now**, this only copies the highlighted folder.
2. Enter a local time (for example, 06:00) and confirm the source, destination and account. The app opens Windows Task Scheduler and copies the disabled task XML path to the clipboard. In **Task Scheduler Library**, choose **Import Task**, paste the XML path, and keep the suggested task name and settings. Enter the Windows account password (not a PIN or Google password) only in the native Windows dialog. The app does not see or save it.
3. Return to Drive Folder Backup and choose **Schedule > Verify and Enable Imported Backup**. Do not enable the task manually first. To stop setup, choose **Schedule > Cancel Pending Setup**. Cancellation does not edit or remove a task already imported into Windows.
4. In **Task Scheduler Library**, find the DriveFolderBackup-... entry for the last result and next run or to edit, disable, or delete the task. The app does not replace an existing task. To change the source, destination or rclone configuration, remove only the old task and recreate it. Removing a task does not delete backed-up files.

New tasks are registered disabled. The app checks the returned definition and its unique registration marker before enabling it, then verifies the enabled task. If the initial check fails, the task is not enabled by the app. Inspect any unverified task in Task Scheduler before retrying.

Registration verification requires a recurring **local wall-clock** Task Scheduler trigger. If Windows returns a timezone-qualified `StartBoundary`, verification fails closed rather than assuming that a fixed-offset trigger will stay at the chosen time through daylight-saving changes. Inspect the native task definition and recurrence before using it; registration alone is not evidence of DST-safe scheduling.

Verification also rejects an added repetition pattern or nonzero random delay: the confirmed job runs once per day at the chosen time. Explicit zero-delay values returned by Windows are accepted.

The schedule uses the same non-deleting `rclone copy`, including empty directories. It retains the selected paths and config independently of the app's later selections. It runs your rclone under the current account at standard privilege, with the app closed or after sign-out, as long as Windows allows that batch login and the source and network are available. Don't select **Do not store password** in Task Scheduler for a Drive job. A sleeping or powered-off PC won't wake for this; Windows can run a missed backup after it is available again. Scheduler requests do not overlap another run of the same task. Avoid running a separate manual copy to the same folder at the same time.

Use a fixed local drive, a real file-based rclone config that does not require an interactive prompt, and either the bundled rclone or a newer independent build with log rotation. Mapped drives, overrides provided by other `RCLONE_*` environment variables, and backups containing the app's own state or rclone config are not supported. The task references your existing config so rclone can refresh OAuth tokens there; it does not make a copy. Do not repurpose its remote name for a different Drive account or folder. Scheduled engines and rotating logs live in the app's private settings directory under `scheduled`. The task can survive closing, updating or rolling back the app because it never starts the app executable. Don't delete the scheduled engine directory until no tasks use it.

**Test before trusting the schedule.** Create a disposable source folder with a small file and an empty subfolder and choose a dedicated Drive test destination. Register a test job far enough ahead to sign out, close the app, sign out without powering off, and sign back in after its scheduled time. Check that the task ran while you were signed out and its last result is `0x0`. Restore the file and compare it with the original; verify the empty folder is present. Confirm a Drive-only test file survives a second backup. Then remove the disposable task. A successful task registration or rclone exit code alone does not prove restore works.

## Build and release

From this directory on Windows 11 x64 with 64-bit Python (including Tk):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install pyinstaller==6.22.3
.\.venv\Scripts\python.exe build_portable.py --output "$env:USERPROFILE\Downloads\DriveFolderBackup"
```

The build downloads the pinned upstream rclone archive, verifies its SHA-256, and bundles the engine and its license. PyInstaller output is not an Authenticode signature; follow your Windows organization’s normal publisher policy when distributing. This tool does not bypass it.

For an update, bump `VERSION` in `updater.py`, build and verify on Windows, then create a **draft** GitHub release tagged `drive-folder-backup-vX.Y.Z` matching that version, attach exactly one asset named `DriveFolderBackup.exe`, and publish only when the repository has immutable releases enabled. GitHub must report both the immutable flag and the asset SHA-256 in its Releases API. The installer trusts this repository’s authorized release publishers, not third-party feeds or downloaded scripts. There is no published update until an approved release goes live.

## Backup layout and semantics

For a configured `gdrive:` remote, computer name `CHAINSWORD`, root `Workstation Backups`, and a source `C:\Users\Example\Project A`, the destination is:

```text
gdrive:Workstation Backups/CHAINSWORD/Project A--<12-character-path-hash>/
```

The source directory's contents appear *inside* that destination. The path hash separates otherwise identically named directories, and a repeated run targets the same folder. The computer name is captured in local settings when the tool is first run.

- Uses **`rclone copy`**, never `sync`, `move`, or `delete`. Source files stay untouched, and files already present only on Drive are **not deleted**. Unchanged files are skipped; changed local files update their matching remote files. This is an incremental **copy**, **not** an append-only snapshot: remote revisions are subject to Google Drive retention policy. Keep independent backups of critical data.
- A missing source is reported as an error and skipped; it is never interpreted as a request to delete the remote copy. Other selected directories are still attempted.
- Each run can be previewed without writes using rclone's `--dry-run`. Symlinks are skipped by rclone by default. Files accessible to the user are copied, including hidden files unless rclone configuration excludes them.
- Backups execute in a background thread, showing transfer log lines and supporting Cancel. Cancel terminates the active rclone process, leaving completed uploads in Drive; subsequent Back Up retries incrementally.
- Google Drive storage limits, network interruptions, API quotas, and file changes during a transfer can cause partial results. Check status/log; a zero exit code means rclone completed without reporting an error, **not** a separately verified restore. Test a restore before relying on this as your only backup.

Settings (no secrets) live under `%LOCALAPPDATA%\DeveloperTools\DriveFolderBackup\settings.json`; run logs are in its `logs` directory. Destination changes are saved when the window closes. If saving fails, the window stays open so you can resolve the problem and retry. If settings are corrupt, the tool reports the problem instead of overwriting them. Sensitive filenames and local source paths may appear in the logs. Do not publish them or rclone's configuration file.

## Tests

```powershell
py -3 -m unittest discover -s tests -v
```

The tests cover stable source mapping, remote-root validation, settings persistence and errors, Drive-only remote discovery, and stopping a child on a log failure. Where rclone is installed, tests also use an isolated configuration and temporary local folders to check discovery, preview, and non-deleting copy. Scheduling tests cover pinned task paths, daily local times, password-backed account settings, Windows argument quoting, and refusal to replace existing tasks. With a recent rclone, they also exercise the scheduled command and restore via an isolated local fixture. A native signed-out Windows run with a real Drive restore still needs workstation acceptance.
