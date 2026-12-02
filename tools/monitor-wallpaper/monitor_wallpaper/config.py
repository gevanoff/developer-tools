"""Versioned, atomic persistence of monitor-device-path assignments."""

from __future__ import annotations

import json
import os
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

from .monitors import Monitor
from .wallpaper import FITS


@dataclass
class WallpaperConfig:
    wallpapers: dict[str, str] = field(default_factory=dict)
    position: str | None = None
    span_source: str | None = None


def data_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        raise ValueError("APPDATA is not set; a signed-in Windows user session is required")
    return Path(appdata) / "MonitorWallpaper"


def default_config_path() -> Path:
    return data_dir() / "config.json"


@contextmanager
def config_lock(timeout_ms: int = 10_000) -> Iterator[None]:
    """Serialize config read/modify/write and wallpaper changes across processes."""
    import win32api
    import win32event

    mutex = win32event.CreateMutex(None, False, "Local\\MonitorWallpaper.Config")
    acquired = False
    try:
        result = win32event.WaitForSingleObject(mutex, timeout_ms)
        if result not in (win32event.WAIT_OBJECT_0, win32event.WAIT_ABANDONED):
            raise RuntimeError("Another wallpaper operation is still running")
        acquired = True
        yield
    finally:
        if acquired:
            win32event.ReleaseMutex(mutex)
        win32api.CloseHandle(mutex)


def _image_path(value: object, base: Path, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError(f"{label} must be a nonempty image path")
    path = Path(value).expanduser()
    return str((path if path.is_absolute() else base / path).resolve())


def parse_config(raw: object, base: Path) -> WallpaperConfig:
    if not isinstance(raw, dict):
        raise ValueError("Config must be a JSON object")
    if raw.get("version") != 1 or isinstance(raw.get("version"), bool):
        raise ValueError("Config version must be 1")
    unknown = set(raw) - {"version", "wallpapers", "position", "span_source"}
    if unknown:
        raise ValueError(f"Unknown config fields: {', '.join(sorted(unknown))}")
    wallpapers = raw.get("wallpapers")
    if not isinstance(wallpapers, dict):
        raise ValueError("Config wallpapers must be an object keyed by monitor device path")
    parsed: dict[str, str] = {}
    seen: set[str] = set()
    for monitor_id, image in wallpapers.items():
        if not isinstance(monitor_id, str) or not monitor_id.strip() or "\0" in monitor_id:
            raise ValueError("Every monitor ID must be a nonempty device path")
        if monitor_id.casefold() in seen:
            raise ValueError(f"Duplicate monitor ID: {monitor_id}")
        seen.add(monitor_id.casefold())
        parsed[monitor_id] = _image_path(image, base, f"Image for {monitor_id}")
    position = raw.get("position")
    if position is not None and (not isinstance(position, str) or position not in FITS):
        raise ValueError(f"position must be one of: {', '.join(FITS)}")
    source = raw.get("span_source")
    if source is not None:
        source = _image_path(source, base, "span_source")
    return WallpaperConfig(parsed, position, source)


def load_config(path: Path, *, missing_ok: bool = False) -> WallpaperConfig:
    def unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate JSON key: {key}")
            result[key] = value
        return result

    try:
        with path.open("r", encoding="utf-8-sig") as stream:
            raw = json.load(stream, object_pairs_hook=unique_pairs)
    except FileNotFoundError:
        if missing_ok:
            return WallpaperConfig()
        raise ValueError(f"Config not found: {path}") from None
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot read config {path}: {exc}") from exc
    return parse_config(raw, path.resolve().parent)


def save_config(path: Path, config: WallpaperConfig) -> None:
    # Revalidate before replacing a previously good file.
    payload = {"version": 1, "wallpapers": config.wallpapers, "position": config.position}
    if config.span_source is not None:
        payload["span_source"] = config.span_source
    parse_config(payload, path.resolve().parent)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def snapshot(existing: WallpaperConfig, monitors: list[Monitor], position: str) -> WallpaperConfig:
    """Refresh attached displays while retaining entries for missing displays."""
    active_ids = {monitor.device_path.casefold() for monitor in monitors if monitor.rect.attached}
    wallpapers = {key: value for key, value in existing.wallpapers.items() if key.casefold() not in active_ids}
    wallpapers.update({monitor.device_path: monitor.wallpaper for monitor in monitors if monitor.rect.attached and monitor.wallpaper})
    # A manual snapshot is a literal set of images, not a request to re-crop an old source.
    return WallpaperConfig(wallpapers, position)
