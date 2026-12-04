"""Windows-only tests (skipped elsewhere). These exercise the behaviours I could not run
when writing the scanner: junctions, NTFS hard links, long paths, ACL-denied folders and
allocated size."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from clearspace.core import winfs
from clearspace.core.scanner import extended_path, scan


def write(p: Path, n: int = 0) -> None:
    os.makedirs(extended_path(str(p.parent)), exist_ok=True)
    with open(extended_path(str(p)), "wb") as f:
        f.write(b"x" * n)


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class WindowsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())

    def tearDown(self) -> None:
        shutil.rmtree(extended_path(str(self.root)), ignore_errors=True)

    def test_junction_not_followed(self) -> None:
        write(self.root / "real" / "f.txt", 50)
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(self.root / "jct"),
                            str(self.root / "real")], check=False, capture_output=True)
        if r.returncode:
            self.skipTest("could not create junction")
        res = scan(str(self.root))
        self.assertEqual((res.files, res.logical_bytes), (1, 50))
        self.assertGreaterEqual(res.links_skipped, 1)

    def test_hard_links_counted_once_for_large_files(self) -> None:
        write(self.root / "a.bin", 200_000)
        os.link(self.root / "a.bin", self.root / "b.bin")
        res = scan(str(self.root))
        self.assertEqual((res.files, res.logical_bytes), (1, 200_000))
        self.assertEqual(res.hardlink_duplicates_skipped, 1)

    def test_small_hard_links_need_threshold_zero(self) -> None:
        write(self.root / "a.bin", 10)
        os.link(self.root / "a.bin", self.root / "b.bin")
        self.assertEqual(scan(str(self.root)).files, 2)                      # documented limitation
        self.assertEqual(scan(str(self.root), hardlink_min_size=0).files, 1)

    def test_long_paths(self) -> None:
        deep = self.root
        while len(str(deep)) < 320:
            deep = deep / ("d" * 50)
        write(deep / "deep.txt", 5)
        res = scan(str(self.root))
        self.assertEqual((res.files, res.logical_bytes), (1, 5))
        self.assertEqual(res.errors, [])

    def test_access_denied_folder_reported(self) -> None:
        user = os.environ.get("USERNAME", "")
        write(self.root / "ok.txt", 10)
        locked = self.root / "locked"
        write(locked / "s.txt", 9)
        r = subprocess.run(["icacls", str(locked), "/deny", f"{user}:(OI)(CI)(RX)"], check=False, capture_output=True)
        if r.returncode:
            self.skipTest("could not set deny ACL")
        try:
            res = scan(str(self.root))
        finally:
            subprocess.run(["icacls", str(locked), "/remove:d", user], check=False, capture_output=True)
        self.assertEqual(res.logical_bytes, 10)
        self.assertEqual([e.kind for e in res.errors], ["permission"])

    def test_allocated_size_is_cluster_rounded(self) -> None:
        cluster = winfs.cluster_size(str(self.root))
        self.assertIsNotNone(cluster)
        self.assertEqual(cluster & (cluster - 1), 0)  # power of two
        write(self.root / "f.bin", 10_000)
        res = scan(str(self.root))
        self.assertEqual(res.allocated_bytes, winfs.round_up(10_000, cluster))
        self.assertGreaterEqual(res.allocated_bytes, res.logical_bytes)


if __name__ == "__main__":
    unittest.main()
