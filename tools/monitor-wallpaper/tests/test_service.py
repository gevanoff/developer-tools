from __future__ import annotations

import tempfile
import unittest
import argparse
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from monitor_wallpaper.cli import _run_desktop_command
from monitor_wallpaper.config import WallpaperConfig, load_config, save_config
from monitor_wallpaper.monitors import Monitor, Rect
from monitor_wallpaper.service import apply_and_remember, apply_assignments


class FakeDesktop:
    def __init__(self, monitors: list[Monitor]) -> None:
        self._monitors = monitors
        self.calls: list[tuple[str, str]] = []

    def monitors(self) -> list[Monitor]:
        return self._monitors

    def __enter__(self) -> "FakeDesktop":
        return self

    def __exit__(self, *args: object) -> None:
        pass

    def set_wallpaper(self, monitor_id: str, image: Path) -> None:
        self.calls.append((monitor_id, str(image)))

    def set_position(self, fit: str) -> None:
        self.calls.append(("position", fit))


class ApplyTests(unittest.TestCase):
    def test_missing_monitor_is_skipped_and_bad_image_leaves_its_monitor_alone(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            image = Path(temp) / "good image.png"
            Image.new("RGB", (2, 2), "red").save(image)
            monitors = [Monitor(0, "ID-A", Rect(0, 0, 2, 2), "old-a"), Monitor(1, "ID-B", Rect(2, 0, 4, 2), "old-b")]
            desktop = FakeDesktop(monitors)
            config = WallpaperConfig({"id-a": str(image), "id-b": str(Path(temp) / "missing.png"), "ID-MISSING": "not-present.png"}, "fill")
            result = apply_assignments(desktop, config)
            self.assertFalse(result.ok)
            self.assertEqual(desktop.calls, [("ID-A", str(image))])
            self.assertEqual(len(result.errors), 1)
            self.assertTrue(any("ID-MISSING" in message for message in result.skipped))
            self.assertTrue(any("Global fit" in message for message in result.skipped))

    def test_empty_monitor_list_is_a_failure_and_does_not_apply(self) -> None:
        desktop = FakeDesktop([])
        result = apply_assignments(desktop, WallpaperConfig({"id": "image.png"}))
        self.assertFalse(result.ok)
        self.assertEqual(desktop.calls, [])

    def test_import_preserves_previously_saved_disconnected_display(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            image = directory / "new.png"
            Image.new("RGB", (2, 2), "red").save(image)
            saved = directory / "saved.json"
            imported = directory / "import.json"
            save_config(saved, WallpaperConfig({"old-offline": str(directory / "old.png")}))
            save_config(imported, WallpaperConfig({"active": str(image)}, "fill"))
            desktop = FakeDesktop([Monitor(0, "ACTIVE", Rect(0, 0, 2, 2), "old")])
            args = argparse.Namespace(command="apply-config", config=imported)
            with patch("monitor_wallpaper.cli.DesktopWallpaper", return_value=desktop), \
                 patch("monitor_wallpaper.cli.default_config_path", return_value=saved), \
                 patch("monitor_wallpaper.cli.config_lock", return_value=nullcontext()):
                self.assertEqual(_run_desktop_command(args), 0)
            persisted = load_config(saved)
            self.assertIn("old-offline", persisted.wallpapers)
            self.assertEqual(desktop.calls, [("ACTIVE", str(image)), ("position", "fill")])

    def test_save_failure_reports_that_wallpaper_was_already_changed(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            image = Path(temp) / "valid.png"
            Image.new("RGB", (2, 2), "red").save(image)
            desktop = FakeDesktop([Monitor(0, "active", Rect(0, 0, 2, 2), "old")])
            with patch("monitor_wallpaper.service.save_config", side_effect=OSError("disk full")):
                with self.assertRaisesRegex(RuntimeError, "Wallpapers were applied.*saving.*disk full"):
                    apply_and_remember(desktop, WallpaperConfig({"active": str(image)}), Path(temp) / "config.json", persist=True)


if __name__ == "__main__":
    unittest.main()
