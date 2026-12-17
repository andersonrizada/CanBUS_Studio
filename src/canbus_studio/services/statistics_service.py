# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""StatisticsService — contadores globais, taxa, bus load estimado e estatísticas por ID."""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from canbus_studio.core.dispatcher import BusDispatcher, QueueHealth
from canbus_studio.core.message import CANMessage


def frame_bits(msg: CANMessage, nominal: int, data_rate: int) -> float:
    """Tempo de barramento (em segundos) estimado de um frame, incluindo bit-stuffing médio."""
    n = len(msg.data) if not msg.is_remote_frame else 0
    if msg.is_error_frame:
        return 20 / nominal
    if not msg.is_fd:
        if msg.is_extended_id:
            bits = 64 + 8 * n + (54 + 8 * n - 1) // 4
        else:
            bits = 44 + 8 * n + (34 + 8 * n - 1) // 4
        return (bits + 3) / nominal  # + IFS
    # CAN FD: fase de arbitragem (nominal) + fase de dados (data bitrate se BRS)
    arb = 36 if msg.is_extended_id else 17  # SOF, ID, RRS/IDE, FDF, res, BRS
    arb += arb // 5  # stuffing aproximado na arbitragem
    tail = 13  # CRC delimiter, ACK (2), EOF (7), IFS (3)
    crc = 17 if n <= 16 else 21
    data_bits = 1 + 4 + 8 * n + 4 + crc  # ESI, DLC, dados, stuff count, CRC
    data_bits += (8 * n) // 5  # stuffing aproximado no payload
    data_bps = data_rate if msg.bitrate_switch else nominal
    return (arb + tail) / nominal + data_bits / data_bps


@dataclass(slots=True)
class IdStats:
    key: tuple[str, int, bool]
    is_fd: bool = False
    count: int = 0
    rx: int = 0
    tx: int = 0
    last_ts: float = 0.0
    dt_min: float | None = None
    dt_max: float | None = None
    dt_sum: float = 0.0
    dt_n: int = 0
    last_len: int = 0

    @property
    def dt_avg(self) -> float | None:
        return self.dt_sum / self.dt_n if self.dt_n else None

    @property
    def hz(self) -> float | None:
        avg = self.dt_avg
        return 1000.0 / avg if avg else None


@dataclass
class StatsSnapshot:
    rx_total: int = 0
    tx_total: int = 0
    error_frames: int = 0
    rate: float = 0.0
    rate_peak: float = 0.0
    rx_rate: float = 0.0
    tx_rate: float = 0.0
    bus_load: float = 0.0
    bus_load_peak: float = 0.0
    dropped_total: int = 0
    queues: list[QueueHealth] = field(default_factory=list)
    per_id: list[IdStats] = field(default_factory=list)
    uptime_s: float = 0.0
    fd_frames: int = 0
    ext_frames: int = 0


class StatisticsService:
    WINDOW_S = 1.0

    def __init__(self, dispatcher: BusDispatcher, queue_size: int = 200_000) -> None:
        self.dispatcher = dispatcher
        self._lock = threading.Lock()
        self.nominal_bitrate = 500_000
        self.data_bitrate = 2_000_000
        self.sub = dispatcher.subscribe("statistics", queue_size)
        self._per_id: dict[tuple[str, int, bool], IdStats] = {}
        self._window: deque[tuple[float, float, bool]] = deque()  # (t_mono, bus_time_s, is_rx)
        self._window_bus_time = 0.0
        self._rate_peak = 0.0
        self._load_peak = 0.0
        self._fd = 0
        self._ext = 0
        self._rx = 0
        self._tx = 0
        self._err = 0
        self._t0 = time.time()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._worker, name="statistics", daemon=True)
        self._thread.start()

    def set_bitrates(self, nominal: int, data: int) -> None:
        self.nominal_bitrate = max(1, nominal)
        self.data_bitrate = max(1, data)

    def set_filter(self, predicate: Callable[[CANMessage], bool] | None) -> None:
        self.sub.predicate = predicate

    def reset(self) -> None:
        with self._lock:
            self._per_id.clear()
            self._window.clear()
            self._window_bus_time = 0.0
            self._rate_peak = self._load_peak = 0.0
            self._fd = self._ext = self._rx = self._tx = self._err = 0
            self._t0 = time.time()

    def _worker(self) -> None:
        while not self._stop.is_set():
            first = self.sub.get(timeout=0.1)
            batch = ([first] if first is not None else []) + self.sub.drain(20_000)
            now = time.monotonic()
            with self._lock:
                nominal, data_rate = self.nominal_bitrate, self.data_bitrate
                per_id = self._per_id
                for m in batch:
                    key = (m.channel, m.arbitration_id, m.is_extended_id)
                    st = per_id.get(key)
                    if st is None:
                        st = per_id[key] = IdStats(key)
                    if st.count and m.timestamp >= st.last_ts:
                        dt = (m.timestamp - st.last_ts) * 1000.0
                        st.dt_sum += dt
                        st.dt_n += 1
                        st.dt_min = dt if st.dt_min is None or dt < st.dt_min else st.dt_min
                        st.dt_max = dt if st.dt_max is None or dt > st.dt_max else st.dt_max
                    st.count += 1
                    st.last_ts = m.timestamp
                    st.is_fd = m.is_fd
                    st.last_len = len(m.data)
                    if m.is_rx:
                        st.rx += 1
                        self._rx += 1
                    else:
                        st.tx += 1
                        self._tx += 1
                    if m.is_error_frame:
                        self._err += 1
                    if m.is_fd:
                        self._fd += 1
                    if m.is_extended_id:
                        self._ext += 1
                    bt = frame_bits(m, nominal, data_rate)
                    self._window.append((now, bt, m.is_rx))
                    self._window_bus_time += bt
                cutoff = now - self.WINDOW_S
                w = self._window
                while w and w[0][0] < cutoff:
                    self._window_bus_time -= w.popleft()[1]
                rate = len(w) / self.WINDOW_S
                load = min(100.0, self._window_bus_time / self.WINDOW_S * 100.0)
                self._rate_peak = max(self._rate_peak, rate)
                self._load_peak = max(self._load_peak, load)

    def snapshot(self, with_ids: bool = True) -> StatsSnapshot:
        with self._lock:
            w = self._window
            now = time.monotonic()
            cutoff = now - self.WINDOW_S
            while w and w[0][0] < cutoff:
                self._window_bus_time -= w.popleft()[1]
            rx_rate = sum(1 for e in w if e[2]) / self.WINDOW_S
            snap = StatsSnapshot(
                rx_total=self._rx, tx_total=self._tx, error_frames=self._err,
                rate=len(w) / self.WINDOW_S, rate_peak=self._rate_peak, rx_rate=rx_rate,
                tx_rate=len(w) / self.WINDOW_S - rx_rate,
                bus_load=max(0.0, min(100.0, self._window_bus_time / self.WINDOW_S * 100.0)),
                bus_load_peak=self._load_peak, uptime_s=time.time() - self._t0,
                fd_frames=self._fd, ext_frames=self._ext,
            )
            if with_ids:
                snap.per_id = [IdStats(s.key, s.is_fd, s.count, s.rx, s.tx, s.last_ts, s.dt_min, s.dt_max,
                                       s.dt_sum, s.dt_n, s.last_len) for s in self._per_id.values()]
        snap.queues = self.dispatcher.health()
        snap.dropped_total = sum(q.dropped for q in snap.queues)
        return snap

    def shutdown(self) -> None:
        self._stop.set()
        self.sub.queue.wake()
        self._thread.join(1.0)
