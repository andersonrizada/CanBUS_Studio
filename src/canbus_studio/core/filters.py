# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Definição e avaliação de filtros CAN em dois níveis (Hardware/Driver e Software).

Semântica de um :class:`FilterSet` de software:
- regras desabilitadas são ignoradas;
- regras de **inclusão** do mesmo tipo são combinadas por OU; tipos diferentes por E;
- qualquer regra de **exclusão** que case descarta a mensagem.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from enum import StrEnum

from pydantic import BaseModel, Field, PrivateAttr, field_validator

from canbus_studio.core.message import CANMessage


class FilterKind(StrEnum):
    ID_LIST = "ID / Lista de IDs"
    ID_RANGE = "Intervalo de IDs"
    MASK = "Máscara (ID + Mask)"
    FORMAT = "Formato (STD/EXT)"
    DIRECTION = "Direção (RX/TX)"
    FRAME_TYPE = "Tipo (Data/RTR/Error)"
    PROTOCOL = "Protocolo (Classical/FD)"
    PAYLOAD = "Conteúdo do payload"
    DBC_MESSAGE = "Mensagem DBC"
    DBC_NODE = "ECU / Nó DBC"


class FilterMode(StrEnum):
    INCLUDE = "Incluir (whitelist)"
    EXCLUDE = "Excluir (blacklist)"


class FilterLevel(StrEnum):
    HARDWARE = "Hardware / Driver"
    SOFTWARE = "Software"


HW_CAPABLE_KINDS = frozenset({FilterKind.ID_LIST, FilterKind.MASK})


# Resolve (mensagem DBC, lista de ECUs emissoras) para um frame; ``None`` se sem DBC.
DbcResolver = Callable[[CANMessage], tuple[str, list[str]] | None]


class FilterRule(BaseModel):
    kind: FilterKind
    mode: FilterMode = FilterMode.INCLUDE
    enabled: bool = True
    label: str = ""

    ids: list[int] = Field(default_factory=list)
    id_min: int = 0
    id_max: int = 0x7FF
    can_id: int = 0
    can_mask: int = 0x7FF
    extended: bool | None = None  # None = ambos
    direction: str = "RX"  # RX | TX
    frame_types: list[str] = Field(default_factory=lambda: ["DATA"])  # DATA | RTR | ERR
    protocol: str = "FD"  # CLASSICAL | FD
    byte_offset: int = Field(default=0, ge=0, le=63)
    byte_value: int = Field(default=0, ge=0, le=0xFF)
    byte_mask: int = Field(default=0xFF, ge=0, le=0xFF)
    names: list[str] = Field(default_factory=list)
    _ids_cache: tuple[tuple[int, ...], frozenset[int]] | None = PrivateAttr(default=None)

    @field_validator("names")
    @classmethod
    def _strip(cls, v: list[str]) -> list[str]:
        return [n.strip() for n in v if n.strip()]

    # ------------------------------------------------------------------ avaliação
    def matches(self, msg: CANMessage, dbc: DbcResolver | None = None) -> bool:  # noqa: C901
        k = self.kind
        if k is FilterKind.ID_LIST:
            if self.extended is not None and msg.is_extended_id != self.extended:
                return False
            return msg.arbitration_id in self._id_set
        if k is FilterKind.ID_RANGE:
            if self.extended is not None and msg.is_extended_id != self.extended:
                return False
            return self.id_min <= msg.arbitration_id <= self.id_max
        if k is FilterKind.MASK:
            if self.extended is not None and msg.is_extended_id != self.extended:
                return False
            return (msg.arbitration_id & self.can_mask) == (self.can_id & self.can_mask)
        if k is FilterKind.FORMAT:
            return msg.is_extended_id == bool(self.extended)
        if k is FilterKind.DIRECTION:
            return msg.direction.value == self.direction
        if k is FilterKind.FRAME_TYPE:
            return msg.frame_type.value in self.frame_types
        if k is FilterKind.PROTOCOL:
            return msg.is_fd == (self.protocol == "FD")
        if k is FilterKind.PAYLOAD:
            if self.byte_offset >= len(msg.data):
                return False
            return (msg.data[self.byte_offset] & self.byte_mask) == (self.byte_value & self.byte_mask)
        if k in (FilterKind.DBC_MESSAGE, FilterKind.DBC_NODE):
            if dbc is None:
                return False
            info = dbc(msg)
            if info is None:
                return False
            name, senders = info
            wanted = {n.lower() for n in self.names}
            if k is FilterKind.DBC_MESSAGE:
                return name.lower() in wanted
            return any(s.lower() in wanted for s in senders)
        return False  # pragma: no cover

    @property
    def _id_set(self) -> frozenset[int]:
        key = tuple(self.ids)
        cache = self._ids_cache
        if cache is None or cache[0] != key:
            cache = (key, frozenset(key))
            self._ids_cache = cache
        return cache[1]

    def describe(self) -> str:
        k = self.kind
        fmt = {None: "", True: " EXT", False: " STD"}[self.extended]
        if k is FilterKind.ID_LIST:
            return "IDs " + ", ".join(f"0x{i:X}" for i in self.ids[:8]) + ("…" if len(self.ids) > 8 else "") + fmt
        if k is FilterKind.ID_RANGE:
            return f"0x{self.id_min:X} .. 0x{self.id_max:X}{fmt}"
        if k is FilterKind.MASK:
            return f"ID 0x{self.can_id:X} / Mask 0x{self.can_mask:X}{fmt}"
        if k is FilterKind.FORMAT:
            return "Extended (29-bit)" if self.extended else "Standard (11-bit)"
        if k is FilterKind.DIRECTION:
            return self.direction
        if k is FilterKind.FRAME_TYPE:
            return "/".join(self.frame_types)
        if k is FilterKind.PROTOCOL:
            return "CAN FD" if self.protocol == "FD" else "Classical CAN"
        if k is FilterKind.PAYLOAD:
            return f"byte[{self.byte_offset}] & 0x{self.byte_mask:02X} == 0x{self.byte_value:02X}"
        return ", ".join(self.names)

    def to_hw_filter(self) -> list[dict]:
        """Converte para o formato ``can_filters`` do python-can (somente inclusão)."""
        if self.kind is FilterKind.ID_LIST:
            out = []
            for i in self.ids:
                ext = self.extended if self.extended is not None else i > 0x7FF
                out.append({"can_id": i, "can_mask": 0x1FFFFFFF if ext else 0x7FF, "extended": ext})
            return out
        if self.kind is FilterKind.MASK:
            ext = bool(self.extended) if self.extended is not None else self.can_id > 0x7FF
            return [{"can_id": self.can_id, "can_mask": self.can_mask, "extended": ext}]
        raise ValueError(f"Filtro '{self.kind.value}' não pode ser aplicado em hardware")


class FilterSet(BaseModel):
    rules: list[FilterRule] = Field(default_factory=list)

    def active_rules(self) -> list[FilterRule]:
        return [r for r in self.rules if r.enabled]

    @property
    def is_active(self) -> bool:
        return any(r.enabled for r in self.rules)

    def compile(self, dbc: DbcResolver | None = None) -> Callable[[CANMessage], bool] | None:
        """Gera um predicado otimizado; ``None`` se nenhum filtro estiver ativo (custo zero)."""
        active = self.active_rules()
        if not active:
            return None
        excludes = [r for r in active if r.mode is FilterMode.EXCLUDE]
        groups: dict[FilterKind, list[FilterRule]] = {}
        for r in active:
            if r.mode is FilterMode.INCLUDE:
                groups.setdefault(r.kind, []).append(r)
        include_groups = list(groups.values())

        def predicate(msg: CANMessage) -> bool:
            for r in excludes:
                if r.matches(msg, dbc):
                    return False
            return all(any(r.matches(msg, dbc) for r in group) for group in include_groups)

        return predicate

    def matches(self, msg: CANMessage, dbc: DbcResolver | None = None) -> bool:
        pred = self.compile(dbc)
        return True if pred is None else pred(msg)


def build_hw_filters(rules: Iterable[FilterRule]) -> list[dict] | None:
    """Gera a lista ``can_filters`` para ``bus.set_filters()``; ``None`` desativa o filtro."""
    out: list[dict] = []
    for r in rules:
        if not r.enabled:
            continue
        if r.mode is not FilterMode.INCLUDE or r.kind not in HW_CAPABLE_KINDS:
            raise ValueError(
                f"A regra '{r.describe()}' não é compatível com filtro de hardware "
                "(apenas inclusão por ID/lista ou máscara)."
            )
        out.extend(r.to_hw_filter())
    return out or None
