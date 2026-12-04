import tempfile
import unittest
from pathlib import Path

from clearspace.core.categories import categorize
from clearspace.core.database import MIGRATIONS, Database
from clearspace.core.formatting import human_size
from clearspace.core.index import FileIndex
from clearspace.core.scanner import scan


class DatabaseTests(unittest.TestCase):
    def test_roundtrip_and_cascade_delete(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / "data"
            (root / "sub").mkdir(parents=True)
            (root / "sub" / "a.zip").write_bytes(b"1" * 2048)
            (root / "b.txt").write_bytes(b"2" * 10)
            db = Database(Path(t) / "test.db")
            self.assertTrue(db.integrity_ok())
            sid = db.save_scan(scan(str(root)))
            self.assertEqual(db.latest_scan_id(), sid)
            kids = db.child_dirs(sid, str(root))
            self.assertEqual([(Path(k[0]).name, k[1]) for k in kids], [("sub", 2048)])
            self.assertEqual(db.largest_files(sid)[0][1], 2048)
            self.assertEqual({c: b for c, b, _ in db.categories(sid)}["Archives"], 2048)
            db.delete_scan(sid)
            self.assertEqual(db.conn.execute("SELECT COUNT(*) FROM directories").fetchone()[0], 0)
            db.close()

    def test_migration_version_set(self) -> None:
        db = Database(":memory:")
        self.assertEqual(db.conn.execute("PRAGMA user_version").fetchone()[0], len(MIGRATIONS))


class SettingsTests(unittest.TestCase):
    def test_settings_roundtrip_and_clamping(self) -> None:
        from clearspace.core.settings import AppSettings, load_settings, save_settings
        db = Database(":memory:")
        self.assertEqual(load_settings(db), AppSettings())
        save_settings(db, AppSettings(theme="light", exclusions=["*.iso", " "],
                                      duplicate_min_mb=9999, last_root="/x"))
        loaded = load_settings(db)
        self.assertEqual((loaded.theme, loaded.exclusions, loaded.duplicate_min_mb),
                         ("light", ["*.iso"], 1024))
        db.set_setting("app_settings", '{"theme":"neon","duplicate_min_mb":"bad"}')
        loaded = load_settings(db)
        self.assertEqual((loaded.theme, loaded.duplicate_min_mb), ("dark", 1))

    def test_drop_index_data_keeps_files_on_disk(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / "data"
            root.mkdir()
            (root / "a.bin").write_bytes(b"x" * 10)
            db = Database(Path(t) / "t.db")
            idx = FileIndex(db)
            idx.index(str(root))
            rid = idx.root_id(str(root))
            db.drop_index_data(rid)
            self.assertEqual(idx.root_id(str(root)), None)
            self.assertTrue((root / "a.bin").exists())
            db.close()


class HelperTests(unittest.TestCase):
    def test_human_size(self) -> None:
        self.assertEqual(human_size(0), "0 B")
        self.assertEqual(human_size(1536), "1.5 KB")
        self.assertEqual(human_size(5 * 1024**4), "5.00 TB")

    def test_categorize(self) -> None:
        self.assertEqual(categorize("A.MP4"), "Videos")
        self.assertEqual(categorize("Makefile"), "No extension")
        self.assertEqual(categorize(".gitignore"), "No extension")
        self.assertEqual(categorize("x.weird"), "Other")


if __name__ == "__main__":
    unittest.main()
