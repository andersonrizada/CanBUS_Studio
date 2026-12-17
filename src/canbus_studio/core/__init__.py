# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Núcleo CAN agnóstico: zero dependência de Qt ou de bibliotecas automotivas."""

from canbus_studio.core.capabilities import CANCapabilities, CapabilityState
from canbus_studio.core.configuration import CANConfiguration, Protocol
from canbus_studio.core.dispatcher import BoundedQueue, BusDispatcher, Subscription
from canbus_studio.core.events import ConnectionState, EventBus
from canbus_studio.core.exceptions import CanStudioError, ValidationError
from canbus_studio.core.filters import FilterKind, FilterMode, FilterRule, FilterSet
from canbus_studio.core.message import CANMessage, Direction, FrameType

__all__ = [
    "BoundedQueue",
    "BusDispatcher",
    "CANCapabilities",
    "CANConfiguration",
    "CANMessage",
    "CanStudioError",
    "CapabilityState",
    "ConnectionState",
    "Direction",
    "EventBus",
    "FilterKind",
    "FilterMode",
    "FilterRule",
    "FilterSet",
    "FrameType",
    "Protocol",
    "Subscription",
    "ValidationError",
]
