# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
import threading
import time

import pytest

from canbus_studio.core.configuration import CANConfiguration, Protocol, format_bitrate
from canbus_studio.core.dispatcher import BoundedQueue, BusDispatcher
from canbus_studio.core.events import EventBus, Notification
from canbus_studio.core.exceptions import ValidationError
from canbus_studio.core.filters import (
    FilterKind,
    FilterMode,
    FilterRule,
    FilterSet,
    build_hw_filters,
)
from canbus_studio.core.message import (
    CANMessage,
    dlc_to_length,
    length_to_dlc,
    pad_fd_payload,
    parse_can_id,
    parse_hex_payload,
    validate_frame,
)


def msg(i=0x100, data=b"\x01\x02", **kw):
    return CANMessage(arbitration_id=i, data=data, **kw)


class TestMessage:
    def test_parse_hex_variants(self):
        assert parse_hex_payload("01 02 0a") == b"\x01\x02\x0a"
        assert parse_hex_payload("0x01,0x02") == b"\x01\x02"
        assert parse_hex_payload("") == b""
        with pytest.raises(ValidationError):
            parse_hex_payload("123")
        with pytest.raises(ValidationError):
            parse_hex_payload("GG")

    def test_parse_id(self):
        assert parse_can_id("7FF") == 0x7FF
        assert parse_can_id("0x18FF00F1") == 0x18FF00F1
        assert parse_can_id("d100") == 100

    @pytest.mark.parametrize("cid,ext,ok", [(0x7FF, False, True), (0x800, False, False),
                                            (0x1FFFFFFF, True, True), (0x20000000, True, False)])
    def test_id_ranges(self, cid, ext, ok):
        if ok:
            validate_frame(can_id=cid, extended=ext, data=b"", is_fd=False)
        else:
            with pytest.raises(ValidationError):
                validate_frame(can_id=cid, extended=ext, data=b"", is_fd=False)

    def test_classic_length_and_brs(self):
        with pytest.raises(ValidationError):
            validate_frame(can_id=1, extended=False, data=bytes(9), is_fd=False)
        with pytest.raises(ValidationError):
            validate_frame(can_id=1, extended=False, data=b"", is_fd=False, bitrate_switch=True)

    def test_fd_lengths(self):
        for n in (0, 8, 12, 64):
            validate_frame(can_id=1, extended=False, data=bytes(n), is_fd=True, bitrate_switch=True)
        with pytest.raises(ValidationError):
            validate_frame(can_id=1, extended=False, data=bytes(9), is_fd=True)
        with pytest.raises(ValidationError):
            validate_frame(can_id=1, extended=False, data=bytes(8), is_fd=True, fd_enabled=False)

    def test_rtr(self):
        validate_frame(can_id=1, extended=False, data=b"", is_fd=False, is_remote=True, dlc=8)
        with pytest.raises(ValidationError):
            validate_frame(can_id=1, extended=False, data=b"\x00", is_fd=False, is_remote=True)

    def test_dlc_helpers(self):
        assert dlc_to_length(9) == 12
        assert length_to_dlc(13) == 10
        assert len(pad_fd_payload(bytes(9))) == 12

    def test_python_can_roundtrip(self):
        m = msg(0x18FF00F1, bytes(range(12)), is_extended_id=True, is_fd=True, bitrate_switch=True)
        back = CANMessage.from_python_can(m.to_python_can())
        assert back.arbitration_id == m.arbitration_id and back.data == m.data
        assert back.is_fd and back.bitrate_switch and back.is_extended_id
        assert m.flags == ["FD", "BRS"] and m.id_text() == "18FF00F1"


class TestFilters:
    def test_groups_and_exclusion(self):
        fs = FilterSet(rules=[
            FilterRule(kind=FilterKind.ID_RANGE, id_min=0x100, id_max=0x1FF),
            FilterRule(kind=FilterKind.ID_LIST, ids=[0x300]),
            FilterRule(kind=FilterKind.DIRECTION, direction="RX"),
            FilterRule(kind=FilterKind.ID_LIST, ids=[0x150], mode=FilterMode.EXCLUDE),
        ])
        pred = fs.compile()
        # Intervalo e lista são tipos diferentes -> E lógico
        assert not pred(msg(0x120))
        fs.rules[1].enabled = False
        pred = fs.compile()
        assert pred(msg(0x120))
        assert not pred(msg(0x150))
        assert not pred(msg(0x120, is_rx=False))
        assert not pred(msg(0x300))

    def test_mask_payload_dbc(self):
        m = FilterRule(kind=FilterKind.MASK, can_id=0x100, can_mask=0x700)
        assert m.matches(msg(0x1AB)) and not m.matches(msg(0x2AB))
        p = FilterRule(kind=FilterKind.PAYLOAD, byte_offset=1, byte_value=0x02, byte_mask=0x0F)
        assert p.matches(msg(data=b"\x00\xF2")) and not p.matches(msg(data=b"\x00"))
        d = FilterRule(kind=FilterKind.DBC_MESSAGE, names=["EngineData"])
        assert d.matches(msg(), lambda _m: ("EngineData", ["ECM"]))
        assert not d.matches(msg(), None)

    def test_empty_set_is_zero_cost(self):
        assert FilterSet().compile() is None

    def test_hw_filters(self):
        out = build_hw_filters([FilterRule(kind=FilterKind.ID_LIST, ids=[0x100, 0x18FF00F1])])
        assert out[0]["can_mask"] == 0x7FF and out[1]["extended"] is True
        with pytest.raises(ValueError):
            build_hw_filters([FilterRule(kind=FilterKind.PAYLOAD)])
        assert build_hw_filters([]) is None


class TestDispatcher:
    def test_bounded_queue_drops(self):
        q = BoundedQueue(3)
        for i in range(5):
            q.put(i)
        assert q.dropped == 2 and q.drain() == [0, 1, 2] and q.peak == 3

    def test_blocking_get(self):
        q = BoundedQueue(10)
        threading.Timer(0.05, q.put, args=(42,)).start()
        assert q.get(timeout=1.0) == 42
        assert q.get(timeout=0.01) is None

    def test_dispatch_to_independent_queues(self):
        d = BusDispatcher()
        fast = d.subscribe("fast", 1000)
        slow = d.subscribe("slow", 2, predicate=lambda m: m.arbitration_id != 0x7)
        seen = []
        d.add_callback(seen.append)
        for i in range(10):
            d.dispatch(msg(i))
        assert len(fast.drain()) == 10
        assert len(slow.drain()) == 2 and slow.dropped == 7  # 0x7 filtrado, não descartado
        assert d.rx_count == 10 and len(seen) == 10
        assert {h.name for h in d.health()} == {"fast", "slow"}

    def test_python_can_entry(self):
        import can
        d = BusDispatcher()
        d.channel_label = "vcan0"
        s = d.subscribe("x")
        d(can.Message(arbitration_id=0x123, data=b"\x01"))
        m = s.get(0)
        assert m.channel == "vcan0" and m.is_rx


def test_event_bus():
    bus = EventBus()
    got = []
    unsub = bus.subscribe(Notification, got.append)
    bus.subscribe(Notification, lambda e: 1 / 0)  # handler defeituoso é isolado
    bus.notify("olá")
    unsub()
    bus.notify("ignorado")
    assert [e.text for e in got] == ["olá"]


def test_configuration():
    cfg = CANConfiguration(protocol=Protocol.FD, bitrate=500_000, data_bitrate=2_000_000)
    assert cfg.is_fd and "2 Mbit/s" in cfg.summary()
    with pytest.raises(ValueError):
        CANConfiguration(protocol=Protocol.FD, bitrate=1_000_000, data_bitrate=500_000)
    assert format_bitrate(125_000) == "125 kbit/s"
    assert time.time() > 0
