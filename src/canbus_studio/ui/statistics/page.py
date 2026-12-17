# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Statistics — taxa, carga estimada do barramento, contadores por ID e saúde das filas internas."""

from __future__ import annotations

import csv
from collections import deque

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
)

from canbus_studio.core.message import CANMessage, format_can_id
from canbus_studio.ui import theme
from canbus_studio.ui.widgets.common import (
    Card,
    MetricTile,
    button,
    fmt_count,
    fmt_duration,
    show_error,
)
from canbus_studio.ui.widgets.page import Page

HISTORY_S = 120


class _NumItem(QTableWidgetItem):
    """Item ordenável numericamente."""

    def __init__(self, text: str, value: float) -> None:
        super().__init__(text)
        self.setData(Qt.ItemDataRole.UserRole, value)
        self.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def __lt__(self, other) -> bool:
        a = self.data(Qt.ItemDataRole.UserRole)
        b = other.data(Qt.ItemDataRole.UserRole)
        if a is None or b is None:
            return super().__lt__(other)
        return a < b


ID_COLUMNS = ["ID", "Fmt", "Tipo", "Bus", "Mensagem DBC", "Total", "RX", "TX", "Freq (Hz)", "Δt min (ms)",
              "Δt méd (ms)", "Δt máx (ms)", "Len"]


class StatisticsPage(Page):
    title = "Estatísticas"
    subtitle = "Taxa de mensagens, carga estimada, ciclo por ID e integridade da recepção"
    icon_name = "mdi6.chart-box-outline"
    refresh_divider = 6

    def __init__(self, app, bridge, window) -> None:
        super().__init__(app, bridge, window)
        tiles = QHBoxLayout()
        self.t_rate = MetricTile("Mensagens/s", "0", "mdi6.speedometer")
        self.t_load = MetricTile("Carga do barramento (estimada)", "0 %", "mdi6.gauge")
        self.t_total = MetricTile("Total RX / TX", "0", "mdi6.swap-vertical")
        self.t_err = MetricTile("Error frames", "0", "mdi6.alert-octagon-outline")
        self.t_drop = MetricTile("Descartes internos", "0", "mdi6.tray-alert")
        self.t_ids = MetricTile("IDs únicos", "0", "mdi6.identifier")
        for t in (self.t_rate, self.t_load, self.t_total, self.t_err, self.t_drop, self.t_ids):
            tiles.addWidget(t)
        self.root.addLayout(tiles)
        self.t_load.setToolTip("Estimativa calculada a partir do tamanho dos frames (incluindo bit-stuffing médio) "
                               "e dos bitrates nominal/dados da conexão. Não é medida pelo hardware.")

        split = QSplitter(Qt.Orientation.Vertical)
        graphs = Card("Histórico (últimos 2 minutos)")
        pg.setConfigOptions(antialias=True)
        p = theme.current()
        gl = QHBoxLayout()
        self.plot_rate = pg.PlotWidget()
        self.plot_load = pg.PlotWidget()
        for pw, title, unit in ((self.plot_rate, "Mensagens/s", "msg/s"), (self.plot_load, "Carga estimada", "%")):
            pw.setBackground(p.panel)
            pw.showGrid(x=True, y=True, alpha=0.25)
            pw.setTitle(title, color=p.text_muted, size="9pt")
            pw.setLabel("bottom", "s")
            pw.setLabel("left", unit)
            pw.setMouseEnabled(x=False, y=False)
            pw.hideButtons()
            pw.setMinimumHeight(150)
            gl.addWidget(pw)
        self.plot_load.setYRange(0, 100)
        self.curve_rate = self.plot_rate.plot(pen=pg.mkPen(p.cyan, width=2))
        self.curve_tx = self.plot_rate.plot(pen=pg.mkPen(p.tx, width=1.5))
        fill = QColor(p.accent)
        fill.setAlpha(60)
        self.curve_load = self.plot_load.plot(pen=pg.mkPen(p.accent, width=2), fillLevel=0, brush=pg.mkBrush(fill))
        graphs.body.addLayout(gl)
        split.addWidget(graphs)

        ids = Card("Por ID")
        bar = QHBoxLayout()
        self.lbl_info = QLabel("")
        self.lbl_info.setObjectName("Muted")
        bar.addWidget(self.lbl_info, 1)
        self.btn_reset = button("Zerar estatísticas", "mdi6.restart")
        self.btn_export = button("Exportar CSV", "mdi6.file-delimited-outline")
        bar.addWidget(self.btn_reset)
        bar.addWidget(self.btn_export)
        ids.body.addLayout(bar)
        self.table = QTableWidget(0, len(ID_COLUMNS))
        self.table.setHorizontalHeaderLabels(ID_COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSortingEnabled(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.setFont(theme.mono_font(9))
        self.table.sortByColumn(5, Qt.SortOrder.DescendingOrder)
        ids.body.addWidget(self.table, 1)
        split.addWidget(ids)

        queues = Card("Saúde das filas internas")
        self.qtable = QTableWidget(0, 5)
        self.qtable.setHorizontalHeaderLabels(["Consumidor", "Ocupação", "Pico", "Capacidade", "Descartados"])
        self.qtable.verticalHeader().setVisible(False)
        self.qtable.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.qtable.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.qtable.setMaximumHeight(170)
        queues.body.addWidget(self.qtable)
        split.addWidget(queues)
        split.setSizes([220, 420, 170])
        self.root.addWidget(split, 1)

        self._hist_t: deque[float] = deque(maxlen=HISTORY_S * 4)
        self._hist_rate: deque[float] = deque(maxlen=HISTORY_S * 4)
        self._hist_tx: deque[float] = deque(maxlen=HISTORY_S * 4)
        self._hist_load: deque[float] = deque(maxlen=HISTORY_S * 4)
        self._tick = 0
        self.btn_reset.clicked.connect(self._reset)
        self.btn_export.clicked.connect(self._export)

    def _reset(self) -> None:
        self.app.statistics.reset()
        self.app.dispatcher.reset_counters()
        for d in (self._hist_t, self._hist_rate, self._hist_tx, self._hist_load):
            d.clear()
        self.table.setRowCount(0)
        self.refresh()

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Exportar estatísticas por ID",
                                              str(self.app.paths.exports_dir / "estatisticas_por_id.csv"),
                                              "CSV (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f, delimiter=";")
                w.writerow(ID_COLUMNS)
                for r in range(self.table.rowCount()):
                    w.writerow([self.table.item(r, c).text() if self.table.item(r, c) else ""
                                for c in range(self.table.columnCount())])
        except OSError as exc:
            show_error(self, exc, "Falha ao exportar")
            return
        self.window.show_message(f"Estatísticas exportadas: {path}")

    def refresh(self) -> None:
        snap = self.app.statistics.snapshot(with_ids=True)
        p = theme.current()
        self.t_rate.set(fmt_count(round(snap.rate)), f"pico {fmt_count(round(snap.rate_peak))} · "
                                                     f"RX {fmt_count(round(snap.rx_rate))} / TX {fmt_count(round(snap.tx_rate))}")
        load_color = p.error if snap.bus_load > 80 else p.warning if snap.bus_load > 60 else None
        self.t_load.set(f"{snap.bus_load:.1f} %", f"pico {snap.bus_load_peak:.1f} %", load_color)
        self.t_total.set(f"{fmt_count(snap.rx_total)} / {fmt_count(snap.tx_total)}",
                         f"FD {fmt_count(snap.fd_frames)} · EXT {fmt_count(snap.ext_frames)}")
        self.t_err.set(fmt_count(snap.error_frames), "", p.error if snap.error_frames else None)
        self.t_drop.set(fmt_count(snap.dropped_total), "perdas na aplicação" if snap.dropped_total else "nenhuma",
                        p.error if snap.dropped_total else p.success)
        self.t_ids.set(str(len(snap.per_id)), f"tempo {fmt_duration(snap.uptime_s)}")
        c = self.app.connection
        self.lbl_info.setText(
            f"Bitrates usados na estimativa: {self.app.statistics.nominal_bitrate / 1000:g} kbit/s nominal, "
            f"{self.app.statistics.data_bitrate / 1000:g} kbit/s dados" +
            ("" if c.is_connected else " · desconectado"))

        # histórico
        self._hist_t.append(snap.uptime_s)
        self._hist_rate.append(snap.rate)
        self._hist_tx.append(snap.tx_rate)
        self._hist_load.append(snap.bus_load)
        t = np.fromiter(self._hist_t, float)
        if len(t):
            x = t - t[-1]
            mask = x >= -HISTORY_S
            self.curve_rate.setData(x[mask], np.fromiter(self._hist_rate, float)[mask])
            self.curve_tx.setData(x[mask], np.fromiter(self._hist_tx, float)[mask])
            self.curve_load.setData(x[mask], np.fromiter(self._hist_load, float)[mask])

        # filas
        self.qtable.setRowCount(len(snap.queues))
        for r, q in enumerate(snap.queues):
            vals = (q.name, f"{q.fill_ratio * 100:.1f} % ({fmt_count(q.size)})", fmt_count(q.peak),
                    fmt_count(q.maxsize), fmt_count(q.dropped))
            for col, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if col == 4 and q.dropped:
                    it.setForeground(QColor(p.error))
                if col == 1 and q.fill_ratio > 0.5:
                    it.setForeground(QColor(p.warning if q.fill_ratio < 0.8 else p.error))
                self.qtable.setItem(r, col, it)

        # por ID (atualiza com menor frequência)
        self._tick += 1
        if self._tick % 2 and self.table.rowCount():
            return
        dec = self.app.dbc.decoder
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(snap.per_id))
        for r, s in enumerate(snap.per_id):
            ch, cid, ext = s.key
            name = ""
            if dec.manager.is_active:
                d = dec.message_definition(CANMessage(arbitration_id=cid, is_extended_id=ext))
                name = d.name if d is not None else ""
            hz = s.hz
            avg = s.dt_avg
            row = [
                _NumItem(format_can_id(cid, ext), cid + (1 << 30 if ext else 0)),
                QTableWidgetItem("EXT" if ext else "STD"),
                QTableWidgetItem("FD" if s.is_fd else "CAN"),
                QTableWidgetItem(ch),
                QTableWidgetItem(name),
                _NumItem(fmt_count(s.count), s.count),
                _NumItem(fmt_count(s.rx), s.rx),
                _NumItem(fmt_count(s.tx), s.tx),
                _NumItem(f"{hz:.2f}" if hz else "", hz or 0.0),
                _NumItem(f"{s.dt_min:.3f}" if s.dt_min is not None else "", s.dt_min or 0.0),
                _NumItem(f"{avg:.3f}" if avg is not None else "", avg or 0.0),
                _NumItem(f"{s.dt_max:.3f}" if s.dt_max is not None else "", s.dt_max or 0.0),
                _NumItem(str(s.last_len), s.last_len),
            ]
            for col, it in enumerate(row):
                self.table.setItem(r, col, it)
        self.table.setSortingEnabled(True)
