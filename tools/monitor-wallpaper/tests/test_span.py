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

    def test_rejects_empty_or_degenerate_monitors(self) -> None:
        for rectangles in ([], [Rect(0, 0, 0, 100)]):
            with self.subTest(rectangles=rectangles), self.assertRaises(ValueError):
                crop_boxes((100, 100), rectangles)


if __name__ == "__main__":
    unittest.main()
