"""Persistent, incremental file index.

How incremental scanning works
- The scanner hands us each fully-listed directory. We diff it against the stored children of
  that directory (parent_id lookup, O(entries in directory) memory).
- Unchanged files (same size + mtime_ns) cause ZERO database writes.
- New / changed / revived files are inserted or updated; every change stamps `changed_gen`,
  which later stages use to decide what must be re-analyzed.
- Removed entries are tombstoned (deleted_gen), never purged, so history survives.

Safety rules (never invent deletions)
- A directory's missing children are tombstoned ONLY if its listing was complete.
- Unreadable directories produce no callback, so their stored contents are left untouched.
- A cancelled scan simply stops; directories not yet visited are untouched.

Known limitations (stage 1)
- Identity is (parent, name): a rename/move appears as remove + add. NTFS file-ID based
  rename tracking is planned for stage 1b.
- mtime is a change hint, not proof of identical content; hashing and re-validation before any
  destructive action are separate, later responsibilities.
"""
from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass

from .database import Database
from .scanner import CancellationToken, Progress, ScanResult, scan

COMMIT_EVERY = 500  # directories


@dataclass
class IndexStats:
    generation: int
    new_files: int = 0
    changed_files: int = 0
    unchanged_files: int = 0
    removed_files: int = 0
    completed: bool = False
    scan: ScanResult | None = None


class FileIndex:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.conn = db.conn

    # ---------------------------------------------------------------- indexing
    def index(self, root: str, token: CancellationToken | None = None,
              on_progress: Callable[[Progress], None] | None = None, **scan_kwargs) -> IndexStats:
        root = os.path.abspath(root)
        conn = self.conn
        root_id = self._ensure_root(root)
        gen = conn.execute("INSERT INTO index_generations(root_id,started_at) VALUES(?,?)",
                           (root_id, time.time())).lastrowid
        conn.commit()
        st = IndexStats(generation=int(gen))
        dir_ids = {root: root_id}
        since_commit = 0

        def handle(path: str, files: list, subdirs: list[str], complete: bool) -> None:
            nonlocal since_commit
            node_id = dir_ids.pop(path)
            existing = {r[1]: r for r in conn.execute(
                "SELECT id,name,is_dir,size,mtime_ns,counted,deleted_gen FROM file_nodes "
                "WHERE parent_id=?", (node_id,))}
            seen: set[str] = set()
            inserts: list[tuple] = []
            for name, size, alloc, mtime, attrs, counted in files:
                seen.add(name)
                row = existing.get(name)
                if row is None:
                    inserts.append((root_id, node_id, name, 0, size, alloc, mtime, attrs,
                                    int(counted), gen, gen))
                    st.new_files += 1
                    continue
                rid, _n, was_dir, osize, omtime, ocounted, deleted = row
                if was_dir and deleted is None:
                    self._tombstone_subtree(rid, gen, st)
                if deleted is None and not was_dir and osize == size and omtime == mtime \
                        and ocounted == int(counted):
                    st.unchanged_files += 1
                    continue
                conn.execute("UPDATE file_nodes SET is_dir=0,size=?,allocated=?,mtime_ns=?,attrs=?,"
                             "counted=?,changed_gen=?,deleted_gen=NULL WHERE id=?",
                             (size, alloc, mtime, attrs, int(counted), gen, rid))
                if deleted is not None:
                    st.new_files += 1
                else:
                    st.changed_files += 1
            if inserts:
                conn.executemany("INSERT INTO file_nodes(root_id,parent_id,name,is_dir,size,allocated,"
                                 "mtime_ns,attrs,counted,first_gen,changed_gen) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                                 inserts)
            for name in subdirs:
                seen.add(name)
                row = existing.get(name)
                if row is None:
                    cid = conn.execute("INSERT INTO file_nodes(root_id,parent_id,name,is_dir,first_gen,"
                                       "changed_gen) VALUES(?,?,?,1,?,?)",
                                       (root_id, node_id, name, gen, gen)).lastrowid
                else:
                    cid = row[0]
                    if not row[2] or row[6] is not None:  # was a file, or tombstoned
                        if not row[2] and row[6] is None:
                            st.removed_files += 1
                        conn.execute("UPDATE file_nodes SET is_dir=1,size=0,allocated=NULL,counted=1,"
                                     "changed_gen=?,deleted_gen=NULL WHERE id=?", (gen, cid))
                dir_ids[os.path.join(path, name)] = int(cid)
            if complete:  # only trust "missing" when the listing was complete
                for name, row in existing.items():
                    if name in seen or row[6] is not None:
                        continue
                    if row[2]:
                        self._tombstone_subtree(row[0], gen, st)
                    else:
                        st.removed_files += 1
                    conn.execute("UPDATE file_nodes SET deleted_gen=? WHERE id=?", (gen, row[0]))
            since_commit += 1
            if since_commit >= COMMIT_EVERY:
                conn.commit()
                since_commit = 0

        res = scan(root, token, on_progress, on_directory=handle, **scan_kwargs)
        st.scan, st.completed = res, not res.cancelled
        conn.execute("UPDATE index_generations SET finished_at=?,completed=?,new_files=?,changed_files=?,"
                     "unchanged_files=?,removed_files=? WHERE id=?",
                     (time.time(), int(st.completed), st.new_files, st.changed_files,
                      st.unchanged_files, st.removed_files, gen))
        conn.commit()
        return st

    def _ensure_root(self, root: str) -> int:
        row = self.conn.execute("SELECT id FROM file_nodes WHERE parent_id IS NULL AND name=?",
                                (root,)).fetchone()
        if row:
            return int(row[0])
        gen_placeholder = 0
        rid = self.conn.execute("INSERT INTO file_nodes(parent_id,name,is_dir,first_gen,changed_gen) "
                                "VALUES(NULL,?,1,?,?)", (root, gen_placeholder, gen_placeholder)).lastrowid
        self.conn.execute("UPDATE file_nodes SET root_id=? WHERE id=?", (rid, rid))
        return int(rid)

    def _tombstone_subtree(self, node_id: int, gen: int, st: IndexStats) -> None:
        cte = ("WITH RECURSIVE sub(id) AS (SELECT id FROM file_nodes WHERE parent_id=? "
               "UNION ALL SELECT n.id FROM file_nodes n JOIN sub ON n.parent_id=sub.id) ")
        st.removed_files += self.conn.execute(
            cte + "SELECT COUNT(*) FROM file_nodes WHERE id IN (SELECT id FROM sub) "
                  "AND is_dir=0 AND deleted_gen IS NULL", (node_id,)).fetchone()[0]
        self.conn.execute(cte + "UPDATE file_nodes SET deleted_gen=? WHERE id IN (SELECT id FROM sub) "
                                "AND deleted_gen IS NULL", (node_id, gen))

    # ----------------------------------------------------------------- queries
    def live_totals(self, root: str) -> tuple[int, int]:
        """(live file count, logical bytes counting each hard-linked inode once)."""
        row = self.conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(CASE WHEN counted=1 THEN size END),0) FROM file_nodes "
            "WHERE root_id=(SELECT id FROM file_nodes WHERE parent_id IS NULL AND name=?) "
            "AND is_dir=0 AND deleted_gen IS NULL", (os.path.abspath(root),)).fetchone()
        return int(row[0]), int(row[1])

    def live_paths(self, root: str) -> dict[str, int]:
        """path -> size for all live files. O(n) memory: for tests/tools, not for the UI."""
        root = os.path.abspath(root)
        rows = self.conn.execute(
            "SELECT id,parent_id,name,is_dir,size FROM file_nodes WHERE deleted_gen IS NULL AND "
            "root_id=(SELECT id FROM file_nodes WHERE parent_id IS NULL AND name=?)", (root,)).fetchall()
        names = {r[0]: (r[1], r[2]) for r in rows}

        def full(i: int) -> str:
            parent, name = names[i]
            return root if parent is None else os.path.join(full(parent), name)
        return {full(r[0]): r[4] for r in rows if not r[3]}

    def root_id(self, root: str) -> int | None:
        row = self.conn.execute("SELECT id FROM file_nodes WHERE parent_id IS NULL AND name=?",
                                (os.path.abspath(root),)).fetchone()
        return int(row[0]) if row else None

    def find_dirs(self, root_id: int, names: set[str]) -> list[tuple[int, int, str]]:
        """Live directories whose lowercase name is in `names`: (id, parent_id, name)."""
        marks = ",".join("?" * len(names))
        return self.conn.execute(
            f"SELECT id,parent_id,name FROM file_nodes WHERE root_id=? AND is_dir=1 AND "
            f"deleted_gen IS NULL AND lower(name) IN ({marks})", (root_id, *sorted(names))).fetchall()

    def node_path(self, node_id: int, memo: dict | None = None) -> str:
        memo = {} if memo is None else memo
        parts: list[str] = []
        cur: int | None = node_id
        while cur is not None:
            if cur not in memo:
                memo[cur] = self.conn.execute("SELECT parent_id,name FROM file_nodes WHERE id=?",
                                              (cur,)).fetchone()
            parent, name = memo[cur]
            parts.append(name)
            cur = parent
        return os.path.join(parts[-1], *reversed(parts[:-1]))  # last part is the absolute root

    def subtree_stats(self, node_id: int) -> tuple[int, int, int | None]:
        """(live file count, logical bytes counting hard links once, allocated bytes or None)."""
        row = self.conn.execute(
            "WITH RECURSIVE sub(id) AS (SELECT ? UNION ALL SELECT n.id FROM file_nodes n "
            "JOIN sub ON n.parent_id=sub.id WHERE n.deleted_gen IS NULL) "
            "SELECT COUNT(*), COALESCE(SUM(CASE WHEN counted=1 THEN size END),0), "
            "SUM(CASE WHEN counted=1 THEN allocated END) FROM file_nodes "
            "WHERE id IN (SELECT id FROM sub) AND is_dir=0", (node_id,)).fetchone()
        return int(row[0]), int(row[1]), (int(row[2]) if row[2] is not None else None)

    def has_child(self, parent_id: int, lower_names: tuple[str, ...]) -> bool:
        marks = ",".join("?" * len(lower_names))
        return self.conn.execute(
            f"SELECT 1 FROM file_nodes WHERE parent_id=? AND deleted_gen IS NULL AND "
            f"lower(name) IN ({marks}) LIMIT 1", (parent_id, *lower_names)).fetchone() is not None

    def files_with_extensions(self, root_id: int, exts: tuple[str, ...], min_size: int) -> list[tuple]:
        """Live counted files by extension: (id, parent_id, name, size, mtime_ns)."""
        cond = " OR ".join("lower(name) LIKE ?" for _ in exts)
        return self.conn.execute(
            f"SELECT id,parent_id,name,size,mtime_ns FROM file_nodes WHERE root_id=? AND is_dir=0 "
            f"AND deleted_gen IS NULL AND counted=1 AND size>=? AND ({cond})",
            (root_id, min_size, *[f"%.{e}" for e in exts])).fetchall()

    def history(self, root: str) -> list[tuple]:
        return self.conn.execute(
            "SELECT id,completed,new_files,changed_files,unchanged_files,removed_files FROM "
            "index_generations WHERE root_id=(SELECT id FROM file_nodes WHERE parent_id IS NULL "
            "AND name=?) ORDER BY id", (os.path.abspath(root),)).fetchall()

    def node_at_path(self, root: str, path: str) -> tuple[int, bool] | None:
        """(node_id, is_dir) for a live path inside an indexed root, or None."""
        root = os.path.abspath(root)
        target = os.path.abspath(path)
        try:
            rel = os.path.relpath(target, root)
        except ValueError:
            return None
        if rel.startswith(".."):
            return None
        node = self.root_id(root)
        if node is None:
            return None
        if rel == ".":
            return node, True
        for part in rel.split(os.sep):
            row = self.conn.execute(
                "SELECT id,is_dir FROM file_nodes WHERE parent_id=? AND lower(name)=lower(?) "
                "AND deleted_gen IS NULL LIMIT 1", (node, part)).fetchone()
            if row is None:
                return None
            node = int(row[0])
        return node, bool(row[1])

    def node_info(self, node_id: int) -> tuple[int | None, str, bool] | None:
        """(parent_id, name, is_dir) for a live node, or None."""
        row = self.conn.execute("SELECT parent_id,name,is_dir FROM file_nodes WHERE id=? AND "
                                "deleted_gen IS NULL", (node_id,)).fetchone()
        return (row[0], row[1], bool(row[2])) if row else None

    def children_totals(self, node_id: int, limit: int = 500) -> list[tuple]:
        """Direct children with their whole-subtree totals, biggest first.
        Returns (id, name, is_dir, bytes, files). Hard-linked data is counted once."""
        rows = self.conn.execute(
            "WITH RECURSIVE sub(ancestor,id,size,is_dir) AS ("
            "  SELECT id,id,CASE WHEN is_dir=0 AND counted=1 THEN size ELSE 0 END,is_dir "
            "  FROM file_nodes WHERE parent_id=? AND deleted_gen IS NULL "
            "  UNION ALL "
            "  SELECT s.ancestor,n.id,CASE WHEN n.is_dir=0 AND n.counted=1 THEN n.size ELSE 0 END,n.is_dir "
            "  FROM file_nodes n JOIN sub s ON n.parent_id=s.id WHERE n.deleted_gen IS NULL) "
            "SELECT c.id,c.name,c.is_dir,COALESCE(SUM(s.size),0),"
            "COALESCE(SUM(CASE WHEN s.is_dir=0 THEN 1 ELSE 0 END),0) "
            "FROM file_nodes c LEFT JOIN sub s ON s.ancestor=c.id "
            "WHERE c.parent_id=? AND c.deleted_gen IS NULL "
            "GROUP BY c.id ORDER BY 4 DESC LIMIT ?", (node_id, node_id, limit)).fetchall()
        return [(int(r[0]), r[1], bool(r[2]), int(r[3]), int(r[4])) for r in rows]

    def node_size(self, node_id: int) -> tuple[int, int, int | None]:
        return self.subtree_stats(node_id)

    def largest_files_under(self, node_id: int, limit: int = 100) -> list[tuple]:
        """Biggest counted files anywhere below a node: (path, size), biggest first."""
        rows = self.conn.execute(
            "WITH RECURSIVE sub(id) AS (SELECT ? UNION ALL SELECT n.id FROM file_nodes n "
            "JOIN sub ON n.parent_id=sub.id WHERE n.deleted_gen IS NULL) "
            "SELECT id,size FROM file_nodes WHERE id IN (SELECT id FROM sub) AND is_dir=0 "
            "AND counted=1 AND deleted_gen IS NULL ORDER BY size DESC LIMIT ?",
            (node_id, limit)).fetchall()
        memo: dict = {}
        return [(self.node_path(int(r[0]), memo), int(r[1])) for r in rows]

    def all_roots(self) -> list[str]:
        return [r[0] for r in self.conn.execute(
            "SELECT name FROM file_nodes WHERE parent_id IS NULL ORDER BY name").fetchall()]

    def last_generation(self, root: str) -> tuple | None:
        """(id, finished_at, completed, new, changed, unchanged, removed) or None."""
        return self.conn.execute(
            "SELECT id,finished_at,completed,new_files,changed_files,unchanged_files,removed_files "
            "FROM index_generations WHERE root_id=? ORDER BY id DESC LIMIT 1",
            (self.root_id(root),)).fetchone()
