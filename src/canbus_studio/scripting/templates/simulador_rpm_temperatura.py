# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Simulador de RPM/Temperatura — transmite EngineData (DBC de demonstração) a cada 20 ms.

Requer: conexão ativa fora de Listen-Only e o DBC de demonstração carregado.
"""
import math

canbus.log("Simulando motor por 15 segundos…")
t0 = canbus.time()
while canbus.time() - t0 < 15:
    t = canbus.time() - t0
    rpm = 900 + 2500 * (0.5 + 0.5 * math.sin(t * 0.8))
    temp = min(95, 40 + t * 4)
    canbus.send_dbc("EngineData", EngineSpeed=rpm, CoolantTemp=temp, ThrottlePosition=40,
                    EngineState="Running")
    canbus.sleep(0.02)
canbus.log("Fim da simulação.")
