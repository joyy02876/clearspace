import tempfile
import unittest
from pathlib import Path

from clearspace.core.exclusions import compile_exclusions
from clearspace.core.scanner import scan


class ExclusionTests(unittest.TestCase):
    def test_patterns(self) -> None:
        match = compile_exclusions(["*.iso", "/Users/me/Vault", ""])
        self.assertTrue(match("/a/b/game.ISO"))
        self.assertTrue(match("/Users/me/Vault/secret.txt"))
        self.assertTrue(match("/Users/me/Vault"))
        self.assertFalse(match("/Users/me/Downloads/game.zip"))
        self.assertIsNone(compile_exclusions([]))

    def test_scanner_skips_excluded_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "keep").mkdir()
            (root / "keep" / "a.txt").write_bytes(b"a" * 10)
            vault = root / "Vault"
            vault.mkdir()
            (vault / "b.txt").write_bytes(b"b" * 20)
            (root / "skip.iso").write_bytes(b"c" * 30)
            match = compile_exclusions([str(vault), "*.iso"])
            r = scan(str(root), exclude=match)
            self.assertEqual((r.files, r.logical_bytes), (1, 10))
            self.assertEqual(r.excluded, 2)


if __name__ == "__main__":
    unittest.main()
