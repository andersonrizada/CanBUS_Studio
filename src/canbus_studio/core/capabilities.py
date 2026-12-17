# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Matriz de capacidades de interface com três estados explícitos (PRD §9.2)."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class CapabilityState(StrEnum):
    SUPPORTED = "SUPPORTED"
    UNSUPPORTED = "UNSUPPORTED"
    UNKNOWN = "UNKNOWN"

    @property
    def label(self) -> str:
        return {
            CapabilityState.SUPPORTED: "Suportado",
            CapabilityState.UNSUPPORTED: "Não suportado",
            CapabilityState.UNKNOWN: "Não identificado",
        }[self]

    @classmethod
    def of(cls, value: bool | None) -> CapabilityState:
        if value is None:
            return cls.UNKNOWN
        return cls.SUPPORTED if value else cls.UNSUPPORTED


S = CapabilityState.SUPPORTED
U = CapabilityState.UNSUPPORTED
K = CapabilityState.UNKNOWN

CAPABILITY_LABELS: dict[str, str] = {
    "classical_can": "Classical CAN",
    "can_fd": "CAN FD",
    "standard_id": "Standard ID (11-bit)",
    "extended_id": "Extended ID (29-bit)",
    "listen_only": "Listen-Only (Silent)",
    "hardware_filtering": "Filtro de Hardware",
    "error_frames": "Error Frames",
    "remote_frames": "Remote Frames (RTR)",
    "native_bus_load": "Bus Load nativo",
    "bit_timing": "Bit timing avançado",
    "channel_discovery": "Descoberta de canais",
}


class CANCapabilities(BaseModel):
    manufacturer: str
    model: str = ""
    backend: str
    channel_count: int | None = None

    classical_can: CapabilityState = S
    can_fd: CapabilityState = K
    standard_id: CapabilityState = S
    extended_id: CapabilityState = S
    listen_only: CapabilityState = K
    hardware_filtering: CapabilityState = K
    error_frames: CapabilityState = K
    remote_frames: CapabilityState = K
    native_bus_load: CapabilityState = U
    bit_timing: CapabilityState = K
    channel_discovery: CapabilityState = K

    nominal_bitrate_range: tuple[int, int] | None = (10_000, 1_000_000)
    data_bitrate_range: tuple[int, int] | None = None
    notes: list[str] = Field(default_factory=list)

    def items(self) -> list[tuple[str, str, CapabilityState]]:
        """Lista ``(chave, rótulo, estado)`` para exibição na UI."""
        return [(k, label, getattr(self, k)) for k, label in CAPABILITY_LABELS.items()]

    def supports(self, key: str) -> bool:
        return getattr(self, key) == CapabilityState.SUPPORTED
