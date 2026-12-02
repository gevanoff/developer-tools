"""Check immutable GitHub releases and stage verified Windows updates."""
from __future__ import annotations

import base64
import hashlib
from http.client import HTTPException
import json
import os
from dataclasses import dataclass
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

VERSION = "1.0.1"
REPO = "gevanoff/developer-tools"
TAG = "drive-folder-backup-v"
EXE = "DriveFolderBackup.exe"
MAX_BINARY = 128 * 1024**2
MAX_INDEX = 2 * 1024**2
RELEASE_API = f"https://api.github.com/repos/{REPO}/releases?per_page=100"
RELEASE_PAGE = f"https://github.com/{REPO}/releases"
TRUSTED_HOSTS = {"api.github.com", "github.com", "release-assets.githubusercontent.com",
                 "objects.githubusercontent.com"}


class UpdateError(RuntimeError):
    pass


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r"(0|[1-9][0-9]{0,5})(\.(0|[1-9][0-9]{0,5})){2}", value):
        raise ValueError("Invalid release version")
    return tuple(map(int, value.split(".")))


@dataclass(frozen=True)
class Release:
    version: str
    digest: str
    size: int
    url: str


def choose_update(releases, current=VERSION):
    if not isinstance(releases, list):
        raise UpdateError("GitHub returned an unexpected release list.")
    found = []
    for entry in releases:
        if not isinstance(entry, dict):
            continue
        tag = entry.get("tag_name")
        if not isinstance(tag, str) or not tag.startswith(TAG) or entry.get("draft") is not False or entry.get("prerelease") is not False:
            continue
        label = tag.removeprefix(TAG)
        try:
            sort_version = version(label)
        except ValueError:
            continue
        if sort_version <= version(current):
            continue
        found.append((sort_version, label, entry))
    if not found:
        return None
    _, label, entry = max(found, key=lambda item: item[0])
    if entry.get("immutable") is not True:
        raise UpdateError("The newer release is not marked immutable. No update was installed.")
    assets = entry.get("assets")
    matches = [a for a in assets if isinstance(a, dict) and a.get("name") == EXE] if isinstance(assets, list) else []
    if len(matches) != 1:
        raise UpdateError("The new release does not contain exactly one Windows executable.")
    asset = matches[0]
    size = asset.get("size")
    digest = asset.get("digest")
    url = f"{RELEASE_PAGE}/download/{TAG}{label}/{EXE}"
    if (asset.get("browser_download_url") != url or type(size) is not int or not 0 < size <= MAX_BINARY
            or not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)):
        raise UpdateError("GitHub did not provide valid size, checksum, and URL for this update.")
    return Release(label, digest[7:], size, url)


def trusted_url(url):
    url = urlsplit(url)
    return url.scheme == "https" and url.netloc.lower() in TRUSTED_HOSTS


class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not trusted_url(newurl) or urlsplit(req.full_url).netloc == "api.github.com":
            raise UpdateError("GitHub redirected the update request unexpectedly.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def request(url):
    if not trusted_url(url):
        raise UpdateError("The update URL is not a trusted GitHub address.")
    return build_opener(SafeRedirect()).open(Request(url, headers={
        "User-Agent": f"DriveFolderBackup/{VERSION}", "Accept": "application/vnd.github+json" if url == RELEASE_API else "*/*",
    }), timeout=12)


def fetch_update():
    try:
        with request(RELEASE_API) as response:
            raw = response.read(MAX_INDEX + 1)
        if len(raw) > MAX_INDEX:
            raise UpdateError("GitHub's release list exceeded the size limit.")
        return choose_update(json.loads(raw))
    except (OSError, HTTPException, ValueError) as exc:
        raise UpdateError("Could not read the GitHub release list.") from exc


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def stage_update(release, target):
    fd, name = tempfile.mkstemp(prefix=".DriveFolderBackup-", suffix=".next", dir=target.parent)
    stage = Path(name)
    try:
        with os.fdopen(fd, "wb") as output, request(release.url) as response:
            count = 0
            digest = hashlib.sha256()
            deadline = time.monotonic() + 180
            while chunk := response.read(256 * 1024):
                count += len(chunk)
                if count > release.size or time.monotonic() > deadline:
                    raise UpdateError("The update exceeded its published size or download deadline.")
                digest.update(chunk)
                output.write(chunk)
            if count != release.size or digest.hexdigest() != release.digest:
                raise UpdateError("The download did not match GitHub's published checksum and size.")
            output.flush()
            os.fsync(output.fileno())
        return stage
    except HTTPException as exc:
        stage.unlink(missing_ok=True)
        raise UpdateError("GitHub interrupted the update download.") from exc
    except BaseException:
        stage.unlink(missing_ok=True)
        raise


def start_apply(stage, target, expected_new, expected_old, release_version):
    """Use only the embedded helper; neither HTTP responses nor filenames are PowerShell source."""
    script = Path(__file__).with_name("apply_update.ps1").read_text(encoding="utf-8")
    code = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    powershell = Path(os.environ["SystemRoot"]) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    env = {**os.environ, "DFB_TARGET": str(target), "DFB_STAGE": str(stage),
           "DFB_NEW_SHA": expected_new, "DFB_OLD_SHA": expected_old,
           "DFB_VERSION": release_version, "PSModulePath": str(powershell.parent / "Modules")}
    # The helper launches a new frozen instance, not a child sharing the old extraction.
    for key in tuple(env):
        if key.startswith("_PYI_"):
            del env[key]
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    import ctypes
    if not ctypes.windll.kernel32.SetDllDirectoryW(None):
        raise OSError("Could not restore the standard Windows DLL search path")
    try:
        return subprocess.Popen([str(powershell), "-NoProfile", "-NonInteractive", "-EncodedCommand", code],
                                env=env, cwd=powershell.parent, creationflags=subprocess.CREATE_NO_WINDOW)
    finally:
        if getattr(sys, "_MEIPASS", None):
            ctypes.windll.kernel32.SetDllDirectoryW(sys._MEIPASS)
