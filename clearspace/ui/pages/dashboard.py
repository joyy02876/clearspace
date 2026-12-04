from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from ...core.drives import DriveInfo, detect_drives
from ...core.formatting import human_size, relative_time
from ...core.index import FileIndex
from ...evidence.models import Classification
from ...recommend.engine import load_recommendations, summarize
from ..state import ScanOutcome, ScanTick
from ..widgets import BarList, Card, fill_table, make_table, repolish
from .base import Page, button, header, muted, panel, primary


class DashboardPage(Page):
    def __init__(self, ctx, parent=None) -> None:
        super().__init__(ctx, parent)
        self.drives: list[DriveInfo] = []
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 22, 26, 22)
        v.setSpacing(16)

        head, actions = header(
            "Dashboard",
            "A read-only view of what occupies storage, what could be recovered, and where to look.")
        self.drive_combo = QComboBox()
        self.drive_combo.setMinimumWidth(230)
        self.scan_btn = primary("Scan drive")
        self.folder_btn = button("Scan folder…")
        self.cancel_btn = button("Cancel")
        self.cancel_btn.setEnabled(False)
        self.scan_btn.clicked.connect(self._scan_drive)
        self.folder_btn.clicked.connect(self._scan_folder)
        self.cancel_btn.clicked.connect(self.ctx.scan.cancel)
        actions.addWidget(self.drive_combo)
        actions.addWidget(self.scan_btn)
        actions.addWidget(self.folder_btn)
        actions.addWidget(self.cancel_btn)
        v.addWidget(head)

        self.banner = QLabel("")
        self.banner.setObjectName("Banner")
        self.banner.setWordWrap(True)
        self.banner.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.banner.setVisible(False)
        v.addWidget(self.banner)

        cards = QHBoxLayout()
        cards.setSpacing(14)
        self.storage_card = Card("Storage", "—", "Detecting drives…")
        self.scan_card = Card("Indexed", "No scan yet", "Start a read-only scan to begin.")
        self.recover_card = Card("Potentially recoverable", "—", "No recommendations yet.")
        self.dup_card = Card("Duplicate content", "—", "Not checked yet.")
        for card in (self.storage_card, self.scan_card, self.recover_card, self.dup_card):
            cards.addWidget(card)
        v.addLayout(cards)

        self.scan_panel = QFrame()
        self.scan_panel.setProperty("card", True)
        sp = QVBoxLayout(self.scan_panel)
        sp.setContentsMargins(18, 14, 18, 14)
        sp.setSpacing(8)
        top = QHBoxLayout()
        self.scan_title = QLabel("Scanning")
        self.scan_title.setObjectName("Section")
        self.scan_cancel_inline = button("Cancel")
        self.scan_cancel_inline.clicked.connect(self.ctx.scan.cancel)
        top.addWidget(self.scan_title)
        top.addStretch()
        top.addWidget(self.scan_cancel_inline)
        sp.addLayout(top)
        self.scan_bar = QProgressBar()
        self.scan_bar.setRange(0, 0)
        self.scan_bar.setTextVisible(False)
        sp.addWidget(self.scan_bar)
        self.scan_status = QLabel("Preparing…")
        self.scan_status.setObjectName("Muted")
        self.scan_status.setWordWrap(True)
        sp.addWidget(self.scan_status)
        self.scan_panel.setVisible(False)
        v.addWidget(self.scan_panel)

        middle = QHBoxLayout()
        middle.setSpacing(14)
        cat_frame, cat_body = panel("Largest categories", "File types from the latest completed scan.")
        self.bars = BarList()
        cat_body.addWidget(self.bars)
        middle.addWidget(cat_frame, 3)

        quick_frame, quick = panel("Quick actions", "Every action below is read-only except scans.")
        self.review_btn = button("Open Cleanup Center")
        self.dup_btn = button("Open Duplicate Finder")
        self.sec_btn = button("Open Security Center")
        self.monitor_btn = button("Open System Monitor")
        self.review_btn.clicked.connect(lambda: self.ctx.navigate.emit(4))
        self.dup_btn.clicked.connect(lambda: self.ctx.navigate.emit(3))
        self.sec_btn.clicked.connect(lambda: self.ctx.navigate.emit(5))
        self.monitor_btn.clicked.connect(lambda: self.ctx.navigate.emit(6))
        for btn in (self.review_btn, self.dup_btn, self.sec_btn, self.monitor_btn):
            quick.addWidget(btn)
        quick.addSpacing(6)
        self.security_note = muted(
            "Security checks are Windows-only, run on demand, and run no scans of their own. "
            "Nothing leaves this computer.")
        quick.addWidget(self.security_note)
        quick.addStretch()
        middle.addWidget(quick_frame, 2)
        v.addLayout(middle)

        history_frame, history_body = panel("Recent scans", "")
        self.recent_table = make_table(["Location", "Started", "Files", "Size", "Status"])
        self.recent_table.setMinimumHeight(150)
        history_body.addWidget(self.recent_table)
        open_history = QPushButton("Open scan history")
        open_history.setProperty("flat", True)
        open_history.clicked.connect(lambda: self.ctx.navigate.emit(7))
        history_body.addWidget(open_history, 0, Qt.AlignLeft)
        v.addWidget(history_frame)
        v.addStretch()

        self.ctx.scan.started.connect(self._on_started)
        self.ctx.scan.progress.connect(self._on_tick)
        self.ctx.scan.finished.connect(self._on_finished)
        self.ctx.scan.failed.connect(self._on_failed)
        self.ctx.scan.running_changed.connect(self._set_running)
        self.ctx.data_changed.connect(self._refresh_if_visible)
        self.ctx.root_changed.connect(lambda _r: self._refresh_if_visible())
        self._populate_drives()

    # ------------------------------------------------------------------ drives
    def _populate_drives(self) -> None:
        current = self.drive_combo.currentData()
        self.drives = detect_drives()
        self.drive_combo.clear()
        for drive in self.drives:
            label = f"{drive.mount}  ·  {human_size(drive.free)} free of {human_size(drive.total)}"
            self.drive_combo.addItem(label, drive.mount)
        if not self.drives:
            self.drive_combo.addItem("No drives detected", None)
        if current:
            idx = self.drive_combo.findData(current)
            if idx >= 0:
                self.drive_combo.setCurrentIndex(idx)
        elif self.ctx.root:
            for i, drive in enumerate(self.drives):
                if self.ctx.root.lower().startswith(drive.mount.lower()):
                    self.drive_combo.setCurrentIndex(i)
                    break

    def _scan_drive(self) -> None:
        root = self.drive_combo.currentData()
        if not root:
            QMessageBox.information(self, "CLEARSPACE", "No drive is available to scan.")
            return
        self._start(root)

    def _scan_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder to scan (read-only)")
        if folder:
            self._start(folder)

    def _start(self, root: str) -> None:
        if not self.ctx.scan.start(root):
            QMessageBox.information(self, "CLEARSPACE", "A scan is already running.")

    # ----------------------------------------------------------------- scanning
    def _set_running(self, running: bool) -> None:
        self.scan_btn.setEnabled(not running)
        self.folder_btn.setEnabled(not running)
        self.cancel_btn.setEnabled(running)
        self.scan_cancel_inline.setEnabled(running)
        self.scan_panel.setVisible(running)

    def _on_started(self, root: str) -> None:
        self.banner.setVisible(False)
        self.scan_title.setText(f"Scanning {root}")
        self.scan_status.setText("Preparing…")
        self.scan_bar.setRange(0, 0)
        self.scan_bar.setTextVisible(False)

    def _on_tick(self, tick: ScanTick) -> None:
        p = tick.progress
        text = (f"{p.files:,} files · {p.dirs:,} folders · {human_size(p.bytes)} · "
                f"{p.errors:,} inaccessible")
        if p.current:
            text += f" · {p.current[-90:]}"
        self.scan_status.setText(text)
        if tick.previous_files > 100 and p.files <= tick.previous_files:
            self.scan_bar.setRange(0, tick.previous_files)
            self.scan_bar.setValue(p.files)
            self.scan_bar.setTextVisible(True)
            self.scan_bar.setFormat(f"{p.files * 100 // tick.previous_files}% of previous file count")
        else:
            self.scan_bar.setRange(0, 0)
            self.scan_bar.setTextVisible(False)

    def _on_finished(self, outcome: ScanOutcome) -> None:
        scan = outcome.stats.scan
        errors = f" · {len(scan.errors):,} locations unreadable" if scan.errors else ""
        if scan.cancelled:
            self._banner(
                f"Scan cancelled after {scan.duration:.1f}s. Partial results were saved, but no "
                f"recommendations were derived from an incomplete scan.{errors}", warn=True)
        else:
            text = (f"Scan complete in {scan.duration:.1f}s · {scan.files:,} files · "
                    f"{scan.dirs:,} folders · {human_size(scan.logical_bytes)} indexed{errors}.")
            if outcome.recs is not None:
                s = summarize(outcome.recs)
                safe, review = s[Classification.SAFE], s[Classification.REVIEW]
                text += (f" Recoverable estimate: {human_size(safe[1] + review[1])} "
                         f"({safe[0]} safe, {review[0]} need review).")
            if outcome.first_index:
                text += " First index of this location."
            else:
                st = outcome.stats
                text += (f" Since last time: {st.new_files:,} new, {st.changed_files:,} changed, "
                         f"{st.removed_files:,} removed.")
            self._banner(text)
        self._refresh()

    def _on_failed(self, message: str) -> None:
        self._banner(f"Scan failed: {message}", danger=True)
        QMessageBox.warning(self, "CLEARSPACE", f"The scan could not be completed.\n\n{message}")

    def _banner(self, text: str, warn: bool = False, danger: bool = False) -> None:
        self.banner.setObjectName("BannerDanger" if danger else "BannerWarn" if warn else "Banner")
        self.banner.setText(text)
        self.banner.setVisible(True)
        repolish(self.banner)

    # ------------------------------------------------------------------- data
    def on_show(self) -> None:
        self._populate_drives()
        self._refresh()

    def _refresh_if_visible(self) -> None:
        if self.isVisible():
            self._refresh()

    def _drive_for(self, root: str) -> DriveInfo | None:
        best: DriveInfo | None = None
        for drive in self.drives:
            if root.lower().startswith(drive.mount.lower()):
                if best is None or len(drive.mount) > len(best.mount):
                    best = drive
        return best

    def _refresh(self) -> None:
        row = self.ctx.latest_scan()
        root = self.ctx.root or (row[1] if row else "")
        if root and self.ctx.root != root:
            self.ctx.set_root(root)
        drive = self._drive_for(root) if root else None
        if drive:
            self.storage_card.title.setText(f"Storage · {drive.mount}")
            self.storage_card.set(f"{human_size(drive.used)} / {human_size(drive.total)}",
                                  f"{human_size(drive.free)} free · {drive.filesystem} · {drive.kind}",
                                  drive.used / drive.total * 100 if drive.total else 0)
        elif root:
            self.storage_card.title.setText("Storage")
            self.storage_card.set("—", "The scanned location is not on a detected drive.")
        else:
            self.storage_card.title.setText("Storage")
            self.storage_card.set("—", "Choose a drive and start a read-only scan.")

        if row:
            sid, sroot, started, duration, cancelled, files, dirs, logical, _alloc, _hidden, \
                _links, errors = row
            gen = FileIndex(self.ctx.db).last_generation(sroot)
            indexed = relative_time(gen[1]) if gen and gen[1] else relative_time(started)
            name = os.path.basename(sroot.rstrip("/\\")) or sroot
            self.scan_card.title.setText(f"Indexed · {name}")
            self.scan_card.title.setToolTip(sroot)
            self.scan_card.set(human_size(logical),
                               f"{files:,} files · {dirs:,} folders · {errors:,} unreadable · "
                               f"updated {indexed}")
        else:
            self.scan_card.title.setText("Indexed")
            self.scan_card.set("No scan yet", "Start a read-only scan to begin.")

        recs = load_recommendations(self.ctx.db, root) if root else []
        if recs:
            s = summarize(recs)
            safe, review, prot = (s[Classification.SAFE], s[Classification.REVIEW],
                                  s[Classification.PROTECTED])
            self.recover_card.set(
                human_size(safe[1] + review[1]),
                f"{safe[0]} safe ({human_size(safe[1])}) · {review[0]} review "
                f"({human_size(review[1])}) · {prot[0]} protected")
        else:
            self.recover_card.set("—", "No known rule matched. That does not mean nothing is removable.")

        root_id = FileIndex(self.ctx.db).root_id(root) if root else None
        groups = total = 0
        checked = None
        if root_id is not None:
            row2 = self.ctx.db.conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(recoverable_bytes),0), MAX(computed_at) "
                "FROM duplicate_groups WHERE root_id=?", (root_id,)).fetchone()
            groups, total, checked = int(row2[0]), int(row2[1]), row2[2]
        if groups:
            self.dup_card.set(human_size(total),
                              f"{groups:,} groups · checked {relative_time(checked)}")
        else:
            self.dup_card.set("—", "Not checked yet." if not checked else "No duplicates found.")

        sid = row[0] if row else None
        cats = self.ctx.db.categories(sid) if sid else []
        self.bars.set_data([(c, b, human_size(b)) for c, b, _f in cats[:7]])

        scans = self.ctx.db.list_scans()[:5]
        fill_table(self.recent_table, [[
            s["root"], relative_time(s["started_at"]), s["files"],
            (s["logical_bytes"], human_size(s["logical_bytes"])),
            "Cancelled" if s["cancelled"] else "Complete"] for s in scans])
        if scans:
            self.recent_table.resizeColumnsToContents()

        if row:
            self.recent_table.show()
        else:
            self.recent_table.show()

    def apply_theme(self, theme: str) -> None:
        pass
