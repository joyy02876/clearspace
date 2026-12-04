"""Create a synthetic demo tree and an optional scanned database.

    python tools/make_demo.py                 # demo/demo-data + demo/demo.db
    python tools/make_demo.py --no-index      # files only
    python tools/make_demo.py --reset         # delete the demo DB, then rebuild

Only the paths printed by this tool are touched. It never writes outside the demo folders and
never reads a real profile. The demo makes it possible to exercise every page on any platform.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))

from clearspace.core.database import Database  # noqa: E402
from clearspace.core.duplicates import find_duplicates, save_report  # noqa: E402
from clearspace.core.index import FileIndex  # noqa: E402
from clearspace.core.scanner import CancellationToken  # noqa: E402
from clearspace.core.settings import AppSettings, save_settings  # noqa: E402
from clearspace.recommend.engine import analyze, save_recommendations  # noqa: E402

MB = 1024 * 1024
OLD = time.time() - 400 * 86400


def write(path: Path, size: int, fill: bytes = b"\0") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as fh:
        block = fill * (64 * 1024)
        remaining = size
        while remaining > 0:
            chunk = block[: min(len(block), remaining)]
            fh.write(chunk)
            remaining -= len(chunk)


def build(root: Path) -> None:
    downloads = root / "Downloads"
    write(downloads / "old_installer_setup.exe", 24 * MB)
    write(downloads / "project_backup.zip", 9 * MB)
    write(downloads / "notes.txt", 12 * 1024, b"demo notes\n")
    for path in downloads.iterdir():
        os.utime(path, (OLD, OLD))

    media = root / "Media"
    media.mkdir(parents=True, exist_ok=True)
    with (media / "demo_clip.mp4").open("wb") as fh:
        fh.truncate(64 * MB)          # sparse: logical size without using 64 MB of disk
    write(media / "photo.jpg", 2 * MB, b"\xff\xd8demo-jpeg\xff\xd9")

    backup = root / "Backup"
    backup.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(media / "photo.jpg", backup / "photo-copy.jpg")
    shutil.copyfile(media / "photo.jpg", backup / "photo-third-copy.jpg")

    docs = root / "Documents" / "Reports"
    write(docs / "quarterly.docx", 340 * 1024, b"PK\x03\x04demo-docx")
    write(docs / "export-old.csv", 5 * MB, b"id,value\n1,demo\n")

    appdata = root / "AppData" / "Local"
    write(appdata / "Temp" / "installer.tmp", 6 * MB)
    write(appdata / "Temp" / "render-cache.bin", 4 * MB)
    write(appdata / "pip" / "cache" / "wheels" / "demo.whl", 3 * MB)
    chrome = appdata / "Google" / "Chrome" / "User Data" / "Default" / "Cache"
    write(chrome / "data_0", 8 * MB)
    write(chrome / "data_1", 3 * MB)
    write(appdata / "CrashDumps" / "app.dmp", 2 * MB)

    project = root / "Projects" / "demo-site"
    write(project / "package.json", 400, b'{"name":"demo-site","version":"1.0.0"}\n')
    write(project / "node_modules" / "left-pad" / "index.js", 800, b"module.exports=()=>{}\n")
    write(project / "node_modules" / ".cache" / "blob", 7 * MB)
    write(project / "src" / "__pycache__" / "app.cpython-312.pyc", 90 * 1024)
    venv = project / ".venv"
    write(venv / "pyvenv.cfg", 120, b"home = /usr/bin\n")
    write(venv / "lib" / "site-packages" / "demo" / "module.py", 2000)

    hidden = root / ".demo-hidden"
    write(hidden / "hidden-cache.bin", 1024)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a synthetic CLEARSPACE demo.")
    parser.add_argument("--root", default=str(PROJECT / "demo" / "demo-data"))
    parser.add_argument("--db", default=str(PROJECT / "demo" / "demo.db"))
    parser.add_argument("--no-index", action="store_true", help="only create files")
    parser.add_argument("--reset", action="store_true", help="delete the demo DB first")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    db_path = Path(args.db).resolve()
    if db_path.exists() and args.reset:
        for suffix in ("", "-wal", "-shm"):
            Path(str(db_path) + suffix).unlink(missing_ok=True)

    root.mkdir(parents=True, exist_ok=True)
    build(root)
    files = sum(1 for p in root.rglob("*") if p.is_file())
    print(f"Demo tree: {root}\n  {files} files (synthetic, safe to delete)")

    if args.no_index:
        return 0

    db = Database(db_path)
    try:
        index = FileIndex(db)
        stats = index.index(str(root), CancellationToken())
        scan_id = db.save_scan(stats.scan)
        recs = analyze(db, str(root))
        save_recommendations(db, str(root), recs)
        report = find_duplicates(db, str(root), CancellationToken(), min_size=MB)
        save_report(db, str(root), report)
        save_settings(db, AppSettings(duplicate_min_mb=1, last_root=str(root)))
        print(f"Indexed with scan id {scan_id}: {stats.scan.files} files, "
              f"{stats.scan.logical_bytes / MB:.1f} MB logical")
        print(f"Recommendations: {len(recs)} · duplicate groups: {len(report.groups)}")
    finally:
        db.close()

    print("\nRun the UI against this demo database:")
    print(f'  CLEARSPACE_DB="{db_path}" python main.py')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
