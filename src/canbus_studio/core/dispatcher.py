# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""BusDispatcher: distribuição de frames para consumidores com filas limitadas.

Cada consumidor (Monitor, Logger, Statistics, Plotter, ISO-TP, Scripts) possui sua
própria :class:`BoundedQueue` com capacidade máxima e contador de descartes. Um
consumidor lento nunca bloqueia a thread de recepção nem os demais consumidores.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

from canbus_studio.core.message import CANMessage

log = logging.getLogger(__name__)

T = TypeVar("T")


class BoundedQueue(Generic[T]):
    """Fila FIFO limitada, thread-safe, que descarta (e contabiliza) quando cheia."""

    __slots__ = ("_cv", "_dq", "dropped", "maxsize", "peak", "total_in")

    def __init__(self, maxsize: int = 100_000) -> None:
        if maxsize <= 0:
            raise ValueError("maxsize deve ser positivo")
        self.maxsize = maxsize
        self._dq: deque[T] = deque()
        self._cv = threading.Condition(threading.Lock())
        self.dropped = 0
        self.peak = 0
        self.total_in = 0

    def put(self, item: T) -> bool:
        with self._cv:
            if len(self._dq) >= self.maxsize:
                self.dropped += 1
                return False
            self._dq.append(item)
            self.total_in += 1
            n = len(self._dq)
            if n > self.peak:
                self.peak = n
            self._cv.notify()
            return True

    def get(self, timeout: float | None = None) -> T | None:
        """Retira um item, aguardando até ``timeout`` segundos (``None`` = indefinidamente)."""
        with self._cv:
            if not self._dq:
                if timeout == 0:
                    return None
                self._cv.wait_for(lambda: bool(self._dq), timeout)
                if not self._dq:
                    return None
            return self._dq.popleft()

    def drain(self, max_items: int | None = None) -> list[T]:
        with self._cv:
            if max_items is None or max_items >= len(self._dq):
                out = list(self._dq)
                self._dq.clear()
                return out
            return [self._dq.popleft() for _ in range(max_items)]

    def clear(self) -> None:
        with self._cv:
            self._dq.clear()

    def wake(self) -> None:
        """Acorda consumidores bloqueados em :meth:`get` (ex.: ao encerrar)."""
        with self._cv:
            self._cv.notify_all()

    def __len__(self) -> int:
        return len(self._dq)

    @property
    def fill_ratio(self) -> float:
        return len(self._dq) / self.maxsize


Predicate = Callable[[CANMessage], bool]


class Subscription:
    """Consumidor registrado no dispatcher."""

    def __init__(self, name: str, maxsize: int, predicate: Predicate | None = None) -> None:
        self.name = name
        self.queue: BoundedQueue[CANMessage] = BoundedQueue(maxsize)
        self.predicate = predicate
        self.active = True

    def offer(self, msg: CANMessage) -> None:
        if not self.active:
            return
        pred = self.predicate
        if pred is not None:
            try:
                if not pred(msg):
                    return
            except Exception:  # filtro defeituoso não pode derrubar o pipeline
                log.exception("Predicado do consumidor %s falhou", self.name)
                return
        self.queue.put(msg)

    def get(self, timeout: float | None = None) -> CANMessage | None:
        return self.queue.get(timeout)

    def drain(self, max_items: int | None = None) -> list[CANMessage]:
        return self.queue.drain(max_items)

    @property
    def dropped(self) -> int:
        return self.queue.dropped


@dataclass(slots=True)
class QueueHealth:
    name: str
    size: int
    maxsize: int
    peak: int
    dropped: int

    @property
    def fill_ratio(self) -> float:
        return self.size / self.maxsize if self.maxsize else 0.0


class BusDispatcher:
    """Recebe frames brutos (``python-can``) ou canônicos e os distribui aos consumidores.

    Compatível com ``can.Notifier`` (implementa ``__call__``/``on_message_received``/``on_error``).
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._subs: dict[str, Subscription] = {}
        self._snapshot: tuple[Subscription, ...] = ()
        self._callbacks: tuple[Callable[[CANMessage], None], ...] = ()
        self._error_handlers: list[Callable[[Exception], None]] = []
        self.channel_label = ""
        self.rx_count = 0
        self.tx_count = 0
        self.error_frames = 0
        self.started_at = time.time()

    # ------------------------------------------------------------------ assinaturas
    def subscribe(self, name: str, maxsize: int = 100_000, predicate: Predicate | None = None) -> Subscription:
        with self._lock:
            sub = Subscription(name, maxsize, predicate)
            old = self._subs.get(name)
            if old is not None:
                old.active = False
                old.queue.wake()
            self._subs[name] = sub
            self._snapshot = tuple(self._subs.values())
            return sub

    def unsubscribe(self, name: str) -> None:
        with self._lock:
            sub = self._subs.pop(name, None)
            if sub is not None:
                sub.active = False
                sub.queue.wake()
            self._snapshot = tuple(self._subs.values())

    def get_subscription(self, name: str) -> Subscription | None:
        return self._subs.get(name)

    def add_callback(self, callback: Callable[[CANMessage], None]) -> None:
        """Callback síncrono executado na thread de recepção — deve ser O(1)."""
        with self._lock:
            self._callbacks = (*self._callbacks, callback)

    def remove_callback(self, callback: Callable[[CANMessage], None]) -> None:
        with self._lock:
            self._callbacks = tuple(c for c in self._callbacks if c is not callback)

    def add_error_handler(self, handler: Callable[[Exception], None]) -> None:
        self._error_handlers.append(handler)

    # ------------------------------------------------------------------ entrada
    def __call__(self, msg: Any) -> None:
        self.on_message_received(msg)

    def on_message_received(self, msg: Any) -> None:
        """Entrada vinda do ``can.Notifier`` (thread de recepção)."""
        cmsg = CANMessage.from_python_can(msg, self.channel_label or None)
        cmsg.is_rx = True
        self.dispatch(cmsg)

    def on_error(self, exc: Exception) -> None:
        log.error("Erro na thread de recepção CAN: %s", exc)
        for h in list(self._error_handlers):
            try:
                h(exc)
            except Exception:
                log.exception("Handler de erro do dispatcher falhou")

    def stop(self) -> None:  # interface Listener
        pass

    def dispatch(self, msg: CANMessage) -> None:
        if msg.is_rx:
            self.rx_count += 1
        else:
            self.tx_count += 1
        if msg.is_error_frame:
            self.error_frames += 1
        for cb in self._callbacks:
            try:
                cb(msg)
            except Exception:
                log.exception("Callback do dispatcher falhou")
        for sub in self._snapshot:
            sub.offer(msg)

    # ------------------------------------------------------------------ saúde
    def health(self) -> list[QueueHealth]:
        return [
            QueueHealth(s.name, len(s.queue), s.queue.maxsize, s.queue.peak, s.queue.dropped)
            for s in self._snapshot
        ]

    @property
    def total_dropped(self) -> int:
        return sum(s.queue.dropped for s in self._snapshot)

    def reset_counters(self) -> None:
        self.rx_count = self.tx_count = self.error_frames = 0
        self.started_at = time.time()
        for s in self._snapshot:
            s.queue.dropped = 0
            s.queue.peak = len(s.queue)
