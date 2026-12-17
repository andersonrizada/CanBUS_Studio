# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""SDK interno exposto aos scripts de automação como o objeto ``canbus``.

Todas as chamadas verificam o sinal de cancelamento, permitindo interromper o script
imediatamente pelo botão *Stop* ou na desconexão do barramento.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from canbus_studio.core.exceptions import CanStudioError, OperationCancelled
from canbus_studio.core.message import CANMessage, parse_hex_payload

if TYPE_CHECKING:  # pragma: no cover
    from canbus_studio.app.application import Application
    from canbus_studio.core.dispatcher import Subscription


class ScriptCancelled(BaseException):
    """Lançada para interromper o script (herda de BaseException para não ser capturada por ``except Exception``)."""


class _IsoTpHandle:
    def __init__(self, api: CanbusAPI, channel: Any) -> None:
        self._api = api
        self._channel = channel

    def send(self, data: bytes | str) -> None:
        self._api._check()
        if isinstance(data, str):
            data = parse_hex_payload(data)
        self._channel.send(data)

    def recv(self, timeout: float = 1.0) -> bytes | None:
        self._api._check()
        try:
            return self._channel.recv(timeout, cancel=self._api._cancel_event)
        except OperationCancelled as exc:
            raise ScriptCancelled() from exc

    def close(self) -> None:
        self._channel.stop()


class _UdsProxy:
    """Acesso aos serviços UDS. Operações críticas exigem ``confirm=True`` explícito no script."""

    def __init__(self, api: CanbusAPI) -> None:
        self._api = api

    @property
    def _svc(self):
        return self._api._app.uds

    def connect(self, profile: str | None = None) -> None:
        self._api._check()
        profiles = self._svc.list_profiles()
        chosen = next((p for p in profiles if p.name == profile), None) if profile else (profiles[0] if profiles else None)
        if chosen is None:
            raise CanStudioError(f"Perfil UDS '{profile}' não encontrado")
        self._svc.connect(chosen)

    def _ensure(self) -> None:
        self._api._check()
        if not self._svc.is_connected:
            self.connect()

    def change_session(self, session: int):
        self._ensure()
        return self._result(self._svc.change_session(session))

    def read_did(self, did: int) -> str | None:
        self._ensure()
        res = self._result(self._svc.read_did(did))
        return res.data["text"] if res.positive and res.data else None

    def read_did_raw(self, did: int) -> bytes | None:
        self._ensure()
        res = self._result(self._svc.read_did(did))
        return res.data["raw"] if res.positive and res.data else None

    def write_did(self, did: int, data: bytes, confirm: bool = False):
        self._ensure()
        return self._result(self._svc.write_did(did, data, confirmed=confirm))

    def unlock(self, level: int = 0x01) -> bool:
        self._ensure()
        results = self._svc.unlock(level)
        for r in results:
            self._api.log(f"[UDS] {r.service}: {r.message}")
        return bool(results) and results[-1].positive

    def read_dtcs(self, mask: int = 0xFF) -> list:
        self._ensure()
        res = self._result(self._svc.read_dtcs(mask))
        return res.data["dtcs"] if res.positive and res.data else []

    def clear_dtcs(self, group: int = 0xFFFFFF, confirm: bool = False):
        self._ensure()
        return self._result(self._svc.clear_dtc(group, confirmed=confirm))

    def ecu_reset(self, reset_type: int = 0x01, confirm: bool = False):
        self._ensure()
        return self._result(self._svc.ecu_reset(reset_type, confirmed=confirm))

    def routine(self, routine_id: int, control_type: int = 0x01, data: bytes = b"", confirm: bool = False):
        self._ensure()
        return self._result(self._svc.routine_control(routine_id, control_type, data, confirmed=confirm))

    def tester_present(self, suppress: bool = False):
        self._ensure()
        return self._result(self._svc.tester_present(suppress))

    def raw(self, payload: bytes | str, confirm: bool = False):
        self._ensure()
        if isinstance(payload, str):
            payload = parse_hex_payload(payload)
        return self._result(self._svc.raw_request(payload, confirmed=confirm))

    def _result(self, res):
        self._api.log(f"[UDS] {res.service}: {res.message}")
        return res


class CanbusAPI:
    def __init__(self, app: Application, output: Callable[[str, str], None], cancel_event: Any) -> None:
        self._app = app
        self._output = output
        self._cancel_event = cancel_event
        self._sub: Subscription | None = None
        self._jobs: list[int] = []
        self._isotp: list[_IsoTpHandle] = []
        self.uds = _UdsProxy(self)

    # ------------------------------------------------------------------ infraestrutura
    def _check(self) -> None:
        if self._cancel_event.is_set():
            raise ScriptCancelled()

    def _open(self) -> None:
        self._sub = self._app.dispatcher.subscribe("script", 50_000)

    def _close(self) -> None:
        for jid in self._jobs:
            self._app.transmission.remove_job(jid)
        for h in self._isotp:
            try:
                h.close()
            except Exception:
                pass
        self._app.dispatcher.unsubscribe("script")

    # ------------------------------------------------------------------ utilidades
    def log(self, *args: Any) -> None:
        self._output("out", " ".join(str(a) for a in args))

    def sleep(self, seconds: float) -> None:
        if self._cancel_event.wait(max(0.0, seconds)):
            raise ScriptCancelled()

    @property
    def connected(self) -> bool:
        return self._app.connection.is_connected

    @property
    def is_fd(self) -> bool:
        return self._app.connection.is_fd

    def time(self) -> float:
        return time.time()

    # ------------------------------------------------------------------ frames
    def send(self, can_id: int, data: bytes | str | list[int] = b"", extended: bool | None = None,
             fd: bool = False, brs: bool = False) -> CANMessage:
        self._check()
        if isinstance(data, str):
            data = parse_hex_payload(data)
        elif isinstance(data, list):
            data = bytes(data)
        ext = extended if extended is not None else can_id > 0x7FF
        msg = CANMessage(arbitration_id=can_id, data=bytes(data), is_extended_id=ext, is_fd=fd,
                         bitrate_switch=brs and fd, is_rx=False)
        return self._app.transmission.send_message(msg, "SCRIPT")

    def send_dbc(self, message: str, values: dict[str, Any] | None = None, **kw: Any) -> CANMessage:
        self._check()
        msg = self._app.dbc.encoder.encode(message, {**(values or {}), **kw})
        return self._app.transmission.send_message(msg, "SCRIPT")

    def encode(self, message: str, values: dict[str, Any] | None = None, **kw: Any) -> CANMessage:
        return self._app.dbc.encoder.encode(message, {**(values or {}), **kw})

    def decode(self, msg: CANMessage) -> dict[str, Any]:
        return self._app.dbc.decoder.decode_values(msg) or {}

    def receive(self, timeout: float = 1.0) -> CANMessage | None:
        """Próximo frame (RX ou TX) recebido desde o início do script."""
        deadline = time.monotonic() + timeout
        while True:
            self._check()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            m = self._sub.get(min(0.1, remaining)) if self._sub else None
            if m is not None:
                return m

    def wait_for(self, can_id: int | str, timeout: float = 1.0, extended: bool | None = None,
                 rx_only: bool = True, predicate: Callable[[CANMessage], bool] | None = None) -> CANMessage | None:
        """Aguarda um frame por ID numérico ou nome de mensagem DBC."""
        if isinstance(can_id, str):
            m = self._app.dbc.manager.message_by_name(can_id)
            if m is None:
                raise CanStudioError(f"Mensagem DBC '{can_id}' não encontrada")
            can_id, extended = m.frame_id, bool(m.is_extended_frame)
        if self._sub:
            self._sub.queue.clear()
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            msg = self.receive(remaining)
            if msg is None:
                return None
            if msg.arbitration_id != can_id or (rx_only and not msg.is_rx):
                continue
            if extended is not None and msg.is_extended_id != extended:
                continue
            if predicate is not None and not predicate(msg):
                continue
            return msg

    def periodic(self, can_id: int, data: bytes | str, period_ms: int, extended: bool | None = None,
                 fd: bool = False) -> int:
        from canbus_studio.services.transmission_service import FrameSpec

        self._check()
        if isinstance(data, str):
            data = parse_hex_payload(data)
        spec = FrameSpec(can_id=can_id, data=bytes(data), extended=extended if extended is not None else can_id > 0x7FF,
                         is_fd=fd, label="script")
        job = self._app.transmission.add_job(spec, period_ms, enabled=True)
        self._jobs.append(job.job_id)
        return job.job_id

    def stop_periodic(self, job_id: int) -> None:
        self._app.transmission.remove_job(job_id)
        if job_id in self._jobs:
            self._jobs.remove(job_id)

    # ------------------------------------------------------------------ ISO-TP
    def isotp(self, tx_id: int = 0x7E0, rx_id: int = 0x7E8, **params: Any) -> _IsoTpHandle:
        from canbus_studio.protocols.isotp import IsoTpChannel, IsoTpConfig

        self._check()
        cfg = IsoTpConfig(tx_id=tx_id, rx_id=rx_id, **params)
        ch = IsoTpChannel(cfg, self._app.dispatcher, lambda m: self._app.connection.send(m, "SCRIPT"),
                          name=f"script-{len(self._isotp)}")
        ch.start()
        h = _IsoTpHandle(self, ch)
        self._isotp.append(h)
        return h
