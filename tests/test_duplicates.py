import os
import tempfile
import unittest
from pathlib import Path

from clearspace.core.database import Database
from clearspace.core.duplicates import (
    find_duplicates,
    load_report,
    save_report,
)
from clearspace.core.index import FileIndex
from clearspace.core.scanner import CancellationToken


def write(p: Path, data: bytes) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


class DuplicateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "c"
        self.root.mkdir()
        self.db = Database(":memory:")
        self.idx = FileIndex(self.db)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_dup(self, **kw):
        self.idx.index(str(self.root))
        return find_duplicates(self.db, str(self.root), workers=2, **kw)

    def test_identical_content_different_names_is_one_group(self) -> None:
        payload = b"same-content" * 1000
        write(self.root / "a/photo.jpg", payload)
        write(self.root / "b/photo-copy.jpg", payload)
        write(self.root / "c/other.jpg", b"different" * 1200)
        r = self.run_dup(min_size=1)
        self.assertEqual(len(r.groups), 1)
        self.assertEqual(r.groups[0].size_bytes, len(payload))
        self.assertEqual(len(r.groups[0].members), 2)
        self.assertEqual(r.recoverable_bytes, len(payload))

    def test_same_size_different_content_is_not_a_group(self) -> None:
        write(self.root / "a.bin", b"a" * 5000)
        write(self.root / "b.bin", b"b" * 5000)
        self.assertEqual(self.run_dup(min_size=1).groups, [])

    def test_min_size_filters_small_files(self) -> None:
        write(self.root / "a.txt", b"x" * 10)
        write(self.root / "b.txt", b"x" * 10)
        self.assertEqual(self.run_dup(min_size=100).groups, [])

    def test_protected_zone_members_are_excluded(self) -> None:
        payload = b"p" * 2048
        write(self.root / "Users/me/a.bin", payload)
        write(self.root / "Program Files/App/a.bin", payload)
        r = self.run_dup(min_size=1, protection=(r"/program files(/|$)",))
        self.assertEqual(r.groups, [])
        self.assertEqual(r.protected_skipped, 1)

    @unittest.skipIf(os.name == "nt", "POSIX hard-link semantics")
    def test_hard_links_are_not_reported_as_recoverable(self) -> None:
        write(self.root / "a.bin", b"h" * 4096)
        os.link(self.root / "a.bin", self.root / "b.bin")
        self.assertEqual(self.run_dup(min_size=1).groups, [])

    def test_cancellation_returns_no_verified_groups(self) -> None:
        write(self.root / "a.bin", b"z" * 4096)
        write(self.root / "b.bin", b"z" * 4096)
        self.idx.index(str(self.root))
        token = CancellationToken()
        token.cancel()
        r = find_duplicates(self.db, str(self.root), token, min_size=1, workers=2)
        self.assertTrue(r.cancelled)
        self.assertEqual(r.groups, [])

    def test_persistence_roundtrip(self) -> None:
        write(self.root / "a/x.bin", b"q" * 3000)
        write(self.root / "b/y.bin", b"q" * 3000)
        report = self.run_dup(min_size=1)
        save_report(self.db, str(self.root), report)
        groups, computed = load_report(self.db, str(self.root))
        self.assertEqual(computed, report.computed_at)
        self.assertEqual([(g.digest, g.size_bytes, [m.path for m in g.members]) for g in groups],
                         [(g.digest, g.size_bytes, sorted(m.path for m in g.members))
                          for g in report.groups])
        save_report(self.db, str(self.root), r2 := find_duplicates(self.db, str(self.root),
                                                                  min_size=1, workers=2))
        self.assertEqual(len(load_report(self.db, str(self.root))[0]), len(r2.groups))

    def test_unindexed_root_is_empty(self) -> None:
        report = find_duplicates(self.db, str(self.root))
        self.assertEqual((report.groups, report.candidate_files), ([], 0))


if __name__ == "__main__":
    unittest.main()
