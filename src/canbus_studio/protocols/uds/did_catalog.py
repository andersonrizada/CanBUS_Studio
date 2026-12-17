# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Catálogo de Data Identifiers (padrão ISO 14229 + customizados) com codecs configuráveis."""

from __future__ import annotations

import struct
from enum import StrEnum

from pydantic import BaseModel, Field

from canbus_studio.core.exceptions import ValidationError
from canbus_studio.core.message import parse_hex_payload


class DidCodec(StrEnum):
    ASCII = "ASCII"
    HEX = "HEX"
    UINT8 = "UINT8"
    UINT16 = "UINT16"
    UINT32 = "UINT32"
    INT16 = "INT16"
    INT32 = "INT32"
    FLOAT = "FLOAT"


_STRUCT = {
    DidCodec.UINT8: "B", DidCodec.UINT16: "H", DidCodec.UINT32: "I",
    DidCodec.INT16: "h", DidCodec.INT32: "i", DidCodec.FLOAT: "f",
}


class DidDefinition(BaseModel):
    did: int = Field(ge=0, le=0xFFFF)
    name: str
    codec: DidCodec = DidCodec.HEX
    endianness: str = "big"
    unit: str = ""
    scale: float = 1.0
    description: str = ""
    builtin: bool = False

    @property
    def did_hex(self) -> str:
        return f"{self.did:04X}"

    # ------------------------------------------------------------------ codec
    def decode(self, data: bytes) -> str:
        if self.codec is DidCodec.ASCII:
            return data.rstrip(b"\x00\xff").decode("ascii", errors="replace")
        if self.codec is DidCodec.HEX:
            return data.hex(" ").upper()
        fmt = _STRUCT[self.codec]
        size = struct.calcsize(fmt)
        if len(data) < size:
            return f"{data.hex(' ').upper()} (dados insuficientes para {self.codec.value})"
        order = "<" if self.endianness == "little" else ">"
        values = [struct.unpack_from(order + fmt, data, i)[0] * self.scale
                  for i in range(0, len(data) - size + 1, size)]
        txt = ", ".join(f"{v:.6g}" for v in values)
        return f"{txt} {self.unit}".strip()

    def encode(self, text: str) -> bytes:
        if self.codec is DidCodec.ASCII:
            return text.encode("ascii", errors="strict")
        if self.codec is DidCodec.HEX:
            return parse_hex_payload(text)
        fmt = _STRUCT[self.codec]
        order = "<" if self.endianness == "little" else ">"
        out = b""
        for part in text.replace(";", ",").split(","):
            part = part.strip()
            if not part:
                continue
            try:
                value = float(part) / (self.scale or 1.0)
                out += struct.pack(order + fmt, value if self.codec is DidCodec.FLOAT else int(round(value)))
            except (ValueError, struct.error) as exc:
                raise ValidationError(f"Valor inválido para {self.name}: {part!r}", details=str(exc)) from exc
        return out

    def to_row(self) -> dict:
        return {"did_hex": self.did_hex, "name": self.name, "codec_type": self.codec.value,
                "endianness": self.endianness, "unit": self.unit, "scale": self.scale,
                "description": self.description, "is_builtin": int(self.builtin)}

    @classmethod
    def from_row(cls, row: dict) -> DidDefinition:
        return cls(did=int(row["did_hex"], 16), name=row["name"], codec=DidCodec(row["codec_type"]),
                   endianness=row.get("endianness") or "big", unit=row.get("unit") or "",
                   scale=float(row.get("scale") or 1.0), description=row.get("description") or "",
                   builtin=bool(row.get("is_builtin")))


def _b(did: int, name: str, codec: DidCodec = DidCodec.ASCII, desc: str = "") -> DidDefinition:
    return DidDefinition(did=did, name=name, codec=codec, description=desc, builtin=True)


BUILTIN_DIDS: list[DidDefinition] = [
    _b(0xF180, "Boot Software Identification"),
    _b(0xF181, "Application Software Identification"),
    _b(0xF182, "Application Data Identification"),
    _b(0xF183, "Boot Software Fingerprint", DidCodec.HEX),
    _b(0xF186, "Active Diagnostic Session", DidCodec.UINT8),
    _b(0xF187, "Manufacturer Spare Part Number"),
    _b(0xF188, "ECU Software Number"),
    _b(0xF189, "ECU Software Version Number"),
    _b(0xF18A, "System Supplier Identifier"),
    _b(0xF18B, "ECU Manufacturing Date", DidCodec.HEX),
    _b(0xF18C, "ECU Serial Number"),
    _b(0xF190, "VIN — Vehicle Identification Number"),
    _b(0xF191, "Vehicle Manufacturer ECU Hardware Number"),
    _b(0xF192, "System Supplier ECU Hardware Number"),
    _b(0xF193, "System Supplier ECU Hardware Version"),
    _b(0xF194, "System Supplier ECU Software Number"),
    _b(0xF195, "System Supplier ECU Software Version"),
    _b(0xF197, "System Name or Engine Type"),
    _b(0xF198, "Repair Shop Code / Tester Serial"),
    _b(0xF199, "Programming Date", DidCodec.HEX),
    _b(0xF19D, "ECU Installation Date", DidCodec.HEX),
    _b(0xF19E, "ODX File"),
]


def builtin_by_did() -> dict[int, DidDefinition]:
    return {d.did: d for d in BUILTIN_DIDS}
