# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Barramento interno de eventos da aplicação (thread-safe, sem dependência de Qt).

Assinantes recebem eventos na thread que os publicou; a camada de UI faz a ponte
para a thread principal do Qt.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, TypeVar

log = logging.getLogger(__name__)


class ConnectionState(StrEnum):
    DISCONNECTED = "Desconectado"
    CONNECTING = "Conectando"
    CONNECTED = "Conectado"
    LISTEN_ONLY = "Listen-Only"
    ERROR = "Erro"


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass(slots=True)
class Event:
    timestamp: float = field(default_factory=time.time, kw_only=True)


@dataclass(slots=True)
class ConnectionStateChanged(Event):
    state: ConnectionState
    description: str = ""
    error: Exception | None = None


@dataclass(slots=True)
class BusErrorEvent(Event):
    """Falha crítica no barramento (desconexão física, bus-off, erro de driver)."""

    message: str
    critical: bool = True
    error: Exception | None = None


@dataclass(slots=True)
class Notification(Event):
    """Mensagem para o usuário (barra de status / toast)."""

    text: str
    severity: Severity = Severity.INFO
    source: str = ""


@dataclass(slots=True)
class ModuleStatusChanged(Event):
    """Mudança de estado de um módulo (gravação, replay, script, UDS...)."""

    module: str
    active: bool
    detail: str = ""
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class FiltersChanged(Event):
    hardware_active: bool
    software_active: bool
    summary: str = ""


@dataclass(slots=True)
class DbcChanged(Event):
    databases: list[str] = field(default_factory=list)


E = TypeVar("E", bound=Event)
Handler = Callable[[Any], None]


class EventBus:
    """Pub/sub tipado: ``subscribe(Tipo, handler)`` recebe instâncias do tipo e subclasses."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._handlers: dict[type, list[Handler]] = {}

    def subscribe(self, event_type: type[E], handler: Callable[[E], None]) -> Callable[[], None]:
        with self._lock:
            self._handlers.setdefault(event_type, []).append(handler)

        def unsubscribe() -> None:
            with self._lock:
                handlers = self._handlers.get(event_type, [])
                if handler in handlers:
                    handlers.remove(handler)

        return unsubscribe

    def publish(self, event: Event) -> None:
        with self._lock:
            targets = [
                h for etype, hs in self._handlers.items() if isinstance(event, etype) for h in hs
            ]
        for handler in targets:
            try:
                handler(event)
            except Exception:  # um assinante defeituoso não derruba o publicador
                log.exception("Erro no handler de evento %s", type(event).__name__)

    def notify(self, text: str, severity: Severity = Severity.INFO, source: str = "") -> None:
        self.publish(Notification(text=text, severity=severity, source=source))
