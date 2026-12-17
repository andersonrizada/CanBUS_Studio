# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""ReplayService — reprodução de capturas com velocidade, intervalo, loop e travas de segurança."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from canbus_studio.core.dispatcher import BusDispatcher
from canbus_studio.core.events import EventBus, ModuleStatusChanged, Severity
from canbus_studio.core.exceptions import CanStudioError, ListenOnlyError, NotConnectedError
from canbus_studio.core.message import CANMessage
from canbus_studio.infrastructure.file_formats import read_log
from canbus_studio.infrastructure.logging.app_logger import audit
from canbus_studio.services.connection_service import ConnectionService

log = logging.getLogger(__name__)

MAX_FRAMES = 5_000_000
SPEEDS: list[tuple[str, float]] = [("0.25x", 0.25), ("0.5x", 0.5), ("1.0x", 1.0), ("2.0x", 2.0),
                                   ("5.0x", 5.0), ("Máxima", 0.0)]


class ReplayTarget(StrEnum):
    BUS = "Barramento conectado"
    LOCAL = "Pipeline local (análise offline)"


class ReplayState(StrEnum):
    IDLE = "Parado"
    PLAYING = "Reproduzindo"
    PAUSED = "Pausado"


@dataclass
class ReplayFile:
    path: Path
    frames: list[CANMessage]
    duration_s: float
    ids: list[tuple[int, bool]]
    has_fd: bool
    has_ext: bool
    rx: int
    tx: int
    truncated: bool = False

    @property
    def t_start(self) -> float:
        return self.frames[0].timestamp if self.frames else 0.0


@dataclass
class ReplayOptions:
    target: ReplayTarget = ReplayTarget.LOCAL
    speed: float = 1.0  # 0 = máxima
    start_s: float = 0.0
    end_s: float | None = None
    loop: bool = False
    id_filter: set[tuple[int, bool]] | None = None
    include_tx: bool = True
    confirmed_physical: bool = False


@dataclass
class ReplayProgress:
    state: ReplayState = ReplayState.IDLE
    position_s: float = 0.0
    sent: int = 0
    skipped: int = 0
    errors: int = 0
    loops: int = 0
    last_error: str = ""
    selected_ids: list[str] = field(default_factory=list)


def load_replay_file(path: str | Path, limit: int = MAX_FRAMES) -> ReplayFile:
    p = Path(path)
    frames: list[CANMessage] = []
    truncated = False
    try:
        for m in read_log(p):
            if m.is_error_frame:
                continue
            frames.append(m)
            if len(frames) >= limit:
                truncated = True
                break
    except ValueError as exc:
        raise CanStudioError(str(exc)) from exc
    except Exception as exc:
        raise CanStudioError(f"Falha ao ler '{p.name}'", details=f"{type(exc).__name__}: {exc}") from exc
    frames.sort(key=lambda m: m.timestamp)
    ids = sorted({(m.arbitration_id, m.is_extended_id) for m in frames})
    duration = frames[-1].timestamp - frames[0].timestamp if len(frames) > 1 else 0.0
    rx = sum(1 for m in frames if m.is_rx)
    return ReplayFile(p, frames, duration, ids, any(m.is_fd for m in frames),
                      any(m.is_extended_id for m in frames), rx, len(frames) - rx, truncated)


class ReplayService:
    def __init__(self, events: EventBus, dispatcher: BusDispatcher, connection: ConnectionService) -> None:
        self.events = events
        self.dispatcher = dispatcher
        self.connection = connection
        self.file: ReplayFile | None = None
        self.progress = ReplayProgress()
        self._opts = ReplayOptions()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._pause = threading.Event()
        self._seek_to: float | None = None
        self._lock = threading.Lock()
        connection.add_disconnect_hook(self._on_disconnect)

    # ------------------------------------------------------------------ arquivo
    def load(self, path: str | Path) -> ReplayFile:
        self.stop()
        self.file = load_replay_file(path)
        self.progress = ReplayProgress()
        return self.file

    # ------------------------------------------------------------------ segurança
    def requires_confirmation(self, target: ReplayTarget) -> bool:
        return target is ReplayTarget.BUS and self.connection.is_physical

    def check_target(self, opts: ReplayOptions) -> None:
        if opts.target is ReplayTarget.BUS:
            if not self.connection.is_connected:
                raise NotConnectedError(hint="Conecte-se a uma interface ou use o destino 'Pipeline local'.")
            if self.connection.is_listen_only:
                raise ListenOnlyError()
            if self.requires_confirmation(opts.target) and not opts.confirmed_physical:
                raise CanStudioError("Replay em hardware físico exige confirmação explícita de segurança",
                                     hint="Confirme o diálogo de segurança antes de iniciar.")

    def frames_to_send(self, opts: ReplayOptions) -> list[CANMessage]:
        if self.file is None:
            return []
        t0 = self.file.t_start
        end = opts.end_s if opts.end_s is not None else float("inf")
        out = []
        for m in self.file.frames:
            rel = m.timestamp - t0
            if rel < opts.start_s or rel > end:
                continue
            if opts.id_filter is not None and (m.arbitration_id, m.is_extended_id) not in opts.id_filter:
                continue
            if not opts.include_tx and not m.is_rx:
                continue
            out.append(m)
        return out

    # ------------------------------------------------------------------ controle
    def play(self, opts: ReplayOptions) -> None:
        if self.file is None or not self.file.frames:
            raise CanStudioError("Nenhuma captura carregada")
        if self.progress.state is ReplayState.PAUSED and self._thread and self._thread.is_alive():
            self._pause.clear()
            self.progress.state = ReplayState.PLAYING
            self._publish()
            return
        self.stop()
        self.check_target(opts)
        frames = self.frames_to_send(opts)
        if not frames:
            raise CanStudioError("Nenhum frame no intervalo/filtro selecionado")
        if opts.target is ReplayTarget.BUS and self.connection.is_physical:
            audit("REPLAY_FISICO", arquivo=self.file.path.name, frames=len(frames),
                  interface=self.connection.description(),
                  ids=",".join(f"{i:X}" for i in sorted({m.arbitration_id for m in frames})[:50]))
        self._opts = opts
        self.progress = ReplayProgress(state=ReplayState.PLAYING)
        self._stop.clear()
        self._pause.clear()
        self._thread = threading.Thread(target=self._run, args=(frames, opts), name="replay", daemon=True)
        self._thread.start()
        self._publish()

    def pause(self) -> None:
        if self.progress.state is ReplayState.PLAYING:
            self._pause.set()
            self.progress.state = ReplayState.PAUSED
            self._publish()

    def stop(self) -> None:
        """Parada imediata (Emergency Stop)."""
        self._stop.set()
        self._pause.clear()
        t = self._thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(2.0)
        self._thread = None
        if self.progress.state is not ReplayState.IDLE:
            self.progress.state = ReplayState.IDLE
            self._publish()

    def seek(self, position_s: float) -> None:
        self._seek_to = max(0.0, position_s)

    @property
    def active(self) -> bool:
        return self.progress.state is not ReplayState.IDLE

    def _on_disconnect(self, reason: str) -> None:
        if self.active and self._opts.target is ReplayTarget.BUS:
            self.stop()
            self.events.notify(f"Replay interrompido: {reason}", Severity.WARNING, "Replay")

    # ------------------------------------------------------------------ worker
    def _run(self, frames: list[CANMessage], opts: ReplayOptions) -> None:
        t_file0 = self.file.t_start if self.file else frames[0].timestamp
        prog = self.progress
        try:
            while not self._stop.is_set():
                base_rel = frames[0].timestamp - t_file0
                wall0 = time.perf_counter()
                i = 0
                while i < len(frames) and not self._stop.is_set():
                    if self._seek_to is not None:
                        target = self._seek_to
                        self._seek_to = None
                        i = next((k for k, f in enumerate(frames) if f.timestamp - t_file0 >= target),
                                 len(frames))
                        if i >= len(frames):
                            break
                        base_rel = frames[i].timestamp - t_file0
                        wall0 = time.perf_counter()
                    if self._pause.is_set():
                        paused_at = time.perf_counter()
                        while self._pause.is_set() and not self._stop.is_set():
                            time.sleep(0.02)
                        wall0 += time.perf_counter() - paused_at
                        continue
                    m = frames[i]
                    rel = m.timestamp - t_file0
                    if opts.speed > 0:
                        due = wall0 + (rel - base_rel) / opts.speed
                        delay = due - time.perf_counter()
                        if delay > 0.002:
                            self._stop.wait(min(delay - 0.001, 0.1))
                            continue
                        while time.perf_counter() < due:
                            pass
                    elif i % 200 == 0:
                        time.sleep(0)  # libera o GIL em velocidade máxima
                    self._emit(m, opts, prog)
                    prog.position_s = rel
                    i += 1
                if not opts.loop or self._stop.is_set():
                    break
                prog.loops += 1
        except Exception as exc:
            log.exception("Falha no replay")
            prog.last_error = str(exc)
            self.events.notify(f"Replay interrompido por erro: {exc}", Severity.ERROR, "Replay")
        finally:
            prog.state = ReplayState.IDLE
            self._publish()

    def _emit(self, m: CANMessage, opts: ReplayOptions, prog: ReplayProgress) -> None:
        out = CANMessage(
            arbitration_id=m.arbitration_id, data=m.data, is_extended_id=m.is_extended_id,
            is_fd=m.is_fd, bitrate_switch=m.bitrate_switch, error_state_indicator=m.error_state_indicator,
            is_remote_frame=m.is_remote_frame, dlc=m.dlc,
        )
        if opts.target is ReplayTarget.LOCAL:
            out.timestamp = time.time()
            out.is_rx = True
            out.channel = "replay"
            self.dispatcher.dispatch(out)
            prog.sent += 1
            return
        if out.is_fd and not self.connection.is_fd:
            prog.skipped += 1
            return
        try:
            self.connection.send(out, "REPLAY")
            prog.sent += 1
        except CanStudioError as exc:
            prog.errors += 1
            prog.last_error = exc.message
            if not self.connection.is_connected or prog.errors > 100:
                self._stop.set()
                self.events.notify(f"Replay interrompido: {exc.message}", Severity.ERROR, "Replay")

    def _publish(self) -> None:
        self.events.publish(ModuleStatusChanged(
            module="replay", active=self.progress.state is not ReplayState.IDLE,
            detail=f"{self.progress.state.value} · {self.file.path.name if self.file else ''}"))
