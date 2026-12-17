# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Ponte EventBus → sinais Qt e execução de tarefas bloqueantes fora da thread da UI."""

from __future__ import annotations

import logging
import traceback
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot

from canbus_studio.core.events import (
    BusErrorEvent,
    ConnectionStateChanged,
    DbcChanged,
    EventBus,
    FiltersChanged,
    ModuleStatusChanged,
    Notification,
)

log = logging.getLogger(__name__)


class QtEventBridge(QObject):
    """Reemite eventos do núcleo como sinais Qt (entrega enfileirada na thread principal)."""

    connection_changed = Signal(object)
    bus_error = Signal(object)
    notification = Signal(object)
    module_status = Signal(object)
    filters_changed = Signal(object)
    dbc_changed = Signal(object)

    def __init__(self, events: EventBus) -> None:
        super().__init__()
        self._unsubs = [
            events.subscribe(ConnectionStateChanged, self.connection_changed.emit),
            events.subscribe(BusErrorEvent, self.bus_error.emit),
            events.subscribe(Notification, self.notification.emit),
            events.subscribe(ModuleStatusChanged, self.module_status.emit),
            events.subscribe(FiltersChanged, self.filters_changed.emit),
            events.subscribe(DbcChanged, self.dbc_changed.emit),
        ]

    def close(self) -> None:
        for u in self._unsubs:
            u()


class _TaskSignals(QObject):
    done = Signal(object)
    failed = Signal(object, str)


class _Task(QRunnable):
    def __init__(self, fn: Callable[[], Any]) -> None:
        super().__init__()
        self.fn = fn
        self.signals = _TaskSignals()
        self.setAutoDelete(True)

    @Slot()
    def run(self) -> None:
        try:
            result = self.fn()
        except BaseException as exc:  # noqa: BLE001 - repassado à UI
            self.signals.failed.emit(exc, traceback.format_exc())
            return
        self.signals.done.emit(result)


_live: set[_TaskSignals] = set()


def run_task(fn: Callable[[], Any], on_done: Callable[[Any], None] | None = None,
             on_error: Callable[[BaseException], None] | None = None) -> None:
    """Executa ``fn`` no pool de threads e entrega o resultado na thread da UI (RF-008)."""
    task = _Task(fn)
    sig = task.signals
    _live.add(sig)

    def _done(result: Any) -> None:
        _live.discard(sig)
        if on_done is not None:
            on_done(result)

    def _failed(exc: BaseException, tb: str) -> None:
        _live.discard(sig)
        log.debug("Tarefa falhou:\n%s", tb)
        if on_error is not None:
            on_error(exc)
        else:
            log.error("Tarefa em segundo plano falhou: %s", exc)

    sig.done.connect(_done)
    sig.failed.connect(_failed)
    QThreadPool.globalInstance().start(task)
