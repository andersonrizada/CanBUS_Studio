# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Canal ISO-TP sobre o barramento ativo, alimentado pela fila dedicada do dispatcher."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from canbus_studio.core.dispatcher import BusDispatcher, Subscription
from canbus_studio.core.exceptions import OperationCancelled, ProtocolError
from canbus_studio.core.message import CANMessage
from canbus_studio.protocols.isotp.config import IsoTpConfig

log = logging.getLogger(__name__)


class PduStatus(StrEnum):
    OK = "OK"
    FLOW_CONTROL = "Flow Control"
    ERROR = "Erro"


@dataclass(slots=True)
class PduEvent:
    timestamp: float
    direction: str  # "TX" | "RX" | "ERR"
    data: bytes
    status: PduStatus
    detail: str = ""


ERROR_TRANSLATIONS = {
    "FlowControlTimeoutError": "Timeout aguardando Flow Control (N_Bs)",
    "ConsecutiveFrameTimeoutError": "Timeout entre Consecutive Frames (N_Cr)",
    "WrongSequenceNumberError": "Número de sequência inválido",
    "UnexpectedFlowControlError": "Flow Control inesperado",
    "UnexpectedConsecutiveFrameError": "Consecutive Frame inesperado",
    "ReceptionInterruptedWithSingleFrameError": "Recepção interrompida por Single Frame",
    "ReceptionInterruptedWithFirstFrameError": "Recepção interrompida por First Frame",
    "OverflowError": "Overflow — receptor sem buffer",
    "InvalidCanDataError": "Dados CAN inválidos",
    "FrameTooLongError": "Frame maior que o máximo configurado",
    "MaximumWaitFrameReachedError": "Número máximo de Wait Frames atingido",
    "InvalidCanFdFirstFrameRXDL": "RX_DL inválido no First Frame CAN FD",
    "BlockingSendTimeout": "Timeout de envio (N_As)",
}


def translate_isotp_error(exc: BaseException) -> str:
    return ERROR_TRANSLATIONS.get(type(exc).__name__, f"{type(exc).__name__}: {exc}")


class IsoTpChannel:
    """Encapsula ``isotp.TransportLayer`` com rxfn/txfn ligados ao pipeline do CANBUS Studio."""

    def __init__(
        self,
        config: IsoTpConfig,
        dispatcher: BusDispatcher,
        sender: Callable[[CANMessage], None],
        name: str = "isotp",
        on_event: Callable[[PduEvent], None] | None = None,
    ) -> None:
        import isotp

        self.config = config
        self.name = name
        self._dispatcher = dispatcher
        self._sender = sender
        self.on_event = on_event
        self.address = config.to_address()
        self._rx_ids = self._compute_rx_ids()
        self._tx_prefix_len = len(self.address.get_tx_payload_prefix())
        self._sub: Subscription | None = None
        self.layer = isotp.TransportLayer(
            rxfn=self._rxfn, txfn=self._txfn, address=self.address,
            error_handler=self._on_error, params=config.to_params(), read_timeout=0.02,
        )
        self._started = False
        self._lock = threading.Lock()
        self.last_error: str = ""

    def _compute_rx_ids(self) -> frozenset[int]:
        import isotp

        ids = set()
        for t in (isotp.TargetAddressType.Physical, isotp.TargetAddressType.Functional):
            try:
                ids.add(self.address.get_rx_arbitration_id(t))
            except Exception:
                pass
        return frozenset(ids)

    # ------------------------------------------------------------------ CAN <-> ISO-TP
    def _rxfn(self, timeout: float):
        import isotp

        sub = self._sub
        if sub is None:
            time.sleep(timeout)
            return None
        m = sub.get(timeout)
        if m is None:
            return None
        return isotp.CanMessage(arbitration_id=m.arbitration_id, dlc=m.dlc, data=m.data,
                                extended_id=m.is_extended_id, is_fd=m.is_fd,
                                bitrate_switch=m.bitrate_switch)

    def _txfn(self, msg) -> None:
        cm = CANMessage(
            arbitration_id=msg.arbitration_id,
            data=bytes(msg.data),
            is_extended_id=bool(msg.is_extended_id),
            is_fd=bool(msg.is_fd),
            bitrate_switch=bool(msg.bitrate_switch),
            is_rx=False,
        )
        self._sender(cm)
        # Flow Control transmitido pelo receptor (PCI 0x3X)
        if cm.data and (cm.data[self._tx_prefix_len] >> 4) == 3:
            self._emit("TX", cm.data, PduStatus.FLOW_CONTROL, "Flow Control enviado")

    def _on_error(self, exc: Exception) -> None:
        self.last_error = translate_isotp_error(exc)
        log.warning("ISO-TP %s: %s", self.name, self.last_error)
        self._emit("ERR", b"", PduStatus.ERROR, self.last_error)

    def _emit(self, direction: str, data: bytes, status: PduStatus, detail: str = "") -> None:
        if self.on_event is not None:
            try:
                self.on_event(PduEvent(time.time(), direction, bytes(data), status, detail))
            except Exception:
                log.exception("Callback de PDU falhou")

    # ------------------------------------------------------------------ ciclo de vida
    def start(self) -> None:
        with self._lock:
            if not self._started:
                self._sub = self._dispatcher.subscribe(
                    f"isotp:{self.name}", maxsize=20_000,
                    predicate=lambda m: m.is_rx and not m.is_error_frame and m.arbitration_id in self._rx_ids,
                )
                self.layer.start()
                self._started = True

    def stop(self) -> None:
        with self._lock:
            if self._started:
                try:
                    self.layer.stop()
                except Exception:
                    log.exception("Erro ao parar ISO-TP")
                self._started = False
            if self._sub is not None:
                self._dispatcher.unsubscribe(f"isotp:{self.name}")
                self._sub = None

    @property
    def running(self) -> bool:
        return self._started

    # ------------------------------------------------------------------ API
    def send(self, data: bytes, functional: bool = False, timeout: float | None = None) -> None:
        """Envia uma PDU e aguarda o fim da transmissão (multi-frame) até ``timeout``."""
        import isotp

        if not self._started:
            raise ProtocolError("Canal ISO-TP não iniciado")
        if len(data) == 0:
            raise ProtocolError("PDU vazia")
        if len(data) > self.config.max_frame_size:
            raise ProtocolError(f"PDU de {len(data)} bytes excede o máximo ({self.config.max_frame_size})")
        target = isotp.TargetAddressType.Functional if functional else isotp.TargetAddressType.Physical
        if functional and len(data) > self.config.max_single_frame:
            raise ProtocolError("Requisições funcionais devem caber em um Single Frame")
        self.last_error = ""
        self.layer.send(bytes(data), target_address_type=target)
        deadline = time.monotonic() + (timeout if timeout is not None else
                                       max(2.0, self.config.n_as_ms / 1000 + len(data) / 50))
        while self.layer.transmitting():
            if time.monotonic() > deadline:
                self.layer.stop_sending()
                raise ProtocolError("Timeout na transmissão ISO-TP", details=self.last_error)
            time.sleep(0.001)
        if self.last_error:
            raise ProtocolError(f"Falha ISO-TP: {self.last_error}")
        self._emit("TX", data, PduStatus.OK, f"{len(data)} bytes")

    def recv(self, timeout: float = 1.0, cancel: threading.Event | None = None) -> bytes | None:
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            if cancel is not None and cancel.is_set():
                raise OperationCancelled("Recepção ISO-TP cancelada")
            data = self.layer.recv(block=True, timeout=min(remaining, 0.1))
            if data is not None:
                payload = bytes(data)
                self._emit("RX", payload, PduStatus.OK, f"{len(payload)} bytes")
                return payload

    def available(self) -> bool:
        return self.layer.available()
