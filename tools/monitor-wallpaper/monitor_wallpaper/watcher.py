"""Receive Windows broadcasts and debounce reapplication on a COM-owned worker."""

from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
import threading
import uuid
from ctypes import wintypes
from pathlib import Path

import pywintypes
import win32api
import win32con
import win32event
import win32gui
from comtypes import GUID

from .config import config_lock, default_config_path, load_config
from .service import apply_and_remember
from .wallpaper import DesktopWallpaper, enable_per_monitor_dpi_awareness

LOG = logging.getLogger(__name__)
WINDOW_CLASS = "MonitorWallpaper.BroadcastWindow.v1"
WINDOW_TITLE = "MonitorWallpaper background watcher"
MUTEX_NAME = "Local\\MonitorWallpaper.Watcher"
WM_REAPPLY = win32con.WM_APP + 1
WM_FINISHED = win32con.WM_APP + 2
WM_SESSION = win32con.WM_APP + 3
WM_WTSSESSION_CHANGE = 0x02B1
WTS_SESSION_LOCK = 7
WTS_SESSION_UNLOCK = 8
TIMER_ID = 1
DEBOUNCE_MS = 1500

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
_user32.SetTimer.restype = ctypes.c_size_t
_user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
_user32.KillTimer.restype = wintypes.BOOL
_user32.RegisterDeviceNotificationW.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
_user32.RegisterDeviceNotificationW.restype = wintypes.HANDLE
_user32.UnregisterDeviceNotification.argtypes = [wintypes.HANDLE]
_user32.UnregisterDeviceNotification.restype = wintypes.BOOL


class _MonitorFilter(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("device_type", wintypes.DWORD),
                ("reserved", wintypes.DWORD), ("class_guid", GUID), ("name", wintypes.WCHAR * 1)]


class Watcher:
    def __init__(self) -> None:
        self.broadcast_hwnd = 0
        self.message_hwnd = 0
        self.notification = None
        self.worker_active = False
        self.pending = False
        self.locked = False
        self.stopping = False
        self._registered_session = False

    def _schedule(self) -> None:
        if self.locked:
            self.pending = True
            return
        _user32.KillTimer(self.message_hwnd, TIMER_ID)
        if not _user32.SetTimer(self.message_hwnd, TIMER_ID, DEBOUNCE_MS, None):
            LOG.error("Could not start debounce timer: %s", ctypes.get_last_error())

    def _worker(self, hwnd: int) -> None:
        try:
            enable_per_monitor_dpi_awareness()
            with config_lock():
                path = default_config_path()
                if not path.exists():
                    LOG.info("No saved config yet; waiting for one")
                    return
                config = load_config(path)
                LOG.info("Reapplying saved wallpaper configuration")
                with DesktopWallpaper() as desktop:
                    result = apply_and_remember(desktop, config, path, persist=bool(config.span_source))
                    if result.errors:
                        LOG.warning("Display change reapply had %d error(s)", len(result.errors))
                    else:
                        LOG.info("Reapply complete: %d applied, %d missing", len(result.applied), len(result.skipped))
        except Exception:
            LOG.exception("Display change reapply failed; saved configuration was kept")
        finally:
            try:
                win32gui.PostMessage(hwnd, WM_FINISHED, 0, 0)
            except pywintypes.error:
                pass  # Window was closed while the worker finished.

    def _wndproc(self, hwnd: int, message: int, wparam: int, lparam: int) -> int:
        if hwnd == self.broadcast_hwnd:
            if message in (win32con.WM_DISPLAYCHANGE, win32con.WM_DEVICECHANGE):
                LOG.info("Received display/device change message 0x%04x", message)
                win32gui.PostMessage(self.message_hwnd, WM_REAPPLY, 0, 0)
                return 0
            if message == WM_WTSSESSION_CHANGE and wparam in (WTS_SESSION_LOCK, WTS_SESSION_UNLOCK):
                win32gui.PostMessage(self.message_hwnd, WM_SESSION, wparam, 0)
                return 0
            if message == win32con.WM_CLOSE:
                self.stopping = True
                if self._registered_session:
                    wts = ctypes.WinDLL("wtsapi32", use_last_error=True)
                    wts.WTSUnRegisterSessionNotification.argtypes = [wintypes.HWND]
                    wts.WTSUnRegisterSessionNotification(hwnd)
                    self._registered_session = False
                win32gui.DestroyWindow(hwnd)
                return 0
            if message == win32con.WM_DESTROY:
                win32gui.PostQuitMessage(0)
                return 0
        elif hwnd == self.message_hwnd:
            if message == WM_REAPPLY:
                self._schedule()
                return 0
            if message == WM_SESSION:
                self.locked = wparam == WTS_SESSION_LOCK
                if self.locked:
                    _user32.KillTimer(hwnd, TIMER_ID)
                    self.pending = True
                    LOG.info("Session locked; deferring wallpaper changes")
                else:
                    LOG.info("Session unlocked; scheduling wallpaper reapply")
                    self.pending = False
                    self._schedule()
                return 0
            if message == win32con.WM_TIMER and wparam == TIMER_ID:
                _user32.KillTimer(hwnd, TIMER_ID)
                if self.worker_active:
                    self.pending = True
                elif not self.locked and not self.stopping:
                    self.worker_active = True
                    threading.Thread(target=self._worker, args=(hwnd,), name="wallpaper-apply", daemon=False).start()
                return 0
            if message == WM_FINISHED:
                self.worker_active = False
                if self.pending and not self.stopping:
                    self.pending = False
                    self._schedule()
                return 0
        return win32gui.DefWindowProc(hwnd, message, wparam, lparam)

    def run(self, ready_token: str | None = None) -> None:
        mutex = win32event.CreateMutex(None, True, MUTEX_NAME)
        if win32api.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            win32api.CloseHandle(mutex)
            raise RuntimeError("A wallpaper watcher is already running in this session")
        atom = None
        try:
            instance = win32api.GetModuleHandle(None)
            window_class = win32gui.WNDCLASS()
            window_class.hInstance = instance
            window_class.lpszClassName = WINDOW_CLASS
            window_class.lpfnWndProc = self._wndproc
            atom = win32gui.RegisterClass(window_class)
            self.message_hwnd = win32gui.CreateWindowEx(0, atom, "", 0, 0, 0, 0, 0, win32con.HWND_MESSAGE, 0, instance, None)
            # Message-only windows cannot receive system broadcasts. This never-shown
            # top-level window forwards them to the message-only window above.
            self.broadcast_hwnd = win32gui.CreateWindowEx(0, atom, WINDOW_TITLE, 0, 0, 0, 0, 0, 0, 0, instance, None)
            event_filter = _MonitorFilter(ctypes.sizeof(_MonitorFilter), 5, 0,
                                          GUID("{E6F07B5F-EE97-4A90-B076-33F57BF4EAA7}"), "")
            self.notification = _user32.RegisterDeviceNotificationW(self.broadcast_hwnd, ctypes.byref(event_filter), 0)
            if not self.notification:
                raise ctypes.WinError(ctypes.get_last_error())
            wts = ctypes.WinDLL("wtsapi32", use_last_error=True)
            wts.WTSRegisterSessionNotification.argtypes = [wintypes.HWND, wintypes.DWORD]
            wts.WTSRegisterSessionNotification.restype = wintypes.BOOL
            self._registered_session = bool(wts.WTSRegisterSessionNotification(self.broadcast_hwnd, 0))
            if not self._registered_session:
                LOG.warning("Could not register session lock notifications: %s", ctypes.get_last_error())
            if ready_token:
                ready = win32event.OpenEvent(win32con.EVENT_MODIFY_STATE, False, _ready_name(ready_token))
                try:
                    win32event.SetEvent(ready)
                finally:
                    win32api.CloseHandle(ready)
            LOG.info("Wallpaper watcher started")
            win32gui.PostMessage(self.message_hwnd, WM_REAPPLY, 0, 0)
            win32gui.PumpMessages()
        finally:
            self.stopping = True
            if self._registered_session and self.broadcast_hwnd:
                wts.WTSUnRegisterSessionNotification.argtypes = [wintypes.HWND]
                wts.WTSUnRegisterSessionNotification(self.broadcast_hwnd)
            if self.notification:
                _user32.UnregisterDeviceNotification(self.notification)
            for hwnd in (self.message_hwnd, self.broadcast_hwnd):
                if hwnd and win32gui.IsWindow(hwnd):
                    win32gui.DestroyWindow(hwnd)
            if atom:
                win32gui.UnregisterClass(atom, win32api.GetModuleHandle(None))
            win32event.ReleaseMutex(mutex)
            win32api.CloseHandle(mutex)
            LOG.info("Wallpaper watcher stopped")


def _ready_name(token: str) -> str:
    return f"Local\\MonitorWallpaper.Ready.{token}"


def start_background() -> None:
    token = uuid.uuid4().hex
    ready = win32event.CreateEvent(None, True, False, _ready_name(token))
    child_env = os.environ.copy()
    if getattr(sys, "frozen", False):
        command = [sys.executable, "watch", "--foreground", "--ready-token", token]
        # The watcher outlives this one-file process and needs its own extracted files.
        child_env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        cwd = None
    else:
        command = [sys.executable, "-m", "monitor_wallpaper", "watch", "--foreground", "--ready-token", token]
        cwd = str(Path(__file__).resolve().parent.parent)
    try:
        process = subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, close_fds=True, env=child_env,
                                   creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS)
        for _ in range(150):
            if win32event.WaitForSingleObject(ready, 100) == win32event.WAIT_OBJECT_0:
                print(f"Wallpaper watcher started (PID {process.pid}).")
                return
            if process.poll() is not None:
                raise RuntimeError("Watcher did not start; it may already be running. See log.txt")
        process.terminate()
        raise RuntimeError("Watcher did not become ready within 15 seconds. See log.txt")
    finally:
        win32api.CloseHandle(ready)


def stop() -> None:
    hwnd = win32gui.FindWindow(WINDOW_CLASS, WINDOW_TITLE)
    if not hwnd:
        print("Wallpaper watcher is not running.")
        return
    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
    print("Asked the wallpaper watcher to stop.")


def run(ready_token: str | None = None) -> None:
    Watcher().run(ready_token)
