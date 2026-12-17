# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Contratos abstratos entre camadas (sem dependências de implementação)."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from canbus_studio.core.message import CANMessage


@runtime_checkable
class FrameSender(Protocol):
    """Qualquer componente capaz de transmitir um frame no barramento ativo."""

    def send(self, msg: CANMessage, source: str = "MANUAL") -> CANMessage: ...


@runtime_checkable
class MessageSink(Protocol):
    """Consumidor de frames (gravadores de arquivo, por exemplo)."""

    def write(self, msg: CANMessage) -> None: ...

    def close(self) -> None: ...


@runtime_checkable
class MessageSource(Protocol):
    """Fonte iterável de frames (leitores de arquivo)."""

    def __iter__(self): ...
