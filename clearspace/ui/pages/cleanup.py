from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTextEdit,
    QVBoxLayout,
)

from ...core.cleanup import CleanupCheck, preview
from ...core.formatting import human_size
from ...evidence.models import Classification, Recommendation
from ...recommend.engine import load_recommendations, summarize
from ..state import AppContext
from ..tasks import run_task
from ..theme import colors
from ..widgets import Card, make_table
from .base import Page, button, header, muted, open_containing_folder, panel, primary


class CleanupPage(Page):
    def __init__(self, ctx: AppContext, parent=None) -> None:
        super().__init__(ctx, parent)
        self._recs: list[Recommendation] = []
        self._checks: dict[tuple[str, str], CleanupCheck] = {}
        self._validation_result = ""
        self._loading = False
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 22, 26, 22)
        v.setSpacing(14)

        head, actions = header(
            "Cleanup Center",
            "Recommendations are estimates from transparent rules. Re-validate them here; "
            "nothing is deleted in this version.")
        self.filter = QComboBox()
        self.filter.addItems(["All", Classification.SAFE.value, Classification.REVIEW.value,
                              Classification.PROTECTED.value])
        self.filter.setMinimumWidth(170)
        self.filter.currentIndexChanged.connect(self._populate)
        self.safe_btn = button("Select safe")
        self.safe_btn.clicked.connect(self._select_safe)
        self.clear_btn = button("Clear")
        self.clear_btn.clicked.connect(self._clear)
        self.validate_btn = primary("Validate selected")
        self.validate_btn.clicked.connect(self._validate)
        actions.addWidget(QLabel("Show:"))
        actions.addWidget(self.filter)
        actions.addWidget(self.safe_btn)
        actions.addWidget(self.clear_btn)
        actions.addWidget(self.validate_btn)
        v.addWidget(head)

        self.banner = QLabel(
            "Read-only preview. Cleanup execution, Recycle Bin moves and quarantine are not "
            "enabled in this version. Validation only re-reads metadata and sizes.")
        self.banner.setObjectName("BannerWarn")
        self.banner.setWordWrap(True)
        v.addWidget(self.banner)

        cards = QHBoxLayout()
        cards.setSpacing(14)
        self.safe_card = Card("Safe to clean", "—", "No recommendations yet.")
        self.review_card = Card("Review required", "—", "Needs your judgement.")
        self.selected_card = Card("Selected", "—", "Nothing selected.")
        for card in (self.safe_card, self.review_card, self.selected_card):
            cards.addWidget(card)
        v.addLayout(cards)

        split = QHBoxLayout()
        split.setSpacing(14)
        table_frame, table_body = panel(
            "Recommendations", "Tick items to include them in a validation preview. Paths are "
            "relative to the scan root; hover for the full path.")
        self.table = make_table(["Keep", "Location", "Class", "Size", "Validation"])
        header_view = self.table.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header_view.setSectionResizeMode(1, QHeaderView.Stretch)
        for column in (2, 3, 4):
            header_view.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        self.table.itemChanged.connect(self._item_changed)
        self.table.itemSelectionChanged.connect(self._selected)
        table_body.addWidget(self.table, 1)
        self.summary = muted("")
        table_body.addWidget(self.summary)
        split.addWidget(table_frame, 5)

        detail_frame, detail_body = panel("Why this was suggested", "Select a row.")
        self.detail = QTextEdit()
        self.detail.setReadOnly(True)
        detail_body.addWidget(self.detail, 1)
        row = QHBoxLayout()
        self.open_btn = button("Show folder")
        self.open_btn.clicked.connect(self._open_selected)
        row.addWidget(self.open_btn)
        row.addStretch()
        detail_body.addLayout(row)
        split.addWidget(detail_frame, 4)
        v.addLayout(split, 1)

        self.ctx.data_changed.connect(self._refresh_if_visible)
        self.ctx.root_changed.connect(lambda _r: self._refresh_if_visible())

    # ------------------------------------------------------------------- load
    def on_show(self) -> None:
        self._load()

    def _refresh_if_visible(self) -> None:
        if self.isVisible():
            self._load()

    def _load(self) -> None:
        root = self.ctx.root
        self._recs = load_recommendations(self.ctx.db, root) if root else []
        self._checks.clear()
        self._validation_result = ""
        self._populate()
        s = summarize(self._recs)
        safe, review = s[Classification.SAFE], s[Classification.REVIEW]
        self.safe_card.set(human_size(safe[1]) if safe[0] else "—",
                           f"{safe[0]} item(s) with a transparent, low-risk rule.")
        self.review_card.set(human_size(review[1]) if review[0] else "—",
                             f"{review[0]} item(s) that need your judgement.")
        if not root:
            self.summary.setText("Scan a location first. An empty list never means the disk is clean.")

    def _visible(self) -> list[Recommendation]:
        want = self.filter.currentText()
        return [r for r in self._recs
                if want == "All" or r.classification.value == want]

    def _populate(self) -> None:
        self._validation_result = ""
        self._loading = True
        recs = self._visible()
        table = self.table
        table.setSortingEnabled(False)
        table.setRowCount(len(recs))
        c = colors(self.ctx.settings.theme)
        for row, rec in enumerate(recs):
            keep = table_item(checkbox=rec.classification is not Classification.PROTECTED,
                              checked=rec.classification is Classification.SAFE)
            table.setItem(row, 0, keep)
            path = table_item(text=short_path(rec.path, self.ctx.root))
            path.setData(Qt.UserRole, rec.size_bytes)
            path.setData(Qt.UserRole + 10, row)
            path.setData(Qt.UserRole + 11, rec.path)
            path.setToolTip(rec.path)
            table.setItem(row, 1, path)
            cls = table_item(text=class_label(rec.classification))
            cls.setData(Qt.UserRole, rec.classification.value)
            cls.setToolTip(f"{rec.classification.value} · confidence "
                           f"{int(rec.confidence * 100)}%")
            cls.setForeground(QColor(c["green"] if rec.classification is Classification.SAFE else
                                     c["amber"] if rec.classification is Classification.REVIEW else
                                     c["red"]))
            table.setItem(row, 2, cls)
            size = table_item(text=rec.size_text)
            size.setData(Qt.UserRole, rec.size_bytes)
            table.setItem(row, 3, size)
            status = table_item(text="Not validated")
            status.setForeground(QColor(c["muted"]))
            table.setItem(row, 4, status)
        self._loading = False
        table.setSortingEnabled(True)
        table.sortByColumn(3, Qt.DescendingOrder)
        if table.rowCount():
            table.selectRow(0)
            self._selected()
        self._update_summary()

    def _checked(self) -> list[Recommendation]:
        out: list[Recommendation] = []
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            path = self.table.item(row, 1)
            if item and path and item.checkState() == Qt.Checked:
                idx = path.data(Qt.UserRole + 10)
                recs = self._visible()
                if idx is not None and 0 <= idx < len(recs):
                    out.append(recs[idx])
        return out

    def _update_summary(self) -> None:
        chosen = self._checked()
        total = sum(r.size_bytes for r in chosen)
        self.selected_card.set(human_size(total) if chosen else "—",
                               f"{len(chosen)} item(s) selected.")
        if self._checks:
            bad = sum(1 for r in chosen
                      if self._checks.get((r.path, r.rule_id))
                      and not self._checks[(r.path, r.rule_id)].selectable)
            text = f"{len(chosen)} selected · {human_size(total)} · {bad} cannot be previewed"
        else:
            text = f"{len(chosen)} selected · {human_size(total)}"
        if self._validation_result:
            text = f"{text} · {self._validation_result}"
        self.summary.setText(text)

    def _item_changed(self, item) -> None:
        if self._loading:
            return
        if item.column() == 0:
            self._update_summary()

    def _select_safe(self) -> None:
        self._loading = True
        for row in range(self.table.rowCount()):
            cell = self.table.item(row, 0)
            cls = self.table.item(row, 2)
            if cell and cls and cls.data(Qt.UserRole) == Classification.SAFE.value:
                if cell.flags() & Qt.ItemIsUserCheckable:
                    cell.setCheckState(Qt.Checked)
        self._loading = False
        self._update_summary()

    def _clear(self) -> None:
        self._loading = True
        for row in range(self.table.rowCount()):
            cell = self.table.item(row, 0)
            if cell and cell.flags() & Qt.ItemIsUserCheckable:
                cell.setCheckState(Qt.Unchecked)
        self._loading = False
        self._update_summary()

    # --------------------------------------------------------------- validate
    def _validate(self) -> None:
        chosen = self._checked()
        if not chosen:
            self.summary.setText("Select at least one item first.")
            return
        self.validate_btn.setEnabled(False)
        self.summary.setText(f"Re-reading metadata for {len(chosen)} item(s)…")

        def work():
            return preview(chosen)

        run_task(self, work, self._validated, on_error=self._validation_failed)

    def _validated(self, checks: list[CleanupCheck]) -> None:
        self.validate_btn.setEnabled(True)
        c = colors(self.ctx.settings.theme)
        for check in checks:
            self._checks[(check.rec.path, check.rec.rule_id)] = check
            for row in range(self.table.rowCount()):
                path_item = self.table.item(row, 1)
                if path_item is None or path_item.data(Qt.UserRole + 11) != check.rec.path:
                    continue
                status = self.table.item(row, 4)
                if status is None:
                    continue
                tone = {"ok": c["green"], "changed": c["amber"], "huge": c["amber"]}.get(
                    check.status, c["red"])
                status.setText(status_label(check))
                status.setForeground(QColor(tone))
                status.setToolTip(check.message)
                if not check.selectable:
                    keep = self.table.item(row, 0)
                    if keep is not None and keep.flags() & Qt.ItemIsUserCheckable:
                        keep.setCheckState(Qt.Unchecked)
        ok = sum(1 for c2 in checks if c2.status in ("ok", "huge"))
        changed = sum(1 for c2 in checks if c2.status == "changed")
        bad = len(checks) - ok - changed
        self._validation_result = (
            f"Validated {len(checks)}: {ok} unchanged, {changed} changed, {bad} blocked. "
            "Nothing was deleted. A future cleanup stage would re-validate again immediately "
            "before acting.")
        self._update_summary()

    def _validation_failed(self, message: str) -> None:
        self.validate_btn.setEnabled(True)
        self.summary.setText(f"Validation failed: {message}")

    # ---------------------------------------------------------------- details
    def _selected(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        path_item = self.table.item(row, 1)
        idx = path_item.data(Qt.UserRole + 10) if path_item else None
        recs = self._visible()
        if idx is None or idx >= len(recs):
            return
        rec = recs[idx]
        evidence = "\n".join(f"  • {e}" for e in rec.evidence)
        lines = [
            f"{rec.title}  [{rec.classification.value}, confidence {int(rec.confidence * 100)}%]",
            rec.path,
            "",
            rec.explanation,
            "",
            f"Risks: {rec.risks}",
            f"Suggested action: {rec.action}",
            "",
            "Evidence:",
            evidence,
            "",
            "Confidence is a fixed trust level for the matching rule, not a probability. "
            "Files may have changed since the scan; validate again before any future cleanup.",
        ]
        self.detail.setPlainText("\n".join(lines))
        self.open_btn.setEnabled(True)

    def _open_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        path_item = self.table.item(row, 1)
        if path_item:
            open_containing_folder(path_item.data(Qt.UserRole + 11) or path_item.text())


def table_item(text: str = "", checkbox: bool = False, checked: bool = False):
    from PySide6.QtWidgets import QTableWidgetItem
    item = QTableWidgetItem(text)
    item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
    if checkbox:
        item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
        item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
    return item


def short_path(path: str, root: str | None) -> str:
    if not root:
        return path
    prefix = root.rstrip("/\\") + os.sep
    return path[len(prefix):] if path.startswith(prefix) else path


def class_label(classification: Classification) -> str:
    return {
        Classification.SAFE: "Safe",
        Classification.REVIEW: "Review",
        Classification.PROTECTED: "Protected",
    }.get(classification, classification.value)


def status_label(check: CleanupCheck) -> str:
    return {
        "ok": "Still matches",
        "changed": "Changed",
        "missing": "Gone",
        "reparse": "Now a link",
        "protected": "Protected",
        "unreadable": "Unreadable",
        "huge": "Very large",
    }.get(check.status, check.status)
