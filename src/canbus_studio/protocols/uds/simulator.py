# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""ECU UDS simulada sobre Virtual CAN (para demonstração, desenvolvimento e testes).

Responde em 0x7E8 a requisições físicas em 0x7E0 e funcionais em 0x7DF, com
sessões, Security Access (algoritmo :func:`demo_key`), DIDs, DTCs, rotinas e
TesterPresent (S3 = 5 s).
"""

from __future__ import annotations

import logging
import os
import threading
import time

from canbus_studio.protocols.uds.security_provider import demo_key

log = logging.getLogger(__name__)

S3_TIMEOUT = 5.0


class EcuSimulator:
    def __init__(self, channel: str = "vcan0", fd: bool = False, rx_id: int = 0x7E0,
                 tx_id: int = 0x7E8, functional_id: int = 0x7DF) -> None:
        self.channel = channel
        self.fd = fd
        self.rx_id = rx_id
        self.tx_id = tx_id
        self.functional_id = functional_id
        self._bus = None
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._layers: list = []
        self._lock = threading.Lock()
        self.requests = 0
        self._cv = threading.Condition()
        self._queues: dict[int, list] = {}
        self.reset_state()

    # ------------------------------------------------------------------ estado
    def reset_state(self) -> None:
        self.session = 0x01
        self.unlocked = False
        self._seed: bytes | None = None
        self._failed_attempts = 0
        self._last_activity = time.monotonic()
        self.dids: dict[int, bytes] = {
            0xF180: b"BOOT-1.0.0",
            0xF186: bytes([0x01]),
            0xF187: b"CBS-ECM-0001",
            0xF189: b"SW-1.0.0",
            0xF18A: b"CANBUS Studio",
            0xF18C: b"SN20260001",
            0xF190: b"9BWZZZ377VT004251",
            0xF191: b"HW-ECM-A1",
            0xF195: b"1.0.0-sim",
            0xF197: b"ECM-SIM 2.0 TSI",
            0xF198: b"WS000000",
            0x0100: (92 + 40).to_bytes(2, "big"),  # temperatura (raw)
            0x0101: (13800).to_bytes(2, "big"),  # tensão em mV
            0x0200: bytes(range(32)),  # DID longo (multi-frame)
        }
        self.writable = {0xF198, 0x0200}
        self.dtcs: dict[int, int] = {
            0x030100: 0x2F,  # P0301 — misfire cilindro 1
            0x011A00: 0x24,  # P011A
            0x403500: 0x09,  # C0035
            0xC10000: 0x28,  # U0100 — perda de comunicação com ECM
            0x923400: 0x0C,  # B1234
        }
        self.routine_running = False

    # ------------------------------------------------------------------ ciclo de vida
    @property
    def running(self) -> bool:
        return any(t.is_alive() for t in self._threads)

    def start(self) -> None:
        if self.running:
            return
        import can
        import isotp

        self._bus = can.Bus(interface="virtual", channel=self.channel,
                            protocol=can.CanProtocol.CAN_FD if self.fd else can.CanProtocol.CAN_20)
        params = {"tx_padding": 0x55, "blocksize": 0, "stmin": 0, "can_fd": self.fd,
                  "tx_data_length": 64 if self.fd else 8, "tx_data_min_length": 8,
                  "bitrate_switch": self.fd}
        self._queues = {self.rx_id: [], self.functional_id: []}
        phys = isotp.TransportLayer(rxfn=self._make_rxfn(self.rx_id), txfn=self._txfn,
                                    address=isotp.Address(isotp.AddressingMode.Normal_11bits,
                                                          txid=self.tx_id, rxid=self.rx_id),
                                    params=params)
        func = isotp.TransportLayer(rxfn=self._make_rxfn(self.functional_id), txfn=self._txfn,
                                    address=isotp.Address(isotp.AddressingMode.Normal_11bits,
                                                          txid=self.tx_id, rxid=self.functional_id),
                                    params=params)
        self._layers = [phys, func]
        self._stop.clear()
        for layer in self._layers:
            layer.start()
        self._threads = [
            threading.Thread(target=self._reader, name="ecu-sim-rx", daemon=True),
            threading.Thread(target=self._serve, args=(phys, phys), name="ecu-sim-phys", daemon=True),
            threading.Thread(target=self._serve, args=(func, phys), name="ecu-sim-func", daemon=True),
        ]
        for t in self._threads:
            t.start()
        log.info("ECU simulada ativa em %s (0x%X/0x%X)", self.channel, self.rx_id, self.tx_id)

    def stop(self) -> None:
        self._stop.set()
        with self._cv:
            self._cv.notify_all()
        for layer in self._layers:
            try:
                layer.stop()
            except Exception:
                pass
        for t in self._threads:
            t.join(1.0)
        self._threads = []
        self._layers = []
        if self._bus is not None:
            self._bus.shutdown()
            self._bus = None

    # ------------------------------------------------------------------ transporte
    def _reader(self) -> None:
        import isotp

        while not self._stop.is_set():
            m = self._bus.recv(0.05) if self._bus else None
            if m is None or m.arbitration_id not in self._queues or m.is_error_frame:
                continue
            with self._cv:
                q = self._queues[m.arbitration_id]
                if len(q) < 1000:
                    q.append(isotp.CanMessage(arbitration_id=m.arbitration_id, dlc=m.dlc, data=bytes(m.data),
                                              extended_id=m.is_extended_id, is_fd=m.is_fd,
                                              bitrate_switch=m.bitrate_switch))
                self._cv.notify_all()

    def _make_rxfn(self, can_id: int):
        def rxfn(timeout: float):
            with self._cv:
                q = self._queues[can_id]
                if not q:
                    self._cv.wait(timeout)
                return q.pop(0) if q else None
        return rxfn

    def _txfn(self, msg) -> None:
        import can

        if self._bus is None:
            return
        self._bus.send(can.Message(arbitration_id=msg.arbitration_id, data=bytes(msg.data),
                                   is_extended_id=msg.is_extended_id, is_fd=msg.is_fd,
                                   bitrate_switch=msg.bitrate_switch))

    def _serve(self, layer, responder) -> None:
        """Respostas sempre saem pelo endereçamento físico (FC chega no ID físico)."""
        while not self._stop.is_set():
            if self.session != 0x01 and time.monotonic() - self._last_activity > S3_TIMEOUT:
                with self._lock:
                    self.session, self.unlocked = 0x01, False
                    log.info("ECU simulada: S3 expirou, retornando à sessão Default")
            data = layer.recv(block=True, timeout=0.1)
            if data is None:
                continue
            self.requests += 1
            self._last_activity = time.monotonic()
            with self._lock:
                resp = self.handle(bytes(data))
            if resp is not None:
                responder.send(resp)

    # ------------------------------------------------------------------ serviços
    @staticmethod
    def _nrc(sid: int, code: int) -> bytes:
        return bytes([0x7F, sid, code])

    def handle(self, req: bytes) -> bytes | None:  # noqa: C901
        if not req:
            return None
        sid = req[0]
        sub = req[1] if len(req) > 1 else None
        suppress = sub is not None and sid in (0x10, 0x11, 0x3E, 0x31, 0x19, 0x27) and bool(sub & 0x80)
        subfn = (sub & 0x7F) if sub is not None else None

        def ok(payload: bytes) -> bytes | None:
            return None if suppress else payload

        if sid == 0x10:
            if len(req) != 2:
                return self._nrc(sid, 0x13)
            if subfn not in (0x01, 0x02, 0x03):
                return self._nrc(sid, 0x12)
            self.session = subfn
            self.dids[0xF186] = bytes([subfn])
            if subfn == 0x01:
                self.unlocked = False
            return ok(bytes([0x50, subfn, 0x00, 0x32, 0x01, 0xF4]))
        if sid == 0x11:
            if subfn not in (0x01, 0x02, 0x03):
                return self._nrc(sid, 0x12)
            self.session, self.unlocked = 0x01, False
            return ok(bytes([0x51, subfn]))
        if sid == 0x3E:
            if subfn != 0x00:
                return self._nrc(sid, 0x12)
            return ok(bytes([0x7E, 0x00]))
        if sid == 0x22:
            if len(req) < 3 or (len(req) - 1) % 2:
                return self._nrc(sid, 0x13)
            out = bytearray([0x62])
            for i in range(1, len(req), 2):
                did = int.from_bytes(req[i:i + 2], "big")
                if did not in self.dids:
                    return self._nrc(sid, 0x31)
                out += req[i:i + 2] + self.dids[did]
            return bytes(out)
        if sid == 0x2E:
            if len(req) < 4:
                return self._nrc(sid, 0x13)
            did = int.from_bytes(req[1:3], "big")
            if did not in self.writable:
                return self._nrc(sid, 0x31)
            if self.session == 0x01:
                return self._nrc(sid, 0x7F)
            if not self.unlocked:
                return self._nrc(sid, 0x33)
            self.dids[did] = bytes(req[3:])
            return bytes([0x6E]) + req[1:3]
        if sid == 0x27:
            if self.session == 0x01:
                return self._nrc(sid, 0x7F)
            if subfn is None:
                return self._nrc(sid, 0x13)
            if subfn % 2 == 1:  # requestSeed
                if self.unlocked:
                    return bytes([0x67, subfn]) + bytes(4)
                self._seed = os.urandom(4)
                self._seed_level = subfn
                return bytes([0x67, subfn]) + self._seed
            if self._seed is None or subfn != self._seed_level + 1:
                return self._nrc(sid, 0x24)
            expected = demo_key(self._seed_level, self._seed)
            self._seed = None
            if bytes(req[2:]) != expected:
                self._failed_attempts += 1
                return self._nrc(sid, 0x36 if self._failed_attempts >= 3 else 0x35)
            self._failed_attempts = 0
            self.unlocked = True
            return bytes([0x67, subfn])
        if sid == 0x19:
            return self._read_dtc(req, ok)
        if sid == 0x14:
            if len(req) != 4:
                return self._nrc(sid, 0x13)
            group = int.from_bytes(req[1:4], "big")
            if group == 0xFFFFFF:
                self.dtcs.clear()
            else:
                self.dtcs.pop(group, None)
            return bytes([0x54])
        if sid == 0x31:
            if len(req) < 4:
                return self._nrc(sid, 0x13)
            rid = int.from_bytes(req[2:4], "big")
            if rid not in (0xFF00, 0x0203):
                return self._nrc(sid, 0x31)
            if self.session == 0x01:
                return self._nrc(sid, 0x7F)
            if subfn == 0x01:
                self.routine_running = True
                return ok(bytes([0x71, 0x01]) + req[2:4] + b"\x00")
            if subfn == 0x02:
                self.routine_running = False
                return ok(bytes([0x71, 0x02]) + req[2:4] + b"\x00")
            if subfn == 0x03:
                return ok(bytes([0x71, 0x03]) + req[2:4] + (b"\x01" if self.routine_running else b"\x02"))
            return self._nrc(sid, 0x12)
        return self._nrc(sid, 0x11)

    def _read_dtc(self, req: bytes, ok) -> bytes | None:
        sid = 0x19
        if len(req) < 2:
            return self._nrc(sid, 0x13)
        sub = req[1] & 0x7F
        avail = 0xFF
        if sub in (0x01, 0x02):
            if len(req) != 3:
                return self._nrc(sid, 0x13)
            mask = req[2]
            matching = [(d, s) for d, s in self.dtcs.items() if s & mask]
            if sub == 0x01:
                return ok(bytes([0x59, 0x01, avail, 0x01]) + len(matching).to_bytes(2, "big"))
            out = bytearray([0x59, 0x02, avail])
            for d, s in matching:
                out += d.to_bytes(3, "big") + bytes([s])
            return ok(bytes(out))
        if sub in (0x04, 0x06):
            if len(req) != 6:
                return self._nrc(sid, 0x13)
            dtc = int.from_bytes(req[2:5], "big")
            if dtc not in self.dtcs:
                return self._nrc(sid, 0x31)
            status = self.dtcs[dtc]
            head = bytes([0x59, sub]) + dtc.to_bytes(3, "big") + bytes([status])
            if sub == 0x04:
                # 1 registro, 2 DIDs: rotação (0x0C00) e temperatura (0x0100)
                return ok(head + bytes([0x01, 0x02]) + b"\x0C\x00" + (3120).to_bytes(2, "big")
                          + b"\x01\x00" + (92 + 40).to_bytes(2, "big"))
            return ok(head + bytes([0x01, 0x05, 0x00, 0x12]))  # ocorrências / aging
        return self._nrc(sid, 0x12)
