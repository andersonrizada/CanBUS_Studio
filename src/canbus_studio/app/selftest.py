# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Autoteste da instalação (``CANBUS-Studio.exe --self-test``).

Exercita, sem interface, os componentes carregados sob demanda — formatos de captura, DBC,
ISO-TP/UDS sobre o Virtual CAN, libusb, ícones e gráficos — para validar o pacote gerado
pelo PyInstaller e diagnosticar instalações em campo.
"""

from __future__ import annotations

import tempfile
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from canbus_studio.app.application import Application


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str = ""


def _check(name: str, fn: Callable[[], str], out: list[CheckResult]) -> None:
    try:
        out.append(CheckResult(name, True, fn() or ""))
    except Exception as exc:  # noqa: BLE001 - autoteste reporta qualquer falha
        out.append(CheckResult(name, False, f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=4)}"))


def run_self_test(app: Application) -> list[CheckResult]:
    from canbus_studio.core.configuration import CANConfiguration, Protocol
    from canbus_studio.core.message import CANMessage
    from canbus_studio.infrastructure.file_formats import create_writer, read_log
    from canbus_studio.infrastructure.file_formats.base import LogFormat

    results: list[CheckResult] = []
    tmp = Path(tempfile.mkdtemp(prefix="canbus_selftest_"))

    def dbc() -> str:
        entry = app.dbc.load_demo()
        assert entry is not None, "DBC de demonstração ausente"
        msg = app.dbc.encoder.encode("EngineData", {"EngineSpeed": 3000})
        dec = app.dbc.decoder.decode(msg)
        assert dec is not None and abs(dec.as_dict()["EngineSpeed"] - 3000) < 1
        return f"{entry.message_count} mensagens; EngineSpeed=3000 codificado/decodificado"

    _check("DBC (cantools)", dbc, results)

    frames = [CANMessage(arbitration_id=0x100 + i % 4, data=bytes(range(8)), timestamp=1000.0 + i * 0.01)
              for i in range(50)]
    frames += [CANMessage(arbitration_id=0x18FEF100, is_extended_id=True, is_fd=True, bitrate_switch=True,
                          data=bytes(range(64)), timestamp=1001.0 + i * 0.01) for i in range(10)]
    for fmt in LogFormat:
        def roundtrip(fmt=fmt) -> str:
            path = tmp / f"selftest{fmt.extension}"
            w = create_writer(fmt, path)
            for m in frames:
                w.write(m)
            w.close()
            back = list(read_log(path))
            assert len(back) == len(frames), f"{len(back)} de {len(frames)} frames lidos"
            assert any(m.is_fd and m.bitrate_switch and len(m.data) == 64 for m in back), "flags FD perdidas"
            return f"{len(back)} frames (FD/BRS preservados)"

        _check(f"Captura {fmt.value}", roundtrip, results)

    def bus_and_uds() -> str:
        from canbus_studio.protocols.uds.client import UdsProfile

        cfg = CANConfiguration(adapter="virtual", channel=f"selftest_{time.time_ns()}", protocol=Protocol.FD)
        app.connection.connect(cfg, simulate=True, simulate_ecu=True)
        try:
            app.uds.connect(UdsProfile())
            res = app.uds.read_did(0xF190)
            assert res.positive, res.message
            return f"Virtual CAN FD + ECU simulada; VIN = {res.data.get('text')}"
        finally:
            app.uds.disconnect()
            app.connection.disconnect("autoteste")

    _check("Virtual CAN + ISO-TP + UDS", bus_and_uds, results)

    def libusb() -> str:
        from canbus_studio.hardware.driver_checker import libusb_status

        st = libusb_status()
        assert st.ok, st.summary()
        return next(iter(st.found.values()))

    _check("libusb-1.0.dll", libusb, results)

    def adapters() -> str:
        missing = []
        keys = []
        for a in app.adapters.registry.all():
            ok, msg = a.backend_importable()
            keys.append(a.key)
            if not ok:
                missing.append(f"{a.key} ({msg})")
        assert not missing, "módulos de backend ausentes: " + "; ".join(missing)
        return ", ".join(keys)

    _check("Backends python-can", adapters, results)

    def gui() -> str:
        import pyqtgraph as pg

        from canbus_studio.ui.widgets.common import icon

        assert not icon("mdi6.monitor-eye").isNull(), "ícones qtawesome indisponíveis"
        w = pg.PlotWidget()
        w.plot([0, 1, 2], [0, 1, 0])
        w.deleteLater()
        return "qtawesome + pyqtgraph"

    _check("Interface (ícones e gráficos)", gui, results)
    return results


def format_report(results: list[CheckResult]) -> str:
    lines = []
    for r in results:
        lines.append(f"[{'OK ' if r.ok else 'FALHA'}] {r.name}: {r.detail.splitlines()[0] if r.detail else ''}")
        if not r.ok:
            lines.extend("        " + ln for ln in r.detail.splitlines()[1:])
    ok = sum(r.ok for r in results)
    lines.append(f"{ok}/{len(results)} verificações aprovadas")
    return "\n".join(lines)
