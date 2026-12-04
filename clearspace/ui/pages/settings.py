from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QSpinBox,
    QVBoxLayout,
)

from ...core.settings import AppSettings
from .base import Page, button, header, muted, open_containing_folder, panel, primary


class SettingsPage(Page):
    def __init__(self, ctx, parent=None) -> None:
        super().__init__(ctx, parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 22, 26, 22)
        v.setSpacing(14)

        head, actions = header(
            "Settings",
            "Preferences are stored locally in the CLEARSPACE database. Changing them never "
            "touches your files.")
        self.restore_btn = button("Restore defaults")
        self.restore_btn.clicked.connect(self._restore_defaults)
        actions.addWidget(self.restore_btn)
        v.addWidget(head)

        top = QHBoxLayout()
        top.setSpacing(14)
        theme_frame, theme_body = panel("Appearance", "Applied immediately to every page.")
        row = QHBoxLayout()
        row.addWidget(QLabel("Theme"))
        self.theme = QComboBox()
        self.theme.addItem("Dark", "dark")
        self.theme.addItem("Light", "light")
        self.theme.setCurrentIndex(max(0, self.theme.findData(self.ctx.settings.theme)))
        self.theme.currentIndexChanged.connect(self._theme_changed)
        row.addWidget(self.theme, 1)
        theme_body.addLayout(row)
        theme_body.addWidget(muted("Both themes use the same information; colour is only used "
                                   "for classification and severity."))
        theme_body.addStretch()
        top.addWidget(theme_frame, 1)

        dup_frame, dup_body = panel(
            "Duplicate default", "Used as the starting value on the Duplicate Finder page.")
        drow = QHBoxLayout()
        self.min_spin = QSpinBox()
        self.min_spin.setRange(1, 1024)
        self.min_spin.setSuffix(" MB")
        self.min_spin.setValue(self.ctx.settings.duplicate_min_mb)
        self.min_spin.valueChanged.connect(self._min_changed)
        drow.addWidget(self.min_spin)
        drow.addStretch()
        dup_body.addLayout(drow)
        dup_body.addWidget(muted("Smaller files are ignored by the duplicate scan; they are never "
                                 "deleted."))
        dup_body.addStretch()
        top.addWidget(dup_frame, 1)
        v.addLayout(top)

        ex_frame, ex_body = panel(
            "Scan exclusions",
            "Patterns are applied to the next scan. A pattern with a slash matches the full path "
            "(and everything below it); a bare pattern matches the file or folder name, e.g. "
            "*.iso.")
        self.exclusions = QListWidget()
        self.exclusions.setMaximumHeight(112)
        ex_body.addWidget(self.exclusions)
        add_row = QHBoxLayout()
        self.pattern = QLineEdit()
        self.pattern.setPlaceholderText("e.g. *.iso or /Users/me/Archive")
        self.pattern.returnPressed.connect(self._add_pattern)
        add_btn = primary("Add pattern")
        add_btn.clicked.connect(self._add_pattern)
        self.remove_btn = button("Remove selected")
        self.remove_btn.clicked.connect(self._remove_pattern)
        add_row.addWidget(self.pattern, 1)
        add_row.addWidget(add_btn)
        add_row.addWidget(self.remove_btn)
        ex_body.addLayout(add_row)
        v.addWidget(ex_frame)

        data_frame, data_body = panel("Local data", "Everything CLEARSPACE stores lives in one "
                                                     "SQLite database on this computer.")
        self.data_path = QLabel("")
        self.data_path.setObjectName("Muted")
        self.data_path.setWordWrap(True)
        self.data_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        data_body.addWidget(self.data_path)
        stats = QHBoxLayout()
        self.db_size = QLabel("")
        self.db_size.setObjectName("Section")
        self.nodes = QLabel("")
        self.nodes.setObjectName("Section")
        stats.addWidget(self.db_size)
        stats.addSpacing(18)
        stats.addWidget(self.nodes)
        stats.addStretch()
        data_body.addLayout(stats)
        buttons = QHBoxLayout()
        open_btn = button("Open data folder")
        open_btn.clicked.connect(lambda: open_containing_folder(self.ctx.db.path))
        self.check_btn = button("Check database integrity")
        self.check_btn.clicked.connect(self._integrity)
        buttons.addWidget(open_btn)
        buttons.addWidget(self.check_btn)
        buttons.addStretch()
        data_body.addLayout(buttons)
        v.addWidget(data_frame)

        safety_frame, safety_body = panel(
            "How CLEARSPACE handles data",
            "Read-only by design: it records metadata, computes hashes locally, and asks before "
            "any action that changes its own database. It does not delete files, run scanned "
            "programs, or send information anywhere. Windows-only checks report themselves as "
            "unavailable on other platforms rather than guessing.")
        safety_body.addWidget(muted(
            "Removing index metadata from History leaves your files untouched and can be undone "
            "by scanning again."))
        v.addWidget(safety_frame)
        v.addStretch()

        self.ctx.theme_changed.connect(self._external_theme)
        self._load_exclusions()
        self._refresh_data_info()

    def on_show(self) -> None:
        self._refresh_data_info()

    # ------------------------------------------------------------------ theme
    def _theme_changed(self) -> None:
        theme = self.theme.currentData()
        if theme and theme != self.ctx.settings.theme:
            self.ctx.set_theme(theme)

    def _external_theme(self, theme: str) -> None:
        index = self.theme.findData(theme)
        if index >= 0 and index != self.theme.currentIndex():
            self.theme.blockSignals(True)
            self.theme.setCurrentIndex(index)
            self.theme.blockSignals(False)

    # --------------------------------------------------------------- duplicates
    def _min_changed(self, value: int) -> None:
        if self.ctx.settings.duplicate_min_mb != int(value):
            self.ctx.settings.duplicate_min_mb = int(value)
            self.ctx.save_settings()

    # --------------------------------------------------------------- exclusions
    def _load_exclusions(self) -> None:
        self.exclusions.clear()
        for pattern in self.ctx.settings.exclusions:
            self.exclusions.addItem(pattern)
        if not self.ctx.settings.exclusions:
            self.exclusions.addItem("No exclusions configured.")
            self.exclusions.item(0).setFlags(Qt.NoItemFlags)

    def _add_pattern(self) -> None:
        pattern = self.pattern.text().strip()
        if not pattern:
            return
        if any(pattern.lower() == existing.lower() for existing in self.ctx.settings.exclusions):
            self.pattern.clear()
            return
        self.ctx.settings.exclusions.append(pattern)
        self.ctx.save_settings()
        self.pattern.clear()
        self._load_exclusions()

    def _remove_pattern(self) -> None:
        item = self.exclusions.currentItem()
        if item is None or not (item.flags() & Qt.ItemIsSelectable):
            return
        text = item.text()
        self.ctx.settings.exclusions = [p for p in self.ctx.settings.exclusions if p != text]
        self.ctx.save_settings()
        self._load_exclusions()

    # -------------------------------------------------------------------- data
    def _refresh_data_info(self) -> None:
        db_path = self.ctx.db.path
        try:
            size = os.path.getsize(db_path)
        except OSError:
            size = 0
        self.data_path.setText(f"Database: {db_path}")
        self.db_size.setText(f"{size / 1024 / 1024:.1f} MB on disk")
        roots = self.ctx.db.conn.execute(
            "SELECT COUNT(DISTINCT root_id), COUNT(*) FROM file_nodes "
            "WHERE deleted_gen IS NULL").fetchone()
        files = self.ctx.db.conn.execute(
            "SELECT COUNT(*) FROM file_nodes WHERE deleted_gen IS NULL AND is_dir=0").fetchone()[0]
        self.nodes.setText(f"{roots[0]:,} indexed root(s) · {files:,} files tracked")

    def _integrity(self) -> None:
        self.check_btn.setEnabled(False)
        try:
            ok = self.ctx.db.integrity_ok()
        finally:
            self.check_btn.setEnabled(True)
        QMessageBox.information(
            self, "Database integrity",
            "SQLite integrity check passed." if ok else
            "The integrity check reported a problem. Back up the database before continuing; "
            "your files on disk are not affected.")

    # ------------------------------------------------------------------ restore
    def _restore_defaults(self) -> None:
        answer = QMessageBox.question(
            self, "Restore defaults",
            "Reset theme, exclusions and duplicate minimum size? Your scans, index and files are "
            "kept.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        defaults = AppSettings(last_root=self.ctx.settings.last_root)
        self.ctx.settings.theme = defaults.theme
        self.ctx.settings.exclusions = defaults.exclusions
        self.ctx.settings.duplicate_min_mb = defaults.duplicate_min_mb
        self.ctx.save_settings()
        self.theme.blockSignals(True)
        self.theme.setCurrentIndex(self.theme.findData(defaults.theme))
        self.theme.blockSignals(False)
        self.ctx.theme_changed.emit(defaults.theme)
        self.min_spin.blockSignals(True)
        self.min_spin.setValue(defaults.duplicate_min_mb)
        self.min_spin.blockSignals(False)
        self._load_exclusions()
