"""Duplicate detection: size -> partial hash -> full SHA-256.

Rules
- Only live, counted files from the index are considered, so hard-linked names that share the
  same data are not reported as "recoverable" duplicates.
- System/application zones are protected by default and never suggested for removal.
- Content is only read for files that already share a size with another file.
- Nothing here deletes or moves anything; results are advisory.

Stages
1. Group indexed files by exact size (SQL).
2. For size groups with >= 2 members, hash first + last 64 KiB (cheap filter).
3. For surviving groups, compute full SHA-256 (bounded thread pool, cancellation aware).
4. Keep groups with >= 2 members after protection filtering.
"""
from __future__ import annotations

import hashlib
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from .database import Database
from .index import FileIndex
from .scanner import CancellationToken, extended_path

PARTIAL = 64 * 1024
CHUNK = 1024 * 1024
DEFAULT_MIN_SIZE = 1024 * 1024
DEFAULT_WORKERS = 4
DEFAULT_MAX_CANDIDATES = 250_000
DEFAULT_PROTECTION = (r"^[a-z]:/windows(/|$)", r"^[a-z]:/program files( \(x86\))?(/|$)")


@dataclass
class DuplicateMember:
    path: str
    size_bytes: int
    mtime_ns: int


@dataclass
class DuplicateGroup:
    digest: str
    size_bytes: int
    members: list[DuplicateMember]

    @property
    def recoverable_bytes(self) -> int:
        return self.size_bytes * max(0, len(self.members) - 1)


@dataclass
class DuplicateReport:
    root: str
    groups: list[DuplicateGroup] = field(default_factory=list)
    candidate_files: int = 0
    hashed_files: int = 0
    protected_skipped: int = 0
    truncated: bool = False
    cancelled: bool = False
    duration: float = 0.0
    errors: list[str] = field(default_factory=list)
    computed_at: float = 0.0
    min_size: int = DEFAULT_MIN_SIZE

    @property
    def recoverable_bytes(self) -> int:
        return sum(g.recoverable_bytes for g in self.groups)


@dataclass
class DupProgress:
    phase: str          # "sizes" | "partial" | "full"
    done: int
    total: int
    current: str = ""


def hash_file(path: str, full: bool = False, token: CancellationToken | None = None) -> str | None:
    """SHA-256 of the whole file, or of (first 64 KiB + last 64 KiB + size) when full=False.
    Returns None on I/O errors or cancellation; never raises for missing/locked files."""
    h = hashlib.sha256()
    try:
        size = os.stat(extended_path(path), follow_symlinks=False).st_size
        if not full:
            h.update(str(size).encode())
        with open(extended_path(path), "rb") as fh:
            if full:
                while True:
                    if token is not None and token.cancelled:
                        return None
                    block = fh.read(CHUNK)
                    if not block:
                        break
                    h.update(block)
            else:
                head = fh.read(PARTIAL)
                h.update(head)
                if size > PARTIAL:
                    fh.seek(max(PARTIAL, size - PARTIAL))
                    h.update(fh.read(PARTIAL))
        return h.hexdigest()
    except OSError:
        return None


def find_duplicates(db: Database, root: str, token: CancellationToken | None = None,
                    min_size: int = DEFAULT_MIN_SIZE, workers: int = DEFAULT_WORKERS,
                    max_candidates: int = DEFAULT_MAX_CANDIDATES,
                    protection=DEFAULT_PROTECTION,
                    on_progress=None) -> DuplicateReport:
    token = token or CancellationToken()
    t0 = time.perf_counter()
    idx = FileIndex(db)
    root_id = idx.root_id(root)
    report = DuplicateReport(root=os.path.abspath(root), min_size=min_size)
    if root_id is None:
        report.duration = time.perf_counter() - t0
        return report

    zones = [re.compile(p) for p in protection]
    conn = db.conn
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS _dup_sizes(size INTEGER PRIMARY KEY)")
    conn.execute("DELETE FROM _dup_sizes")
    conn.execute(
        "INSERT INTO _dup_sizes(size) SELECT size FROM file_nodes WHERE root_id=? AND is_dir=0 "
        "AND deleted_gen IS NULL AND counted=1 AND size>=? GROUP BY size HAVING COUNT(*)>1",
        (root_id, min_size))
    candidate_files = conn.execute(
        "SELECT COUNT(*) FROM file_nodes f JOIN _dup_sizes s ON f.size=s.size WHERE f.root_id=? "
        "AND f.is_dir=0 AND f.deleted_gen IS NULL AND f.counted=1", (root_id,)).fetchone()[0]
    if candidate_files > max_candidates:
        report.truncated = True
        candidate_files = max_candidates
    report.candidate_files = int(candidate_files)

    rows = conn.execute(
        "SELECT f.id,f.parent_id,f.name,f.size,f.mtime_ns FROM file_nodes f "
        "JOIN _dup_sizes s ON f.size=s.size WHERE f.root_id=? AND f.is_dir=0 AND f.deleted_gen "
        "IS NULL AND f.counted=1 ORDER BY f.size DESC, f.id LIMIT ?",
        (root_id, max_candidates)).fetchall()
    if on_progress:
        on_progress(DupProgress("sizes", 0, len(rows)))

    memo: dict = {}
    groups: list[DuplicateGroup] = []
    hashed = 0
    by_size: list[tuple[int, list[tuple[str, int, int]]]] = []
    for row in rows:
        size = int(row[3])
        path = idx.node_path(int(row[0]), memo)
        if any(z.search(path.replace("\\", "/").lower()) for z in zones):
            report.protected_skipped += 1
            continue
        if not by_size or by_size[-1][0] != size:
            by_size.append((size, []))
        by_size[-1][1].append((path, size, int(row[4])))

    def partial_group(items: list[tuple[str, int, int]]) -> list[list[tuple[str, int, int]]]:
        nonlocal hashed
        buckets: dict[str, list[tuple[str, int, int]]] = {}
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futures = {pool.submit(hash_file, p, False, token): item for item in items for p in [item[0]]}
            for fut in futures:
                item = futures[fut]
                h = fut.result()
                hashed += 1
                if token.cancelled:
                    for f in futures:
                        f.cancel()
                    return []
                if h is None:
                    report.errors.append(item[0])
                    continue
                buckets.setdefault(h, []).append(item)
        return [b for b in buckets.values() if len(b) > 1]

    def full_group(items: list[tuple[str, int, int]]) -> list[tuple[str, list[tuple[str, int, int]]]]:
        nonlocal hashed
        buckets: dict[str, list[tuple[str, int, int]]] = {}
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futures = {pool.submit(hash_file, p, True, token): item for item in items for p in [item[0]]}
            for fut in futures:
                item = futures[fut]
                h = fut.result()
                hashed += 1
                if token.cancelled:
                    for f in futures:
                        f.cancel()
                    return []
                if h is None:
                    report.errors.append(item[0])
                    continue
                buckets.setdefault(h, []).append(item)
        return [(h, b) for h, b in buckets.items() if len(b) > 1]

    total = len(rows)
    for size, items in by_size:
        if token.cancelled:
            report.cancelled = True
            break
        if len(items) < 2:
            continue
        for partial_items in partial_group(items):
            if token.cancelled:
                report.cancelled = True
                break
            if on_progress:
                on_progress(DupProgress("full", hashed, total, partial_items[0][0]))
            for digest, members in full_group(partial_items):
                groups.append(DuplicateGroup(digest, size, [
                    DuplicateMember(p, s, m) for p, s, m in sorted(members)]))
        if on_progress:
            on_progress(DupProgress("partial", hashed, total))

    groups.sort(key=lambda g: g.recoverable_bytes, reverse=True)
    report.groups = groups
    report.hashed_files = hashed
    report.duration = time.perf_counter() - t0
    report.computed_at = time.time()
    return report


def save_report(db: Database, root: str, report: DuplicateReport) -> None:
    idx = FileIndex(db)
    root_id = idx.root_id(root)
    if root_id is None:
        return
    with db.conn:
        db.conn.execute("DELETE FROM duplicate_groups WHERE root_id=?", (root_id,))
        db.conn.execute(
            "INSERT INTO duplicate_reports(root_id,computed_at,candidate_files,hashed_files,"
            "duration,truncated,protected_skipped,errors,min_size) VALUES(?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(root_id) DO UPDATE SET computed_at=excluded.computed_at, "
            "candidate_files=excluded.candidate_files, hashed_files=excluded.hashed_files, "
            "duration=excluded.duration, truncated=excluded.truncated, "
            "protected_skipped=excluded.protected_skipped, errors=excluded.errors, "
            "min_size=excluded.min_size",
            (root_id, report.computed_at, report.candidate_files, report.hashed_files,
             report.duration, int(report.truncated), report.protected_skipped,
             len(report.errors), report.min_size))
        for g in report.groups:
            gid = db.conn.execute(
                "INSERT INTO duplicate_groups(root_id,digest,size_bytes,member_count,recoverable_bytes,"
                "computed_at) VALUES(?,?,?,?,?,?)",
                (root_id, g.digest, g.size_bytes, len(g.members), g.recoverable_bytes,
                 report.computed_at)).lastrowid
            db.conn.executemany(
                "INSERT INTO duplicate_members(group_id,path,size_bytes,mtime_ns) VALUES(?,?,?,?)",
                ((gid, m.path, m.size_bytes, m.mtime_ns) for m in g.members))


def load_report(db: Database, root: str) -> tuple[list[DuplicateGroup], float | None]:
    idx = FileIndex(db)
    root_id = idx.root_id(root)
    if root_id is None:
        return [], None
    rows = db.conn.execute(
        "SELECT id,digest,size_bytes,computed_at FROM duplicate_groups WHERE root_id=? "
        "ORDER BY recoverable_bytes DESC", (root_id,)).fetchall()
    groups: list[DuplicateGroup] = []
    computed = None
    for gid, digest, size, at in rows:
        computed = max(computed or 0.0, float(at))
        members = db.conn.execute(
            "SELECT path,size_bytes,mtime_ns FROM duplicate_members WHERE group_id=? ORDER BY path",
            (gid,)).fetchall()
        groups.append(DuplicateGroup(digest, int(size),
                                     [DuplicateMember(m[0], int(m[1]), int(m[2])) for m in members]))
    return groups, computed


def load_report_full(db: Database, root: str) -> DuplicateReport | None:
    """Full report including run metadata; None when this root has never been checked."""
    idx = FileIndex(db)
    root_id = idx.root_id(root)
    if root_id is None:
        return None
    meta = db.conn.execute(
        "SELECT computed_at,candidate_files,hashed_files,duration,truncated,protected_skipped,"
        "errors,min_size FROM duplicate_reports WHERE root_id=?", (root_id,)).fetchone()
    groups, computed = load_report(db, root)
    if meta is None and not groups:
        return None
    report = DuplicateReport(root=os.path.abspath(root), groups=groups)
    if meta:
        report.computed_at, report.candidate_files, report.hashed_files, report.duration, \
            report.truncated, report.protected_skipped, errors, report.min_size = meta
        report.errors = [""] * int(errors)
        report.truncated = bool(report.truncated)
        report.protected_skipped = int(report.protected_skipped)
        report.candidate_files = int(report.candidate_files)
        report.hashed_files = int(report.hashed_files)
        report.duration = float(report.duration)
        report.min_size = int(report.min_size)
    else:
        report.computed_at = computed or 0.0
    return report
