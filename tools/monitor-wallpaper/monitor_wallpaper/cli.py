"""Command-line interface for per-monitor wallpaper management."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import pywintypes
from comtypes import COMError

from .config import config_lock, default_config_path, load_config, save_config, snapshot
from .logging_setup import configure_logging
from .monitors import attached_by_id, resolve_monitor
from .service import ApplyResult, apply_and_remember
from .wallpaper import DesktopWallpaper, FITS, enable_per_monitor_dpi_awareness, validate_image

LOG = logging.getLogger(__name__)
POSITION_NAMES = {value: key for key, value in FITS.items()}


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="Manage Windows per-monitor wallpapers")
    commands = result.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="List monitors and their current wallpaper")
    set_command = commands.add_parser("set", help="Set and remember one monitor's wallpaper")
    set_command.add_argument("--monitor", required=True, help="Device path or zero-based index")
    set_command.add_argument("--image", required=True, help="Path to the image")
    set_command.add_argument("--fit", choices=FITS, help="Wallpaper fit mode (affects all monitors)")
    apply_command = commands.add_parser("apply-config", help="Apply and remember a JSON configuration")
    apply_command.add_argument("config", type=Path)
    commands.add_parser("save", help="Save current wallpaper assignments")
    commands.add_parser("restore", help="Restore the saved wallpaper assignments")
    span_command = commands.add_parser("span", help="Crop a single image across the virtual desktop")
    span_command.add_argument("--image", required=True)
    watch_command = commands.add_parser("watch", help="Run or stop the background display watcher")
    watch_group = watch_command.add_mutually_exclusive_group()
    watch_group.add_argument("--foreground", action="store_true", help="Run in this process")
    watch_group.add_argument("--stop", action="store_true", help="Stop the current user's watcher")
    watch_command.add_argument("--ready-token", help=argparse.SUPPRESS)
    commands.add_parser("gui", help="Open a small graphical controller")
    return result


def print_result(result: ApplyResult) -> int:
    for message in result.skipped:
        print(f"Skipped: {message}")
    for message in result.errors:
        print(f"Error: {message}", file=sys.stderr)
    if result.applied:
        print(f"Applied wallpaper to {len(result.applied)} monitor(s).")
    return 0 if result.ok else 1


def _list(desktop: DesktopWallpaper) -> int:
    monitors = desktop.monitors()
    if not monitors:
        print("No monitors found.")
    for monitor in monitors:
        rect = monitor.rect
        rotation = f", rotation: {monitor.rotation} degrees" if monitor.rotation is not None else ""
        print(f"[{monitor.index}] {monitor.device_path}")
        print(f"  Resolution: {rect.width}x{rect.height}; orientation: {rect.orientation}{rotation}")
        print(f"  Rect: ({rect.left}, {rect.top}, {rect.right}, {rect.bottom})")
        print(f"  Wallpaper: {monitor.wallpaper or '(none)'}")
    return 0


def _run_desktop_command(args: argparse.Namespace) -> int:
    with DesktopWallpaper() as desktop:
        if args.command == "list":
            return _list(desktop)
        config_path = default_config_path()
        with config_lock():
            if args.command == "set":
                existing = load_config(config_path, missing_ok=True)
                image = validate_image(args.image)
                monitor = resolve_monitor(desktop.monitors(), args.monitor)
                desktop.set_wallpaper(monitor.device_path, image, args.fit)
                try:
                    updated = snapshot(existing, desktop.monitors(), POSITION_NAMES[desktop.position()])
                    save_config(config_path, updated)
                except (OSError, ValueError, COMError, pywintypes.error, KeyError) as exc:
                    raise RuntimeError(f"Wallpaper changed, but saving the configuration failed: {exc}") from exc
                print(f"Set and remembered wallpaper for {monitor.device_path}")
                if args.fit is not None:
                    print(f"Wallpaper fit is now {args.fit} for all monitors.")
                return 0
            if args.command == "save":
                existing = load_config(config_path, missing_ok=True)
                monitors = desktop.monitors()
                if not any(monitor.rect.attached for monitor in monitors):
                    raise ValueError("No attached monitors are available; the saved configuration was kept")
                save_config(config_path, snapshot(existing, monitors, POSITION_NAMES[desktop.position()]))
                print(f"Saved wallpaper assignments to {config_path}")
                return 0
            if args.command == "apply-config":
                config = load_config(args.config)
                existing = load_config(config_path, missing_ok=True)
                active_ids = attached_by_id(desktop.monitors())
                incoming_ids = {key.casefold() for key in config.wallpapers}
                for key, value in existing.wallpapers.items():
                    if key.casefold() not in active_ids and key.casefold() not in incoming_ids:
                        config.wallpapers[key] = value
                return print_result(apply_and_remember(desktop, config, config_path, persist=True))
            if args.command == "restore":
                config = load_config(config_path)
                return print_result(apply_and_remember(desktop, config, config_path, persist=bool(config.span_source)))
            if args.command == "span":
                existing = load_config(config_path, missing_ok=True)
                existing.span_source = str(validate_image(args.image))
                return print_result(apply_and_remember(desktop, existing, config_path, persist=True))
    raise ValueError(f"Unsupported command: {args.command}")


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    configure_logging()
    try:
        enable_per_monitor_dpi_awareness()
        if args.command == "watch":
            from . import watcher
            if args.stop:
                watcher.stop()
            elif args.foreground:
                watcher.run(args.ready_token)
            else:
                watcher.start_background()
            return 0
        if args.command == "gui":
            from .gui import run
            run()
            return 0
        return _run_desktop_command(args)
    except (OSError, ValueError, RuntimeError, COMError, pywintypes.error, KeyError) as exc:
        LOG.exception("Command %s failed", args.command)
        print(f"Error: {exc}", file=sys.stderr)
        return 1
