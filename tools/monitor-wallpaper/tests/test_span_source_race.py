import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from monitor_wallpaper.monitors import Monitor, Rect
from monitor_wallpaper.span import write_crops

class SpanRace(unittest.TestCase):
    def test_source_replacement_during_decode_cannot_poison_cache(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.png"
            replacement = root / "replacement.png"
            Image.new("RGB", (4, 4), "red").save(source)
            original_bytes = source.read_bytes()
            Image.new("RGB", (4, 4), "blue").save(replacement)
            monitors = [Monitor(0, "DISPLAY#A", Rect(0, 0, 4, 4), "")]
            real_open = Image.open
            calls = 0
            def open_with_replacement(*args, **kwargs):
                nonlocal calls
                calls += 1
                if calls == 2:
                    replacement.replace(source)
                return real_open(*args, **kwargs)
            with patch.object(Image, "open", side_effect=open_with_replacement):
                first = write_crops(source, monitors, root / "crops")
            second = write_crops(source, monitors, root / "crops")
            source.write_bytes(original_bytes)
            third = write_crops(source, monitors, root / "crops")
            self.assertEqual(first, third)
            self.assertNotEqual(first, second)
            for paths, expected in [(first, (255, 0, 0)), (second, (0, 0, 255))]:
                with Image.open(paths["DISPLAY#A"]) as crop:
                    self.assertEqual(crop.getpixel((0, 0)), expected)

    def test_corrupt_replacement_before_capture_is_not_published(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.png"
            replacement = root / "replacement.png"
            Image.new("RGB", (4, 4), "red").save(source)
            data = bytearray(source.read_bytes())
            offset = 8
            while offset < len(data):
                size = struct.unpack_from(">I", data, offset)[0]
                if data[offset + 4:offset + 8] == b"IDAT":
                    data[offset + 8 + size] ^= 1  # corrupt CRC, not pixels
                    break
                offset += 12 + size
            else:
                self.fail("Fixture has no IDAT chunk")
            replacement.write_bytes(data)
            monitors = [Monitor(0, "DISPLAY#A", Rect(0, 0, 4, 4), "")]
            real_open = Path.open

            def replace_before_capture(path, *args, **kwargs):
                if path == source and replacement.exists():
                    replacement.replace(source)
                return real_open(path, *args, **kwargs)

            with patch.object(Path, "open", replace_before_capture):
                with self.assertRaisesRegex(ValueError, "Cannot read image"):
                    write_crops(source, monitors, root / "crops")
            self.assertFalse((root / "crops").exists())
