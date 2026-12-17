# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Virtual CAN (python-can ``virtual`` / ``udp_multicast``) + gerador de tráfego simulado.

O :class:`TrafficSimulator` abre um segundo nó no mesmo canal virtual e transmite
mensagens compatíveis com o DBC de exemplo (``resources/dbc/canbus_studio_demo.dbc``),
incluindo frames CAN FD de 64 bytes, IDs estendidos e um sinal multiplexado. A
codificação é feita aqui sem depender de ``cantools`` (o hardware não conhece DBC).
"""

from __future__ import annotations

import logging
import math
import random
import threading
import time
from typing import Any

from canbus_studio.core.capabilities import CANCapabilities, CapabilityState
from canbus_studio.core.configuration import CANConfiguration
from canbus_studio.hardware.adapters.base import ChannelInfo, HardwareAdapter

log = logging.getLogger(__name__)


class VirtualAdapter(HardwareAdapter):
    key = "virtual"
    display_name = "Virtual CAN"
    manufacturer = "CANBUS Studio"
    backend = "virtual"
    default_channels = ("vcan0", "vcan1", "vcan2", "vcan3")
    is_physical = False
    supports_fd = True
    supports_listen_only = True

    def _refine_capabilities(self, caps: CANCapabilities) -> CANCapabilities:
        caps.model = "Barramento virtual em memória"
        caps.channel_count = len(self.default_channels)
        caps.hardware_filtering = CapabilityState.UNSUPPORTED
        caps.error_frames = CapabilityState.SUPPORTED
        caps.remote_frames = CapabilityState.SUPPORTED
        caps.bit_timing = CapabilityState.UNSUPPORTED
        caps.channel_discovery = CapabilityState.SUPPORTED
        caps.nominal_bitrate_range = (10_000, 1_000_000)
        caps.data_bitrate_range = (1_000_000, 8_000_000)
        caps.notes += [
            "Modo Listen-Only, se ativado no perfil, é emulado pelo CANBUS Studio (bloqueia transmissões).",
            "Bitrates são apenas informativos (usados para estimar o bus load).",
        ]
        return caps

    def _detect(self) -> list[ChannelInfo]:
        return [ChannelInfo(ch, f"{ch} — Virtual") for ch in self.default_channels]

    def build_bus_kwargs(self, config: CANConfiguration) -> dict[str, Any]:
        import can

        return {
            "interface": "virtual",
            "channel": config.channel,
            "receive_own_messages": config.receive_own_messages,
            "protocol": can.CanProtocol.CAN_FD if config.is_fd else can.CanProtocol.CAN_20,
            "rx_queue_size": 200_000,
        }


class UdpMulticastAdapter(HardwareAdapter):
    key = "udp_multicast"
    display_name = "Virtual CAN em rede (UDP multicast)"
    manufacturer = "CANBUS Studio"
    backend = "udp_multicast"
    default_channels = ("ff15:7079:7468:6f6e:6465:6d6f:6d63:6173", "239.74.163.2")
    is_physical = False
    supports_fd = True
    supports_listen_only = False

    def _refine_capabilities(self, caps: CANCapabilities) -> CANCapabilities:
        caps.model = "Barramento virtual entre processos/máquinas"
        caps.hardware_filtering = CapabilityState.UNSUPPORTED
        caps.error_frames = CapabilityState.UNSUPPORTED
        caps.remote_frames = CapabilityState.SUPPORTED
        caps.bit_timing = CapabilityState.UNSUPPORTED
        caps.notes.append("Requer rede com suporte a multicast; pode ser bloqueado pelo firewall.")
        return caps

    def build_bus_kwargs(self, config: CANConfiguration) -> dict[str, Any]:
        return {
            "interface": "udp_multicast",
            "channel": config.channel,
            "fd": config.is_fd,
            "receive_own_messages": config.receive_own_messages,
        }


# ============================================================================ simulador
def pack_le(buf: bytearray, start: int, length: int, raw: int) -> None:
    """Grava ``raw`` (inteiro) em ``buf`` no layout Intel (little-endian) do DBC."""
    raw &= (1 << length) - 1
    for i in range(length):
        bit = start + i
        if raw >> i & 1:
            buf[bit // 8] |= 1 << (bit % 8)
        else:
            buf[bit // 8] &= ~(1 << (bit % 8)) & 0xFF


def phys(value: float, factor: float, offset: float = 0.0) -> int:
    return int(round((value - offset) / factor))


class TrafficSimulator:
    """Gerador de tráfego simulado de um veículo de demonstração."""

    def __init__(self, channel: str = "vcan0", fd: bool = True, extra_load_hz: int = 0,
                 error_frames: bool = False) -> None:
        self.channel = channel
        self.fd = fd
        self.extra_load_hz = extra_load_hz
        self.error_frames = error_frames
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._bus = None
        self.sent = 0
        self._t0 = 0.0
        self._counter = 0

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        import can

        self._bus = can.Bus(
            interface="virtual", channel=self.channel,
            protocol=can.CanProtocol.CAN_FD if self.fd else can.CanProtocol.CAN_20,
        )
        self._stop.clear()
        self._t0 = time.perf_counter()
        self._thread = threading.Thread(target=self._run, name="traffic-sim", daemon=True)
        self._thread.start()
        log.info("Simulador de tráfego iniciado em %s (FD=%s, carga extra=%d Hz)",
                 self.channel, self.fd, self.extra_load_hz)

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(2.0)
        self._thread = None
        if self._bus is not None:
            self._bus.shutdown()
            self._bus = None

    # ------------------------------------------------------------------ cenário
    def _schedule(self) -> list[tuple[float, Any]]:
        sched: list[tuple[float, Any]] = [
            (0.010, self._engine),
            (0.020, self._dynamics),
            (0.050, self._transmission),
            (0.100, self._body),
            (0.200, self._mux),
        ]
        if self.fd:
            sched.append((0.100, self._battery_fd))
        return sched

    def _run(self) -> None:
        import can

        sched = self._schedule()
        next_due = [time.perf_counter() + i * 0.001 for i in range(len(sched))]
        extra_period = 1.0 / self.extra_load_hz if self.extra_load_hz > 0 else None
        extra_next = time.perf_counter()
        err_next = time.perf_counter() + 5.0
        rng = random.Random(1234)
        while not self._stop.is_set():
            now = time.perf_counter()
            t = now - self._t0
            for i, (period, fn) in enumerate(sched):
                if now >= next_due[i]:
                    next_due[i] += period
                    if next_due[i] < now:  # recupera atrasos sem rajadas
                        next_due[i] = now + period
                    self._send(fn(t))
            if extra_period is not None:
                burst = 0
                while extra_next <= now and burst < 500:
                    extra_next += extra_period
                    burst += 1
                    cid = 0x600 + rng.randrange(0x100)
                    self._send(can.Message(arbitration_id=cid, is_extended_id=False,
                                           data=rng.randbytes(8)))
                if extra_next < now - 1.0:
                    extra_next = now
            if self.error_frames and now >= err_next:
                err_next = now + 5.0
                self._send(can.Message(is_error_frame=True, arbitration_id=0x20000080, dlc=8,
                                       data=bytes(8)))
            wake = min(next_due)
            if extra_period is not None:
                wake = min(wake, extra_next)
            self._stop.wait(max(0.0, min(wake - time.perf_counter(), 0.005)))

    def _send(self, msg: Any) -> None:
        if self._bus is None:
            return
        try:
            self._bus.send(msg)
            self.sent += 1
        except Exception:  # pragma: no cover
            log.exception("Falha ao enviar frame simulado")

    # ------------------------------------------------------------------ mensagens
    def _engine(self, t: float):
        import can

        self._counter = (self._counter + 1) & 0xF
        rpm = 850 + 2600 * (0.5 + 0.5 * math.sin(t * 0.4)) + 80 * math.sin(t * 7)
        throttle = max(0.0, min(100.0, 50 + 45 * math.sin(t * 0.4)))
        coolant = min(105.0, 20 + t * 0.8)
        buf = bytearray(8)
        pack_le(buf, 0, 16, phys(rpm, 0.25))
        pack_le(buf, 16, 8, phys(coolant, 1, -40))
        pack_le(buf, 24, 8, phys(throttle, 0.4))
        pack_le(buf, 32, 8, phys(throttle * 0.9, 0.4))
        pack_le(buf, 40, 8, phys(200 + rpm / 20, 4))
        pack_le(buf, 48, 2, 2)  # Running
        pack_le(buf, 52, 4, self._counter)
        return can.Message(arbitration_id=0x100, data=buf, is_extended_id=False)

    def _dynamics(self, t: float):
        import can

        speed = max(0.0, 60 + 55 * math.sin(t * 0.15))
        accel = 0.15 * 55 * math.cos(t * 0.15) / 3.6
        yaw = 8 * math.sin(t * 0.6)
        buf = bytearray(8)
        pack_le(buf, 0, 16, phys(speed, 0.01))
        pack_le(buf, 16, 16, phys(accel, 0.001))
        pack_le(buf, 32, 16, phys(yaw, 0.01))
        pack_le(buf, 48, 1, 1 if accel < -1.5 else 0)
        return can.Message(arbitration_id=0x200, data=buf, is_extended_id=False)

    def _transmission(self, t: float):
        import can

        speed = max(0.0, 60 + 55 * math.sin(t * 0.15))
        gear = 1 + min(5, int(speed / 22))
        buf = bytearray(4)
        pack_le(buf, 0, 4, 3)  # D
        pack_le(buf, 4, 4, gear)
        pack_le(buf, 8, 8, phys(min(95.0, 25 + t * 0.5), 1, -40))
        return can.Message(arbitration_id=0x300, data=buf, is_extended_id=False)

    def _body(self, t: float):
        import can

        buf = bytearray(8)
        pack_le(buf, 0, 1, int(t % 20 < 2))
        pack_le(buf, 1, 1, 0)
        pack_le(buf, 2, 2, 1 if (t % 30) < 15 else 2)
        pack_le(buf, 8, 16, phys(13.8 + 0.3 * math.sin(t * 0.2), 0.001))
        pack_le(buf, 24, 16, phys(24.5 + 2 * math.sin(t * 0.01), 0.1))
        return can.Message(arbitration_id=0x18FEF100, data=buf, is_extended_id=True)

    def _mux(self, t: float):
        import can

        sel = int(t * 5) % 2
        buf = bytearray(8)
        pack_le(buf, 0, 8, sel)
        if sel == 0:
            pack_le(buf, 8, 16, phys(1000 + 500 * math.sin(t), 0.1))
        else:
            pack_le(buf, 8, 16, phys(50 + 10 * math.cos(t), 0.01))
        return can.Message(arbitration_id=0x500, data=buf, is_extended_id=False)

    def _battery_fd(self, t: float):
        import can

        buf = bytearray(64)
        soc = 80 - (t / 60.0) % 60
        current = 40 * math.sin(t * 0.3)
        pack_le(buf, 0, 16, phys(396.0 + current * 0.05, 0.1))
        pack_le(buf, 16, 16, phys(current, 0.1))
        pack_le(buf, 32, 8, phys(soc, 0.5))
        for i in range(16):
            cell = 3.70 + 0.02 * math.sin(t * 0.2 + i)
            pack_le(buf, 40 + 16 * i, 16, phys(cell, 0.001))
        return can.Message(arbitration_id=0x400, data=buf, is_extended_id=False, is_fd=True,
                           bitrate_switch=True)
