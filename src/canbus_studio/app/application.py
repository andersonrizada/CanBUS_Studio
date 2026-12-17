# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Container da aplicação: cria e conecta todos os serviços (sem dependência de Qt)."""

from __future__ import annotations

import logging

from canbus_studio.app.bootstrap import BootContext, bootstrap
from canbus_studio.app.settings import AppSettings, SettingsStore
from canbus_studio.core.configuration import CANConfiguration, Protocol
from canbus_studio.core.dispatcher import BusDispatcher
from canbus_studio.core.events import ConnectionStateChanged, DbcChanged, EventBus
from canbus_studio.hardware import AdapterManager
from canbus_studio.services.connection_service import ConnectionService
from canbus_studio.services.dbc_service import DbcService
from canbus_studio.services.filter_service import FilterService
from canbus_studio.services.isotp_service import IsoTpService
from canbus_studio.services.logging_service import LoggingService
from canbus_studio.services.monitor_service import MonitorService
from canbus_studio.services.plot_service import PlotService
from canbus_studio.services.replay_service import ReplayService
from canbus_studio.services.scripting_service import ScriptingService
from canbus_studio.services.statistics_service import StatisticsService
from canbus_studio.services.transmission_service import TransmissionService
from canbus_studio.services.uds_service import UdsService

log = logging.getLogger(__name__)


class Application:
    def __init__(self, boot: BootContext | None = None, data_dir: str | None = None) -> None:
        self.boot = boot or bootstrap(data_dir)
        self.paths = self.boot.paths
        self.repos = self.boot.repos
        self.settings_store = SettingsStore(self.repos.settings)
        s = self.settings
        self.events = EventBus()
        self.dispatcher = BusDispatcher()
        self.adapters = AdapterManager()

        self.dbc = DbcService(self.events, self.repos.dbc_files)
        self.connection = ConnectionService(self.events, self.dispatcher, self.adapters,
                                            self.repos.hardware_profiles)
        self.filters = FilterService(self.events, self.repos.settings, self.dbc.decoder.resolve)
        self.monitor = MonitorService(self.dispatcher, s.monitor_buffer_size, s.monitor_queue_size)
        self.monitor.resolver = self.dbc.decoder.resolve
        self.statistics = StatisticsService(self.dispatcher, s.stats_queue_size)
        self.plotter = PlotService(self.dispatcher, self.dbc.decoder, s.plot_queue_size, s.plot_max_points)
        self.transmission = TransmissionService(self.events, self.connection, self.repos.tx_presets,
                                                self.repos.tx_history, self.dbc.encoder)
        self.logger = LoggingService(self.events, self.dispatcher, self.connection, self.repos.sessions)
        self.logger.signal_decoder = self.dbc.decoder.decode_dict
        self.logger.dbc_names = self.dbc.names
        self.replay = ReplayService(self.events, self.dispatcher, self.connection)
        self.isotp = IsoTpService(self.events, self.dispatcher, self.connection)
        self.uds = UdsService(self.events, self.dispatcher, self.connection, self.repos.uds_profiles,
                              self.repos.did_catalog)
        self.scripting = ScriptingService(self, self.events, self.paths.scripts_dir)

        self._apply_settings(s)
        self.settings_store.on_change(self._apply_settings)
        self.filters.on_change(self._apply_filters)
        self.filters.bind_hardware(self.connection.set_hw_filters)
        self._apply_filters()
        self.events.subscribe(ConnectionStateChanged, self._on_connection)
        self.events.subscribe(DbcChanged, lambda _e: self.filters.refresh())

        if s.autoload_dbc:
            for problem in self.dbc.autoload():
                log.warning("DBC: %s", problem)

    # ------------------------------------------------------------------ preferências
    @property
    def settings(self) -> AppSettings:
        return self.settings_store.settings

    def _apply_settings(self, s: AppSettings) -> None:
        self.transmission.auto_pad = s.fd_auto_pad
        self.transmission.pad_byte = s.fd_pad_byte
        self.transmission.history_enabled = s.tx_history_enabled
        if self.monitor.trace.capacity != s.monitor_buffer_size:
            self.monitor.set_buffer_size(s.monitor_buffer_size)

    def _apply_filters(self) -> None:
        self.monitor.set_filter(self.filters.predicate_for("monitor"))
        self.logger.set_filter(self.filters.predicate_for("logger"))
        self.statistics.set_filter(self.filters.predicate_for("statistics"))

    def _on_connection(self, _e: ConnectionStateChanged) -> None:
        cfg = self.connection.config
        if cfg is not None:
            self.statistics.set_bitrates(cfg.bitrate, cfg.data_bitrate if cfg.is_fd else cfg.bitrate)

    # ------------------------------------------------------------------ atalhos
    @property
    def captures_dir(self):
        from pathlib import Path

        return Path(self.settings.captures_dir) if self.settings.captures_dir else self.paths.captures_dir

    def start_virtual(self, fd: bool = True, channel: str = "vcan0") -> None:
        """Atalho do Dashboard: Virtual CAN + simulador + DBC de demonstração."""
        s = self.settings
        if s.autoload_demo_dbc:
            self.dbc.load_demo()
        cfg = CANConfiguration(adapter="virtual", channel=channel,
                               protocol=Protocol.FD if fd else Protocol.CLASSICAL,
                               bitrate=500_000, data_bitrate=2_000_000)
        self.connection.connect(cfg, simulate=s.simulate_traffic, simulate_ecu=s.simulate_ecu,
                                extra_load_hz=s.simulator_extra_load_hz, profile_name="Virtual CAN")

    def connect_last_profile(self) -> bool:
        name = self.settings.last_profile
        if not name:
            return False
        cfg = self.connection.load_profile(name)
        s = self.settings
        self.connection.connect(cfg, simulate=s.simulate_traffic, simulate_ecu=s.simulate_ecu,
                                extra_load_hz=s.simulator_extra_load_hz, profile_name=name)
        return True

    # ------------------------------------------------------------------ encerramento
    def shutdown(self) -> None:
        log.info("Encerrando aplicação")
        for step in (self.scripting.stop, self.replay.stop, self.uds.disconnect, self.isotp.close,
                     lambda: self.logger.stop("encerramento"), lambda: self.connection.disconnect("Encerramento"),
                     self.transmission.shutdown, self.statistics.shutdown, self.plotter.shutdown):
            try:
                step()
            except Exception:
                log.exception("Falha durante o encerramento")
        self.boot.db.close()
