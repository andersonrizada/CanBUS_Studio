# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Decodificação DBC em tempo real com cache por ID (custo zero sem DBC carregado)."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from canbus_studio.core.message import CANMessage
from canbus_studio.protocols.dbc.manager import DbcManager

log = logging.getLogger(__name__)

_MISS = object()


@dataclass(slots=True)
class SignalValue:
    name: str
    value: float | int | str
    raw: int | float | None
    unit: str = ""
    label: str = ""  # rótulo de enumeração (choice), se houver
    minimum: float | None = None
    maximum: float | None = None
    comment: str = ""

    @property
    def display(self) -> str:
        if self.label:
            return f"{self.label} ({self.raw})"
        v = self.value
        txt = f"{v:.6g}" if isinstance(v, float) else str(v)
        return f"{txt} {self.unit}".strip()


@dataclass(slots=True)
class DecodedMessage:
    name: str
    senders: list[str]
    signals: list[SignalValue] = field(default_factory=list)
    error: str = ""

    def summary(self, limit: int = 4) -> str:
        if self.error:
            return f"{self.name}: {self.error}"
        parts = [f"{s.name}={s.display}" for s in self.signals[:limit]]
        if len(self.signals) > limit:
            parts.append("…")
        return f"{self.name}: " + ", ".join(parts)

    def as_dict(self) -> dict[str, float | int | str]:
        return {s.name: s.value for s in self.signals}


class DbcDecoder:
    """Decodifica ``CANMessage`` usando o :class:`DbcManager` (thread-safe para leitura)."""

    def __init__(self, manager: DbcManager) -> None:
        self.manager = manager
        self._cache: dict[tuple[int, bool], Any] = {}
        self._gen = -1

    def _message_for(self, msg: CANMessage) -> Any | None:
        if self._gen != self.manager.generation:
            self._cache = {}
            self._gen = self.manager.generation
        key = (msg.arbitration_id, msg.is_extended_id)
        m = self._cache.get(key, _MISS)
        if m is _MISS:
            m = self.manager.lookup(*key)
            self._cache[key] = m
        return m

    def message_definition(self, msg: CANMessage) -> Any | None:
        if not self.manager.is_active or msg.is_error_frame or msg.is_remote_frame:
            return None
        return self._message_for(msg)

    def resolve(self, msg: CANMessage) -> tuple[str, list[str]] | None:
        """Resolver compatível com os filtros DBC do core."""
        m = self.message_definition(msg)
        return (m.name, list(m.senders)) if m is not None else None

    def decode_values(self, msg: CANMessage) -> dict[str, Any] | None:
        """Decodificação rápida: ``{sinal: valor físico}`` (enumerações como número)."""
        m = self.message_definition(msg)
        if m is None:
            return None
        try:
            return m.decode(msg.data, decode_choices=False, allow_truncated=True,
                            allow_excess=True)
        except Exception:
            return None

    def decode(self, msg: CANMessage) -> DecodedMessage | None:
        """Decodificação completa com raw, unidade e rótulos de enumeração."""
        m = self.message_definition(msg)
        if m is None:
            return None
        out = DecodedMessage(m.name, list(m.senders))
        try:
            phys = m.decode(msg.data, decode_choices=False, allow_truncated=True, allow_excess=True)
            raw = m.decode(msg.data, decode_choices=False, scaling=False, allow_truncated=True,
                           allow_excess=True)
        except Exception as exc:
            out.error = f"erro de decodificação ({exc})"
            return out
        for name, value in phys.items():
            sig = m.get_signal_by_name(name)
            label = ""
            raw_v = raw.get(name)
            if sig.choices and raw_v is not None:
                choice = sig.choices.get(int(raw_v))
                if choice is not None:
                    label = str(choice)
            if isinstance(value, float) and value.is_integer() and sig.scale == 1 and sig.offset == 0:
                value = int(value)
            out.signals.append(SignalValue(
                name=name, value=value, raw=raw_v, unit=sig.unit or "", label=label,
                minimum=sig.minimum, maximum=sig.maximum, comment=sig.comment or "",
            ))
        return out

    def decode_dict(self, msg: CANMessage) -> dict[str, object] | None:
        """Formato usado pelo gravador CSV (``__message__`` + sinais)."""
        m = self.message_definition(msg)
        if m is None:
            return None
        values = self.decode_values(msg)
        if values is None:
            return None
        return {"__message__": m.name, **values}
