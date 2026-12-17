# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Kvaser (canlib32.dll)."""

from __future__ import annotations

from typing import Any

from canbus_studio.core.capabilities import CANCapabilities, CapabilityState
from canbus_studio.core.configuration import CANConfiguration
from canbus_studio.hardware.adapters.base import HardwareAdapter


class KvaserAdapter(HardwareAdapter):
    key = "kvaser"
    display_name = "Kvaser"
    manufacturer = "Kvaser"
    backend = "kvaser"
    required_dlls = ("canlib32.dll",)
    driver_hint = "Instale os 'Kvaser Drivers for Windows' (kvaser.com → Downloads)."
    default_channels = ("0", "1", "2", "3")
    supports_fd = None
    supports_listen_only = True

    def _refine_capabilities(self, caps: CANCapabilities) -> CANCapabilities:
        caps.hardware_filtering = CapabilityState.SUPPORTED
        caps.error_frames = CapabilityState.SUPPORTED
        caps.remote_frames = CapabilityState.SUPPORTED
        caps.native_bus_load = CapabilityState.SUPPORTED
        caps.bit_timing = CapabilityState.SUPPORTED
        caps.notes.append("CAN FD disponível em modelos FD (ex.: Leaf Pro HS v2, U100).")
        return caps

    def _channel_value(self, channel: str) -> Any:
        return int(channel)

    def _apply_listen_only(self, kwargs: dict[str, Any], config: CANConfiguration) -> None:
        if config.listen_only:
            kwargs["driver_mode"] = False  # DRIVER_MODE_SILENT

    def _apply_timing(self, kwargs: dict[str, Any], config: CANConfiguration) -> None:
        t = config.timing
        for src, dst in (("tseg1", "tseg1"), ("tseg2", "tseg2"), ("sjw", "sjw")):
            if getattr(t, src) is not None:
                kwargs[dst] = getattr(t, src)
