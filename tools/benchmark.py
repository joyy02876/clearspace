"""Synthetic scan benchmark: python tools/benchmark.py 10000 100000
Generates a throwaway tree (never touches real files), scans it, saves to a temp DB."""
import os
import resource
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from clearspace.core.database import Database
from clearspace.core.scanner import scan


def make_tree(root: str, n: int) -> None:
    per_dir = 100
    for i in range(n):
        if i % per_dir == 0:
            d = os.path.join(root, f"g{i // 10000}", f"d{i // per_dir}")
            os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, f"f{i}.txt" if i % 3 else f"f{i}.jpg"), "wb") as f:
            f.write(b"x" * (i % 4096))


def rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024  # Linux: KB


for n in map(int, sys.argv[1:] or ["10000"]):
    tmp = tempfile.mkdtemp()
    try:
        t = time.perf_counter(); make_tree(tmp, n); gen = time.perf_counter() - t
        c0 = time.process_time()
        r = scan(tmp)
        cpu = time.process_time() - c0
        db = Database(os.path.join(tmp, "..", f"bench_{n}.db"))
        t = time.perf_counter(); db.save_scan(r); save = time.perf_counter() - t
        db.close(); size = os.path.getsize(db.path)
        print(f"{n:>9,} files | scan {r.duration:6.2f}s ({r.files / r.duration:,.0f} files/s) | "
              f"cpu {cpu:5.2f}s | db save {save:5.2f}s | db {size / 1e6:5.1f} MB | "
              f"peak RSS {rss_mb():6.0f} MB | tree gen {gen:5.1f}s")
        os.remove(db.path)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
