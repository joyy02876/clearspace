from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QLabel, QMessageBox, QVBoxLayout

from ...core.formatting import human_size, relative_time
from ...core.index import FileIndex
from ..widgets import Card, fill_table, make_table
from .base import Page, button, format_timestamp, header, muted, panel


class HistoryPage(Page):
    def __init__(self, ctx, parent=None) -> None:
        super().__init__(ctx, parent)
        self.scans: list = []
        self._root_id: int | None = None
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 22, 26, 22)
        v.setSpacing(14)

        head, actions = header(
            "History",
            "Every scan saved in this database, including cancelled and failed runs. History is "
            "local; deleting CLEARSPACE's index metadata never deletes your files.")
        self.refresh_btn = button("Refresh")
        self.refresh_btn.clicked.connect(self._load)
        actions.addWidget(self.refresh_btn)
        v.addWidget(head)

        cards = QHBoxLayout()
        cards.setSpacing(14)
        self.count_card = Card("Scans recorded", "—", "This database only.")
        self.last_card = Card("Latest scan", "—", "Nothing scanned yet.")
        self.files_card = Card("Files in latest scan", "—", "Completed or partial.")
        self.errors_card = Card("Unreadable locations", "—", "In the latest scan.")
        for card in (self.count_card, self.last_card, self.files_card, self.errors_card):
            cards.addWidget(card)
        v.addLayout(cards)

        scans_frame, scans_body = panel(
            "Scans", "Select a scan to inspect its diagnostics. Rows are not editable.")
        self.table = make_table(["Started", "Location", "Duration", "Files", "Folders",
                                 "Logical size", "Allocated", "Errors", "Status"])
        scan_header = self.table.horizontalHeader()
        scan_header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        scan_header.setSectionResizeMode(1, QHeaderView.Stretch)
        for column in range(2, 9):
            scan_header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._selected)
        scans_body.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.forget_btn = button("Forget index data…")
        self.forget_btn.setEnabled(False)
        self.forget_btn.clicked.connect(self._forget_index)
        self.note = muted("")
        row.addWidget(self.forget_btn)
        row.addWidget(self.note, 1)
        scans_body.addLayout(row)
        v.addWidget(scans_frame, 3)

        bottom = QHBoxLayout()
        bottom.setSpacing(14)
        err_frame, err_body = panel("Scan errors", "Locations the scan could not read.")
        self.errors = make_table(["Location", "Kind", "Message"])
        error_header = self.errors.horizontalHeader()
        error_header.setSectionResizeMode(0, QHeaderView.Stretch)
        error_header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        error_header.setSectionResizeMode(2, QHeaderView.Stretch)
        err_body.addWidget(self.errors, 1)
        bottom.addWidget(err_frame, 3)

        detail_frame, detail_body = panel("Diagnostics", "")
        self.detail = QLabel("Select a scan.")
        self.detail.setObjectName("Muted")
        self.detail.setWordWrap(True)
        self.detail.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        detail_body.addWidget(self.detail, 1)
        bottom.addWidget(detail_frame, 2)
        v.addLayout(bottom, 2)

        for signal in (self.ctx.data_changed,):
            signal.connect(self._refresh_if_visible)
        self.ctx.root_changed.connect(lambda _r: self._refresh_if_visible())

    # ------------------------------------------------------------------ loading
    def on_show(self) -> None:
        self._load()

    def _refresh_if_visible(self) -> None:
        if self.isVisible():
            self._load()

    def _load(self) -> None:
        self.scans = self.ctx.db.list_scans()
        if not self.scans:
            for card in (self.count_card, self.last_card, self.files_card, self.errors_card):
                card.set("—")
            self.count_card.set("0", "No scans saved in this database.")
            self.last_card.set("None", "Use the Dashboard to run a read-only scan.")
            self.files_card.set("—", "No data.")
            self.errors_card.set("—", "No data.")
            fill_table(self.table, [])
            fill_table(self.errors, [])
            self.detail.setText("No scans yet.")
            self.note.setText("")
            self.forget_btn.setEnabled(False)
            return
        latest = self.scans[0]
        self.count_card.set(f"{len(self.scans):,}", "Including cancelled and partial runs.")
        self.last_card.set(relative_time(latest["started_at"]),
                           format_timestamp(latest["started_at"]))
        self.files_card.set(f"{latest['files']:,}",
                            f"{latest['dirs']:,} folders in that scan.")
        self.errors_card.set(f"{latest['error_count']:,}",
                             "Access-denied or vanished paths are expected.")
        rows = []
        for scan in self.scans:
            status = "Cancelled" if scan["cancelled"] else "Completed"
            rows.append([format_timestamp(scan["started_at"]), scan["root"],
                         f"{scan['duration']:.1f}s", f"{scan['files']:,}",
                         f"{scan['dirs']:,}", human_size(scan["logical_bytes"]),
                         human_size(scan["allocated_bytes"] or 0), f"{scan['error_count']:,}",
                         status])
        fill_table(self.table, rows, row_tags=list(range(len(rows))))
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            idx = item.data(Qt.UserRole + 10) if item else None
            location = self.table.item(row, 1)
            if idx is not None and location is not None:
                location.setToolTip(self.scans[idx]["root"])
        self.table.sortByColumn(0, Qt.DescendingOrder)
        self.note.setText("Forgetting index data leaves the files and the scan record alone.")
        if self.table.currentRow() < 0 and self.scans:
            self.table.selectRow(0)

    # ---------------------------------------------------------------- selection
    def _selected(self) -> None:
        row = self.table.currentRow()
        item = self.table.item(row, 0) if row >= 0 else None
        index = item.data(Qt.UserRole + 10) if item else None
        if index is None or index >= len(self.scans):
            self.forget_btn.setEnabled(False)
            self._root_id = None
            return
        scan = self.scans[index]
        root_id = FileIndex(self.ctx.db).root_id(scan["root"])
        self._root_id = root_id
        self.forget_btn.setEnabled(root_id is not None)
        self.detail.setText(
            f"Location: {scan['root']}\n"
            f"Started: {format_timestamp(scan['started_at'])}\n"
            f"Status: {'cancelled' if scan['cancelled'] else 'completed'} after "
            f"{scan['duration']:.2f}s\n"
            f"Items: {scan['files']:,} files, {scan['dirs']:,} folders, "
            f"{scan['hidden_files']:,} hidden, {scan['links_skipped']:,} links skipped\n"
            f"Logical size: {human_size(scan['logical_bytes'])} · allocated: "
            f"{human_size(scan['allocated_bytes'] or 0)}\n"
            f"Index present: {'yes' if root_id is not None else 'no (scan-only record)'}")
        errors = self.ctx.db.errors(scan["id"])
        fill_table(self.errors, [[path, kind, message] for path, kind, message in errors])
        for row in range(self.errors.rowCount()):
            for column in (0, 2):
                cell = self.errors.item(row, column)
                if cell is not None:
                    cell.setToolTip(cell.text())
        if not errors:
            self.detail.setText(self.detail.text() +
                                "\nNo unreadable locations were reported for this scan.")
        self.errors.setToolTip("")

    def _forget_index(self) -> None:
        if self._root_id is None:
            return
        row = self.table.currentRow()
        item = self.table.item(row, 0) if row >= 0 else None
        index = item.data(Qt.UserRole + 10) if item else None
        root = self.scans[index]["root"] if index is not None else "this location"
        answer = QMessageBox.question(
            self, "Forget index data",
            f"Remove CLEARSPACE's index, recommendations and duplicate results for:\n\n{root}\n\n"
            "Your files are not deleted or modified. The scan record in History is kept, and a "
            "new scan will rebuild the index.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        self.ctx.db.drop_index_data(self._root_id)
        self._root_id = None
        self.forget_btn.setEnabled(False)
        self.ctx.notify_data_changed()
        self._load()
        self.note.setText("Index metadata removed. Files on disk were not touched.")
