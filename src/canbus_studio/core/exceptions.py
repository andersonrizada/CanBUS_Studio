# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Hierarquia de erros traduzíveis para a interface (RNF-008).

Todo erro carrega:
- ``message``: texto curto e claro em português;
- ``hint``: ação sugerida ao usuário;
- ``details``: detalhes técnicos (exibidos em painel expansível e no ``app.log``).
"""

from __future__ import annotations


class CanStudioError(Exception):
    """Erro base do CANBUS Studio."""

    default_hint = ""

    def __init__(self, message: str, *, hint: str = "", details: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint or self.default_hint
        self.details = details

    def __str__(self) -> str:
        return self.message

    def user_text(self) -> str:
        return f"{self.message}\n\n{self.hint}" if self.hint else self.message


class ValidationError(CanStudioError):
    """Entrada inválida (ID, DLC, payload, parâmetros)."""


class ConfigurationError(CanStudioError):
    """Configuração de conexão/protocolo inválida."""


class HardwareError(CanStudioError):
    """Falha de comunicação com o adaptador."""

    default_hint = "Verifique o cabo, a alimentação do adaptador e se outro programa está usando a interface."


class DriverMissingError(HardwareError):
    """Driver/DLL proprietária do fabricante ausente."""


class DeviceBusyError(HardwareError):
    """Dispositivo em uso por outro processo."""

    default_hint = "Feche outros programas que estejam usando a interface (ex.: PCAN-View, CANalyzer) e tente novamente."


class NotConnectedError(CanStudioError):
    default_hint = "Conecte-se a uma interface CAN no Connection Manager."

    def __init__(self, message: str = "Nenhuma interface CAN conectada", **kw: str) -> None:
        super().__init__(message, **kw)


class ListenOnlyError(CanStudioError):
    default_hint = "Desative o modo Listen-Only e reconecte para transmitir."

    def __init__(self, message: str = "A conexão está em modo Listen-Only (somente escuta)", **kw: str) -> None:
        super().__init__(message, **kw)


class ProtocolError(CanStudioError):
    """Erro de protocolo (ISO-TP, UDS, DBC)."""


class OperationCancelled(CanStudioError):
    """Operação cancelada pelo usuário ou por desconexão."""
