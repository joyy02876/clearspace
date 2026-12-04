"""Incremental index benchmark on a synthetic tree: python tools/index_bench.py 100000"""
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from clearspace.core.database import Database
from clearspace.core.index import FileIndex
from clearspace.core.scanner import scan

n = int(sys.argv[1]) if len(sys.argv) > 1 else 100000
tmp = tempfile.mkdtemp()
tree, dbp = os.path.join(tmp, "tree"), os.path.join(tmp, "b.db")
try:
    files = []
    for i in range(n):
        if i % 100 == 0:
            d = os.path.join(tree, f"g{i // 10000}", f"d{i // 100}"); os.makedirs(d)
        p = os.path.join(d, f"f{i}.txt"); files.append(p)
        with open(p, "wb") as f: f.write(b"x" * (i % 2048))
    db = Database(dbp); idx = FileIndex(db)
    t = time.perf_counter(); r = scan(tree); plain = time.perf_counter() - t
    print(f"{n:,} files | plain scan (no DB):        {plain:6.2f}s")
    t = time.perf_counter(); s1 = idx.index(tree); t1 = time.perf_counter() - t
    print(f"            | 1st index  (all new):      {t1:6.2f}s  new={s1.new_files:,}")
    t = time.perf_counter(); s2 = idx.index(tree); t2 = time.perf_counter() - t
    print(f"            | 2nd index  (no changes):   {t2:6.2f}s  unchanged={s2.unchanged_files:,}")
    for p in files[:: max(1, n // 1000)]:
        with open(p, "ab") as f: f.write(b"y")
    t = time.perf_counter(); s3 = idx.index(tree); t3 = time.perf_counter() - t
    print(f"            | 3rd index  (~1000 changed):{t3:6.2f}s  changed={s3.changed_files:,}")
    db.close(); print(f"            | DB size: {os.path.getsize(dbp) / 1e6:.1f} MB")
finally:
    shutil.rmtree(tmp, ignore_errors=True)
