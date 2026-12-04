from __future__ import annotations

import sys
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ...core.processes import ProcessInfo, list_processes
from ...core.security import DefenderStatus, SignatureStatus, defender_status, signature_status
from ...core.startup import StartupEntry, startup_entries
from ..tasks import run_task
from ..widgets import fill_table, make_table, pill, repolish
from .base import Page, button, header, muted, open_containing_folder, primary


class SecurityPage(Page):
    def __init__(self, ctx, parent=None) -> None:
        super().__init__(ctx, parent)
        self._startup: list[StartupEntry] = []
        self._processes: list[ProcessInfo] = []
        self._loaded_at = 0.0
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 22, 26, 22)
        v.setSpacing(14)

        head, actions = header(
            "Security Center",
            "Read-only inventory. Findings are indicators for investigation, not malware "
            "verdicts, and no data leaves this computer.")
        self.status = QLabel("")
        self.status.setObjectName("Muted")
        self.refresh_btn = primary("Refresh checks")
        self.refresh_btn.clicked.connect(self._refresh)
        actions.addWidget(self.status)
        actions.addWidget(self.refresh_btn)
        v.addWidget(head)

        self.banner = QLabel("")
        self.banner.setObjectName("Banner")
        self.banner.setWordWrap(True)
        v.addWidget(self.banner)

        self.tabs = QTabWidget()
        v.addWidget(self.tabs, 1)

        # protection ------------------------------------------------------
        protection = QWidget()
        pv = QVBoxLayout(protection)
        pv.setContentsMargins(18, 18, 18, 18)
        pv.setSpacing(12)
        top = QHBoxLayout()
        self.def_pill = pill("Not checked")
        self.def_title = QLabel("Microsoft Defender")
        self.def_title.setObjectName("Section")
        top.addWidget(self.def_title)
        top.addWidget(self.def_pill)
        top.addStretch()
        pv.addLayout(top)
        self.def_text = QTextEdit()
        self.def_text.setReadOnly(True)
        self.def_text.setMinimumHeight(170)
        self.def_text.setMaximumHeight(250)
        pv.addWidget(self.def_text)
        scope = QLabel(
            "This page only reads. It never disables Defender, edits startup entries, "
            "terminates a process or uploads a path. On Windows, startup coverage includes "
            "Run/RunOnce keys, both Startup folders and automatic services; scheduled tasks "
            "are not parsed yet. Authenticode signature checks are Windows-only.")
        scope.setObjectName("Muted")
        scope.setWordWrap(True)
        pv.addWidget(scope)
        pv.addStretch(1)
        self.tabs.addTab(protection, "Protection")

        # startup ---------------------------------------------------------
        startup = QWidget()
        sv = QVBoxLayout(startup)
        sv.setContentsMargins(18, 18, 18, 18)
        sv.setSpacing(10)
        sv.addWidget(muted(
            "Run / RunOnce registry keys, both Startup folders and automatic services. "
            "Scheduled tasks are not parsed in this version; an empty list is not proof that "
            "nothing starts with Windows."))
        self.startup_table = make_table(["Name", "Mechanism", "Command", "Location"])
        startup_header = self.startup_table.horizontalHeader()
        startup_header.setSectionResizeMode(0, QHeaderView.Interactive)
        startup_header.setSectionResizeMode(1, QHeaderView.Interactive)
        startup_header.setSectionResizeMode(2, QHeaderView.Stretch)
        startup_header.setSectionResizeMode(3, QHeaderView.Stretch)
        self.startup_table.setColumnWidth(0, 210)
        self.startup_table.setColumnWidth(1, 120)
        self.startup_table.itemSelectionChanged.connect(self._startup_selected)
        sv.addWidget(self.startup_table, 3)
        self.startup_detail = QTextEdit()
        self.startup_detail.setReadOnly(True)
        self.startup_detail.setMinimumHeight(120)
        sv.addWidget(self.startup_detail, 2)
        srow = QHBoxLayout()
        self.startup_open = button("Show folder")
        self.startup_open.setEnabled(False)
        self.startup_open.clicked.connect(self._open_startup)
        self.startup_sig = button("Check digital signature")
        self.startup_sig.setEnabled(False)
        self.startup_sig.clicked.connect(lambda: self._check_signature("startup"))
        srow.addWidget(self.startup_open)
        srow.addWidget(self.startup_sig)
        srow.addStretch()
        sv.addLayout(srow)
        self.tabs.addTab(startup, "Startup")

        # processes -------------------------------------------------------
        processes = QWidget()
        prv = QVBoxLayout(processes)
        prv.setContentsMargins(18, 18, 18, 18)
        prv.setSpacing(10)
        prv.addWidget(muted(
            "Processes sorted by memory. High CPU or memory is never treated as evidence of "
            "malware; the neutral indicators only suggest where to look."))
        self.proc_table = make_table(["PID", "Name", "Memory", "User", "Executable", "Indicator"])
        proc_header = self.proc_table.horizontalHeader()
        proc_header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        proc_header.setSectionResizeMode(1, QHeaderView.Interactive)
        proc_header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        proc_header.setSectionResizeMode(3, QHeaderView.Interactive)
        proc_header.setSectionResizeMode(4, QHeaderView.Stretch)
        proc_header.setSectionResizeMode(5, QHeaderView.ResizeToContents)
        self.proc_table.setColumnWidth(1, 170)
        self.proc_table.setColumnWidth(3, 110)
        self.proc_table.itemSelectionChanged.connect(self._process_selected)
        prv.addWidget(self.proc_table, 3)
        self.proc_detail = QTextEdit()
        self.proc_detail.setReadOnly(True)
        self.proc_detail.setMinimumHeight(200)
        prv.addWidget(self.proc_detail, 2)
        prow = QHBoxLayout()
        self.proc_open = button("Show folder")
        self.proc_open.setEnabled(False)
        self.proc_open.clicked.connect(self._open_process)
        self.proc_sig = button("Check digital signature")
        self.proc_sig.setEnabled(False)
        self.proc_sig.clicked.connect(lambda: self._check_signature("process"))
        prow.addWidget(self.proc_open)
        prow.addWidget(self.proc_sig)
        prow.addStretch()
        prv.addLayout(prow)
        self.tabs.addTab(processes, "Processes")

        if sys.platform != "win32":
            self.banner.setText(
                "Windows-only checks (Defender status, Authenticode signatures) are reported as "
                "unavailable on this platform. Startup and process inventory still work.")
            self.banner.setObjectName("BannerWarn")
            repolish(self.banner)

    # ------------------------------------------------------------------ load
    def on_show(self) -> None:
        if time.time() - self._loaded_at > 300:
            self._refresh()

    def _refresh(self) -> None:
        self.refresh_btn.setEnabled(False)
        self.status.setText("Running read-only checks…")

        def work():
            return {
                "defender": defender_status(),
                "startup": startup_entries(),
                "processes": list_processes(300),
            }

        run_task(self, work, self._done, on_error=self._failed)

    def _done(self, data: dict) -> None:
        self._loaded_at = time.time()
        self.refresh_btn.setEnabled(True)
        self.status.setText(f"Checked {time.strftime('%H:%M')}")
        self._show_defender(data["defender"])
        self._startup = data["startup"]
        fill_table(self.startup_table, [[e.name, e.mechanism, e.command, e.location]
                                        for e in self._startup],
                   row_tags=list(range(len(self._startup))))
        for row in range(self.startup_table.rowCount()):
            item = self.startup_table.item(row, 0)
            idx = item.data(Qt.UserRole + 10) if item else None
            if idx is None:
                continue
            entry = self._startup[idx]
            item.setToolTip(entry.command)
            for column, text in ((2, entry.command), (3, entry.location)):
                cell = self.startup_table.item(row, column)
                if cell is not None:
                    cell.setToolTip(text)
        self.startup_table.sortByColumn(0, Qt.AscendingOrder)
        self._processes = data["processes"]
        flagged = sum(1 for p in self._processes if p.indicator)
        fill_table(self.proc_table, [[str(p.pid), p.name, (p.memory_bytes,
                                                           f"{p.memory_bytes / 1024 / 1024:.0f} MB"),
                                      p.user or "—", p.executable, p.indicator or "—"]
                                     for p in self._processes],
                   row_tags=list(range(len(self._processes))))
        for row in range(self.proc_table.rowCount()):
            item = self.proc_table.item(row, 0)
            idx = item.data(Qt.UserRole + 10) if item else None
            executable = self.proc_table.item(row, 4)
            if idx is not None and executable is not None:
                executable.setToolTip(self._processes[idx].executable)
        self.proc_table.sortByColumn(2, Qt.DescendingOrder)
        self.startup_detail.setPlainText("Select a startup entry to see details.")
        self.proc_detail.setPlainText(
            f"{len(self._processes)} processes listed, {flagged} with a neutral indicator. "
            "Select a process to see details.")
        if self.startup_table.rowCount():
            self.startup_table.selectRow(0)
            self._startup_selected()
        if self.proc_table.rowCount():
            self.proc_table.selectRow(0)
            self._process_selected()

    def _failed(self, message: str) -> None:
        self.refresh_btn.setEnabled(True)
        self.status.setText("Checks could not be completed.")
        self.banner.setText(f"Security checks failed: {message}")
        self.banner.setObjectName("BannerDanger")
        repolish(self.banner)

    def _show_defender(self, status: DefenderStatus) -> None:
        if not status.available:
            self.def_pill.setText("Unavailable")
            self.def_pill.setObjectName("PillWarn")
            repolish(self.def_pill)
            self.def_text.setPlainText(
                f"Defender status is not available: {status.error}\n\n"
                "CLEARSPACE does not guess a security state. On Windows this reads "
                "Get-MpComputerStatus; it never starts a scan or changes a setting.")
            return
        healthy = bool(status.antivirus_enabled and status.realtime_enabled)
        self.def_pill.setText("Protected" if healthy else "Attention")
        self.def_pill.setObjectName("Pill" if healthy else "PillDanger")
        repolish(self.def_pill)
        lines = [
            "Microsoft Defender (read-only)",
            "",
            f"Antivirus enabled: {'yes' if status.antivirus_enabled else 'no'}",
            f"Real-time protection: {'yes' if status.realtime_enabled else 'no'}",
            f"Signature age: {status.signature_age_days if status.signature_age_days is not None else 'unknown'} day(s)",
            f"Signatures updated: {status.signature_updated or 'unknown'}",
            f"Last quick scan finished: {status.quick_scan_end or 'unknown'}",
            "",
            "These values come from the Windows security API. CLEARSPACE cannot change them.",
        ]
        self.def_text.setPlainText("\n".join(lines))

    # --------------------------------------------------------------- startup
    def _startup_selected(self) -> None:
        row = self.startup_table.currentRow()
        if row < 0:
            return
        item = self.startup_table.item(row, 0)
        idx = item.data(Qt.UserRole + 10) if item else None
        if idx is None or idx >= len(self._startup):
            return
        entry = self._startup[idx]
        lines = [
            entry.name,
            "",
            f"Mechanism: {entry.mechanism}",
            f"Location: {entry.location}",
            f"Command: {entry.command}",
            f"Executable: {entry.executable or 'could not be determined'}",
            "",
            "Signature: not checked yet." if sys.platform == "win32" else
            "Digital signature checks are Windows-only in this build.",
            "",
            "CLEARSPACE never disables startup entries.",
        ]
        self.startup_detail.setPlainText("\n".join(lines))
        self.startup_open.setEnabled(bool(entry.executable))
        self.startup_sig.setEnabled(bool(entry.executable) and sys.platform == "win32")

    def _open_startup(self) -> None:
        row = self.startup_table.currentRow()
        item = self.startup_table.item(row, 0) if row >= 0 else None
        idx = item.data(Qt.UserRole + 10) if item else None
        if idx is not None and idx < len(self._startup):
            open_containing_folder(self._startup[idx].executable)

    # -------------------------------------------------------------- processes
    def _process_selected(self) -> None:
        row = self.proc_table.currentRow()
        if row < 0:
            return
        item = self.proc_table.item(row, 0)
        idx = item.data(Qt.UserRole + 10) if item else None
        if idx is None or idx >= len(self._processes):
            return
        process = self._processes[idx]
        started = time.strftime("%Y-%m-%d %H:%M", time.localtime(process.created_at)) \
            if process.created_at else "unknown"
        lines = [
            f"{process.name}  (PID {process.pid})",
            "",
            f"Executable: {process.executable or 'unavailable'}",
            f"User: {process.user or 'unknown'}",
            f"Memory: {process.memory_bytes / 1024 / 1024:.1f} MB",
            f"Started: {started}",
            f"Indicator: {process.indicator or 'none'}",
            "",
            "Signature: not checked yet." if sys.platform == "win32" else
            "Digital signature checks are Windows-only in this build.",
            "An indicator is not a verdict. CLEARSPACE never terminates processes.",
        ]
        self.proc_detail.setPlainText("\n".join(lines))
        self.proc_open.setEnabled(bool(process.executable))
        self.proc_sig.setEnabled(bool(process.executable) and sys.platform == "win32")

    def _open_process(self) -> None:
        row = self.proc_table.currentRow()
        item = self.proc_table.item(row, 0) if row >= 0 else None
        idx = item.data(Qt.UserRole + 10) if item else None
        if idx is not None and idx < len(self._processes):
            open_containing_folder(self._processes[idx].executable)

    def _check_signature(self, kind: str) -> None:
        if kind == "startup":
            row = self.startup_table.currentRow()
            item = self.startup_table.item(row, 0) if row >= 0 else None
            idx = item.data(Qt.UserRole + 10) if item else None
            path = self._startup[idx].executable \
                if idx is not None and idx < len(self._startup) else ""
            detail = self.startup_detail
        else:
            row = self.proc_table.currentRow()
            item = self.proc_table.item(row, 0) if row >= 0 else None
            idx = item.data(Qt.UserRole + 10) if item else None
            path = self._processes[idx].executable \
                if idx is not None and idx < len(self._processes) else ""
            detail = self.proc_detail
        if not path:
            return
        detail.append("\nChecking signature…")

        def work():
            return signature_status(path, use_cache=False)

        def done(status: SignatureStatus) -> None:
            if status.available:
                signer = status.signer or "no signer information"
                detail.append(f"Signature: {status.status} · {signer}")
            else:
                detail.append(f"Signature check unavailable: {status.error}")

        run_task(self, work, done, on_error=lambda m: detail.append(f"Signature check failed: {m}"))
