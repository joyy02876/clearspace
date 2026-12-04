"""Screenshot every page against a demo database, headless.

    python tools/make_demo.py
    python tools/ui_smoke.py --db demo/demo.db --out artifacts/screenshots

Requires PySide6. The window is rendered offscreen; images are written to --out. This exercises
the real widgets and workers, so it catches import errors, bad Qt enums and empty pages.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))

from PySide6.QtWidgets import QApplication  # noqa: E402

from clearspace.core.database import Database  # noqa: E402
from clearspace.ui.main_window import MainWindow  # noqa: E402
from clearspace.ui.state import AppContext  # noqa: E402

NAMES = ["dashboard", "storage", "applications", "duplicates", "cleanup", "security",
         "monitor", "history", "settings"]
FAILURES: list[str] = []


def pump(app: QApplication, ms: int) -> None:
    """Process Qt events while releasing the GIL so worker threads can run.
    QTest.qWait can starve Python worker threads on offscreen macOS."""
    deadline = time.monotonic() + ms / 1000
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.02)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=str(PROJECT / "demo" / "demo.db"))
    parser.add_argument("--out", default=str(PROJECT / "artifacts" / "screenshots"))
    parser.add_argument("--delay", type=int, default=1200, help="ms to wait per page")
    args = parser.parse_args()
    db_path = Path(args.db).resolve()
    out = Path(args.out).resolve()
    if not db_path.exists():
        print(f"No demo database at {db_path}. Run tools/make_demo.py first.")
        return 2
    out.mkdir(parents=True, exist_ok=True)

    def hook(exc_type, exc, tb):
        FAILURES.append("".join(traceback.format_exception(exc_type, exc, tb)))
        traceback.print_exception(exc_type, exc, tb)

    sys.excepthook = hook

    app = QApplication([])
    app.setStyle("Fusion")
    db = Database(db_path)
    window = MainWindow(AppContext(db))
    window.show()
    pump(app, 300)

    for index, name in enumerate(NAMES):
        window.go(index)
        pump(app, 400)
        pump(app, args.delay)
        target = out / f"{index + 1:02d}-{name}.png"
        if not window.grab().save(str(target)):
            FAILURES.append(f"Could not save {target}")
        page = window.pages[index]
        probes = {
            "dashboard": "recent_table",
            "storage": "table",
            "applications": "table",
            "duplicates": "table",
            "cleanup": "table",
            "history": "table",
        }
        if name == "security":
            detail = f"{len(page._processes)} processes, {len(page._startup)} startup entries"
        elif name == "monitor":
            detail = f"{len(page._cpu)} samples" if hasattr(page, "_cpu") else "rendered"
        elif name in probes:
            table = getattr(page, probes[name])
            detail = f"{table.rowCount()} rows"
        else:
            detail = "rendered"
        print(f"{target.name}: {detail}")
        if name == "security":
            for tab_index, label, table in ((1, "startup", page.startup_table),
                                            (2, "processes", page.proc_table)):
                page.tabs.setCurrentIndex(tab_index)
                pump(app, 300)
                extra = out / f"{index + 1:02d}-security-{label}.png"
                if not window.grab().save(str(extra)):
                    FAILURES.append(f"Could not save {extra}")
                print(f"{extra.name}: {table.rowCount()} rows")

    window.close()
    if FAILURES:
        print("\nFAILURES:")
        for failure in FAILURES:
            print(failure)
        return 1
    print(f"\n{len(NAMES)} pages rendered without errors.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
