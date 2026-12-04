"""Startup / persistence inventory (read-only).

Windows: Run / RunOnce registry keys (both registry views), the two Startup folders, and
automatic services. macOS and Linux have small equivalents so the page can be exercised during
development. Entries are never enabled, disabled or modified.

Scheduled tasks are not implemented yet: parsing their output is localisation-sensitive and a
wrong parser would misreport persistence, which is worse than saying nothing.
"""
from __future__ import annotations

import os
import plistlib
import shlex
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class StartupEntry:
    name: str
    command: str
    location: str
    mechanism: str
    executable: str = ""
    publisher: str = ""
    signature: str = ""     # filled on demand by security.signature_status


def executable_from_command(command: str) -> str:
    text = command.strip()
    if not text:
        return ""
    try:
        parts = shlex.split(text, posix=(sys.platform != "win32"))
    except ValueError:
        parts = text.split()
    if not parts:
        return ""
    exe = parts[0]
    if sys.platform == "win32":
        exe = os.path.expandvars(exe.strip('"'))
    return exe


def _registry_run_entries() -> list[StartupEntry]:
    import winreg  # type: ignore[import-not-found]

    out: list[StartupEntry] = []
    hives = {"HKLM": winreg.HKEY_LOCAL_MACHINE, "HKCU": winreg.HKEY_CURRENT_USER}
    subpaths = [
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run",
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce",
        r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run",
        r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\RunOnce",
    ]
    for hive_name, path in ((h, p) for h in hives for p in subpaths):
        try:
            key = winreg.OpenKey(hives[hive_name], path, 0, winreg.KEY_READ)
        except OSError:
            continue
        with key:
            i = 0
            while True:
                try:
                    name, value, _ = winreg.EnumValue(key, i)
                except OSError:
                    break
                i += 1
                command = str(value)
                out.append(StartupEntry(name, command, f"{hive_name}\\{path}", "Run key",
                                        executable_from_command(command)))
    return out


def _startup_folder_entries() -> list[StartupEntry]:
    out: list[StartupEntry] = []
    appdata = os.environ.get("APPDATA")
    programdata = os.environ.get("PROGRAMDATA")
    bases = [
        Path(appdata) / "Microsoft/Windows/Start Menu/Programs/Startup" if appdata else None,
        Path(programdata) / "Microsoft/Windows/Start Menu/Programs/Startup" if programdata else None,
    ]
    for base in bases:
        if base is None or not base.is_dir():
            continue
        for child in sorted(base.iterdir()):
            out.append(StartupEntry(child.name, str(child), str(base), "Startup folder",
                                    str(child)))
    return out


def _windows_services() -> list[StartupEntry]:
    out: list[StartupEntry] = []
    try:
        import psutil
        for svc in psutil.win_service_iter():
            try:
                info = svc.as_dict()
            except (OSError, RuntimeError):
                continue
            if str(info.get("start_type", "")).lower() != "automatic":
                continue
            command = str(info.get("binpath", "") or "")
            out.append(StartupEntry(
                str(info.get("display_name") or info.get("name")), command,
                "Service Control Manager", "Automatic service",
                executable_from_command(command)))
    except (ImportError, OSError):
        pass
    return out


def _launch_entries() -> list[StartupEntry]:
    out: list[StartupEntry] = []
    bases = [
        (Path.home() / "Library/LaunchAgents", "LaunchAgent"),
        (Path("/Library/LaunchAgents"), "LaunchAgent"),
        (Path("/Library/LaunchDaemons"), "LaunchDaemon"),
    ]
    for base, mechanism in bases:
        if not base.is_dir():
            continue
        for path in sorted(base.glob("*.plist")):
            try:
                with path.open("rb") as fh:
                    data = plistlib.load(fh)
            except (OSError, ValueError):
                continue
            args = data.get("ProgramArguments") or []
            command = str(data.get("Program") or (args[0] if args else ""))
            name = str(data.get("Label") or path.stem)
            out.append(StartupEntry(name, command, str(path), mechanism,
                                    executable_from_command(command)))
    return out


def parse_desktop_entry(path: str, text: str) -> StartupEntry | None:
    values: dict[str, str] = {}
    for line in text.splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    if not values.get("Name") or not values.get("Exec"):
        return None
    command = values["Exec"]
    return StartupEntry(values["Name"], command, path, "XDG autostart",
                        executable_from_command(command))


def _xdg_entries() -> list[StartupEntry]:
    out: list[StartupEntry] = []
    bases = [Path.home() / ".config/autostart", Path("/etc/xdg/autostart")]
    for base in bases:
        if not base.is_dir():
            continue
        for path in sorted(base.glob("*.desktop")):
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            entry = parse_desktop_entry(str(path), text)
            if entry:
                out.append(entry)
    return out


def startup_entries() -> list[StartupEntry]:
    if sys.platform == "win32":
        entries = _registry_run_entries() + _startup_folder_entries() + _windows_services()
    elif sys.platform == "darwin":
        entries = _launch_entries()
    else:
        entries = _xdg_entries()
    seen: set[tuple[str, str]] = set()
    unique: list[StartupEntry] = []
    for entry in entries:
        key = (entry.name.lower(), entry.command.lower())
        if key in seen:
            continue
        seen.add(key)
        unique.append(entry)
    return sorted(unique, key=lambda e: (e.mechanism, e.name.lower()))
