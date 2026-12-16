"""Windows Tk desktop UI for safe, incremental rclone copies to Google Drive."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
import uuid

from backup_core import (
    BackupError, canonical_source, copy_command, destination, discover_drive_remotes,
    load_settings, resolve_rclone, save_settings, state_directory, validate_root,
)

import backup_schedule
import updater


def stop_and_reap(process: subprocess.Popen) -> None:
    """Keep ownership of a child until it has exited, even if logging fails."""
    if process.poll() is None:
        try:
            process.terminate()
        except OSError:
            pass  # It may have exited between poll and terminate.
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
            except OSError:
                pass
            # Do not report completion or discard the handle while the child lives.
            process.wait()
    else:
        process.wait()


class BackupWindow:
    def __init__(self, window: tk.Tk):
        self.window = window
        self.config_path = state_directory() / "settings.json"
        self.settings = load_settings(self.config_path)
        self.rclone = resolve_rclone()
        self.remotes: list[str] = []
        self.events: queue.Queue[tuple[str, object]] = queue.Queue(maxsize=2500)
        self.dropped_lines = 0
        self.stop_requested = threading.Event()
        self.worker: threading.Thread | None = None
        self.process: subprocess.Popen | None = None
        self.close_requested = False
        self.config_process: subprocess.Popen | None = None
        self.update_busy = False
        self.schedule_registration = None

        window.title(f"Drive Folder Backup {updater.VERSION}")
        menu = tk.Menu(window)
        if sys.platform == "win32":
            schedule_menu = tk.Menu(menu, tearoff=False)
            schedule_menu.add_command(label="Add Daily Backup...", command=self.add_daily_backup)
            schedule_menu.add_command(label="Verify and Enable Imported Backup...", command=self.finish_schedule)
            schedule_menu.add_command(label="Cancel Pending Setup...", command=self.cancel_schedule)
            schedule_menu.add_command(label="Open Windows Task Scheduler...", command=self.manage_schedules)
            menu.add_cascade(label="Schedule", menu=schedule_menu)
        help_menu = tk.Menu(menu, tearoff=False)
        help_menu.add_command(label="Check for Updates...", command=self.check_updates)
        menu.add_cascade(label="Help", menu=help_menu)
        window.configure(menu=menu)
        window.geometry("780x590")
        window.minsize(580, 430)
        window.columnconfigure(0, weight=1)
        window.rowconfigure(1, weight=1)
        window.protocol("WM_DELETE_WINDOW", self.close)

        top = ttk.Frame(window, padding=12)
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(1, weight=1)
        ttk.Label(top, text="Google Drive remote").grid(row=0, column=0, sticky="w")
        self.remote_var = tk.StringVar(value=self.settings["remote"])
        self.remote_combo = ttk.Combobox(top, textvariable=self.remote_var, state="readonly")
        self.remote_combo.grid(row=0, column=1, sticky="ew", padx=8)
        self.remote_combo.bind("<<ComboboxSelected>>", lambda _: self.update_preview())
        self.refresh_btn = ttk.Button(top, text="Refresh", command=self.refresh_remotes)
        self.refresh_btn.grid(row=0, column=2)
        self.config_btn = ttk.Button(top, text="Configure...", command=self.configure)
        self.config_btn.grid(row=0, column=3, padx=(8, 0))
        ttk.Label(top, text="Destination folder").grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.root_var = tk.StringVar(value=self.settings["root"])
        self.root_entry = ttk.Entry(top, textvariable=self.root_var)
        self.root_entry.grid(row=1, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=(8, 0))
        self.root_var.trace_add("write", lambda *_: self.update_preview())

        body = ttk.LabelFrame(window, text="Folders to back up", padding=10)
        body.grid(row=1, column=0, sticky="nsew", padx=12)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self.sources = tk.Listbox(body, exportselection=False, selectmode=tk.EXTENDED)
        self.sources.grid(row=0, column=0, sticky="nsew")
        self.sources.bind("<<ListboxSelect>>", lambda _: self.update_preview())
        scrollbar = ttk.Scrollbar(body, orient="vertical", command=self.sources.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.sources.configure(yscrollcommand=scrollbar.set)
        for item in self.settings["sources"]:
            self.sources.insert(tk.END, item)
        actions = ttk.Frame(body)
        actions.grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self.add_btn = ttk.Button(actions, text="Add Folder...", command=self.add_folder)
        self.add_btn.pack(side="left")
        self.remove_btn = ttk.Button(actions, text="Remove Selected", command=self.remove_selected)
        self.remove_btn.pack(side="left", padx=8)
        self.preview_var = tk.StringVar(value="Select a folder to see its destination.")
        ttk.Label(body, textvariable=self.preview_var, wraplength=700).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(8, 0))

        footer = ttk.Frame(window, padding=12)
        footer.grid(row=2, column=0, sticky="ew")
        self.preview_btn = ttk.Button(footer, text="Preview (no changes)", command=lambda: self.start(True))
        self.preview_btn.pack(side="left")
        self.backup_btn = ttk.Button(footer, text="Back Up Now", command=lambda: self.start(False))
        self.backup_btn.pack(side="left", padx=8)
        self.cancel_btn = ttk.Button(footer, text="Cancel", command=self.cancel, state="disabled")
        self.cancel_btn.pack(side="left")
        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(footer, textvariable=self.status_var).pack(side="right")

        output = ttk.LabelFrame(window, text="Operation log", padding=8)
        output.grid(row=3, column=0, sticky="nsew", padx=12, pady=(0, 12))
        window.rowconfigure(3, weight=1)
        output.columnconfigure(0, weight=1)
        output.rowconfigure(0, weight=1)
        self.log = tk.Text(output, height=10, wrap="word", state="disabled")
        self.log.grid(row=0, column=0, sticky="nsew")
        log_scroll = ttk.Scrollbar(output, command=self.log.yview)
        log_scroll.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=log_scroll.set)
        self.refresh_remotes()
        self.window.after(100, self.poll)

    def append_log(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text.rstrip("\r\n") + "\n")
        if int(self.log.index("end-1c").split(".")[0]) > 1800:
            self.log.delete("1.0", "500.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def persist(self) -> None:
        self.settings["sources"] = list(self.sources.get(0, tk.END))
        self.settings["remote"] = self.remote_var.get()
        self.settings["root"] = self.root_var.get()
        save_settings(self.config_path, self.settings)

    def add_folder(self) -> None:
        path = filedialog.askdirectory(parent=self.window, mustexist=True)
        if not path:
            return
        path = canonical_source(path)
        if path in self.sources.get(0, tk.END):
            return
        self.sources.insert(tk.END, path)
        try:
            self.persist()
        except OSError as exc:
            messagebox.showerror("Settings not saved", str(exc), parent=self.window)
        self.update_preview()

    def remove_selected(self) -> None:
        for index in reversed(self.sources.curselection()):
            self.sources.delete(index)
        try:
            self.persist()
        except OSError as exc:
            messagebox.showerror("Settings not saved", str(exc), parent=self.window)
        self.update_preview()

    def refresh_remotes(self) -> None:
        try:
            self.remotes = discover_drive_remotes(self.rclone)
        except BackupError as exc:
            self.remotes = []
            self.append_log(str(exc))
        self.remote_combo["values"] = self.remotes
        if not self.remote_var.get() and len(self.remotes) == 1:
            self.remote_var.set(self.remotes[0])
        self.update_preview()

    def configure(self) -> None:
        if self.config_process is not None and self.config_process.poll() is None:
            return
        try:
            flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
            self.config_process = subprocess.Popen([self.rclone, "config"], creationflags=flags)
            self.append_log("Finish the rclone configuration, then click Refresh.")
        except OSError as exc:
            messagebox.showerror("Cannot open rclone", str(exc), parent=self.window)

    def add_daily_backup(self) -> None:
        if self.worker is not None or self.update_busy or self.config_open() or self.schedule_registration:
            messagebox.showinfo("Daily Backup", "Finish the current operation first.", parent=self.window)
            return
        selected = self.sources.curselection()
        remote = self.remote_var.get()
        if len(selected) != 1 or remote not in self.remotes:
            messagebox.showinfo("Daily Backup", "Select exactly one folder and a configured Drive remote.",
                                parent=self.window)
            return
        time = simpledialog.askstring("Daily Backup", "Daily time on this computer (24-hour HH:MM):",
                                     initialvalue="06:00", parent=self.window)
        if time is None:
            return
        try:
            plan = backup_schedule.prepare_schedule(self.sources.get(selected[0]), remote, self.root_var.get(),
                                                   self.settings["computer"], time, self.rclone,
                                                   state_directory())
        except (BackupError, OSError) as exc:
            messagebox.showerror("Cannot prepare daily backup", str(exc), parent=self.window)
            return
        start = plan.start.strftime("%H:%M")
        if not messagebox.askyesno(
                "Add daily backup?",
                f"Every day at {start} local time, copy only:\n{plan.source}\n\n"
                f"To Google Drive:\n{plan.target}\n\n"
                f"Windows account: {plan.account.name}\nrclone configuration: {plan.config}\n\n"
                "Import the disabled task in Windows Task Scheduler. Enter your password only in the "
                "Windows prompt so this task can run with the app closed or after sign-out. "
                "The app does not see or save it. Existing files on Drive are not deleted.",
                parent=self.window):
            return
        try:
            definition = backup_schedule.export_registration(plan, self.rclone)
        except (BackupError, OSError) as exc:
            messagebox.showerror("Cannot add daily backup", str(exc), parent=self.window)
            return
        self.schedule_registration = plan, definition
        self.status_var.set("Waiting for Task Scheduler import")
        try:
            self.window.clipboard_clear()
            self.window.clipboard_append(str(definition))
            path_help = "Paste the XML path copied to the clipboard."
        except tk.TclError:
            path_help = "Use the XML path shown below."
        self.manage_schedules()
        messagebox.showinfo(
            "Import the disabled backup in Windows",
            "In Windows Task Scheduler, open Task Scheduler Library and choose Import Task. "
            f"{path_help} Keep the imported task name and settings. "
            "Enter your Windows password only in Windows' prompt. The task is intentionally disabled."
            f"\n\nXML: {definition}\n\n"
            "Return here and choose Schedule > Verify and Enable Imported Backup.",
            parent=self.window,
        )

    def finish_schedule(self) -> None:
        if not self.schedule_registration:
            messagebox.showinfo("Daily Backup", "Start with Schedule > Add Daily Backup.", parent=self.window)
            return
        if self.worker is not None or self.update_busy or self.config_open():
            messagebox.showinfo("Daily Backup", "Finish the current operation first.", parent=self.window)
            return
        plan, definition = self.schedule_registration
        try:
            backup_schedule.activate_registration(plan)
        except BackupError as exc:
            messagebox.showerror("Daily backup not verified", str(exc), parent=self.window)
            return
        self.clear_pending_schedule()
        self.append_log(f"Daily task registered: {plan.name} | log: {plan.log}")
        messagebox.showinfo(
            "Daily backup registered",
            f"{plan.name}\nEvery day at {plan.start:%H:%M} local time.\n\n"
            "Check Task Scheduler for the next and last run. Verify a restore before relying on this backup."
            f"\n\nLog: {plan.log}",
            parent=self.window,
        )

    def cancel_schedule(self) -> None:
        if self.schedule_registration and messagebox.askyesno(
                "Cancel backup setup?",
                "If you already imported the disabled task, delete only that task in "
                "Windows Task Scheduler before starting over.",
                parent=self.window):
            self.clear_pending_schedule()

    def clear_pending_schedule(self) -> None:
        _, definition = self.schedule_registration
        self.schedule_registration = None
        self.status_var.set("Ready")
        try:
            definition.unlink(missing_ok=True)
        except OSError:
            self.append_log(f"Could not remove the exported task definition: {definition}")

    def manage_schedules(self) -> None:
        try:
            backup_schedule.open_task_scheduler()
        except (BackupError, OSError) as exc:
            messagebox.showerror("Cannot open Task Scheduler", str(exc), parent=self.window)

    def check_updates(self) -> None:
        if self.worker is not None or self.update_busy or self.config_open() or self.schedule_registration:
            messagebox.showinfo("Check for Updates", "Finish the current operation before updating.",
                                parent=self.window)
            return
        if not getattr(sys, "frozen", False) or os.name != "nt":
            messagebox.showinfo("Check for Updates", "Use the portable Windows executable for in-app updates.",
                                parent=self.window)
            return
        self.begin_update("Checking for updates...", updater.fetch_update, "update_checked")

    def config_open(self) -> bool:
        return self.config_process is not None and self.config_process.poll() is None

    def begin_update(self, label, action, event) -> None:
        self.update_busy = True
        self.status_var.set(label)
        self.set_running(True)
        self.cancel_btn.configure(state="disabled")

        def run():
            try:
                self.events.put((event, action()))
            except (OSError, updater.UpdateError, ValueError) as exc:
                self.events.put(("update_error", str(exc)))

        threading.Thread(target=run, daemon=True).start()

    def prepare_update(self, release: updater.Release) -> None:
        target = Path(sys.executable).resolve()
        if not messagebox.askyesno(
                "Install update?",
                f"Install Drive Folder Backup {release.version} and restart the app?"
                "\nYour saved folders and Google Drive connection will stay as they are.",
                parent=self.window):
            return
        try:
            self.persist()
        except OSError as exc:
            messagebox.showerror("Settings not saved", str(exc), parent=self.window)
            return

        def stage():
            previous = updater.sha256(target)
            staged = updater.stage_update(release, target)
            return staged, target, release.digest, previous, release.version

        self.begin_update("Downloading update...", stage, "update_staged")

    def complete_update_event(self, kind, payload) -> bool:
        self.update_busy = False
        self.set_running(False)
        self.status_var.set("Ready")
        if kind == "update_error":
            messagebox.showerror("Update unavailable", str(payload), parent=self.window)
        elif kind == "update_checked":
            if payload is None:
                messagebox.showinfo("Check for Updates", f"No newer release was found. Installed: {updater.VERSION}.",
                                    parent=self.window)
            else:
                self.prepare_update(payload)
        else:
            try:
                updater.start_apply(*payload)
            except (OSError, ValueError) as exc:
                try:
                    payload[0].unlink(missing_ok=True)
                except OSError:
                    pass
                messagebox.showerror("Could not start update", str(exc), parent=self.window)
            else:
                self.window.destroy()
                return True
        return False

    def update_preview(self) -> None:
        indices = self.sources.curselection()
        if not indices:
            self.preview_var.set("Each folder gets a stable, distinct destination; no remote deletions.")
            return
        try:
            self.preview_var.set(destination(self.remote_var.get(), self.root_var.get(),
                                             self.settings["computer"], self.sources.get(indices[0])))
        except BackupError:
            self.preview_var.set("Choose a Drive remote and a valid destination folder.")

    def set_running(self, busy: bool) -> None:
        state = "disabled" if busy else "normal"
        for button in (self.add_btn, self.remove_btn, self.config_btn, self.refresh_btn,
                       self.preview_btn, self.backup_btn):
            button.configure(state=state)
        self.remote_combo.configure(state="disabled" if busy else "readonly")
        self.root_entry.configure(state=state)
        self.cancel_btn.configure(state="normal" if busy else "disabled")

    def start(self, dry_run: bool) -> None:
        if self.worker is not None or self.schedule_registration:
            return
        folders = list(self.sources.get(0, tk.END))
        try:
            if not folders:
                raise BackupError("Add at least one folder.")
            if self.remote_var.get() not in self.remotes:
                raise BackupError("Choose a configured Google Drive remote and click Refresh if needed.")
            validate_root(self.root_var.get())
            self.persist()
        except (BackupError, OSError) as exc:
            messagebox.showerror("Cannot start", str(exc), parent=self.window)
            return
        self.stop_requested.clear()
        self.dropped_lines = 0
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        log_path = state_directory() / "logs" / f"{stamp}-{uuid.uuid4().hex[:8]}.log"
        self.set_running(True)
        self.status_var.set("Previewing..." if dry_run else "Backing up...")
        self.append_log(f"{'PREVIEW' if dry_run else 'BACKUP'} | log: {log_path}")
        self.worker = threading.Thread(
            target=self.run_backup,
            args=(folders, self.remote_var.get(), self.root_var.get(),
                  self.settings["computer"], dry_run, log_path), daemon=True,
        )
        self.worker.start()

    def run_backup(self, folders: list[str], remote: str, root: str, computer: str,
                   dry_run: bool, log_path: Path) -> None:
        failures = 0
        completed = 0
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("w", encoding="utf-8") as log:
                for index, folder in enumerate(folders, start=1):
                    if self.stop_requested.is_set():
                        break
                    def emit(line: str) -> None:
                        log.write(line.rstrip("\r\n") + "\n")
                        log.flush()
                        try:
                            self.events.put_nowait(("log", line))
                        except queue.Full:
                            self.dropped_lines += 1
                    emit(f"[{index}/{len(folders)}] {folder}")
                    if not Path(folder).is_dir():
                        failures += 1
                        emit("ERROR: Source no longer exists or is not a directory; skipped.")
                        continue
                    target = destination(remote, root, computer, folder)
                    emit(f"Target: {target}")
                    argv = copy_command(self.rclone, folder, target, dry_run)
                    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                    try:
                        process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                                   stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
                                                   errors="replace", bufsize=1, creationflags=flags)
                    except OSError as exc:
                        failures += 1
                        emit(f"ERROR: Could not start rclone: {exc}")
                        continue
                    self.process = process
                    try:
                        if self.stop_requested.is_set() and process.poll() is None:
                            try:
                                process.terminate()
                            except OSError:
                                pass
                        assert process.stdout is not None
                        for line in process.stdout:
                            emit(line)
                        rc = process.wait()
                        if rc:
                            failures += 1
                            emit(f"ERROR: rclone exited {rc} for {folder}")
                        else:
                            completed += 1
                    finally:
                        stop_and_reap(process)
                        self.process = None
                        if process.stdout is not None:
                            process.stdout.close()
                state = "Cancelled" if self.stop_requested.is_set() else (
                    "Failed" if failures else ("Preview complete" if dry_run else "Backup complete"))
                emit(f"{state}: {completed} successful, {failures} failed; {len(folders)} selected.")
                if self.dropped_lines:
                    note = f"{self.dropped_lines} lines omitted from the live display; full log: {log_path}"
                    log.write(note + "\n")
                    self.events.put(("log", note))
            self.events.put(("done", state))
        except Exception as exc:
            self.events.put(("log", f"ERROR: {type(exc).__name__}: {exc}"))
            self.events.put(("done", "Failed"))

    def cancel(self) -> None:
        self.stop_requested.set()
        self.status_var.set("Cancelling...")
        proc = self.process
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

    def poll(self) -> None:
        try:
            for _ in range(150):
                kind, payload = self.events.get_nowait()
                if kind == "log":
                    self.append_log(str(payload))
                elif kind.startswith("update_"):
                    if self.complete_update_event(kind, payload):
                        return
                elif kind == "done":
                    self.worker = None
                    self.status_var.set(str(payload))
                    self.set_running(False)
                    if self.close_requested:
                        self.close_requested = False
                        if self.close_when_idle():
                            return
        except queue.Empty:
            pass
        self.window.after(100, self.poll)

    def close_when_idle(self) -> bool:
        try:
            self.persist()
        except OSError as exc:
            messagebox.showerror("Settings not saved", str(exc), parent=self.window)
            return False
        self.window.destroy()
        return True

    def close(self) -> None:
        if self.schedule_registration:
            messagebox.showinfo("Daily Backup", "Finish setup or choose Schedule > Cancel Pending Setup first.",
                                parent=self.window)
            return
        if self.update_busy or self.config_open():
            messagebox.showinfo("Operation in progress", "Finish the update or close the rclone setup window first.",
                                parent=self.window)
            return
        if self.worker is None:
            self.close_when_idle()
        elif messagebox.askyesno("Cancel backup?", "Stop the active transfer and close?", parent=self.window):
            self.close_requested = True
            self.cancel()


def set_window_icon(window: tk.Tk) -> None:
    if sys.platform != "win32":
        return
    try:
        window.iconbitmap(default=str(Path(__file__).with_name("drive-folder-backup-icon.ico")))
    except tk.TclError:
        # An icon problem must not prevent access to backups.
        pass


def main() -> int:
    root = tk.Tk()
    set_window_icon(root)
    if sys.argv[1:] == ["--packaging-smoke"]:
        root.withdraw()
        try:
            app = BackupWindow(root)
            result = subprocess.run([app.rclone, "version"], capture_output=True, timeout=15,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return 0 if result.returncode == 0 and b"rclone v" in result.stdout else 2
        finally:
            root.destroy()
    try:
        BackupWindow(root)
    except BackupError as exc:
        messagebox.showerror("Drive Folder Backup", str(exc), parent=root)
        root.destroy()
        return 1
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
