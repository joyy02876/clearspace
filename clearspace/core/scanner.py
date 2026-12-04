"""Read-only filesystem scanner.

Design notes
- Iterative traversal with os.scandir (no recursion limit, low per-entry overhead).
- Never follows symlinks, junctions or other reparse points (counted & reported).
- Hard-linked files are counted once in totals (keyed by (st_dev, st_ino)). On Windows
  DirEntry.stat() reports nlink/ino as 0, so an extra os.stat() is needed; to bound cost it is
  only done for files >= hardlink_min_size (default 64 KiB; 0 = always). Smaller hard-linked
  files on Windows may therefore be over-counted. This is a documented limitation.
- Memory is O(directories + top-N files).
- Optional on_directory callback receives each fully enumerated directory's file records;
  this is how the incremental index is fed without the scanner knowing about the database.
- Never opens file contents.
"""
from __future__ import annotations

import heapq
import os
import stat
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from . import winfs
from .categories import categorize

IS_WINDOWS = sys.platform == "win32"
_HIDDEN, _SYSTEM = 0x2, 0x4

# (name, logical size, allocated size or None, mtime_ns, attrs, counted_in_totals)
FileRecord = tuple[str, int, "int | None", int, int, bool]
# (directory path, file records, subdirectory names, listing_complete)
DirectoryCallback = Callable[[str, "list[FileRecord]", "list[str]", bool], None]


def extended_path(path: str) -> str:
    """Prefix absolute Windows paths with \\\\?\\ so >260-char paths work."""
    if IS_WINDOWS and not path.startswith("\\\\?\\") and os.path.isabs(path):
        return "\\\\?\\UNC\\" + path[2:] if path.startswith("\\\\") else "\\\\?\\" + path
    return path


class CancellationToken:
    def __init__(self) -> None:
        self._ev = threading.Event()

    def cancel(self) -> None:
        self._ev.set()

    @property
    def cancelled(self) -> bool:
        return self._ev.is_set()


@dataclass
class ScanError:
    path: str
    kind: str      # "permission" | "vanished" | "os_error"
    message: str


@dataclass
class DirStat:
    size: int = 0        # cumulative logical bytes (incl. subdirectories)
    files: int = 0       # cumulative file count
    dirs: int = 0        # cumulative subdirectory count


@dataclass
class Progress:
    files: int
    dirs: int
    bytes: int
    errors: int
    current: str
    elapsed: float


@dataclass
class ScanResult:
    root: str
    started_at: float = 0.0
    duration: float = 0.0
    cancelled: bool = False
    files: int = 0
    dirs: int = 0
    logical_bytes: int = 0
    allocated_bytes: int | None = None
    hidden_files: int = 0
    system_files: int = 0
    links_skipped: int = 0
    hardlink_duplicates_skipped: int = 0
    excluded: int = 0
    errors: list[ScanError] = field(default_factory=list)
    largest_files: list[tuple[int, str]] = field(default_factory=list)  # (size, path) desc
    dir_stats: dict[str, DirStat] = field(default_factory=dict)
    category_bytes: dict[str, int] = field(default_factory=dict)
    category_files: dict[str, int] = field(default_factory=dict)


def scan(root: str, token: CancellationToken | None = None,
         on_progress: Callable[[Progress], None] | None = None,
         top_n: int = 200, progress_interval: float = 0.25,
         on_directory: DirectoryCallback | None = None,
         hardlink_min_size: int = 65536,
         exclude: Callable[[str], bool] | None = None) -> ScanResult:
    token = token or CancellationToken()
    root = os.path.abspath(root)
    res = ScanResult(root=root, started_at=time.time())
    t0 = time.perf_counter()
    last_report = t0
    heap: list[tuple[int, str]] = []
    seen_inodes: set[tuple[int, int]] = set()
    own: dict[str, DirStat] = {}
    allocated = 0
    have_alloc = False
    cluster = winfs.cluster_size(root) if IS_WINDOWS else None
    stack = [root]

    def err(path: str, exc: OSError) -> None:
        kind = ("permission" if isinstance(exc, PermissionError)
                else "vanished" if isinstance(exc, FileNotFoundError) else "os_error")
        res.errors.append(ScanError(path, kind, str(exc)))

    while stack:
        if token.cancelled:
            res.cancelled = True
            break
        current = stack.pop()
        d = own.setdefault(current, DirStat())
        try:
            it = os.scandir(extended_path(current))
        except OSError as e:
            err(current, e)
            continue
        records: list[FileRecord] = []
        subdirs: list[str] = []
        complete = True   # False if ANY entry could not be read: the listing is then partial
        with it:
            while True:
                try:
                    entry = next(it)
                except StopIteration:
                    break
                except OSError as e:
                    err(current, e)
                    complete = False
                    break
                path = os.path.join(current, entry.name)
                if exclude is not None and exclude(path):
                    res.excluded += 1
                    continue
                try:
                    if entry.is_symlink() or (IS_WINDOWS and entry.is_junction()):
                        res.links_skipped += 1
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        st = entry.stat(follow_symlinks=False)
                        if IS_WINDOWS and st.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                            res.links_skipped += 1  # cloud placeholders, dedupe, mount points...
                            continue
                        d.dirs += 1
                        res.dirs += 1
                        subdirs.append(entry.name)
                        stack.append(path)
                        continue
                    st = entry.stat(follow_symlinks=False)
                    if not stat.S_ISREG(st.st_mode):
                        continue
                    size = st.st_size
                    nlink, ino, dev = st.st_nlink, st.st_ino, st.st_dev
                    if IS_WINDOWS and size >= hardlink_min_size:
                        full = os.stat(extended_path(path), follow_symlinks=False)
                        nlink, ino, dev = full.st_nlink, full.st_ino, full.st_dev
                    counted = True
                    if nlink > 1 and ino:
                        key = (dev, ino)
                        if key in seen_inodes:
                            counted = False
                            res.hardlink_duplicates_skipped += 1
                        else:
                            seen_inodes.add(key)
                except OSError as e:
                    err(path, e)
                    complete = False
                    continue
                attrs = 0
                alloc: int | None = None
                if IS_WINDOWS:
                    attrs = st.st_file_attributes
                    if cluster:
                        alloc = winfs.allocated_size(size, attrs, extended_path(path), cluster)
                else:
                    blocks = getattr(st, "st_blocks", None)
                    if blocks is not None:
                        alloc = blocks * 512
                if counted:
                    d.size += size
                    d.files += 1
                    res.files += 1
                    res.logical_bytes += size
                    if alloc is not None:
                        allocated += alloc
                        have_alloc = True
                    hidden = bool(attrs & _HIDDEN) if IS_WINDOWS else entry.name.startswith(".")
                    res.hidden_files += hidden
                    res.system_files += bool(IS_WINDOWS and attrs & _SYSTEM)
                    cat = categorize(entry.name)
                    res.category_bytes[cat] = res.category_bytes.get(cat, 0) + size
                    res.category_files[cat] = res.category_files.get(cat, 0) + 1
                    item = (size, path)
                    if len(heap) < top_n:
                        heapq.heappush(heap, item)
                    elif item > heap[0]:
                        heapq.heapreplace(heap, item)
                if on_directory:
                    records.append((entry.name, size, alloc, st.st_mtime_ns, attrs, counted))
        if on_directory:
            on_directory(current, records, subdirs, complete)
        if on_progress:
            now = time.perf_counter()
            if now - last_report >= progress_interval:
                last_report = now
                on_progress(Progress(res.files, res.dirs, res.logical_bytes,
                                     len(res.errors), current, now - t0))

    cumulative = {p: DirStat(s.size, s.files, s.dirs) for p, s in own.items()}
    for p in sorted(own, key=lambda x: x.count(os.sep), reverse=True):
        if p == root:
            continue
        parent = os.path.dirname(p)
        if parent in cumulative:
            c, pc = cumulative[p], cumulative[parent]
            pc.size += c.size
            pc.files += c.files
            pc.dirs += c.dirs
    res.dir_stats = cumulative
    res.largest_files = sorted(heap, reverse=True)
    res.allocated_bytes = allocated if have_alloc else None
    res.dirs += 1  # count the root itself
    res.duration = time.perf_counter() - t0
    if on_progress:
        on_progress(Progress(res.files, res.dirs, res.logical_bytes,
                             len(res.errors), "", res.duration))
    return res
