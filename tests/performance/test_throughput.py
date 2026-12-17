# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Desempenho (AC-021 / RNF-002 / RNF-004).

Executar explicitamente:  pytest -m performance tests/performance -s
"""

from __future__ import annotations

import time

import pytest

from canbus_studio.core.dispatcher import BusDispatcher
from canbus_studio.core.message import CANMessage

pytestmark = pytest.mark.performance

TARGET_RATE = 5_000


def test_dispatcher_fanout_rate():
    """O dispatcher deve distribuir para 5 consumidores muito acima da meta de 5.000 msg/s."""
    d = BusDispatcher()
    subs = [d.subscribe(name, 500_000) for name in ("monitor", "logger", "statistics", "plotter", "script")]
    msgs = [CANMessage(arbitration_id=0x100 + (i % 64), data=bytes(8), timestamp=float(i)) for i in range(100_000)]
    t0 = time.perf_counter()
    for m in msgs:
        d.dispatch(m)
    rate = len(msgs) / (time.perf_counter() - t0)
    print(f"\nfan-out: {rate:,.0f} msg/s para {len(subs)} filas")
    assert rate > TARGET_RATE * 4
    assert d.total_dropped == 0


def test_full_pipeline_under_load(qapp, tmp_path):
    """Virtual CAN ≥ 5.000 msg/s com Monitor + DBC + Logger + Plotter + Estatísticas e UI responsiva."""
    from PySide6.QtCore import QElapsedTimer, QEventLoop, QTimer

    from canbus_studio.app.application import Application
    from canbus_studio.core.configuration import CANConfiguration, Protocol
    from canbus_studio.infrastructure.file_formats.base import LogFormat
    from canbus_studio.services.logging_service import RecordingOptions
    from canbus_studio.ui.main_window import MainWindow

    app = Application(data_dir=str(tmp_path / "data"))
    win = MainWindow(app)
    win.show()
    app.dbc.load_demo()
    cfg = CANConfiguration(adapter="virtual", channel=f"perf_{time.time_ns()}", protocol=Protocol.FD,
                           bitrate=1_000_000, data_bitrate=5_000_000)
    app.connection.connect(cfg, simulate=True, simulate_ecu=False, extra_load_hz=TARGET_RATE + 1_500)
    try:
        app.plotter.add_dbc_signal("EngineData.EngineSpeed")
        app.plotter.add_dbc_signal("VehicleDynamics.VehicleSpeed")
        win.goto("MonitorPage")
        app.logger.start(RecordingOptions(fmt=LogFormat.BLF, directory=tmp_path, session_name="perf"))

        # Mede a latência do event loop do Qt (responsividade) durante a carga
        gaps: list[float] = []
        clock = QElapsedTimer()
        clock.start()
        last = [clock.elapsed()]

        def tick() -> None:
            now = clock.elapsed()
            gaps.append(now - last[0])
            last[0] = now

        probe = QTimer()
        probe.setInterval(20)
        probe.timeout.connect(tick)
        probe.start()

        # Laço de eventos real (como em QApplication.exec): 6 s de carga, amostrando a taxa nos 4 s finais
        rates: list[float] = []
        started = time.time()

        def sample() -> None:
            if time.time() - started > 2.0:
                rates.append(app.statistics.snapshot(with_ids=False).rate)

        sampler = QTimer()
        sampler.setInterval(250)
        sampler.timeout.connect(sample)
        sampler.start()
        loop = QEventLoop()
        QTimer.singleShot(6000, loop.quit)
        loop.exec()
        sampler.stop()
        probe.stop()
        win.goto("PlotterPage")
        qapp.processEvents()
        st = app.logger.stop("teste")
        snap = app.statistics.snapshot(with_ids=False)
    finally:
        app.connection.disconnect("fim do teste")
        win.close()

    avg_rate = sum(rates) / max(1, len(rates))
    gaps_sorted = sorted(gaps)
    p95 = gaps_sorted[int(len(gaps_sorted) * 0.95)] if gaps_sorted else 0
    worst = gaps_sorted[-1] if gaps_sorted else 0
    print(f"\ntaxa média {avg_rate:,.0f} msg/s · gravados {st.written:,} · descartes logger {st.dropped} · "
          f"descartes totais {snap.dropped_total} · loop Qt p95 {p95} ms / pior {worst} ms")

    assert avg_rate >= TARGET_RATE, f"taxa {avg_rate:.0f} msg/s abaixo da meta"
    assert st.dropped == 0, "Logger descartou mensagens (PARTIAL_DROPPED)"
    assert st.written >= TARGET_RATE * 3
    assert p95 < 100, f"UI pouco responsiva: p95 do event loop = {p95} ms"
