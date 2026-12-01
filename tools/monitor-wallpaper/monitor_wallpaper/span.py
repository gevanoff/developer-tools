"""Crop one source image according to physical virtual-desktop coordinates."""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

from PIL import Image, ImageOps

from .monitors import Monitor, Rect
from .wallpaper import validate_image

MAX_OUTPUT_PIXELS = 200_000_000


def crop_boxes(source_size: tuple[int, int], rectangles: list[Rect]) -> list[tuple[float, float, float, float]]:
    if not rectangles or any(not rect.attached for rect in rectangles):
        raise ValueError("At least one attached monitor with a nonempty rectangle is required")
    source_width, source_height = source_size
    if source_width <= 0 or source_height <= 0:
        raise ValueError("Source image has invalid dimensions")
    left = min(rect.left for rect in rectangles)
    top = min(rect.top for rect in rectangles)
    right = max(rect.right for rect in rectangles)
    bottom = max(rect.bottom for rect in rectangles)
    virtual_width, virtual_height = right - left, bottom - top
    scale = max(virtual_width / source_width, virtual_height / source_height)
    offset_x = (source_width - virtual_width / scale) / 2
    offset_y = (source_height - virtual_height / scale) / 2
    return [
        (max(0.0, offset_x + (rect.left - left) / scale),
         max(0.0, offset_y + (rect.top - top) / scale),
         min(float(source_width), offset_x + (rect.right - left) / scale),
         min(float(source_height), offset_y + (rect.bottom - top) / scale))
        for rect in rectangles
    ]


def write_crops(source: str | Path, monitors: list[Monitor], directory: Path) -> dict[str, str]:
    path = validate_image(source)
    active = [monitor for monitor in monitors if monitor.rect.attached]
    if not active:
        raise ValueError("No attached monitors are available for spanning")
    if sum(m.rect.width * m.rect.height for m in active) > MAX_OUTPUT_PIXELS:
        raise ValueError("Combined monitor resolution exceeds the safe crop limit")
    destination = directory / uuid.uuid4().hex
    with Image.open(path) as original:
        image = ImageOps.exif_transpose(original)
        image.load()
        boxes = crop_boxes(image.size, [m.rect for m in active])
        destination.mkdir(parents=True, exist_ok=False)
        output: dict[str, str] = {}
        for monitor, box in zip(active, boxes, strict=True):
            name = hashlib.sha256(monitor.device_path.casefold().encode("utf-8")).hexdigest()[:24] + ".png"
            target = destination / name
            cropped = image.resize((monitor.rect.width, monitor.rect.height), Image.Resampling.LANCZOS, box=box)
            cropped.save(target, format="PNG")
            output[monitor.device_path] = str(target.resolve())
        return output
