# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
import time
from pathlib import Path

import pytest

from canbus_studio.core.exceptions import ValidationError
from canbus_studio.core.message import CANMessage
from canbus_studio.hardware.adapters.virtual import TrafficSimulator
from canbus_studio.protocols.dbc import DbcDecoder, DbcEncoder, DbcManager, signal_bits
from canbus_studio.protocols.isotp import IsoTpChannel, IsoTpConfig
from canbus_studio.protocols.uds import (
    DemoProvider,
    DidCodec,
    DidDefinition,
    EcuSimulator,
    UdsClient,
    UdsProfile,
    XorProvider,
    format_dtc,
    nrc_text,
    parse_dtc,
)
from tests.helpers import VirtualRig

DEMO = Path(__file__).resolve().parents[2] / "src/canbus_studio/resources/dbc/canbus_studio_demo.dbc"


@pytest.fixture
def dbc():
    m = DbcManager()
    m.load(DEMO)
    return m


class TestDbc:
    def test_load_and_lookup(self, dbc):
        assert dbc.lookup(0x100, False).name == "EngineData"
        assert dbc.lookup(0x18FEF100, True).name == "BodyStatus"
        assert dbc.lookup(0x100, True) is None
        assert "EngineData.EngineSpeed" in dbc.signal_paths()
        assert "ECM" in dbc.node_names()

    def test_conflicts_and_priority(self, dbc, tmp_path):
        other = tmp_path / "other.dbc"
        other.write_text(DEMO.read_text(encoding="utf-8").replace("EngineData", "OtherEngine"), encoding="utf-8")
        dbc.load(other)
        assert dbc.lookup(0x100, False).name == "EngineData"
        assert any("0x100" in c.describe() for c in dbc.conflicts)
        dbc.move(other, -1)
        assert dbc.lookup(0x100, False).name == "OtherEngine"
        dbc.set_enabled(other, False)
        assert dbc.lookup(0x100, False).name == "EngineData"

    def test_encode_decode_roundtrip(self, dbc):
        enc, dec = DbcEncoder(dbc), DbcDecoder(dbc)
        msg = enc.encode("EngineData", {"EngineSpeed": 3000, "CoolantTemp": 90, "EngineState": "Running"})
        assert msg.arbitration_id == 0x100 and len(msg.data) == 8 and not msg.is_fd
        d = dec.decode(msg)
        vals = d.as_dict()
        assert vals["EngineSpeed"] == 3000 and vals["CoolantTemp"] == 90
        state = next(s for s in d.signals if s.name == "EngineState")
        assert state.label == "Running"
        fd = enc.encode("BatteryPackFD", {"PackVoltage": 400})
        assert fd.is_fd and fd.bitrate_switch and len(fd.data) == 64
        with pytest.raises(ValidationError):
            enc.encode("EngineData", {"CoolantTemp": 500})

    def test_simulator_matches_dbc(self, dbc):
        sim = TrafficSimulator()
        dec = DbcDecoder(dbc)
        for fn in (sim._engine, sim._dynamics, sim._body, sim._battery_fd, sim._mux):
            pm = fn(12.0)
            v = dec.decode_values(CANMessage.from_python_can(pm))
            assert v, fn.__name__
        rpm = dec.decode_values(CANMessage.from_python_can(sim._engine(12.0)))["EngineSpeed"]
        assert 700 < rpm < 3600

    def test_bit_layout(self, dbc):
        sig = dbc.message_by_name("EngineData").get_signal_by_name("EngineState")
        assert signal_bits(sig) == [48, 49]


def test_isotp_multiframe_classic_and_fd():
    for fd, size in ((False, 300), (True, 1000)):
        rig = VirtualRig(fd=fd)
        try:
            a_cfg = IsoTpConfig(tx_id=0x700, rx_id=0x708, can_fd=fd, tx_data_length=64 if fd else 8,
                                bitrate_switch=fd)
            b_cfg = IsoTpConfig(tx_id=0x708, rx_id=0x700, can_fd=fd, tx_data_length=64 if fd else 8)
            # O nó B fica em outro barramento virtual do mesmo canal
            peer = VirtualRig(fd=fd, channel=rig.channel)
            try:
                a = IsoTpChannel(a_cfg, rig.dispatcher, rig.send, "a")
                b = IsoTpChannel(b_cfg, peer.dispatcher, peer.send, "b")
                a.start()
                b.start()
                payload = bytes(i & 0xFF for i in range(size))
                a.send(payload)
                assert b.recv(3.0) == payload
                a.stop()
                b.stop()
            finally:
                peer.close()
        finally:
            rig.close()


def test_dtc_helpers():
    assert format_dtc(0x030100) == "P0301-00"
    assert format_dtc(0xC10000, with_ftb=False) == "U0100"
    assert parse_dtc("B1234-00") == 0x923400
    assert "securityAccessDenied" in nrc_text(0x33)
    d = DidDefinition(did=0x100, name="T", codec=DidCodec.UINT16, scale=0.1, unit="V")
    assert d.decode(b"\x00\x64") == "10 V" and d.encode("10") == b"\x00\x64"
    assert XorProvider(b"\xFF").compute_key(1, b"\x0F") == b"\xF0"


def test_uds_against_simulator():
    rig = VirtualRig()
    ecu = EcuSimulator(channel=rig.channel)
    ecu.start()
    client = UdsClient(UdsProfile(), rig.dispatcher, rig.send,
                       {0xF190: DidDefinition(did=0xF190, name="VIN", codec=DidCodec.ASCII)})
    log = []
    client.on_pdu = lambda d, b: log.append((d, b))
    client.open()
    try:
        r = client.read_did(0xF190)
        assert r.positive and "9BWZZZ377VT004251" in r.message
        assert client.read_did(0x0200).data["raw"] == bytes(range(32))  # multi-frame
        r = client.write_did(0xF198, b"TEST")
        assert not r.positive and r.nrc == 0x7F
        assert client.change_session(0x03).positive
        seed, key = client.unlock(0x01, DemoProvider())
        assert seed.positive and key.positive
        assert client.write_did(0xF198, b"BENCH001").positive
        dtcs = client.read_dtc_by_status(0xFF)
        assert dtcs.positive and "P0301-00" in [d.sae for d in dtcs.data["dtcs"]]
        assert client.read_dtc_count(0x08).data["count"] == 4
        snap = client.read_dtc_snapshot(0x030100)
        assert snap.positive and snap.data["records"]
        assert client.read_dtc_extended(0x030100).positive
        assert client.routine_control(0xFF00, 1).positive
        assert client.tester_present(suppress=True).positive
        assert client.tester_present(suppress=False).positive
        assert client.tester_present(suppress=True, functional=True).positive
        raw = client.raw_request(bytes([0x22, 0xF1, 0x87]))
        assert raw.positive and raw.response.startswith(b"\x62\xF1\x87")
        raw = client.raw_request(bytes([0x85, 0x01]))
        assert raw.nrc == 0x11
        func = client.raw_request(bytes([0x22, 0xF1, 0x90]), functional=True)
        assert func.positive
        assert client.clear_dtc().positive
        assert client.read_dtc_count(0xFF).data["count"] == 0
        assert client.ecu_reset(0x01).positive
        assert any(d == "TX" for d, _ in log) and any(d == "RX" for d, _ in log)
    finally:
        client.close()
        ecu.stop()
        rig.close()
    time.sleep(0.05)


@pytest.mark.parametrize("encoding", ["utf-8", "cp1252", "utf-8-sig"])
def test_dbc_comment_encoding_detected(tmp_path, encoding):
    """Comentários acentuados devem ser lidos corretamente em DBCs UTF-8 e cp1252 (Vector)."""
    text = (
        'VERSION ""\n\nNS_ :\n\nBS_:\n\nBU_: ECU\n\n'
        'BO_ 256 Motor: 8 ECU\n SG_ Rotacao : 0|16@1+ (1,0) [0|65535] "rpm" Vector__XXX\n\n'
        'CM_ BO_ 256 "Pressão — ciclo";\n'
    )
    path = tmp_path / f"enc_{encoding}.dbc"
    path.write_bytes(text.encode(encoding))
    m = DbcManager()
    m.load(path)
    assert m.message_by_name("Motor").comment == "Pressão — ciclo"
