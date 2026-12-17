# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Codificação de valores físicos de sinais em payload CAN/CAN FD (``cantools``)."""

from __future__ import annotations

from typing import Any

from canbus_studio.core.exceptions import ValidationError
from canbus_studio.core.message import CANMessage, pad_fd_payload
from canbus_studio.protocols.dbc.manager import DbcManager


def message_is_brs(message: Any) -> bool:
    attrs = getattr(getattr(message, "dbc", None), "attributes", {}) or {}
    brs = attrs.get("CANFD_BRS")
    if brs is None:
        return bool(getattr(message, "is_fd", False))
    return str(getattr(brs, "value", brs)) in ("1", "True")


def default_signal_value(signal: Any) -> float:
    """Valor inicial do sinal: ``initial`` do DBC, 0 limitado à faixa, ou o mínimo."""
    if signal.raw_initial is not None:
        return signal.scale * signal.raw_initial + signal.offset
    lo = signal.minimum if signal.minimum is not None else None
    hi = signal.maximum if signal.maximum is not None else None
    v = 0.0
    if lo is not None and v < lo:
        v = lo
    if hi is not None and v > hi:
        v = hi
    return v


def signal_bits(signal: Any) -> list[int]:
    """Posições absolutas de bit (byte*8 + bit) ocupadas por um sinal."""
    out: list[int] = []
    if signal.byte_order == "little_endian":
        return list(range(signal.start, signal.start + signal.length))
    bit = signal.start
    for _ in range(signal.length):
        out.append(bit)
        bit = bit + 15 if bit % 8 == 0 else bit - 1
    return out


class DbcEncoder:
    def __init__(self, manager: DbcManager) -> None:
        self.manager = manager

    def defaults(self, message_name: str) -> dict[str, float]:
        m = self._message(message_name)
        return {s.name: default_signal_value(s) for s in m.signals}

    def _message(self, name: str) -> Any:
        m = self.manager.message_by_name(name)
        if m is None:
            raise ValidationError(f"Mensagem DBC '{name}' não encontrada nos bancos ativos")
        return m

    def encode(self, message_name: str, values: dict[str, Any], strict: bool = True,
               pad_byte: int = 0x00) -> CANMessage:
        """Gera o frame validando faixas (``strict``) e completando sinais ausentes."""
        m = self._message(message_name)
        data = self.defaults(message_name)
        for k, v in values.items():
            sig = m.get_signal_by_name(k) if k in {s.name for s in m.signals} else None
            if sig is None:
                raise ValidationError(f"Sinal '{k}' não pertence a {message_name}")
            if isinstance(v, str):
                if sig.choices:
                    match = next((raw for raw, lbl in sig.choices.items() if str(lbl) == v), None)
                    if match is None:
                        raise ValidationError(f"Valor '{v}' inválido para {k}",
                                              hint="Opções: " + ", ".join(map(str, sig.choices.values())))
                    v = sig.scale * match + sig.offset
                else:
                    try:
                        v = float(v)
                    except ValueError as exc:
                        raise ValidationError(f"Valor numérico inválido para {k}: {v!r}") from exc
            data[k] = v
        if strict:
            for s in m.signals:
                v = data.get(s.name)
                if v is None:
                    continue
                if s.minimum is not None and v < s.minimum - 1e-9:
                    raise ValidationError(f"{s.name} = {v} abaixo do mínimo {s.minimum} {s.unit or ''}")
                if s.maximum is not None and v > s.maximum + 1e-9:
                    raise ValidationError(f"{s.name} = {v} acima do máximo {s.maximum} {s.unit or ''}")
        try:
            payload = m.encode(data, scaling=True, padding=False, strict=False)
        except Exception as exc:
            raise ValidationError(f"Falha ao codificar {message_name}: {exc}") from exc
        is_fd = bool(getattr(m, "is_fd", False)) or len(payload) > 8
        if is_fd:
            payload = pad_fd_payload(payload, pad_byte)
        return CANMessage(
            arbitration_id=m.frame_id,
            data=bytes(payload),
            is_extended_id=bool(m.is_extended_frame),
            is_fd=is_fd,
            bitrate_switch=is_fd and message_is_brs(m),
            is_rx=False,
        )
