# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Dashboard — visão executiva da bancada, métricas ao vivo, módulos ativos e atalhos."""

from __future__ import annotations

from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout

from canbus_studio.core.events import ConnectionState
from canbus_studio.core.message import format_can_id
from canbus_studio.ui import theme
from canbus_studio.ui.qt_bridge import run_task
from canbus_studio.ui.widgets.common import (
    Card,
    MetricTile,
    StatusDot,
    button,
    fmt_bytes,
    fmt_count,
    fmt_duration,
    show_error,
)
from canbus_studio.ui.widgets.page import Page


class DashboardPage(Page):
    title = "Dashboard"
    subtitle = "Visão geral da bancada e atalhos rápidos"
    icon_name = "mdi6.view-dashboard-outline"
    refresh_divider = 5

    def __init__(self, app, bridge, window) -> None:
        super().__init__(app, bridge, window)
        top = QHBoxLayout()
        top.setSpacing(10)

        # Cartão de conexão
        conn = Card("Conexão")
        row = QHBoxLayout()
        self.dot = StatusDot(theme.current().border, 14)
        row.addWidget(self.dot)
        self.conn_state = QLabel("Desconectado")
        self.conn_state.setStyleSheet("font-size: 15pt; font-weight: 600; background: transparent;")
        row.addWidget(self.conn_state)
        row.addStretch(1)
        conn.body.addLayout(row)
        self.conn_details = QLabel("Nenhuma interface conectada.")
        self.conn_details.setObjectName("Muted")
        self.conn_details.setWordWrap(True)
        conn.body.addWidget(self.conn_details)
        conn.body.addStretch(1)
        top.addWidget(conn, 2)

        # Atalhos
        sc = Card("Atalhos rápidos")
        grid = QGridLayout()
        grid.setSpacing(6)
        self.btn_virtual = button("Iniciar Virtual CAN", "mdi6.flash", "primary",
                                  "Conecta ao Virtual CAN com simulador de tráfego, ECU UDS e DBC de exemplo")
        self.btn_last = button("Conectar último perfil", "mdi6.lan-connect")
        self.btn_dbc = button("Carregar DBC", "mdi6.database-outline")
        self.btn_rec = button("Iniciar gravação", "mdi6.record-rec")
        self.btn_mon = button("Abrir Monitor", "mdi6.monitor-eye")
        self.btn_uds = button("Abrir UDS", "mdi6.car-wrench")
        self.btn_disc = button("Desconectar", "mdi6.lan-disconnect")
        for i, b in enumerate((self.btn_virtual, self.btn_last, self.btn_dbc, self.btn_rec, self.btn_mon,
                               self.btn_uds, self.btn_disc)):
            grid.addWidget(b, i // 2, i % 2)
        sc.body.addLayout(grid)
        top.addWidget(sc, 2)
        self.root.addLayout(top)

        # Métricas
        mrow = QHBoxLayout()
        mrow.setSpacing(10)
        self.m_rx = MetricTile("Total RX", "0", "mdi6.download")
        self.m_tx = MetricTile("Total TX", "0", "mdi6.upload")
        self.m_rate = MetricTile("Taxa", "0 msg/s", "mdi6.pulse")
        self.m_load = MetricTile("Bus load estimado", "0 %", "mdi6.speedometer")
        self.m_err = MetricTile("Error frames", "0", "mdi6.alert-outline")
        self.m_queue = MetricTile("Saúde das filas", "OK", "mdi6.heart-pulse")
        for m in (self.m_rx, self.m_tx, self.m_rate, self.m_load, self.m_err, self.m_queue):
            mrow.addWidget(m)
        self.root.addLayout(mrow)

        # Módulos ativos
        mods = Card("Módulos ativos")
        self.mod_grid = QGridLayout()
        self.mod_grid.setHorizontalSpacing(18)
        self.mod_labels: dict[str, tuple[StatusDot, QLabel]] = {}
        for i, (key, name) in enumerate((("logger", "Gravação"), ("dbc", "Bancos DBC"),
                                         ("tx", "Transmissões cíclicas"), ("replay", "Replay"),
                                         ("isotp", "ISO-TP"), ("uds", "Sessão UDS"), ("script", "Script"),
                                         ("filters", "Filtros"), ("sim", "Simulador"))):
            dot = StatusDot(theme.current().border)
            title = QLabel(f"<b>{name}</b>")
            title.setStyleSheet("background: transparent;")
            detail = QLabel("—")
            detail.setObjectName("Muted")
            r, c = divmod(i, 3)
            box = QHBoxLayout()
            box.addWidget(dot)
            col = QVBoxLayout()
            col.setSpacing(0)
            col.addWidget(title)
            col.addWidget(detail)
            box.addLayout(col, 1)
            self.mod_grid.addLayout(box, r, c)
            self.mod_labels[key] = (dot, detail)
        mods.body.addLayout(self.mod_grid)
        self.root.addWidget(mods)

        # Top IDs
        top_ids = Card("IDs mais frequentes")
        self.top_ids = QLabel("—")
        self.top_ids.setFont(theme.mono_font(10))
        self.top_ids.setStyleSheet("background: transparent;")
        top_ids.body.addWidget(self.top_ids)
        top_ids.body.addStretch(1)
        self.root.addWidget(top_ids, 1)

        self.btn_virtual.clicked.connect(window.start_virtual)
        self.btn_last.clicked.connect(self._connect_last)
        self.btn_dbc.clicked.connect(lambda: window.goto("DbcPage", "open"))
        self.btn_rec.clicked.connect(lambda: window.goto("LoggerPage", "start"))
        self.btn_mon.clicked.connect(lambda: window.goto("MonitorPage"))
        self.btn_uds.clicked.connect(lambda: window.goto("UdsPage"))
        self.btn_disc.clicked.connect(window.disconnect_bus)
        bridge.connection_changed.connect(self._on_conn)
        self._on_conn(None)

    def _connect_last(self) -> None:
        if not self.app.settings.last_profile:
            self.window.goto("ConnectionPage")
            self.window.show_message("Nenhum perfil usado anteriormente — configure a conexão.")
            return

        def done(ok):
            if not ok:
                self.window.goto("ConnectionPage")

        run_task(self.app.connect_last_profile, done, lambda e: show_error(self, e, "Falha ao conectar"))

    def _on_conn(self, ev) -> None:
        p = theme.current()
        c = self.app.connection
        state = ev.state if ev is not None else c.state
        color = {ConnectionState.CONNECTED: p.success, ConnectionState.LISTEN_ONLY: p.cyan,
                 ConnectionState.CONNECTING: p.warning, ConnectionState.ERROR: p.error}.get(state, p.border)
        self.dot.set_color(color)
        self.conn_state.setText(state.value)
        if c.is_connected and c.config and c.adapter:
            cfg = c.config
            caps = c.capabilities
            lines = [
                f"<b>{c.adapter.manufacturer}</b> — {c.adapter.display_name}",
                f"Canal: <b>{cfg.channel}</b> · Backend: {c.adapter.backend}",
                f"Protocolo: <b>{cfg.protocol.value}</b> · {cfg.summary()}",
            ]
            if c.profile_name:
                lines.append(f"Perfil: {c.profile_name}")
            if caps and caps.notes:
                lines.append(f"<span style='color:{p.text_muted}'>{caps.notes[0]}</span>")
            self.conn_details.setText("<br>".join(lines))
        elif ev is not None and ev.error is not None:
            self.conn_details.setText(f"<span style='color:{p.error}'>{ev.description}</span>")
        else:
            self.conn_details.setText("Nenhuma interface conectada. Use <b>Iniciar Virtual CAN</b> para "
                                      "explorar sem hardware ou configure um adaptador no Connection Manager.")
        connected = c.is_connected
        self.btn_rec.setEnabled(connected)
        self.btn_disc.setEnabled(connected)

    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        p = theme.current()
        a = self.app
        snap = a.statistics.snapshot(with_ids=True)
        self.m_rx.set(fmt_count(snap.rx_total), f"{snap.rx_rate:.0f} msg/s", p.rx)
        self.m_tx.set(fmt_count(snap.tx_total), f"{snap.tx_rate:.0f} msg/s", p.tx)
        self.m_rate.set(f"{snap.rate:.0f} msg/s", f"pico {snap.rate_peak:.0f}")
        load_color = p.error if snap.bus_load > 80 else p.warning if snap.bus_load > 50 else None
        self.m_load.set(f"{snap.bus_load:.1f} %", f"pico {snap.bus_load_peak:.1f} %", load_color)
        self.m_err.set(fmt_count(snap.error_frames), "", p.error if snap.error_frames else None)
        if snap.dropped_total:
            self.m_queue.set(f"{fmt_count(snap.dropped_total)} perdas", "descarte interno detectado", p.error)
        else:
            worst = max((q.fill_ratio for q in snap.queues), default=0.0)
            self.m_queue.set("0 perdas", f"ocupação máx. {worst * 100:.0f} %", p.success)

        def mod(key: str, active: bool, detail: str, color: str | None = None) -> None:
            dot, lbl = self.mod_labels[key]
            dot.set_color(color or (p.success if active else p.border))
            lbl.setText(detail if detail else ("Ativo" if active else "Inativo"))

        lg = a.logger.refresh_status()
        if lg.recording:
            mod("logger", True, f"{lg.file_path.split(chr(92))[-1]} · {fmt_duration(lg.duration_s)} · "
                f"{fmt_bytes(lg.size_bytes)}" + (" · PAUSADO" if lg.paused else ""),
                p.error if lg.dropped else p.success)
        else:
            mod("logger", False, f"Última: {lg.last_status}" if lg.last_status else "")
        dbcs = a.dbc.names()
        mod("dbc", bool(dbcs), ", ".join(dbcs) if dbcs else "Nenhum banco carregado")
        n = a.transmission.active_jobs
        mod("tx", n > 0, f"{n} ativa(s)" if n else "", p.tx if n else None)
        mod("replay", a.replay.active, a.replay.progress.state.value if a.replay.active else "")
        mod("isotp", a.isotp.is_open, a.isotp.config.describe() if a.isotp.is_open and a.isotp.config else "")
        u = a.uds.state
        mod("uds", u.connected, f"{u.profile} · sessão 0x{u.session:02X}" + (" · TP" if u.tester_present else "")
            if u.connected else "")
        run = a.scripting.run
        mod("script", a.scripting.running, run.name if run and a.scripting.running else "")
        mod("filters", a.filters.hardware_active or a.filters.software_active, a.filters.summary(),
            p.warning if (a.filters.hardware_active or a.filters.software_active) else None)
        sim = a.connection.simulation_active
        mod("sim", sim, "Tráfego + ECU UDS simulada" if sim else "")

        top = sorted(snap.per_id, key=lambda s: s.count, reverse=True)[:8]
        if top:
            lines = []
            for s in top:
                _ch, cid, ext = s.key
                hz = f"{s.hz:7.1f} Hz" if s.hz else "      — "
                name = ""
                info = a.dbc.decoder.manager.lookup(cid, ext)
                if info is not None:
                    name = info.name
                lines.append(f"{format_can_id(cid, ext):>8}  {fmt_count(s.count):>9}  {hz}  {name}")
            self.top_ids.setText("<pre style='margin:0'>" + "\n".join(lines) + "</pre>")
        else:
            self.top_ids.setText("—")
