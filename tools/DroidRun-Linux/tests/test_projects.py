import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from android_build_install_linux import projects as pr


def touch(path: Path, text: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


GODOT_PRESET = '[preset.0]\nname="Android"\nplatform="Android"\n'


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / "my repo"
        self.repo.mkdir()

    def test_lists_valid_projects_beneath_with_kinds(self):
        touch(self.repo / "android app" / "gradlew")
        touch(self.repo / "android app" / "app" / "src" / "main" / "AndroidManifest.xml")
        touch(self.repo / "games" / "space" / "project.godot")
        touch(self.repo / "games" / "space" / "export_presets.cfg", GODOT_PRESET)
        touch(self.repo / "tools" / "flutter" / "android-build-install.json",
              '{"version": 1, "backend": "custom", "executable": "flutter", "apk": "a.apk"}')
        touch(self.repo / "server" / "gradlew")  # Gradle, but not Android
        touch(self.repo / "node_modules" / "x" / "gradlew")  # skipped folder
        found = pr.discover(str(self.repo))
        by_path = {c.relative: c for c in found.candidates}
        self.assertEqual(set(by_path), {"android app", os.path.join("games", "space"),
                                        os.path.join("tools", "flutter"), "server"})
        self.assertEqual(by_path["android app"].kind, "Gradle")
        self.assertTrue(by_path["android app"].recommended)
        self.assertEqual(by_path[os.path.join("games", "space")].kind, "Godot")
        self.assertEqual(by_path[os.path.join("tools", "flutter")].kind, "Custom build")
        self.assertFalse(by_path["server"].recommended)
        self.assertIn("AndroidManifest", by_path["server"].note)
        self.assertFalse(found.truncated)

    def test_godot_without_android_preset_is_not_recommended(self):
        touch(self.repo / "project.godot")
        candidate = pr.discover(str(self.repo)).candidates[0]
        self.assertEqual(candidate.relative, ".")
        self.assertFalse(candidate.recommended)
        self.assertIn("export preset", candidate.note)

    def test_a_project_owns_its_subtree(self):
        touch(self.repo / "project.godot")
        touch(self.repo / "android" / "build" / "gradlew")
        touch(self.repo / "android" / "gradlew")
        self.assertEqual([c.relative for c in pr.discover(str(self.repo)).candidates], ["."])

    def test_module_folder_offers_the_enclosing_project(self):
        touch(self.repo / "gradlew")
        module = self.repo / "app" / "src"
        touch(module / "main" / "AndroidManifest.xml")
        found = pr.discover(str(module))
        self.assertEqual(len(found.candidates), 1)
        self.assertTrue(found.candidates[0].outside)
        self.assertEqual(found.candidates[0].path, str(self.repo.resolve()))

    def test_depth_and_folder_limits(self):
        touch(self.repo / "a" / "b" / "c" / "d" / "e" / "gradlew")
        self.assertEqual(pr.discover(str(self.repo)).candidates, [])
        for index in range(30):
            (self.repo / f"folder {index:02}").mkdir()
        found = pr.discover(str(self.repo), folder_limit=10)
        self.assertTrue(found.truncated)

    def test_invalid_config_is_listed_with_a_note(self):
        touch(self.repo / "android-build-install.json", "{not json")
        candidate = pr.discover(str(self.repo)).candidates[0]
        self.assertFalse(candidate.recommended)
        self.assertIn("errors", candidate.note)


class NameTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        patcher = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(Path(self.temp.name) / "config")})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.project = Path(self.temp.name) / "chess app"
        self.project.mkdir()

    def test_rename_and_reset(self):
        self.assertEqual(pr.display_name(str(self.project)), "chess app")
        self.assertEqual(pr.set_name(str(self.project), "  Chatturanga \n (phone)  "), "Chatturanga (phone)")
        self.assertEqual(pr.display_name(str(self.project)), "Chatturanga (phone)")
        self.assertEqual(pr.set_name(str(self.project), ""), "chess app")
        self.assertEqual(pr.load_names(), {})

    def test_folder_name_is_not_stored_and_long_names_are_capped(self):
        pr.set_name(str(self.project), "chess app")
        self.assertEqual(pr.load_names(), {})
        self.assertEqual(len(pr.set_name(str(self.project), "x" * 200)), pr.NAME_LIMIT)

    @unittest.skipUnless(shutil.which("git"), "Git is required")
    def test_repo_names_suffixes_and_reset_persist(self):
        repo = self.project
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "remote", "add", "origin",
                        "git@example.org:org/Chess.git"], check=True)
        phone, watch = repo / "phone app", repo / "watch app"
        phone.mkdir()
        watch.mkdir()
        pr.initialize_names([str(phone), str(watch)], [])
        self.assertEqual(pr.display_name(str(phone)), "Chess")
        self.assertEqual(pr.display_name(str(watch)), "Chess 2")
        pr.set_name(str(phone), "Custom")
        self.assertEqual(pr.display_name(str(phone)), "Custom")
        self.assertEqual(pr.set_name(str(phone), ""), "Chess")
        self.assertEqual(pr.set_name(str(watch), ""), "Chess 2")
        third = repo / "third app"
        third.mkdir()
        pr.initialize_names([str(third)], [])
        self.assertEqual(pr.display_name(str(third)), "Chess 3")
        pr.initialize_names([str(watch)], [])
        self.assertEqual(pr.display_name(str(watch)), "Chess 2")

    def test_legacy_names_and_existing_folder_defaults_are_preserved(self):
        existing = self.project
        legacy = existing / "legacy"
        legacy.mkdir()
        pr.core.save_json(pr.names_path(), {str(legacy): "CHESS"})
        new = existing / "new"
        new.mkdir()
        with mock.patch.object(pr, "repository_name", return_value="Chess"):
            pr.initialize_names([str(existing), str(new), str(legacy)],
                                [str(existing), str(legacy)])
        self.assertEqual(pr.display_name(str(existing)), "chess app")
        self.assertEqual(pr.display_name(str(legacy)), "CHESS")
        self.assertEqual(pr.display_name(str(new)), "Chess 2")
        self.assertEqual(pr.set_name(str(legacy), ""), "legacy")

    @unittest.skipUnless(shutil.which("git"), "Git is required")
    def test_missing_origin_and_non_git_fallback(self):
        self.assertEqual(pr.repository_name(str(self.project)), "chess app")
        subprocess.run(["git", "init", "-q", str(self.project)], check=True)
        nested = self.project / "build"
        nested.mkdir()
        self.assertEqual(pr.repository_name(str(nested)), "chess app")
        with mock.patch.object(pr.subprocess, "run", side_effect=FileNotFoundError):
            self.assertEqual(pr.repository_name(str(nested)), "build")

    def test_suffix_limit_and_folder_name_override(self):
        other = self.project / "other"
        other.mkdir()
        base = "X" * pr.NAME_LIMIT
        with mock.patch.object(pr, "repository_name", return_value=base):
            pr.initialize_names([str(self.project), str(other)], [])
        default = base[:-2] + " 2"
        self.assertEqual(pr.display_name(str(other)), default)
        self.assertEqual(pr.set_name(str(other), "other"), "other")
        self.assertEqual(pr.display_name(str(other)), "other")
        self.assertEqual(pr.set_name(str(other), ""), default)

    def test_corrupt_names_file_is_ignored(self):
        pr.names_path().parent.mkdir(parents=True, exist_ok=True)
        pr.names_path().write_text("[1, 2]", encoding="utf-8")
        self.assertEqual(pr.display_name(str(self.project)), "chess app")


class ScopeTests(unittest.TestCase):
    def test_selected_or_all(self):
        everything = ["/a", "/b", "/c"]
        self.assertEqual(pr.refresh_targets(everything, []), everything)
        self.assertEqual(pr.refresh_targets(everything, ["/c", "/a"]), ["/a", "/c"])
        self.assertEqual(pr.refresh_targets(everything, ["/gone"]), everything)

    def test_labels(self):
        self.assertEqual(pr.refresh_label(0), "Refresh All")
        self.assertEqual(pr.refresh_label(1), "Refresh Selected")
        self.assertEqual(pr.refresh_label(3), "Refresh 3 Selected")


if __name__ == "__main__":
    unittest.main()


class WrapperlessDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / "codex fuel"
        touch(self.repo / "android" / "settings.gradle.kts", 'rootProject.name = "x"\n')
        touch(self.repo / "android" / "app" / "src" / "main" / "AndroidManifest.xml")

    def test_a_settings_file_without_a_wrapper_is_listed(self):
        from android_build_install_linux import backends
        with mock.patch.object(backends, "installed_gradle", return_value="/usr/bin/gradle"):
            found = pr.discover(str(self.repo))
        self.assertEqual([c.relative for c in found.candidates], ["android"])
        self.assertTrue(found.candidates[0].recommended)
        self.assertIn("No Gradle wrapper", found.candidates[0].note)

    def test_no_wrapper_and_no_installed_gradle_is_not_recommended(self):
        from android_build_install_linux import backends
        with mock.patch.object(backends, "installed_gradle", return_value=""):
            candidate = pr.discover(str(self.repo)).candidates[0]
        self.assertFalse(candidate.recommended)
        self.assertIn("no Gradle installed", candidate.note)
