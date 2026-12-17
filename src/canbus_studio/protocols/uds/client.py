# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Cliente UDS (ISO 14229-1) sobre :class:`IsoTpChannel`, encapsulando ``udsoncan``."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from canbus_studio.core.dispatcher import BusDispatcher
from canbus_studio.core.exceptions import ProtocolError
from canbus_studio.core.message import CANMessage
from canbus_studio.protocols.isotp.channel import IsoTpChannel
from canbus_studio.protocols.isotp.config import AddressingMode, IsoTpConfig
from canbus_studio.protocols.uds.did_catalog import DidDefinition
from canbus_studio.protocols.uds.dtc_decoder import (
    NRC_NAMES,
    RESET_NAMES,
    SERVICE_NAMES,
    SESSION_NAMES,
    DtcRecord,
    nrc_text,
)
from canbus_studio.protocols.uds.security_provider import SecurityProvider

log = logging.getLogger(__name__)

# Serviços com subfunção (bit 7 = suppressPosRspMsgIndicationBit)
SUBFUNCTION_SERVICES = {0x10, 0x11, 0x19, 0x27, 0x28, 0x31, 0x3E, 0x85}


class UdsProfile(BaseModel):
    """Perfil de ECU persistido em ``uds_profiles``."""

    name: str = "Simulador (0x7E0/0x7E8)"
    isotp: IsoTpConfig = Field(default_factory=IsoTpConfig)
    functional_id: int | None = 0x7DF
    p2_ms: int = Field(default=1000, ge=10, le=60_000)
    p2_star_ms: int = Field(default=5000, ge=50, le=600_000)
    security_script_path: str | None = None

    def to_row(self) -> dict[str, Any]:
        c = self.isotp
        return {
            "name": self.name, "tx_id": c.tx_id if c.addressing_mode.uses_ids else c.target_address,
            "rx_id": c.rx_id if c.addressing_mode.uses_ids else c.source_address,
            "functional_id": self.functional_id, "addressing_mode": c.addressing_mode.value,
            "is_fd": int(c.can_fd), "tx_data_length": c.tx_data_length, "padding_byte": c.tx_padding,
            "stmin": c.stmin, "block_size": c.block_size, "p2_timeout_ms": self.p2_ms,
            "p2_star_timeout_ms": self.p2_star_ms, "security_script_path": self.security_script_path,
        }

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> UdsProfile:
        mode = AddressingMode(row.get("addressing_mode") or AddressingMode.NORMAL_11.value)
        kw: dict[str, Any] = {
            "addressing_mode": mode, "can_fd": bool(row.get("is_fd")),
            "tx_data_length": row.get("tx_data_length") or 8, "tx_padding": row.get("padding_byte"),
            "stmin": row.get("stmin") or 0, "block_size": row.get("block_size") or 8,
        }
        if mode.uses_ids:
            kw.update(tx_id=row["tx_id"], rx_id=row["rx_id"])
        else:
            kw.update(target_address=row["tx_id"] & 0xFF, source_address=row["rx_id"] & 0xFF)
        return cls(name=row["name"], isotp=IsoTpConfig(**kw), functional_id=row.get("functional_id"),
                   p2_ms=row.get("p2_timeout_ms") or 1000, p2_star_ms=row.get("p2_star_timeout_ms") or 5000,
                   security_script_path=row.get("security_script_path"))


@dataclass
class UdsResult:
    service: str
    request: bytes
    response: bytes | None = None
    positive: bool = False
    nrc: int | None = None
    message: str = ""
    data: Any = None
    elapsed_ms: float = 0.0
    timestamp: float = field(default_factory=time.time)

    @property
    def status_text(self) -> str:
        if self.positive:
            return "Positiva"
        if self.nrc is not None:
            return f"NRC 0x{self.nrc:02X}"
        return "Erro"


def _raw_codec():
    """Codec genérico: bytes crus; o catálogo de DIDs faz a interpretação."""
    from udsoncan import DidCodec

    class RawCodec(DidCodec):
        def encode(self, value: Any) -> bytes:
            if isinstance(value, bytes | bytearray):
                return bytes(value)
            raise ValueError("Valor de DID deve ser bytes")

        def decode(self, payload: bytes) -> bytes:
            return bytes(payload)

        def __len__(self) -> int:
            raise DidCodec.ReadAllRemainingData

    return RawCodec()


def _make_connection_class():
    from udsoncan.connections import PythonIsoTpV2Connection

    class TapConnection(PythonIsoTpV2Connection):
        """Conexão udsoncan que registra cada PDU trocada (para o log de diagnóstico)."""

        def __init__(self, channel: IsoTpChannel, tap: Callable[[str, bytes], None]) -> None:
            super().__init__(channel.layer, name=f"uds-{channel.name}")
            self.channel = channel
            self.tap = tap

        def open(self):
            self.channel.start()
            self.opened = True
            return self

        def close(self) -> None:
            self.channel.stop()
            self.opened = False

        def specific_send(self, payload: bytes, timeout: float | None = None) -> None:
            self.tap("TX", bytes(payload))
            super().specific_send(payload, timeout)

        def specific_wait_frame(self, timeout: float | None = None) -> bytes | None:
            data = super().specific_wait_frame(timeout)
            if data is not None:
                self.tap("RX", bytes(data))
            return data

    return TapConnection


class UdsClient:
    def __init__(
        self,
        profile: UdsProfile,
        dispatcher: BusDispatcher,
        sender: Callable[[CANMessage], None],
        did_catalog: dict[int, DidDefinition] | None = None,
        on_pdu: Callable[[str, bytes], None] | None = None,
    ) -> None:
        from udsoncan.client import Client

        self.profile = profile
        self.did_catalog = did_catalog or {}
        self.on_pdu = on_pdu
        self._lock = threading.RLock()
        self.channel = IsoTpChannel(profile.isotp, dispatcher, sender, name=f"uds:{profile.name}")
        self.functional_channel: IsoTpChannel | None = None
        if profile.functional_id is not None and profile.isotp.addressing_mode in (
            AddressingMode.NORMAL_11, AddressingMode.NORMAL_29
        ):
            fcfg = profile.isotp.model_copy(update={"tx_id": profile.functional_id})
            self.functional_channel = IsoTpChannel(fcfg, dispatcher, sender, name=f"uds-func:{profile.name}")
            self.functional_channel._rx_ids = frozenset()  # somente transmissão
        conn_cls = _make_connection_class()
        self.conn = conn_cls(self.channel, self._tap)
        config = {
            "exception_on_negative_response": True,
            "exception_on_invalid_response": False,
            "exception_on_unexpected_response": False,
            "p2_timeout": profile.p2_ms / 1000.0,
            "p2_star_timeout": profile.p2_star_ms / 1000.0,
            "request_timeout": max(2.0, profile.p2_star_ms / 1000.0 * 2 + 1),
            "use_server_timing": False,
            "data_identifiers": {"default": _raw_codec()},
            "tolerate_zero_padding": True,
            "ignore_all_zero_dtc": True,
            "dtc_snapshot_did_size": 2,
        }
        self.client = Client(self.conn, config=config)
        self.current_session = 0x01
        self.unlocked_level: int | None = None

    # ------------------------------------------------------------------ ciclo de vida
    def open(self) -> None:
        self.client.open()
        if self.functional_channel is not None:
            self.functional_channel.start()

    def close(self) -> None:
        try:
            self.client.close()
        finally:
            if self.functional_channel is not None:
                self.functional_channel.stop()

    @property
    def is_open(self) -> bool:
        return self.conn.is_open()

    def _tap(self, direction: str, data: bytes) -> None:
        if self.on_pdu is not None:
            try:
                self.on_pdu(direction, data)
            except Exception:
                log.exception("Callback de PDU UDS falhou")

    # ------------------------------------------------------------------ execução
    def _run(self, service: str, request: bytes, fn: Callable[[], Any],
             interpret: Callable[[Any], tuple[str, Any]] | None = None) -> UdsResult:
        from udsoncan.exceptions import (
            InvalidResponseException,
            NegativeResponseException,
            TimeoutException,
            UnexpectedResponseException,
        )

        res = UdsResult(service=service, request=request)
        t0 = time.perf_counter()
        with self._lock:
            try:
                resp = fn()
                res.elapsed_ms = (time.perf_counter() - t0) * 1000
                if resp is None:  # resposta positiva suprimida
                    res.positive = True
                    res.message = "Enviado (resposta positiva suprimida)"
                    return res
                res.response = bytes(resp.get_payload())
                res.positive = bool(resp.positive)
                if interpret is not None:
                    res.message, res.data = interpret(resp)
                else:
                    res.message = "Resposta positiva"
            except NegativeResponseException as exc:
                res.elapsed_ms = (time.perf_counter() - t0) * 1000
                r = exc.response
                res.response = bytes(r.get_payload())
                res.nrc = int(r.code)
                res.message = nrc_text(res.nrc)
            except TimeoutException as exc:
                res.elapsed_ms = (time.perf_counter() - t0) * 1000
                res.message = f"Timeout — sem resposta da ECU ({exc})"
            except (InvalidResponseException, UnexpectedResponseException) as exc:
                res.elapsed_ms = (time.perf_counter() - t0) * 1000
                resp = getattr(exc, "response", None)
                if resp is not None and getattr(resp, "original_payload", None):
                    res.response = bytes(resp.original_payload)
                res.message = f"Resposta inválida: {exc}"
            except ProtocolError as exc:
                res.message = exc.message
            except Exception as exc:
                log.exception("Falha UDS em %s", service)
                res.message = f"{type(exc).__name__}: {exc}"
        return res

    # ------------------------------------------------------------------ serviços
    def change_session(self, session: int) -> UdsResult:
        def interp(r):
            self.current_session = session
            if session == 0x01:
                self.unlocked_level = None
            sd = r.service_data
            timing = ""
            if getattr(sd, "p2_server_max", None) is not None:
                timing = f" · P2={sd.p2_server_max * 1000:.0f} ms, P2*={sd.p2_star_server_max * 1000:.0f} ms"
            return f"Sessão {SESSION_NAMES.get(session, hex(session))} ativa{timing}", None

        return self._run("0x10 DiagnosticSessionControl", bytes([0x10, session]),
                         lambda: self.client.change_session(session), interp)

    def ecu_reset(self, reset_type: int) -> UdsResult:
        def interp(r):
            self.current_session = 0x01
            self.unlocked_level = None
            return f"{RESET_NAMES.get(reset_type, hex(reset_type))} aceito", None

        return self._run("0x11 ECUReset", bytes([0x11, reset_type]),
                         lambda: self.client.ecu_reset(reset_type), interp)

    def read_did(self, did: int) -> UdsResult:
        def interp(r):
            raw = r.service_data.values.get(did, b"")
            defn = self.did_catalog.get(did)
            text = defn.decode(raw) if defn else raw.hex(" ").upper()
            name = defn.name if defn else f"DID 0x{did:04X}"
            return f"{name}: {text}", {"did": did, "raw": raw, "text": text}

        return self._run("0x22 ReadDataByIdentifier", bytes([0x22, did >> 8, did & 0xFF]),
                         lambda: self.client.read_data_by_identifier(did), interp)

    def write_did(self, did: int, data: bytes) -> UdsResult:
        return self._run("0x2E WriteDataByIdentifier", bytes([0x2E, did >> 8, did & 0xFF]) + data,
                         lambda: self.client.write_data_by_identifier(did, data),
                         lambda r: (f"DID 0x{did:04X} gravado ({len(data)} bytes)", None))

    def request_seed(self, level: int) -> UdsResult:
        def interp(r):
            seed = bytes(r.service_data.seed)
            if not any(seed):
                return "Seed zero — ECU já desbloqueada neste nível", {"seed": seed}
            return f"Seed: {seed.hex(' ').upper()}", {"seed": seed}

        return self._run("0x27 SecurityAccess (RequestSeed)", bytes([0x27, level]),
                         lambda: self.client.request_seed(level), interp)

    def send_key(self, level: int, key: bytes) -> UdsResult:
        def interp(r):
            self.unlocked_level = level
            return f"Acesso de segurança concedido (nível 0x{level:02X})", None

        return self._run("0x27 SecurityAccess (SendKey)", bytes([0x27, level + 1]) + key,
                         lambda: self.client.send_key(level + 1, key), interp)

    def unlock(self, level: int, provider: SecurityProvider) -> tuple[UdsResult, UdsResult | None]:
        """Request Seed + cálculo via provedor + Send Key."""
        seed_res = self.request_seed(level)
        if not seed_res.positive or seed_res.data is None:
            return seed_res, None
        seed = seed_res.data["seed"]
        if not any(seed):
            self.unlocked_level = level
            return seed_res, None
        try:
            key = provider.compute_key(level, seed)
        except Exception as exc:
            return seed_res, UdsResult("0x27 SecurityAccess (SendKey)", b"", message=f"Falha no Seed→Key: {exc}")
        return seed_res, self.send_key(level, key)

    def read_dtc_count(self, mask: int) -> UdsResult:
        def interp(r):
            n = r.service_data.dtc_count
            return f"{n} DTC(s) com máscara 0x{mask:02X}", {"count": n}

        return self._run("0x19 ReadDTCInformation (0x01 count)", bytes([0x19, 0x01, mask]),
                         lambda: self.client.get_number_of_dtc_by_status_mask(mask), interp)

    def read_dtc_by_status(self, mask: int) -> UdsResult:
        def interp(r):
            recs = [DtcRecord(d.id, d.status.get_byte_as_int()) for d in r.service_data.dtcs]
            avail = r.service_data.status_availability.get_byte_as_int()
            return f"{len(recs)} DTC(s) (disponibilidade 0x{avail:02X})", {"dtcs": recs, "availability": avail}

        return self._run("0x19 ReadDTCInformation (0x02 by mask)", bytes([0x19, 0x02, mask]),
                         lambda: self.client.get_dtc_by_status_mask(mask), interp)

    def read_dtc_snapshot(self, dtc: int, record: int = 0xFF) -> UdsResult:
        payload = bytes([0x19, 0x04, (dtc >> 16) & 0xFF, (dtc >> 8) & 0xFF, dtc & 0xFF, record])
        return self.raw_request(payload, service_name="0x19 ReadDTCInformation (0x04 snapshot)",
                                interpret=_interpret_snapshot)

    def read_dtc_extended(self, dtc: int, record: int = 0xFF) -> UdsResult:
        payload = bytes([0x19, 0x06, (dtc >> 16) & 0xFF, (dtc >> 8) & 0xFF, dtc & 0xFF, record])
        return self.raw_request(payload, service_name="0x19 ReadDTCInformation (0x06 extended)",
                                interpret=_interpret_extended)

    def clear_dtc(self, group: int = 0xFFFFFF) -> UdsResult:
        return self._run("0x14 ClearDiagnosticInformation",
                         bytes([0x14, (group >> 16) & 0xFF, (group >> 8) & 0xFF, group & 0xFF]),
                         lambda: self.client.clear_dtc(group),
                         lambda r: (f"DTCs do grupo 0x{group:06X} apagados", None))

    def routine_control(self, routine_id: int, control_type: int, data: bytes = b"") -> UdsResult:
        names = {1: "Start", 2: "Stop", 3: "Request Results"}

        def interp(r):
            status = bytes(r.service_data.routine_status_record or b"")
            txt = f"Rotina 0x{routine_id:04X} {names.get(control_type, hex(control_type))} OK"
            if status:
                txt += f" · status {status.hex(' ').upper()}"
            return txt, {"status": status}

        return self._run("0x31 RoutineControl",
                         bytes([0x31, control_type, routine_id >> 8, routine_id & 0xFF]) + data,
                         lambda: self.client.routine_control(routine_id, control_type, data or None),
                         interp)

    def tester_present(self, suppress: bool = True, functional: bool = False) -> UdsResult:
        if functional:
            payload = bytes([0x3E, 0x80 if suppress else 0x00])
            return self.raw_request(payload, functional=True)
        if suppress:
            def call():
                with self.client.suppress_positive_response:
                    return self.client.tester_present()
        else:
            call = self.client.tester_present
        return self._run("0x3E TesterPresent", bytes([0x3E, 0x80 if suppress else 0x00]), call,
                         lambda r: ("TesterPresent aceito", None))

    # ------------------------------------------------------------------ raw
    def raw_request(self, payload: bytes, functional: bool = False, service_name: str | None = None,
                    interpret: Callable[[bytes], tuple[str, Any]] | None = None) -> UdsResult:
        if not payload:
            raise ProtocolError("Requisição UDS vazia")
        sid = payload[0]
        name = service_name or f"0x{sid:02X} {SERVICE_NAMES.get(sid, 'Raw')}"
        res = UdsResult(service=name + (" [funcional]" if functional else ""), request=bytes(payload))
        suppressed = sid in SUBFUNCTION_SERVICES and len(payload) > 1 and bool(payload[1] & 0x80)
        t0 = time.perf_counter()
        with self._lock:
            try:
                self.conn.empty_rxqueue()
                if functional and self.functional_channel is not None:
                    self._tap("TX", bytes(payload))
                    self.functional_channel.send(payload)
                elif functional:
                    import isotp

                    self._tap("TX", bytes(payload))
                    self.channel.layer.send(bytes(payload), target_address_type=isotp.TargetAddressType.Functional)
                else:
                    self.conn.send(payload)
                timeout = self.profile.p2_ms / 1000.0
                while True:
                    try:
                        resp = self.conn.wait_frame(timeout=timeout, exception=True)
                    except Exception:
                        resp = None
                    if resp is None:
                        res.elapsed_ms = (time.perf_counter() - t0) * 1000
                        if suppressed:
                            res.positive = True
                            res.message = "Enviado (resposta positiva suprimida)"
                        else:
                            res.message = "Timeout — sem resposta da ECU"
                        return res
                    if len(resp) >= 3 and resp[0] == 0x7F and resp[2] == 0x78:
                        timeout = self.profile.p2_star_ms / 1000.0  # ResponsePending
                        continue
                    break
            except ProtocolError as exc:
                res.message = exc.message
                return res
        res.elapsed_ms = (time.perf_counter() - t0) * 1000
        res.response = bytes(resp)
        if resp[0] == 0x7F and len(resp) >= 3:
            res.nrc = resp[2]
            res.message = nrc_text(resp[2])
        elif resp[0] == (sid + 0x40) & 0xFF:
            res.positive = True
            if interpret is not None:
                try:
                    res.message, res.data = interpret(bytes(resp))
                except Exception as exc:
                    res.message = f"Resposta positiva (falha ao interpretar: {exc})"
            else:
                res.message = f"Resposta positiva ({len(resp)} bytes)"
        else:
            res.message = f"Resposta inesperada para o serviço 0x{sid:02X}"
        return res


def _interpret_snapshot(resp: bytes) -> tuple[str, Any]:
    # 59 04 DTC(3) status recnum count [DID(2) data...]
    if len(resp) < 6:
        return "Nenhum snapshot disponível", {"records": []}
    dtc = int.from_bytes(resp[2:5], "big")
    status = resp[5]
    records = []
    i = 6
    while i + 2 <= len(resp):
        rec_no, count = resp[i], resp[i + 1]
        i += 2
        items = []
        for _ in range(count):
            if i + 2 > len(resp):
                break
            did = int.from_bytes(resp[i:i + 2], "big")
            i += 2
            # Sem tamanho conhecido: o restante do registro vai para o último DID
            data = resp[i:i + 2] if count > 1 else resp[i:]
            i += len(data)
            items.append({"did": did, "data": bytes(data)})
        records.append({"record": rec_no, "items": items})
    from canbus_studio.protocols.uds.dtc_decoder import format_dtc

    txt = f"{format_dtc(dtc)} status 0x{status:02X}: {len(records)} registro(s) de snapshot"
    return txt, {"dtc": dtc, "status": status, "records": records}


def _interpret_extended(resp: bytes) -> tuple[str, Any]:
    if len(resp) < 6:
        return "Nenhum dado estendido disponível", {"records": []}
    from canbus_studio.protocols.uds.dtc_decoder import format_dtc

    dtc = int.from_bytes(resp[2:5], "big")
    status = resp[5]
    data = resp[6:]
    records = []
    if data:
        records.append({"record": data[0], "data": bytes(data[1:])})
    return (f"{format_dtc(dtc)} status 0x{status:02X}: dados estendidos {data.hex(' ').upper()}",
            {"dtc": dtc, "status": status, "records": records})


__all__ = ["NRC_NAMES", "UdsClient", "UdsProfile", "UdsResult"]
