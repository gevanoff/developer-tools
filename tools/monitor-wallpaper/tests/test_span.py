from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PIL import Image

from monitor_wallpaper.monitors import Monitor, Rect
from monitor_wallpaper.span import crop_boxes, write_crops


class SpanTests(unittest.TestCase):
    def test_negative_coordinates_and_mixed_geometry(self) -> None:
        rectangles = [Rect(-100, -50, 0, 50), Rect(0, 0, 200, 100)]
        self.assertEqual(crop_boxes((300, 150), rectangles), [(0, 0, 100, 100), (100, 50, 300, 150)])

    def test_center_fill_crops_source_without_squashing(self) -> None:
        rectangles = [Rect(-100, 0, 0, 100), Rect(0, 0, 100, 100)]
        self.assertEqual(crop_boxes((400, 100), rectangles), [(100, 0, 200, 100), (200, 0, 300, 100)])

    def test_crops_have_correct_pixels_and_names_for_duplicate_models(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            source = directory / "color stripes Ω.png"
            image = Image.new("RGB", (6, 2))
            for x in range(6):
                for y in range(2):
                    image.putpixel((x, y), (255, 0, 0) if x < 2 else (0, 255, 0) if x < 4 else (0, 0, 255))
            image.save(source)
            monitors = [Monitor(i, f"MODEL#{i}", Rect((i - 1) * 2, 0, i * 2, 2), "") for i in range(3)]
            outputs = write_crops(source, monitors, directory / "output")
            self.assertEqual(len(set(outputs.values())), 3)
            for monitor, expected in zip(monitors, [(255, 0, 0), (0, 255, 0), (0, 0, 255)], strict=True):
                with Image.open(outputs[monitor.device_path]) as crop:
                    self.assertEqual(crop.size, (2, 2))
                    self.assertEqual(crop.getpixel((0, 0)), expected)

    def test_unchanged_source_and_geometry_reuse_existing_crop_set(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.png"
            Image.new("RGB", (8, 4), "red").save(source)
            monitors = [Monitor(0, "DISPLAY#A", Rect(0, 0, 4, 4), "")]
            first = write_crops(source, monitors, root / "crops")
            target = Path(first["DISPLAY#A"])
            before = target.stat().st_mtime_ns
            second = write_crops(source, monitors, root / "crops")
            self.assertEqual(first, second)
            self.assertEqual(target.stat().st_mtime_ns, before)
            self.assertEqual(len(list((root / "crops").iterdir())), 1)

    def test_source_bytes_or_monitor_geometry_change_cache_identity(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.png"
            Image.new("RGB", (8, 4), "red").save(source)
            original = [Monitor(0, "DISPLAY#A", Rect(0, 0, 4, 4), "")]
            first = write_crops(source, original, root / "crops")
            Image.new("RGB", (8, 4), "blue").save(source)
            second = write_crops(source, original, root / "crops")
            moved = [Monitor(0, "DISPLAY#A", Rect(1, 0, 5, 4), "")]
            third = write_crops(source, moved, root / "crops")
            self.assertEqual(len({first["DISPLAY#A"], second["DISPLAY#A"], third["DISPLAY#A"]}), 3)
            self.assertTrue(all(Path(p).exists() for p in (
                first["DISPLAY#A"], second["DISPLAY#A"], third["DISPLAY#A"]
            )))

    def test_missing_or_corrupt_cached_crop_is_regenerated(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.png"
            Image.new("RGB", (4, 4), "green").save(source)
            monitors = [
                Monitor(0, "DISPLAY#A", Rect(0, 0, 2, 4), ""),
                Monitor(1, "DISPLAY#B", Rect(2, 0, 4, 4), ""),
            ]
            first = write_crops(source, monitors, root / "crops")
            preserved = Path(first["DISPLAY#A"])
            before = preserved.stat().st_mtime_ns
            corrupt = Path(first["DISPLAY#B"])
            corrupt.write_bytes(b"not a PNG")
            second = write_crops(source, monitors, root / "crops")
            self.assertEqual(first, second)
            self.assertEqual(preserved.stat().st_mtime_ns, before)
            with Image.open(corrupt) as png:
                png.load()
                self.assertEqual(png.format, "PNG")
                self.assertEqual(png.size, (2, 4))
            corrupt.unlink()
            third = write_crops(source, monitors, root / "crops")
            self.assertEqual(first, third)
            self.assertTrue(corrupt.exists())

    def test_rejects_empty_or_degenerate_monitors(self) -> None:
        for rectangles in ([], [Rect(0, 0, 0, 100)]):
            with self.subTest(rectangles=rectangles), self.assertRaises(ValueError):
                crop_boxes((100, 100), rectangles)


if __name__ == "__main__":
    unittest.main()
