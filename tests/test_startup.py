import unittest

from clearspace.core.startup import executable_from_command, parse_desktop_entry, startup_entries


class StartupTests(unittest.TestCase):
    def test_executable_extraction(self) -> None:
        self.assertEqual(executable_from_command('"/opt/My App/app" --flag'), "/opt/My App/app")
        self.assertEqual(executable_from_command("/usr/bin/foo --bar"), "/usr/bin/foo")
        self.assertEqual(executable_from_command(""), "")

    def test_desktop_entry_parser(self) -> None:
        entry = parse_desktop_entry("/x/app.desktop",
                                    "[Desktop Entry]\nName=Sync\nExec=/opt/sync --hidden\n")
        self.assertEqual((entry.name, entry.mechanism, entry.executable),
                         ("Sync", "XDG autostart", "/opt/sync"))
        self.assertIsNone(parse_desktop_entry("/x/bad.desktop", "[Desktop Entry]\nName=NoExec\n"))

    def test_inventory_returns_a_clean_list(self) -> None:
        entries = startup_entries()
        self.assertIsInstance(entries, list)
        for entry in entries:
            self.assertTrue(entry.name and entry.mechanism)


if __name__ == "__main__":
    unittest.main()
