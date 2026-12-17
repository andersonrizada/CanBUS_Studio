# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""CANalyst-II (canalystii + libusb)."""

from __future__ import annotations

from typing import Any

from canbus_studio.core.capabilities import CANCapabilities, CapabilityState
from canbus_studio.core.configuration import CANConfiguration
from canbus_studio.core.exceptions import ConfigurationError
from canbus_studio.hardware.adapters.base import HardwareAdapter
from canbus_studio.hardware.driver_checker import DriverStatus, libusb_status


class CanalystAdapter(HardwareAdapter):
    key = "canalystii"
    display_name = "CANalyst-II"
    manufacturer = "Chuangxin / CANalyst"
    backend = "canalystii"
    driver_hint = "Associe o dispositivo ao driver WinUSB com o Zadig (zadig.akeo.ie)."
    default_channels = ("0", "1", "0,1")
    supports_fd = False
    supports_listen_only = False

    def _refine_capabilities(self, caps: CANCapabilities) -> CANCapabilities:
        caps.channel_count = 2
        caps.hardware_filtering = CapabilityState.UNSUPPORTED
        caps.error_frames = CapabilityState.UNSUPPORTED
        caps.remote_frames = CapabilityState.SUPPORTED
        caps.bit_timing = CapabilityState.SUPPORTED
        return caps

    def driver_status(self) -> DriverStatus:
        st = libusb_status()
        st.hint = st.hint or self.driver_hint
        return st

    def _channel_value(self, channel: str) -> Any:
        parts = [int(p) for p in channel.replace(" ", "").split(",") if p != ""]
        return parts[0] if len(parts) == 1 else parts

    def validate(self, config: CANConfiguration) -> None:
        super().validate(config)
        try:
            self._channel_value(config.channel)
        except ValueError as exc:
            raise ConfigurationError("Canal inválido para CANalyst-II", hint="Use 0, 1 ou 0,1.") from exc

    def build_bus_kwargs(self, config: CANConfiguration) -> dict[str, Any]:
        kwargs = super().build_bus_kwargs(config)
        kwargs.pop("receive_own_messages", None)
        device = config.extra.get("device")
        if device is not None:
            kwargs["device"] = int(device)
        return kwargs
