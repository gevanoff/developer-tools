# DroidRun

Previously named **Android Build and Install**. Existing launcher filenames,
project configuration, saved settings, logs, and taskbar application identity
remain compatible. Re-run the shortcut installer to create **DroidRun** in Start;
it removes the old default shortcut only when it targets this checkout, including
the pre-rename `android-build-install` directory. Restart
the dashboard to load the new title and icon. Existing taskbar pins may need to
be unpinned and pinned again from the new Start entry if Windows caches the old icon.

The icon is a bright lime tile with a dark phone and play mark. Its PNG and
multi-size ICO can be regenerated with `python assets/generate_icon.py` (Pillow
required only for regeneration).

Build Android projects with Gradle, Godot 4, or a configured custom builder, keep local repositories current, compare installed APKs with local builds, and run the right build/install/launch steps from one Windows 11 dashboard.

## Requirements

- Windows 11
- Windows PowerShell 5.1 or later
- Git for Windows for Git status/update features
- a Gradle project containing `gradlew.bat` (a project without the wrapper, recognized by `settings.gradle` or `settings.gradle.kts`, needs Gradle installed on PATH), a Godot 4 project, or a configured custom build
- the selected backend's toolchain (a compatible JDK for Gradle; Godot editor/export templates for Godot)
- Android SDK Platform-Tools (`adb.exe`)
- Android SDK Build-Tools (`aapt2.exe` or `aapt.exe`) for package inspection, device comparison, and auto-launch
- an Android device with USB debugging enabled
- the appropriate Windows USB driver when the device requires one

The project remains responsible for its build dependencies and Android SDK components. See [Godot and custom builds](BUILD-BACKENDS.md) for setup, examples, and the shared Windows/Linux configuration contract.

## Normal workflow

1. Connect and unlock the Android device.
2. Double-click `Build-And-Install-Android.bat`.
3. The dashboard refreshes each saved project and displays its **Git**, **Local Build**, and **Device** state.
4. Select a project and use **Sync & Run** for the normal development loop, or choose an explicit lower-level action when needed.
5. Follow live output in the dashboard while the operation runs. After Build & Install or Sync & Run finishes, DroidRun rechecks only the project that ran, even if you select a different project meanwhile.

The available actions are:

- **Sync & Run** — safely update Git when needed, rebuild stale/missing Gradle or Godot APKs, run custom builders to validate their dependencies, install only when the device differs, and optionally launch the app;
- **Build & Install** — always run the configured build, install the selected APK, and optionally launch it;
- **Install APK...** — select a project, then choose any existing `.apk` file (including an APK built in a feature-branch worktree). Install that exact file using the project's device and auto-launch settings, without building, pulling Git, changing branches, or changing its preferred APK. Multiple devices still require an explicit device setting. Reopen DroidRun after updating to see the new button.
- **Git Pull** — explicitly run the safe fast-forward-only repository update;
- **Refresh All / Refresh Selected** — refresh Git remote state, local APK freshness, and device comparison for the selected projects, or for every project when none is selected;
- **Settings...** — configure persistent project-specific defaults including a preferred device;
- **Scan Device...** — show device/APK comparison details for all saved projects;
- **Reports...** — inspect previous build/install logs;
- **Add Project...** — choose a repository or project folder, then pick which of the Android projects inside it to add (see *Adding projects*);
- **Rename...** — change the name DroidRun shows for a project;
- **Remove...** — forget a project. Remove asks first and never changes the folder or its saved settings.

## Adding projects

**Add Project...** asks for a folder, then searches it up to four folders deep for projects DroidRun can build: Gradle (`gradlew.bat`, or `settings.gradle` / `settings.gradle.kts` when the repository has no wrapper), Godot (`project.godot`), or a custom build (`android-build-install.json`). Build, tool, and dependency folders (`build`, `.gradle`, `node_modules`, ...) are skipped, and a project's own subfolders are not searched further.

- If the folder you chose is itself a project, it is added straight away.
- Otherwise a list shows every project found, with its kind and where it is. Projects that look ready are checked. Projects that may not build yet stay unchecked, with the reason underneath: a Gradle project with no `AndroidManifest.xml`, a Gradle project with no wrapper and no Gradle installed on PATH, a Godot project with no Android export preset, or a build configuration with errors. Projects already in DroidRun are shown but cannot be added twice. Choose the ones you want and click **Add**.
- If you chose a module folder inside a project (for example `app\src`), DroidRun offers the enclosing project instead.
- If nothing is found, DroidRun asks before adding the folder anyway, so you can configure a custom build for it later.

New projects are selected and checked as soon as they are added.

## Project names

New projects default to the Git repository name (from the local origin URL, or repository root if no origin exists); non-Git projects use their folder name. Multiple projects with the same default name get stable numeric suffixes. Existing saved names are preserved. Select a project and click **Rename...** (or press F2). The name is used in the project list, the selected-project card, Settings, Reports, and Device scan. Leave the name empty to restore the saved default for that project. Renaming never renames the folder; defaults and overrides are stored separately in `project-names.json` next to the saved project list.

## Refreshing some projects

The project list allows several projects to be selected (Ctrl+click, Shift+click, or Ctrl+A). The refresh button names its scope:

- **Refresh All** — nothing is selected, so every project is checked. Nothing is selected when DroidRun starts; press Esc in the list, or click an empty area, to clear the selection.
- **Refresh Selected** / **Refresh N Selected** — only the selected projects are checked. The others keep their last result and time.

Build, install, Git, Rename, Settings, and Remove act on exactly one selected project, so they are unavailable while several are selected.

## Dashboard layout

The dashboard uses a dark navy theme with the lime accent from the icon:

- **Header** — app name, status-refresh progress, and **Scan Device...**, **Reports...**, and the refresh button (**Refresh All** or **Refresh Selected**).
- **Projects** — one row per saved project with its path, Git branch and status, Local Build, Device, and when it was last checked. Each status is a coloured chip; the text is always shown, so colour is never the only signal:
  - green: nothing to do (**Current**, **Fresh**, **Same**);
  - blue: Sync & Run will act on it (**Behind N**, **Stale**, **No APK**, **Different**, **Not installed**);
  - amber: needs a decision or setting (**Dirty**, **No upstream**, **Ambiguous**, **Choose device**, ...);
  - red: failed or unsafe (**Diverged**, **Fetch failed**, **Timed out**, ...);
  - grey: informational or not yet known (**Ahead N**, **Not Git**, **Unknown**, **Checking...**).
- **Selected project** — what Sync & Run will do from the last check, for example *Sync & Run will: Pull 2 commits → Build → Install → Launch*, or why it will stop and how to fix it. The preview follows the same rules as Sync & Run but is based on the last status check; Sync & Run always re-checks before acting. Below it are the project's saved settings and its actions: **Sync & Run** (primary), **Build & Install**, **Git Pull**, **Install APK...**, **Rename...**, **Settings...**, and **Remove...**. With several projects selected, the card lists them instead.
- **Operation** — a Running / Stopping / Done / Failed / Cancelled badge, elapsed time, the result next to it, **Copy Output**, **Cancel**, and the live output.

Windows high-contrast themes keep the system colours instead of the dark theme. The title bar and scroll bars follow the dark theme on Windows 10 1809 and later. The drawing code lives in `DroidRunUi.cs` and is compiled when the dashboard starts; the colour and preview rules live in `DroidRunPresentation.ps1` and match the Linux dashboard.

The dashboard is resizable and scales with Windows display settings. It uses a distinct phone/build/install icon in the window, taskbar, and notification area so it is easy to distinguish from a generic PowerShell window. Double-clicking a project and pressing Enter both run the primary **Sync & Run** action. **Build & Install** remains available when an unconditional rebuild is wanted.

## Start menu and taskbar shortcut

Double-click `Install-Start-Menu-Shortcut.bat` once to install a per-user **DroidRun** shortcut. It uses the tool's own icon and does not require administrator access.

To pin it on Windows 11:

1. Open Start and search for **DroidRun**.
2. Right-click the result and choose **Pin to taskbar**. If Windows puts the action under a submenu, choose **More**, then **Pin to taskbar**.

You can also launch the dashboard normally, right-click its distinct taskbar icon while it is running, and choose **Pin to taskbar**. The dashboard supplies Windows with a stable application identity, relaunch command, display name, and icon resource, so the pinned item starts this tool rather than a generic PowerShell window.

The shortcut points to this checkout. If the repository is moved, run the installer again from its new location. To remove the Start menu shortcut, run:

```powershell
.\Install-AndroidBuildInstallShortcut.ps1 -Remove
```

### Operation output and cancellation

Sync & Run, Build & Install, and the explicit Git Pull action run in the background while the dashboard remains open for the entire operation. The **Operation output** panel streams PowerShell, Gradle, Git, and ADB output; **Copy Output** copies the visible transcript for troubleshooting. The normal completion, failure, or cancellation result remains visible in the dashboard instead of closing the window.

Use **Cancel** to stop the active PowerShell process and its child process tree, including a running Gradle or ADB command. Closing the dashboard during an operation asks for confirmation before requesting the same cancellation. Dashboard output is bounded so a very large Gradle transcript does not consume memory indefinitely; the complete build/install output remains in the saved report.

Build stages execute inside a single logging wrapper rather than a nested redirected PowerShell process. When Gradle starts a persistent daemon, the dashboard waits for the actual build/install process—not for output handles inherited by that daemon—so a successful install can complete immediately while the reusable Gradle daemon remains available for later builds.

Background dashboard operations never wait for hidden console input. If multiple build roots, devices, or APKs require a choice, the operation stops with an actionable message directing you to select a narrower project folder or save the appropriate project setting.

The notification-area icon remains available while the dashboard is running. Double-click it or choose **Open Dashboard** to restore and activate the window. Its menu can cancel the current operation or status refresh, and a notification reports operation completion when the dashboard is not running a UI test.

## Project status dashboard

The main project list contains these live status columns:

### Git

Examples include:

- **Current** — local branch matches its upstream;
- **Behind N** — upstream has commits that can potentially be fast-forwarded;
- **Ahead N** — local branch has commits not present upstream;
- **Diverged A/B** — both local and upstream have unique commits;
- **Dirty** — tracked or untracked local changes are present;
- **Detached** / **No upstream** / **Fetch failed** — Git state needs explicit attention.

A full **Refresh Status** performs `git fetch --quiet` to update remote-tracking information. It never merges, resets, checks out, or changes the working tree.

### Local Build

Typical states are:

- **Fresh** — a usable local APK exists and no non-generated project file is newer than it;
- **Stale** — at least one project input is newer than the local APK;
- **No APK** — no local debug APK exists yet;
- **Ambiguous** — multiple APK outputs exist and no deterministic target can be selected;
- **Preferred missing** — the configured preferred APK is not currently present.

Fresh/stale detection is deliberately conservative. Generated/build/cache directories such as `.git`, `.gradle`, `.godot`, `.import`, `.idea`, `build`, `node_modules`, and `out` are ignored; other project files are treated as potential inputs so asset changes are not missed.

### Device

Examples include:

- **Same** — the installed APK and selected local APK have identical SHA-256 hashes;
- **Different** — the app is installed but its APK bytes differ;
- **Not installed**;
- **No local build**;
- **No device**;
- **Choose device** — multiple authorized devices are attached and no preferred device has been saved;
- **Preferred absent** — the remembered device is not currently connected/authorized;
- **Unknown** — an exact comparison cannot safely be made.

Status refreshes run in the background one project at a time. Existing rows, cached results, selection and scroll are retained; the **Checked** column shows **Queued**, then **Checking...** with a moving activity bar, then the check time or failure. The selected-project card identifies cached results while that project is waiting or checking. You can continue selecting projects, view details, open reports, or rename a project. Starting Sync & Run, Build & Install, Install APK or Git Pull interrupts the status refresh, waits for its subprocess to stop, and runs the action on the project you chose, without overlapping Git or ADB activity. **Cancel Refresh** restores previous check labels on unfinished rows and leaves completed results intact. A project check that has not finished after 60 seconds is cancelled. Settings, Add, Remove and device-wide Scan remain disabled until the refresh stops.

Hovering a status row shows more detailed Git/build/device diagnostics.

## Sync & Run

**Sync & Run** is the optimized one-click path. It performs these checks/actions in order:

1. refresh Git remote-tracking state and validate the repository;
2. validate that the target Android device is connected before doing an expensive build;
3. when the clean branch is behind its upstream, update it with `git pull --ff-only`;
4. inspect the local APK;
5. rebuild only when the APK is missing or stale;
6. compare the resulting local APK with the installed APK;
7. skip installation when the SHA-256 hashes already match;
8. otherwise install with `adb install -r`;
9. launch the app when auto-launch is enabled.

Examples of valid optimized paths include:

```text
Current Git -> Fresh APK -> Same on device -> Launch only
```

```text
Behind upstream -> Fast-forward pull -> Stale APK -> Build -> Install -> Launch
```

```text
Current Git -> Fresh APK -> Not installed -> Install -> Launch
```

Sync & Run stops rather than guessing when safety or targeting is ambiguous. In particular it stops on dirty/diverged Git state, unavailable remembered devices, or ambiguous APK selection. The explicit **Build & Install**, **Git Pull**, and **Settings...** actions remain available for handling those cases deliberately.

Projects that are not Git repositories can still use Sync & Run; the Git update stage is simply skipped.

## Drag and drop

Drag an Android repository or project folder onto `Build-And-Install-Android.bat` in File Explorer.

The dragged path is used immediately, remembered for future sessions, and **Build & Install** starts in the dashboard using saved per-project settings.

Both root-level and nested Android layouts are supported. For example:

```text
chatturanga/
    gradlew.bat
```

and:

```text
prism-break/
    android/
        gradlew.bat
```

The tool searches for `gradlew.bat` (or, without a wrapper, `settings.gradle` / `settings.gradle.kts`) in the selected directory and up to two directory levels below it. If multiple Gradle roots exist, explicit Build & Install may ask which one to use; Sync & Run treats an ambiguous project layout as a condition requiring attention.

## Saved projects

Remembered repository paths are stored per Windows user at:

```text
%LOCALAPPDATA%\WindowsTools\android-build-install\projects.json
```

The most recently used project moves to the top. Paths that no longer exist are omitted from the dashboard. Removing a project from the dashboard does not modify or delete the repository.

## Per-project settings

Click **Settings...** for the selected project. Settings are stored outside Git at:

```text
%LOCALAPPDATA%\WindowsTools\android-build-install\project-preferences.json
```

Existing preference files are backward compatible; newly added fields simply use their normal defaults until configured.

### Gradle task

Default:

```text
assembleDebug
```

This can be changed for projects that use another assemble task, for example:

```text
assembleDemoDebug
```

### Preferred APK

For a one-time install from any folder, use **Install APK...**. This does not change the project's saved preferred APK or the selected file's timestamp. Signing conflicts fail safely without uninstalling the existing app or deleting its data. The equivalent Windows command is:

```powershell
.\Run-AndroidBuildInstall.ps1 -ApkPath 'C:\Builds\Feature build\app-debug.apk' -DeviceSerial 'device-serial' -AutoLaunch -NoUi
```

`-Project` is optional in this direct-file mode; an Android build project and Java are not required. This installs a single APK, not a split APK bundle.

When a project produces several debug APKs, a preferred APK can be stored so Build & Install, Scan Device, dashboard status, and Sync & Run all use the same deterministic target.

The path can be absolute or relative to the saved repository path. A relative path is recommended because it remains valid if the entire repository tree is moved together.

For Prism Break, the conventional preferred APK is:

```text
android\app\build\outputs\apk\debug\app-debug.apk
```

If a configured preferred APK is missing, the dashboard reports **Preferred missing**. Explicit Build & Install may fall back to its APK chooser; Sync & Run stops and asks for the preference/layout to be corrected rather than guessing.

### JAVA_HOME

A project-specific JDK directory can be selected. When configured, the tool sets `JAVA_HOME` for that build before invoking the project's Gradle wrapper.

When blank, Java resolution follows the normal environment:

1. existing `JAVA_HOME`;
2. `java.exe` on `PATH`.

### Preferred device

A project can remember one ADB device serial. Click **Detect...** in Settings to list currently connected/authorized devices and choose one; the serial is stored with that project's preferences.

This is especially useful when more than one phone/tablet/emulator is attached. Build & Install, dashboard status, Scan Device, and Sync & Run then target the remembered device instead of prompting or guessing.

Leave the field blank to retain automatic behavior when only one authorized device is attached.

### Auto-launch

When enabled, a successful install is followed by an attempt to launch the installed package's launcher activity through ADB. Sync & Run also uses this preference when it determines that installation can be skipped: an already-current app can be launched without rebuilding or reinstalling it.

The APK package ID is read with Android Build-Tools. Auto-launch failure is treated as a warning after a successful installation.

## Git Pull

Select a project and click **Git Pull** to update its repository explicitly.

The action deliberately uses:

```text
git pull --ff-only
```

and has conservative safety rules:

- the selected path must be inside a Git repository;
- the current branch must have an upstream tracking branch;
- detached HEAD is rejected;
- any tracked or untracked working-tree change causes the pull to stop;
- no automatic stash, merge commit, reset, checkout, or conflict resolution is performed;
- non-fast-forward pulls fail without changing history.

Sync & Run uses the same update helper when its status preflight determines that a clean project is behind its upstream.

## Build and install behavior

The default build command is:

```text
gradlew.bat assembleDebug --stacktrace
```

After a successful build the tool searches Android module output directories under:

```text
build\outputs\apk
```

A Gradle project that does not commit the wrapper (no `gradlew.bat`) is built with the Gradle installed on PATH (`gradle.bat assembleDebug --stacktrace`); the project card shows *Configuration needed* with both fixes when no Gradle is installed. A committed wrapper always takes precedence, and committing one is the more reproducible fix because it pins the Gradle version.

### Broken Gradle download cache

Gradle keeps downloaded libraries in `%USERPROFILE%\.gradle\caches`. If files there disappear (Gradle's own cache cleanup, a disk cleaner, antivirus), a running Gradle daemon or a reused configuration-cache entry can still expect them, and the build fails within seconds with `FileNotFoundException` for paths under `.gradle\caches`.

DroidRun recognizes that failure and retries the build **once**:

1. `gradlew.bat --stop` stops the Gradle daemons for that Gradle version (this also ends daemons other builds, such as Android Studio, were using; they restart on demand).
2. The same task runs again with `--refresh-dependencies`, plus `--no-configuration-cache` when the failed build used the configuration cache, so Gradle re-checks and re-downloads what is missing.

The log says when this happens. DroidRun never deletes anything in the Gradle cache. If the retry fails the same way, the run stops and names the cache folders (for example `...\files-2.1\io.coil-kt\coil\2.7.0`) to delete by hand before running again. Other build failures are never retried.

If there is one debug APK it is selected automatically. When several exist, the saved preferred APK is used if it exactly matches a produced APK; otherwise explicit Build & Install asks which one to install.

Installation uses:

```text
adb -s <device-serial> install -r <apk>
```

`-r` replaces an existing installation while preserving app data when Android permits the update.

The internal build/install runner also supports separate build-only, install-only, and launch-only stages. Sync & Run uses those stages to avoid redundant work; normal **Build & Install** retains the familiar full build/install behavior.

The tool does **not** automatically uninstall an app when Android reports `INSTALL_FAILED_UPDATE_INCOMPATIBLE`. Uninstalling normally removes local app data, so that remains an explicit user action.

## Device scan

Click **Scan Device...** to compare existing local debug APKs with packages currently installed on the appropriate attached device. The scan does not rebuild or install anything.

Results include **Same**, **Different**, **Not installed**, **No local build**, and **Unknown**. The scanner identifies package IDs using Android Build-Tools, queries the installed package with ADB, temporarily pulls a single installed APK when possible, computes SHA-256 hashes with the built-in .NET cryptography provider, and removes the temporary copy afterward.

Split APK installations and other cases where byte-for-byte comparison is not reliable are reported as **Unknown** rather than guessed.

## Reports and failure logs

Each build/install stage is recorded under:

```text
%LOCALAPPDATA%\WindowsTools\android-build-install\logs
```

Reports include:

- selected project;
- Gradle task;
- preferred APK preference;
- JDK override;
- preferred/explicit device serial;
- auto-launch setting;
- whether build/install stages were skipped;
- Gradle output when a build ran;
- ADB install/launch output when those stages ran;
- final exit code.

Use **Reports...** to browse and open previous runs. Dashboard-managed failures remain visible in Operation output and link to the saved reports without opening a competing window. Standalone command-line runs retain the existing failure dialog and automatic Notepad behavior.

## Finding ADB

The tool does not require `adb` to be on `PATH`. It checks, in order:

1. `sdk.dir` in the selected Gradle project's `local.properties`;
2. `ANDROID_SDK_ROOT`;
3. `ANDROID_HOME`;
4. `%LOCALAPPDATA%\Android\Sdk`;
5. `adb.exe` on `PATH`.

## Device handling

- A remembered preferred device is used when configured and available.
- With no preference and one authorized device, that device is selected automatically.
- With no preference and multiple authorized devices, explicit Build & Install can ask which target to use; dashboard status reports **Choose device**, and Sync & Run asks you to save a preferred device first.
- An unauthorized/offline/missing preferred device causes a clear stop rather than silently selecting another device.

## Command-line use

The compatibility entrypoint remains:

```powershell
.\Build-And-Install-Android.ps1 -Project "C:\src\chatturanga"
```

Optional arguments include:

```powershell
.\Build-And-Install-Android.ps1 `
    -Project "C:\src\some-app" `
    -GradleTask "assembleDemoDebug" `
    -PreferredApk "app\build\outputs\apk\demo\debug\app-demo-debug.apk" `
    -JavaHome "C:\Program Files\Android\Android Studio\jbr" `
    -DeviceSerial "DEVICE_SERIAL" `
    -AutoLaunch
```

Direct command-line calls do not use the saved-project dashboard or persistent per-project preferences unless those values are explicitly supplied.

## Safety characteristics

- project source remains untouched by build/install operations;
- each project uses its own Gradle wrapper;
- Sync & Run never stashes, resets, discards, checks out, or auto-merges Git work;
- Git remote refresh uses fetch only; repository updating uses `git pull --ff-only` only when status is safe;
- installation never starts when a required Gradle build fails;
- the tool never automatically uninstalls an Android application;
- `adb install -r` is used to preserve app data where Android permits it;
- APK/device comparison is read-only except for a temporary local copy that is removed afterward;
- ambiguous APK/device/Git states are surfaced rather than guessed;
- saved projects and preferences live under the Windows user's local application-data directory, outside Git repositories;
- build/install diagnostics are preserved as timestamped reports.

## Developer validation

Run the lightweight integration check from this directory with Windows PowerShell:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Test-AndroidBuildInstall.ps1
```

It uses an isolated temporary project and state directory; no Android device,
real JDK, Gradle download, or additional test framework is required. The check
covers PowerShell parsing, taskbar identity and Start menu shortcut creation,
loading the multi-size app/tray icon, a configured `JAVA_HOME`, paths containing
spaces, a successful up-to-date build becoming fresh, scanner parameter binding,
dashboard and settings UI creation/resizing, asynchronous dashboard operation
completion, cancellation of an exact child process tree, bounded completion when
a persistent descendant inherits an output handle, progressive status refresh,
and a non-destructive expected failure path.

## Possible future improvements

- optional test/lint tasks in Sync & Run before installation;
- configurable status-refresh timeouts for unusually large repositories;
- richer Android App Bundle / split-install workflows;
- optional per-project launch activity override for apps without a conventional launcher activity.

Backend regression tests (run locally using `scripts/check-windows.ps1` from the repository root):

```powershell
.\Test-AndroidBuildBackends.ps1
```

Status colours, the Sync & Run preview, and palette contrast (run by `scripts/check-windows.ps1`; also runs under PowerShell 7 on Linux):

```powershell
.\Test-DroidRunPresentation.ps1
```

Project discovery, display names, and refresh scope (same runners):

```powershell
.\Test-DroidRunProjects.ps1
```

To check the dashboard layout and save screenshots with sample data at 900x680, 1180x760, and 1600x900 (no device or saved projects are used):

```powershell
.\AndroidBuildInstall-Session.ps1 -UiSmokeTest -UiSmokeTestPreviewPath "$env:TEMP\droidrun-preview.png"
.\AndroidBuildInstall-Session.ps1 -UiSmokeTestScopedRefresh
```

The Git column shows the checked-out branch before its status chip, for example
`main` with **Current** or `feature/camera-flip` with **Dirty**. Detached checkouts show
`detached @ <short SHA>`. Hover over the row to read the full branch name
and status details if the column is truncated. Branch identity is local and
remains available when remote or build-configuration checks fail.

## Optional signing continuity preflight

For an app whose existing signer you have independently verified, create `android-signing-pin.json` in the selected project or its actual Android build root (only one file):

```json
{"package":"com.example.app","signerSha256":"REPLACE_WITH_THE_64_HEX_DIGIT_PUBLIC_CERTIFICATE_SHA256"}
```

The value is the **public signing certificate fingerprint**, not the APK file hash or a key/password. Confirm it against the intended installation before pinning; DroidRun never learns an expected signer from a random build. An unpinned project continues existing behavior and makes no signer continuity claim. Once opted in, a selected built/reused APK must pass SDK `aapt/aapt2 dump badging` and `apksigner verify --print-certs`; the package and single certificate must match the pin. If a selected device has this app installed, DroidRun reads only the installed base APK into its temporary directory, verifies its certificate/versionCode, and refuses an incompatible signer, downgrade or unknown identity before adb install. Same-code development builds are allowed; versioned release feeds should independently require increasing versionCode. A build-only stage reports no installed comparison. Missing tools, ambiguous signers, pin changes during a build and unavailable installed metadata fail closed when pinned. No key operation, uninstall, data reset, force downgrade or retry is performed. Intentional signing-lineage migration is outside this initial policy.
