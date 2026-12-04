"""Drive detection. Windows uses kernel32 via ctypes; other platforms parse
/proc/mounts (only so the engine can be developed and tested off-Windows)."""
from __future__ import annotations

import shutil
import sys
from dataclasses import dataclass

_PSEUDO_FS = {"proc", "sysfs", "devtmpfs", "devpts", "tmpfs", "cgroup", "cgroup2",
              "overlay", "squashfs", "securityfs", "debugfs", "tracefs", "mqueue",
              "pstore", "bpf", "autofs", "fusectl", "configfs", "hugetlbfs"}
_WIN_TYPES = {2: "Removable", 3: "Fixed", 4: "Network", 5: "Optical", 6: "RAM disk"}


@dataclass(frozen=True)
class DriveInfo:
    mount: str
    filesystem: str
    kind: str
    total: int
    used: int
    free: int


def _usage(path: str) -> tuple[int, int, int] | None:
    try:
        u = shutil.disk_usage(path)
        return u.total, u.used, u.free
    except OSError:  # empty card reader, disconnected network drive, ...
        return None


def _windows_drives() -> list[DriveInfo]:
    import ctypes
    k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    mask = k32.GetLogicalDrives()
    out: list[DriveInfo] = []
    for i in range(26):
        if not mask & (1 << i):
            continue
        root = f"{chr(65 + i)}:\\"
        kind = _WIN_TYPES.get(k32.GetDriveTypeW(root), "Unknown")
        if kind == "Optical":
            continue  # avoid spinning up/prompting empty optical drives
        fs_buf = ctypes.create_unicode_buffer(32)
        ok = k32.GetVolumeInformationW(root, None, 0, None, None, None, fs_buf, 32)
        usage = _usage(root)
        if usage:
            out.append(DriveInfo(root, fs_buf.value if ok else "unknown", kind, *usage))
    return out


def _posix_drives() -> list[DriveInfo]:
    out: list[DriveInfo] = []
    seen: set[str] = set()
    try:  # psutil knows about APFS/Btrfs volumes on platforms without /proc
        import psutil
        partitions = [(p.device, p.mountpoint, p.fstype) for p in psutil.disk_partitions(False)]
    except (ImportError, OSError):
        partitions = []
    if not partitions:
        try:
            with open("/proc/mounts", encoding="utf-8", errors="replace") as fh:
                partitions = [(p[0], p[1], p[2]) for p in
                              (line.split() for line in fh.read().splitlines()) if len(p) >= 3]
        except OSError:
            partitions = []
    for device, mount, fstype in partitions:
        if fstype in _PSEUDO_FS or device in seen or mount in seen:
            continue
        seen.add(device)
        seen.add(mount)
        usage = _usage(mount)
        if usage:
            out.append(DriveInfo(mount, fstype, "Fixed", *usage))
    if not out:  # last resort: the root filesystem
        usage = _usage("/")
        if usage:
            out.append(DriveInfo("/", "unknown", "Fixed", *usage))
    return sorted(out, key=lambda d: d.mount)


def detect_drives() -> list[DriveInfo]:
    return _windows_drives() if sys.platform == "win32" else _posix_drives()
