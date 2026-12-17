# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Janela principal: navegação lateral, telas empilhadas, barra de status e menus."""

from __future__ import annotations

import logging
import os
import time
from typing import TYPE_CHECKING

from PySide6.QtCore import QByteArray, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QIcon, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from canbus_studio.__version__ import __app_name__, __version__
from canbus_studio.core.events import ConnectionState, Severity
from canbus_studio.infrastructure.storage.paths import resources_dir
from canbus_studio.ui import theme
from canbus_studio.ui.qt_bridge import QtEventBridge
from canbus_studio.ui.widgets.common import StatusDot, fmt_count, icon, show_error
from canbus_studio.ui.widgets.page import Page

if TYPE_CHECKING:  # pragma: no cover
    from canbus_studio.app.application import Application

log = logging.getLogger(__name__)


class MainWindow(QMainWindow):
    def __init__(self, app: Application) -> None:
        super().__init__()
        self.app = app
        self.bridge = QtEventBridge(app.events)
        self.setWindowTitle(f"{__app_name__} {__version__}")
        ico = resources_dir() / "icons" / "app.ico"
        if ico.exists():
            self.setWindowIcon(QIcon(str(ico)))
        self.resize(1440, 900)
        self.setMinimumSize(1100, 700)
        self._tick = 0
        self.pages: list[Page] = []
        self._page_index: dict[str, int] = {}
        self._build()
        self._build_status_bar()
        self._build_menu()
        self.bridge.connection_changed.connect(self._on_connection)
        self.bridge.notification.connect(self._on_notification)
        self.bridge.filters_changed.connect(lambda _e: self._update_indicators())
        self.bridge.module_status.connect(lambda _e: self._update_indicators())
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._on_timer)
        self.apply_refresh_rate()
        self.timer.start()
        geo = app.settings.window_geometry
        if geo:
            try:
                self.restoreGeometry(QByteArray.fromBase64(geo.encode()))
            except Exception:
                pass
        self._update_indicators()

    # ------------------------------------------------------------------ construção
    def _build(self) -> None:
        from canbus_studio.ui.connection.page import ConnectionPage
        from canbus_studio.ui.dashboard.page import DashboardPage
        from canbus_studio.ui.dbc.page import DbcPage
        from canbus_studio.ui.filters.page import FiltersPage
        from canbus_studio.ui.isotp.page import IsoTpPage
        from canbus_studio.ui.logger.page import LoggerPage
        from canbus_studio.ui.monitor.page import MonitorPage
        from canbus_studio.ui.plotter.page import PlotterPage
        from canbus_studio.ui.replay.page import ReplayPage
        from canbus_studio.ui.scripting.page import ScriptingPage
        from canbus_studio.ui.settings.page import SettingsPage
        from canbus_studio.ui.statistics.page import StatisticsPage
        from canbus_studio.ui.transmit.page import TransmitPage
        from canbus_studio.ui.uds.page import UdsPage

        central = QWidget()
        lay = QHBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        side = QWidget()
        side.setObjectName("Sidebar")
        side.setFixedWidth(230)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 14, 0, 10)
        brand = QHBoxLayout()
        brand.setContentsMargins(16, 0, 12, 10)
        logo = QLabel()
        pm = QPixmap(str(resources_dir() / "icons" / "app_64.png"))
        if not pm.isNull():
            logo.setPixmap(pm.scaled(38, 38, Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation))
        brand.addWidget(logo)
        names = QVBoxLayout()
        names.setSpacing(0)
        t = QLabel("CANBUS <span style='font-weight:400'>Studio</span>")
        t.setObjectName("SidebarTitle")
        names.addWidget(t)
        st = QLabel(f"v{__version__} · CAN / CAN FD")
        st.setObjectName("SidebarSubtitle")
        names.addWidget(st)
        brand.addLayout(names, 1)
        sl.addLayout(brand)

        self.nav = QListWidget()
        self.nav.setIconSize(QSize(18, 18))
        self.nav.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        sl.addWidget(self.nav, 1)
        self.side_status = QLabel("● Desconectado")
        self.side_status.setStyleSheet("color:#B8C9D9; padding: 6px 18px; background: transparent;")
        self.side_status.setWordWrap(True)
        sl.addWidget(self.side_status)
        lay.addWidget(side)

        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        page_classes = [DashboardPage, ConnectionPage, MonitorPage, TransmitPage, FiltersPage, LoggerPage,
                        StatisticsPage, PlotterPage, ReplayPage, DbcPage, IsoTpPage, UdsPage, ScriptingPage,
                        SettingsPage]
        for cls in page_classes:
            page = cls(self.app, self.bridge, self)
            self.pages.append(page)
            self._page_index[cls.__name__] = self.stack.addWidget(page)
            item = QListWidgetItem(icon(page.icon_name, "#B8C9D9"), page.title)
            self.nav.addItem(item)
        self.nav.currentRowChanged.connect(self._on_nav)
        self.nav.setCurrentRow(0)

    def _build_status_bar(self) -> None:
        sb = self.statusBar()
        self.sb_dot = StatusDot(theme.current().border)
        self.sb_conn = QLabel("Desconectado")
        self.sb_filters = QLabel("")
        self.sb_rec = QLabel("")
        self.sb_counts = QLabel("")
        self.sb_drops = QLabel("")
        self.sb_msg = QLabel("")
        box = QWidget()
        bl = QHBoxLayout(box)
        bl.setContentsMargins(8, 0, 0, 0)
        bl.addWidget(self.sb_dot)
        bl.addWidget(self.sb_conn)
        sb.addWidget(box)
        sb.addWidget(self.sb_msg, 1)
        for w in (self.sb_filters, self.sb_rec, self.sb_drops, self.sb_counts):
            sb.addPermanentWidget(w)

    def _build_menu(self) -> None:
        mb = self.menuBar()
        m_file = mb.addMenu("&Arquivo")
        self._action(m_file, "Carregar DBC…", lambda: self.goto("DbcPage", "open"), "Ctrl+D")
        self._action(m_file, "Abrir captura para Replay…", lambda: self.goto("ReplayPage", "open"), "Ctrl+O")
        m_file.addSeparator()
        self._action(m_file, "Abrir pasta de dados", lambda: self._open_path(self.app.paths.data_dir))
        self._action(m_file, "Abrir pasta de capturas", lambda: self._open_path(self.app.captures_dir))
        m_file.addSeparator()
        self._action(m_file, "Sair", self.close, "Ctrl+Q")

        m_bus = mb.addMenu("&Barramento")
        self._action(m_bus, "Iniciar Virtual CAN (simulado)", self.start_virtual, "F5")
        self._action(m_bus, "Desconectar", self.disconnect_bus, "Shift+F5")
        m_bus.addSeparator()
        stop = self._action(m_bus, "STOP ALL TX", self.stop_all_tx, "Ctrl+Shift+S")
        stop.setIcon(icon("mdi6.close-octagon", theme.current().error))
        self._action(m_bus, "Emergency Stop do Replay", self.app.replay.stop, "Ctrl+Shift+X")

        m_view = mb.addMenu("&Exibir")
        for i, p in enumerate(self.pages):
            self._action(m_view, p.title, lambda _c=False, i=i: self.nav.setCurrentRow(i),
                         f"Ctrl+{i + 1}" if i < 9 else None)

        m_help = mb.addMenu("Aj&uda")
        self._action(m_help, "Abrir log da aplicação (app.log)", lambda: self._open_path(self.app.paths.logs_dir / "app.log"))
        self._action(m_help, "Sobre / Licenças", lambda: self.goto("SettingsPage", "about"))

    def _action(self, menu, text, slot, shortcut=None) -> QAction:
        act = QAction(text, self)
        act.triggered.connect(slot)
        if shortcut:
            act.setShortcut(QKeySequence(shortcut))
        menu.addAction(act)
        return act

    # ------------------------------------------------------------------ navegação
    def _on_nav(self, row: int) -> None:
        if row < 0:
            return
        self.stack.setCurrentIndex(row)
        self.pages[row].on_show()

    def goto(self, page_name: str, action: str | None = None) -> Page:
        idx = self._page_index[page_name]
        self.nav.setCurrentRow(idx)
        page = self.pages[idx]
        if action and hasattr(page, "handle_action"):
            page.handle_action(action)
        return page

    def page(self, page_name: str) -> Page:
        return self.pages[self._page_index[page_name]]

    # ------------------------------------------------------------------ ações globais
    def start_virtual(self) -> None:
        from canbus_studio.ui.qt_bridge import run_task

        self.show_message("Iniciando Virtual CAN com simulador…")
        run_task(lambda: self.app.start_virtual(fd=True), lambda _r: self.show_message("Virtual CAN conectado"),
                 lambda e: show_error(self, e, "Falha ao iniciar Virtual CAN"))

    def disconnect_bus(self) -> None:
        from canbus_studio.ui.qt_bridge import run_task

        run_task(lambda: self.app.connection.disconnect("Desconectado pelo usuário"))

    def stop_all_tx(self) -> None:
        n = self.app.transmission.stop_all("STOP ALL TX (usuário)")
        self.show_message(f"STOP ALL TX: {n} transmissão(ões) cíclica(s) interrompida(s)")

    def show_message(self, text: str, timeout_ms: int = 6000) -> None:
        self.sb_msg.setText(text)
        QTimer.singleShot(timeout_ms, lambda t=text: self.sb_msg.text() == t and self.sb_msg.setText(""))

    @staticmethod
    def _open_path(path) -> None:
        if os.path.exists(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def apply_refresh_rate(self) -> None:
        self.timer.setInterval(int(1000 / max(5, self.app.settings.ui_refresh_hz)))

    # ------------------------------------------------------------------ eventos
    def _on_connection(self, ev) -> None:
        p = theme.current()
        color = {ConnectionState.CONNECTED: p.success, ConnectionState.LISTEN_ONLY: p.cyan,
                 ConnectionState.CONNECTING: p.warning, ConnectionState.ERROR: p.error}.get(ev.state, p.border)
        self.sb_dot.set_color(color)
        text = ev.description if ev.state in (ConnectionState.CONNECTED, ConnectionState.LISTEN_ONLY) else ev.state.value
        if ev.state is ConnectionState.LISTEN_ONLY:
            text = "LISTEN-ONLY · " + text
        self.sb_conn.setText(text)
        self.side_status.setText(f"<span style='color:{color}'>●</span> {ev.state.value}"
                                 + (f"<br><span style='font-size:8pt'>{self.app.connection.description()}</span>"
                                    if self.app.connection.is_connected else ""))
        if ev.state is ConnectionState.DISCONNECTED and ev.description not in ("Desconectado pelo usuário", "Reconexão"):
            self.show_message(ev.description)

    def _on_notification(self, ev) -> None:
        p = theme.current()
        color = {Severity.ERROR: p.error, Severity.WARNING: p.warning}.get(ev.severity, p.text_muted)
        self.sb_msg.setStyleSheet(f"color: {color};")
        self.show_message(f"[{ev.source}] {ev.text}" if ev.source else ev.text, 10000)

    def _update_indicators(self) -> None:
        p = theme.current()
        f = self.app.filters
        parts = []
        if f.hardware_active:
            parts.append("HW")
        if f.software_active:
            parts.append("SW")
        self.sb_filters.setText(f"<span style='color:{p.warning}'>⧩ Filtros ativos: {'+'.join(parts)}</span>"
                                if parts else "")
        self.sb_filters.setToolTip(f.summary())
        lg = self.app.logger
        if lg.recording:
            self.sb_rec.setText(f"<span style='color:{p.error}'>● REC</span> "
                                + ("(pausado)" if lg.status.paused else ""))
        else:
            self.sb_rec.setText("")

    def _on_timer(self) -> None:
        self._tick += 1
        try:
            self.app.monitor.poll()
        except Exception:
            log.exception("Falha no poll do monitor")
        idx = self.stack.currentIndex()
        page = self.pages[idx] if idx >= 0 else None
        if page is not None and self._tick % max(1, page.refresh_divider) == 0:
            try:
                page.refresh()
            except Exception:
                log.exception("Falha ao atualizar a tela %s", page.title)
        if self._tick % 6 == 0:
            self._update_status_counts()

    def _update_status_counts(self) -> None:
        p = theme.current()
        d = self.app.dispatcher
        self.sb_counts.setText(f"<span style='color:{p.rx}'>RX {fmt_count(d.rx_count)}</span>  "
                               f"<span style='color:{p.tx}'>TX {fmt_count(d.tx_count)}</span>  "
                               f"ERR {fmt_count(d.error_frames)}")
        drops = d.total_dropped
        self.sb_drops.setText(f"<span style='color:{p.error}'>⚠ {fmt_count(drops)} descartes na fila</span>"
                              if drops else "")
        self._update_indicators()

    # ------------------------------------------------------------------ encerramento
    def closeEvent(self, event) -> None:  # noqa: N802
        try:
            self.app.settings_store.update(window_geometry=bytes(self.saveGeometry().toBase64()).decode())
        except Exception:
            log.exception("Falha ao salvar geometria")
        self.timer.stop()
        for p in self.pages:
            try:
                p.shutdown()
            except Exception:
                log.exception("Falha ao encerrar tela")
        self.bridge.close()
        t0 = time.time()
        self.app.shutdown()
        log.info("Encerrado em %.2fs", time.time() - t0)
        event.accept()
