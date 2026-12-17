# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Validação com interface CAN física (executar manualmente em bancada).

Configuração por variáveis de ambiente:

    CANBUS_HW_ADAPTER   pcan | kvaser | vector | ixxat | candle | gs_usb | canalystii | slcan
    CANBUS_HW_CHANNEL   ex.: PCAN_USBBUS1, 0, COM5
    CANBUS_HW_BITRATE   padrão 500000
    CANBUS_HW_FD        1 para CAN FD (CANBUS_HW_DBITRATE, padrão 2000000)
    CANBUS_HW_TX        1 para permitir transmissão de um frame de teste (ID 0x7FF)

Execução:  pytest -m hardware tests/hardware -s
ATENÇÃO: com CANBUS_HW_TX=1 um frame é transmitido no barramento — use somente em bancada isolada.
"""

from __future__ import annotations

import os
import time

import pytest

from canbus_studio.core.configuration import CANConfiguration, Protocol
from canbus_studio.core.exceptions import CanStudioError
from canbus_studio.core.message import CANMessage
from canbus_studio.hardware.adapter_manager import AdapterManager

pytestmark = pytest.mark.hardware

ADAPTER = os.environ.get("CANBUS_HW_ADAPTER")
CHANNEL = os.environ.get("CANBUS_HW_CHANNEL", "")

requires_hw = pytest.mark.skipif(not ADAPTER, reason="Defina CANBUS_HW_ADAPTER/CANBUS_HW_CHANNEL para testar hardware")


def _config(listen_only: bool = False) -> CANConfiguration:
    fd = os.environ.get("CANBUS_HW_FD") == "1"
    return CANConfiguration(
        adapter=ADAPTER or "", channel=CHANNEL, protocol=Protocol.FD if fd else Protocol.CLASSICAL,
        bitrate=int(os.environ.get("CANBUS_HW_BITRATE", "500000")),
        data_bitrate=int(os.environ.get("CANBUS_HW_DBITRATE", "2000000")), listen_only=listen_only,
    )


@requires_hw
def test_driver_and_channel_detection():
    mgr = AdapterManager()
    adapter = mgr.adapter(ADAPTER)
    status = adapter.driver_status()
    print("\n" + status.summary())
    assert status.ok, status.summary()
    channels = adapter.detect_channels()
    print("Canais:", [c.label for c in channels])


@pytest.fixture
def app(tmp_path):
    from canbus_studio.app.application import Application

    a = Application(data_dir=str(tmp_path))
    yield a
    a.shutdown()


@requires_hw
def test_listen_only_reception(app):
    svc = app.connection
    svc.connect(_config(listen_only=True))
    try:
        sub = app.dispatcher.subscribe("hwtest", 100_000)
        time.sleep(3.0)
        frames = sub.drain(100_000)
        print(f"\n{len(frames)} frame(s) recebidos em 3 s; capacidades: {svc.capabilities}")
        assert svc.is_connected
        with pytest.raises(CanStudioError):  # listen-only deve bloquear TX
            svc.send(CANMessage(arbitration_id=0x7FF, data=b"\x00"), "MANUAL")
    finally:
        svc.disconnect("fim do teste")


@requires_hw
@pytest.mark.skipif(os.environ.get("CANBUS_HW_TX") != "1", reason="Transmissão desabilitada (CANBUS_HW_TX=1)")
def test_single_transmission(app):
    svc = app.connection
    svc.connect(_config())
    try:
        sent = svc.send(CANMessage(arbitration_id=0x7FF, data=bytes([0xCA, 0xFE])), "MANUAL")
        assert sent.arbitration_id == 0x7FF
        assert app.dispatcher.tx_count >= 1
    finally:
        svc.disconnect("fim do teste")
