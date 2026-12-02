import unittest

from monitor_wallpaper.monitors import Monitor, Rect, attached_by_id, resolve_monitor


class MonitorMatchingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.monitors = [
            Monitor(0, r"\\?\DISPLAY#MODEL#SERIAL_A", Rect(-100, 0, 0, 200), "a.png"),
            Monitor(1, r"\\?\DISPLAY#MODEL#SERIAL_B", Rect(0, 0, 300, 200), "b.png"),
            Monitor(2, "disconnected", Rect(0, 0, 0, 0), "old.png"),
        ]

    def test_exact_device_path_case_insensitive_or_index(self) -> None:
        self.assertEqual(resolve_monitor(self.monitors, r"\\?\display#model#serial_b").index, 1)
        self.assertEqual(resolve_monitor(self.monitors, "0").wallpaper, "a.png")
        self.assertEqual(len(attached_by_id(self.monitors)), 2)

    def test_model_name_alone_and_detached_are_rejected(self) -> None:
        for selector in ("MODEL", "2", "not-present"):
            with self.subTest(selector=selector), self.assertRaises(ValueError):
                resolve_monitor(self.monitors, selector)

    def test_orientation_and_negative_coordinates(self) -> None:
        self.assertEqual(self.monitors[0].rect.orientation, "portrait")
        self.assertEqual(self.monitors[1].rect.orientation, "landscape")
        self.assertEqual(self.monitors[2].rect.orientation, "detached")


if __name__ == "__main__":
    unittest.main()
