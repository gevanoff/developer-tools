"""Opt-in signing continuity for DroidRun (public certificate pins only)."""
from __future__ import annotations

import json
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path


class SigningError(RuntimeError):
    pass


@dataclass(frozen=True)
class Identity:
    package: str
    signer: str
    version: int


def load_pin(project: Path, root: Path) -> tuple[str, str] | None:
    files = list(dict.fromkeys((p / "android-signing-pin.json").resolve()
                               for p in (project, root)))
    present = [p for p in files if p.exists()]
    if not present:
        return None
    if len(present) != 1:
        raise SigningError("Multiple signing pins; keep exactly one android-signing-pin.json.")
    try:
        pin = json.loads(present[0].read_text(encoding="utf-8"))
        package, signer = pin["package"], pin["signerSha256"]
        if (set(pin) != {"package", "signerSha256"} or not isinstance(package, str)
                or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+", package)
                or not isinstance(signer, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", signer)):
            raise ValueError()
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise SigningError("Invalid android-signing-pin.json: expected package and signerSha256.") from exc
    return package, signer.lower()


def inspect(apk: Path, aapt: str, signer: str, run) -> Identity:
    badging = run([aapt, "dump", "badging", str(apk)])
    if badging.returncode:
        raise SigningError("APK package/version inspection failed; signing compatibility unknown.")
    package_rows = [line for line in badging.stdout.splitlines() if line.startswith("package:")]
    if len(package_rows) != 1:
        raise SigningError("Could not establish APK package/version.")
    row = package_rows[0]
    package = re.search(r"\bname='([^']+)'", row)
    code = re.search(r"\bversionCode='([0-9]+)'", row)
    major = re.search(r"\bversionCodeMajor='([0-9]+)'", row)
    if not package or not code:
        raise SigningError("Could not establish APK package/version.")
    cert = run([signer, "verify", "--print-certs", str(apk)])
    hashes = re.findall(r"(?im)^Signer #\d+ certificate SHA-256 digest:\s*([a-f0-9]{64})\s*$",
                        cert.stdout)
    if cert.returncode or len(hashes) != 1:
        raise SigningError("APK signature verification failed or signer is ambiguous.")
    version = (int(major[1]) << 32 if major else 0) + int(code[1])
    return Identity(package[1], hashes[0].lower(), version)


def validate(candidate: Identity, pin: tuple[str, str], installed: Identity | None = None) -> None:
    if candidate.package != pin[0]:
        raise SigningError(f"APK package mismatch: expected {pin[0]}, found {candidate.package}.")
    if candidate.signer != pin[1]:
        raise SigningError(f"APK signer mismatch: expected {pin[1]}, found {candidate.signer}.")
    if installed is not None:
        if installed.package != candidate.package or installed.signer != candidate.signer:
            raise SigningError(f"Installed package/signer differs ({installed.package}, {installed.signer}); "
                               "no uninstall or data reset will be attempted.")
        if candidate.version < installed.version:
            raise SigningError(f"APK downgrade refused: installed versionCode {installed.version}, "
                               f"candidate {candidate.version}.")


def preflight(apk: Path, pin: tuple[str, str], aapt: str, signer: str, run,
              adb: str | None = None, serial: str | None = None) -> str:
    candidate = inspect(apk, aapt, signer, run)
    validate(candidate, pin)
    if not adb or not serial:
        return "APK signer pin verified; installed identity not checked (no selected device)."
    prefix = [adb, "-s", serial]
    listing = run(prefix + ["shell", "pm", "list", "packages", candidate.package])
    if listing.returncode or any(line.strip() and not line.startswith("package:")
                                 for line in listing.stdout.splitlines()):
        raise SigningError("Installed package status unknown; refusing pinned installation.")
    if "package:" + candidate.package not in listing.stdout.splitlines():
        return "APK signer pin verified; package is not installed."
    paths = run(prefix + ["shell", "pm", "path", candidate.package])
    files = [line.removeprefix("package:").strip() for line in paths.stdout.splitlines()
             if line.startswith("package:")]
    if paths.returncode or not files:
        raise SigningError("Installed APK path unknown; refusing pinned installation.")
    base = files if len(files) == 1 else [p for p in files if p.endswith("/base.apk")]
    if len(base) != 1:
        raise SigningError("Installed base APK is ambiguous; refusing pinned installation.")
    with tempfile.TemporaryDirectory(prefix="droidrun-signing-") as td:
        local = Path(td) / "installed.apk"
        pulled = run(prefix + ["pull", base[0], str(local)])
        if pulled.returncode or not local.is_file():
            raise SigningError("Installed APK certificate/version unavailable; refusing pinned installation.")
        installed = inspect(local, aapt, signer, run)
        validate(candidate, pin, installed)
    return (f"APK signer and installed certificate verified; "
            f"versionCode {installed.version} → {candidate.version}.")
