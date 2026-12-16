from contextlib import ExitStack
from dataclasses import replace
from datetime import datetime
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import PropertyMock, patch
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backup_schedule as schedule
from backup_core import BackupError, destination


ACCOUNT = schedule.WindowsAccount(r"HOST\backup-user", "S-1-5-21-1-2-3-1001")
START = datetime(2026, 12, 5, 6, 0)
NS = {"t": schedule.TASK_NAMESPACE}


def sample():
    return schedule.DailyBackup(
        "DriveFolderBackup-fixture-12345", ACCOUNT, START,
        "C:\\Backups\\Café & Notes\\", "google:Daily notes/Host/Café & Notes",
        r"C:\Backup User\AppData\Roaming\rclone.conf",
        r"C:\Backup User\Daily Engine\rclone.exe",
        r"C:\Backup User\Daily Logs\test.log",
    )


class PlanningTests(unittest.TestCase):
    def test_next_run_is_a_local_time_and_rolls_to_tomorrow(self):
        self.assertEqual(schedule.daily_start("06:00", datetime(2026, 12, 5, 5, 59)), START)
        self.assertEqual(schedule.daily_start("06:00", START), datetime(2026, 12, 6, 6, 0))
        for invalid in ("24:00", "12:60", "6:00", "07:00Z", "tomorrow"):
            with self.subTest(invalid=invalid), self.assertRaises(BackupError):
                schedule.daily_start(invalid, START)

    def test_name_stable_for_same_folder_and_account_without_collisions_between_folders(self):
        original = schedule.task_name("c:\\Path A\\Data\\", ACCOUNT.sid)
        self.assertEqual(original, schedule.task_name("C:/path a/data", ACCOUNT.sid))
        self.assertNotEqual(original, schedule.task_name(r"C:\Path B\Data", ACCOUNT.sid))
        self.assertNotEqual(original, schedule.task_name("c:/Path A/Data", "S-1-5-21-2"))

    def test_xml_pins_local_account_one_folder_and_non_deleting_command(self):
        plan = sample()
        root = ET.fromstring(plan.xml())
        self.assertEqual(root.findtext(".//t:UserId", namespaces=NS), ACCOUNT.sid)
        self.assertEqual(root.findtext(".//t:LogonType", namespaces=NS), "Password")
        self.assertEqual(root.findtext(".//t:RunLevel", namespaces=NS), "LeastPrivilege")
        self.assertEqual(root.findtext(".//t:StartBoundary", namespaces=NS), "2026-12-05T06:00:00")
        self.assertEqual(root.findtext(".//t:DaysInterval", namespaces=NS), "1")
        self.assertEqual(root.findtext(".//t:MultipleInstancesPolicy", namespaces=NS), "IgnoreNew")
        self.assertEqual(root.findtext(".//t:StartWhenAvailable", namespaces=NS), "true")
        self.assertEqual(root.findtext(".//t:Command", namespaces=NS), plan.engine)
        self.assertEqual(root.findtext(".//t:WorkingDirectory", namespaces=NS), r"C:\Backup User\Daily Logs")
        args = root.findtext(".//t:Arguments", namespaces=NS)
        self.assertIn(r'--config "C:\Backup User\AppData\Roaming\rclone.conf"', args)
        self.assertIn('"C:\\Backups\\Café & Notes\\\\"', args)
        self.assertIn('"google:Daily notes/Host/Café & Notes"', args)
        self.assertEqual(plan.command()[-3:], ["--", plan.source, plan.target])
        self.assertEqual(plan.command()[1], "copy")
        self.assertIn("--create-empty-src-dirs", plan.command())
        self.assertIn("--ask-password=false", plan.command())
        self.assertNotIn("sync", plan.command())
        self.assertNotIn("delete", plan.command())

    @unittest.skipUnless(sys.platform == "win32", "Windows argv parser")
    def test_windows_parses_nonascii_paths_with_spaces_and_final_backslash(self):
        from ctypes import POINTER, byref, c_int, c_wchar_p, windll
        parse = windll.shell32.CommandLineToArgvW
        parse.argtypes = [c_wchar_p, POINTER(c_int)]
        parse.restype = POINTER(c_wchar_p)
        plan = sample()
        argc = c_int()
        task = ET.fromstring(plan.xml())
        parsed = parse(subprocess.list2cmdline([plan.engine]) + " " +
                       task.findtext(".//t:Arguments", namespaces=NS), byref(argc))
        try:
            self.assertTrue(parsed)
            self.assertEqual([parsed[i] for i in range(argc.value)], plan.command())
        finally:
            windll.kernel32.LocalFree.argtypes = [type(parsed)]
            windll.kernel32.LocalFree(parsed)

    def test_windows_percent_expansions_and_control_characters_are_rejected(self):
        for value in (r"C:\%username%\folder", "google:foo\nbar", "google:foo\x00bar"):
            with self.subTest(value=value), self.assertRaises(BackupError):
                schedule._scheduler_text(value)

    def test_prepare_rejects_source_that_contains_config_or_scheduled_logs(self):
        with tempfile.TemporaryDirectory() as work:
            # On Windows TEMP can use an 8.3 alias. Match production path normalization.
            base = Path(work).resolve()
            source = base / "project data"
            source.mkdir()
            fake_config = source / "rclone.conf"
            with patch.object(schedule, "_fixed_path", side_effect=Path), \
                 patch.object(schedule, "config_for_schedule", return_value=fake_config):
                with self.assertRaisesRegex(BackupError, "credential file"):
                    schedule.prepare_schedule(str(source), "google:", "Daily", "Host", "06:00",
                                              "unused", base / "state")
            with patch.object(schedule, "_fixed_path", side_effect=Path), \
                 patch.object(schedule, "config_for_schedule", return_value=base / "rclone.conf"), \
                 patch.object(schedule, "current_account", return_value=ACCOUNT):
                with self.assertRaisesRegex(BackupError, "own files and logs"):
                    schedule.prepare_schedule(str(source), "google:", "Daily", "Host", "06:00",
                                              "unused", source / "state")

    def test_config_discovery_uses_only_path_and_file_based_drive_remote(self):
        with tempfile.TemporaryDirectory() as work:
            config = Path(work) / "local conf.txt"
            config.touch()
            results = [
                subprocess.CompletedProcess([], 0, f"Configuration file is stored at:\n{config}\n".encode(), b""),
                subprocess.CompletedProcess([], 0, b"other: local\ngoogle: drive\n", b""),
                subprocess.CompletedProcess([], 0, b"  --log-file-max-size SizeSuffix\n", b""),
            ]
            with patch.dict(os.environ, {"RCLONE_CONFIG": str(config)}, clear=True), \
                 patch.object(schedule, "_fixed_path", side_effect=Path), \
                 patch.object(schedule, "_capture", side_effect=results) as run:
                self.assertEqual(schedule.config_for_schedule("rclone", "google:"), config)
                self.assertEqual(run.call_args_list[1].args,
                                 ("rclone", "listremotes", "--long", "--config", str(config), "--ask-password=false"))
            with patch.dict(os.environ, {"rclone_config_google_type": "drive"}, clear=True), \
                 patch.object(schedule, "_capture") as run:
                with self.assertRaisesRegex(BackupError, "file-based"):
                    schedule.config_for_schedule("rclone", "google:")
                run.assert_not_called()


class RegistrationTests(unittest.TestCase):
    def test_preexisting_tasks_and_permission_denied_leave_the_engine_and_tasks_untouched(self):
        for exit_code, error in ((0, "already exists"), (0x80070005, "could not verify")):
            with (self.subTest(exit_code=exit_code),
                  patch.object(schedule, "_query_task", return_value=subprocess.CompletedProcess([], exit_code)),
                  patch.object(schedule, "_stage_engine") as stage,
                  patch.object(subprocess, "Popen") as spawn,
                  self.assertRaisesRegex(BackupError, error)):
                schedule.start_registration(sample(), "rclone")
            stage.assert_not_called()
            spawn.assert_not_called()

    def test_native_prompt_owns_the_password_and_is_never_forced(self):
        plan = sample()
        with tempfile.TemporaryDirectory() as work, ExitStack() as stack:
            stack.enter_context(patch.object(schedule, "_query_task",
                                            return_value=subprocess.CompletedProcess([], -2147024894)))
            stack.enter_context(patch.object(schedule, "_stage_engine"))
            stack.enter_context(patch.object(schedule, "_windows_tool", side_effect=lambda name: name))
            stack.enter_context(patch.object(schedule.DailyBackup, "workdir", new_callable=PropertyMock,
                                            return_value=work))
            stack.enter_context(patch.object(schedule.Path, "mkdir"))
            stack.enter_context(patch.object(subprocess, "CREATE_NEW_CONSOLE", 16, create=True))
            spawn = stack.enter_context(patch.object(subprocess, "Popen"))
            _, definition = schedule.start_registration(plan, "test-rclone")
            self.assertEqual(definition.read_bytes(), plan.xml(enabled=False))
            spawn.assert_called_once_with(
                ["schtasks.exe", "/create", "/tn", "\\" + plan.name, "/xml", str(definition), "/rp", "*"],
                creationflags=16,
            )

    def test_registration_only_counts_matching_enabled_password_task(self):
        plan = sample()
        valid = plan.xml()
        change = lambda old, new: valid.decode("utf-16").replace(old, new).encode("utf-16")
        fixtures = (
            (valid, True),
            (valid.decode("utf-16").encode("utf-8"), True),  # Native redirection can change encoding.
            (change("Password", "S4U"), False),
            (change("LeastPrivilege", "HighestAvailable"), False),
            (change(plan.account.sid, "S-1-5-21-2"), False),
            (change("2026-12-05T06:00:00", "2026-12-05T09:00:00"), False),
            (change("2026-12-05T06:00:00", "2026-12-05T06:00:00+14:00"), False),
            # Same winter wall-clock and same instant can still be fixed-offset
            # schedules that drift after a daylight-saving transition.
            (change("2026-12-05T06:00:00", "2026-12-05T06:00:00-08:00"), False),
            (change("2026-12-05T06:00:00", "2026-12-05T14:00:00Z"), False),
            (change("2026-12-05T06:00:00", "2026-12-05T06:00:00-07:00"), False),
            (change("<CalendarTrigger>", "<CalendarTrigger><EndBoundary>2026-12-06T06:00:00</EndBoundary>"), False),
            (change("<Settings>", "<Settings><StartWhenAvailable>false</StartWhenAvailable>"), False),
            (change("<Settings>", "<Settings><StartWhenAvailable>0</StartWhenAvailable>"), False),
            (change("google:", "other:"), False),
            (change("<Enabled>true</Enabled>", "<Enabled>false</Enabled>"), False),
            (b"not task XML", False),
        )
        for content, good in fixtures:
            with self.subTest(good=good), patch.object(
                    schedule, "_query_task", return_value=subprocess.CompletedProcess([], 0, content, b"")):
                if good:
                    schedule.verify_registration(plan)
                else:
                    with self.assertRaises(BackupError):
                        schedule.verify_registration(plan)

    def test_never_enables_a_mismatched_or_already_enabled_registration(self):
        plan = replace(sample(), registration_id="fixture-marker")
        other = replace(plan, registration_id="other-marker")
        for xml in (other.xml(enabled=False), plan.xml()):
            with patch.object(schedule, "_query_task", return_value=subprocess.CompletedProcess([], 0, xml)), \
                 patch.object(schedule, "_capture") as capture:
                with self.assertRaises(BackupError):
                    schedule.activate_registration(plan)
                capture.assert_not_called()

    def test_enables_only_after_disabled_readback_and_checks_again(self):
        plan = replace(sample(), registration_id="fixture-marker")
        with patch.object(schedule, "_query_task", side_effect=[
            subprocess.CompletedProcess([], 0, plan.xml(enabled=False)),
            subprocess.CompletedProcess([], 0, plan.xml()),
        ]) as query, patch.object(schedule, "_windows_tool", return_value="schtasks.exe"), \
                patch.object(schedule, "_capture", return_value=subprocess.CompletedProcess([], 0)) as capture:
            schedule.activate_registration(plan)
            capture.assert_called_once_with("schtasks.exe", "/change", "/tn", "\\" + plan.name, "/enable")
            self.assertEqual(query.call_count, 2)

    def test_scheduled_engine_survives_source_removal_and_never_overwrites_wrong_bytes(self):
        with tempfile.TemporaryDirectory() as work:
            source = Path(work) / "periodically extracted" / "rclone.exe"
            source.parent.mkdir()
            source.write_bytes(b"engine v1")
            target = Path(work) / "scheduled" / hashlib.sha256(b"engine v1").hexdigest() / "rclone.exe"
            schedule._stage_engine(source, target)
            source.unlink()
            schedule._stage_engine(source, target)
            self.assertEqual(target.read_bytes(), b"engine v1")
            target.write_bytes(b"unrecognized")
            with self.assertRaises(BackupError):
                schedule._stage_engine(source, target)
            self.assertEqual(target.read_bytes(), b"unrecognized")

    def test_registration_rejects_extra_repetitions_or_random_delay(self):
        plan = sample()
        extra_recurrences = (
            "<Repetition><Interval>PT1M</Interval><Duration>P1D</Duration></Repetition>",
            "<Repetition><Interval>PT1M</Interval></Repetition>",
            "<RandomDelay>PT12H</RandomDelay>",
            "<RandomDelay>PT0.001S</RandomDelay>",
            "<RandomDelay>P1D</RandomDelay>",
            "<RandomDelay>invalid</RandomDelay>",
        )
        for recurrence in extra_recurrences:
            before = "<CalendarTrigger>" if recurrence.startswith("<Repetition>") else "<ScheduleByDay>"
            replacement = before + recurrence if recurrence.startswith("<Repetition>") else recurrence + before
            content = plan.xml().decode("utf-16").replace(
                before, replacement).encode("utf-16")
            with self.subTest(recurrence=recurrence), patch.object(
                    schedule, "_query_task", return_value=subprocess.CompletedProcess([], 0, content, b"")):
                with self.assertRaises(BackupError):
                    schedule.verify_registration(plan)

    def test_registration_accepts_explicit_zero_random_delay(self):
        plan = sample()
        for zero in ("PT0M", "PT0S", "PT0H0M0S", "P0D", "P0DT0H0M0.000S"):
            content = plan.xml().decode("utf-16").replace(
                "<ScheduleByDay>", f"<RandomDelay>{zero}</RandomDelay><ScheduleByDay>").encode("utf-16")
            with self.subTest(zero=zero), patch.object(
                    schedule, "_query_task", return_value=subprocess.CompletedProcess([], 0, content, b"")):
                schedule.verify_registration(plan)


class ScheduledCopyTests(unittest.TestCase):
    def test_actual_scheduled_command_and_restore_use_explicit_config_and_preserve_files(self):
        binary = os.environ.get("DFB_TEST_RCLONE") or shutil.which("rclone")
        if not binary:
            self.skipTest("rclone is not available")
        flags = subprocess.run([binary, "help", "flags"], capture_output=True, timeout=20, check=True)
        if b"--log-file-max-size" not in flags.stdout:
            self.skipTest("rclone with log rotation is not available")
        with tempfile.TemporaryDirectory(prefix="daily backup café ") as work:
            base = Path(work)
            source, drive, decoy, restored = (base / name for name in (
                "one source & notes", "simulated Drive", "not the destination", "restored files"))
            for folder in (source, drive, decoy):
                folder.mkdir()
            (source / "empty dir").mkdir()
            filename = "café.txt"
            (source / filename).write_bytes(b"version one")
            config = base / "explicit rclone.conf"
            config.write_text(f"[google]\ntype = alias\nremote = {drive}\n", encoding="utf-8")
            other = base / "default rclone.conf"
            other.write_text(f"[google]\ntype = alias\nremote = {decoy}\n", encoding="utf-8")
            remote = destination("google:", "Daily bits", "HOST", str(source))
            plan = schedule.DailyBackup("fixture", ACCOUNT, START, str(source), remote,
                                       str(config), binary, str(base / "copy.log"))
            env = {k: v for k, v in os.environ.items() if not k.upper().startswith("RCLONE_")}
            env["RCLONE_CONFIG"] = str(other)

            def copy(argv):
                result = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

            copy(plan.command())
            remote_path = drive / remote.removeprefix("google:")
            self.assertEqual((remote_path / filename).read_bytes(), b"version one")
            (remote_path / "drive only.md").write_bytes(b"keep")
            (source / filename).write_bytes(b"version two updated")
            copy(plan.command())
            copy([binary, "copy", "--config", str(config), "--create-empty-src-dirs",
                  "--", remote, str(restored)])
            self.assertEqual((restored / filename).read_bytes(), b"version two updated")
            self.assertEqual((restored / "drive only.md").read_bytes(), b"keep")
            self.assertTrue((restored / "empty dir").is_dir())
            self.assertFalse(list(decoy.iterdir()))
            self.assertTrue((base / "copy.log").is_file())


if __name__ == "__main__":
    unittest.main()
