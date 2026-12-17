# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""MonitorService — buffer Trace (circular), agregação Fixed/Overwrite, Δt e busca.

Totalmente independente de Qt: a UI chama :meth:`poll` em um temporizador (20–30 Hz)
e lê os dados por índice (modelos virtuais).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from canbus_studio.core.dispatcher import BusDispatcher, Subscription
from canbus_studio.core.message import CANMessage

TraceEntry = tuple[int, CANMessage, float | None]  # (seq, mensagem, Δt ms)


class RingBuffer:
    """Buffer circular com acesso aleatório O(1) por índice lógico (0 = mais antigo)."""

    __slots__ = ("_buf", "_capacity", "_count", "_head", "total")

    def __init__(self, capacity: int) -> None:
        self._capacity = max(1, capacity)
        self._buf: list = [None] * self._capacity
        self._head = 0  # próxima posição de escrita
        self._count = 0
        self.total = 0  # total já inserido (para detectar descartes)

    def append(self, item) -> None:
        self._buf[self._head] = item
        self._head = (self._head + 1) % self._capacity
        if self._count < self._capacity:
            self._count += 1
        self.total += 1

    def extend(self, items) -> None:
        for it in items:
            self.append(it)

    def __len__(self) -> int:
        return self._count

    def __getitem__(self, index: int):
        if index < 0:
            index += self._count
        if not 0 <= index < self._count:
            raise IndexError(index)
        start = (self._head - self._count) % self._capacity
        return self._buf[(start + index) % self._capacity]

    def clear(self) -> None:
        self._buf = [None] * self._capacity
        self._head = self._count = 0
        self.total = 0

    @property
    def capacity(self) -> int:
        return self._capacity

    @property
    def evicted(self) -> int:
        return self.total - self._count

    def resize(self, capacity: int) -> None:
        items = [self[i] for i in range(max(0, self._count - capacity), self._count)]
        self._capacity = max(1, capacity)
        self._buf = [None] * self._capacity
        self._head = self._count = 0
        total = self.total
        self.extend(items)
        self.total = total


@dataclass(slots=True)
class FixedRow:
    msg: CANMessage
    count: int = 1
    dt_ms: float | None = None
    first_seen: float = 0.0
    byte_changed_at: list[float] = field(default_factory=list)
    dt_min: float | None = None
    dt_max: float | None = None
    dt_sum: float = 0.0
    dt_n: int = 0

    @property
    def hz(self) -> float | None:
        if self.dt_n and self.dt_sum > 0:
            return 1000.0 * self.dt_n / self.dt_sum
        return None


def make_search_predicate(text: str, resolver: Callable[[CANMessage], tuple[str, list[str]] | None] | None
                          ) -> Callable[[CANMessage], bool] | None:
    """Busca por ID (hex), nome de mensagem DBC, ECU ou bytes do payload (``#01 02``)."""
    t = text.strip().lower()
    if not t:
        return None
    if t.startswith("#"):
        needle = t[1:].replace(" ", "")
        return lambda m: needle in m.data.hex()
    t_id = t.removeprefix("0x")

    def pred(m: CANMessage) -> bool:
        if t_id in (f"{m.arbitration_id:08x}" if m.is_extended_id else f"{m.arbitration_id:03x}"):
            return True
        if resolver is not None:
            info = resolver(m)
            if info and (t in info[0].lower() or any(t in s.lower() for s in info[1])):
                return True
        return False

    return pred


class MonitorService:
    MAX_POLL = 50_000

    def __init__(self, dispatcher: BusDispatcher, buffer_size: int = 200_000, queue_size: int = 200_000) -> None:
        self.dispatcher = dispatcher
        self._queue_size = queue_size
        self.trace = RingBuffer(buffer_size)
        self.view: RingBuffer | None = None  # buffer filtrado pela busca
        self.fixed: dict[tuple[str, int, bool], FixedRow] = {}
        self.fixed_order: list[tuple[str, int, bool]] = []
        self._last_ts: dict[tuple[str, int, bool], float] = {}
        self._seq = 0
        self.paused = False
        self.t0 = time.time()
        self._lock = threading.RLock()
        self._search: Callable[[CANMessage], bool] | None = None
        self.search_text = ""
        self.resolver: Callable[[CANMessage], tuple[str, list[str]] | None] | None = None
        self.sub: Subscription = dispatcher.subscribe("monitor", queue_size)
        self.paused_discarded = 0

    # ------------------------------------------------------------------ configuração
    def set_filter(self, predicate: Callable[[CANMessage], bool] | None) -> None:
        self.sub.predicate = predicate

    def set_buffer_size(self, size: int) -> None:
        with self._lock:
            self.trace.resize(size)
            if self.view is not None:
                self.view.resize(size)

    def set_search(self, text: str) -> None:
        with self._lock:
            self.search_text = text
            self._search = make_search_predicate(text, self.resolver)
            if self._search is None:
                self.view = None
                return
            self.view = RingBuffer(self.trace.capacity)
            pred = self._search
            for i in range(len(self.trace)):
                e = self.trace[i]
                if pred(e[1]):
                    self.view.append(e)

    def fixed_matches(self, key: tuple[str, int, bool]) -> bool:
        return self._search is None or self._search(self.fixed[key].msg)

    # ------------------------------------------------------------------ ciclo
    def poll(self, max_items: int | None = None) -> int:
        """Consome a fila do monitor; chamado pelo temporizador da UI. Retorna novos itens."""
        batch = self.sub.drain(max_items or self.MAX_POLL)
        if not batch:
            return 0
        if self.paused:
            self.paused_discarded += len(batch)
            return 0
        now = time.monotonic()
        with self._lock:
            last = self._last_ts
            search = self._search
            for m in batch:
                key = (m.channel, m.arbitration_id, m.is_extended_id)
                prev = last.get(key)
                dt = (m.timestamp - prev) * 1000.0 if prev is not None else None
                last[key] = m.timestamp
                self._seq += 1
                entry = (self._seq, m, dt)
                self.trace.append(entry)
                if search is not None and search(m):
                    self.view.append(entry)
                row = self.fixed.get(key)
                if row is None:
                    self.fixed[key] = FixedRow(m, 1, None, m.timestamp, [now] * len(m.data))
                    self.fixed_order.append(key)
                else:
                    old = row.msg.data
                    new = m.data
                    changed = row.byte_changed_at
                    if len(changed) != len(new):
                        changed[:] = [now] * len(new)
                    else:
                        for i in range(len(new)):
                            if i >= len(old) or old[i] != new[i]:
                                changed[i] = now
                    row.msg = m
                    row.count += 1
                    row.dt_ms = dt
                    if dt is not None and dt >= 0:
                        row.dt_sum += dt
                        row.dt_n += 1
                        row.dt_min = dt if row.dt_min is None else min(row.dt_min, dt)
                        row.dt_max = dt if row.dt_max is None else max(row.dt_max, dt)
        return len(batch)

    def clear(self) -> None:
        with self._lock:
            self.sub.queue.clear()
            self.trace.clear()
            if self.view is not None:
                self.view.clear()
            self.fixed.clear()
            self.fixed_order.clear()
            self._last_ts.clear()
            self.t0 = time.time()
            self.paused_discarded = 0

    # ------------------------------------------------------------------ leitura
    def active_trace(self) -> RingBuffer:
        return self.view if self.view is not None else self.trace

    @property
    def dropped(self) -> int:
        return self.sub.dropped

    def close(self) -> None:
        self.dispatcher.unsubscribe("monitor")
