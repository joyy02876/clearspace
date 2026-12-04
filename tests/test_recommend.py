import os
import tempfile
import time
import unittest
from pathlib import Path

from clearspace.core.database import Database
from clearspace.core.index import FileIndex
from clearspace.evidence.models import Classification as C
from clearspace.recommend.engine import analyze, load_recommendations, save_recommendations, summarize


def write(p: Path, n: int = 1, age_days: float | None = None) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * n)
    if age_days is not None:
        t = time.time() - age_days * 86400
        os.utime(p, (t, t))


class RecommendTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "c"
        self.root.mkdir()
        self.db = Database(":memory:")
        self.idx = FileIndex(self.db)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_analysis(self, **kw):
        self.idx.index(str(self.root))
        return analyze(self.db, str(self.root), **kw)

    def test_user_temp_is_safe_with_explanation(self) -> None:
        write(self.root / "Users/me/AppData/Local/Temp/a.tmp", 1000)
        write(self.root / "Users/me/AppData/Local/Temp/sub/b.tmp", 500)
        recs = self.run_analysis()
        self.assertEqual(len(recs), 1)
        r = recs[0]
        self.assertEqual((r.classification, r.size_bytes, r.file_count), (C.SAFE, 1500, 2))
        self.assertTrue(r.explanation.startswith("Potentially removable: 1.5 KB."))
        self.assertTrue(r.risks and r.action and r.evidence)
        self.assertTrue(0 < r.confidence <= 1)

    def test_browser_cache_matches_only_known_profile_layout(self) -> None:
        write(self.root / "Users/me/AppData/Local/Google/Chrome/User Data/Default/Cache/x", 10)
        write(self.root / "Users/me/Documents/Cache/y", 10)  # unrelated "Cache" folder
        recs = self.run_analysis()
        self.assertEqual([r.rule_id for r in recs], ["browser_cache"])

    def test_node_modules_requires_package_json(self) -> None:
        write(self.root / "proj1/node_modules/a/index.js", 100)
        write(self.root / "proj1/package.json", 5)
        write(self.root / "proj2/node_modules/a/index.js", 100)   # no package.json: stay silent
        recs = self.run_analysis()
        self.assertEqual([(Path(r.path).parent.name, r.classification) for r in recs], [("proj1", C.REVIEW)])

    def test_venv_requires_pyvenv_cfg(self) -> None:
        write(self.root / "a/.venv/pyvenv.cfg", 10)
        write(self.root / "a/.venv/lib/x.py", 100)
        write(self.root / "b/venv/readme.txt", 100)
        recs = self.run_analysis()
        self.assertEqual([r.rule_id for r in recs], ["python_venv"])

    def test_system_zone_veto_forces_protected(self) -> None:
        write(self.root / "Program Files/App/node_modules/m.js", 100)
        write(self.root / "Program Files/App/package.json", 5)
        recs = self.run_analysis(system_zone_patterns=(r"/program files(/|$)",))
        self.assertEqual(recs[0].classification, C.PROTECTED)
        self.assertIn("Protection veto", " ".join(recs[0].evidence))

    def test_windows_temp_allowed_in_system_zone_but_only_review(self) -> None:
        write(self.root / "Windows/Temp/t.tmp", 100)
        recs = self.run_analysis(system_zone_patterns=(r"/windows(/|$)",))
        self.assertEqual((recs[0].rule_id, recs[0].classification), ("windows_temp", C.REVIEW))

    def test_nested_items_not_double_counted(self) -> None:
        write(self.root / "p/package.json", 1)
        write(self.root / "p/node_modules/x.js", 100)
        write(self.root / "p/node_modules/lib/__pycache__/m.pyc", 50)
        recs = self.run_analysis()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0].size_bytes, 150)

    def test_unknown_folders_produce_nothing(self) -> None:
        write(self.root / "Photos/trip/img.jpg", 5000)
        write(self.root / "Work/data.bin", 5000)
        self.assertEqual(self.run_analysis(), [])

    def test_old_large_installer_in_downloads_only(self) -> None:
        mb = 1024 * 1024
        write(self.root / "Users/me/Downloads/old_setup.exe", 2 * mb, age_days=200)
        write(self.root / "Users/me/Downloads/new_setup.exe", 2 * mb, age_days=5)
        write(self.root / "Users/me/Downloads/tiny.exe", 100, age_days=200)
        write(self.root / "Users/me/Desktop/other.exe", 2 * mb, age_days=200)
        recs = self.run_analysis()
        self.assertEqual([(Path(r.path).name, r.classification, r.rule_id) for r in recs],
                         [("old_setup.exe", C.REVIEW, "old_installer")])
        self.assertLessEqual(recs[0].confidence, 0.5)

    def test_removed_files_leave_recommendations(self) -> None:
        write(self.root / "u/AppData/Local/Temp/a.tmp", 100)
        self.assertEqual(len(self.run_analysis()), 1)
        (self.root / "u/AppData/Local/Temp/a.tmp").unlink()
        self.assertEqual(self.run_analysis(), [])  # empty folder: nothing to recover

    def test_persistence_roundtrip_and_summary(self) -> None:
        write(self.root / "u/AppData/Local/Temp/a.tmp", 1000)
        write(self.root / "p/package.json", 1)
        write(self.root / "p/node_modules/x.js", 4000)
        recs = self.run_analysis()
        save_recommendations(self.db, str(self.root), recs)
        loaded = load_recommendations(self.db, str(self.root))
        self.assertEqual([(r.path, r.size_bytes, r.classification, r.evidence) for r in loaded],
                         [(r.path, r.size_bytes, r.classification, r.evidence) for r in recs])
        s = summarize(loaded)
        self.assertEqual((s[C.SAFE], s[C.REVIEW]), ((1, 1000), (1, 4000)))
        save_recommendations(self.db, str(self.root), [])  # replaced, not appended
        self.assertEqual(load_recommendations(self.db, str(self.root)), [])

    def test_hardlinked_bytes_counted_once(self) -> None:
        if not hasattr(os, "link") or os.name == "nt":
            self.skipTest("POSIX hard links")
        write(self.root / "u/AppData/Local/Temp/a.tmp", 1000)
        os.link(self.root / "u/AppData/Local/Temp/a.tmp", self.root / "u/AppData/Local/Temp/b.tmp")
        self.assertEqual(self.run_analysis()[0].size_bytes, 1000)

    def test_analyze_unindexed_root_returns_empty(self) -> None:
        self.assertEqual(analyze(self.db, str(self.root)), [])


if __name__ == "__main__":
    unittest.main()
