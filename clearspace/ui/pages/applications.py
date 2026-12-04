from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTextEdit,
    QVBoxLayout,
)

from ...core.apps import AppStorage, inventory
from ...core.database import Database
from ...core.formatting import human_size
from ..tasks import run_task
from ..widgets import Card, fill_table, make_table
from .base import Page, button, header, panel, primary


class ApplicationsPage(Page):
    def __init__(self, ctx, parent=None) -> None:
        super().__init__(ctx, parent)
        self._apps: list[AppStorage] = []
        self._loaded_at = 0.0
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 22, 26, 22)
        v.setSpacing(14)

        head, actions = header(
            "Applications",
            "Installed programs and the storage they plausibly own. Associations are hints, "
            "never proof.")
        self.refresh_btn = primary("Refresh inventory")
        self.refresh_btn.clicked.connect(lambda: self._load(force=True))
        self.status = QLabel("")
        self.status.setObjectName("Muted")
        actions.addWidget(self.status)
        actions.addWidget(self.refresh_btn)
        v.addWidget(head)

        cards = QHBoxLayout()
        cards.setSpacing(14)
        self.apps_card = Card("Applications found", "—", "Not loaded yet.")
        self.data_card = Card("Attributed storage", "—", "Measured from the index.")
        self.match_card = Card("With a confident match", "—", "Uncertain folders stay unclaimed.")
        for card in (self.apps_card, self.data_card, self.match_card):
            cards.addWidget(card)
        v.addLayout(cards)

        split = QHBoxLayout()
        split.setSpacing(14)
        table_frame, table_body = panel(
            "Inventory",
            "Install location and estimated size come from the operating system. "
            "Data folders are matched by distinctive product names inside AppData/ProgramData.")
        self.table = make_table(["Application", "Publisher", "Attributed data", "Confidence"])
        header_view = self.table.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.Stretch)
        header_view.setSectionResizeMode(1, QHeaderView.Interactive)
        header_view.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header_view.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._selected)
        table_body.addWidget(self.table)
        split.addWidget(table_frame, 5)

        detail_frame, detail_body = panel("Details", "Select an application.")
        self.detail = QTextEdit()
        self.detail.setReadOnly(True)
        detail_body.addWidget(self.detail, 1)
        buttons = QHBoxLayout()
        self.install_btn = button("Open install location")
        self.install_btn.clicked.connect(self._open_install)
        self.data_btn = button("Open data folder")
        self.data_btn.clicked.connect(self._open_data)
        buttons.addWidget(self.install_btn)
        buttons.addWidget(self.data_btn)
        buttons.addStretch()
        detail_body.addLayout(buttons)
        n = QLabel("CLEARSPACE never removes application folders. Use the application's own "
                   "settings to clear its cache when appropriate.")
        n.setObjectName("Faint")
        n.setWordWrap(True)
        detail_body.addWidget(n)
        split.addWidget(detail_frame, 4)
        v.addLayout(split, 1)

    # ------------------------------------------------------------------ load
    def on_show(self) -> None:
        if time.time() - self._loaded_at > 600:
            self._load()

    def _load(self, force: bool = False) -> None:
        if self.ctx.scan.running:
            self.status.setText("Wait for the scan to finish.")
            return
        self.refresh_btn.setEnabled(False)
        self.status.setText("Reading installed applications…")
        root = self.ctx.root
        db_path = self.ctx.db.path

        def work():
            db = Database(db_path)
            try:
                return inventory(db, root)
            finally:
                db.close()

        run_task(self, work, self._done, on_error=self._failed)

    def _done(self, apps: list[AppStorage]) -> None:
        self._apps = sorted(apps, key=lambda a: a.data_bytes, reverse=True)
        self._loaded_at = time.time()
        self.refresh_btn.setEnabled(True)
        matched = sum(1 for a in self._apps if a.confidence > 0)
        data = sum(a.data_bytes for a in self._apps)
        source = self._apps[0].app.source if self._apps else ""
        self.apps_card.set(
            str(len(self._apps)),
            f"From {source}." if source else "No inventory source on this platform yet.")
        self.data_card.set(human_size(data), "Install data + attributed app-data folders.")
        self.match_card.set(f"{matched} / {len(self._apps)}",
                            "A folder is only attributed when one product name is clearly best.")
        self.status.setText(f"Updated {time.strftime('%H:%M')}")
        if not self._apps:
            self.table.setRowCount(0)
            self.detail.setPlainText(
                "No installed applications were found. On Windows this reads the same registry "
                "entries as Settings > Apps. On other platforms the inventory is limited.")
            return
        rows = []
        for app in self._apps:
            rows.append([
                app.app.name,
                app.app.publisher or "—",
                (app.data_bytes, human_size(app.data_bytes) if app.data_bytes else "—"),
                (app.confidence, f"{int(app.confidence * 100)}%" if app.confidence else "—")])
        fill_table(self.table, rows, row_tags=list(range(len(rows))))
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            idx = item.data(Qt.UserRole + 10) if item else None
            if item is None or idx is None:
                continue
            app = self._apps[idx]
            version = f" · v{app.app.version}" if app.app.version else ""
            item.setToolTip(f"{app.app.name}{version}\n"
                            f"{app.app.install_location or 'Install location unknown'}")
        self.table.sortByColumn(2, Qt.DescendingOrder)
        self.table.setColumnWidth(1, 150)
        if self.table.rowCount():
            self.table.selectRow(0)
            self._selected()

    def _failed(self, message: str) -> None:
        self.refresh_btn.setEnabled(True)
        self.status.setText("Inventory could not be read.")
        self.detail.setPlainText(message)

    # ---------------------------------------------------------------- details
    def _current(self) -> AppStorage | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        idx = item.data(Qt.UserRole + 10) if item else None
        return self._apps[idx] if idx is not None and 0 <= idx < len(self._apps) else None

    def _selected(self) -> None:
        app = self._current()
        if app is None:
            return
        lines = [app.app.name]
        if app.app.publisher:
            lines.append(f"Publisher: {app.app.publisher}")
        if app.app.version:
            lines.append(f"Version: {app.app.version}")
        if app.app.install_location:
            lines.append(f"Install location: {app.app.install_location}")
        lines.append("")
        if not app.associations:
            lines.append("No storage could be attributed with confidence. That is an honest "
                         "'unknown', not a claim that the app uses nothing.")
        for assoc in app.associations:
            kind = "Install" if assoc.kind == "install" else "Data"
            lines.append(f"[{kind}] {human_size(assoc.size_bytes)} · "
                         f"{int(assoc.confidence * 100)}% confidence")
            lines.append(f"  {assoc.path}")
            lines.append(f"  {assoc.reason}")
            lines.append("")
        lines.append("Associations are inferences. A vendor folder can contain several products, "
                     "and files may be shared. CLEARSPACE never deletes application folders.")
        self.detail.setPlainText("\n".join(lines))
        self.install_btn.setEnabled(bool(app.app.install_location))
        self.data_btn.setEnabled(any(a.kind == "data" for a in app.associations))

    def _open_install(self) -> None:
        app = self._current()
        if app:
            from .base import open_containing_folder
            open_containing_folder(app.app.install_location)

    def _open_data(self) -> None:
        app = self._current()
        if app:
            from .base import open_containing_folder
            assoc = next((a for a in app.associations if a.kind == "data"), None)
            if assoc:
                open_containing_folder(assoc.path)
