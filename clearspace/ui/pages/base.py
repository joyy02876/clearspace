from __future__ import annotations

import os
import time

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..state import AppContext


class Page(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setObjectName("Page")

    def on_show(self) -> None:
        pass

    def on_hide(self) -> None:
        pass

    def apply_theme(self, theme: str) -> None:
        pass


def header(title: str, subtitle: str) -> tuple[QWidget, QHBoxLayout]:
    widget = QWidget()
    row = QHBoxLayout(widget)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(12)
    text = QVBoxLayout()
    text.setSpacing(2)
    name = QLabel(title)
    name.setObjectName("PageTitle")
    sub = QLabel(subtitle)
    sub.setObjectName("PageSub")
    sub.setWordWrap(True)
    text.addWidget(name)
    text.addWidget(sub)
    row.addLayout(text, 1)
    actions = QHBoxLayout()
    actions.setSpacing(8)
    row.addLayout(actions)
    return widget, actions


def panel(title: str, subtitle: str = "") -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setProperty("card", True)
    outer = QVBoxLayout(frame)
    outer.setContentsMargins(18, 16, 18, 16)
    outer.setSpacing(10)
    heading = QLabel(title)
    heading.setObjectName("Section")
    outer.addWidget(heading)
    if subtitle:
        sub = QLabel(subtitle)
        sub.setObjectName("Muted")
        sub.setWordWrap(True)
        outer.addWidget(sub)
    body = QVBoxLayout()
    body.setSpacing(8)
    outer.addLayout(body)
    return frame, body


def primary(text: str) -> QPushButton:
    button = QPushButton(text)
    button.setProperty("primary", True)
    return button


def button(text: str) -> QPushButton:
    return QPushButton(text)


def muted(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("Muted")
    label.setWordWrap(True)
    return label


def open_containing_folder(path: str) -> None:
    """Open Explorer/Finder on the item's parent. Never opens or runs the item itself."""
    if not path:
        return
    folder = path if os.path.isdir(path) else os.path.dirname(path)
    if folder and os.path.isdir(folder):
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))


def format_timestamp(ts: float | None) -> str:
    if not ts:
        return "—"
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))
