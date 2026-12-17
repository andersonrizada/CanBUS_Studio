# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Teste de Loopback CAN FD — envia frames FD de 8 a 64 bytes e valida o eco do peer.

Em Virtual CAN, outro nó (ou o simulador) precisa reenviar o frame com ID+1. Este exemplo
apenas mede o envio e verifica se algum frame chega no ID de resposta configurado.
"""
TX_ID = 0x7A0
RX_ID = 0x7A1

if not canbus.is_fd:
    raise RuntimeError("Conecte com o protocolo CAN FD para executar este teste")

for size in (8, 12, 16, 20, 24, 32, 48, 64):
    payload = bytes((i * 7) & 0xFF for i in range(size))
    canbus.send(TX_ID, payload, fd=True, brs=True)
    resp = canbus.wait_for(RX_ID, timeout=0.2)
    status = "eco OK" if resp is not None and resp.data == payload else "sem eco"
    canbus.log(f"FD {size:2d} bytes → {status}")
    canbus.sleep(0.05)
