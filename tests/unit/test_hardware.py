# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
import time

import can
import pytest

from canbus_studio.core.capabilities import CapabilityState
from canbus_studio.core.configuration import CANConfiguration, Protocol
from canbus_studio.core.exceptions import CanStudioError, ConfigurationError, DriverMissingError
from canbus_studio.hardware import AdapterManager
from canbus_studio.hardware.adapters.virtual import TrafficSimulator, pack_le
from canbus_studio.hardware.driver_checker import check_dlls, libusb_status


@pytest.fixture(scope="module")
def mgr():
    return AdapterManager()


def test_registry_has_all_vendors(mgr):
    keys = set(mgr.registry.keys())
    assert {"virtual", "pcan", "kvaser", "vector", "ixxat", "candle", "gs_usb", "canalystii", "slcan"} <= keys
    for a, _ok, _reason in mgr.registry.available():
        caps = mgr.capabilities(a.key)
        assert all(isinstance(s, CapabilityState) for _k, _l, s in caps.items())


def test_driver_checker():
    st = check_dlls(("definitely_missing_dll_123.dll",), "instale")
    assert not st.ok and st.missing == ["definitely_missing_dll_123.dll"]
    assert check_dlls(("kernel32.dll",)).ok
    assert libusb_status().ok


def test_kwargs_per_vendor(mgr):
    fd = CANConfiguration(adapter="pcan", channel="PCAN_USBBUS1", protocol=Protocol.FD,
                          bitrate=500_000, data_bitrate=2_000_000, listen_only=True)
    kw = mgr.adapter("pcan").build_bus_kwargs(fd)
    assert isinstance(kw["timing"], can.BitTimingFd) and kw["state"] == can.BusState.PASSIVE
    kw = mgr.adapter("kvaser").build_bus_kwargs(fd.model_copy(update={"adapter": "kvaser", "channel": "0"}))
    assert kw["channel"] == 0 and kw["fd"] and kw["driver_mode"] is False
    with pytest.raises(ConfigurationError):
        mgr.adapter("slcan").validate(CANConfiguration(adapter="slcan", channel="COM3", bitrate=800_000))
    with pytest.raises(ConfigurationError):
        mgr.adapter("gs_usb").validate(CANConfiguration(adapter="gs_usb", channel="0", protocol=Protocol.FD))


def test_missing_driver_is_translated(mgr):
    cfg = CANConfiguration(adapter="vector", channel="0")
    with pytest.raises(CanStudioError) as ei:
        mgr.open_bus(cfg)
    if not mgr.adapter("vector").driver_status().ok:
        assert isinstance(ei.value, DriverMissingError) and "vector" in ei.value.hint.lower()


def test_virtual_open_and_simulator(mgr):
    bus, adapter, caps = mgr.open_bus(CANConfiguration(adapter="virtual", channel="vt_sim",
                                                       protocol=Protocol.FD))
    sim = TrafficSimulator("vt_sim", fd=True)
    sim.start()
    try:
        ids = set()
        deadline = time.time() + 1.5
        while time.time() < deadline and len(ids) < 6:
            m = bus.recv(0.1)
            if m:
                ids.add(m.arbitration_id)
        assert {0x100, 0x200, 0x300, 0x400, 0x18FEF100, 0x500} <= ids
        assert caps.can_fd is CapabilityState.SUPPORTED and not adapter.is_physical
    finally:
        sim.stop()
        bus.shutdown()


def test_pack_le_signed():
    buf = bytearray(2)
    pack_le(buf, 0, 16, -1)
    assert buf == b"\xff\xff"
