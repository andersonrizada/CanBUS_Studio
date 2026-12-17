# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""CANable / candleLight — backends ``candle`` (WinUSB nativo, com FD) e ``gs_usb``."""

from __future__ import annotations

from typing import Any

from canbus_studio.core.capabilities import CANCapabilities, CapabilityState
from canbus_studio.core.configuration import CANConfiguration
from canbus_studio.hardware.adapters.base import ChannelInfo, HardwareAdapter
from canbus_studio.hardware.driver_checker import DriverStatus, libusb_status

WINUSB_HINT = ("O dispositivo deve usar o driver WinUSB. No Windows 10/11 o firmware candleLight "
               "costuma instalar automaticamente; caso contrário use o Zadig (zadig.akeo.ie) e "
               "selecione 'WinUSB'.")


class CandleAdapter(HardwareAdapter):
    key = "candle"
    display_name = "CANable / candleLight (candle)"
    manufacturer = "CANable / candleLight"
    backend = "candle"
    driver_hint = WINUSB_HINT
    default_channels = ("0",)
    supports_fd = None  # candleLight FD / CANable 2.0 com firmware FD
    supports_listen_only = True

    def _refine_capabilities(self, caps: CANCapabilities) -> CANCapabilities:
        caps.hardware_filtering = CapabilityState.UNSUPPORTED
        caps.error_frames = CapabilityState.SUPPORTED
        caps.remote_frames = CapabilityState.SUPPORTED
        caps.bit_timing = CapabilityState.SUPPORTED
        caps.notes.append("Filtros aplicados pelo driver python-can (software).")
        return caps

    def _channel_value(self, channel: str) -> Any:
        return int(channel) if channel.isdigit() else channel

    def build_bus_kwargs(self, config: CANConfiguration) -> dict[str, Any]:
        kwargs = super().build_bus_kwargs(config)
        kwargs.pop("receive_own_messages", None)
        t = config.timing
        if t.sample_point:
            kwargs["sample_point"] = t.sample_point
        if t.data_sample_point:
            kwargs["data_sample_point"] = t.data_sample_point
        return kwargs


class GsUsbAdapter(HardwareAdapter):
    key = "gs_usb"
    display_name = "CANable / candleLight (gs_usb)"
    manufacturer = "CANable / candleLight"
    backend = "gs_usb"
    driver_hint = WINUSB_HINT
    default_channels = ("0",)
    supports_fd = False
    supports_listen_only = False

    def _refine_capabilities(self, caps: CANCapabilities) -> CANCapabilities:
        caps.hardware_filtering = CapabilityState.UNSUPPORTED
        caps.error_frames = CapabilityState.UNKNOWN
        caps.remote_frames = CapabilityState.SUPPORTED
        caps.bit_timing = CapabilityState.UNSUPPORTED
        caps.notes.append("Backend libusb (libusb-1.0.dll embutida). Para CAN FD use o backend 'candle'.")
        return caps

    def driver_status(self) -> DriverStatus:
        st = libusb_status()
        st.hint = st.hint or WINUSB_HINT
        return st

    def _detect(self) -> list[ChannelInfo]:
        from gs_usb.gs_usb import GsUsb

        out = []
        for i, dev in enumerate(GsUsb.scan()):
            label = f"{i} — bus {dev.bus} addr {dev.address}"
            out.append(ChannelInfo(str(i), label, {"bus": dev.bus, "address": dev.address}))
        return out

    def build_bus_kwargs(self, config: CANConfiguration) -> dict[str, Any]:
        kwargs = {
            "interface": "gs_usb",
            "channel": int(config.channel) if config.channel.isdigit() else config.channel,
            "bitrate": config.bitrate,
        }
        if config.channel.isdigit():
            kwargs["index"] = int(config.channel)
        kwargs.update(config.extra)
        return kwargs
