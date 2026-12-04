import tempfile
import unittest
from pathlib import Path

from clearspace.core.apps import (
    InstalledApp,
    app_from_values,
    associate_apps,
    association_score,
)
from clearspace.core.database import Database
from clearspace.core.index import FileIndex


def write(p: Path, n: int = 10) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * n)


class AppParsingTests(unittest.TestCase):
    def test_parse_registry_values(self) -> None:
        app = app_from_values({
            "DisplayName": "Video Editor Pro", "Publisher": "Acme", "DisplayVersion": "2.1",
            "InstallLocation": r"C:\Program Files\Acme", "EstimatedSize": 2048})
        self.assertEqual((app.name, app.publisher, app.version, app.estimated_size_bytes),
                         ("Video Editor Pro", "Acme", "2.1", 2048 * 1024))

    def test_skip_updates_components_and_unnamed(self) -> None:
        for values in (
            {"DisplayName": "Security Update for .NET", "ReleaseType": "Security Update"},
            {"DisplayName": "KB123", "ParentKeyName": "Windows"},
            {"DisplayName": "Hidden", "SystemComponent": 1},
            {"Publisher": "No name"},
        ):
            self.assertIsNone(app_from_values(values))

    def test_association_score_is_conservative(self) -> None:
        self.assertGreaterEqual(association_score("Google Chrome", "", "Chrome"), 0.8)
        self.assertEqual(association_score("Google Chrome", "", "Microsoft"), 0.0)
        self.assertEqual(association_score("Zoom", "", "Packages"), 0.0)
        self.assertGreater(association_score("Visual Studio Code", "", "Code"), 0.6)
        self.assertEqual(association_score("Microsoft Edge", "", "Microsoft"), 0.0)


class AssociationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "c"
        self.root.mkdir()
        write(self.root / "Users/me/AppData/Local/Google/Chrome/Cache/f.bin", 1000)
        write(self.root / "Users/me/AppData/Local/Zoom/data.bin", 2000)
        write(self.root / "Users/me/AppData/Roaming/Slack/data.bin", 3000)
        write(self.root / "Program Files/AcmeEditor/editor.exe", 5000)
        self.db = Database(":memory:")
        FileIndex(self.db).index(str(self.root))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_product_folders_are_attributed_without_vendor_guessing(self) -> None:
        apps = [InstalledApp("Google Chrome"), InstalledApp("Zoom"), InstalledApp("Slack")]
        out = {s.app.name: s for s in associate_apps(self.db, str(self.root), apps)}
        self.assertTrue(any(a.path.endswith("Chrome") for a in out["Google Chrome"].associations))
        self.assertEqual(out["Zoom"].data_bytes, 2000)
        self.assertEqual(out["Slack"].data_bytes, 3000)
        self.assertFalse(any("Local" == Path(a.path).name for a in out["Google Chrome"].associations))

    def test_install_location_gets_high_confidence(self) -> None:
        app = InstalledApp("Acme Editor", install_location=str(self.root / "Program Files/AcmeEditor"))
        out = associate_apps(self.db, str(self.root), [app])[0]
        install = [a for a in out.associations if a.kind == "install"]
        self.assertEqual(len(install), 1)
        self.assertGreaterEqual(install[0].confidence, 0.95)
        self.assertEqual(install[0].size_bytes, 5000)

    def test_equally_plausible_apps_leave_folder_unclaimed(self) -> None:
        write(self.root / "Users/me/AppData/Local/Edge/data.bin", 100)
        FileIndex(self.db).index(str(self.root))
        apps = [InstalledApp("Microsoft Edge"), InstalledApp("Microsoft Edge Beta")]
        out = associate_apps(self.db, str(self.root), apps)
        self.assertFalse(any("Edge" in Path(a.path).name
                             for s in out for a in s.associations))


if __name__ == "__main__":
    unittest.main()
