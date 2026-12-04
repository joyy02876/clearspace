import os
import tempfile
import unittest
from pathlib import Path

from clearspace.core.database import Database
from clearspace.core.index import FileIndex


def write(p: Path, n: int) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * n)


class DrillTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "c"
        write(self.root / "Users/me/a.txt", 100)
        write(self.root / "Users/me/Videos/v.mp4", 900)
        write(self.root / "Program Files/App/app.exe", 500)
        self.db = Database(":memory:")
        self.idx = FileIndex(self.db)
        self.idx.index(str(self.root))
        self.root_id = self.idx.root_id(str(self.root))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_children_totals_are_aggregated(self) -> None:
        children = {name: (is_dir, size, files)
                    for _id, name, is_dir, size, files in self.idx.children_totals(self.root_id)}
        self.assertEqual(children["Users"], (True, 1000, 2))
        self.assertEqual(children["Program Files"], (True, 500, 1))

    def test_drill_into_user_directory(self) -> None:
        users = next(c for c in self.idx.children_totals(self.root_id) if c[1] == "Users")
        kids = {c[1]: (c[2], c[3]) for c in self.idx.children_totals(users[0])}
        self.assertEqual(kids["me"], (True, 1000))

    def test_node_at_path_and_largest_files(self) -> None:
        hit = self.idx.node_at_path(str(self.root), str(self.root / "Users/me/Videos"))
        self.assertIsNotNone(hit)
        self.assertTrue(hit[1])
        self.assertIsNone(self.idx.node_at_path(str(self.root), str(self.root / "nope")))
        largest = self.idx.largest_files_under(self.root_id, limit=2)
        self.assertEqual([size for _path, size in largest], [900, 500])

    def test_last_generation(self) -> None:
        gen = self.idx.last_generation(str(self.root))
        self.assertEqual((gen[2], gen[5]), (1, 0))  # complete, no unchanged files

    def test_all_roots(self) -> None:
        self.assertEqual(len(self.idx.all_roots()), 1)
        self.assertEqual(self.idx.all_roots()[0], os.path.abspath(self.root))


if __name__ == "__main__":
    unittest.main()
