import os
import sys
import tempfile
import unittest
from pathlib import Path

from clearspace.core.scanner import CancellationToken, scan


def write(p: Path, n: int = 0) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * n)


class ScannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_sizes_and_counts_roll_up(self) -> None:
        write(self.root / "a" / "f1.txt", 100)
        write(self.root / "a" / "b" / "f2.mp4", 1000)
        write(self.root / "empty.bin", 0)
        r = scan(str(self.root))
        self.assertEqual((r.files, r.logical_bytes), (3, 1100))
        self.assertEqual(r.dirs, 3)  # root + a + a/b
        a = r.dir_stats[str(self.root / "a")]
        self.assertEqual((a.size, a.files, a.dirs), (1100, 2, 1))
        self.assertEqual(r.dir_stats[str(self.root)].size, 1100)
        self.assertEqual(r.category_bytes["Videos"], 1000)

    def test_largest_files_sorted_and_bounded(self) -> None:
        for i in range(10):
            write(self.root / f"f{i}.dat", i * 10)
        r = scan(str(self.root), top_n=3)
        self.assertEqual([s for s, _ in r.largest_files], [90, 80, 70])

    def test_unicode_and_long_names(self) -> None:
        write(self.root / "résumé_日本語_😀.txt", 5)
        deep = self.root
        for _ in range(12):
            deep = deep / ("d" * 30)
        write(deep / "deep.txt", 7)  # ~400-char path
        r = scan(str(self.root))
        self.assertEqual(r.logical_bytes, 12)
        self.assertEqual(r.errors, [])

    @unittest.skipIf(sys.platform == "win32", "symlink creation needs privileges on Windows")
    def test_symlinks_not_followed_and_cycles_safe(self) -> None:
        write(self.root / "real" / "f.txt", 50)
        os.symlink(self.root / "real", self.root / "link_dir")
        os.symlink(self.root, self.root / "real" / "loop")  # cycle
        os.symlink(self.root / "real" / "f.txt", self.root / "link_file")
        r = scan(str(self.root))
        self.assertEqual((r.files, r.logical_bytes), (1, 50))
        self.assertEqual(r.links_skipped, 3)

    @unittest.skipIf(sys.platform == "win32", "uses os.link semantics checked on POSIX")
    def test_hard_links_counted_once(self) -> None:
        write(self.root / "orig.bin", 500)
        os.link(self.root / "orig.bin", self.root / "hard.bin")
        r = scan(str(self.root))
        self.assertEqual((r.files, r.logical_bytes), (1, 500))
        self.assertEqual(r.hardlink_duplicates_skipped, 1)

    @unittest.skipIf(sys.platform == "win32" or os.geteuid() == 0,
                     "chmod cannot block root / Windows ACLs differ")
    def test_permission_denied_is_reported_not_fatal(self) -> None:
        write(self.root / "ok.txt", 10)
        locked = self.root / "locked"
        write(locked / "secret.txt", 99)
        locked.chmod(0)
        try:
            r = scan(str(self.root))
        finally:
            locked.chmod(0o755)
        self.assertEqual(r.logical_bytes, 10)
        self.assertEqual([e.kind for e in r.errors], ["permission"])

    def test_nonexistent_root_reports_error(self) -> None:
        r = scan(str(self.root / "nope"))
        self.assertEqual(len(r.errors), 1)
        self.assertEqual(r.files, 0)

    def test_cancellation_stops_early(self) -> None:
        for i in range(50):
            write(self.root / f"d{i}" / "f.txt", 1)
        tok = CancellationToken()
        tok.cancel()
        r = scan(str(self.root), tok)
        self.assertTrue(r.cancelled)
        self.assertLess(r.files, 50)

    def test_progress_callback_final_report(self) -> None:
        write(self.root / "f.txt", 3)
        seen = []
        scan(str(self.root), on_progress=seen.append)
        self.assertEqual(seen[-1].files, 1)


if __name__ == "__main__":
    unittest.main()
