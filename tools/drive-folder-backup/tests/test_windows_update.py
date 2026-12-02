"""Offline Windows acceptance for replacement and rollback without opening the candidate."""
import base64
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import updater


@unittest.skipUnless(os.name == "nt", "Windows replacement API required")
class WindowsUpdateTests(unittest.TestCase):
    def test_replace_and_keep_previous_when_verified(self):
        helper = Path(updater.__file__).with_name("apply_update.ps1").read_text(encoding="utf-8")
        launch = 'Start-Process -FilePath $target -WorkingDirectory ([IO.Path]::GetDirectoryName($target))'
        self.assertIn(launch, helper)
        helper = helper.replace(launch, 'Write-Output "replacement completed"')
        helper = helper[:helper.index("    try {\n        $shell = New-Object")] + helper[helper.index("    exit 1\n} finally"):]

        encoded = base64.b64encode(helper.encode("utf-16-le")).decode("ascii")
        windows = Path(os.environ["SystemRoot"]) / "System32"
        ps = windows / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        new, old = windows / "whoami.exe", windows / "hostname.exe"
        env = {**os.environ, "DFB_TEST_PE": str(new), "PSModulePath": str(ps.parent / "Modules")}
        product = subprocess.check_output([str(ps), "-NoProfile", "-NonInteractive", "-Command",
            "$i=[Diagnostics.FileVersionInfo]::GetVersionInfo($env:DFB_TEST_PE);"
            "'{0}.{1}.{2}' -f $i.FileMajorPart,$i.FileMinorPart,$i.FileBuildPart"],
            env=env, text=True).strip()
        old_sha, new_sha = updater.sha256(old), updater.sha256(new)

        with tempfile.TemporaryDirectory(prefix="Portable update spaces ") as root:
            target = Path(root) / updater.EXE
            stage = Path(root) / ".DriveFolderBackup-test01.next"
            backup = target.with_name(target.name + ".previous.exe")
            user_data = Path(root) / "settings.json"
            user_data.write_bytes(b"unchanged")
            for label, digest, correct in [(product, "a" * 64, False), ("0.0.0", new_sha, False),
                                            (product, new_sha, True)]:
                with self.subTest(label=label, correct=correct):
                    shutil.copyfile(old, target)
                    shutil.copyfile(new, stage)
                    values = {**env, "DFB_TARGET": str(target), "DFB_STAGE": str(stage),
                              "DFB_OLD_SHA": old_sha, "DFB_NEW_SHA": digest, "DFB_VERSION": label}
                    result = subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                                            env=values, capture_output=True, timeout=30)
                    self.assertEqual(result.returncode, 0 if correct else 1, result.stderr.decode(errors="replace"))
                    self.assertFalse(stage.exists())
                    self.assertEqual(updater.sha256(target), new_sha if correct else old_sha)
                    self.assertEqual(backup.exists(), correct)
                    if correct:
                        self.assertEqual(updater.sha256(backup), old_sha)
                    self.assertEqual(user_data.read_bytes(), b"unchanged")
