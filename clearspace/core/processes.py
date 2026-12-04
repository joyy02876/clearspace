"""Running-process overview (read-only).

High CPU or memory is never treated as evidence of malware. The only flag produced here is a
neutral indicator such as "runs from a user-writable folder", which asks for investigation, not
a verdict.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass

import psutil

_USER_WRITABLE = ("/temp/", "/tmp/", "/appdata/local/", "/appdata/roaming/",
                  "/appdata/locallow/", "/downloads/", "/users/public/")


@dataclass(frozen=True)
class ProcessInfo:
    pid: int
    name: str
    executable: str
    user: str
    memory_bytes: int
    created_at: float
    indicator: str = ""


def _indicator(exe: str) -> str:
    if not exe:
        return "Executable path unavailable (may be protected)"
    normalized = exe.replace("\\", "/").lower()
    if any(marker in normalized for marker in _USER_WRITABLE):
        return "Runs from a user-writable folder (indicator only)"
    return ""


def list_processes(limit: int = 300) -> list[ProcessInfo]:
    out: list[ProcessInfo] = []
    attrs = ["pid", "name", "exe", "username", "memory_info", "create_time"]
    for proc in psutil.process_iter(attrs, ad_value=None):
        try:
            info = proc.info
            memory = info.get("memory_info")
            exe = str(info.get("exe") or "")
            out.append(ProcessInfo(
                pid=int(info.get("pid") or 0),
                name=str(info.get("name") or "?"),
                executable=exe,
                user=str(info.get("username") or ""),
                memory_bytes=int(getattr(memory, "rss", 0) or 0),
                created_at=float(info.get("create_time") or 0.0),
                indicator=_indicator(exe)))
        except (psutil.NoSuchProcess, psutil.AccessDenied, ValueError):
            continue
    out.sort(key=lambda p: p.memory_bytes, reverse=True)
    return out[:limit]


def is_windows() -> bool:
    return sys.platform == "win32"


def executable_exists(path: str) -> bool:
    return bool(path) and os.path.isfile(path)
