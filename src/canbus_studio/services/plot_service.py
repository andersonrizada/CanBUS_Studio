# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""PlotService — extração de séries temporais (sinais DBC ou bytes raw) em buffers NumPy."""

from __future__ import annotations

import csv
import itertools
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from canbus_studio.core.dispatcher import BusDispatcher
from canbus_studio.core.message import CANMessage

PALETTE = ["#22C3D6", "#F59E0B", "#10B981", "#2E6FF2", "#EF4444", "#A855F7", "#EAB308", "#EC4899",
           "#14B8A6", "#F97316", "#84CC16", "#60A5FA"]


class NumpyRing:
    """Buffer circular (t, y) em float64 com extração ordenada e decimação."""

    def __init__(self, capacity: int) -> None:
        self.capacity = capacity
        self.t = np.empty(capacity, dtype=np.float64)
        self.y = np.empty(capacity, dtype=np.float64)
        self.head = 0
        self.count = 0

    def append_many(self, ts: list[float], ys: list[float]) -> None:
        n = len(ts)
        if n == 0:
            return
        if n >= self.capacity:
            ts, ys = ts[-self.capacity:], ys[-self.capacity:]
            n = self.capacity
        end = self.head + n
        if end <= self.capacity:
            self.t[self.head:end] = ts
            self.y[self.head:end] = ys
        else:
            k = self.capacity - self.head
            self.t[self.head:] = ts[:k]
            self.y[self.head:] = ys[:k]
            self.t[:n - k] = ts[k:]
            self.y[:n - k] = ys[k:]
        self.head = end % self.capacity
        self.count = min(self.capacity, self.count + n)

    def data(self) -> tuple[np.ndarray, np.ndarray]:
        if self.count < self.capacity:
            return self.t[:self.count].copy(), self.y[:self.count].copy()
        return (np.concatenate((self.t[self.head:], self.t[:self.head])),
                np.concatenate((self.y[self.head:], self.y[:self.head])))

    def window(self, t_from: float) -> tuple[np.ndarray, np.ndarray]:
        t, y = self.data()
        if len(t) == 0:
            return t, y
        i = int(np.searchsorted(t, t_from))
        return t[i:], y[i:]

    def clear(self) -> None:
        self.head = self.count = 0


@dataclass
class SeriesSpec:
    name: str
    kind: str = "dbc"  # "dbc" | "raw"
    message: str = ""
    signal: str = ""
    can_id: int = 0
    extended: bool = False
    byte_offset: int = 0
    length: int = 1  # bytes (1, 2, 4)
    big_endian: bool = False
    signed: bool = False
    scale: float = 1.0
    offset: float = 0.0
    unit: str = ""
    color: str = ""
    axis: int = 0  # índice do subgráfico
    visible: bool = True
    series_id: int = field(default=0)

    def extract_raw(self, data: bytes) -> float | None:
        end = self.byte_offset + self.length
        if end > len(data):
            return None
        v = int.from_bytes(data[self.byte_offset:end], "big" if self.big_endian else "little",
                           signed=self.signed)
        return v * self.scale + self.offset


class PlotService:
    def __init__(self, dispatcher: BusDispatcher, decoder: Any = None, queue_size: int = 100_000,
                 max_points: int = 200_000) -> None:
        self.dispatcher = dispatcher
        self.decoder = decoder  # DbcDecoder
        self.queue_size = queue_size
        self.max_points = max_points
        self.series: dict[int, SeriesSpec] = {}
        self.buffers: dict[int, NumpyRing] = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._watch: dict[tuple[int, bool], list[int]] = {}
        self._dbc_watch: dict[str, list[int]] = {}
        self.paused = False
        self.t0 = time.time()
        self.sub = dispatcher.subscribe("plotter", queue_size, predicate=self._wanted)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._worker, name="plotter", daemon=True)
        self._thread.start()

    # ------------------------------------------------------------------ séries
    def _wanted(self, m: CANMessage) -> bool:
        if not self.series or m.is_error_frame:
            return False
        if (m.arbitration_id, m.is_extended_id) in self._watch:
            return True
        if self._dbc_watch and self.decoder is not None:
            d = self.decoder.message_definition(m)
            return d is not None and d.name in self._dbc_watch
        return False

    def _reindex(self) -> None:
        watch: dict[tuple[int, bool], list[int]] = {}
        dbc: dict[str, list[int]] = {}
        for sid, s in self.series.items():
            if s.kind == "raw":
                watch.setdefault((s.can_id, s.extended), []).append(sid)
            else:
                dbc.setdefault(s.message, []).append(sid)
        self._watch, self._dbc_watch = watch, dbc

    def add_series(self, spec: SeriesSpec) -> SeriesSpec:
        with self._lock:
            spec.series_id = next(self._ids)
            if not spec.color:
                spec.color = PALETTE[(spec.series_id - 1) % len(PALETTE)]
            self.series[spec.series_id] = spec
            self.buffers[spec.series_id] = NumpyRing(self.max_points)
            self._reindex()
        return spec

    def add_dbc_signal(self, path: str, axis: int = 0) -> SeriesSpec:
        message, _, signal = path.partition(".")
        unit = ""
        if self.decoder is not None:
            m = self.decoder.manager.message_by_name(message)
            if m is not None:
                try:
                    unit = m.get_signal_by_name(signal).unit or ""
                except KeyError:
                    pass
        return self.add_series(SeriesSpec(name=path, kind="dbc", message=message, signal=signal,
                                          unit=unit, axis=axis))

    def remove_series(self, series_id: int) -> None:
        with self._lock:
            self.series.pop(series_id, None)
            self.buffers.pop(series_id, None)
            self._reindex()

    def clear_data(self) -> None:
        with self._lock:
            for b in self.buffers.values():
                b.clear()
            self.t0 = time.time()

    def remove_all(self) -> None:
        with self._lock:
            self.series.clear()
            self.buffers.clear()
            self._reindex()

    # ------------------------------------------------------------------ worker
    def _worker(self) -> None:
        while not self._stop.is_set():
            first = self.sub.get(timeout=0.05)
            if first is None:
                continue
            batch = [first] + self.sub.drain(20_000)
            if self.paused:
                continue
            pending: dict[int, tuple[list[float], list[float]]] = {}
            with self._lock:
                t0 = self.t0
                for m in batch:
                    t = m.timestamp - t0
                    for sid in self._watch.get((m.arbitration_id, m.is_extended_id), ()):
                        v = self.series[sid].extract_raw(m.data)
                        if v is not None:
                            p = pending.setdefault(sid, ([], []))
                            p[0].append(t)
                            p[1].append(v)
                    if self._dbc_watch and self.decoder is not None:
                        d = self.decoder.message_definition(m)
                        if d is None or d.name not in self._dbc_watch:
                            continue
                        values = self.decoder.decode_values(m)
                        if not values:
                            continue
                        for sid in self._dbc_watch[d.name]:
                            v = values.get(self.series[sid].signal)
                            if v is None:
                                continue  # sinal multiplexado ausente neste frame
                            try:
                                fv = float(v)
                            except (TypeError, ValueError):
                                continue
                            p = pending.setdefault(sid, ([], []))
                            p[0].append(t)
                            p[1].append(fv)
                for sid, (ts, ys) in pending.items():
                    buf = self.buffers.get(sid)
                    if buf is not None:
                        buf.append_many(ts, ys)

    # ------------------------------------------------------------------ leitura
    def snapshot(self, window_s: float | None = None) -> dict[int, tuple[SeriesSpec, np.ndarray, np.ndarray]]:
        with self._lock:
            now = time.time() - self.t0
            out = {}
            for sid, spec in self.series.items():
                buf = self.buffers[sid]
                t, y = buf.window(now - window_s) if window_s else buf.data()
                out[sid] = (spec, t, y)
            return out

    def export_csv(self, path: str | Path) -> int:
        rows = 0
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["series", "unit", "time_s", "value"])
            for spec, t, y in self.snapshot().values():
                for ti, yi in zip(t, y, strict=False):
                    w.writerow([spec.name, spec.unit, f"{ti:.6f}", f"{yi:.9g}"])
                    rows += 1
        return rows

    def export_mf4(self, path: str | Path) -> None:
        from canbus_studio.infrastructure.file_formats.mf4_handler import export_signals_mf4

        series = {spec.name: (list(t + self.t0), list(y), spec.unit) for spec, t, y in self.snapshot().values()}
        export_signals_mf4(Path(path), series)

    def shutdown(self) -> None:
        self._stop.set()
        self.sub.queue.wake()
        self._thread.join(1.0)
