# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
from canbus_studio.hardware.adapters.base import ChannelInfo, HardwareAdapter
from canbus_studio.hardware.adapters.canalyst import CanalystAdapter
from canbus_studio.hardware.adapters.candlelight import CandleAdapter, GsUsbAdapter
from canbus_studio.hardware.adapters.ixxat import IxxatAdapter
from canbus_studio.hardware.adapters.kvaser import KvaserAdapter
from canbus_studio.hardware.adapters.pcan import PcanAdapter
from canbus_studio.hardware.adapters.slcan import SlcanAdapter
from canbus_studio.hardware.adapters.vector import VectorAdapter
from canbus_studio.hardware.adapters.virtual import (
    TrafficSimulator,
    UdpMulticastAdapter,
    VirtualAdapter,
)

ALL_ADAPTERS: tuple[type[HardwareAdapter], ...] = (
    VirtualAdapter,
    PcanAdapter,
    KvaserAdapter,
    VectorAdapter,
    IxxatAdapter,
    CandleAdapter,
    GsUsbAdapter,
    CanalystAdapter,
    SlcanAdapter,
    UdpMulticastAdapter,
)

__all__ = ["ALL_ADAPTERS", "ChannelInfo", "HardwareAdapter", "TrafficSimulator"]
