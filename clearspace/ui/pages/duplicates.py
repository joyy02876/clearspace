from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...core.database import Database
from ...core.duplicates import (
    DuplicateGroup,
    DuplicateReport,
    DupProgress,
    find_duplicates,
    load_report_full,
    save_report,
)
from ...core.formatting import human_size, relative_time
from ...core.scanner import CancellationToken
from ..tasks import run_task
from ..widgets import Card, fill_table, make_table
from .base import Page, button, header, muted, open_containing_folder, panel, primary

SHOW_LIMIT = 1000


class DuplicatesPage(Page):
    def __init__(self, ctx, parent=None) -> None:
        super().__init__(ctx, parent)
        self.report: DuplicateReport | None = None
        self.groups: list[DuplicateGroup] = []
        self.token: CancellationToken | None = None
        self._keepers: dict[str, str] = {}
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 22, 26, 22)
        v.setSpacing(14)

        head, actions = header(
            "Duplicate Finder",
            "Size grouping, then a cheap partial hash, then full SHA-256. Hard-linked data is "
            "counted once, and Windows/Program Files are excluded.")
        self.min_spin = QSpinBox()
        self.min_spin.setRange(1, 1024)
        self.min_spin.setSuffix(" MB")
        self.min_spin.setValue(self.ctx.settings.duplicate_min_mb)
        self.min_spin.setMinimumWidth(96)
        self.min_spin.valueChanged.connect(self._min_changed)
        self.find_btn = primary("Find duplicates")
        self.find_btn.clicked.connect(self._find)
        self.cancel_btn = button("Cancel")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel)
        actions.addWidget(QLabel("Minimum size:"))
        actions.addWidget(self.min_spin)
        actions.addWidget(self.find_btn)
        actions.addWidget(self.cancel_btn)
        v.addWidget(head)

        self.progress_panel = QWidget()
        pp = QVBoxLayout(self.progress_panel)
        pp.setContentsMargins(0, 0, 0, 0)
        pp.setSpacing(6)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress_label = muted("Preparing…")
        pp.addWidget(self.progress)
        pp.addWidget(self.progress_label)
        self.progress_panel.setVisible(False)
        v.addWidget(self.progress_panel)

        cards = QHBoxLayout()
        cards.setSpacing(14)
        self.groups_card = Card("Duplicate groups", "—", "Not checked yet.")
        self.recover_card = Card("Potentially recoverable", "—", "Every copy is kept by default.")
        self.checked_card = Card("Last check", "—", "Content is hashed locally only.")
        for card in (self.groups_card, self.recover_card, self.checked_card):
            cards.addWidget(card)
        v.addLayout(cards)

        groups_frame, groups_body = panel(
            "Groups", "Identical content, different locations. Select a group to see every copy.")
        self.table = make_table(["Size", "Copies", "Recoverable", "Sample copy"])
        group_header = self.table.horizontalHeader()
        for column in (0, 1, 2):
            group_header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        group_header.setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._group_selected)
        groups_body.addWidget(self.table, 1)
        self.groups_note = muted("")
        groups_body.addWidget(self.groups_note)
        v.addWidget(groups_frame, 3)

        members_frame, members_body = panel(
            "Copies", "Nothing is deleted or moved in this version. Choose a copy to keep so a "
                      "future cleanup stage can use your decision.")
        self.members = make_table(["Copy", "Modified", "Role"])
        member_header = self.members.horizontalHeader()
        member_header.setSectionResizeMode(0, QHeaderView.Stretch)
        member_header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        member_header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.members.itemSelectionChanged.connect(self._member_selected)
        members_body.addWidget(self.members, 1)
        row = QHBoxLayout()
        self.keep_btn = button("Keep selected copy")
        self.keep_btn.setEnabled(False)
        self.keep_btn.clicked.connect(self._keep_selected)
        self.open_btn = button("Show folder")
        self.open_btn.setEnabled(False)
        self.open_btn.clicked.connect(self._open_selected)
        row.addWidget(self.keep_btn)
        row.addWidget(self.open_btn)
        row.addStretch()
        members_body.addLayout(row)
        v.addWidget(members_frame, 2)

        self.ctx.root_changed.connect(lambda _r: self._load())
        self.ctx.data_changed.connect(self._refresh_if_visible)
        self.ctx.scan.running_changed.connect(self._scan_running)

    # ---------------------------------------------------------------- actions
    def _min_changed(self, value: int) -> None:
        self.ctx.settings.duplicate_min_mb = int(value)
        self.ctx.save_settings()

    def _scan_running(self, running: bool) -> None:
        self.find_btn.setEnabled(not running and self.token is None)

    def on_show(self) -> None:
        self._load()

    def _refresh_if_visible(self) -> None:
        if self.isVisible() and self.token is None:
            self._load()

    def _cancel(self) -> None:
        if self.token is not None:
            self.token.cancel()
            self.progress_label.setText("Cancelling after the current file…")

    def _find(self) -> None:
        root = self.ctx.root
        if not root:
            self.groups_note.setText("Scan a location first.")
            return
        if self.token is not None:
            return
        from ...core.index import FileIndex
        if FileIndex(self.ctx.db).root_id(root) is None:
            self.groups_note.setText("This location has no index yet. Run a scan first.")
            return
        self.token = CancellationToken()
        token = self.token
        min_bytes = self.min_spin.value() * 1024 * 1024
        db_path = self.ctx.db.path
        self._set_running(True)
        self.progress_panel.setVisible(True)
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress_label.setText("Grouping files by size…")

        def work(emit):
            db = Database(db_path)
            try:
                report = find_duplicates(db, root, token, min_size=min_bytes, on_progress=emit)
                save_report(db, root, report)
                return report
            finally:
                db.close()

        def progress(value: DupProgress) -> None:
            if value.phase == "sizes":
                self.progress.setRange(0, 0)
                self.progress.setTextVisible(False)
                self.progress_label.setText(
                    f"Grouping by size · {value.total:,} candidate files share a size")
            elif value.total:
                self.progress.setRange(0, value.total)
                self.progress.setValue(min(value.done, value.total))
                self.progress.setTextVisible(True)
                self.progress.setFormat(f"{value.done:,} / {value.total:,} hashed")
                path = f" · {value.current[-80:]}" if value.current else ""
                self.progress_label.setText(f"Stage: {value.phase} hash{path}")

        run_task(self, work, self._done, on_error=self._failed, on_progress=progress)

    def _set_running(self, running: bool) -> None:
        self.find_btn.setEnabled(not running)
        self.min_spin.setEnabled(not running)
        self.cancel_btn.setEnabled(running)

    def _done(self, report: DuplicateReport) -> None:
        self.token = None
        self._set_running(False)
        self.progress_panel.setVisible(False)
        self.report = report
        self.groups = report.groups
        self.ctx.notify_data_changed()
        if report.cancelled:
            self.groups_note.setText(
                "Cancelled: only fully verified groups are shown. Run again for complete results.")
        elif report.truncated:
            self.groups_note.setText(
                "Too many candidate files: only the first batch was checked. Raise the minimum "
                "size or scan a narrower folder for complete results.")
        else:
            self.groups_note.setText(
                f"Checked {report.candidate_files:,} candidates in {report.duration:.1f}s; "
                f"{report.protected_skipped:,} protected files skipped; "
                f"{len(report.errors):,} unreadable files.")
        self._populate()

    def _failed(self, message: str) -> None:
        self.token = None
        self._set_running(False)
        self.progress_panel.setVisible(False)
        self.groups_note.setText(f"Duplicate check failed: {message}")

    # ------------------------------------------------------------------- data
    def _load(self) -> None:
        root = self.ctx.root
        if not root:
            self.report = None
            self.groups = []
            self._populate()
            return
        report = load_report_full(self.ctx.db, root)
        if report is None:
            self.report = None
            self.groups = []
        else:
            self.report = report
            self.groups = report.groups
        self._populate()

    def _populate(self) -> None:
        if self.report is None:
            self.groups_card.set("—", "Not checked yet.")
            self.recover_card.set("—", "Every copy is kept by default.")
            self.checked_card.set("—", "Select a minimum size and run a check.")
        else:
            self.groups_card.set(f"{len(self.groups):,}",
                                 f"minimum {human_size(self.report.min_size)} per file")
            self.recover_card.set(human_size(self.report.recoverable_bytes),
                                  "Assumes one copy of each group is kept.")
            self.checked_card.set(relative_time(self.report.computed_at),
                                  f"{self.report.candidate_files:,} candidates · "
                                  f"{self.report.hashed_files:,} hashed")
        shown = self.groups[:SHOW_LIMIT]
        rows = []
        for group in shown:
            sample = group.members[0].path if group.members else ""
            rows.append([(group.size_bytes, human_size(group.size_bytes)),
                         len(group.members),
                         (group.recoverable_bytes, human_size(group.recoverable_bytes)),
                         sample])
        fill_table(self.table, rows, row_tags=list(range(len(rows))))
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            idx = item.data(Qt.UserRole + 10) if item else None
            sample_item = self.table.item(row, 3)
            if idx is not None and sample_item is not None and shown[idx].members:
                sample_item.setToolTip(shown[idx].members[0].path)
        self.table.sortByColumn(2, Qt.DescendingOrder)
        if len(self.groups) > SHOW_LIMIT:
            self.groups_note.setText(
                f"Showing the first {SHOW_LIMIT:,} of {len(self.groups):,} groups.")
        self.members.setRowCount(0)
        self.keep_btn.setEnabled(False)
        self.open_btn.setEnabled(False)
        if self.table.rowCount():
            self.table.selectRow(0)
            self._group_selected()

    def _group_index(self) -> int | None:
        row = self.table.currentRow()
        if row < 0 or self.table.item(row, 0) is None:
            return None
        return self.table.item(row, 0).data(Qt.UserRole + 10)

    def _group_selected(self) -> None:
        idx = self._group_index()
        shown = self.groups[:SHOW_LIMIT]
        if idx is None or idx >= len(shown):
            return
        group = shown[idx]
        if group.digest not in self._keepers and group.members:
            oldest = min(group.members, key=lambda m: (m.mtime_ns, m.path))
            self._keepers[group.digest] = oldest.path
        keeper = self._keepers.get(group.digest)
        rows = []
        for member in group.members:
            role = "Keep" if member.path == keeper else "Extra copy"
            stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(member.mtime_ns / 1e9))
            rows.append([member.path, stamp, role])
        fill_table(self.members, rows, row_tags=[member.path for member in group.members])
        for row in range(self.members.rowCount()):
            item = self.members.item(row, 0)
            path = item.data(Qt.UserRole + 10) if item else None
            if item is not None and path is not None:
                item.setToolTip(path)
        self.keep_btn.setEnabled(True)
        self.open_btn.setEnabled(True)

    def _selected_member(self) -> str | None:
        row = self.members.currentRow()
        if row < 0 or self.members.item(row, 0) is None:
            return None
        return self.members.item(row, 0).data(Qt.UserRole + 10)

    def _member_selected(self) -> None:
        self.open_btn.setEnabled(self._selected_member() is not None)

    def _keep_selected(self) -> None:
        path = self._selected_member()
        idx = self._group_index()
        shown = self.groups[:SHOW_LIMIT]
        if path is None or idx is None or idx >= len(shown):
            return
        self._keepers[shown[idx].digest] = path
        self._group_selected()

    def _open_selected(self) -> None:
        path = self._selected_member()
        if path:
            open_containing_folder(path)
