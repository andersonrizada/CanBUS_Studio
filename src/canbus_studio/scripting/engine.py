# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Executor de scripts Python em thread isolada, com captura de saída, cancelamento e timeout."""

from __future__ import annotations

import ctypes
import logging
import threading
import time
import traceback
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from canbus_studio.scripting.api import CanbusAPI, ScriptCancelled

log = logging.getLogger(__name__)


class ScriptState(StrEnum):
    IDLE = "Parado"
    RUNNING = "Executando"
    FINISHED = "Concluído"
    FAILED = "Erro"
    CANCELLED = "Cancelado"


@dataclass
class ConsoleLine:
    timestamp: float
    stream: str  # out | err | sys
    text: str


@dataclass
class ScriptRun:
    name: str
    state: ScriptState = ScriptState.IDLE
    started_at: float = 0.0
    ended_at: float = 0.0
    error: str = ""
    console: deque = field(default_factory=lambda: deque(maxlen=20_000))
    line_count: int = 0


def _async_raise(thread_id: int, exc_type: type[BaseException]) -> bool:
    res = ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(thread_id), ctypes.py_object(exc_type))
    if res > 1:  # pragma: no cover - não deveria ocorrer
        ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(thread_id), None)
        return False
    return res == 1


class ScriptEngine:
    def __init__(self, api_factory: Callable[[Callable[[str, str], None], threading.Event], CanbusAPI]) -> None:
        self._api_factory = api_factory
        self.run: ScriptRun | None = None
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self.on_state: Callable[[ScriptRun], None] | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _write(self, stream: str, text: str) -> None:
        run = self.run
        if run is None:
            return
        with self._lock:
            for line in str(text).splitlines() or [""]:
                run.console.append(ConsoleLine(time.time(), stream, line))
                run.line_count += 1

    def start(self, source: str, name: str = "<script>", timeout_s: float | None = None) -> ScriptRun:
        if self.running:
            raise RuntimeError("Já existe um script em execução")
        try:
            code = compile(source, name, "exec")
        except SyntaxError as exc:
            self.run = ScriptRun(name, ScriptState.FAILED, time.time(), time.time(), error=str(exc))
            self._write("err", f"Erro de sintaxe na linha {exc.lineno}: {exc.msg}")
            self._notify()
            return self.run
        self.run = ScriptRun(name, ScriptState.RUNNING, time.time())
        self._cancel.clear()
        self._thread = threading.Thread(target=self._execute, args=(code, name), name="script-worker", daemon=True)
        self._thread.start()
        if timeout_s:
            threading.Timer(timeout_s, self._timeout, args=(self.run,)).start()
        self._notify()
        return self.run

    def _timeout(self, run: ScriptRun) -> None:
        if self.run is run and self.running:
            self._write("sys", "Tempo limite excedido — cancelando script")
            self.stop()

    def _execute(self, code: Any, name: str) -> None:
        run = self.run
        assert run is not None
        api = self._api_factory(self._write, self._cancel)

        def _print(*args: Any, sep: str = " ", end: str = "\n", **_kw: Any) -> None:
            if self._cancel.is_set():
                raise ScriptCancelled()
            self._write("out", sep.join(str(a) for a in args))

        env: dict[str, Any] = {"__name__": "__main__", "__file__": name, "canbus": api, "print": _print}
        self._write("sys", f"▶ Executando {name}")
        try:
            api._open()
            exec(code, env)
            run.state = ScriptState.FINISHED
            self._write("sys", "■ Script concluído")
        except ScriptCancelled:
            run.state = ScriptState.CANCELLED
            self._write("sys", "■ Script cancelado")
        except Exception as exc:
            run.state = ScriptState.FAILED
            run.error = f"{type(exc).__name__}: {exc}"
            tb = traceback.format_exc().splitlines()
            # Remove quadros internos do motor
            filtered = [ln for ln in tb if "scripting\\engine.py" not in ln and "scripting/engine.py" not in ln]
            for line in filtered:
                self._write("err", line)
        finally:
            try:
                api._close()
            except BaseException:
                log.exception("Falha ao liberar recursos do script")
            run.ended_at = time.time()
            self._notify()

    def stop(self) -> None:
        """Cancelamento imediato: sinaliza a API e injeta ``ScriptCancelled`` na thread."""
        self._cancel.set()
        t = self._thread
        if t is None or not t.is_alive():
            return
        t.join(0.3)
        if t.is_alive() and t.ident is not None:
            _async_raise(t.ident, ScriptCancelled)
            t.join(2.0)

    def _notify(self) -> None:
        if self.on_state is not None and self.run is not None:
            try:
                self.on_state(self.run)
            except Exception:
                log.exception("Callback de estado do script falhou")
