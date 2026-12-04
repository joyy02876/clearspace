"""Application state shared by pages, plus the single scan controller."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal

from ..core.database import Database
from ..core.exclusions import compile_exclusions
from ..core.index import FileIndex, IndexStats
from ..core.scanner import CancellationToken, Progress
from ..core.settings import AppSettings, load_settings, save_settings
from ..evidence.models import Recommendation
from ..recommend.engine import analyze, save_recommendations
from .tasks import run_task


@dataclass
class ScanTick:
    progress: Progress
    previous_files: int
    root: str


@dataclass
class ScanOutcome:
    root: str
    stats: IndexStats
    scan_id: int
    recs: list[Recommendation] | None
    first_index: bool
    previous_files: int


class ScanController(QObject):
    started = Signal(str)
    progress = Signal(object)
    finished = Signal(object)
    failed = Signal(str)
    running_changed = Signal(bool)

    def __init__(self, db_path: str, settings_fn) -> None:
        super().__init__()
        self.db_path = db_path
        self.settings_fn = settings_fn
        self.token: CancellationToken | None = None

    @property
    def running(self) -> bool:
        return self.token is not None

    def start(self, root: str) -> bool:
        if self.running:
            return False
        self.token = CancellationToken()
        token = self.token
        root = str(root)
        exclusions = list(self.settings_fn().exclusions)
        db_path = self.db_path

        def work(emit):
            db = Database(db_path)
            try:
                idx = FileIndex(db)
                previous = idx.live_totals(root)[0]
                first = not any(h[1] for h in idx.history(root))

                def on_progress(progress: Progress) -> None:
                    emit(ScanTick(progress, previous, root))

                stats = idx.index(root, token, on_progress,
                                  exclude=compile_exclusions(exclusions))
                scan_id = db.save_scan(stats.scan)
                recs = None
                if stats.completed:
                    recs = analyze(db, root)
                    save_recommendations(db, root, recs)
                return ScanOutcome(root, stats, scan_id, recs, first, previous)
            finally:
                db.close()

        self.running_changed.emit(True)
        self.started.emit(root)
        run_task(self, work, self._done, on_error=self._failed, on_progress=self.progress.emit)
        return True

    def cancel(self) -> None:
        if self.token is not None:
            self.token.cancel()

    def _done(self, outcome: ScanOutcome) -> None:
        self.token = None
        self.running_changed.emit(False)
        self.finished.emit(outcome)

    def _failed(self, message: str) -> None:
        self.token = None
        self.running_changed.emit(False)
        self.failed.emit(message)


class AppContext(QObject):
    data_changed = Signal()
    root_changed = Signal(str)
    theme_changed = Signal(str)
    navigate = Signal(int)

    def __init__(self, db: Database) -> None:
        super().__init__()
        self.db = db
        self.settings: AppSettings = load_settings(db)
        self.root: str = self.settings.last_root or self._latest_root() or ""
        self.scan = ScanController(db.path, lambda: self.settings)
        self.scan.finished.connect(self._on_scan_finished)

    def _latest_root(self) -> str | None:
        row = self.db.conn.execute(
            "SELECT root FROM scans ORDER BY started_at DESC LIMIT 1").fetchone()
        return row[0] if row else None

    def latest_scan(self):
        return self.db.conn.execute(
            "SELECT id,root,started_at,duration,cancelled,files,dirs,logical_bytes,"
            "allocated_bytes,hidden_files,links_skipped,error_count FROM scans "
            "ORDER BY started_at DESC LIMIT 1").fetchone()

    def _on_scan_finished(self, outcome: ScanOutcome) -> None:
        self.root = outcome.root
        self.settings.last_root = outcome.root
        save_settings(self.db, self.settings)
        self.root_changed.emit(self.root)
        self.data_changed.emit()

    def set_root(self, root: str) -> None:
        if root and root != self.root:
            self.root = root
            self.settings.last_root = root
            save_settings(self.db, self.settings)
            self.root_changed.emit(root)
            self.data_changed.emit()

    def set_theme(self, theme: str) -> None:
        self.settings.theme = theme
        save_settings(self.db, self.settings)
        self.theme_changed.emit(theme)

    def save_settings(self) -> None:
        save_settings(self.db, self.settings)

    def notify_data_changed(self) -> None:
        self.data_changed.emit()
