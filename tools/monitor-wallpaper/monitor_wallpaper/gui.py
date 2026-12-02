"""A small optional interface around the same CLI operations."""

from __future__ import annotations

import argparse
import contextlib
import io
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import pywintypes
from comtypes import COMError

from .cli import _run_desktop_command
from .wallpaper import DesktopWallpaper, FITS


class WallpaperApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title("Monitor Wallpaper")
        root.minsize(530, 220)
        self.monitor_ids: list[str] = []
        self.image = tk.StringVar()
        self.fit = tk.StringVar(value="unchanged")
        frame = ttk.Frame(root, padding=14)
        frame.grid(sticky="nsew")
        root.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)

        ttk.Label(frame, text="Monitor").grid(row=0, column=0, sticky="w", pady=5)
        self.monitor = ttk.Combobox(frame, state="readonly")
        self.monitor.grid(row=0, column=1, sticky="ew", padx=8)
        ttk.Button(frame, text="Refresh", command=self.refresh).grid(row=0, column=2)

        ttk.Label(frame, text="Image").grid(row=1, column=0, sticky="w", pady=5)
        ttk.Entry(frame, textvariable=self.image).grid(row=1, column=1, sticky="ew", padx=8)
        ttk.Button(frame, text="Browse…", command=self.browse).grid(row=1, column=2)

        ttk.Label(frame, text="Fit (all monitors)").grid(row=2, column=0, sticky="w", pady=5)
        ttk.Combobox(frame, textvariable=self.fit, values=("unchanged", *FITS), state="readonly").grid(row=2, column=1, sticky="w", padx=8)
        ttk.Button(frame, text="Set wallpaper", command=self.set_wallpaper).grid(row=2, column=2)

        buttons = ttk.Frame(frame)
        buttons.grid(row=3, column=0, columnspan=3, sticky="w", pady=(16, 0))
        ttk.Button(buttons, text="Save current", command=lambda: self.command("save")).pack(side="left", padx=(0, 6))
        ttk.Button(buttons, text="Restore saved", command=lambda: self.command("restore")).pack(side="left", padx=(0, 6))
        ttk.Button(buttons, text="Start watcher", command=lambda: self.watch(False)).pack(side="left", padx=(0, 6))
        ttk.Button(buttons, text="Stop watcher", command=lambda: self.watch(True)).pack(side="left")
        self.refresh()

    def refresh(self) -> None:
        try:
            with DesktopWallpaper() as desktop:
                monitors = [monitor for monitor in desktop.monitors() if monitor.rect.attached]
            self.monitor_ids = [monitor.device_path for monitor in monitors]
            self.monitor["values"] = [f"{m.index}: {m.rect.width} × {m.rect.height} ({m.rect.orientation}) — {m.device_path}" for m in monitors]
            if monitors:
                self.monitor.current(0)
            else:
                self.monitor.set("")
        except (OSError, ValueError, RuntimeError, COMError, pywintypes.error) as exc:
            messagebox.showerror("Monitor Wallpaper", str(exc), parent=self.root)

    def browse(self) -> None:
        selected = filedialog.askopenfilename(parent=self.root, title="Choose wallpaper", filetypes=[("Images", "*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp"), ("All files", "*.*")])
        if selected:
            self.image.set(selected)

    def set_wallpaper(self) -> None:
        index = self.monitor.current()
        if index < 0 or index >= len(self.monitor_ids):
            messagebox.showerror("Monitor Wallpaper", "Select an attached monitor first.", parent=self.root)
            return
        if not self.image.get().strip():
            messagebox.showerror("Monitor Wallpaper", "Choose an image first.", parent=self.root)
            return
        fit = None if self.fit.get() == "unchanged" else self.fit.get()
        self.command("set", monitor=self.monitor_ids[index], image=self.image.get(), fit=fit)

    def command(self, name: str, **kwargs: object) -> None:
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                code = _run_desktop_command(argparse.Namespace(command=name, **kwargs))
            if code:
                messagebox.showerror("Monitor Wallpaper", output.getvalue().strip() or "The operation failed.", parent=self.root)
            else:
                messagebox.showinfo("Monitor Wallpaper", output.getvalue().strip() or "Done.", parent=self.root)
        except (OSError, ValueError, RuntimeError, COMError, pywintypes.error, KeyError) as exc:
            messagebox.showerror("Monitor Wallpaper", str(exc), parent=self.root)

    def watch(self, stop: bool) -> None:
        from . import watcher
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output):
                watcher.stop() if stop else watcher.start_background()
            messagebox.showinfo("Monitor Wallpaper", output.getvalue().strip(), parent=self.root)
        except (OSError, RuntimeError, pywintypes.error) as exc:
            messagebox.showerror("Monitor Wallpaper", str(exc), parent=self.root)


def run() -> None:
    root = tk.Tk()
    WallpaperApp(root)
    root.mainloop()
