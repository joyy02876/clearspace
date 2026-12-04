import unittest
from unittest import mock

from clearspace.core import winfs


class WinfsLogicTests(unittest.TestCase):
    def test_round_up(self) -> None:
        self.assertEqual([winfs.round_up(n, 4096) for n in (0, 1, 4096, 4097, 8192)],
                         [0, 4096, 4096, 8192, 8192])

    def test_allocated_plain_file_rounds_to_cluster(self) -> None:
        self.assertEqual(winfs.allocated_size(10_000, 0, "x", 4096), 12288)
        self.assertEqual(winfs.allocated_size(0, 0, "x", 4096), 0)

    def test_compressed_uses_reported_size(self) -> None:
        with mock.patch.object(winfs, "compressed_size", return_value=4096):
            self.assertEqual(winfs.allocated_size(100_000, winfs.FILE_ATTRIBUTE_COMPRESSED, "x", 4096), 4096)

    def test_compressed_falls_back_when_query_fails(self) -> None:
        with mock.patch.object(winfs, "compressed_size", return_value=None):
            self.assertEqual(winfs.allocated_size(5000, winfs.FILE_ATTRIBUTE_SPARSE_FILE, "x", 4096), 8192)


if __name__ == "__main__":
    unittest.main()
