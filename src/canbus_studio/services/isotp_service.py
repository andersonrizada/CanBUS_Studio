# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""IsoTpService — console ISO-TP sobre o barramento ativo, com histórico de PDUs."""

from __future__ import annotations

import logging
import threading
from collections import deque

from canbus_studio.core.dispatcher import BusDispatcher
from canbus_studio.core.events import EventBus, ModuleStatusChanged
from canbus_studio.core.exceptions import CanStudioError, NotConnectedError
from canbus_studio.protocols.isotp import IsoTpChannel, IsoTpConfig, PduEvent
from canbus_studio.services.connection_service import ConnectionService

log = logging.getLogger(__name__)


class IsoTpService:
    def __init__(self, events: EventBus, dispatcher: BusDispatcher, connection: ConnectionService) -> None:
        self.events = events
        self.dispatcher = dispatcher
        self.connection = connection
        self.channel: IsoTpChannel | None = None
        self.config: IsoTpConfig | None = None
        self.history: deque[PduEvent] = deque(maxlen=5000)
        self.event_count = 0
        self._hist_lock = threading.Lock()
        self._rx_thread: threading.Thread | None = None
        self._stop = threading.Event()
        connection.add_disconnect_hook(lambda _r: self.close())

    @property
    def is_open(self) -> bool:
        return self.channel is not None

    def open(self, config: IsoTpConfig) -> None:
        if not self.connection.is_connected:
            raise NotConnectedError()
        if config.can_fd and not self.connection.is_fd:
            raise CanStudioError("ISO-TP CAN FD requer conexão em modo CAN FD",
                                 hint="Reconecte com o protocolo CAN FD ou desmarque 'CAN FD' no ISO-TP.")
        self.close()
        self.config = config
        self.channel = IsoTpChannel(config, self.dispatcher, self._send, name="console", on_event=self._on_event)
        self.channel.start()
        self._stop.clear()
        self._rx_thread = threading.Thread(target=self._rx_loop, name="isotp-console-rx", daemon=True)
        self._rx_thread.start()
        self.events.publish(ModuleStatusChanged(module="isotp", active=True, detail=config.describe()))

    def close(self) -> None:
        self._stop.set()
        if self._rx_thread is not None and self._rx_thread is not threading.current_thread():
            self._rx_thread.join(1.0)
        self._rx_thread = None
        if self.channel is not None:
            self.channel.stop()
            self.channel = None
            self.events.publish(ModuleStatusChanged(module="isotp", active=False))

    def send(self, data: bytes, functional: bool = False) -> None:
        if self.channel is None:
            raise CanStudioError("Abra o canal ISO-TP antes de enviar")
        self.channel.send(data, functional=functional)

    def _send(self, msg) -> None:
        self.connection.send(msg, "SCRIPT")

    def _rx_loop(self) -> None:
        while not self._stop.is_set():
            ch = self.channel
            if ch is None:
                break
            try:
                ch.recv(timeout=0.2)
            except Exception:
                log.exception("Erro na recepção ISO-TP")

    def _on_event(self, ev: PduEvent) -> None:
        with self._hist_lock:
            self.history.append(ev)
            self.event_count += 1

    def snapshot(self) -> tuple[int, list[PduEvent]]:
        """``(contador_total, eventos)`` — a UI compara o contador para saber se há novidades."""
        with self._hist_lock:
            return self.event_count, list(self.history)

    def clear_history(self) -> None:
        with self._hist_lock:
            self.history.clear()
            self.event_count += 1
