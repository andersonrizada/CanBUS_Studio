# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""UdsService — perfis de ECU, catálogo de DIDs, Seed→Key, TesterPresent e auditoria."""

from __future__ import annotations

import logging
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from canbus_studio.core.dispatcher import BusDispatcher
from canbus_studio.core.events import EventBus, ModuleStatusChanged, Severity
from canbus_studio.core.exceptions import CanStudioError, NotConnectedError, OperationCancelled
from canbus_studio.infrastructure.database.repositories import (
    DidCatalogRepository,
    UdsProfileRepository,
)
from canbus_studio.infrastructure.logging.app_logger import audit
from canbus_studio.protocols.uds import (
    BUILTIN_DIDS,
    DemoProvider,
    DidDefinition,
    ManualKeyProvider,
    ScriptProvider,
    SecurityProvider,
    UdsClient,
    UdsProfile,
    UdsResult,
    XorProvider,
)
from canbus_studio.services.connection_service import ConnectionService

log = logging.getLogger(__name__)

CRITICAL_SERVICES = {0x11, 0x14, 0x2E, 0x31}


@dataclass
class PduLogEntry:
    timestamp: float
    direction: str
    data: bytes


@dataclass
class TesterPresentConfig:
    interval_s: float = 2.0
    suppress: bool = True
    functional: bool = False


@dataclass
class UdsState:
    connected: bool = False
    profile: str = ""
    session: int = 0x01
    unlocked_level: int | None = None
    tester_present: bool = False
    results: deque = field(default_factory=lambda: deque(maxlen=2000))


class UdsService:
    def __init__(self, events: EventBus, dispatcher: BusDispatcher, connection: ConnectionService,
                 profiles: UdsProfileRepository, dids: DidCatalogRepository) -> None:
        self.events = events
        self.dispatcher = dispatcher
        self.connection = connection
        self.profiles_repo = profiles
        self.dids_repo = dids
        self.client: UdsClient | None = None
        self.profile: UdsProfile | None = None
        self.state = UdsState()
        self.pdu_log: deque[PduLogEntry] = deque(maxlen=5000)
        self.pdu_count = 0
        self.result_count = 0
        self._lock = threading.Lock()
        self._tp_thread: threading.Thread | None = None
        self._tp_stop = threading.Event()
        self.tester_present_cfg = TesterPresentConfig()
        self.security_provider: SecurityProvider = DemoProvider()
        connection.add_disconnect_hook(lambda _r: self.disconnect())
        self._seed_catalog()
        self._ensure_default_profile()

    # ------------------------------------------------------------------ catálogo / perfis
    def _seed_catalog(self) -> None:
        existing = {r["did_hex"] for r in self.dids_repo.list()}
        for d in BUILTIN_DIDS:
            if d.did_hex not in existing:
                self.dids_repo.insert(d.to_row())

    def _ensure_default_profile(self) -> None:
        if not self.profiles_repo.list():
            self.profiles_repo.insert(UdsProfile().to_row())

    def did_catalog(self) -> dict[int, DidDefinition]:
        return {int(r["did_hex"], 16): DidDefinition.from_row(r) for r in self.dids_repo.list()}

    def save_did(self, did: DidDefinition) -> None:
        self.dids_repo.upsert(did.to_row())
        if self.client is not None:
            self.client.did_catalog = self.did_catalog()

    def delete_did(self, did: int) -> None:
        for r in self.dids_repo.list():
            if int(r["did_hex"], 16) == did and not r["is_builtin"]:
                self.dids_repo.delete(r["id"])

    def list_profiles(self) -> list[UdsProfile]:
        out = []
        for r in self.profiles_repo.list():
            try:
                out.append(UdsProfile.from_row(r))
            except Exception:
                log.warning("Perfil UDS inválido ignorado: %s", r.get("name"), exc_info=True)
        return out

    def save_profile(self, profile: UdsProfile) -> None:
        existing = self.profiles_repo.get_by_name(profile.name)
        if existing:
            self.profiles_repo.update(existing["id"], profile.to_row())
        else:
            self.profiles_repo.insert(profile.to_row())

    def delete_profile(self, name: str) -> None:
        row = self.profiles_repo.get_by_name(name)
        if row:
            self.profiles_repo.delete(row["id"])

    # ------------------------------------------------------------------ segurança
    def set_security_provider(self, kind: str, value: str = "") -> SecurityProvider:
        if kind == "demo":
            self.security_provider = DemoProvider()
        elif kind == "xor":
            self.security_provider = XorProvider(bytes.fromhex(value.replace(" ", "")) if value else b"\xA5\x5A\xC3\x3C")
        elif kind == "script":
            self.security_provider = ScriptProvider(value)
        elif kind == "manual":
            self.security_provider = ManualKeyProvider(bytes.fromhex(value.replace(" ", "")))
        else:
            raise CanStudioError(f"Provedor de segurança desconhecido: {kind}")
        return self.security_provider

    # ------------------------------------------------------------------ conexão
    @property
    def is_connected(self) -> bool:
        return self.client is not None

    def connect(self, profile: UdsProfile) -> None:
        if not self.connection.is_connected:
            raise NotConnectedError()
        if profile.isotp.can_fd and not self.connection.is_fd:
            raise CanStudioError("O perfil UDS usa CAN FD, mas a conexão é Classical CAN")
        self.disconnect()
        self.client = UdsClient(profile, self.dispatcher, lambda m: self.connection.send(m, "SCRIPT"),
                                self.did_catalog(), on_pdu=self._on_pdu)
        self.client.open()
        if profile.security_script_path:
            try:
                self.security_provider = ScriptProvider(profile.security_script_path)
            except CanStudioError as exc:
                self.events.notify(f"Script Seed→Key do perfil não carregado: {exc.message}",
                                   Severity.WARNING, "UDS")
        self.profile = profile
        self.state.connected = True
        self.state.profile = profile.name
        self._publish()

    def disconnect(self) -> None:
        self.stop_tester_present()
        if self.client is not None:
            try:
                self.client.close()
            except Exception:
                log.exception("Erro ao fechar cliente UDS")
            self.client = None
        if self.state.connected:
            self.state.connected = False
            self.state.session = 0x01
            self.state.unlocked_level = None
            self._publish()

    def _require(self) -> UdsClient:
        if self.client is None:
            raise CanStudioError("Sessão UDS não iniciada", hint="Selecione um perfil de ECU e clique em 'Conectar'.")
        return self.client

    def _on_pdu(self, direction: str, data: bytes) -> None:
        import time

        with self._lock:
            self.pdu_log.append(PduLogEntry(time.time(), direction, data))
            self.pdu_count += 1

    def _record(self, res: UdsResult) -> UdsResult:
        with self._lock:
            self.state.results.append(res)
            self.result_count += 1
        if self.client is not None:
            self.state.session = self.client.current_session
            self.state.unlocked_level = self.client.unlocked_level
        return res

    @staticmethod
    def _confirm(confirmed: bool, what: str) -> None:
        if not confirmed:
            raise OperationCancelled(f"{what} exige confirmação explícita")

    def _audit(self, action: str, res: UdsResult, **kw: Any) -> None:
        audit(f"UDS_{action}", perfil=self.state.profile, resultado=res.status_text,
              request=res.request.hex().upper(), **kw)

    # ------------------------------------------------------------------ serviços
    def change_session(self, session: int) -> UdsResult:
        return self._record(self._require().change_session(session))

    def ecu_reset(self, reset_type: int, confirmed: bool = False) -> UdsResult:
        self._confirm(confirmed, "ECU Reset (0x11)")
        res = self._record(self._require().ecu_reset(reset_type))
        self._audit("ECU_RESET", res, tipo=hex(reset_type))
        return res

    def read_did(self, did: int) -> UdsResult:
        return self._record(self._require().read_did(did))

    def read_dids(self, dids: list[int], cancel: threading.Event | None = None) -> list[UdsResult]:
        out = []
        for d in dids:
            if cancel is not None and cancel.is_set():
                break
            out.append(self.read_did(d))
        return out

    def write_did(self, did: int, data: bytes, confirmed: bool = False) -> UdsResult:
        self._confirm(confirmed, "Write DID (0x2E)")
        res = self._record(self._require().write_did(did, data))
        self._audit("WRITE_DID", res, did=f"{did:04X}", dados=data.hex().upper())
        return res

    def request_seed(self, level: int) -> UdsResult:
        return self._record(self._require().request_seed(level))

    def send_key(self, level: int, key: bytes) -> UdsResult:
        return self._record(self._require().send_key(level, key))

    def unlock(self, level: int) -> list[UdsResult]:
        seed, key = self._require().unlock(level, self.security_provider)
        out = [self._record(seed)]
        if key is not None:
            out.append(self._record(key))
        return out

    def read_dtc_count(self, mask: int) -> UdsResult:
        return self._record(self._require().read_dtc_count(mask))

    def read_dtcs(self, mask: int) -> UdsResult:
        return self._record(self._require().read_dtc_by_status(mask))

    def read_dtc_snapshot(self, dtc: int, record: int = 0xFF) -> UdsResult:
        return self._record(self._require().read_dtc_snapshot(dtc, record))

    def read_dtc_extended(self, dtc: int, record: int = 0xFF) -> UdsResult:
        return self._record(self._require().read_dtc_extended(dtc, record))

    def clear_dtc(self, group: int = 0xFFFFFF, confirmed: bool = False) -> UdsResult:
        self._confirm(confirmed, "Clear DTC (0x14)")
        res = self._record(self._require().clear_dtc(group))
        self._audit("CLEAR_DTC", res, grupo=f"{group:06X}")
        return res

    def routine_control(self, routine_id: int, control_type: int, data: bytes = b"",
                        confirmed: bool = False) -> UdsResult:
        self._confirm(confirmed, "Routine Control (0x31)")
        res = self._record(self._require().routine_control(routine_id, control_type, data))
        self._audit("ROUTINE", res, rotina=f"{routine_id:04X}", tipo=control_type)
        return res

    def tester_present(self, suppress: bool = False, functional: bool = False) -> UdsResult:
        return self._record(self._require().tester_present(suppress, functional))

    def raw_request(self, payload: bytes, functional: bool = False, confirmed: bool = False) -> UdsResult:
        if payload and payload[0] in CRITICAL_SERVICES:
            self._confirm(confirmed, f"Serviço crítico 0x{payload[0]:02X}")
        res = self._record(self._require().raw_request(payload, functional))
        if payload and payload[0] in CRITICAL_SERVICES:
            self._audit("RAW", res)
        return res

    # ------------------------------------------------------------------ TesterPresent
    def start_tester_present(self, cfg: TesterPresentConfig | None = None) -> None:
        self._require()
        self.stop_tester_present()
        if cfg is not None:
            self.tester_present_cfg = cfg
        self._tp_stop.clear()
        self._tp_thread = threading.Thread(target=self._tp_loop, name="uds-tester-present", daemon=True)
        self._tp_thread.start()
        self.state.tester_present = True
        self._publish()

    def stop_tester_present(self) -> None:
        self._tp_stop.set()
        if self._tp_thread is not None and self._tp_thread is not threading.current_thread():
            self._tp_thread.join(2.0)
        self._tp_thread = None
        if self.state.tester_present:
            self.state.tester_present = False
            self._publish()

    def _tp_loop(self) -> None:
        cfg = self.tester_present_cfg
        failures = 0
        while not self._tp_stop.wait(cfg.interval_s):
            client = self.client
            if client is None:
                break
            res = client.tester_present(cfg.suppress, cfg.functional)
            if not res.positive:
                failures += 1
                self._record(res)
                if failures >= 3:
                    self.events.notify("TesterPresent interrompido após 3 falhas consecutivas",
                                       Severity.WARNING, "UDS")
                    break
            else:
                failures = 0
        self.state.tester_present = False
        self._publish()

    def _publish(self) -> None:
        s = self.state
        detail = f"{s.profile} · sessão 0x{s.session:02X}" if s.connected else ""
        if s.tester_present:
            detail += " · TesterPresent"
        self.events.publish(ModuleStatusChanged(module="uds", active=s.connected, detail=detail))

    def run(self, fn: Callable[[], Any]) -> Any:
        return fn()
