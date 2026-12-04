"""Reusable, theme-aware widgets used by every page."""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .theme import colors


def repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def h_line() -> QFrame:
    line = QFrame()
    line.setProperty("sep", True)
    line.setFixedHeight(1)
    return line


def pill(text: str, kind: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName({"warn": "PillWarn", "danger": "PillDanger"}.get(kind, "Pill"))
    label.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
    return label


def class_pill(classification: str) -> QLabel:
    kind = {"SAFE TO CLEAN": "", "REVIEW REQUIRED": "warn", "PROTECTED": "danger"}.get(
        classification, "")
    return pill(classification, kind)


class Card(QFrame):
    def __init__(self, title: str, value: str = "—", caption: str = "",
                 accent: str | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("card", True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(6)
        self.title = QLabel(title)
        self.title.setObjectName("CardTitle")
        self.value = QLabel(value)
        self.value.setObjectName("CardValue")
        self.caption = QLabel(caption)
        self.caption.setObjectName("CardCaption")
        self.caption.setWordWrap(True)
        layout.addWidget(self.title)
        layout.addWidget(self.value)
        layout.addWidget(self.caption)
        self.bar = QProgressBar()
        self.bar.setProperty("thin", True)
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setVisible(False)
        layout.addWidget(self.bar)
        layout.addStretch()
        self.accent = accent

    def set(self, value: str | None = None, caption: str | None = None,
            progress: float | None = None) -> None:
        if value is not None:
            self.value.setText(value)
        if caption is not None:
            self.caption.setText(caption)
        if progress is not None:
            self.bar.setVisible(progress >= 0)
            if progress >= 0:
                self.bar.setValue(int(max(0.0, min(100.0, progress))))


class BarList(QWidget):
    """Horizontal labelled bars for category breakdowns."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(9)

    def set_data(self, rows: list[tuple[str, int, str]]) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if not rows:
            empty = QLabel("No data yet.")
            empty.setObjectName("Muted")
            self._layout.addWidget(empty)
            self._layout.addStretch()
            return
        top = max(r[1] for r in rows) or 1
        for label, value, text in rows:
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(10)
            name = QLabel(label)
            name.setFixedWidth(112)
            bar = QProgressBar()
            bar.setProperty("thin", True)
            bar.setRange(0, 1000)
            bar.setValue(int(value / top * 1000))
            bar.setTextVisible(False)
            amount = QLabel(text)
            amount.setObjectName("Muted")
            amount.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            amount.setFixedWidth(84)
            h.addWidget(name)
            h.addWidget(bar, 1)
            h.addWidget(amount)
            self._layout.addWidget(row)
        self._layout.addStretch()


class EmptyState(QWidget):
    def __init__(self, title: str, hint: str, action: str | None = None,
                 on_action: Callable[[], None] | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(28, 44, 28, 44)
        v.setSpacing(8)
        v.addStretch()
        t = QLabel(title)
        t.setObjectName("Section")
        t.setAlignment(Qt.AlignCenter)
        h = QLabel(hint)
        h.setObjectName("Muted")
        h.setWordWrap(True)
        h.setAlignment(Qt.AlignCenter)
        v.addWidget(t)
        v.addWidget(h)
        if action and on_action:
            b = QPushButton(action)
            b.setProperty("primary", True)
            b.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
            b.clicked.connect(on_action)
            wrap = QHBoxLayout()
            wrap.addStretch()
            wrap.addWidget(b)
            wrap.addStretch()
            v.addSpacing(6)
            v.addLayout(wrap)
        v.addStretch()


class SortItem(QTableWidgetItem):
    def __lt__(self, other: QTableWidgetItem) -> bool:  # type: ignore[override]
        a, b = self.data(Qt.UserRole), other.data(Qt.UserRole)
        if a is not None and b is not None:
            try:
                return a < b
            except TypeError:
                pass
        return self.text() < other.text()


def make_table(headers: list[str], stretch: int = 0, select_rows: bool = True) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QTableWidget.NoEditTriggers)
    table.setSelectionBehavior(QTableWidget.SelectRows if select_rows else QTableWidget.SelectItems)
    table.setSelectionMode(QTableWidget.SingleSelection)
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    table.setSortingEnabled(False)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(34)
    header = table.horizontalHeader()
    header.setHighlightSections(False)
    header.setSectionResizeMode(QHeaderView.ResizeToContents)
    if headers:
        header.setSectionResizeMode(stretch, QHeaderView.Stretch)
    return table


def fill_table(table: QTableWidget, rows: list[list], icon_col: int | None = None,
               icon_for: Callable[[int], object] | None = None,
               row_tags: list | None = None) -> None:
    table.setSortingEnabled(False)
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            item = SortItem()
            if isinstance(value, tuple):
                item.setData(Qt.UserRole, value[0])
                item.setText(str(value[1]))
            else:
                item.setText(str(value))
                if isinstance(value, (int, float)):
                    item.setData(Qt.UserRole, value)
            table.setItem(r, c, item)
        if icon_col is not None and icon_for is not None and table.item(r, icon_col):
            icon = icon_for(r)
            if icon:
                table.item(r, icon_col).setIcon(icon)
    if row_tags is not None:
        for r, tag in enumerate(row_tags):
            item = table.item(r, 0)
            if item is not None:
                item.setData(Qt.UserRole + 10, tag)
    table.setSortingEnabled(True)


class Treemap(QWidget):
    """Drillable storage treemap. Rectangles are laid out by area, nested by splitting."""
    node_clicked = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(230)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self._items: list[tuple[int, str, int, bool]] = []
        self._rects: list[tuple[QRectF, tuple[int, str, int, bool]]] = []
        self._hover = -1
        self._theme = "dark"

    def set_theme(self, theme: str) -> None:
        self._theme = theme
        self.update()

    def set_items(self, items: list[tuple[int, str, int, bool]]) -> None:
        self._items = sorted([i for i in items if i[2] > 0], key=lambda i: i[2], reverse=True)[:80]
        self._layout()

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._layout()

    def _layout(self) -> None:
        self._rects = []
        if not self._items or self.width() < 40 or self.height() < 40:
            return
        area = QRectF(0, 0, self.width(), self.height() - 0.5)
        self._split(self._items, area)

    def _split(self, items: list[tuple[int, str, int, bool]], rect: QRectF) -> None:
        if not items:
            return
        if len(items) == 1 or rect.width() < 26 or rect.height() < 22:
            for item in items:
                self._rects.append((rect.adjusted(1, 1, -1, -1), item))
            return
        total = sum(i[2] for i in items) or 1
        acc = 0
        cut = len(items)
        for idx, item in enumerate(items):
            acc += item[2]
            if acc >= total / 2 and idx < len(items) - 1:
                cut = idx + 1
                break
        left, right = items[:cut], items[cut:]
        ratio = (sum(i[2] for i in left) or 1) / total
        if rect.width() >= rect.height():
            w = rect.width() * ratio
            self._split(left, QRectF(rect.x(), rect.y(), max(1.0, w), rect.height()))
            self._split(right, QRectF(rect.x() + w, rect.y(), max(1.0, rect.width() - w),
                                      rect.height()))
        else:
            h = rect.height() * ratio
            self._split(left, QRectF(rect.x(), rect.y(), rect.width(), max(1.0, h)))
            self._split(right, QRectF(rect.x(), rect.y() + h, rect.width(),
                                      max(1.0, rect.height() - h)))

    def paintEvent(self, event) -> None:  # type: ignore[override]
        c = colors(self._theme)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QColor(c["surface2"]))
        if not self._rects:
            painter.setPen(QColor(c["muted"]))
            painter.drawText(self.rect(), Qt.AlignCenter, "Nothing to draw yet.")
            return
        base = QColor(c["accent"])
        total = sum(i[2] for _r, i in self._rects) or 1
        for idx, (rect, item) in enumerate(self._rects):
            _id, name, size, is_dir = item
            tone = QColor(base)
            tone.setAlpha(58 if is_dir else 34)
            if idx == self._hover:
                tone.setAlpha(min(150, tone.alpha() + 55))
            path = QPainterPath()
            path.addRoundedRect(rect.adjusted(1.5, 1.5, -1.5, -1.5), 5, 5)
            painter.fillPath(path, tone)
            painter.setPen(QPen(QColor(c["surface"]), 1))
            painter.drawPath(path)
            if rect.width() > 74 and rect.height() > 30:
                painter.setPen(QColor(c["text"]))
                font = QFont(painter.font())
                font.setPointSizeF(9.0)
                font.setBold(True)
                painter.setFont(font)
                fm = QFontMetrics(font)
                label = fm.elidedText(name, Qt.ElideMiddle, int(rect.width()) - 12)
                painter.drawText(rect.adjusted(7, 5, -5, -5), Qt.AlignTop | Qt.AlignLeft, label)
                painter.setPen(QColor(c["muted"]))
                small = QFont(font)
                small.setPointSizeF(8.2)
                small.setBold(False)
                painter.setFont(small)
                from ..core.formatting import human_size
                sub = f"{human_size(size)} · {size / total * 100:.0f}%"
                painter.drawText(rect.adjusted(7, 5, -5, -5), Qt.AlignBottom | Qt.AlignLeft, sub)

    def _index_at(self, x: float, y: float) -> int:
        for idx, (rect, _item) in enumerate(self._rects):
            if rect.contains(x, y):
                return idx
        return -1

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        hover = self._index_at(event.position().x(), event.position().y())
        if hover != self._hover:
            self._hover = hover
            idx = self._index_at(event.position().x(), event.position().y())
            if idx >= 0:
                _id, name, size, _d = self._rects[idx][1]
                from ..core.formatting import human_size
                self.setToolTip(f"{name}\n{human_size(size)}")
            else:
                self.setToolTip("")
            self.update()

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        idx = self._index_at(event.position().x(), event.position().y())
        if idx >= 0:
            self.node_clicked.emit(self._rects[idx][1][0])

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        self._hover = -1
        self.update()
