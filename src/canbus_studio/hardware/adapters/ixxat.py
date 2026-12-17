# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""HMS IXXAT VCI v4 (vcinpl2.dll)."""

from __future__ import annotations

from typing import Any

from canbus_studio.core.capabilities import CANCapabilities, CapabilityState
from canbus_studio.core.configuration import CANConfiguration
from canbus_studio.hardware.adapters.base import HardwareAdapter


class IxxatAdapter(HardwareAdapter):
    key = "ixxat"
    display_name = "IXXAT"
    manufacturer = "HMS Networks (IXXAT)"
    backend = "ixxat"
    required_dlls = ("vcinpl2.dll|vcinpl.dll",)
    driver_hint = "Instale o 'HMS/IXXAT VCI v4 Driver' (hms-networks.com → Support → Downloads)."
    default_channels = ("0", "1")
    supports_fd = None
    supports_listen_only = False

    def _refine_capabilities(self, caps: CANCapabilities) -> CANCapabilities:
        caps.hardware_filtering = CapabilityState.SUPPORTED
        caps.error_frames = CapabilityState.SUPPORTED
        caps.remote_frames = CapabilityState.SUPPORTED
        caps.bit_timing = CapabilityState.SUPPORTED
        caps.listen_only = CapabilityState.UNKNOWN
        caps.notes.append("Listen-Only não é exposto pelo backend python-can para IXXAT.")
        return caps

    def _channel_value(self, channel: str) -> Any:
        return int(channel)

    def _apply_timing(self, kwargs: dict[str, Any], config: CANConfiguration) -> None:
        t = config.timing
        mapping = {"tseg1": "tseg1_abr", "tseg2": "tseg2_abr", "sjw": "sjw_abr",
                   "data_tseg1": "tseg1_dbr", "data_tseg2": "tseg2_dbr", "data_sjw": "sjw_dbr"}
        for src, dst in mapping.items():
            if getattr(t, src) is not None:
                kwargs[dst] = getattr(t, src)
