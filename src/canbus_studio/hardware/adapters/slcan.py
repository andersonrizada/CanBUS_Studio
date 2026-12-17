# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""SLCAN (LAWICEL / USB-Serial) via pyserial."""

from __future__ import annotations

from typing import Any

from canbus_studio.core.capabilities import CANCapabilities, CapabilityState
from canbus_studio.core.configuration import CANConfiguration
from canbus_studio.core.exceptions import ConfigurationError
from canbus_studio.hardware.adapters.base import ChannelInfo, HardwareAdapter

SLCAN_BITRATES = (10_000, 20_000, 50_000, 100_000, 125_000, 250_000, 500_000, 750_000, 1_000_000)


class SlcanAdapter(HardwareAdapter):
    key = "slcan"
    display_name = "SLCAN (LAWICEL / USB-Serial)"
    manufacturer = "LAWICEL / genérico"
    backend = "slcan"
    driver_hint = "Instale o driver USB-Serial do adaptador (ex.: CH340, FTDI, CDC-ACM nativo)."
    default_channels = ("COM3",)
    supports_fd = False
    supports_listen_only = True

    def _refine_capabilities(self, caps: CANCapabilities) -> CANCapabilities:
        caps.hardware_filtering = CapabilityState.UNSUPPORTED
        caps.error_frames = CapabilityState.UNSUPPORTED
        caps.remote_frames = CapabilityState.SUPPORTED
        caps.bit_timing = CapabilityState.UNSUPPORTED
        caps.notes.append("Bitrates padrão LAWICEL: 10k, 20k, 50k, 100k, 125k, 250k, 500k, 750k, 1M.")
        return caps

    def _detect(self) -> list[ChannelInfo]:
        from serial.tools import list_ports

        out = []
        for p in sorted(list_ports.comports(), key=lambda p: p.device):
            desc = p.description or ""
            out.append(ChannelInfo(p.device, f"{p.device} — {desc}",
                                   {"vid": p.vid, "pid": p.pid, "serial_number": p.serial_number}))
        return out

    def _has_detection(self) -> bool:
        return True

    def validate(self, config: CANConfiguration) -> None:
        super().validate(config)
        if config.bitrate not in SLCAN_BITRATES:
            raise ConfigurationError(
                f"Bitrate {config.bitrate} não suportado pelo protocolo SLCAN",
                hint="Escolha um dos bitrates padrão LAWICEL (ex.: 500 kbit/s).",
            )

    def build_bus_kwargs(self, config: CANConfiguration) -> dict[str, Any]:
        kwargs = super().build_bus_kwargs(config)
        kwargs.pop("receive_own_messages", None)
        kwargs.setdefault("tty_baudrate", int(config.extra.get("tty_baudrate", 115200)))
        return kwargs
