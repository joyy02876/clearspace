"""Application bootstrap: one QApplication, one local database, one window."""
from __future__ import annotations

import sqlite3
import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from . import __version__
from .core.database import Database
from .paths import database_path
from .ui.main_window import MainWindow
from .ui.state import AppContext


def run() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("CLEARSPACE")
    app.setApplicationDisplayName("CLEARSPACE")
    app.setOrganizationName("CLEARSPACE")
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")

    path = database_path()
    try:
        db = Database(path)
    except sqlite3.Error as exc:
        QMessageBox.critical(
            None, "CLEARSPACE",
            f"The database could not be opened:\n\n{path}\n\n{exc}\n\n"
            "Move the file aside to start with a fresh database; your scanned files are not "
            "affected.")
        return 1

    ctx = AppContext(db)
    window = MainWindow(ctx)
    window.show()
    code = app.exec()
    return code
