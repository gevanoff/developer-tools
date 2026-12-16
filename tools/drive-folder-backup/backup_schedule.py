"""Windows Task Scheduler integration for one explicitly selected rclone backup."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import tempfile
from uuid import uuid4
from xml.etree import ElementTree as ET

from backup_core import BackupError, canonical_source, copy_command, destination


TASK_NAMESPACE = "http://schemas.microsoft.com/windows/2004/02/mit/task"
TASK_MISSING = 0x80070002  # HRESULT_FROM_WIN32(ERROR_FILE_NOT_FOUND) from /query /hresult.


@dataclass(frozen=True)
class WindowsAccount:
    name: str
    sid: str


@dataclass(frozen=True)
class DailyBackup:
    name: str
    account: WindowsAccount
    start: datetime
    source: str
    target: str
    config: str
    engine: str
    log: str
    registration_id: str = ""

    @property
    def description(self) -> str:
        return f"Drive Folder Backup daily copy (no deletions). {self.registration_id}".rstrip()

    @property
    def workdir(self) -> str:
        return str(PureWindowsPath(self.log).parent)

    def command(self) -> list[str]:
        argv = copy_command(self.engine, self.source, self.target)
        return argv[:-3] + [
            "--config", self.config, "--ask-password=false",
            "--log-file", self.log, "--log-file-max-size=5M", "--log-file-max-backups=3",
        ] + argv[-3:]

    def xml(self, *, enabled: bool = True) -> bytes:
        task = ET.Element("Task", {"version": "1.2", "xmlns": TASK_NAMESPACE})
        registration = ET.SubElement(task, "RegistrationInfo")
        ET.SubElement(registration, "Description").text = self.description
        trigger = ET.SubElement(ET.SubElement(task, "Triggers"), "CalendarTrigger")
        ET.SubElement(trigger, "StartBoundary").text = self.start.isoformat(timespec="seconds")
        ET.SubElement(ET.SubElement(trigger, "ScheduleByDay"), "DaysInterval").text = "1"
        principal = ET.SubElement(ET.SubElement(task, "Principals"), "Principal", {"id": "BackupUser"})
        ET.SubElement(principal, "UserId").text = self.account.sid
        ET.SubElement(principal, "LogonType").text = "Password"
        ET.SubElement(principal, "RunLevel").text = "LeastPrivilege"

        settings = ET.SubElement(task, "Settings")
        for tag, value in (
            ("MultipleInstancesPolicy", "IgnoreNew"),
            ("DisallowStartIfOnBatteries", "false"),
            ("StopIfGoingOnBatteries", "false"),
            ("StartWhenAvailable", "true"),
            ("Enabled", str(enabled).lower()),
            ("WakeToRun", "false"),
            ("ExecutionTimeLimit", "PT20H"),
        ):
            ET.SubElement(settings, tag).text = value

        actions = ET.SubElement(task, "Actions", {"Context": "BackupUser"})
        action = ET.SubElement(actions, "Exec")
        ET.SubElement(action, "Command").text = self.engine
        ET.SubElement(action, "Arguments").text = subprocess.list2cmdline(self.command()[1:])
        ET.SubElement(action, "WorkingDirectory").text = self.workdir
        return ET.tostring(task, encoding="utf-16", xml_declaration=True)


def daily_start(value: str, now: datetime) -> datetime:
    """A repeating local wall-clock time; no offset is written to task XML."""
    match = re.fullmatch(r"([01][0-9]|2[0-3]):([0-5][0-9])", value.strip())
    if not match:
        raise BackupError("Enter the daily time as HH:MM in 24-hour format, such as 06:00.")
    hour, minute = map(int, match.groups())
    start = now.replace(hour=hour, minute=minute, second=0, microsecond=0, tzinfo=None)
    return start if start > now.replace(tzinfo=None) else start + timedelta(days=1)


def task_name(source: str, sid: str) -> str:
    normalized = PureWindowsPath(source)
    label = re.sub(r"[^A-Za-z0-9_-]+", "-", normalized.name).strip("-")[:35] or "Folder"
    digest = hashlib.sha256(f"{sid}:{str(normalized).casefold()}".encode("utf-8")).hexdigest()[:16]
    return f"DriveFolderBackup-{label.lower()}-{digest}"


def _scheduler_text(value: str) -> str:
    # Task Scheduler expands %VARS% in Exec fields even though no shell runs.
    if re.search(r"[%\x00-\x1f\x7f]", value):
        raise BackupError("Scheduled paths and destinations cannot contain percent signs or control characters.")
    return value


def _fixed_path(value: str | Path) -> Path:
    if os.name != "nt":
        raise BackupError("Scheduled backups require Windows 11.")
    from ctypes import windll
    path = Path(value)
    _scheduler_text(str(path))
    if not path.is_absolute() or not re.fullmatch(r"[A-Za-z]:", path.drive):
        raise BackupError("Scheduled backups require paths on local fixed disks, not mapped or network drives.")
    path = path.resolve()
    _scheduler_text(str(path))
    if (not re.fullmatch(r"[A-Za-z]:", path.drive)
            or windll.kernel32.GetDriveTypeW(str(path.anchor)) != 3):
        raise BackupError("Scheduled backups require paths on local fixed disks, not mapped or removable drives.")
    return path


def _windows_tool(name: str) -> str:
    root = os.environ.get("SystemRoot")
    if not root or not Path(root).is_absolute():
        raise BackupError("Cannot locate Windows system tools.")
    return str(Path(root) / "System32" / name)


def _capture(tool: str, *args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run([tool, *args], timeout=20, check=False, capture_output=True,
                              stdin=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise BackupError(f"Could not run {Path(tool).name}. Check that it is available and try again.") from exc


def current_account() -> WindowsAccount:
    result = _capture(_windows_tool("whoami.exe"), "/user", "/fo", "csv", "/nh")
    rows = list(csv.reader(result.stdout.decode("oem", errors="replace").splitlines()))
    if (result.returncode or len(rows) != 1 or len(rows[0]) != 2
            or not re.fullmatch(r"S-1-(?:[0-9]+-)*[0-9]+", rows[0][1])):
        raise BackupError("Cannot determine the Windows account for this backup.")
    return WindowsAccount(*rows[0])


def config_for_schedule(binary: str, remote: str) -> Path:
    # File-based remotes are stable across distinct Windows logon sessions.
    if any(k.upper().startswith("RCLONE_") and k.upper() != "RCLONE_CONFIG" for k in os.environ):
        raise BackupError("Scheduled backups need a file-based rclone remote without RCLONE_* overrides.")
    chosen = _capture(binary, "config", "file", "--ask-password=false")
    lines = chosen.stdout.decode("utf-8", errors="replace").splitlines()
    if chosen.returncode or len(lines) != 2:
        raise BackupError("Cannot determine the rclone config file. Configure a Drive remote first.")
    config = _fixed_path(lines[1])
    if not config.is_file():
        raise BackupError("The rclone config file does not exist. Configure a Drive remote first.")

    result = _capture(binary, "listremotes", "--long", "--config", str(config), "--ask-password=false")
    listed = [line.rsplit(maxsplit=1) for line in result.stdout.decode("utf-8", errors="replace").splitlines()]
    if result.returncode or [remote, "drive"] not in listed:
        raise BackupError("The selected Drive remote needs a file-backed config that can open without a prompt.")
    flags = _capture(binary, "help", "flags")
    if flags.returncode or b"--log-file-max-size" not in flags.stdout:
        raise BackupError("This rclone is too old for scheduled logs. Use the bundled app or a newer rclone.")
    return config


def _sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def prepare_schedule(
    source: str, remote: str, root: str, computer: str, time: str, binary: str, state: Path,
) -> DailyBackup:
    start = daily_start(time, datetime.now())
    source_path = _fixed_path(canonical_source(source))
    if not source_path.is_dir():
        raise BackupError("The selected backup folder no longer exists.")
    if source_path == Path(source_path.anchor):
        raise BackupError("Choose a specific backup folder rather than a whole drive.")
    target = _scheduler_text(destination(remote, root, computer, str(source_path)))
    config = config_for_schedule(binary, remote)
    if config.is_relative_to(source_path):
        raise BackupError("Choose a backup folder that does not contain the rclone credential file.")
    account = current_account()
    name = task_name(str(source_path), account.sid)
    state = _fixed_path(state)
    if state.is_relative_to(source_path):
        raise BackupError("Choose a backup folder that does not contain Drive Folder Backup's own files and logs.")
    # A task must not execute an app EXE that can be rolled back or a temporary PyInstaller path.
    engine = state / "scheduled" / "engine" / _sha256(Path(binary)) / "rclone.exe"
    log = state / "scheduled" / "logs" / (name + ".log")
    return DailyBackup(name, account, start, str(source_path), target, str(config), str(engine), str(log), uuid4().hex)


def _stage_engine(source: Path, target: Path) -> None:
    digest = target.parent.name
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        if _sha256(target) != digest:
            raise BackupError("The saved scheduling engine does not match the expected binary. No task was added.")
        return
    with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".tmp", delete=False) as staging:
        temp = Path(staging.name)
        try:
            with source.open("rb") as file:
                shutil.copyfileobj(file, staging)
            staging.close()
            if _sha256(temp) != digest:
                raise BackupError("The rclone file changed while preparing the task. No task was added.")
            if os.name == "nt":
                # On Windows rename fails when another app instance wins the staging race.
                try:
                    temp.rename(target)
                except FileExistsError:
                    if _sha256(target) != digest:
                        raise BackupError("The saved scheduling engine does not match the expected binary.") from None
            else:
                os.replace(temp, target)
        finally:
            staging.close()
            temp.unlink(missing_ok=True)


def _query_task(name: str) -> subprocess.CompletedProcess:
    return _capture(_windows_tool("schtasks.exe"), "/query", "/tn", "\\" + name, "/xml", "/hresult")


def start_registration(plan: DailyBackup, binary: str) -> tuple[subprocess.Popen, Path]:
    """Start the operating system's interactive task registration, without password access."""
    status = _query_task(plan.name).returncode
    if status == 0:
        raise BackupError(f"{plan.name} already exists. Change or remove it in Windows Task Scheduler.")
    if status & 0xFFFFFFFF != TASK_MISSING:
        raise BackupError("Windows could not verify that the task name is unused. No changes made.")
    _stage_engine(Path(binary), Path(plan.engine))
    Path(plan.log).parent.mkdir(parents=True, exist_ok=True)
    definition = None
    try:
        with tempfile.NamedTemporaryFile(dir=plan.workdir, prefix="task-", suffix=".xml", delete=False) as handle:
            definition = Path(handle.name)
            handle.write(plan.xml(enabled=False))
        # The new native console owns stdio and the password prompt. Never supply /F or /NP.
        child = subprocess.Popen(
            [_windows_tool("schtasks.exe"), "/create", "/tn", "\\" + plan.name, "/xml", str(definition), "/rp", "*"],
            creationflags=subprocess.CREATE_NEW_CONSOLE,
        )
    except OSError:
        if definition is not None:
            definition.unlink(missing_ok=True)
        raise
    return child, definition


def _zero_duration(value: str) -> bool:
    # Windows may serialize an omitted RandomDelay as PT0M or PT0S. Accept
    # equivalent zero durations without accepting a delay or a malformed value.
    return re.fullmatch(
        r"-?P(?=0|T0)(?:0+Y)?(?:0+M)?(?:0+D)?"
        r"(?:T(?=0)(?:0+H)?(?:0+M)?(?:0+(?:\.0+)?S)?)?", value.strip(),
    ) is not None


def verify_registration(plan: DailyBackup, *, enabled: bool = True) -> None:
    result = _query_task(plan.name)
    if result.returncode:
        raise BackupError("Windows did not confirm the task. Inspect Task Scheduler before retrying.")
    raw = result.stdout
    try:
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            xml = raw.decode("utf-16")
        elif raw.startswith(b"<\x00"):
            xml = raw.decode("utf-16-le")
        else:
            try:
                xml = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                xml = raw.decode("oem")
        task = ET.fromstring(xml)
    except (ET.ParseError, UnicodeError) as exc:
        raise BackupError("Windows returned an unreadable task definition. Inspect Task Scheduler before retrying.") from exc
    ns = {"t": TASK_NAMESPACE}
    principal = task.findall("./t:Principals/t:Principal", ns)
    trigger = task.findall("./t:Triggers/*", ns)
    actions = task.findall("./t:Actions/*", ns)
    if len(principal) == len(trigger) == len(actions) == 1:
        user = principal[0].findtext("t:UserId", "", ns)
        start = trigger[0].findtext("t:StartBoundary", "", ns)
        try:
            observed = datetime.fromisoformat(start)
            # The confirmed schedule is a recurring local wall-clock trigger,
            # not a fixed UTC instant. An offset-qualified StartBoundary is
            # ambiguous across daylight-saving changes: never infer recurrence
            # semantics from one winter-time readback.
            start_ok = observed.tzinfo is None and observed == plan.start
        except ValueError:
            start_ok = False
        if (
            user.casefold() in {plan.account.sid.casefold(), plan.account.name.casefold()}
            and principal[0].findtext("t:LogonType", "", ns) == "Password"
            and principal[0].findtext("t:RunLevel", "LeastPrivilege", ns) == "LeastPrivilege"
            and task.findtext("./t:RegistrationInfo/t:Description", "", ns) == plan.description
            and task.findtext("./t:Settings/t:Enabled", "true", ns) in (
                ("true", "1") if enabled else ("false", "0")
            )
            and task.findtext("./t:Settings/t:MultipleInstancesPolicy", "IgnoreNew", ns) == "IgnoreNew"
            and trigger[0].tag == f"{{{TASK_NAMESPACE}}}CalendarTrigger"
            and start_ok
            and trigger[0].find("t:EndBoundary", ns) is None
            and trigger[0].find("t:Repetition", ns) is None
            and _zero_duration(trigger[0].findtext("t:RandomDelay", "PT0M", ns))
            and task.findtext("./t:Settings/t:StartWhenAvailable", "", ns) in ("true", "1")
            and trigger[0].findtext("t:ScheduleByDay/t:DaysInterval", "", ns) == "1"
            and trigger[0].findtext("t:Enabled", "true", ns) in ("true", "1")
            and actions[0].tag == f"{{{TASK_NAMESPACE}}}Exec"
            and actions[0].findtext("t:Command", "", ns) == plan.engine
            and actions[0].findtext("t:Arguments", "", ns) == subprocess.list2cmdline(plan.command()[1:])
            and actions[0].findtext("t:WorkingDirectory", "", ns) == plan.workdir
        ):
            return
    raise BackupError("The task returned by Windows differs from the confirmed settings. Inspect it before use.")


def activate_registration(plan: DailyBackup) -> None:
    """Turn on only the verified registration created by this invocation."""
    if not plan.registration_id:
        raise BackupError("No registration identifier. The backup was not enabled.")
    verify_registration(plan, enabled=False)
    result = _capture(_windows_tool("schtasks.exe"), "/change", "/tn", "\\" + plan.name, "/enable")
    if result.returncode:
        raise BackupError("Windows did not confirm enabling the task. Inspect Task Scheduler before retrying.")
    verify_registration(plan)


def open_task_scheduler() -> None:
    # Open management in the native UI; do not change other tasks from this app.
    subprocess.Popen([_windows_tool("mmc.exe"), _windows_tool("taskschd.msc")])
