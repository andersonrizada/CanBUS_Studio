# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Exemplo de provedor Seed→Key para UDS 0x27.

Configure este arquivo no perfil UDS (campo 'Script Seed→Key') ou selecione-o no painel
de Security Access. O CANBUS Studio chama ``compute_key(level, seed)``.

Este algoritmo é o mesmo da ECU simulada (não use em veículos reais).
"""

SECRET = 0x5A3C9E17


def compute_key(level: int, seed: bytes) -> bytes:
    value = int.from_bytes(seed, "big")
    value = ((value << 3) | (value >> 29)) & 0xFFFFFFFF
    value ^= SECRET ^ (level * 0x01010101)
    return value.to_bytes(4, "big")
