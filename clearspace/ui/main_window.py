"""Application shell: sidebar, page stack, theme and the read-only status bar.

Scanning and all other long-running work run on the global thread pool with their own database
connections; this window only reads and displays. No page has a path that deletes user files."""
from __future__ import annotations

from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from .pages import (
    ApplicationsPage,
    CleanupPage,
    DashboardPage,
    DuplicatesPage,
    HistoryPage,
    MonitorPage,
    SecurityPage,
    SettingsPage,
    StoragePage,
)
from .state import AppContext
from .theme import stylesheet
from .widgets import pill

NAV = [
    ("Overview", "Dashboard"),
    ("Data", "Storage Analyzer"),
    ("Data", "Applications"),
    ("Data", "Duplicate Finder"),
    ("Data", "Cleanup Center"),
    ("System", "Security Center"),
    ("System", "System Monitor"),
    ("System", "History"),
    ("App", "Settings"),
]


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._db_closed = False
        self.setWindowTitle(f"CLEARSPACE {__version__}")
        self.resize(1300, 850)
        self.setMinimumSize(1100, 720)

        self.pages = [
            DashboardPage(ctx),
            StoragePage(ctx),
            ApplicationsPage(ctx),
            DuplicatesPage(ctx),
            CleanupPage(ctx),
            SecurityPage(ctx),
            MonitorPage(ctx),
            HistoryPage(ctx),
            SettingsPage(ctx),
        ]
        self.stack = QStackedWidget()
        for page in self.pages:
            self.stack.addWidget(page)

        root = QWidget()
        root.setObjectName("Root")
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._sidebar())
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(root)
        self._build_status()

        self._group.idClicked.connect(self.go)
        self.ctx.navigate.connect(self.go)
        self.ctx.theme_changed.connect(self._apply_theme)
        self.ctx.root_changed.connect(self._root_status)
        self._shortcuts = [
            QShortcut(QKeySequence(f"Ctrl+{i + 1}"), self, activated=lambda i=i: self.go(i))
            for i in range(len(self.pages))
        ]

        self._apply_theme(self.ctx.settings.theme)
        self._group.button(0).setChecked(True)
        self.stack.setCurrentIndex(0)
        self.pages[0].on_show()
        self._root_status(self.ctx.root)

    # ------------------------------------------------------------------ sidebar
    def _sidebar(self) -> QWidget:
        side = QWidget()
        side.setObjectName("Sidebar")
        side.setFixedWidth(228)
        v = QVBoxLayout(side)
        v.setContentsMargins(16, 20, 16, 16)
        v.setSpacing(4)

        brand = QLabel("CLEARSPACE")
        brand.setObjectName("Brand")
        sub = QLabel("Storage intelligence")
        sub.setObjectName("BrandSub")
        v.addWidget(brand)
        v.addWidget(sub)
        v.addSpacing(18)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        current_section = ""
        for index, (section, label) in enumerate(NAV):
            if section != current_section:
                if current_section:
                    v.addSpacing(12)
                heading = QLabel(section.upper())
                heading.setObjectName("Faint")
                v.addWidget(heading)
                current_section = section
            button = QToolButton()
            button.setObjectName("NavButton")
            button.setText(label)
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.setMinimumHeight(34)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            self._group.addButton(button, index)
            v.addWidget(button)
        v.addStretch()

        v.addWidget(pill("READ-ONLY"))
        note = QLabel("No delete path. Nothing is executed.")
        note.setObjectName("Faint")
        note.setWordWrap(True)
        v.addWidget(note)
        version = QLabel(f"v{__version__}")
        version.setObjectName("Faint")
        v.addWidget(version)
        return side

    # ------------------------------------------------------------------- status
    def _build_status(self) -> None:
        bar = self.statusBar()
        bar.setSizeGripEnabled(False)
        safety = QLabel("READ-ONLY · no files are deleted, moved or executed")
        safety.setObjectName("Muted")
        bar.addWidget(safety)
        self.root_status = QLabel("")
        self.root_status.setObjectName("Muted")
        bar.addPermanentWidget(self.root_status)

    def _root_status(self, root: str) -> None:
        if not root:
            self.root_status.setText("No location selected")
            self.root_status.setToolTip("")
            return
        shown = root if len(root) <= 64 else f"{root[:30]}…{root[-30:]}"
        self.root_status.setText(f"Location: {shown}")
        self.root_status.setToolTip(root)

    # --------------------------------------------------------------------- nav
    def go(self, index: int) -> None:
        if not 0 <= index < len(self.pages):
            return
        current = self.stack.currentIndex()
        if current == index:
            self._group.button(index).setChecked(True)
            return
        self.pages[current].on_hide()
        self.stack.setCurrentIndex(index)
        self._group.button(index).setChecked(True)
        self.pages[index].on_show()

    # ------------------------------------------------------------------- theme
    def _apply_theme(self, theme: str) -> None:
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(stylesheet(theme))
        for page in self.pages:
            page.apply_theme(theme)

    # ------------------------------------------------------------------- close
    def closeEvent(self, event: QCloseEvent) -> None:
        if self.ctx.scan.running:
            answer = QMessageBox.question(
                self, "A scan is running",
                "Cancel the current scan and quit? Partial results are saved; no "
                "recommendations are derived from an incomplete scan.",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                event.ignore()
                return
            self.ctx.scan.cancel()
            QThreadPool.globalInstance().waitForDone(3000)
        for page in self.pages:
            page.on_hide()
        self._close_db()
        event.accept()

    def _close_db(self) -> None:
        if self._db_closed:
            return
        self._db_closed = True
        self.ctx.db.close()
