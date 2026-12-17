# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Configuração de conexão CAN (bitrates, CAN FD, bit timing, Listen-Only)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

NOMINAL_BITRATE_PRESETS: tuple[int, ...] = (
    10_000, 20_000, 50_000, 100_000, 125_000, 250_000, 500_000, 800_000, 1_000_000,
)
DATA_BITRATE_PRESETS: tuple[int, ...] = (1_000_000, 2_000_000, 4_000_000, 5_000_000, 8_000_000)


class Protocol(StrEnum):
    CLASSICAL = "Classical CAN"
    FD = "CAN FD"


class BitTiming(BaseModel):
    """Parâmetros avançados opcionais de bit timing (quando suportados pelo backend)."""

    model_config = ConfigDict(extra="forbid")

    sample_point: float | None = Field(default=None, ge=50.0, le=95.0, description="Ponto de amostragem (%)")
    tseg1: int | None = Field(default=None, ge=1, le=256)
    tseg2: int | None = Field(default=None, ge=1, le=128)
    sjw: int | None = Field(default=None, ge=1, le=128)
    data_sample_point: float | None = Field(default=None, ge=50.0, le=95.0)
    data_tseg1: int | None = Field(default=None, ge=1, le=32)
    data_tseg2: int | None = Field(default=None, ge=1, le=16)
    data_sjw: int | None = Field(default=None, ge=1, le=16)

    def is_empty(self) -> bool:
        return all(v is None for v in self.model_dump().values())


class CANConfiguration(BaseModel):
    """Parâmetros de abertura de um barramento CAN."""

    model_config = ConfigDict(extra="forbid")

    adapter: str = Field(default="virtual", description="Identificador do adaptador no BackendRegistry")
    channel: str = "vcan0"
    protocol: Protocol = Protocol.CLASSICAL
    bitrate: int = Field(default=500_000, gt=0, le=1_000_000)
    data_bitrate: int = Field(default=2_000_000, gt=0, le=12_000_000)
    listen_only: bool = False
    timing: BitTiming = Field(default_factory=BitTiming)
    receive_own_messages: bool = False
    extra: dict[str, Any] = Field(default_factory=dict, description="Parâmetros específicos do backend")

    @property
    def is_fd(self) -> bool:
        return self.protocol == Protocol.FD

    @model_validator(mode="after")
    def _check(self) -> CANConfiguration:
        if self.is_fd and self.data_bitrate < self.bitrate:
            raise ValueError("O data bitrate FD deve ser maior ou igual ao bitrate nominal")
        return self

    def summary(self) -> str:
        txt = f"{self.protocol.value} · {format_bitrate(self.bitrate)}"
        if self.is_fd:
            txt += f" / {format_bitrate(self.data_bitrate)}"
        if self.listen_only:
            txt += " · Listen-Only"
        return txt


def format_bitrate(value: int) -> str:
    if value >= 1_000_000 and value % 1_000_000 == 0:
        return f"{value // 1_000_000} Mbit/s"
    if value >= 1_000 and value % 1_000 == 0:
        return f"{value // 1_000} kbit/s"
    return f"{value} bit/s"
