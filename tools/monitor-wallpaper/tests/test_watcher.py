import unittest
from unittest.mock import patch

import win32con

from monitor_wallpaper import watcher


class FakeTimers:
    def __init__(self) -> None:
        self.set_calls = []
        self.killed = []

    def SetTimer(self, hwnd: int, timer: int, delay: int, callback: object) -> int:
        self.set_calls.append((hwnd, timer, delay))
        return timer

    def KillTimer(self, hwnd: int, timer: int) -> int:
        self.killed.append((hwnd, timer))
        return 1


class WatcherTests(unittest.TestCase):
    def setUp(self) -> None:
        self.watcher = watcher.Watcher()
        self.watcher.broadcast_hwnd = 10
        self.watcher.message_hwnd = 20

    def test_broadcasts_are_forwarded_to_the_message_only_window(self) -> None:
        with patch.object(watcher.win32gui, "PostMessage") as post:
            self.watcher._wndproc(10, win32con.WM_DISPLAYCHANGE, 0, 0)
            self.watcher._wndproc(10, win32con.WM_DEVICECHANGE, 0, 0)
        self.assertEqual(post.call_count, 2)
        post.assert_called_with(20, watcher.WM_REAPPLY, 0, 0)

    def test_lock_defers_reapply_until_unlock(self) -> None:
        timers = FakeTimers()
        with patch.object(watcher, "_user32", timers):
            self.watcher._wndproc(20, watcher.WM_SESSION, watcher.WTS_SESSION_LOCK, 0)
            self.watcher._wndproc(20, watcher.WM_REAPPLY, 0, 0)
            self.assertEqual(timers.set_calls, [])
            self.assertTrue(self.watcher.pending)
            self.watcher._wndproc(20, watcher.WM_SESSION, watcher.WTS_SESSION_UNLOCK, 0)
        self.assertEqual(timers.set_calls, [(20, watcher.TIMER_ID, watcher.DEBOUNCE_MS)])

    def test_change_during_worker_is_retried_after_it_finishes(self) -> None:
        timers = FakeTimers()
        self.watcher.worker_active = True
        with patch.object(watcher, "_user32", timers):
            self.watcher._wndproc(20, win32con.WM_TIMER, watcher.TIMER_ID, 0)
            self.assertTrue(self.watcher.pending)
            self.watcher._wndproc(20, watcher.WM_FINISHED, 0, 0)
        self.assertFalse(self.watcher.worker_active)
        self.assertEqual(timers.set_calls, [(20, watcher.TIMER_ID, watcher.DEBOUNCE_MS)])


if __name__ == "__main__":
    unittest.main()
