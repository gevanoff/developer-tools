"""Typed, thread-owned access to the IDesktopWallpaper COM interface."""

from __future__ import annotations

import ctypes
import threading
from ctypes import POINTER, c_int, c_uint, c_void_p
from ctypes.wintypes import HANDLE, LPCWSTR, RECT
from pathlib import Path
from types import TracebackType
from typing import Self

import comtypes
from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
from comtypes.client import CreateObject
from PIL import Image, UnidentifiedImageError

from .monitors import Monitor, Rect


CLSID_DESKTOP_WALLPAPER = GUID("{C2CF3110-460E-4FC1-B9D0-8A1C0C9CC4BD}")
FITS = {"center": 0, "tile": 1, "stretch": 2, "fit": 3, "fill": 4, "span": 5}


class IDesktopWallpaper(IUnknown):
    _iid_ = GUID("{B92B56A9-8B55-4E14-9A89-0199BBB6F93B}")
    _methods_ = [
        COMMETHOD([], HRESULT, "SetWallpaper", (["in"], LPCWSTR, "monitor_id"), (["in"], LPCWSTR, "wallpaper")),
        COMMETHOD([], HRESULT, "GetWallpaper", (["in"], LPCWSTR, "monitor_id"), (["out"], POINTER(c_void_p), "wallpaper")),
        COMMETHOD([], HRESULT, "GetMonitorDevicePathAt", (["in"], c_uint, "index"), (["out"], POINTER(c_void_p), "monitor_id")),
        COMMETHOD([], HRESULT, "GetMonitorDevicePathCount", (["out"], POINTER(c_uint), "count")),
        COMMETHOD([], HRESULT, "GetMonitorRECT", (["in"], LPCWSTR, "monitor_id"), (["out"], POINTER(RECT), "rect")),
        COMMETHOD([], HRESULT, "SetBackgroundColor", (["in"], c_uint, "color")),
        COMMETHOD([], HRESULT, "GetBackgroundColor", (["out"], POINTER(c_uint), "color")),
        COMMETHOD([], HRESULT, "SetPosition", (["in"], c_int, "position")),
        COMMETHOD([], HRESULT, "GetPosition", (["out"], POINTER(c_int), "position")),
        COMMETHOD([], HRESULT, "SetSlideshow", (["in"], c_void_p, "items")),
        COMMETHOD([], HRESULT, "GetSlideshow", (["out"], POINTER(c_void_p), "items")),
        COMMETHOD([], HRESULT, "SetSlideshowOptions", (["in"], c_int, "options"), (["in"], c_uint, "tick")),
        COMMETHOD([], HRESULT, "GetSlideshowOptions", (["out"], POINTER(c_int), "options"), (["out"], POINTER(c_uint), "tick")),
        COMMETHOD([], HRESULT, "AdvanceSlideshow", (["in"], LPCWSTR, "monitor_id"), (["in"], c_int, "direction")),
        COMMETHOD([], HRESULT, "GetStatus", (["out"], POINTER(c_int), "state")),
        COMMETHOD([], HRESULT, "Enable", (["in"], c_int, "enable")),
    ]


def enable_per_monitor_dpi_awareness() -> None:
    """Ask Windows for physical screen coordinates before creating windows."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    try:
        func = user32.SetProcessDpiAwarenessContext
        func.argtypes = [c_void_p]
        func.restype = c_int
        thread_func = user32.SetThreadDpiAwarenessContext
        thread_func.argtypes = [c_void_p]
        thread_func.restype = c_void_p
        # V2 is unavailable on early Windows 10 builds; V1 still provides
        # physical per-monitor coordinates. A manifest may already have fixed
        # process awareness, so also try overriding the current thread.
        for context in (-4, -3):
            if func(c_void_p(context)) or thread_func(c_void_p(context)):
                return
    except AttributeError:
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
        shcore.SetProcessDpiAwareness.argtypes = [c_int]
        shcore.SetProcessDpiAwareness.restype = HRESULT
        if shcore.SetProcessDpiAwareness(2) == 0:
            return
        awareness = c_int()
        shcore.GetProcessDpiAwareness.argtypes = [HANDLE, POINTER(c_int)]
        shcore.GetProcessDpiAwareness.restype = HRESULT
        if shcore.GetProcessDpiAwareness(None, ctypes.byref(awareness)) == 0 and awareness.value == 2:
            return
    raise RuntimeError("Could not enable per-monitor DPI awareness for screen coordinates")


def _consume_com_string(address: int | None) -> str:
    if not address:
        return ""
    free = ctypes.windll.ole32.CoTaskMemFree
    free.argtypes = [c_void_p]
    try:
        return ctypes.wstring_at(address)
    finally:
        free(address)


def validate_image(image: str | Path) -> Path:
    path = Path(image).expanduser().resolve(strict=True)
    if not path.is_file():
        raise ValueError(f"Image is not a file: {path}")
    try:
        with Image.open(path) as opened:
            opened.verify()
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ValueError(f"Cannot read image {path}: {exc}") from exc
    return path


def _rotations() -> dict[str, int]:
    """Map display-interface paths to the current display rotation, when known."""
    import pywintypes
    import win32api
    import win32con

    rotations: dict[str, int] = {}
    for adapter_index in range(256):
        try:
            adapter = win32api.EnumDisplayDevices(None, adapter_index)
        except pywintypes.error:
            break
        if not adapter.StateFlags & 1:  # DISPLAY_DEVICE_ATTACHED_TO_DESKTOP
            continue
        try:
            mode = win32api.EnumDisplaySettings(adapter.DeviceName, win32con.ENUM_CURRENT_SETTINGS)
        except pywintypes.error:
            continue
        rotation = {0: 0, 1: 90, 2: 180, 3: 270}.get(mode.DisplayOrientation)
        if rotation is None:
            continue
        for monitor_index in range(256):
            try:
                # EDD_GET_DEVICE_INTERFACE_NAME asks for the same path used by COM.
                monitor = win32api.EnumDisplayDevices(adapter.DeviceName, monitor_index, 1)
            except pywintypes.error:
                break
            if monitor.DeviceID:
                rotations[monitor.DeviceID.casefold()] = rotation
    return rotations


class DesktopWallpaper:
    """COM apartment and interface must be created and used on one thread."""

    def __enter__(self) -> Self:
        self._thread_id = threading.get_ident()
        comtypes.CoInitializeEx(comtypes.COINIT_APARTMENTTHREADED)
        try:
            self._api = CreateObject(CLSID_DESKTOP_WALLPAPER, interface=IDesktopWallpaper)
        except BaseException:
            comtypes.CoUninitialize()
            raise
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None) -> None:
        self._check_thread()
        self._api = None
        comtypes.CoUninitialize()

    def _check_thread(self) -> None:
        if threading.get_ident() != self._thread_id:
            raise RuntimeError("DesktopWallpaper must be used on its owning COM thread")

    def monitors(self) -> list[Monitor]:
        self._check_thread()
        result = []
        rotations = _rotations()
        for index in range(self._api.GetMonitorDevicePathCount()):
            device_path = _consume_com_string(self._api.GetMonitorDevicePathAt(index))
            rect = self._api.GetMonitorRECT(device_path)
            wallpaper = _consume_com_string(self._api.GetWallpaper(device_path))
            result.append(Monitor(index, device_path, Rect(rect.left, rect.top, rect.right, rect.bottom), wallpaper, rotations.get(device_path.casefold())))
        return result

    def set_wallpaper(self, device_path: str, image: str | Path, fit: str | None = None) -> None:
        self._check_thread()
        path = validate_image(image)
        if fit is not None and fit not in FITS:
            raise ValueError(f"Unknown fit: {fit}")
        self._api.SetWallpaper(device_path, str(path))
        if fit is not None:
            try:
                self._api.SetPosition(FITS[fit])
            except comtypes.COMError as exc:
                raise RuntimeError(f"Wallpaper changed, but setting the global fit failed: {exc}") from exc

    def position(self) -> int:
        self._check_thread()
        return self._api.GetPosition()

    def set_position(self, fit: str) -> None:
        self._check_thread()
        if fit not in FITS:
            raise ValueError(f"Unknown fit: {fit}")
        self._api.SetPosition(FITS[fit])

    def status(self) -> int:
        self._check_thread()
        return self._api.GetStatus()
