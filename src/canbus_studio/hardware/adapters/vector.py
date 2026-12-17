# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Vector (vxlapi64.dll)."""

from __future__ import annotations

from typing import Any

from canbus_studio.core.capabilities import CANCapabilities, CapabilityState
from canbus_studio.core.configuration import CANConfiguration
from canbus_studio.hardware.adapters.base import HardwareAdapter


class VectorAdapter(HardwareAdapter):
    key = "vector"
    display_name = "Vector"
    manufacturer = "Vector Informatik"
    backend = "vector"
    required_dlls = ("vxlapi64.dll",)
    driver_hint = ("Instale a 'Vector XL Driver Library' e o driver do dispositivo "
                   "(vector.com → Download Center → XL Driver Library).")
    default_channels = ("0", "1", "2", "3")
    supports_fd = None
    supports_listen_only = True

    def _refine_capabilities(self, caps: CANCapabilities) -> CANCapabilities:
        caps.hardware_filtering = CapabilityState.SUPPORTED
        caps.error_frames = CapabilityState.SUPPORTED
        caps.remote_frames = CapabilityState.SUPPORTED
        caps.bit_timing = CapabilityState.SUPPORTED
        caps.notes.append("Canais são identificados pelo índice global do Vector Hardware Config.")
        return caps

    def _channel_value(self, channel: str) -> Any:
        return int(channel)

    def build_bus_kwargs(self, config: CANConfiguration) -> dict[str, Any]:
        kwargs = super().build_bus_kwargs(config)
        kwargs.setdefault("app_name", None)  # usa índice global de canal
        return kwargs

    def _apply_timing(self, kwargs: dict[str, Any], config: CANConfiguration) -> None:
        t = config.timing
        mapping = {"tseg1": "tseg1_abr", "tseg2": "tseg2_abr", "sjw": "sjw_abr",
                   "data_tseg1": "tseg1_dbr", "data_tseg2": "tseg2_dbr", "data_sjw": "sjw_dbr"}
        for src, dst in mapping.items():
            if getattr(t, src) is not None:
                kwargs[dst] = getattr(t, src)
