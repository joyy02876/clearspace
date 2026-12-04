from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...core.formatting import human_size, relative_time
from ...core.index import FileIndex
from ..widgets import BarList, EmptyState, Treemap, fill_table, make_table
from .base import Page, button, header, muted, open_containing_folder, panel, primary


class StoragePage(Page):
    def __init__(self, ctx, parent=None) -> None:
        super().__init__(ctx, parent)
        self.root = ""
        self.root_id: int | None = None
        self.stack: list[tuple[int, str]] = []
        self.children: list[tuple] = []
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 22, 26, 22)
        v.setSpacing(14)

        head, actions = header("Storage Analyzer",
                               "Drill from a drive into folders. Sizes are logical bytes; links "
                               "and junctions are not followed.")
        self.scan_btn = primary("Scan again")
        self.scan_btn.clicked.connect(self._scan)
        self.up_btn = button("Up one level")
        self.up_btn.clicked.connect(self._up)
        self.open_btn = button("Open")
        self.open_btn.clicked.connect(self._open_selected)
        actions.addWidget(self.open_btn)
        actions.addWidget(self.up_btn)
        actions.addWidget(self.scan_btn)
        v.addWidget(head)

        self.index_label = muted("")
        v.addWidget(self.index_label)

        self.crumbs = QHBoxLayout()
        self.crumbs.setSpacing(4)
        v.addLayout(self.crumbs)

        self.stack_widget = QStackedWidget()
        v.addWidget(self.stack_widget, 1)

        self.empty_host = QWidget()
        self.empty_layout = QVBoxLayout(self.empty_host)
        self.empty_layout.setContentsMargins(0, 0, 0, 0)
        self.stack_widget.addWidget(self.empty_host)

        self.content = QWidget()
        content = QHBoxLayout(self.content)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(14)
        left = QVBoxLayout()
        left.setSpacing(12)
        tree_frame, tree_body = panel("Treemap", "Click a rectangle to go deeper.")
        self.treemap = Treemap()
        self.treemap.node_clicked.connect(self._tree_clicked)
        tree_body.addWidget(self.treemap)
        left.addWidget(tree_frame, 3)

        self.tabs = QTabWidget()
        self.table = make_table(["Name", "Kind", "Size", "Files", "Share"], stretch=0)
        self.table.cellDoubleClicked.connect(self._row_double_clicked)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.tabs.addTab(self.table, "Contents")
        types = QWidget()
        tv = QVBoxLayout(types)
        tv.setContentsMargins(12, 12, 12, 12)
        self.type_bars = BarList()
        tv.addWidget(self.type_bars)
        self.tabs.addTab(types, "File types")
        left.addWidget(self.tabs, 2)
        content.addLayout(left, 5)

        files_frame, files_body = panel("Largest files", "Below the current folder.")
        self.files_table = make_table(["File", "Folder", "Size"], stretch=0)
        file_header = self.files_table.horizontalHeader()
        file_header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        file_header.setSectionResizeMode(1, QHeaderView.Stretch)
        file_header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.files_table.cellDoubleClicked.connect(self._file_double_clicked)
        files_body.addWidget(self.files_table)
        content.addWidget(files_frame, 3)
        self.stack_widget.addWidget(self.content)

        self.ctx.data_changed.connect(self._refresh_if_visible)
        self.ctx.root_changed.connect(lambda _r: self._refresh_if_visible())
        self.ctx.scan.running_changed.connect(lambda running: self.scan_btn.setEnabled(not running))

    # ------------------------------------------------------------------ scan
    def _scan(self) -> None:
        if self.root and not self.ctx.scan.start(self.root):
            self.index_label.setText("A scan is already running.")

    # -------------------------------------------------------------- navigation
    def _reset(self, root: str) -> None:
        self.root = root
        idx = FileIndex(self.ctx.db)
        self.root_id = idx.root_id(root)
        self.stack = [(self.root_id, os.path.basename(root.rstrip("/\\")) or root)] \
            if self.root_id is not None else []

    def _up(self) -> None:
        if len(self.stack) > 1:
            self.stack.pop()
            self._load_current()
        self._update_buttons()

    def _tree_clicked(self, node_id: int) -> None:
        entry = next((c for c in self.children if c[0] == node_id), None)
        if entry is None:
            return
        if entry[2]:
            self.stack.append((entry[0], entry[1]))
            self._load_current()
        else:
            self._select_child(entry[0])

    def _row_double_clicked(self, row: int, _col: int) -> None:
        item = self.table.item(row, 0)
        if item is None:
            return
        node_id = item.data(Qt.UserRole + 10)
        entry = next((c for c in self.children if c[0] == node_id), None)
        if entry and entry[2]:
            self.stack.append((entry[0], entry[1]))
            self._load_current()

    def _file_double_clicked(self, row: int, _col: int) -> None:
        item = self.files_table.item(row, 0)
        if item is not None:
            open_containing_folder(item.data(Qt.UserRole + 10) or "")

    def _selected_child_id(self) -> int | None:
        row = self.table.currentRow()
        if row < 0 or self.table.item(row, 0) is None:
            return None
        return self.table.item(row, 0).data(Qt.UserRole + 10)

    def _select_child(self, node_id: int) -> None:
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None and item.data(Qt.UserRole + 10) == node_id:
                self.table.selectRow(row)
                return

    def _open_selected(self) -> None:
        node_id = self._selected_child_id()
        if node_id is None:
            return
        entry = next((c for c in self.children if c[0] == node_id), None)
        if entry and entry[2]:
            self.stack.append((node_id, entry[1]))
            self._load_current()
        elif entry:
            path = FileIndex(self.ctx.db).node_path(node_id)
            open_containing_folder(path)

    def _child_name(self, node_id: int) -> str:
        info = FileIndex(self.ctx.db).node_info(node_id)
        return info[1] if info else str(node_id)

    def _update_buttons(self) -> None:
        self.up_btn.setEnabled(len(self.stack) > 1)
        self.open_btn.setEnabled(self._selected_child_id() is not None)

    # ------------------------------------------------------------------- data
    def on_show(self) -> None:
        root = self.ctx.root
        if root:
            if root != self.root or self.root_id is None:
                self._reset(root)
        else:
            self.root = ""
            self.root_id = None
        self._load_current()

    def _refresh_if_visible(self) -> None:
        if self.isVisible():
            self.on_show()

    def _build_empty(self) -> None:
        while self.empty_layout.count():
            item = self.empty_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if not self.ctx.root:
            state = EmptyState("No location indexed yet",
                               "Scan a drive or a folder from the Dashboard. This view never "
                               "modifies or deletes files.",
                               "Go to Dashboard", lambda: self.ctx.navigate.emit(0))
        else:
            state = EmptyState("This location is not indexed",
                               "Run a read-only scan to build the folder tree for "
                               f"{self.ctx.root}.",
                               "Scan now", lambda: self.ctx.scan.start(self.ctx.root))
        self.empty_layout.addWidget(state)

    def _load_current(self) -> None:
        if not self.ctx.root:
            self.root = ""
            self.root_id = None
            self._build_empty()
            self.stack_widget.setCurrentWidget(self.empty_host)
            self.index_label.setText("")
            return
        idx = FileIndex(self.ctx.db)
        if self.root != self.ctx.root or self.root_id is None:
            self._reset(self.ctx.root)
        if self.root_id is None:
            self._build_empty()
            self.stack_widget.setCurrentWidget(self.empty_host)
            self.index_label.setText("No index for this location yet.")
            return
        if not self.stack:
            self._reset(self.root)
        current_id = self.stack[-1][0]
        if idx.node_info(current_id) is None:
            self._reset(self.root)
            if self.root_id is None:
                self._build_empty()
                self.stack_widget.setCurrentWidget(self.empty_host)
                return
            current_id = self.stack[-1][0]

        self.stack_widget.setCurrentWidget(self.content)
        gen = idx.last_generation(self.root)
        if gen and gen[1]:
            self.index_label.setText(
                f"{self.root} · index updated {relative_time(gen[1])} · "
                "sizes are logical bytes and count hard-linked data once")
        else:
            self.index_label.setText(f"{self.root} · index is incomplete or missing")
        self._build_crumbs()

        children = idx.children_totals(current_id, limit=500)
        self.children = children
        _files, total, _alloc = idx.subtree_stats(current_id)
        total = max(total, 1)
        self.treemap.set_theme(self.ctx.settings.theme)
        self.treemap.set_items([(cid, name, size, is_dir)
                                for cid, name, is_dir, size, _f in children])
        rows = []
        for cid, name, is_dir, size, files in children:
            rows.append([name, "Folder" if is_dir else "File",
                         (size, human_size(size)), files,
                         (size, f"{size / total * 100:.1f}%")])
        fill_table(self.table, rows, row_tags=[child[0] for child in children])
        self.table.sortByColumn(2, Qt.DescendingOrder)
        largest = idx.largest_files_under(current_id, limit=80)
        files_rows = []
        for path, size in largest:
            files_rows.append([os.path.basename(path), os.path.dirname(path),
                               (size, human_size(size))])
        fill_table(self.files_table, files_rows, row_tags=[path for path, _size in largest])
        self.files_table.sortByColumn(2, Qt.DescendingOrder)

        latest = self.ctx.latest_scan()
        if latest:
            cats = self.ctx.db.categories(latest[0])
            self.type_bars.set_data([(c, b, human_size(b)) for c, b, _f in cats[:10]])
        else:
            self.type_bars.set_data([])
        self._update_buttons()

    def _build_crumbs(self) -> None:
        while self.crumbs.count():
            item = self.crumbs.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for depth, (node_id, name) in enumerate(self.stack):
            label = name if depth else (name or self.root)
            btn = QPushButton(label)
            btn.setProperty("flat", True)
            btn.setToolTip(self.root if depth == 0 else name)
            btn.clicked.connect(lambda _checked=False, d=depth: self._jump(d))
            self.crumbs.addWidget(btn)
            if depth < len(self.stack) - 1:
                sep = QLabel("›")
                sep.setObjectName("Faint")
                self.crumbs.addWidget(sep)
        self.crumbs.addStretch()

    def _jump(self, depth: int) -> None:
        del self.stack[depth + 1:]
        self._load_current()

    def apply_theme(self, theme: str) -> None:
        self.treemap.set_theme(theme)
