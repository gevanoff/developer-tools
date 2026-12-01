"""Apply saved wallpaper assignments without discarding missing displays."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from comtypes import COMError

from .config import WallpaperConfig, data_dir, save_config
from .monitors import Monitor, attached_by_id
from .span import write_crops
from .wallpaper import DesktopWallpaper, validate_image

LOG = logging.getLogger(__name__)


@dataclass
class ApplyResult:
    applied: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def apply_assignments(desktop: DesktopWallpaper, config: WallpaperConfig, monitors: list[Monitor] | None = None) -> ApplyResult:
    monitors = desktop.monitors() if monitors is None else monitors
    attached = attached_by_id(monitors)
    result = ApplyResult()
    if not attached:
        result.errors.append("No attached monitors are available; the saved configuration was kept")
        LOG.error(result.errors[-1])
        return result
    for monitor_id, image in config.wallpapers.items():
        monitor = attached.get(monitor_id.casefold())
        if monitor is None:
            result.skipped.append(f"Monitor not attached; keeping saved entry: {monitor_id}")
            continue
        try:
            path = validate_image(image)
            desktop.set_wallpaper(monitor.device_path, path)
            result.applied.append(monitor.device_path)
        except (OSError, ValueError, COMError) as exc:
            result.errors.append(f"Could not set wallpaper for {monitor_id}: {exc}")
    if config.position is not None and result.applied and not result.errors:
        try:
            desktop.set_position(config.position)
        except (OSError, ValueError, COMError) as exc:
            result.errors.append(f"Could not set global wallpaper fit: {exc}")
    elif config.position is not None and result.errors:
        result.skipped.append("Global fit was not changed because an assignment failed")
    for message in result.skipped:
        LOG.info(message)
    for message in result.errors:
        LOG.error(message)
    if result.applied:
        LOG.info("Applied wallpaper to %d monitor(s)", len(result.applied))
    return result


def prepare_span(config: WallpaperConfig, monitors: list[Monitor]) -> WallpaperConfig:
    if not config.span_source:
        raise ValueError("No source image was specified for span")
    crops = write_crops(config.span_source, monitors, data_dir() / "span")
    current = attached_by_id(monitors)
    old_missing = {key: value for key, value in config.wallpapers.items() if key.casefold() not in current}
    old_missing.update(crops)
    return WallpaperConfig(old_missing, "stretch", str(validate_image(config.span_source)))


def apply_and_remember(desktop: DesktopWallpaper, config: WallpaperConfig, config_path: Path, *, persist: bool) -> ApplyResult:
    monitors = desktop.monitors()
    prepared = prepare_span(config, monitors) if config.span_source else config
    result = apply_assignments(desktop, prepared, monitors)
    if result.ok and persist:
        try:
            save_config(config_path, prepared)
        except (OSError, ValueError) as exc:
            if result.applied:
                raise RuntimeError(f"Wallpapers were applied, but saving the configuration failed: {exc}") from exc
            raise
    return result
