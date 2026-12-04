"""Small bridge between long-running Python work and the Qt event loop.

Work runs on the global QThreadPool. Results and errors are delivered through a bridge QObject
that lives in the UI thread, so callbacks are never executed on a worker thread.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtWidgets import QMessageBox


class _TaskSignals(QObject):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(object)


class _Task(QRunnable):
    def __init__(self, fn, wants_progress: bool) -> None:
        super().__init__()
        self.fn = fn
        self.wants_progress = wants_progress
        self.signals = _TaskSignals()
        self.setAutoDelete(True)

    def run(self) -> None:
        try:
            result = self.fn(self.signals.progress.emit) if self.wants_progress else self.fn()
            self.signals.done.emit(result)
        except Exception as exc:  # report and keep the UI alive
            self.signals.failed.emit(f"{type(exc).__name__}: {exc}")


class _Bridge(QObject):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(object)


def run_task(owner: QObject, fn, on_done, *, on_error=None, on_progress=None):
    """`fn` runs in a worker; pass on_progress to make `fn(emit)` receive a progress emitter."""
    bridge = _Bridge()
    task = _Task(fn, wants_progress=on_progress is not None)
    refs = getattr(owner, "_task_refs", None)
    if refs is None:
        refs = set()
        setattr(owner, "_task_refs", refs)
    refs.add((task, bridge))

    def _finish(result) -> None:
        refs.discard((task, bridge))
        on_done(result)

    def _fail(message: str) -> None:
        refs.discard((task, bridge))
        if on_error:
            on_error(message)
        else:
            QMessageBox.warning(owner, "CLEARSPACE", message)

    task.signals.done.connect(bridge.done)
    task.signals.failed.connect(bridge.failed)
    task.signals.progress.connect(bridge.progress)
    bridge.done.connect(_finish)
    bridge.failed.connect(_fail)
    if on_progress:
        bridge.progress.connect(on_progress)
    QThreadPool.globalInstance().start(task)
    return task
