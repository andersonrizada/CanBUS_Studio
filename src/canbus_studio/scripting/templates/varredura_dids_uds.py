# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Varredura de DIDs UDS — lê os identificadores padrão ISO 14229 (0xF180..0xF19E).

Use com o Virtual CAN + ECU simulada ou com uma ECU real (perfil UDS selecionado).
"""
canbus.uds.connect()  # primeiro perfil cadastrado
canbus.uds.change_session(0x03)

encontrados = 0
for did in range(0xF180, 0xF19F):
    valor = canbus.uds.read_did(did)
    if valor is not None:
        encontrados += 1
        canbus.log(f"0x{did:04X} = {valor}")
canbus.log(f"{encontrados} DID(s) respondido(s).")
