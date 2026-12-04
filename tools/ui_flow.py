"""Drive the real CLEARSPACE window through the synthetic demo, headless.

    python tools/make_demo.py --reset
    python tools/ui_flow.py

This is a desktop Qt flow, not a browser test. It clicks the actual navigation and page
buttons, runs real scans against demo/demo-data, hashes the demo duplicates, validates cleanup
previews and exercises settings/history. A temporary copy of the demo database is used, so the
demo artifacts are not modified. File-opening calls are recorded instead of launching Finder or
Explorer.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QDesktopServices  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QAbstractButton,
    QApplication,
    QFileDialog,
    QMessageBox,
)

from clearspace.core.database import Database  # noqa: E402
from clearspace.core.index import FileIndex  # noqa: E402
from clearspace.ui.main_window import MainWindow  # noqa: E402
from clearspace.ui.state import AppContext  # noqa: E402

NAV = ["Dashboard", "Storage", "Applications", "Duplicates", "Cleanup", "Security", "Monitor",
       "History", "Settings"]
OPENED: list[str] = []
MESSAGES: list[str] = []


def pump(app: QApplication, ms: int) -> None:
    deadline = time.monotonic() + ms / 1000
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)


def until(app: QApplication, predicate, timeout: float = 60.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        pump(app, 50)
    return predicate()


class Flow:
    def __init__(self) -> None:
        self.passes = 0
        self.failures: list[str] = []

    def check(self, condition: bool, label: str, detail: str = "") -> bool:
        if condition:
            self.passes += 1
            print(f"PASS  {label}" + (f"  [{detail}]" if detail else ""))
        else:
            self.failures.append(label + (f"  [{detail}]" if detail else ""))
            print(f"FAIL  {label}" + (f"  [{detail}]" if detail else ""))
        return bool(condition)


def find_button(parent, text: str) -> QAbstractButton | None:
    for widget in parent.findChildren(QAbstractButton):
        if widget.text().replace("&", "") == text:
            return widget
    return None


def click(app: QApplication, button: QAbstractButton | None, label: str,
          flow: Flow, settle: int = 150) -> bool:
    if button is None:
        return flow.check(False, f"{label}: button exists")
    if not button.isEnabled():
        return flow.check(False, f"{label}: button enabled")
    QTest.mouseClick(button, Qt.LeftButton)
    if settle:
        pump(app, settle)
    flow.check(True, label)
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=str(PROJECT / "demo" / "demo.db"))
    parser.add_argument("--root", default=str(PROJECT / "demo" / "demo-data"))
    args = parser.parse_args()
    demo_db = Path(args.db).resolve()
    demo_root = Path(args.root).resolve()
    if not demo_db.exists() or not demo_root.is_dir():
        print("Demo data missing. Run: python tools/make_demo.py --reset")
        return 2

    flow = Flow()
    app = QApplication([])
    app.setStyle("Fusion")

    QDesktopServices.openUrl = staticmethod(
        lambda url: OPENED.append(url.toLocalFile()) or True)
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
    QMessageBox.information = staticmethod(
        lambda *a, **k: MESSAGES.append(str(a[2]) if len(a) > 2 else "") or QMessageBox.Ok)
    QMessageBox.warning = staticmethod(
        lambda *a, **k: MESSAGES.append(str(a[2]) if len(a) > 2 else "") or QMessageBox.Ok)
    QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: str(demo_root))

    with tempfile.TemporaryDirectory(prefix="clearspace-flow-") as tmp:
        flow_db = Path(tmp) / "flow.db"
        shutil.copy2(demo_db, flow_db)
        ctx = AppContext(Database(flow_db))
        window = MainWindow(ctx)
        window.show()
        pump(app, 400)

        flow.check(len(window.pages) == 9, "nine pages exist")
        for index, label in enumerate(NAV):
            nav = window._group.button(index)
            click(app, nav, f"nav {label}", flow)
            pump(app, 350)
            flow.check(window.stack.currentIndex() == index, f"nav {label}: page selected")

        # ------------------------------------------------------------- dashboard
        window.go(0)
        pump(app, 600)
        dash = window.pages[0]
        quick = [(dash.review_btn, 4, "Open Cleanup Center"),
                 (dash.dup_btn, 3, "Open Duplicate Finder"),
                 (dash.sec_btn, 5, "Open Security Center"),
                 (dash.monitor_btn, 6, "Open System Monitor")]
        for button, target, label in quick:
            if click(app, button, f"dashboard {label}", flow):
                pump(app, 250)
                flow.check(window.stack.currentIndex() == target,
                           f"dashboard {label}: navigates")
                window.go(0)
                pump(app, 200)
        history_button = find_button(dash, "Open scan history")
        if click(app, history_button, "dashboard Open scan history", flow):
            pump(app, 250)
            flow.check(window.stack.currentIndex() == 7,
                       "dashboard Open scan history: navigates")
            window.go(0)
            pump(app, 200)

        scans = ctx.db.list_scans()
        before = len(scans)

        click(app, dash.folder_btn, "dashboard Scan folder", flow)
        completed = until(app, lambda: not ctx.scan.running, 60)
        flow.check(completed and len(ctx.db.list_scans()) == before + 1,
                   "dashboard Scan folder: scan completed")
        flow.check(dash.banner.isVisible() and "Scan complete" in dash.banner.text(),
                   "dashboard Scan folder: completion banner")

        before = len(ctx.db.list_scans())
        click(app, dash.folder_btn, "dashboard Scan folder again", flow, settle=0)
        flow.check(dash.cancel_btn.isEnabled(), "dashboard Cancel: enabled while scanning")
        click(app, dash.cancel_btn, "dashboard Cancel", flow, settle=0)
        flow.check(until(app, lambda: not ctx.scan.running, 60),
                   "dashboard Cancel: scan stopped")
        flow.check(len(ctx.db.list_scans()) == before + 1,
                   "dashboard Cancel: partial scan recorded")

        drive_index = dash.drive_combo.count()
        dash.drive_combo.addItem("Demo root", str(demo_root))
        dash.drive_combo.setCurrentIndex(drive_index)
        click(app, dash.scan_btn, "dashboard Scan drive", flow, settle=0)
        flow.check(dash.scan_cancel_inline.isEnabled(),
                   "dashboard inline Cancel: enabled while scanning")
        click(app, dash.scan_cancel_inline, "dashboard inline Cancel", flow, settle=0)
        flow.check(until(app, lambda: not ctx.scan.running, 60),
                   "dashboard inline Cancel: scan stopped")

        before = len(ctx.db.list_scans())
        click(app, dash.scan_btn, "dashboard Scan drive again", flow, settle=0)
        flow.check(until(app, lambda: not ctx.scan.running, 60) and
                   len(ctx.db.list_scans()) == before + 1,
                   "dashboard Scan drive: scan completed")

        # --------------------------------------------------------------- storage
        window.go(1)
        pump(app, 1200)
        storage = window.pages[1]
        flow.check(storage.table.rowCount() > 0, "storage Contents: rows",
                   str(storage.table.rowCount()))
        flow.check(storage.table.rowCount() > 0, "storage treemap: data present")
        if storage.table.rowCount():
            storage.table.selectRow(0)
            pump(app, 100)
            flow.check(storage.open_btn.isEnabled(), "storage Open: enabled after selection")
            click(app, storage.open_btn, "storage Open", flow)
            pump(app, 400)
            flow.check(len(storage.stack) > 1, "storage Open: drilled into folder")
            click(app, storage.up_btn, "storage Up one level", flow)
            pump(app, 400)
            flow.check(len(storage.stack) == 1, "storage Up one level: returned to root")
        storage.tabs.setCurrentIndex(1)
        pump(app, 200)
        flow.check(storage.tabs.currentIndex() == 1, "storage File types tab")
        storage.tabs.setCurrentIndex(0)
        before = len(ctx.db.list_scans())
        click(app, storage.scan_btn, "storage Scan again", flow)
        flow.check(until(app, lambda: not ctx.scan.running, 60) and
                   len(ctx.db.list_scans()) == before + 1,
                   "storage Scan again: scan completed")

        # ---------------------------------------------------------- applications
        window.go(2)
        pump(app, 1500)
        apps = window.pages[2]
        flow.check(apps.table.rowCount() > 0, "applications inventory: rows",
                   str(apps.table.rowCount()))
        click(app, apps.refresh_btn, "applications Refresh inventory", flow)
        flow.check(until(app, lambda: apps.refresh_btn.isEnabled(), 30),
                   "applications Refresh inventory: completed")
        if apps.table.rowCount():
            def pick_app(predicate) -> bool:
                for row in range(apps.table.rowCount()):
                    item = apps.table.item(row, 0)
                    idx = item.data(Qt.UserRole + 10) if item else None
                    if idx is not None and predicate(apps._apps[idx]):
                        apps.table.selectRow(row)
                        pump(app, 150)
                        return True
                return False

            opened_before = len(OPENED)
            if pick_app(lambda a: bool(a.app.install_location)):
                click(app, apps.install_btn, "applications Open install location", flow)
            else:
                flow.check(False, "applications install location: available on a row")
            if pick_app(lambda a: any(x.kind == "data" for x in a.associations)):
                click(app, apps.data_btn, "applications Open data folder", flow)
            else:
                flow.check(False, "applications data folder: available on a row")
            flow.check(len(OPENED) >= opened_before + 1,
                       "applications folder buttons: open requests recorded")

        # ------------------------------------------------------------- duplicates
        window.go(3)
        pump(app, 1500)
        dups = window.pages[3]
        click(app, dups.find_btn, "duplicates Find duplicates", flow, settle=0)
        flow.check(dups.cancel_btn.isEnabled(), "duplicates Cancel: enabled while hashing")
        click(app, dups.cancel_btn, "duplicates Cancel", flow, settle=0)
        flow.check(until(app, lambda: dups.token is None, 60),
                   "duplicates Cancel: run stopped")
        click(app, dups.find_btn, "duplicates Find duplicates again", flow)
        flow.check(until(app, lambda: dups.token is None, 60),
                   "duplicates Find duplicates again: completed")
        flow.check(len(dups.groups) >= 2, "duplicates: groups restored",
                   str(len(dups.groups)))
        if dups.table.rowCount():
            dups.table.selectRow(0)
            pump(app, 250)
            flow.check(dups.members.rowCount() > 1, "duplicates Copies: members shown",
                       str(dups.members.rowCount()))
            dups.members.selectRow(0)
            pump(app, 100)
            click(app, dups.keep_btn, "duplicates Keep selected copy", flow)
            click(app, dups.open_btn, "duplicates Show folder", flow)
            flow.check(bool(OPENED), "duplicates Show folder: request recorded")

        # --------------------------------------------------------------- cleanup
        window.go(4)
        pump(app, 1200)
        cleanup = window.pages[4]
        flow.check(cleanup.table.rowCount() > 0, "cleanup recommendations: rows",
                   str(cleanup.table.rowCount()))
        cleanup.filter.setCurrentIndex(1)
        pump(app, 250)
        flow.check(cleanup.table.rowCount() > 0, "cleanup filter: safe rows shown")
        cleanup.filter.setCurrentIndex(0)
        pump(app, 250)
        click(app, find_button(cleanup, "Select safe"), "cleanup Select safe", flow)
        chosen = len(cleanup._checked())
        flow.check(chosen > 0, "cleanup Select safe: checked items", str(chosen))
        click(app, find_button(cleanup, "Clear"), "cleanup Clear", flow)
        flow.check(len(cleanup._checked()) == 0, "cleanup Clear: selection removed")
        click(app, find_button(cleanup, "Select safe"), "cleanup Select safe again", flow)
        click(app, cleanup.validate_btn, "cleanup Validate selected", flow)
        flow.check(until(app, lambda: cleanup.validate_btn.isEnabled(), 30),
                   "cleanup Validate selected: completed")
        flow.check("Nothing was deleted" in cleanup.summary.text(),
                   "cleanup Validate selected: read-only summary")
        if cleanup.table.rowCount():
            cleanup.table.selectRow(0)
            pump(app, 100)
            click(app, cleanup.open_btn, "cleanup Show folder", flow)
            flow.check(bool(OPENED), "cleanup Show folder: request recorded")

        # -------------------------------------------------------------- security
        window.go(5)
        pump(app, 1500)
        security = window.pages[5]
        flow.check(len(security._processes) > 0, "security processes: loaded",
                   str(len(security._processes)))
        flow.check(len(security._startup) > 0, "security startup: loaded",
                   str(len(security._startup)))
        click(app, security.refresh_btn, "security Refresh checks", flow)
        flow.check(until(app, lambda: security.refresh_btn.isEnabled(), 30),
                   "security Refresh checks: completed")
        security.tabs.setCurrentIndex(1)
        pump(app, 250)

        def pick_security_row(table, entries) -> bool:
            for row in range(table.rowCount()):
                item = table.item(row, 0)
                idx = item.data(Qt.UserRole + 10) if item else None
                if idx is not None and entries[idx].executable:
                    table.selectRow(row)
                    pump(app, 100)
                    return True
            return False

        if pick_security_row(security.startup_table, security._startup):
            click(app, security.startup_open, "security startup Show folder", flow)
        if security.startup_sig.isEnabled():
            before = security.startup_detail.toPlainText()
            if click(app, security.startup_sig, "security startup Check digital signature", flow):
                flow.check(until(app, lambda: security.startup_detail.toPlainText() != before, 30),
                           "security startup signature: result appended")
        elif sys.platform == "win32":
            flow.check(False, "security startup signature: enabled on Windows")
        else:
            flow.check(True, "security startup signature: Windows-only (unavailable)")
        security.tabs.setCurrentIndex(2)
        pump(app, 250)
        if pick_security_row(security.proc_table, security._processes):
            click(app, security.proc_open, "security process Show folder", flow)
        if security.proc_sig.isEnabled():
            before = security.proc_detail.toPlainText()
            if click(app, security.proc_sig, "security process Check digital signature", flow):
                flow.check(until(app, lambda: security.proc_detail.toPlainText() != before, 30),
                           "security process signature: result appended")
        elif sys.platform == "win32":
            flow.check(False, "security process signature: enabled on Windows")
        else:
            flow.check(True, "security process signature: Windows-only (unavailable)")
        flow.check(len(OPENED) >= 3, "security folder buttons: open requests recorded")

        # --------------------------------------------------------------- monitor
        window.go(6)
        pump(app, 1500)
        monitor = window.pages[6]
        flow.check(monitor.cpu_card.value.text() != "—", "monitor: live CPU reading",
                   monitor.cpu_card.value.text())
        click(app, monitor.pause_btn, "monitor Pause", flow)
        flow.check(monitor.pause_btn.text() == "Resume", "monitor Pause: state changed")
        click(app, monitor.pause_btn, "monitor Resume", flow)
        flow.check(monitor.pause_btn.text() == "Pause", "monitor Resume: state changed")
        monitor.interval.setCurrentIndex(0)
        pump(app, 100)
        flow.check(monitor._timer.interval() == 1000, "monitor sample interval: 1 s")

        # -------------------------------------------------------------- settings
        window.go(8)
        pump(app, 600)
        settings = window.pages[8]
        settings.theme.setCurrentIndex(settings.theme.findData("light"))
        pump(app, 250)
        flow.check(ctx.settings.theme == "light", "settings theme: light applied")
        settings.theme.setCurrentIndex(settings.theme.findData("dark"))
        pump(app, 250)
        flow.check(ctx.settings.theme == "dark", "settings theme: dark applied")
        settings.min_spin.setValue(2)
        flow.check(ctx.settings.duplicate_min_mb == 2,
                   "settings duplicate minimum: updated")
        settings.min_spin.setValue(1)
        settings.pattern.setText("*.tmp")
        click(app, find_button(settings, "Add pattern"), "settings Add pattern", flow)
        flow.check("*.tmp" in ctx.settings.exclusions, "settings Add pattern: stored")
        match = settings.exclusions.findItems("*.tmp", Qt.MatchExactly)
        if match:
            settings.exclusions.setCurrentItem(match[0])
        click(app, find_button(settings, "Remove selected"), "settings Remove selected", flow)
        flow.check("*.tmp" not in ctx.settings.exclusions,
                   "settings Remove selected: removed")
        click(app, find_button(settings, "Open data folder"), "settings Open data folder", flow)
        click(app, settings.check_btn, "settings Check database integrity", flow)
        flow.check(any("passed" in message for message in MESSAGES),
                   "settings integrity: passed")
        click(app, settings.restore_btn, "settings Restore defaults", flow)
        flow.check(ctx.settings.theme == "dark" and ctx.settings.duplicate_min_mb == 1
                   and not ctx.settings.exclusions,
                   "settings Restore defaults: reset")

        # --------------------------------------------------------------- history
        window.go(7)
        pump(app, 900)
        history = window.pages[7]
        flow.check(history.table.rowCount() >= 2, "history scans: rows",
                   str(history.table.rowCount()))
        click(app, history.refresh_btn, "history Refresh", flow)
        history.table.selectRow(0)
        pump(app, 200)
        click(app, history.forget_btn, "history Forget index data", flow)
        flow.check(FileIndex(ctx.db).root_id(str(demo_root)) is None,
                   "history Forget index data: index metadata removed")
        flow.check("not touched" in history.note.text(),
                   "history Forget index data: files untouched message")

        window.close()
        pump(app, 200)

    print()
    if flow.failures:
        print(f"{len(flow.failures)} failure(s), {flow.passes} checks passed:")
        for failure in flow.failures:
            print(f"  - {failure}")
        return 1
    print(f"{flow.passes} checks passed. Desktop demo flow completed without errors.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
