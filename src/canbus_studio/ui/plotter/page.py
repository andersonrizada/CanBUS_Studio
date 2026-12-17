# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Plotter — sinais DBC e bytes brutos em tempo real (pyqtgraph), cursores e exportação."""

from __future__ import annotations

import time

import numpy as np
import pyqtgraph as pg
import pyqtgraph.exporters
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from canbus_studio.core.exceptions import CanStudioError
from canbus_studio.services.plot_service import SeriesSpec
from canbus_studio.ui import theme
from canbus_studio.ui.qt_bridge import run_task
from canbus_studio.ui.widgets.common import CanIdEdit, Card, button, fmt_count, icon, show_error
from canbus_studio.ui.widgets.page import Page

MAX_AXES = 4


class RawSeriesDialog(QDialog):
    """Série a partir de bytes brutos (sem DBC)."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Série a partir de bytes brutos")
        form = QFormLayout(self)
        self.name = QLineEdit()
        self.name.setPlaceholderText("ex.: Rotação (raw)")
        self.can_id = CanIdEdit("100")
        self.ext = QCheckBox("Extended (29-bit)")
        idrow = QHBoxLayout()
        idrow.addWidget(self.can_id)
        idrow.addWidget(self.ext)
        self.offset = QSpinBox()
        self.offset.setRange(0, 63)
        self.length = QComboBox()
        for n in (1, 2, 4):
            self.length.addItem(f"{n} byte(s)", n)
        self.big = QCheckBox("Big-endian (Motorola)")
        self.signed = QCheckBox("Com sinal")
        self.scale = QDoubleSpinBox()
        self.scale.setDecimals(6)
        self.scale.setRange(-1e9, 1e9)
        self.scale.setValue(1.0)
        self.offs = QDoubleSpinBox()
        self.offs.setDecimals(6)
        self.offs.setRange(-1e9, 1e9)
        self.unit = QLineEdit()
        form.addRow("Nome", self.name)
        form.addRow("ID (hex)", idrow)
        form.addRow("Byte inicial", self.offset)
        form.addRow("Tamanho", self.length)
        form.addRow("", self.big)
        form.addRow("", self.signed)
        form.addRow("Fator", self.scale)
        form.addRow("Offset", self.offs)
        form.addRow("Unidade", self.unit)
        self.error = QLabel("")
        self.error.setStyleSheet(f"color: {theme.current().error};")
        form.addRow(self.error)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.spec: SeriesSpec | None = None

    def _ok(self) -> None:
        if not self.can_id.valid:
            self.error.setText(self.can_id.error or "ID inválido")
            return
        cid = self.can_id.value()
        n = self.length.currentData()
        name = self.name.text().strip() or f"0x{cid:X}[{self.offset.value()}:{self.offset.value() + n}]"
        self.spec = SeriesSpec(name=name, kind="raw", can_id=cid, extended=self.ext.isChecked() or cid > 0x7FF,
                               byte_offset=self.offset.value(), length=n, big_endian=self.big.isChecked(),
                               signed=self.signed.isChecked(), scale=self.scale.value(), offset=self.offs.value(),
                               unit=self.unit.text().strip())
        self.accept()


class PlotterPage(Page):
    title = "Plotter"
    subtitle = "Gráficos em tempo real de sinais DBC ou bytes — até 4 eixos sincronizados"
    icon_name = "mdi6.chart-bell-curve-cumulative"
    refresh_divider = 2

    def __init__(self, app, bridge, window) -> None:
        super().__init__(app, bridge, window)
        split = QSplitter(Qt.Orientation.Horizontal)

        # ---------------------------------------------------- painel esquerdo
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        sig_card = Card("Sinais disponíveis (DBC)")
        self.sig_search = QLineEdit()
        self.sig_search.setPlaceholderText("Filtrar sinais…")
        self.sig_search.setClearButtonEnabled(True)
        sig_card.body.addWidget(self.sig_search)
        self.sig_tree = QTreeWidget()
        self.sig_tree.setHeaderHidden(True)
        self.sig_tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        sig_card.body.addWidget(self.sig_tree, 1)
        row = QHBoxLayout()
        self.axis = QComboBox()
        for i in range(MAX_AXES):
            self.axis.addItem(f"Eixo {i + 1}", i)
        self.btn_add = button("Adicionar", "mdi6.plus", "primary")
        self.btn_raw = button("Bytes brutos…", "mdi6.code-brackets")
        row.addWidget(self.axis)
        row.addWidget(self.btn_add)
        row.addWidget(self.btn_raw)
        sig_card.body.addLayout(row)
        ll.addWidget(sig_card, 3)

        ser_card = Card("Séries no gráfico")
        self.series_table = QTableWidget(0, 4)
        self.series_table.setHorizontalHeaderLabels(["", "Série", "Eixo", "Último"])
        self.series_table.verticalHeader().setVisible(False)
        self.series_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.series_table.horizontalHeader().setStretchLastSection(True)
        self.series_table.setColumnWidth(0, 28)
        self.series_table.setColumnWidth(1, 180)
        self.series_table.setColumnWidth(2, 50)
        ser_card.body.addWidget(self.series_table, 1)
        srow = QHBoxLayout()
        self.btn_remove = button("Remover", "mdi6.delete-outline")
        self.btn_remove_all = button("Remover todas", "mdi6.delete-sweep-outline")
        srow.addWidget(self.btn_remove)
        srow.addWidget(self.btn_remove_all)
        srow.addStretch(1)
        ser_card.body.addLayout(srow)
        ll.addWidget(ser_card, 2)
        split.addWidget(left)

        # ---------------------------------------------------- gráfico
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.btn_pause = button("Pausar", "mdi6.pause")
        self.btn_pause.setCheckable(True)
        self.btn_clear = button("Limpar dados", "mdi6.broom")
        self.window_s = QComboBox()
        for s in (5, 10, 30, 60, 120, 300, 600, 0):
            self.window_s.addItem("Tudo" if s == 0 else f"{s} s", s)
        self.window_s.setCurrentIndex(self.window_s.findData(app.settings.plot_window_s)
                                      if self.window_s.findData(app.settings.plot_window_s) >= 0 else 2)
        self.cursors = QCheckBox("Cursores")
        self.btn_png = button("PNG", "mdi6.image-outline", tooltip="Exportar imagem do gráfico")
        self.btn_csv = button("CSV", "mdi6.file-delimited-outline", tooltip="Exportar dados das séries")
        self.btn_mf4 = button("MF4", "mdi6.file-chart-outline", tooltip="Exportar sinais em ASAM MDF4")
        bar.addWidget(self.btn_pause)
        bar.addWidget(self.btn_clear)
        bar.addWidget(QLabel("Janela"))
        bar.addWidget(self.window_s)
        bar.addWidget(self.cursors)
        bar.addStretch(1)
        for b in (self.btn_png, self.btn_csv, self.btn_mf4):
            bar.addWidget(b)
        rl.addLayout(bar)
        p = theme.current()
        self.glw = pg.GraphicsLayoutWidget()
        self.glw.setBackground(p.panel)
        rl.addWidget(self.glw, 1)
        self.cursor_info = QLabel("")
        self.cursor_info.setFont(theme.mono_font(9))
        self.cursor_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        rl.addWidget(self.cursor_info)
        self.status = QLabel("")
        self.status.setObjectName("Muted")
        rl.addWidget(self.status)
        split.addWidget(right)
        split.setSizes([330, 900])
        self.root.addWidget(split, 1)

        self.plots: list[pg.PlotItem] = []
        self.curves: dict[int, pg.PlotDataItem] = {}
        self.cursor_lines: list[pg.InfiniteLine] = []
        self._build_axes(1)

        self.sig_search.textChanged.connect(self._filter_tree)
        self.sig_tree.itemDoubleClicked.connect(lambda it, _c: self._add_selected())
        self.btn_add.clicked.connect(self._add_selected)
        self.btn_raw.clicked.connect(self._add_raw)
        self.btn_remove.clicked.connect(self._remove_selected)
        self.btn_remove_all.clicked.connect(self._remove_all)
        self.btn_pause.toggled.connect(self._pause)
        self.btn_clear.clicked.connect(self._clear)
        self.cursors.toggled.connect(self._toggle_cursors)
        self.window_s.currentIndexChanged.connect(
            lambda _i: app.settings_store.update(plot_window_s=self.window_s.currentData() or 30))
        self.btn_png.clicked.connect(self._export_png)
        self.btn_csv.clicked.connect(self._export_csv)
        self.btn_mf4.clicked.connect(self._export_mf4)
        self.series_table.itemChanged.connect(self._series_item_changed)
        bridge.dbc_changed.connect(lambda _e: self._load_tree())
        self._load_tree()

    # ------------------------------------------------------------------ árvore de sinais
    def _load_tree(self) -> None:
        self.sig_tree.clear()
        mgr = self.app.dbc.manager
        for name in mgr.message_names():
            m = mgr.message_by_name(name)
            top = QTreeWidgetItem([f"{name}  (0x{m.frame_id:X})"])
            top.setIcon(0, icon("mdi6.email-outline"))
            for s in m.signals:
                unit = f" [{s.unit}]" if s.unit else ""
                child = QTreeWidgetItem([f"{s.name}{unit}"])
                child.setData(0, Qt.ItemDataRole.UserRole, f"{name}.{s.name}")
                if s.comment:
                    child.setToolTip(0, s.comment)
                top.addChild(child)
            self.sig_tree.addTopLevelItem(top)
        if not mgr.message_names():
            self.sig_tree.addTopLevelItem(QTreeWidgetItem(["Nenhum DBC ativo — use 'Bytes brutos…'"]))
        self._filter_tree(self.sig_search.text())

    def _filter_tree(self, text: str) -> None:
        t = text.strip().lower()
        for i in range(self.sig_tree.topLevelItemCount()):
            top = self.sig_tree.topLevelItem(i)
            any_visible = False
            for j in range(top.childCount()):
                ch = top.child(j)
                vis = not t or t in ch.text(0).lower() or t in top.text(0).lower()
                ch.setHidden(not vis)
                any_visible |= vis
            top.setHidden(not any_visible and top.childCount() > 0)
            top.setExpanded(bool(t) and any_visible)

    def _add_selected(self) -> None:
        paths = []
        for it in self.sig_tree.selectedItems():
            path = it.data(0, Qt.ItemDataRole.UserRole)
            if path:
                paths.append(path)
            else:
                paths.extend(it.child(j).data(0, Qt.ItemDataRole.UserRole) for j in range(it.childCount()))
        existing = {s.name for s in self.app.plotter.series.values()}
        axis = self.axis.currentData()
        for path in paths:
            if path and path not in existing:
                self.app.plotter.add_dbc_signal(path, axis)
        self._rebuild()

    def _add_raw(self) -> None:
        dlg = RawSeriesDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.spec is not None:
            dlg.spec.axis = self.axis.currentData()
            self.app.plotter.add_series(dlg.spec)
            self._rebuild()

    def _selected_series(self) -> list[int]:
        rows = sorted({i.row() for i in self.series_table.selectedIndexes()})
        return [self.series_table.item(r, 1).data(Qt.ItemDataRole.UserRole) for r in rows]

    def _remove_selected(self) -> None:
        for sid in self._selected_series():
            self.app.plotter.remove_series(sid)
        self._rebuild()

    def _remove_all(self) -> None:
        self.app.plotter.remove_all()
        self._rebuild()

    def _series_item_changed(self, item: QTableWidgetItem) -> None:
        sid = self.series_table.item(item.row(), 1).data(Qt.ItemDataRole.UserRole) if self.series_table.item(
            item.row(), 1) else None
        spec = self.app.plotter.series.get(sid)
        if spec is None:
            return
        if item.column() == 0:
            spec.visible = item.checkState() == Qt.CheckState.Checked
            curve = self.curves.get(sid)
            if curve is not None:
                curve.setVisible(spec.visible)

    # ------------------------------------------------------------------ gráficos
    def _build_axes(self, n: int) -> None:
        self.glw.clear()
        self.plots = []
        self.cursor_lines = []
        p = theme.current()
        for i in range(n):
            pi = self.glw.addPlot(row=i, col=0)
            pi.showGrid(x=True, y=True, alpha=0.25)
            pi.addLegend(offset=(10, 5), labelTextColor=p.text)
            pi.setClipToView(True)
            pi.setDownsampling(auto=True, mode="peak")
            pi.getAxis("left").setTextPen(p.text_muted)
            pi.getAxis("bottom").setTextPen(p.text_muted)
            if i:
                pi.setXLink(self.plots[0])
            if i == n - 1:
                pi.setLabel("bottom", "tempo", units="s")
            self.plots.append(pi)
        self._toggle_cursors(self.cursors.isChecked())

    def _rebuild(self) -> None:
        series = list(self.app.plotter.series.values())
        n_axes = max([s.axis for s in series], default=0) + 1
        self._build_axes(n_axes)
        self.curves = {}
        for s in series:
            pen = pg.mkPen(s.color, width=1.6)
            label = f"{s.name} [{s.unit}]" if s.unit else s.name
            curve = self.plots[s.axis].plot(name=label, pen=pen)
            curve.setVisible(s.visible)
            self.curves[s.series_id] = curve
        self.series_table.blockSignals(True)
        self.series_table.setRowCount(len(series))
        for r, s in enumerate(series):
            vis = QTableWidgetItem()
            vis.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            vis.setCheckState(Qt.CheckState.Checked if s.visible else Qt.CheckState.Unchecked)
            vis.setBackground(QColor(s.color))
            self.series_table.setItem(r, 0, vis)
            name = QTableWidgetItem(s.name)
            name.setData(Qt.ItemDataRole.UserRole, s.series_id)
            name.setForeground(QColor(s.color))
            name.setFlags(name.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.series_table.setItem(r, 1, name)
            ax = QTableWidgetItem(str(s.axis + 1))
            ax.setFlags(ax.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.series_table.setItem(r, 2, ax)
            last = QTableWidgetItem("")
            last.setFlags(last.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.series_table.setItem(r, 3, last)
        self.series_table.blockSignals(False)
        self.refresh(force=True)

    def _toggle_cursors(self, on: bool) -> None:
        for ln in self.cursor_lines:
            for pi in self.plots:
                if ln in pi.items:
                    pi.removeItem(ln)
        self.cursor_lines = []
        self.cursor_info.setText("")
        if not on or not self.plots:
            return
        x0, x1 = self.plots[0].viewRange()[0]
        span = x1 - x0
        colors = ("#F59E0B", "#22C3D6")
        positions = (x0 + span * 0.3, x0 + span * 0.7)
        for c, pos in zip(colors, positions, strict=True):
            for pi in self.plots:
                ln = pg.InfiniteLine(pos=pos, angle=90, movable=True, 
                                     pen=pg.mkPen(c, width=1.5, style=Qt.PenStyle.DashLine))
                ln.sigPositionChanged.connect(self._sync_cursor)
                ln._cursor_idx = colors.index(c)
                pi.addItem(ln, ignoreBounds=True)
                self.cursor_lines.append(ln)
        self._update_cursor_info()

    def _sync_cursor(self, line) -> None:
        idx = line._cursor_idx
        x = line.value()
        for ln in self.cursor_lines:
            if ln._cursor_idx == idx and ln is not line and ln.value() != x:
                ln.blockSignals(True)
                ln.setValue(x)
                ln.blockSignals(False)
        self._update_cursor_info()

    def _update_cursor_info(self) -> None:
        if not self.cursor_lines:
            return
        xa = next(ln.value() for ln in self.cursor_lines if ln._cursor_idx == 0)
        xb = next(ln.value() for ln in self.cursor_lines if ln._cursor_idx == 1)
        parts = [f"A = {xa:.4f} s   B = {xb:.4f} s   Δt = {(xb - xa) * 1000:.3f} ms"]
        for sid, curve in self.curves.items():
            spec = self.app.plotter.series.get(sid)
            t, y = curve.getOriginalDataset()
            if spec is None or t is None or not len(t):
                continue
            ia = int(np.clip(np.searchsorted(t, xa), 0, len(t) - 1))
            ib = int(np.clip(np.searchsorted(t, xb), 0, len(t) - 1))
            parts.append(f"{spec.name}: A={y[ia]:.6g} B={y[ib]:.6g} Δ={y[ib] - y[ia]:.6g} {spec.unit}")
        self.cursor_info.setText("\n".join(parts))

    # ------------------------------------------------------------------ controles
    def _pause(self, paused: bool) -> None:
        self.btn_pause.setText("Retomar" if paused else "Pausar")
        self.btn_pause.setIcon(icon("mdi6.play" if paused else "mdi6.pause"))

    def _clear(self) -> None:
        self.app.plotter.clear_data()
        self.refresh(force=True)

    def _export_png(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Exportar gráfico", str(self.app.paths.exports_dir / "plot.png"),
                                              "PNG (*.png)")
        if not path:
            return
        try:
            exp = pyqtgraph.exporters.ImageExporter(self.glw.scene())
            exp.parameters()["width"] = max(1600, int(self.glw.width() * 1.5))
            exp.export(path)
            self.window.show_message(f"Imagem exportada: {path}")
        except Exception as exc:  # noqa: BLE001
            show_error(self, CanStudioError("Falha ao exportar imagem", details=str(exc)))

    def _export_csv(self) -> None:
        if not self.app.plotter.series:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Exportar dados", str(self.app.paths.exports_dir / "plot.csv"),
                                              "CSV (*.csv)")
        if path:
            run_task(lambda: self.app.plotter.export_csv(path),
                     lambda n: self.window.show_message(f"{fmt_count(n)} pontos exportados: {path}"),
                     lambda e: show_error(self, e, "Falha ao exportar CSV"))

    def _export_mf4(self) -> None:
        if not self.app.plotter.series:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Exportar MF4", str(self.app.paths.exports_dir / "plot.mf4"),
                                              "ASAM MDF4 (*.mf4)")
        if path:
            run_task(lambda: self.app.plotter.export_mf4(path),
                     lambda _r: self.window.show_message(f"Sinais exportados em MF4: {path}"),
                     lambda e: show_error(self, e, "Falha ao exportar MF4"))

    # ------------------------------------------------------------------ ciclo
    def on_show(self) -> None:
        if len(self.curves) != len(self.app.plotter.series):
            self._rebuild()

    def refresh(self, force: bool = False) -> None:
        if self.btn_pause.isChecked() and not force:
            return
        win = self.window_s.currentData() or None
        snap = self.app.plotter.snapshot(win)
        total = 0
        for r in range(self.series_table.rowCount()):
            item = self.series_table.item(r, 1)
            sid = item.data(Qt.ItemDataRole.UserRole) if item else None
            entry = snap.get(sid)
            curve = self.curves.get(sid)
            if entry is None or curve is None:
                continue
            spec, t, y = entry
            total += len(t)
            curve.setData(t, y)
            last = self.series_table.item(r, 3)
            if last is not None:
                last.setText(f"{y[-1]:.6g} {spec.unit}".strip() if len(y) else "—")
        if win and self.plots:
            now = time.time() - self.app.plotter.t0
            self.plots[0].setXRange(max(0.0, now - win), now, padding=0)
        if self.cursor_lines:
            self._update_cursor_info()
        n = len(self.app.plotter.series)
        drops = self.app.plotter.sub.dropped
        self.status.setText(f"{n} série(s) · {fmt_count(total)} pontos na janela"
                            + (f" · ⚠ {fmt_count(drops)} frames descartados na fila do Plotter" if drops else "")
                            + (" · PAUSADO (aquisição continua)" if self.btn_pause.isChecked() else ""))
