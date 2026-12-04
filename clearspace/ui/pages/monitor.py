from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from ...core.formatting import human_size
from ...core.processes import list_processes
from ...core.system_info import LiveMetrics, SystemSnapshot, live, snapshot
from ..theme import colors
from ..tasks import run_task
from ..widgets import Card, fill_table, make_table
from .base import Page, button, format_timestamp, header, muted, panel

HISTORY = 60


def rate(value: float) -> str:
    return f"{human_size(int(value))}/s"


class Spark(QWidget):
    """CPU / memory history, both on a fixed 0–100 % scale."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(132)
        self._cpu: list[float] = []
        self._ram: list[float] = []
        self._theme = "dark"

    def set_theme(self, theme: str) -> None:
        self._theme = theme
        self.update()

    def push(self, cpu: float, ram: float) -> None:
        self._cpu = (self._cpu + [max(0.0, min(100.0, cpu))])[-HISTORY:]
        self._ram = (self._ram + [max(0.0, min(100.0, ram))])[-HISTORY:]
        self.update()

    def _series(self, painter: QPainter, values: list[float], rect: QRectF,
                color: QColor) -> None:
        if not values:
            return
        step = rect.width() / max(1, len(values) - 1) if len(values) > 1 else 0.0
        points = [(rect.x() + i * step, rect.bottom() - rect.height() * v / 100.0)
                  for i, v in enumerate(values)]
        line = QPainterPath()
        line.moveTo(*points[0])
        for point in points[1:]:
            line.lineTo(*point)
        painter.setPen(QPen(color, 1.8))
        painter.drawPath(line)
        area = QPainterPath(line)
        area.lineTo(points[-1][0], rect.bottom())
        area.lineTo(points[0][0], rect.bottom())
        area.closeSubpath()
        fill = QColor(color)
        fill.setAlpha(28)
        painter.fillPath(area, fill)

    def paintEvent(self, event) -> None:  # type: ignore[override]
        c = colors(self._theme)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QColor(c["surface2"]))
        left, right, top, bottom = 36.0, 8.0, 8.0, 16.0
        rect = QRectF(left, top, max(1.0, self.width() - left - right),
                      max(1.0, self.height() - top - bottom))
        painter.setPen(QPen(QColor(c["border"]), 1))
        for pct in (0, 25, 50, 75, 100):
            y = rect.bottom() - rect.height() * pct / 100.0
            painter.drawLine(QRectF(rect.x(), y, rect.width(), 0).topLeft(),
                             QRectF(rect.x(), y, rect.width(), 0).topRight())
            painter.setPen(QColor(c["muted"]))
            painter.drawText(QRectF(0, y - 8, left - 6, 16), Qt.AlignRight | Qt.AlignVCenter,
                             f"{pct}%")
            painter.setPen(QPen(QColor(c["border"]), 1))
        self._series(painter, self._ram, rect, QColor(c["amber"]))
        self._series(painter, self._cpu, rect, QColor(c["accent"]))
        if len(self._cpu) < 2:
            painter.setPen(QColor(c["muted"]))
            painter.drawText(rect, Qt.AlignCenter, "Collecting samples…")


class MonitorPage(Page):
    def __init__(self, ctx, parent=None) -> None:
        super().__init__(ctx, parent)
        self._snap: SystemSnapshot | None = None
        self._paused = False
        self._ticks = 0
        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self._tick)

        v = QVBoxLayout(self)
        v.setContentsMargins(26, 22, 26, 22)
        v.setSpacing(14)

        head, actions = header(
            "System Monitor",
            "Live local readings from this computer. No telemetry, no remote calls, no verdicts.")
        self.interval = QComboBox()
        for label, ms in (("1 s", 1000), ("2 s", 2000), ("5 s", 5000)):
            self.interval.addItem(label, ms)
        self.interval.setCurrentIndex(1)
        self.interval.currentIndexChanged.connect(self._interval_changed)
        self.pause_btn = button("Pause")
        self.pause_btn.clicked.connect(self._toggle_pause)
        actions.addWidget(QLabel("Sample:"))
        actions.addWidget(self.interval)
        actions.addWidget(self.pause_btn)
        v.addWidget(head)

        self.machine = muted("Reading system information…")
        v.addWidget(self.machine)

        cards = QHBoxLayout()
        cards.setSpacing(14)
        self.cpu_card = Card("CPU", "—", "Waiting for a sample.")
        self.ram_card = Card("Memory", "—", "Waiting for a sample.")
        self.disk_card = Card("Disk throughput", "—", "Relative to the previous sample.")
        self.net_card = Card("Network throughput", "—", "Local interface counters only.")
        for card in (self.cpu_card, self.ram_card, self.disk_card, self.net_card):
            cards.addWidget(card)
        v.addLayout(cards)

        chart_frame, chart_body = panel(
            "Activity", "CPU and memory history while this page is open. The graph is not saved.")
        legend = QHBoxLayout()
        cpu_key = QLabel("CPU")
        cpu_key.setObjectName("Pill")
        ram_key = QLabel("Memory")
        ram_key.setObjectName("PillWarn")
        legend.addWidget(cpu_key)
        legend.addWidget(ram_key)
        legend.addStretch()
        chart_body.addLayout(legend)
        self.spark = Spark()
        chart_body.addWidget(self.spark)
        v.addWidget(chart_frame)

        bottom = QHBoxLayout()
        bottom.setSpacing(14)
        vol_frame, vol_body = panel("Volumes", "Capacity reported by the operating system.")
        self.volumes = make_table(["Mount", "Total", "Used", "Free", "%"], select_rows=False)
        volume_header = self.volumes.horizontalHeader()
        volume_header.setSectionResizeMode(0, QHeaderView.Stretch)
        for column in range(1, 5):
            volume_header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        vol_body.addWidget(self.volumes, 1)
        bottom.addWidget(vol_frame, 1)

        proc_frame, proc_body = panel("Top processes", "Highest resident memory right now.")
        self.procs = make_table(["Name", "PID", "Memory", "Indicator"])
        proc_header = self.procs.horizontalHeader()
        proc_header.setSectionResizeMode(0, QHeaderView.Stretch)
        for column in range(1, 4):
            proc_header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        proc_body.addWidget(self.procs, 1)
        self.proc_note = muted("")
        proc_body.addWidget(self.proc_note)
        bottom.addWidget(proc_frame, 1)
        v.addLayout(bottom, 1)

        self.apply_theme(ctx.settings.theme)

    # ------------------------------------------------------------------ hooks
    def on_show(self) -> None:
        if self._snap is None:
            self.machine.setText("Reading system information…")

            def done(snap: SystemSnapshot) -> None:
                self._snap = snap
                self._show_snapshot(snap)
                self._start_timer()

            run_task(self, snapshot, done, on_error=self._snapshot_failed)
        else:
            self._start_timer()
        self._tick()

    def on_hide(self) -> None:
        self._timer.stop()

    def apply_theme(self, theme: str) -> None:
        self.spark.set_theme(theme)

    # ------------------------------------------------------------------ timer
    def _start_timer(self) -> None:
        if not self._paused:
            self._timer.start()

    def _interval_changed(self) -> None:
        self._timer.setInterval(int(self.interval.currentData()))
        if self._timer.isActive():
            self._timer.start()

    def _toggle_pause(self) -> None:
        self._paused = not self._paused
        self.pause_btn.setText("Resume" if self._paused else "Pause")
        if self._paused:
            self._timer.stop()
        else:
            self._timer.start()

    def _tick(self) -> None:
        metrics = live()
        self._apply_metrics(metrics)
        self._ticks += 1
        if self._ticks % 4 == 1:
            self._refresh_processes()

    def _apply_metrics(self, m: LiveMetrics) -> None:
        cores = self._snap.cpu_cores_logical if self._snap else 0
        self.cpu_card.set(f"{m.cpu_percent:.0f}%",
                          f"{cores} logical core(s)" if cores else "Live CPU load",
                          m.cpu_percent)
        self.ram_card.set(
            f"{m.ram_percent:.0f}%",
            f"{human_size(m.ram_used)} of {human_size(m.ram_total)}",
            m.ram_percent)
        self.disk_card.set(f"R {rate(m.disk_read_bps)} · W {rate(m.disk_write_bps)}",
                           "Read and write across all local disks.")
        self.net_card.set(f"↓ {rate(m.net_recv_bps)} · ↑ {rate(m.net_sent_bps)}",
                          "Counts all interfaces, including loopback.")
        self.spark.push(m.cpu_percent, m.ram_percent)

    def _snapshot_failed(self, message: str) -> None:
        self.machine.setText(f"System information unavailable: {message}")
        self._start_timer()

    def _show_snapshot(self, snap: SystemSnapshot) -> None:
        boot = format_timestamp(snap.boot_time)
        self.machine.setText(
            f"{snap.os_name} · {snap.architecture} · {snap.computer_name} · "
            f"{snap.cpu_model} · {snap.cpu_cores_physical}P/{snap.cpu_cores_logical}L cores · "
            f"{human_size(snap.ram_total)} RAM · booted {boot}")
        fill_table(self.volumes, [[v.mount, human_size(v.total), human_size(v.used),
                                   human_size(v.free), (v.percent, f"{v.percent:.0f}%")]
                                  for v in snap.volumes])
        for row, volume in enumerate(snap.volumes):
            cell = self.volumes.item(row, 0)
            if cell is not None:
                cell.setToolTip(f"{volume.mount} · {volume.filesystem}")
        self.volumes.resizeRowsToContents()

    def _refresh_processes(self) -> None:
        items = list_processes(120)
        top = items[:8]
        fill_table(self.procs, [[p.name, str(p.pid), (p.memory_bytes,
                                                      human_size(p.memory_bytes)),
                                 p.indicator or "—"] for p in top])
        flagged = sum(1 for p in items if p.indicator)
        self.proc_note.setText(
            f"{len(items)} processes sampled, {flagged} with a neutral indicator. "
            "See Security Center for details.")
