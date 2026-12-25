import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from android_build_install_linux import signing


class SigningTests(unittest.TestCase):
    PIN = ("com.example.app", "a" * 64)

    def test_explicit_pin_and_no_pin(self):
        with tempfile.TemporaryDirectory(prefix="project root ") as td:
            p = Path(td)
            self.assertIsNone(signing.load_pin(p, p))
            f = p / "android-signing-pin.json"
            f.write_text(json.dumps({"package": self.PIN[0], "signerSha256": self.PIN[1].upper()}))
            self.assertEqual(signing.load_pin(p, p), self.PIN)
            f.write_text("{}")
            with self.assertRaises(signing.SigningError):
                signing.load_pin(p, p)

    def test_package_signer_and_versions(self):
        good = signing.Identity(*self.PIN, 2)
        signing.validate(good, self.PIN, good)
        signing.validate(good, self.PIN, signing.Identity(*self.PIN, 1))
        for bad, installed in [
            (signing.Identity("com.other.app", self.PIN[1], 2), None),
            (signing.Identity(self.PIN[0], "b" * 64, 2), None),
            (good, signing.Identity(self.PIN[0], "b" * 64, 1)),
            (good, signing.Identity(*self.PIN, 3)),
        ]:
            with self.assertRaises(signing.SigningError):
                signing.validate(bad, self.PIN, installed)

    def test_actual_command_contract(self):
        with tempfile.TemporaryDirectory(prefix="APK spaces ") as td:
            candidate = Path(td) / "new apk.apk"
            candidate.write_bytes(b"fake")
            calls = []
            installed = {"present": True, "signer": self.PIN[1], "code": 2, "query": 0}

            def run(argv):
                calls.append(argv)
                if argv[0] == "aapt":
                    code = 2 if argv[-1] == str(candidate) else installed["code"]
                    return SimpleNamespace(returncode=0, stdout=f"package: name='{self.PIN[0]}' versionCode='{code}'")
                if argv[0] == "apksigner":
                    cert = self.PIN[1] if argv[-1] == str(candidate) else installed["signer"]
                    return SimpleNamespace(returncode=0, stdout=f"Signer #1 certificate SHA-256 digest: {cert}")
                if "list" in argv:
                    return SimpleNamespace(returncode=installed["query"], stdout="package:" + self.PIN[0] if installed["present"] else "")
                if "path" in argv:
                    return SimpleNamespace(returncode=0, stdout="package:/data/app/base.apk\npackage:/data/app/split_config.apk")
                if "pull" in argv:
                    Path(argv[-1]).write_bytes(b"installed")
                    return SimpleNamespace(returncode=0, stdout="")
                raise AssertionError(argv)

            self.assertIn("installed certificate verified", signing.preflight(candidate, self.PIN, "aapt", "apksigner", run, "adb", "serial"))
            self.assertIn("no selected device", signing.preflight(candidate, self.PIN, "aapt", "apksigner", run))
            installed["present"] = False
            self.assertIn("not installed", signing.preflight(candidate, self.PIN, "aapt", "apksigner", run, "adb", "serial"))
            installed["query"] = 1
            with self.assertRaisesRegex(signing.SigningError, "unknown"):
                signing.preflight(candidate, self.PIN, "aapt", "apksigner", run, "adb", "serial")
            installed.update(present=True, query=0, signer="b" * 64)
            with self.assertRaisesRegex(signing.SigningError, "Installed package/signer"):
                signing.preflight(candidate, self.PIN, "aapt", "apksigner", run, "adb", "serial")
            installed.update(signer=self.PIN[1], code=3)
            with self.assertRaisesRegex(signing.SigningError, "downgrade"):
                signing.preflight(candidate, self.PIN, "aapt", "apksigner", run, "adb", "serial")
            self.assertFalse(any("install" in argv or "uninstall" in argv for argv in calls))

    def test_unverifiable_signer(self):
        def run(argv):
            if argv[0] == "aapt":
                return SimpleNamespace(returncode=0, stdout="package: name='com.example.app' versionCode='1'")
            return SimpleNamespace(returncode=0, stdout="No signer found")
        with self.assertRaisesRegex(signing.SigningError, "ambiguous"):
            signing.inspect(Path("fake.apk"), "aapt", "apksigner", run)


if __name__ == "__main__":
    unittest.main()
