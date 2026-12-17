# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Pipeline completo sobre Virtual CAN (Classical & FD) usando o container da aplicação."""

import time
import uuid

import pytest

from canbus_studio.app.application import Application
from canbus_studio.core.configuration import CANConfiguration, Protocol
from canbus_studio.core.exceptions import (
    CanStudioError,
    ListenOnlyError,
    OperationCancelled,
    ValidationError,
)
from canbus_studio.core.filters import FilterKind, FilterMode, FilterRule, FilterSet
from canbus_studio.infrastructure.file_formats import LogFormat, read_log
from canbus_studio.services.filter_service import FilterState
from canbus_studio.services.logging_service import RecordingOptions
from canbus_studio.services.replay_service import ReplayOptions, ReplayTarget
from canbus_studio.services.transmission_service import FrameSpec


def wait_until(cond, timeout=3.0, step=0.02):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(step)
    return cond()


@pytest.fixture
def app(tmp_path):
    a = Application(data_dir=str(tmp_path / "data"))
    yield a
    a.shutdown()


def chan():
    return f"it_{uuid.uuid4().hex[:8]}"


def test_monitor_dbc_and_stats(app):
    app.start_virtual(fd=True, channel=chan())
    assert app.connection.is_connected and app.connection.simulation_active
    assert wait_until(lambda: app.monitor.poll() >= 0 and len(app.monitor.fixed) >= 6)
    keys = {k[1] for k in app.monitor.fixed}
    assert {0x100, 0x200, 0x400, 0x18FEF100} <= keys
    row = next(r for k, r in app.monitor.fixed.items() if k[1] == 0x100)
    assert app.dbc.decoder.decode(row.msg).name == "EngineData"
    fd_row = next(r for k, r in app.monitor.fixed.items() if k[1] == 0x400)
    assert fd_row.msg.is_fd and len(fd_row.msg.data) == 64
    assert wait_until(lambda: app.statistics.snapshot().rate > 50)
    snap = app.statistics.snapshot()
    assert snap.bus_load > 0 and snap.fd_frames > 0
    app.monitor.paused = True
    n = len(app.monitor.trace)
    time.sleep(0.1)
    app.monitor.poll()
    assert len(app.monitor.trace) == n  # pausa visual
    app.monitor.paused = False
    app.monitor.set_search("EngineData")
    app.monitor.poll()
    assert all(e[1].arbitration_id == 0x100 for e in [app.monitor.active_trace()[i]
                                                      for i in range(len(app.monitor.active_trace()))])


def test_transmit_manual_cyclic_and_auto_cancel(app):
    app.start_virtual(fd=True, channel=chan())
    with pytest.raises(ValidationError):
        app.transmission.send(FrameSpec(can_id=0x800, data=b"\x01"))
    with pytest.raises(ValidationError):
        app.transmission.send(FrameSpec(can_id=0x123, data=bytes(9)))
    sent = app.transmission.send(FrameSpec(can_id=0x123, data=bytes(9), is_fd=True, brs=True))
    assert len(sent.data) == 12  # preenchimento FD automático
    app.transmission.send(FrameSpec(can_id=0x321, dbc_message="TesterCommand",
                                    dbc_values={"Command": 5}), source="DBC")
    job = app.transmission.add_job(FrameSpec(can_id=0x555, data=b"\xAA"), 10, enabled=True)
    assert wait_until(lambda: job.count >= 10)
    app.monitor.poll()
    assert any(not app.monitor.trace[i][1].is_rx for i in range(len(app.monitor.trace)))
    app.connection.disconnect("teste")
    assert not job.enabled and app.transmission.active_jobs == 0
    hist = app.transmission.recent_history()
    assert {h["source"] for h in hist} >= {"MANUAL", "DBC", "CYCLIC"}


def test_listen_only_blocks_tx(app):
    cfg = CANConfiguration(adapter="virtual", channel=chan(), listen_only=True)
    app.connection.connect(cfg)
    with pytest.raises(ListenOnlyError):
        app.transmission.send(FrameSpec(can_id=0x100, data=b"\x00"))


@pytest.mark.parametrize("fmt", list(LogFormat))
def test_logger_formats_and_replay(app, tmp_path, fmt):
    app.start_virtual(fd=True, channel=chan())
    st = app.logger.start(RecordingOptions(fmt=fmt, directory=tmp_path, session_name="cap"))
    time.sleep(0.6)
    st = app.logger.stop()
    assert st.written > 30 and st.last_status == "COMPLETE"
    row = app.logger.history()[0]
    assert row["status"] == "COMPLETE" and row["messages_received"] > 0
    frames = list(read_log(st.parts[0]))
    assert len(frames) == st.written
    assert any(f.is_fd for f in frames)
    # Replay local do arquivo gravado
    info = app.replay.load(st.parts[0])
    assert info.has_fd and info.duration_s > 0.3
    before = app.dispatcher.rx_count
    app.replay.play(ReplayOptions(target=ReplayTarget.LOCAL, speed=0))
    assert wait_until(lambda: not app.replay.active, 5)
    assert app.replay.progress.sent == len(info.frames)
    assert app.dispatcher.rx_count - before >= len(info.frames)


def test_logger_partial_dropped(app, tmp_path):
    app.connection.connect(CANConfiguration(adapter="virtual", channel=chan(), protocol=Protocol.FD),
                           simulate=True, extra_load_hz=5000)
    app.logger.start(RecordingOptions(fmt=LogFormat.CSV, directory=tmp_path, queue_size=5))
    app.logger._paused.set()  # força acúmulo: worker descarta enquanto pausado
    app.logger._paused.clear()
    import threading
    # Bloqueia o gravador para simular disco lento
    with app.logger._lock:
        time.sleep(0.5)
    st = app.logger.stop()
    assert st.dropped > 0 and st.last_status == "PARTIAL_DROPPED"
    assert app.logger.history()[0]["status"] == "PARTIAL_DROPPED"
    assert threading.active_count() > 0


def test_file_split(app, tmp_path):
    app.connection.connect(CANConfiguration(adapter="virtual", channel=chan()), simulate=True,
                           extra_load_hz=3000)
    app.logger.start(RecordingOptions(fmt=LogFormat.CSV, directory=tmp_path, split_size_mb=0.05))
    time.sleep(2.5)
    st = app.logger.stop()
    assert len(st.parts) >= 2


def test_replay_physical_requires_confirmation(app, monkeypatch, tmp_path):
    app.start_virtual(channel=chan())
    st = app.logger.start(RecordingOptions(fmt=LogFormat.BLF, directory=tmp_path))
    time.sleep(0.3)
    st = app.logger.stop()
    app.replay.load(st.parts[0])
    monkeypatch.setattr(type(app.connection), "is_physical", property(lambda self: True))
    with pytest.raises(CanStudioError):
        app.replay.play(ReplayOptions(target=ReplayTarget.BUS))
    app.replay.play(ReplayOptions(target=ReplayTarget.BUS, confirmed_physical=True, speed=1.0))
    time.sleep(0.1)
    app.replay.stop()
    assert not app.replay.active


def test_filters_sw_and_hw(app):
    app.start_virtual(channel=chan())
    rule = FilterRule(kind=FilterKind.ID_LIST, ids=[0x100])
    app.filters.set_state(FilterState(software=FilterSet(rules=[rule]), apply_to_monitor=True))
    app.monitor.clear()
    time.sleep(0.3)
    app.monitor.poll()
    assert {k[1] for k in app.monitor.fixed} == {0x100}
    app.filters.set_state(FilterState(hardware=[FilterRule(kind=FilterKind.ID_LIST, ids=[0x200])]))
    assert app.filters.hardware_active and not app.filters.software_active
    app.monitor.clear()
    time.sleep(0.3)
    app.monitor.poll()
    assert {k[1] for k in app.monitor.fixed} <= {0x200, 0x555}
    with pytest.raises(ValueError):
        app.filters.set_state(FilterState(hardware=[FilterRule(kind=FilterKind.PAYLOAD)]))
    excl = FilterRule(kind=FilterKind.DBC_MESSAGE, names=["EngineData"], mode=FilterMode.EXCLUDE)
    app.filters.set_state(FilterState(software=FilterSet(rules=[excl])))
    app.monitor.clear()
    time.sleep(0.3)
    app.monitor.poll()
    assert 0x100 not in {k[1] for k in app.monitor.fixed}


def test_plotter(app):
    app.start_virtual(channel=chan())
    app.plotter.add_dbc_signal("EngineData.EngineSpeed")
    from canbus_studio.services.plot_service import SeriesSpec
    app.plotter.add_series(SeriesSpec(name="raw", kind="raw", can_id=0x200, length=2))
    assert wait_until(lambda: all(len(t) > 5 for _s, t, _y in app.plotter.snapshot().values()))
    spec, t, y = next(iter(app.plotter.snapshot().values()))
    assert spec.unit == "rpm" and 500 < y.max() < 4000


def test_uds_isotp_services(app):
    app.start_virtual(channel=chan())
    profile = app.uds.list_profiles()[0]
    app.uds.connect(profile)
    assert "9BW" in app.uds.read_did(0xF190).message
    with pytest.raises(OperationCancelled):
        app.uds.clear_dtc()
    assert app.uds.change_session(0x03).positive
    assert app.uds.unlock(0x01)[-1].positive
    assert app.uds.clear_dtc(confirmed=True).positive
    app.uds.start_tester_present()
    assert app.uds.state.tester_present
    app.uds.disconnect()
    from canbus_studio.protocols.isotp import IsoTpConfig
    app.isotp.open(IsoTpConfig(tx_id=0x7E0, rx_id=0x7E8))
    app.isotp.send(bytes([0x22, 0xF1, 0x90]))
    assert wait_until(lambda: any(e.direction == "RX" for e in app.isotp.snapshot()[1]))
    rx = next(e for e in app.isotp.snapshot()[1] if e.direction == "RX")
    assert rx.data.startswith(b"\x62\xF1\x90") and len(rx.data) == 20


def test_scripting(app):
    app.start_virtual(channel=chan())
    run = app.scripting.start(
        "m = canbus.wait_for('EngineData', timeout=2)\n"
        "canbus.log('rpm', round(canbus.decode(m)['EngineSpeed']))\n"
        "canbus.send(0x321, '01 02')\n"
        "print('vin', canbus.uds.read_did(0xF190))\n", "t.py")
    assert wait_until(lambda: run.state.value != "Executando", 8)
    text = "\n".join(line.text for line in run.console)
    assert run.state.value == "Concluído", text
    assert "rpm" in text and "9BWZZZ377VT004251" in text
    run = app.scripting.start("while True:\n    x = 1\n", "loop.py")
    time.sleep(0.2)
    app.scripting.stop()
    assert wait_until(lambda: run.state.value == "Cancelado", 3)
    run = app.scripting.start("canbus.sleep(30)", "s.py")
    time.sleep(0.1)
    app.connection.disconnect("teste")
    assert wait_until(lambda: run.state.value == "Cancelado", 3)
