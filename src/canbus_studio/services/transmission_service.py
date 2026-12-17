# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""TransmissionService — envio manual/DBC, escalonador cíclico, presets e histórico."""

from __future__ import annotations

import heapq
import itertools
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from canbus_studio.core.events import EventBus, ModuleStatusChanged, Severity
from canbus_studio.core.exceptions import CanStudioError, ValidationError
from canbus_studio.core.message import CANMessage, pad_fd_payload, parse_hex_payload
from canbus_studio.infrastructure.database.repositories import (
    TxHistoryRepository,
    TxPresetRepository,
)
from canbus_studio.services.connection_service import ConnectionService

log = logging.getLogger(__name__)

MIN_PERIOD_MS = 1
MAX_PERIOD_MS = 3_600_000


@dataclass
class FrameSpec:
    """Descrição editável de um frame a transmitir."""

    can_id: int
    data: bytes = b""
    extended: bool = False
    is_fd: bool = False
    brs: bool = False
    rtr: bool = False
    dlc: int | None = None
    label: str = ""
    dbc_message: str | None = None
    dbc_values: dict[str, Any] | None = None

    @classmethod
    def from_text(cls, can_id: int, payload_hex: str, **kw: Any) -> FrameSpec:
        return cls(can_id=can_id, data=parse_hex_payload(payload_hex), **kw)

    def to_message(self, auto_pad: bool = True, pad_byte: int = 0) -> CANMessage:
        data = self.data
        if self.is_fd and auto_pad:
            data = pad_fd_payload(data, pad_byte)
        return CANMessage(
            arbitration_id=self.can_id, data=b"" if self.rtr else data, is_extended_id=self.extended,
            is_fd=self.is_fd, bitrate_switch=self.brs and self.is_fd, is_remote_frame=self.rtr,
            dlc=(self.dlc if self.dlc is not None else 0) if self.rtr else -1, is_rx=False,
        )


@dataclass
class CyclicJob:
    job_id: int
    spec: FrameSpec
    period_ms: int
    enabled: bool = False
    count: int = 0
    errors: int = 0
    last_error: str = ""
    last_sent: float = 0.0
    builder: Callable[[], CANMessage] | None = field(default=None, repr=False)

    @property
    def label(self) -> str:
        return self.spec.label or self.spec.dbc_message or f"0x{self.spec.can_id:X}"


class TransmissionService:
    def __init__(self, events: EventBus, connection: ConnectionService, presets: TxPresetRepository,
                 history: TxHistoryRepository, encoder: Any = None) -> None:
        self.events = events
        self.connection = connection
        self.presets = presets
        self.history_repo = history
        self.encoder = encoder  # DbcEncoder (opcional)
        self.auto_pad = True
        self.pad_byte = 0x00
        self.history_enabled = True
        self.jobs: dict[int, CyclicJob] = {}
        self._ids = itertools.count(1)
        self._heap: list[tuple[float, int, int]] = []  # (due, gen, job_id)
        self._gens: dict[int, int] = {}
        self._cv = threading.Condition()
        self._stop = threading.Event()
        self._pending_history: list[dict[str, Any]] = []
        self._hist_lock = threading.Lock()
        self._thread = threading.Thread(target=self._scheduler, name="tx-scheduler", daemon=True)
        self._thread.start()
        connection.add_disconnect_hook(self._on_disconnect)

    # ------------------------------------------------------------------ envio único
    def build(self, spec: FrameSpec) -> CANMessage:
        if spec.dbc_message:
            if self.encoder is None:
                raise ValidationError("Nenhum DBC carregado para codificação")
            msg = self.encoder.encode(spec.dbc_message, spec.dbc_values or {}, pad_byte=self.pad_byte)
            return msg
        return spec.to_message(self.auto_pad, self.pad_byte)

    def validate(self, spec: FrameSpec) -> CANMessage:
        msg = self.build(spec)
        msg.validate(fd_enabled=self.connection.is_fd if self.connection.is_connected else True)
        return msg

    def send(self, spec: FrameSpec, source: str = "MANUAL") -> CANMessage:
        msg = self.build(spec)
        try:
            sent = self.connection.send(msg, source)
            self._record(sent, source, "OK")
            return sent
        except CanStudioError as exc:
            self._record(msg, source, "ERRO", exc.message)
            raise

    def send_message(self, msg: CANMessage, source: str = "SCRIPT") -> CANMessage:
        try:
            sent = self.connection.send(msg, source)
            self._record(sent, source, "OK")
            return sent
        except CanStudioError as exc:
            self._record(msg, source, "ERRO", exc.message)
            raise

    # ------------------------------------------------------------------ cíclico
    def add_job(self, spec: FrameSpec, period_ms: int, enabled: bool = False) -> CyclicJob:
        if not MIN_PERIOD_MS <= period_ms <= MAX_PERIOD_MS:
            raise ValidationError(f"Período {period_ms} ms fora da faixa ({MIN_PERIOD_MS}..{MAX_PERIOD_MS} ms)")
        self.build(spec).validate(fd_enabled=True)
        job = CyclicJob(next(self._ids), spec, period_ms)
        self.jobs[job.job_id] = job
        if enabled:
            self.start_job(job.job_id)
        return job

    def update_job(self, job_id: int, spec: FrameSpec | None = None, period_ms: int | None = None) -> None:
        job = self.jobs[job_id]
        if spec is not None:
            self.build(spec).validate(fd_enabled=True)
            job.spec = spec
        if period_ms is not None:
            if not MIN_PERIOD_MS <= period_ms <= MAX_PERIOD_MS:
                raise ValidationError("Período fora da faixa")
            job.period_ms = period_ms
            if job.enabled:
                self._schedule(job, time.perf_counter())

    def remove_job(self, job_id: int) -> None:
        self.stop_job(job_id)
        self.jobs.pop(job_id, None)

    def start_job(self, job_id: int) -> None:
        if not self.connection.can_transmit:
            raise CanStudioError("Transmissão indisponível",
                                 hint="Conecte-se fora do modo Listen-Only para ativar transmissões cíclicas.")
        job = self.jobs[job_id]
        msg = self.build(job.spec)
        msg.validate(fd_enabled=self.connection.is_fd)
        job.enabled = True
        job.last_error = ""
        self._record(msg, "CYCLIC", "OK", f"cíclico ativado ({job.period_ms} ms)")
        self._schedule(job, time.perf_counter())
        self._publish_status()

    def stop_job(self, job_id: int) -> None:
        job = self.jobs.get(job_id)
        if job is None:
            return
        job.enabled = False
        with self._cv:
            self._gens[job_id] = self._gens.get(job_id, 0) + 1
        self._publish_status()

    def stop_all(self, reason: str = "STOP ALL TX") -> int:
        n = 0
        for job in self.jobs.values():
            if job.enabled:
                job.enabled = False
                n += 1
        with self._cv:
            self._heap.clear()
            for jid in self.jobs:
                self._gens[jid] = self._gens.get(jid, 0) + 1
            self._cv.notify()
        if n:
            log.info("%d transmissão(ões) cíclica(s) interrompida(s): %s", n, reason)
            self._publish_status()
        return n

    @property
    def active_jobs(self) -> int:
        return sum(1 for j in self.jobs.values() if j.enabled)

    def _on_disconnect(self, reason: str) -> None:
        n = self.stop_all(f"desconexão ({reason})")
        if n:
            self.events.notify(f"{n} transmissão(ões) cíclica(s) cancelada(s) automaticamente: {reason}",
                               Severity.WARNING, "Transmissão")

    def _schedule(self, job: CyclicJob, due: float) -> None:
        with self._cv:
            gen = self._gens.get(job.job_id, 0) + 1
            self._gens[job.job_id] = gen
            heapq.heappush(self._heap, (due, gen, job.job_id))
            self._cv.notify()

    def _scheduler(self) -> None:
        last_flush = time.monotonic()
        while not self._stop.is_set():
            with self._cv:
                if not self._heap:
                    self._cv.wait(0.5)
                else:
                    delay = self._heap[0][0] - time.perf_counter()
                    if delay > 0.0015:
                        self._cv.wait(min(delay - 0.001, 0.5))
                due_items = []
                now = time.perf_counter()
                while self._heap and self._heap[0][0] <= now + 0.0005:
                    due, gen, jid = heapq.heappop(self._heap)
                    if self._gens.get(jid) != gen:
                        continue  # agendamento obsoleto
                    due_items.append((due, gen, jid))
            for due, gen, jid in due_items:
                job = self.jobs.get(jid)
                if job is None or not job.enabled:
                    continue
                self._fire(job)
                nxt = due + job.period_ms / 1000.0
                now = time.perf_counter()
                if nxt < now - 0.5:  # atraso grande: realinha sem rajada
                    nxt = now + job.period_ms / 1000.0
                with self._cv:
                    if self._gens.get(jid) == gen and job.enabled:
                        heapq.heappush(self._heap, (nxt, gen, jid))
            if time.monotonic() - last_flush > 1.0:
                self.flush_history()
                last_flush = time.monotonic()

    def _fire(self, job: CyclicJob) -> None:
        try:
            msg = job.builder() if job.builder else self.build(job.spec)
            self.connection.send(msg, "CYCLIC")
            job.count += 1
            job.last_sent = time.time()
        except CanStudioError as exc:
            job.errors += 1
            job.last_error = exc.message
            self._record(job.spec.to_message(), "CYCLIC", "ERRO", exc.message)
            if not self.connection.is_connected or job.errors >= 20:
                job.enabled = False
                self.events.notify(f"Cíclico {job.label} interrompido: {exc.message}", Severity.ERROR,
                                   "Transmissão")
                self._publish_status()

    def _publish_status(self) -> None:
        n = self.active_jobs
        self.events.publish(ModuleStatusChanged(module="tx_cyclic", active=n > 0,
                                                detail=f"{n} cíclica(s) ativa(s)", data={"count": n}))

    # ------------------------------------------------------------------ histórico
    def _record(self, msg: CANMessage, source: str, result: str, error: str = "") -> None:
        if not self.history_enabled:
            return
        with self._hist_lock:
            self._pending_history.append({
                "timestamp": msg.timestamp or time.time(), "can_id": msg.arbitration_id,
                "extended": int(msg.is_extended_id), "is_fd": int(msg.is_fd),
                "bitrate_switch": int(msg.bitrate_switch), "dlc": msg.dlc,
                "payload_hex": msg.hex_data(), "source": source, "result": result,
                "error_message": error or None,
            })

    def flush_history(self) -> None:
        with self._hist_lock:
            rows, self._pending_history = self._pending_history, []
        if rows:
            try:
                self.history_repo.add_many(rows)
            except Exception:
                log.exception("Falha ao gravar histórico de transmissões")

    def recent_history(self, limit: int = 500) -> list[dict[str, Any]]:
        self.flush_history()
        return self.history_repo.recent(limit)

    def clear_history(self) -> None:
        self.flush_history()
        self.history_repo.clear()

    # ------------------------------------------------------------------ presets
    def save_preset_group(self, group: str, jobs: list[CyclicJob]) -> None:
        self.presets.delete_group(group)
        for j in jobs:
            s = j.spec
            self.presets.insert({
                "group_name": group, "label": j.label, "can_id": s.can_id, "extended": int(s.extended),
                "is_fd": int(s.is_fd), "bitrate_switch": int(s.brs), "dlc": len(s.data),
                "payload_hex": s.data.hex(" ").upper(), "cycle_ms": j.period_ms,
                "enabled_by_default": 0, "dbc_message_name": s.dbc_message,
            })

    def preset_groups(self) -> list[str]:
        return self.presets.groups()

    def load_preset_group(self, group: str, replace: bool = True) -> list[CyclicJob]:
        if replace:
            for jid in list(self.jobs):
                self.remove_job(jid)
        out = []
        for row in self.presets.list("group_name = ?", (group,)):
            spec = FrameSpec(can_id=row["can_id"], data=parse_hex_payload(row["payload_hex"] or ""),
                             extended=bool(row["extended"]), is_fd=bool(row["is_fd"]),
                             brs=bool(row["bitrate_switch"]), label=row["label"],
                             dbc_message=row.get("dbc_message_name") or None)
            try:
                out.append(self.add_job(spec, row["cycle_ms"] or 100))
            except CanStudioError as exc:
                log.warning("Preset %s ignorado: %s", row["label"], exc.message)
        return out

    def delete_preset_group(self, group: str) -> None:
        self.presets.delete_group(group)

    def shutdown(self) -> None:
        self.stop_all("encerramento")
        self._stop.set()
        with self._cv:
            self._cv.notify_all()
        self._thread.join(1.0)
        self.flush_history()
