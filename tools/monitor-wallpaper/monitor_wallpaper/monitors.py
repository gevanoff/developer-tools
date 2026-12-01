"""Monitor identity and screen-coordinate geometry."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    @property
    def attached(self) -> bool:
        return self.width > 0 and self.height > 0

    @property
    def orientation(self) -> str:
        if not self.attached:
            return "detached"
        if self.width == self.height:
            return "square"
        return "landscape" if self.width > self.height else "portrait"


@dataclass(frozen=True)
class Monitor:
    index: int
    device_path: str
    rect: Rect
    wallpaper: str
    rotation: int | None = None


def resolve_monitor(monitors: list[Monitor], selector: str) -> Monitor:
    """Resolve a device path or a transient, zero-based enumeration index."""
    matches = [m for m in monitors if m.device_path.casefold() == selector.casefold()]
    if not matches and selector.isdecimal():
        matches = [m for m in monitors if m.index == int(selector)]
    if len(matches) != 1:
        raise ValueError(f"Monitor not found: {selector}")
    if not matches[0].rect.attached:
        raise ValueError(f"Monitor is not currently attached: {selector}")
    return matches[0]


def attached_by_id(monitors: list[Monitor]) -> dict[str, Monitor]:
    """Use Windows device paths, never potentially duplicated model names."""
    return {monitor.device_path.casefold(): monitor for monitor in monitors if monitor.rect.attached}
