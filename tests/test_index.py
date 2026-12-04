import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clearspace.core.database import Database
from clearspace.core.index import FileIndex
from clearspace.core.scanner import CancellationToken


def write(p: Path, n: int = 0, mtime: int | None = None) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * n)
    if mtime is not None:
        os.utime(p, ns=(mtime, mtime))


class IndexTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "data"
        self.root.mkdir()
        self.db = Database(":memory:")
        self.idx = FileIndex(self.db)
        write(self.root / "a.txt", 10, 1_000_000_000)
        write(self.root / "d1" / "b.txt", 20, 1_000_000_000)
        write(self.root / "d1" / "d2" / "c.txt", 30, 1_000_000_000)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_first_index_matches_scan(self) -> None:
        st = self.idx.index(str(self.root))
        self.assertEqual((st.new_files, st.unchanged_files, st.completed), (3, 0, True))
        self.assertEqual(self.idx.live_totals(str(self.root)), (3, 60))
        self.assertEqual(sorted(self.idx.live_paths(str(self.root)).values()), [10, 20, 30])

    def test_unchanged_rescan_writes_no_file_rows(self) -> None:
        self.idx.index(str(self.root))
        before = self.db.conn.total_changes
        st = self.idx.index(str(self.root))
        self.assertEqual((st.new_files, st.changed_files, st.removed_files, st.unchanged_files),
                         (0, 0, 0, 3))
        self.assertLessEqual(self.db.conn.total_changes - before, 2)  # only the generation row

    def test_detects_new_changed_removed(self) -> None:
        self.idx.index(str(self.root))
        write(self.root / "a.txt", 99, 2_000_000_000)          # changed
        write(self.root / "new.txt", 5, 1_000_000_000)         # new
        (self.root / "d1" / "b.txt").unlink()                  # removed
        st = self.idx.index(str(self.root))
        self.assertEqual((st.new_files, st.changed_files, st.removed_files), (1, 1, 1))
        self.assertEqual(self.idx.live_totals(str(self.root)), (3, 99 + 5 + 30))

    def test_removed_directory_tombstones_whole_subtree(self) -> None:
        self.idx.index(str(self.root))
        import shutil
        shutil.rmtree(self.root / "d1")
        st = self.idx.index(str(self.root))
        self.assertEqual(st.removed_files, 2)
        self.assertEqual(self.idx.live_totals(str(self.root)), (1, 10))

    def test_deleted_then_recreated_is_revived(self) -> None:
        self.idx.index(str(self.root))
        (self.root / "a.txt").unlink()
        self.idx.index(str(self.root))
        write(self.root / "a.txt", 10, 1_000_000_000)
        st = self.idx.index(str(self.root))
        self.assertEqual(st.new_files, 1)
        self.assertEqual(self.idx.live_totals(str(self.root))[0], 3)

    def test_cancelled_scan_does_not_tombstone(self) -> None:
        self.idx.index(str(self.root))
        (self.root / "a.txt").unlink()
        tok = CancellationToken()
        tok.cancel()
        st = self.idx.index(str(self.root), tok)
        self.assertFalse(st.completed)
        self.assertEqual(st.removed_files, 0)
        self.assertEqual(self.idx.live_totals(str(self.root))[0], 3)

    def test_unreadable_directory_keeps_stored_contents(self) -> None:
        self.idx.index(str(self.root))
        real = os.scandir

        def flaky(path):
            if str(path).endswith("d2"):
                raise PermissionError("denied")
            return real(path)
        with mock.patch("os.scandir", side_effect=flaky):
            st = self.idx.index(str(self.root))
        self.assertEqual(st.removed_files, 0)
        self.assertEqual(self.idx.live_totals(str(self.root))[0], 3)

    def test_file_replaced_by_directory(self) -> None:
        self.idx.index(str(self.root))
        (self.root / "a.txt").unlink()
        write(self.root / "a.txt" / "inner.txt", 7, 1_000_000_000)
        st = self.idx.index(str(self.root))
        self.assertEqual(st.removed_files, 1)
        self.assertEqual(self.idx.live_totals(str(self.root)), (3, 20 + 30 + 7))

    @unittest.skipIf(sys.platform == "win32", "POSIX hard-link semantics")
    def test_hard_link_recorded_but_not_double_counted(self) -> None:
        os.link(self.root / "a.txt", self.root / "a_link.txt")
        self.idx.index(str(self.root))
        self.assertEqual(self.idx.live_totals(str(self.root)), (4, 60))  # 4 names, 60 bytes

    def test_history_recorded(self) -> None:
        self.idx.index(str(self.root))
        self.idx.index(str(self.root))
        h = self.idx.history(str(self.root))
        self.assertEqual([(x[1], x[2], x[4]) for x in h], [(1, 3, 0), (1, 0, 3)])


if __name__ == "__main__":
    unittest.main()
