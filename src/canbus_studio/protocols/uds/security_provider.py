# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Provedores plugáveis de algoritmo Seed → Key (UDS 0x27).

Um script de usuário deve definir::

    def compute_key(level: int, seed: bytes) -> bytes:
        ...
"""

from __future__ import annotations

import importlib.util
from abc import ABC, abstractmethod
from pathlib import Path

from canbus_studio.core.exceptions import ProtocolError


class SecurityProvider(ABC):
    name: str = ""

    @abstractmethod
    def compute_key(self, level: int, seed: bytes) -> bytes: ...


class ManualKeyProvider(SecurityProvider):
    """Chave informada manualmente pelo usuário."""

    name = "Manual"

    def __init__(self, key: bytes) -> None:
        self.key = key

    def compute_key(self, level: int, seed: bytes) -> bytes:
        return self.key


class XorProvider(SecurityProvider):
    """Algoritmo simples: ``key = seed XOR mask`` (repetindo a máscara)."""

    name = "XOR"

    def __init__(self, mask: bytes = b"\xA5\x5A\xC3\x3C") -> None:
        if not mask:
            raise ValueError("Máscara vazia")
        self.mask = mask

    def compute_key(self, level: int, seed: bytes) -> bytes:
        return bytes(b ^ self.mask[i % len(self.mask)] for i, b in enumerate(seed))


class DemoProvider(SecurityProvider):
    """Algoritmo do simulador de ECU do CANBUS Studio (não usar em veículos reais)."""

    name = "Demo (simulador)"
    SECRET = 0x5A3C9E17

    def compute_key(self, level: int, seed: bytes) -> bytes:
        return demo_key(level, seed)


def demo_key(level: int, seed: bytes) -> bytes:
    value = int.from_bytes(seed, "big")
    value = ((value << 3) | (value >> 29)) & 0xFFFFFFFF  # rotação de 3 bits
    value ^= DemoProvider.SECRET ^ (level * 0x01010101)
    return value.to_bytes(4, "big")


class ScriptProvider(SecurityProvider):
    """Carrega ``compute_key(level, seed)`` de um arquivo Python fornecido pelo usuário."""

    name = "Script Python"

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        spec = importlib.util.spec_from_file_location(f"seedkey_{self.path.stem}", self.path)
        if spec is None or spec.loader is None:
            raise ProtocolError(f"Não foi possível carregar o script Seed→Key: {self.path}")
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        except Exception as exc:
            raise ProtocolError("Erro ao executar o script Seed→Key", details=repr(exc)) from exc
        fn = getattr(module, "compute_key", None)
        if not callable(fn):
            raise ProtocolError("O script deve definir compute_key(level: int, seed: bytes) -> bytes")
        self._fn = fn

    def compute_key(self, level: int, seed: bytes) -> bytes:
        key = self._fn(level, bytes(seed))
        if isinstance(key, int):
            key = key.to_bytes(max(1, (key.bit_length() + 7) // 8), "big")
        if not isinstance(key, bytes | bytearray):
            raise ProtocolError("compute_key deve retornar bytes")
        return bytes(key)
