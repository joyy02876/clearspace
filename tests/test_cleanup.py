import os
import tempfile
import unittest
from pathlib import Path

from clearspace.core.cleanup import measure, validate
from clearspace.evidence.models import Classification, Recommendation


def rec(path: str, size: int, classification=Classification.SAFE, kind="file") -> Recommendation:
    return Recommendation(path, kind, size, None, 1, classification, 0.9, "r", "t", "why",
                           "risk", "act")


class CleanupValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.file = self.root / "cache.bin"
        self.file.write_bytes(b"x" * 1000)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_unchanged_file_is_ok(self) -> None:
        check = validate(rec(str(self.file), 1000))
        self.assertEqual((check.status, check.selectable, check.current_size), ("ok", True, 1000))

    def test_missing_file_is_not_selectable(self) -> None:
        self.file.unlink()
        check = validate(rec(str(self.file), 1000))
        self.assertEqual((check.status, check.selectable), ("missing", False))

    def test_changed_size_is_flagged(self) -> None:
        self.file.write_bytes(b"x" * 5000)
        check = validate(rec(str(self.file), 1000))
        self.assertEqual((check.status, check.selectable, check.current_size), ("changed", True, 5000))

    @unittest.skipIf(os.name == "nt", "symlink creation needs privileges on Windows")
    def test_symlink_is_refused(self) -> None:
        link = self.root / "link.bin"
        os.symlink(self.file, link)
        check = validate(rec(str(link), 1000))
        self.assertEqual((check.status, check.selectable), ("reparse", False))

    def test_protected_classification_and_zone_are_refused(self) -> None:
        protected = rec(str(self.file), 1000, Classification.PROTECTED)
        self.assertFalse(validate(protected).selectable)
        zone = validate(rec(str(self.file), 1000), zones=(r"/tmp",))
        self.assertEqual((zone.status, zone.selectable), ("protected", False))

    def test_directory_measurement(self) -> None:
        d = self.root / "cache"
        (d / "sub").mkdir(parents=True)
        (d / "a").write_bytes(b"a" * 100)
        (d / "sub" / "b").write_bytes(b"b" * 200)
        self.assertEqual(measure(str(d)), (300, 2, True))
        check = validate(rec(str(d), 300, kind="directory"))
        self.assertEqual((check.status, check.current_files), ("ok", 2))

    def test_measure_missing_returns_none(self) -> None:
        self.assertIsNone(measure(str(self.root / "nope")))


if __name__ == "__main__":
    unittest.main()
