"""Keep diagnostic logs in the current user's application-data directory."""

from __future__ import annotations

import logging
import sys

from .config import data_dir


def configure_logging() -> None:
    logger = logging.getLogger("monitor_wallpaper")
    if logger.handlers:
        return
    logger.setLevel(logging.INFO)
    logger.propagate = False
    try:
        folder = data_dir()
        folder.mkdir(parents=True, exist_ok=True)
        handler: logging.Handler = logging.FileHandler(folder / "log.txt", encoding="utf-8")
    except (OSError, ValueError) as exc:
        handler = logging.StreamHandler(sys.stderr)
        print(f"Warning: cannot open wallpaper log: {exc}", file=sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
