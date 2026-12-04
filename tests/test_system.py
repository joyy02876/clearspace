import unittest

from clearspace.core import processes, system_info


class SystemInfoTests(unittest.TestCase):
    def test_snapshot_has_real_values(self) -> None:
        snap = system_info.snapshot()
        self.assertTrue(snap.computer_name)
        self.assertTrue(snap.cpu_model)
        self.assertGreater(snap.ram_total, 0)
        self.assertGreaterEqual(snap.cpu_cores_logical, 1)
        self.assertTrue(snap.volumes)

    def test_live_metrics_are_bounded(self) -> None:
        live = system_info.live()
        self.assertGreaterEqual(live.cpu_percent, 0)
        self.assertLessEqual(live.cpu_percent, 100)
        self.assertGreaterEqual(live.ram_percent, 0)
        self.assertLessEqual(live.ram_percent, 100)

    def test_process_list_contains_this_process(self) -> None:
        import os
        items = processes.list_processes()
        self.assertGreater(len(items), 0)
        self.assertIn(os.getpid(), [p.pid for p in items])


if __name__ == "__main__":
    unittest.main()
