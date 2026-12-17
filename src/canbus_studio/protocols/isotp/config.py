# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Parâmetros ISO 15765-2 (endereçamento, BS, STmin, padding, timeouts, CAN FD)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, model_validator

FD_TX_LENGTHS = (8, 12, 16, 20, 24, 32, 48, 64)


class AddressingMode(StrEnum):
    NORMAL_11 = "Normal_11bits"
    NORMAL_29 = "Normal_29bits"
    NORMAL_FIXED_29 = "NormalFixed_29bits"
    EXTENDED_11 = "Extended_11bits"
    EXTENDED_29 = "Extended_29bits"
    MIXED_11 = "Mixed_11bits"
    MIXED_29 = "Mixed_29bits"

    @property
    def label(self) -> str:
        return {
            "Normal_11bits": "Normal 11-bit",
            "Normal_29bits": "Normal 29-bit",
            "NormalFixed_29bits": "Normal Fixed 29-bit",
            "Extended_11bits": "Extended 11-bit",
            "Extended_29bits": "Extended 29-bit",
            "Mixed_11bits": "Mixed 11-bit",
            "Mixed_29bits": "Mixed 29-bit",
        }[self.value]

    @property
    def uses_ids(self) -> bool:
        return self not in (AddressingMode.NORMAL_FIXED_29, AddressingMode.MIXED_29)

    @property
    def uses_ta_sa(self) -> bool:
        return self in (AddressingMode.NORMAL_FIXED_29, AddressingMode.MIXED_29,
                        AddressingMode.EXTENDED_11, AddressingMode.EXTENDED_29)

    @property
    def uses_ae(self) -> bool:
        return self in (AddressingMode.MIXED_11, AddressingMode.MIXED_29)

    @property
    def is_29bit(self) -> bool:
        return "29" in self.value


class IsoTpConfig(BaseModel):
    addressing_mode: AddressingMode = AddressingMode.NORMAL_11
    tx_id: int = Field(default=0x7E0, ge=0, le=0x1FFFFFFF)
    rx_id: int = Field(default=0x7E8, ge=0, le=0x1FFFFFFF)
    target_address: int = Field(default=0x00, ge=0, le=0xFF)
    source_address: int = Field(default=0xF1, ge=0, le=0xFF)
    address_extension: int = Field(default=0x00, ge=0, le=0xFF)

    block_size: int = Field(default=8, ge=0, le=255)
    stmin: int = Field(default=0, ge=0, le=0xF9, description="STmin enviado no Flow Control (ms ou 0xF1-0xF9 = µs)")
    tx_padding: int | None = Field(default=0xAA, ge=0, le=0xFF)
    n_as_ms: int = Field(default=1000, ge=1, description="Timeout de envio (N_As)")
    n_ar_ms: int = Field(default=1000, ge=1, description="Timeout de resposta do receptor (N_Ar)")
    n_bs_ms: int = Field(default=1000, ge=1, description="Timeout aguardando Flow Control (N_Bs)")
    n_cr_ms: int = Field(default=1000, ge=1, description="Timeout entre Consecutive Frames (N_Cr)")
    max_frame_size: int = Field(default=4095, ge=1, le=0xFFFFFFFF)
    wftmax: int = Field(default=0, ge=0, le=255)

    can_fd: bool = False
    tx_data_length: int = 8
    bitrate_switch: bool = False

    @model_validator(mode="after")
    def _check(self) -> IsoTpConfig:
        if self.can_fd:
            if self.tx_data_length not in FD_TX_LENGTHS:
                raise ValueError(f"tx_data_length deve ser um de {FD_TX_LENGTHS}")
        else:
            self.tx_data_length = 8
            self.bitrate_switch = False
        if (not self.addressing_mode.is_29bit and self.addressing_mode.uses_ids
                and (self.tx_id > 0x7FF or self.rx_id > 0x7FF)):
            raise ValueError("IDs 11-bit devem estar entre 0x000 e 0x7FF")
        return self

    # ------------------------------------------------------------------ conversões
    def to_address(self) -> Any:
        import isotp

        mode = getattr(isotp.AddressingMode, self.addressing_mode.value)
        m = self.addressing_mode
        if m in (AddressingMode.NORMAL_11, AddressingMode.NORMAL_29):
            return isotp.Address(mode, txid=self.tx_id, rxid=self.rx_id)
        if m is AddressingMode.NORMAL_FIXED_29:
            return isotp.Address(mode, target_address=self.target_address, source_address=self.source_address)
        if m in (AddressingMode.EXTENDED_11, AddressingMode.EXTENDED_29):
            return isotp.Address(mode, txid=self.tx_id, rxid=self.rx_id,
                                 target_address=self.target_address, source_address=self.source_address)
        if m is AddressingMode.MIXED_11:
            return isotp.Address(mode, txid=self.tx_id, rxid=self.rx_id,
                                 address_extension=self.address_extension)
        return isotp.Address(mode, target_address=self.target_address, source_address=self.source_address,
                             address_extension=self.address_extension)

    def to_params(self) -> dict[str, Any]:
        return {
            "stmin": self.stmin,
            "blocksize": self.block_size,
            "tx_padding": self.tx_padding,
            "rx_flowcontrol_timeout": self.n_bs_ms,
            "rx_consecutive_frame_timeout": self.n_cr_ms,
            "wftmax": self.wftmax,
            "tx_data_length": self.tx_data_length,
            "tx_data_min_length": 8 if self.tx_padding is not None else None,
            "max_frame_size": self.max_frame_size,
            "can_fd": self.can_fd,
            "bitrate_switch": self.bitrate_switch,
            "blocking_send": False,
        }

    @property
    def max_single_frame(self) -> int:
        return (self.tx_data_length - 2) if self.can_fd and self.tx_data_length > 8 else 7

    def describe(self) -> str:
        m = self.addressing_mode
        if m.uses_ids:
            txt = f"{m.label} TX 0x{self.tx_id:X} / RX 0x{self.rx_id:X}"
        else:
            txt = f"{m.label} TA 0x{self.target_address:02X} / SA 0x{self.source_address:02X}"
        if self.can_fd:
            txt += f" · FD {self.tx_data_length}B" + (" BRS" if self.bitrate_switch else "")
        return txt
