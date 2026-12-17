# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
import pytest

from canbus_studio.core.message import CANMessage
from canbus_studio.infrastructure.database import Database, Repositories, migrate
from canbus_studio.infrastructure.file_formats import (
    LogFormat,
    convert_log,
    create_writer,
    read_log,
)
from canbus_studio.infrastructure.storage.paths import RunMode, resolve_paths


@pytest.fixture
def repos(tmp_path):
    db = Database(tmp_path / "t.db")
    assert migrate(db) == 1
    assert migrate(db) == 1  # idempotente
    yield Repositories(db)
    db.close()


def frames():
    return [
        CANMessage(0x100, bytes(range(8)), timestamp=1000.0),
        CANMessage(0x18FF00F1, bytes(range(64)), timestamp=1000.01, is_extended_id=True,
                   is_fd=True, bitrate_switch=True),
        CANMessage(0x321, b"\xAA\xBB", timestamp=1000.02, is_rx=False),
        CANMessage(0x7DF, b"", timestamp=1000.03, is_remote_frame=True, dlc=8),
    ]


def test_settings_and_profiles(repos):
    repos.settings.set("theme", {"name": "dark"})
    assert repos.settings.get("theme") == {"name": "dark"}
    assert repos.settings.get("missing", 5) == 5
    pid = repos.hardware_profiles.insert({"name": "Bancada", "backend": "virtual", "channel": "vcan0"})
    dup = repos.hardware_profiles.duplicate(pid)
    assert repos.hardware_profiles.get(dup)["name"] == "Bancada (cópia)"
    repos.hardware_profiles.update(pid, {"bitrate": 250000})
    assert repos.hardware_profiles.get(pid)["bitrate"] == 250000


def test_sessions_history_dbc(repos):
    sid = repos.sessions.insert({"session_name": "s", "start_time": 1.0, "status": "RECORDING"})
    assert repos.sessions.mark_stale_recordings() == 1
    assert repos.sessions.get(sid)["status"] == "ERROR"
    repos.tx_history.add_many([{"timestamp": 1.0, "can_id": 1, "source": "MANUAL", "result": "OK"}] * 3)
    assert len(repos.tx_history.recent()) == 3
    a = repos.dbc_files.upsert({"file_path": "x.dbc"})
    b = repos.dbc_files.upsert({"file_path": "x.dbc", "alias": "X"})
    assert a == b and repos.dbc_files.count() == 1


@pytest.mark.parametrize("fmt", list(LogFormat))
def test_writers_roundtrip(tmp_path, fmt):
    path = tmp_path / f"cap{fmt.extension}"
    w = create_writer(fmt, path)
    for m in frames():
        w.write(m)
    w.write_marker("pausa", 1000.015)
    w.close()
    out = list(read_log(path))
    assert len(out) == 4, fmt
    fd = out[1]
    assert fd.arbitration_id == 0x18FF00F1 and fd.is_extended_id and len(fd.data) == 64
    assert fd.is_fd and fd.bitrate_switch
    assert out[0].data == bytes(range(8))
    assert out[3].is_remote_frame
    if fmt in (LogFormat.CSV, LogFormat.SQLITE, LogFormat.ASC):
        assert out[2].is_rx is False


def test_csv_with_signals(tmp_path):
    w = create_writer(LogFormat.CSV, tmp_path / "s.csv",
                      signal_decoder=lambda m: {"__message__": "Eng", "RPM": 1500.0})
    w.write(frames()[0])
    w.close()
    text = (tmp_path / "s.csv").read_text(encoding="utf-8")
    assert "Eng" in text and "RPM=1500" in text
    assert len(list(read_log(tmp_path / "s.csv"))) == 1


def test_convert(tmp_path):
    src = tmp_path / "a.blf"
    w = create_writer(LogFormat.BLF, src)
    for m in frames():
        w.write(m)
    w.close()
    assert convert_log(src, tmp_path / "b.csv") == 4


def test_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("CANBUS_STUDIO_DATA_DIR", str(tmp_path / "d"))
    p = resolve_paths()
    assert p.mode is RunMode.DEVELOPMENT and p.captures_dir.is_dir() and p.logs_dir.is_dir()
