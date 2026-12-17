# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Utilitários de teste: barramento virtual ligado a um BusDispatcher."""

import itertools
import time

import can

from canbus_studio.core.dispatcher import BusDispatcher
from canbus_studio.core.message import CANMessage

_counter = itertools.count()


class VirtualRig:
    def __init__(self, fd: bool = False, channel: str | None = None):
        self.channel = channel or f"test_{next(_counter)}_{time.time_ns()}"
        self.bus = can.Bus(interface="virtual", channel=self.channel,
                           protocol=can.CanProtocol.CAN_FD if fd else can.CanProtocol.CAN_20)
        self.dispatcher = BusDispatcher()
        self.dispatcher.channel_label = self.channel
        self.notifier = can.Notifier(self.bus, [self.dispatcher], timeout=0.01)

    def send(self, msg: CANMessage) -> None:
        msg.timestamp = time.time()
        msg.is_rx = False
        self.bus.send(msg.to_python_can())
        self.dispatcher.dispatch(msg)

    def close(self):
        self.notifier.stop()
        self.bus.shutdown()
