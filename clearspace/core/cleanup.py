"""Cleanup preview and re-validation. Deliberately read-only.

This version does not delete, move or quarantine anything. It answers the question the
specification asks before any destructive step: "is this recommendation still what we think it
is, right now?" A later cleanup stage will call the same validator immediately before acting.

Checks
- the path still exists, is not a symbolic link / junction, and stays inside a protected zone;
- the current size and file count are re-measured (with a cap, since previews must stay fast);
- a large drift marks the item as changed so it must be reviewed again.
"""
from __future__ import annotations

import os
import re
import stat
import sys
from dataclasses import dataclass

from ..evidence.models import Classification, Recommendation
from .scanner import extended_path

DEFAULT_ZONES = (r"^[a-z]:/windows(/|$)", r"^[a-z]:/program files( \(x86\))?(/|$)")
MAX_MEASURE_FILES = 400_000
DRIFT = 0.05


@dataclass
class CleanupCheck:
    rec: Recommendation
    status: str            # ok | changed | missing | reparse | protected | unreadable | huge
    selectable: bool
    current_size: int | None = None
    current_files: int | None = None
    message: str = ""


def _is_reparse(path: str) -> bool:
    try:
        st = os.lstat(extended_path(path))
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    if sys.platform == "win32":
        return bool(st.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    return False


def measure(path: str) -> tuple[int, int, bool] | None:
    """(bytes, files, complete) for a file/directory; None when it cannot be read.
    Never follows links. `complete=False` means the measurement hit the file cap."""
    try:
        st = os.lstat(extended_path(path))
    except OSError:
        return None
    if stat.S_ISREG(st.st_mode):
        return st.st_size, 1, True
    if not stat.S_ISDIR(st.st_mode):
        return 0, 0, True
    total = files = 0
    stack = [path]
    while stack:
        current = stack.pop()
        try:
            it = os.scandir(extended_path(current))
        except OSError:
            continue
        with it:
            while True:
                try:
                    entry = next(it)
                except StopIteration:
                    break
                except OSError:
                    break
                try:
                    if entry.is_symlink() or (sys.platform == "win32" and entry.is_junction()):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        st2 = entry.stat(follow_symlinks=False)
                        if sys.platform == "win32" and st2.st_file_attributes & \
                                stat.FILE_ATTRIBUTE_REPARSE_POINT:
                            continue
                        stack.append(entry.path)
                        continue
                    total += entry.stat(follow_symlinks=False).st_size
                    files += 1
                    if files >= MAX_MEASURE_FILES:
                        return total, files, False
                except OSError:
                    continue
    return total, files, True


def validate(rec: Recommendation, zones=DEFAULT_ZONES,
             re_measure: bool = True) -> CleanupCheck:
    normalized = rec.path.replace("\\", "/").lower()
    if rec.classification is Classification.PROTECTED:
        return CleanupCheck(rec, "protected", False, message="Protected items are never cleaned.")
    if any(re.search(p, normalized) for p in zones):
        return CleanupCheck(rec, "protected", False,
                            message="Path is inside a protected system location.")
    if not os.path.lexists(extended_path(rec.path)):
        return CleanupCheck(rec, "missing", False,
                            message="The item no longer exists; refresh the recommendations.")
    if _is_reparse(rec.path):
        return CleanupCheck(rec, "reparse", False,
                            message="The item is now a link/junction. Refusing to follow it.")
    measured = measure(rec.path) if re_measure else (rec.size_bytes, rec.file_count, True)
    if measured is None:
        return CleanupCheck(rec, "unreadable", False,
                            message="The item cannot be read (locked or permission denied).")
    size, files, complete = measured
    if not complete:
        return CleanupCheck(rec, "huge", True, size, files,
                            "Very large item: existence confirmed, size not fully re-measured.")
    old = max(rec.size_bytes, 1)
    if abs(size - rec.size_bytes) / old > DRIFT or (rec.kind == "file" and files != 1):
        return CleanupCheck(rec, "changed", True, size, files,
                            f"Changed since the scan ({rec.size_bytes:,} -> {size:,} bytes). "
                            "Review before any future cleanup.")
    return CleanupCheck(rec, "ok", True, size, files, "Still matches the scan.")


def preview(recs: list[Recommendation], zones=DEFAULT_ZONES) -> list[CleanupCheck]:
    return [validate(rec, zones) for rec in recs]


def selected_totals(checks: list[CleanupCheck]) -> tuple[int, int]:
    chosen = [c for c in checks if c.selectable]
    return len(chosen), sum(c.current_size if c.current_size is not None else c.rec.size_bytes
                            for c in chosen)
