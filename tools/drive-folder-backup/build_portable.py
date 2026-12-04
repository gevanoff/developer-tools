"""Build the portable x64 Windows application without modifying an installation."""
from __future__ import annotations

import argparse
import hashlib
import io
from pathlib import Path
import platform
import struct
import subprocess
import sys
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

from updater import VERSION, version

def write_version_resource(path):
    fields = (*version(VERSION), 0)
    if any(part > 65535 for part in fields):
        raise ValueError("Windows file version fields must fit in 16 bits.")
    path.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={fields}, prodvers={fields}, mask=0x3f,
                    flags=0, OS=0x40004, fileType=1, subtype=0, date=(0,0)),
  kids=[StringFileInfo([StringTable('040904b0', [
    StringStruct('FileDescription', 'Drive Folder Backup'),
    StringStruct('FileVersion', '{VERSION}'),
    StringStruct('ProductName', 'Drive Folder Backup'),
    StringStruct('ProductVersion', '{VERSION}'),
    StringStruct('OriginalFilename', 'DriveFolderBackup.exe')
  ])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])]
)
""", encoding="utf-8")

RCLONE = "v1.76.0"
RCLONE_ARCHIVE = f"rclone-{RCLONE}-windows-amd64.zip"
RCLONE_SHA256 = "8b4fd2737ade4e70c057ef4a49deb7cffe94b0fb9d7587c189d149823f21a1dc"
RCLONE_URL = f"https://github.com/rclone/rclone/releases/download/{RCLONE}/{RCLONE_ARCHIVE}"
APP = Path(__file__).resolve().parent


def main():
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument("--output", type=Path, required=True, help="Directory for the portable executable")
    output = arg.parse_args().output.resolve()
    if sys.platform != "win32" or struct.calcsize("P") != 8 or platform.machine().upper() != "AMD64":
        arg.error("Build with 64-bit x86 Python on Windows.")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="drive-backup-build-") as temp:
        work = Path(temp)
        with urlopen(RCLONE_URL, timeout=30) as response:
            archive = response.read(64 * 1024**2 + 1)
        if hashlib.sha256(archive).hexdigest() != RCLONE_SHA256:
            raise RuntimeError("The rclone release archive did not match the pinned SHA-256.")
        with ZipFile(io.BytesIO(archive)) as zip_file:
            rclone = work / "rclone.exe"
            rclone.write_bytes(zip_file.read(f"{RCLONE_ARCHIVE.removesuffix('.zip')}/rclone.exe"))
        version_resource = work / "version.txt"
        write_version_resource(version_resource)
        subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile",
                        "--windowed", "--name", "DriveFolderBackup",
                        "--icon", APP / "drive-folder-backup-icon.ico",
                        "--version-file", version_resource, "--distpath", output,
                        "--workpath", work / "work", "--specpath", work,
                        "--add-binary", f"{rclone}:engine", "--add-data", f"{APP / 'rclone-LICENSE.txt'}:.",
                        "--add-data", f"{APP / 'drive-folder-backup-icon.ico'}:.",
                        "--add-data", f"{APP / 'apply_update.ps1'}:.", APP / "drive_backup.py"],
                       cwd=APP, check=True)
        exe = output / "DriveFolderBackup.exe"
        with exe.open("rb") as binary:
            print(f"{hashlib.file_digest(binary, 'sha256').hexdigest()}  {exe.name}")


if __name__ == "__main__":
    main()
