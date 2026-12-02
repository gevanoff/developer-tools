from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from monitor_wallpaper.config import WallpaperConfig, load_config, parse_config, save_config, snapshot
from monitor_wallpaper.monitors import Monitor, Rect


class ConfigTests(unittest.TestCase):
    def test_relative_unicode_paths_and_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            config = parse_config({"version": 1, "wallpapers": {"DISPLAY#α": "photos/blue sky Ω.png"}, "position": "fill"}, directory)
            self.assertEqual(config.wallpapers["DISPLAY#α"], str((directory / "photos/blue sky Ω.png").resolve()))
            path = directory / "config.json"
            save_config(path, config)
            self.assertEqual(load_config(path), config)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["version"], 1)

    def test_rejects_malformed_duplicate_and_unknown_fields(self) -> None:
        cases = [
            {},
            {"version": True, "wallpapers": {}},
            {"version": 1, "wallpapers": []},
            {"version": 1, "wallpapers": {"ID": "a.png", "id": "b.png"}},
            {"version": 1, "wallpapers": {"ID": ""}},
            {"version": 1, "wallpapers": {}, "position": "other"},
            {"version": 1, "wallpapers": {}, "unexpected": 2},
        ]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError):
                parse_config(case, Path.cwd())

    def test_snapshot_keeps_absent_monitor_and_updates_active_one(self) -> None:
        existing = WallpaperConfig({"DISPLAY#OLD": "old.png", "DISPLAY#GONE": "gone.png"}, "fit", "span.png")
        monitors = [Monitor(0, "display#old", Rect(0, 0, 100, 100), "new.png")]
        updated = snapshot(existing, monitors, "fill")
        self.assertEqual(updated.wallpapers, {"DISPLAY#GONE": "gone.png", "display#old": "new.png"})
        self.assertEqual(updated.position, "fill")
        self.assertIsNone(updated.span_source)

    def test_bad_config_does_not_replace_existing_file(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.json"
            path.write_text('existing', encoding="utf-8")
            with self.assertRaises(ValueError):
                save_config(path, WallpaperConfig({"ID": ""}))
            self.assertEqual(path.read_text(encoding="utf-8"), 'existing')

    def test_duplicate_json_keys_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.json"
            path.write_text('{"version": 1, "wallpapers": {"same": "a.png", "same": "b.png"}}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Duplicate JSON key"):
                load_config(path)


if __name__ == "__main__":
    unittest.main()
