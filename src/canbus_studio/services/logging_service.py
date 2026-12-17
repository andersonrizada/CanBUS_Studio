# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""LoggingService — gravação multi-formato em worker dedicado com controle de integridade.

Regra (PRD §6.6): sessão com ``dropped_messages > 0`` é marcada ``PARTIAL_DROPPED``.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from canbus_studio.core.dispatcher import BusDispatcher, Subscription
from canbus_studio.core.events import EventBus, ModuleStatusChanged, Severity
from canbus_studio.core.exceptions import CanStudioError
from canbus_studio.core.message import CANMessage
from canbus_studio.infrastructure.database.repositories import CaptureSessionRepository
from canbus_studio.infrastructure.file_formats import LogFormat, LogWriter, create_writer
from canbus_studio.services.connection_service import ConnectionService

log = logging.getLogger(__name__)


@dataclass
class RecordingOptions:
    fmt: LogFormat = LogFormat.BLF
    directory: Path = Path(".")
    session_name: str = ""
    split_size_mb: float | None = None
    split_minutes: float | None = None
    include_dbc_signals: bool = False
    notes: str = ""
    queue_size: int = 500_000


@dataclass
class RecordingStatus:
    recording: bool = False
    paused: bool = False
    file_path: str = ""
    parts: list[str] = field(default_factory=list)
    started_at: float = 0.0
    written: int = 0
    rx: int = 0
    tx: int = 0
    dropped: int = 0
    queue_fill: float = 0.0
    queue_size: int = 0
    size_bytes: int = 0
    last_status: str = ""
    error: str = ""

    @property
    def duration_s(self) -> float:
        return time.time() - self.started_at if self.recording and self.started_at else 0.0


def safe_name(text: str) -> str:
    return re.sub(r"[^\w\-. ]+", "_", text).strip() or "captura"


class LoggingService:
    def __init__(self, events: EventBus, dispatcher: BusDispatcher, connection: ConnectionService,
                 sessions: CaptureSessionRepository) -> None:
        self.events = events
        self.dispatcher = dispatcher
        self.connection = connection
        self.sessions = sessions
        self.status = RecordingStatus()
        self.signal_decoder: Callable[[CANMessage], dict | None] | None = None
        self.dbc_names: Callable[[], list[str]] = list
        self.filter_predicate: Callable[[CANMessage], bool] | None = None
        self._sub: Subscription | None = None
        self._writer: LogWriter | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._paused = threading.Event()
        self._opts: RecordingOptions | None = None
        self._session_ids: list[int] = []
        self._part = 0
        self._part_started = 0.0
        self._lock = threading.Lock()
        connection.add_disconnect_hook(self._on_disconnect)

    # ------------------------------------------------------------------ API
    @property
    def recording(self) -> bool:
        return self.status.recording

    def start(self, opts: RecordingOptions) -> RecordingStatus:
        if self.recording:
            raise CanStudioError("Já existe uma gravação em andamento")
        if not self.connection.is_connected:
            raise CanStudioError("Conecte-se a uma interface antes de gravar",
                                 hint="A gravação captura o tráfego do barramento ativo.")
        opts.directory = Path(opts.directory)
        opts.directory.mkdir(parents=True, exist_ok=True)
        if not opts.session_name:
            opts.session_name = "captura_" + datetime.now().strftime("%Y%m%d_%H%M%S")
        opts.session_name = safe_name(opts.session_name)
        self._opts = opts
        self._part = 0
        self._session_ids = []
        self.status = RecordingStatus(recording=True, started_at=time.time(), queue_size=opts.queue_size)
        self._sub = self.dispatcher.subscribe("logger", opts.queue_size, self.filter_predicate)
        self._open_part()
        self._stop.clear()
        self._paused.clear()
        self._thread = threading.Thread(target=self._worker, name="logger-worker", daemon=True)
        self._thread.start()
        self._publish()
        log.info("Gravação iniciada: %s", self.status.file_path)
        return self.status

    def pause(self) -> None:
        if self.recording and not self._paused.is_set():
            self._paused.set()
            self.status.paused = True
            self._marker("PAUSA")
            self._publish()

    def resume(self) -> None:
        if self.recording and self._paused.is_set():
            self._paused.clear()
            self.status.paused = False
            self._marker("RETOMADA")
            self._publish()

    def stop(self, reason: str = "") -> RecordingStatus:
        if not self.recording:
            return self.status
        self._stop.set()
        if self._sub is not None:
            self._sub.queue.wake()
        if self._thread is not None:
            self._thread.join(30.0)
        self.dispatcher.unsubscribe("logger")
        self._close_part(final=True)
        self.status.recording = False
        self.status.paused = False
        self._publish()
        if self.status.dropped:
            self.events.notify(
                f"Captura INCOMPLETA: {self.status.dropped} mensagem(ns) descartada(s) internamente "
                "(PARTIAL_DROPPED)", Severity.ERROR, "Logger")
        log.info("Gravação encerrada (%s): %d frames, %d descartados", reason or "usuário",
                 self.status.written, self.status.dropped)
        return self.status

    def set_filter(self, predicate: Callable[[CANMessage], bool] | None) -> None:
        self.filter_predicate = predicate
        if self._sub is not None:
            self._sub.predicate = predicate

    def refresh_status(self) -> RecordingStatus:
        st = self.status
        if self.recording and self._sub is not None:
            q = self._sub.queue
            st.queue_fill = q.fill_ratio
            st.dropped = q.dropped
            with self._lock:
                st.size_bytes = (self._writer.size_bytes if self._writer else 0) + self._closed_bytes()
        return st

    def history(self, limit: int = 200) -> list[dict[str, Any]]:
        return self.sessions.list()[:limit]

    def delete_session(self, session_id: int, delete_file: bool = False) -> None:
        row = self.sessions.get(session_id)
        if row and delete_file and row.get("file_path"):
            try:
                Path(row["file_path"]).unlink(missing_ok=True)
            except OSError as exc:
                raise CanStudioError(f"Não foi possível apagar o arquivo: {exc}") from exc
        self.sessions.delete(session_id)

    # ------------------------------------------------------------------ partes de arquivo
    def _closed_bytes(self) -> int:
        total = 0
        for p in self.status.parts[:-1]:
            try:
                total += Path(p).stat().st_size
            except OSError:
                pass
        return total

    def _part_path(self) -> Path:
        assert self._opts is not None
        suffix = f"_{self._part:03d}" if self._part > 0 else ""
        base = self._opts.directory / f"{self._opts.session_name}{suffix}{self._opts.fmt.extension}"
        n = 1
        path = base
        while path.exists():
            path = base.with_name(f"{base.stem}({n}){base.suffix}")
            n += 1
        return path

    def _open_part(self) -> None:
        assert self._opts is not None
        path = self._part_path()
        decoder = self.signal_decoder if self._opts.include_dbc_signals else None
        try:
            writer = create_writer(self._opts.fmt, path, decoder)
        except Exception as exc:
            self.status.recording = False
            self.dispatcher.unsubscribe("logger")
            raise CanStudioError(f"Não foi possível criar o arquivo {path.name}",
                                 hint="Verifique permissões de escrita e espaço em disco.",
                                 details=str(exc)) from exc
        cfg = self.connection.config
        name = self._opts.session_name + (f" (parte {self._part + 1})" if self._part else "")
        sid = self.sessions.insert({
            "session_name": name, "start_time": time.time(), "backend": cfg.adapter if cfg else None,
            "channel": cfg.channel if cfg else None, "protocol": cfg.protocol.value if cfg else None,
            "bitrate": cfg.bitrate if cfg else None,
            "data_bitrate": cfg.data_bitrate if cfg and cfg.is_fd else None,
            "file_format": self._opts.fmt.value, "file_path": str(path), "status": "RECORDING",
            "notes": self._build_notes(),
        })
        with self._lock:
            self._writer = writer
        self._session_ids.append(sid)
        self._part_rx = self._part_tx = 0
        self._part_dropped_base = self._sub.dropped if self._sub else 0
        self._part_started = time.time()
        self.status.file_path = str(path)
        self.status.parts.append(str(path))

    def _build_notes(self) -> str:
        parts = []
        if self._opts and self._opts.notes:
            parts.append(self._opts.notes)
        try:
            dbcs = self.dbc_names()
            if dbcs:
                parts.append("DBC: " + ", ".join(dbcs))
        except Exception:
            pass
        return " | ".join(parts)

    def _close_part(self, final: bool = False, error: str = "") -> None:
        with self._lock:
            writer, self._writer = self._writer, None
        if writer is None:
            return
        try:
            if hasattr(writer, "set_metadata"):
                cfg = self.connection.config
                writer.set_metadata({"session": self._opts.session_name if self._opts else "",
                                     "config": cfg.model_dump(mode="json") if cfg else None,
                                     "dbc": self.dbc_names()})
            writer.close()
        except Exception as exc:
            error = error or f"Falha ao finalizar arquivo: {exc}"
            log.exception("Erro ao fechar gravador")
        dropped = (self._sub.dropped if self._sub else 0) - self._part_dropped_base
        if error:
            status = "ERROR"
        elif dropped > 0:
            status = "PARTIAL_DROPPED"
        else:
            status = "COMPLETE"
        self.status.last_status = status
        if self._session_ids:
            self.sessions.update(self._session_ids[-1], {
                "end_time": time.time(), "status": status, "messages_received": self._part_rx,
                "messages_transmitted": self._part_tx, "dropped_messages": max(0, dropped),
            })
        if final:
            self.status.dropped = self._sub.dropped if self._sub else self.status.dropped

    def _marker(self, text: str) -> None:
        with self._lock:
            if self._writer is not None:
                try:
                    self._writer.write_marker(text, time.time())
                except Exception:
                    pass

    # ------------------------------------------------------------------ worker
    def _worker(self) -> None:
        assert self._sub is not None and self._opts is not None
        sub = self._sub
        last_flush = time.monotonic()
        split_bytes = self._opts.split_size_mb * 1024 * 1024 if self._opts.split_size_mb else None
        split_s = self._opts.split_minutes * 60 if self._opts.split_minutes else None
        try:
            while True:
                first = sub.get(timeout=0.2)
                batch = [first] if first is not None else []
                batch += sub.drain(5000)
                if self._paused.is_set():
                    batch = []
                if batch:
                    with self._lock:
                        w = self._writer
                        for m in batch:
                            w.write(m)
                            if m.is_rx:
                                self._part_rx += 1
                                self.status.rx += 1
                            else:
                                self._part_tx += 1
                                self.status.tx += 1
                        self.status.written += len(batch)
                now = time.monotonic()
                if now - last_flush > 1.0:
                    with self._lock:
                        if self._writer:
                            self._writer.flush()
                    last_flush = now
                    if (split_bytes and self._writer and self._writer.size_bytes >= split_bytes) or (
                            split_s and time.time() - self._part_started >= split_s):
                        self._close_part()
                        self._part += 1
                        self._open_part()
                if self._stop.is_set() and not len(sub.queue):
                    break
        except Exception as exc:
            log.exception("Falha no worker do logger")
            self.status.error = str(exc)
            self._close_part(error=str(exc))
            self.status.recording = False
            self.dispatcher.unsubscribe("logger")
            self.events.notify(f"Gravação interrompida por erro: {exc}", Severity.ERROR, "Logger")
            self._publish()

    def _on_disconnect(self, reason: str) -> None:
        if self.recording:
            self.stop(f"desconexão: {reason}")
            self.events.notify("Gravação encerrada devido à desconexão", Severity.WARNING, "Logger")

    def _publish(self) -> None:
        st = self.status
        self.events.publish(ModuleStatusChanged(
            module="logger", active=st.recording,
            detail=(Path(st.file_path).name if st.file_path else "") + (" (pausado)" if st.paused else ""),
            data={"status": st.last_status, "dropped": st.dropped}))
