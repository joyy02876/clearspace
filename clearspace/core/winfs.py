"""Windows-specific filesystem helpers (allocated size). Pure logic is separated from
ctypes calls so it can be unit-tested on any OS.

Allocated size approximation: uncompressed files occupy whole clusters, so
round_up(size, cluster). Compressed/sparse files use GetCompressedFileSizeW. Very small
NTFS files may live inside the MFT record and take 0 clusters; we report a cluster for
them (slight overestimate), and say so in the docs.
"""
from __future__ import annotations

import os
import sys

FILE_ATTRIBUTE_SPARSE_FILE = 0x200
FILE_ATTRIBUTE_COMPRESSED = 0x800
_INVALID_LOW = 0xFFFFFFFF


def round_up(size: int, cluster: int) -> int:
    return 0 if size <= 0 else -(-size // cluster) * cluster


def compressed_size(path: str) -> int | None:
    import ctypes
    from ctypes import wintypes
    fn = ctypes.WinDLL("kernel32", use_last_error=True).GetCompressedFileSizeW  # type: ignore[attr-defined]
    fn.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    fn.restype = wintypes.DWORD
    ctypes.set_last_error(0)
    high = wintypes.DWORD(0)
    low = fn(path, ctypes.byref(high))
    if low == _INVALID_LOW and ctypes.get_last_error() != 0:
        return None
    return (high.value << 32) | low


def cluster_size(root: str) -> int | None:
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    drive = os.path.splitdrive(os.path.abspath(root))[0]
    if not drive:
        return None
    spc, bps, _free, _total = (wintypes.DWORD() for _ in range(4))
    ok = ctypes.windll.kernel32.GetDiskFreeSpaceW(  # type: ignore[attr-defined]
        drive + "\\", ctypes.byref(spc), ctypes.byref(bps), ctypes.byref(_free), ctypes.byref(_total))
    return spc.value * bps.value if ok else None


def allocated_size(size: int, attrs: int, ext_path: str, cluster: int) -> int:
    if size == 0:
        return 0
    if attrs & (FILE_ATTRIBUTE_COMPRESSED | FILE_ATTRIBUTE_SPARSE_FILE):
        c = compressed_size(ext_path)
        if c is not None:
            return c
    return round_up(size, cluster)
