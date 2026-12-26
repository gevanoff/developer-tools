"""Crop one source image according to physical virtual-desktop coordinates."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import uuid
from pathlib import Path

from PIL import Image, ImageOps

from .monitors import Monitor, Rect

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
    path = Path(source).expanduser().resolve(strict=True)
    if not path.is_file():
        raise ValueError(f"Image is not a file: {path}")
    active = [monitor for monitor in monitors if monitor.rect.attached]
    if not active:
        raise ValueError("No attached monitors are available for spanning")
    if sum(m.rect.width * m.rect.height for m in active) > MAX_OUTPUT_PIXELS:
        raise ValueError("Combined monitor resolution exceeds the safe crop limit")
    # Bind cache identity to source *bytes*, ordered monitor geometry and crop
    # algorithm. An unchanged watcher event must not create another crop set.
    source_digest = hashlib.sha256()
    # Capture once; hashing, validation and decoding must consume identical bytes even
    # if another process replaces the source path. Spill large inputs to disk.
    with tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024) as snapshot:
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                source_digest.update(chunk)
                snapshot.write(chunk)
        try:
            snapshot.seek(0)
            with Image.open(snapshot) as verified:
                verified.verify()
            snapshot.seek(0)
            with Image.open(snapshot) as original:
                image = ImageOps.exif_transpose(original)
                image.load()
        except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
            raise ValueError(f"Cannot read image {path}: {exc}") from exc
    source_hash = source_digest.hexdigest()
    identity = {
        "version": 3,
        "source_sha256": source_hash,
        "monitors": [
            [m.device_path.casefold(), m.rect.left, m.rect.top, m.rect.right, m.rect.bottom]
            for m in active
        ],
    }
    cache_key = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    destination = directory / cache_key
    with image:
        boxes = crop_boxes(image.size, [m.rect for m in active])
        output: dict[str, str] = {}
        for monitor in active:
            name = hashlib.sha256(monitor.device_path.casefold().encode("utf-8")).hexdigest()[:24] + ".png"
            output[monitor.device_path] = str((destination / name).resolve())

        # Reuse only a complete, decodable set of correctly-sized PNGs.
        # Existing referenced crop directories are never pruned.
        valid: set[str] = set()
        for monitor in active:
            target = Path(output[monitor.device_path])
            try:
                with Image.open(target) as cached:
                    cached.load()
                    if cached.format == "PNG" and cached.size == (monitor.rect.width, monitor.rect.height):
                        valid.add(monitor.device_path)
            except (OSError, ValueError):
                pass
        if len(valid) == len(active):
            return output

        destination.mkdir(parents=True, exist_ok=True)
        for monitor, box in zip(active, boxes, strict=True):
            if monitor.device_path in valid:
                continue
            target = Path(output[monitor.device_path])
            temporary = destination / (target.name + "." + uuid.uuid4().hex + ".tmp")
            try:
                cropped = image.resize(
                    (monitor.rect.width, monitor.rect.height),
                    Image.Resampling.LANCZOS,
                    box=box,
                )
                cropped.save(temporary, format="PNG")
                os.replace(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)

        return output
