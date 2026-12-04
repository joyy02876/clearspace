"""SQLite persistence (WAL, versioned migrations, batched writes).

Phase 1 stores per-directory aggregates, top-N files, category totals and scan errors.
Individual files are intentionally NOT stored yet: 1M file rows would dominate scan time
and DB size, and Phase 1 does not need them. A files table arrives with Phase 2/3.
The DB is never the source of truth about whether a file exists.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from .scanner import ScanResult

MIGRATIONS: list[str] = [
    """
    CREATE TABLE scans(
        id INTEGER PRIMARY KEY, root TEXT NOT NULL, started_at REAL NOT NULL,
        duration REAL NOT NULL, cancelled INTEGER NOT NULL,
        files INTEGER NOT NULL, dirs INTEGER NOT NULL,
        logical_bytes INTEGER NOT NULL, allocated_bytes INTEGER,
        hidden_files INTEGER NOT NULL, links_skipped INTEGER NOT NULL,
        error_count INTEGER NOT NULL);
    CREATE TABLE directories(
        scan_id INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
        path TEXT NOT NULL, parent TEXT, size INTEGER NOT NULL,
        files INTEGER NOT NULL, dirs INTEGER NOT NULL);
    CREATE INDEX idx_dir_parent ON directories(scan_id, parent, size DESC);
    CREATE TABLE largest_files(
        scan_id INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
        path TEXT NOT NULL, size INTEGER NOT NULL);
    CREATE INDEX idx_lf ON largest_files(scan_id, size DESC);
    CREATE TABLE category_stats(
        scan_id INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
        category TEXT NOT NULL, bytes INTEGER NOT NULL, files INTEGER NOT NULL);
    CREATE TABLE scan_errors(
        scan_id INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
        path TEXT NOT NULL, kind TEXT NOT NULL, message TEXT NOT NULL);
    CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """,
    # Migration 2 (stage 1): persistent file index. Additive only; Phase 1 tables untouched.
    """
    CREATE TABLE file_nodes(
        id INTEGER PRIMARY KEY, root_id INTEGER, parent_id INTEGER REFERENCES file_nodes(id),
        name TEXT NOT NULL, is_dir INTEGER NOT NULL, size INTEGER NOT NULL DEFAULT 0,
        allocated INTEGER, mtime_ns INTEGER NOT NULL DEFAULT 0, attrs INTEGER NOT NULL DEFAULT 0,
        counted INTEGER NOT NULL DEFAULT 1, first_gen INTEGER NOT NULL,
        changed_gen INTEGER NOT NULL, deleted_gen INTEGER);
    CREATE UNIQUE INDEX idx_nodes_parent_name ON file_nodes(parent_id, name) WHERE parent_id IS NOT NULL;
    CREATE INDEX idx_nodes_root ON file_nodes(root_id, deleted_gen);
    CREATE TABLE index_generations(
        id INTEGER PRIMARY KEY, root_id INTEGER NOT NULL, started_at REAL NOT NULL,
        finished_at REAL, completed INTEGER NOT NULL DEFAULT 0, new_files INTEGER,
        changed_files INTEGER, unchanged_files INTEGER, removed_files INTEGER);
    """,
    # Migration 3 (stage 2): persisted recommendations (advisory only; nothing is ever acted on).
    """
    CREATE TABLE recommendations(
        id INTEGER PRIMARY KEY, root_id INTEGER NOT NULL, path TEXT NOT NULL, kind TEXT NOT NULL,
        size_bytes INTEGER NOT NULL, allocated_bytes INTEGER, file_count INTEGER NOT NULL,
        classification TEXT NOT NULL, confidence REAL NOT NULL, rule_id TEXT NOT NULL,
        title TEXT NOT NULL, explanation TEXT NOT NULL, risks TEXT NOT NULL, action TEXT NOT NULL,
        evidence TEXT NOT NULL, created_at REAL NOT NULL);
    CREATE INDEX idx_rec_root ON recommendations(root_id, classification, size_bytes DESC);
    """,
    # Migration 4 (stage 3): duplicate reports and index support.
    """
    CREATE INDEX idx_nodes_parent_deleted ON file_nodes(parent_id, deleted_gen);
    CREATE TABLE duplicate_groups(
        id INTEGER PRIMARY KEY, root_id INTEGER NOT NULL, digest TEXT NOT NULL,
        size_bytes INTEGER NOT NULL, member_count INTEGER NOT NULL,
        recoverable_bytes INTEGER NOT NULL, computed_at REAL NOT NULL);
    CREATE TABLE duplicate_members(
        id INTEGER PRIMARY KEY, group_id INTEGER NOT NULL REFERENCES duplicate_groups(id) ON DELETE CASCADE,
        path TEXT NOT NULL, size_bytes INTEGER NOT NULL, mtime_ns INTEGER NOT NULL);
    CREATE INDEX idx_dup_groups ON duplicate_groups(root_id, recoverable_bytes DESC);
    CREATE INDEX idx_dup_members ON duplicate_members(group_id);
    """,
    # Migration 5: remember that a duplicate check ran even when it found nothing.
    """
    CREATE TABLE duplicate_reports(
        root_id INTEGER PRIMARY KEY, computed_at REAL NOT NULL, candidate_files INTEGER NOT NULL,
        hashed_files INTEGER NOT NULL, duration REAL NOT NULL, truncated INTEGER NOT NULL,
        protected_skipped INTEGER NOT NULL, errors INTEGER NOT NULL,
        min_size INTEGER NOT NULL DEFAULT 0);
    """,
]
BATCH = 5000


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self.conn = sqlite3.connect(self.path)
        self.conn.execute("PRAGMA foreign_keys=ON")
        if self.path != ":memory:":
            # Only switch modes when needed. Re-issuing journal_mode=WAL on a second
            # connection can wait on a read lock held by the UI connection.
            mode = self.conn.execute("PRAGMA journal_mode").fetchone()[0]
            if str(mode).lower() != "wal":
                self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self._migrate()

    def _migrate(self) -> None:
        ver = self.conn.execute("PRAGMA user_version").fetchone()[0]
        for i in range(ver, len(MIGRATIONS)):
            with self.conn:  # one transaction per migration
                for stmt in MIGRATIONS[i].split(";"):
                    if stmt.strip():
                        self.conn.execute(stmt)
                self.conn.execute(f"PRAGMA user_version={i + 1}")

    def integrity_ok(self) -> bool:
        return self.conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    def save_scan(self, r: ScanResult) -> int:
        import os
        with self.conn:  # single transaction: a crash never leaves a half-saved scan
            cur = self.conn.execute(
                "INSERT INTO scans(root,started_at,duration,cancelled,files,dirs,logical_bytes,"
                "allocated_bytes,hidden_files,links_skipped,error_count) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (r.root, r.started_at, r.duration, int(r.cancelled), r.files, r.dirs,
                 r.logical_bytes, r.allocated_bytes, r.hidden_files, r.links_skipped, len(r.errors)))
            sid = cur.lastrowid
            rows = ((sid, p, None if p == r.root else os.path.dirname(p), s.size, s.files, s.dirs)
                    for p, s in r.dir_stats.items())
            self._batched("INSERT INTO directories VALUES(?,?,?,?,?,?)", rows)
            self.conn.executemany("INSERT INTO largest_files VALUES(?,?,?)",
                                  ((sid, p, s) for s, p in r.largest_files))
            self.conn.executemany("INSERT INTO category_stats VALUES(?,?,?,?)",
                                  ((sid, c, b, r.category_files[c]) for c, b in r.category_bytes.items()))
            self.conn.executemany("INSERT INTO scan_errors VALUES(?,?,?,?)",
                                  ((sid, e.path, e.kind, e.message) for e in r.errors))
        return int(sid)

    def _batched(self, sql: str, rows) -> None:
        batch: list = []
        for row in rows:
            batch.append(row)
            if len(batch) >= BATCH:
                self.conn.executemany(sql, batch)
                batch.clear()
        if batch:
            self.conn.executemany(sql, batch)

    def list_scans(self) -> list[sqlite3.Row]:
        self.conn.row_factory = sqlite3.Row
        return self.conn.execute("SELECT * FROM scans ORDER BY started_at DESC").fetchall()

    def latest_scan_id(self, root: str | None = None) -> int | None:
        q, a = "SELECT id FROM scans", ()
        if root:
            q, a = q + " WHERE root=?", (root,)
        row = self.conn.execute(q + " ORDER BY started_at DESC LIMIT 1", a).fetchone()
        return row[0] if row else None

    def child_dirs(self, scan_id: int, parent: str, limit: int = 200) -> list[tuple]:
        return self.conn.execute(
            "SELECT path,size,files,dirs FROM directories WHERE scan_id=? AND parent=? "
            "ORDER BY size DESC LIMIT ?", (scan_id, parent, limit)).fetchall()

    def largest_files(self, scan_id: int, limit: int = 100) -> list[tuple]:
        return self.conn.execute("SELECT path,size FROM largest_files WHERE scan_id=? "
                                 "ORDER BY size DESC LIMIT ?", (scan_id, limit)).fetchall()

    def categories(self, scan_id: int) -> list[tuple]:
        return self.conn.execute("SELECT category,bytes,files FROM category_stats WHERE scan_id=? "
                                 "ORDER BY bytes DESC", (scan_id,)).fetchall()

    def errors(self, scan_id: int) -> list[tuple]:
        return self.conn.execute("SELECT path,kind,message FROM scan_errors WHERE scan_id=?",
                                 (scan_id,)).fetchall()

    def delete_scan(self, scan_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM scans WHERE id=?", (scan_id,))

    # ---------------------------------------------------------------- settings
    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.conn:
            self.conn.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                              "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    # ------------------------------------------------------------ maintenance
    def drop_index_data(self, root_id: int) -> None:
        """Forget the file index, recommendations and duplicate report for one root.
        User files are never touched. The next scan rebuilds from scratch."""
        with self.conn:
            self.conn.execute("DELETE FROM duplicate_groups WHERE root_id=?", (root_id,))
            self.conn.execute("DELETE FROM recommendations WHERE root_id=?", (root_id,))
            self.conn.execute("DELETE FROM index_generations WHERE root_id=?", (root_id,))
            self.conn.execute("DELETE FROM file_nodes WHERE root_id=?", (root_id,))

    def close(self) -> None:
        self.conn.close()
