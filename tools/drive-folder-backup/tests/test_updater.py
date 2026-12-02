import hashlib
from http.client import IncompleteRead
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import updater


def release(version="1.1.0", data=b"verified", **kwargs):
    tag = updater.TAG + version
    r = {"tag_name": tag, "draft": False, "prerelease": False, "immutable": True,
         "assets": [{"name": updater.EXE, "size": len(data),
                     "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
                     "browser_download_url": f"{updater.RELEASE_PAGE}/download/{tag}/{updater.EXE}"}]}
    r.update(kwargs)
    return r


class ReleaseTests(unittest.TestCase):
    def test_selects_only_newest_stable_app_release(self):
        builds = [release("1.9.0"), release("1.11.0"), release("9.0.0", prerelease=True),
                  release("8.0.0", draft=True), release(tag_name="unrelated-v10.1.0")]
        self.assertEqual(updater.choose_update(builds, "1.0.0").version, "1.11.0")
        self.assertIsNone(updater.choose_update(builds, "2.0.0"))
        self.assertIsNone(updater.choose_update([release("1.0.0")]))

    def test_refuses_mutable_release_missing_metadata_and_duplicate_exes(self):
        r = release()
        a = r["assets"][0]
        for changes in ({"immutable": False}, {"assets": [a, a]}, {"assets": []},
                        {"assets": [{**a, "digest": None}]}, {"assets": [{**a, "size": True}]},
                        {"assets": [{**a, "size": updater.MAX_BINARY + 1}]},
                        {"assets": [{**a, "browser_download_url": "https://example.com/DriveFolderBackup.exe"}]}):
            with self.subTest(changes=changes), self.assertRaises(updater.UpdateError):
                updater.choose_update([release(**changes)])

    def test_only_https_github_download_hosts_are_allowed(self):
        for url in ("http://github.com/x", "https://github.com.example.com/x",
                    "https://github.com@example.com/x", "file:///tmp/x"):
            with self.subTest(url=url):
                self.assertFalse(updater.trusted_url(url))
        self.assertTrue(updater.trusted_url("https://release-assets.githubusercontent.com/path"))

    def test_stage_keeps_target_unchanged_and_removes_failed_download(self):
        with tempfile.TemporaryDirectory(prefix="drive update ") as directory:
            directory = Path(directory)
            target = directory / updater.EXE
            target.write_bytes(b"previous")
            update = updater.choose_update([release()])
            for data in (b"tampered", b"tiny", b"too much data"):
                with self.subTest(data=data), patch.object(updater, "request", return_value=io.BytesIO(data)):
                    with self.assertRaises(updater.UpdateError):
                        updater.stage_update(update, target)
                    self.assertEqual(list(directory.iterdir()), [target])
                    self.assertEqual(target.read_bytes(), b"previous")
            with patch.object(updater, "request", return_value=io.BytesIO(b"verified")):
                staged = updater.stage_update(update, target)
            self.assertEqual(staged.read_bytes(), b"verified")
            self.assertEqual(target.read_bytes(), b"previous")
            self.assertEqual(staged.parent, target.parent)


if __name__ == "__main__":
    unittest.main()


class InterruptedResponseTests(unittest.TestCase):
    def test_incomplete_release_index_reports_a_friendly_error(self):
        with patch.object(updater, "request", side_effect=IncompleteRead(b"[")):
            with self.assertRaisesRegex(updater.UpdateError, "Could not read"):
                updater.fetch_update()

    def test_incomplete_asset_removes_stage_and_preserves_current_exe(self):
        class Truncated(io.BytesIO):
            def read(self, size=-1):
                raise IncompleteRead(b"partial")

        candidate = updater.choose_update([release()])
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / updater.EXE
            target.write_bytes(b"current")
            with patch.object(updater, "request", return_value=Truncated()):
                with self.assertRaisesRegex(updater.UpdateError, "interrupted"):
                    updater.stage_update(candidate, target)
            self.assertEqual(target.read_bytes(), b"current")
            self.assertEqual(list(Path(tmp).iterdir()), [target])
