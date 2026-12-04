import unittest

from clearspace.core.drives import detect_drives


class DriveTests(unittest.TestCase):
    def test_detects_at_least_one_consistent_drive(self) -> None:
        drives = detect_drives()
        self.assertTrue(drives)
        for d in drives:
            self.assertGreater(d.total, 0)
            self.assertEqual(d.used + d.free <= d.total + 1, True)


if __name__ == "__main__":
    unittest.main()
