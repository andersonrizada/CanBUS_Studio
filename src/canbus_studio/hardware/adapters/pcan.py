# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""PEAK PCAN (PCANBasic.dll)."""

from __future__ import annotations

from typing import Any

from canbus_studio.core.capabilities import CANCapabilities, CapabilityState
from canbus_studio.core.configuration import CANConfiguration
from canbus_studio.hardware.adapters.base import HardwareAdapter

PCAN_FD_CLOCK = 80_000_000


class PcanAdapter(HardwareAdapter):
    key = "pcan"
    display_name = "PEAK PCAN"
    manufacturer = "PEAK-System"
    backend = "pcan"
    required_dlls = ("PCANBasic.dll",)
    driver_hint = ("Instale o driver PEAK-System e a PCAN-Basic API (peak-system.com → Downloads). "
                   "A PCANBasic.dll é instalada em C:\\Windows\\System32.")
    default_channels = tuple(f"PCAN_USBBUS{i}" for i in range(1, 9))
    supports_fd = None  # depende do modelo (PCAN-USB FD / PCAN-USB Pro FD)
    supports_listen_only = True

    def _refine_capabilities(self, caps: CANCapabilities) -> CANCapabilities:
        caps.hardware_filtering = CapabilityState.SUPPORTED
        caps.error_frames = CapabilityState.SUPPORTED
        caps.remote_frames = CapabilityState.SUPPORTED
        caps.bit_timing = CapabilityState.SUPPORTED
        caps.data_bitrate_range = (1_000_000, 10_000_000)
        caps.notes.append("CAN FD disponível apenas em modelos 'FD' (ex.: PCAN-USB FD).")
        return caps

    def _apply_listen_only(self, kwargs: dict[str, Any], config: CANConfiguration) -> None:
        if config.listen_only:
            import can

            kwargs["state"] = can.BusState.PASSIVE

    def build_bus_kwargs(self, config: CANConfiguration) -> dict[str, Any]:
        kwargs = super().build_bus_kwargs(config)
        if config.is_fd:
            import can

            t = config.timing
            kwargs.pop("fd", None)
            kwargs.pop("data_bitrate", None)
            kwargs.pop("bitrate", None)
            kwargs["timing"] = can.BitTimingFd.from_sample_point(
                f_clock=PCAN_FD_CLOCK,
                nom_bitrate=config.bitrate,
                nom_sample_point=t.sample_point or 80.0,
                data_bitrate=config.data_bitrate,
                data_sample_point=t.data_sample_point or 80.0,
            )
        return kwargs
