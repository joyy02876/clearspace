"""Read-only system information.

`snapshot()` is expensive enough to run on demand only. `live()` is cheap and is called by the
System Monitor page timer, which exists only while that page is visible. psutil is used for
cross-platform data; Windows-specific details come from the registry (read-only)."""
from __future__ import annotations

import os
import platform
import subprocess
import sys
import time
from dataclasses import dataclass, field

import psutil


@dataclass(frozen=True)
class Volume:
    mount: str
    filesystem: str
    total: int
    used: int
    free: int
    percent: float


@dataclass
class SystemSnapshot:
    os_name: str
    os_version: str
    computer_name: str
    architecture: str
    cpu_model: str
    cpu_cores_physical: int
    cpu_cores_logical: int
    ram_total: int
    ram_available: int
    boot_time: float
    volumes: list[Volume] = field(default_factory=list)


@dataclass(frozen=True)
class LiveMetrics:
    cpu_percent: float
    ram_used: int
    ram_total: int
    ram_percent: float
    disk_read_bps: float = 0.0
    disk_write_bps: float = 0.0
    net_sent_bps: float = 0.0
    net_recv_bps: float = 0.0


def _run(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def cpu_model() -> str:
    if sys.platform == "darwin":
        value = _run(["sysctl", "-n", "machdep.cpu.brand_string"])
        if value:
            return value
    elif sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                value, _ = winreg.QueryValueEx(key, "ProcessorNameString")
                if value:
                    return str(value).strip()
        except OSError:
            pass
    elif sys.platform.startswith("linux"):
        try:
            with open("/proc/cpuinfo", encoding="utf-8") as fh:
                for line in fh:
                    if line.lower().startswith("model name"):
                        return line.split(":", 1)[1].strip()
        except OSError:
            pass
    return platform.processor() or platform.machine() or "Unknown CPU"


def _volumes() -> list[Volume]:
    out: list[Volume] = []
    seen: set[str] = set()
    try:
        parts = psutil.disk_partitions(all=False)
    except (OSError, RuntimeError):
        parts = []
    for part in parts:
        if "cdrom" in part.opts.split(",") or "ro" in part.opts.split(","):
            continue
        if part.mountpoint in seen:
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except (OSError, PermissionError):
            continue
        seen.add(part.mountpoint)
        out.append(Volume(part.mountpoint, part.fstype or "unknown", usage.total, usage.used,
                          usage.free, usage.percent))
    if not out:
        try:
            usage = psutil.disk_usage("/")
            out.append(Volume("/", "unknown", usage.total, usage.used, usage.free, usage.percent))
        except OSError:
            pass
    return sorted(out, key=lambda v: v.mount)


def snapshot() -> SystemSnapshot:
    ram = psutil.virtual_memory()
    return SystemSnapshot(
        os_name=f"{platform.system()} {platform.release()}",
        os_version=platform.version(),
        computer_name=platform.node() or "Unknown",
        architecture=platform.machine(),
        cpu_model=cpu_model(),
        cpu_cores_physical=psutil.cpu_count(logical=False) or 0,
        cpu_cores_logical=psutil.cpu_count(logical=True) or 0,
        ram_total=ram.total,
        ram_available=ram.available,
        boot_time=psutil.boot_time(),
        volumes=_volumes(),
    )


_last_io: tuple[float, int, int, int, int] | None = None


def _rates() -> tuple[float, float, float, float]:
    """Bytes/sec since the previous call. The first call has no baseline and reports zero."""
    global _last_io
    now = time.monotonic()
    try:
        disk = psutil.disk_io_counters()
        net = psutil.net_io_counters()
    except (OSError, RuntimeError):
        return 0.0, 0.0, 0.0, 0.0
    current = (now, disk.read_bytes if disk else 0, disk.write_bytes if disk else 0,
               net.bytes_sent if net else 0, net.bytes_recv if net else 0)
    previous, _last_io = _last_io, current
    if previous is None:
        return 0.0, 0.0, 0.0, 0.0
    elapsed = max(1e-6, now - previous[0])
    return tuple(max(0.0, (cur - old) / elapsed) for cur, old in zip(current[1:], previous[1:]))  # type: ignore[return-value]


def live() -> LiveMetrics:
    ram = psutil.virtual_memory()
    read, write, sent, recv = _rates()
    return LiveMetrics(
        cpu_percent=psutil.cpu_percent(interval=None),
        ram_used=ram.total - ram.available,
        ram_total=ram.total,
        ram_percent=ram.percent,
        disk_read_bps=read,
        disk_write_bps=write,
        net_sent_bps=sent,
        net_recv_bps=recv,
    )


def volume_for(path: str) -> str | None:
    """Mount point that contains `path` (longest match)."""
    target = os.path.abspath(path)
    best = None
    for vol in _volumes():
        mount = os.path.abspath(vol.mount)
        if target == mount or target.startswith(mount.rstrip(os.sep) + os.sep):
            if best is None or len(mount) > len(best):
                best = mount
    return best
