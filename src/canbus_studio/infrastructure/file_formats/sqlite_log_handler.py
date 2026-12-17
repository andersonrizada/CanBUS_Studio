# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Captura em SQLite estruturada, indexada e consultável (tabela ``can_frames``).

Também lê bancos gerados pelo ``python-can`` (tabela ``messages``).
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path

from canbus_studio.core.message import CANMessage
from canbus_studio.infrastructure.file_formats.base import LogFormat, LogWriter, SignalDecoder

SCHEMA = """
CREATE TABLE IF NOT EXISTS can_frames (
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    channel TEXT,
    is_rx INTEGER NOT NULL,
    can_id INTEGER NOT NULL,
    extended INTEGER NOT NULL,
    rtr INTEGER NOT NULL,
    err INTEGER NOT NULL,
    fd INTEGER NOT NULL,
    brs INTEGER NOT NULL,
    esi INTEGER NOT NULL,
    dlc INTEGER NOT NULL,
    data BLOB
);
CREATE TABLE IF NOT EXISTS markers (ts REAL NOT NULL, text TEXT);
CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT);
"""


class SqliteLogWriter(LogWriter):
    format = LogFormat.SQLITE
    BATCH = 2000

    def __init__(self, path: Path, signal_decoder: SignalDecoder | None = None) -> None:
        super().__init__(path, signal_decoder)
        if self.path.exists():
            self.path.unlink()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode = OFF")
        self._conn.execute("PRAGMA synchronous = OFF")
        self._conn.executescript(SCHEMA)
        self._batch: list[tuple] = []

    def write(self, msg: CANMessage) -> None:
        self._batch.append((
            msg.timestamp, msg.channel, int(msg.is_rx), msg.arbitration_id, int(msg.is_extended_id),
            int(msg.is_remote_frame), int(msg.is_error_frame), int(msg.is_fd), int(msg.bitrate_switch),
            int(msg.error_state_indicator), msg.dlc, msg.data,
        ))
        self.count += 1
        if len(self._batch) >= self.BATCH:
            self.flush()

    def write_marker(self, text: str, timestamp: float) -> None:
        self._conn.execute("INSERT INTO markers(ts, text) VALUES (?, ?)", (timestamp, text))

    def set_metadata(self, meta: dict[str, object]) -> None:
        self._conn.executemany(
            "INSERT OR REPLACE INTO metadata(key, value) VALUES (?, ?)",
            [(k, json.dumps(v, ensure_ascii=False, default=str)) for k, v in meta.items()],
        )
        self._conn.commit()

    def flush(self) -> None:
        if self._batch:
            self._conn.executemany(
                "INSERT INTO can_frames(ts, channel, is_rx, can_id, extended, rtr, err, fd, brs, esi, dlc, data)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                self._batch,
            )
            self._batch.clear()
        self._conn.commit()

    def close(self) -> None:
        try:
            self.flush()
            self._conn.execute("CREATE INDEX IF NOT EXISTS ix_frames_id ON can_frames(can_id)")
            self._conn.execute("CREATE INDEX IF NOT EXISTS ix_frames_ts ON can_frames(ts)")
            self._conn.commit()
        finally:
            self._conn.close()


def read_sqlite(path: Path) -> Iterator[CANMessage]:
    conn = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "can_frames" in tables:
            cur = conn.execute(
                "SELECT ts, channel, is_rx, can_id, extended, rtr, err, fd, brs, esi, dlc, data "
                "FROM can_frames ORDER BY id"
            )
            for ts, ch, rx, cid, ext, rtr, err, fd, brs, esi, dlc, data in cur:
                yield CANMessage(
                    arbitration_id=cid, data=bytes(data or b""), timestamp=ts, is_extended_id=bool(ext),
                    is_remote_frame=bool(rtr), is_error_frame=bool(err), is_fd=bool(fd),
                    bitrate_switch=bool(brs), error_state_indicator=bool(esi), is_rx=bool(rx),
                    dlc=dlc, channel=ch or "",
                )
        elif "messages" in tables:  # python-can SqliteWriter
            cur = conn.execute("SELECT ts, arbitration_id, extended, remote, error, dlc, data FROM messages")
            for ts, cid, ext, rtr, err, dlc, data in cur:
                yield CANMessage(
                    arbitration_id=cid, data=bytes(data or b""), timestamp=ts, is_extended_id=bool(ext),
                    is_remote_frame=bool(rtr), is_error_frame=bool(err), dlc=dlc,
                )
        else:
            raise ValueError("Banco SQLite não contém tabela de frames CAN ('can_frames' ou 'messages')")
    finally:
        conn.close()
