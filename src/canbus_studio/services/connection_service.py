# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""ConnectionService — ciclo de vida da conexão, perfis, envio de frames e simulação."""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from canbus_studio.core.capabilities import CANCapabilities
from canbus_studio.core.configuration import CANConfiguration
from canbus_studio.core.dispatcher import BusDispatcher
from canbus_studio.core.events import (
    BusErrorEvent,
    ConnectionState,
    ConnectionStateChanged,
    EventBus,
    Severity,
)
from canbus_studio.core.exceptions import (
    CanStudioError,
    HardwareError,
    ListenOnlyError,
    NotConnectedError,
)
from canbus_studio.core.message import CANMessage
from canbus_studio.hardware.adapter_manager import AdapterManager
from canbus_studio.hardware.adapters.base import HardwareAdapter
from canbus_studio.hardware.adapters.virtual import TrafficSimulator
from canbus_studio.infrastructure.database.repositories import HardwareProfileRepository

log = logging.getLogger(__name__)

DisconnectHook = Callable[[str], None]


class ConnectionService:
    def __init__(self, events: EventBus, dispatcher: BusDispatcher, adapters: AdapterManager,
                 profiles: HardwareProfileRepository) -> None:
        self.events = events
        self.dispatcher = dispatcher
        self.adapters = adapters
        self.profiles = profiles
        self.state = ConnectionState.DISCONNECTED
        self.config: CANConfiguration | None = None
        self.adapter: HardwareAdapter | None = None
        self.capabilities: CANCapabilities | None = None
        self.profile_name: str | None = None
        self.connected_at: float | None = None
        self._bus: Any = None
        self._notifier: Any = None
        self._send_lock = threading.Lock()
        self._state_lock = threading.RLock()
        self._disconnect_hooks: list[DisconnectHook] = []
        self._connect_hooks: list[Callable[[], None]] = []
        self.traffic_sim: TrafficSimulator | None = None
        self.ecu_sim: Any = None
        self.hw_filters: list[dict] | None = None
        self.tx_errors = 0
        dispatcher.add_error_handler(self._on_receive_error)

    # ------------------------------------------------------------------ hooks
    def add_disconnect_hook(self, hook: DisconnectHook) -> None:
        """Executado antes do fechamento do barramento (cancelamento de TX cíclico, replay...)."""
        self._disconnect_hooks.append(hook)

    def add_connect_hook(self, hook: Callable[[], None]) -> None:
        self._connect_hooks.append(hook)

    # ------------------------------------------------------------------ estado
    @property
    def is_connected(self) -> bool:
        return self._bus is not None

    @property
    def is_listen_only(self) -> bool:
        return bool(self.config and self.config.listen_only)

    @property
    def is_fd(self) -> bool:
        return bool(self.config and self.config.is_fd)

    @property
    def is_physical(self) -> bool:
        return bool(self.adapter and self.adapter.is_physical)

    @property
    def can_transmit(self) -> bool:
        return self.is_connected and not self.is_listen_only

    @property
    def bus(self) -> Any:
        return self._bus

    def description(self) -> str:
        if not self.config or not self.adapter:
            return "Desconectado"
        return f"{self.adapter.display_name} · {self.config.channel} · {self.config.summary()}"

    def _set_state(self, state: ConnectionState, description: str = "", error: Exception | None = None) -> None:
        self.state = state
        self.events.publish(ConnectionStateChanged(state=state, description=description or self.description(),
                                                   error=error))

    # ------------------------------------------------------------------ conexão
    def connect(self, config: CANConfiguration, simulate: bool = False, simulate_ecu: bool = False,
                extra_load_hz: int = 0, profile_name: str | None = None) -> None:
        """Abre o barramento (bloqueante: chamar fora da thread da UI)."""
        import can

        with self._state_lock:
            if self.is_connected:
                self.disconnect("Reconexão")
            self._set_state(ConnectionState.CONNECTING, f"Conectando em {config.channel}…")
            try:
                bus, adapter, caps = self.adapters.open_bus(config)
            except CanStudioError as exc:
                self._set_state(ConnectionState.ERROR, exc.message, exc)
                raise
            self._bus = bus
            self.config = config
            self.adapter = adapter
            self.capabilities = caps
            self.profile_name = profile_name
            self.connected_at = time.time()
            self.tx_errors = 0
            self.dispatcher.channel_label = config.channel
            self.dispatcher.reset_counters()
            if self.hw_filters:
                self._apply_hw_filters()
            self._notifier = can.Notifier(bus, [self.dispatcher], timeout=0.05)
            if not adapter.is_physical and simulate:
                self.start_simulation(extra_load_hz=extra_load_hz, ecu=simulate_ecu)
            state = ConnectionState.LISTEN_ONLY if config.listen_only else ConnectionState.CONNECTED
            self._set_state(state)
            log.info("Conectado: %s", self.description())
        for hook in list(self._connect_hooks):
            try:
                hook()
            except Exception:
                log.exception("Hook de conexão falhou")

    def disconnect(self, reason: str = "Desconectado pelo usuário") -> None:
        with self._state_lock:
            if not self.is_connected:
                return
            for hook in list(self._disconnect_hooks):
                try:
                    hook(reason)
                except Exception:
                    log.exception("Hook de desconexão falhou")
            self.stop_simulation()
            if self._notifier is not None:
                try:
                    self._notifier.stop(timeout=1.0)
                except Exception:
                    log.exception("Falha ao parar o Notifier")
            bus, self._bus, self._notifier = self._bus, None, None
            try:
                bus.shutdown()
            except Exception:
                log.exception("Falha ao encerrar o barramento")
            self.connected_at = None
            log.info("Desconectado: %s", reason)
            self._set_state(ConnectionState.DISCONNECTED, reason)

    def _on_receive_error(self, exc: Exception) -> None:
        """Erro na thread de recepção (cabo removido, bus-off, driver)."""
        msg = f"Falha crítica no barramento: {exc}"
        self.events.publish(BusErrorEvent(message=msg, critical=True, error=exc))
        self.events.notify(msg, Severity.ERROR, "Conexão")
        threading.Thread(target=self.disconnect, args=(msg,), name="auto-disconnect", daemon=True).start()

    # ------------------------------------------------------------------ simulação
    def start_simulation(self, extra_load_hz: int = 0, ecu: bool = True) -> None:
        if not self.is_connected or self.is_physical or self.config is None:
            return
        if self.config.adapter != "virtual":
            return
        self.stop_simulation()
        self.traffic_sim = TrafficSimulator(self.config.channel, fd=self.config.is_fd,
                                            extra_load_hz=extra_load_hz, error_frames=True)
        self.traffic_sim.start()
        if ecu:
            from canbus_studio.protocols.uds.simulator import EcuSimulator

            self.ecu_sim = EcuSimulator(self.config.channel, fd=self.config.is_fd)
            self.ecu_sim.start()

    def stop_simulation(self) -> None:
        if self.traffic_sim is not None:
            self.traffic_sim.stop()
            self.traffic_sim = None
        if self.ecu_sim is not None:
            self.ecu_sim.stop()
            self.ecu_sim = None

    @property
    def simulation_active(self) -> bool:
        return self.traffic_sim is not None and self.traffic_sim.running

    # ------------------------------------------------------------------ transmissão
    def send(self, msg: CANMessage, source: str = "MANUAL") -> CANMessage:
        """Transmite um frame validado e o reinjeta no pipeline como TX."""
        if not self.is_connected:
            raise NotConnectedError()
        if self.is_listen_only:
            raise ListenOnlyError()
        msg.validate(fd_enabled=self.is_fd)
        if not msg.is_extended_id and msg.arbitration_id > 0x7FF:
            raise HardwareError("ID inválido")
        msg.is_rx = False
        msg.channel = self.config.channel if self.config else ""
        pmsg = msg.to_python_can()
        try:
            with self._send_lock:
                self._bus.send(pmsg, timeout=0.2)
        except Exception as exc:
            self.tx_errors += 1
            err = self.adapter.translate_error(exc) if self.adapter else HardwareError(str(exc))
            err.message = f"Falha na transmissão: {err.message}"
            raise err from exc
        msg.timestamp = time.time()
        self.dispatcher.dispatch(msg)
        return msg

    # ------------------------------------------------------------------ filtros HW
    def set_hw_filters(self, filters: list[dict] | None) -> None:
        self.hw_filters = filters
        if self.is_connected:
            self._apply_hw_filters()

    def _apply_hw_filters(self) -> None:
        try:
            self._bus.set_filters(self.hw_filters)
        except Exception as exc:
            log.warning("Falha ao aplicar filtro de hardware: %s", exc)
            self.events.notify(f"Filtro de hardware não aplicado: {exc}", Severity.WARNING, "Filtros")

    # ------------------------------------------------------------------ perfis
    def list_profiles(self) -> list[dict[str, Any]]:
        return self.profiles.list()

    def save_profile(self, name: str, config: CANConfiguration) -> int:
        adapter = self.adapters.adapter(config.adapter)
        row = {
            "name": name, "manufacturer": adapter.manufacturer, "model": adapter.display_name,
            "backend": config.adapter, "channel": config.channel, "is_fd": int(config.is_fd),
            "bitrate": config.bitrate, "data_bitrate": config.data_bitrate,
            "listen_only": int(config.listen_only), "configuration_json": config.model_dump_json(),
        }
        existing = self.profiles.get_by_name(name)
        if existing:
            self.profiles.update(existing["id"], row)
            return existing["id"]
        return self.profiles.insert(row)

    @staticmethod
    def profile_config(row: dict[str, Any]) -> CANConfiguration:
        if row.get("configuration_json"):
            return CANConfiguration.model_validate(json.loads(row["configuration_json"]))
        return CANConfiguration(adapter=row["backend"], channel=row["channel"] or "",
                                bitrate=row["bitrate"] or 500_000,
                                data_bitrate=row["data_bitrate"] or 2_000_000,
                                listen_only=bool(row["listen_only"]))

    def load_profile(self, name: str) -> CANConfiguration:
        row = self.profiles.get_by_name(name)
        if row is None:
            raise CanStudioError(f"Perfil '{name}' não encontrado")
        return self.profile_config(row)

    def delete_profile(self, name: str) -> None:
        row = self.profiles.get_by_name(name)
        if row:
            self.profiles.delete(row["id"])

    def duplicate_profile(self, name: str) -> str:
        row = self.profiles.get_by_name(name)
        if row is None:
            raise CanStudioError(f"Perfil '{name}' não encontrado")
        new_id = self.profiles.duplicate(row["id"])
        return self.profiles.get(new_id)["name"]
