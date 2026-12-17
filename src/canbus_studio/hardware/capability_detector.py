# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Matriz de capacidades: ficha estática do adaptador refinada com o barramento aberto."""

from __future__ import annotations

import logging
from typing import Any

from canbus_studio.core.capabilities import CANCapabilities, CapabilityState
from canbus_studio.hardware.adapters.base import HardwareAdapter

log = logging.getLogger(__name__)


class CapabilityDetector:
    def static(self, adapter: HardwareAdapter) -> CANCapabilities:
        caps = adapter.capabilities()
        status = adapter.driver_status()
        if not status.ok:
            caps.notes.insert(0, f"⚠ {status.summary}. {status.hint}")
        return caps

    def refine(self, caps: CANCapabilities, bus: Any) -> CANCapabilities:
        """Consulta dinâmica do barramento aberto (protocolo efetivo, canal)."""
        caps = caps.model_copy(deep=True)
        try:
            import can

            proto = getattr(bus, "protocol", None)
            if proto == can.CanProtocol.CAN_FD or proto == getattr(can.CanProtocol, "CAN_FD_NON_ISO", None):
                caps.can_fd = CapabilityState.SUPPORTED
            elif proto == can.CanProtocol.CAN_20 and caps.can_fd is CapabilityState.UNKNOWN:
                # O canal foi aberto em Classical; FD continua indeterminado
                pass
        except Exception:
            log.debug("Não foi possível refinar capacidades", exc_info=True)
        info = getattr(bus, "channel_info", "")
        if info and info not in caps.notes:
            caps.notes.append(f"Canal: {info}")
        return caps
