# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Leitores e gravadores unificados: ASC, BLF, CSV, SQLite e MF4."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from canbus_studio.core.message import CANMessage
from canbus_studio.infrastructure.file_formats.asc_handler import AscWriter, read_asc
from canbus_studio.infrastructure.file_formats.base import LogFormat, LogWriter, SignalDecoder
from canbus_studio.infrastructure.file_formats.blf_handler import BlfWriter, read_blf
from canbus_studio.infrastructure.file_formats.csv_handler import CsvWriter, read_csv
from canbus_studio.infrastructure.file_formats.mf4_handler import Mf4Writer, read_mf4
from canbus_studio.infrastructure.file_formats.sqlite_log_handler import (
    SqliteLogWriter,
    read_sqlite,
)

WRITERS: dict[LogFormat, type[LogWriter]] = {
    LogFormat.ASC: AscWriter,
    LogFormat.BLF: BlfWriter,
    LogFormat.CSV: CsvWriter,
    LogFormat.SQLITE: SqliteLogWriter,
    LogFormat.MF4: Mf4Writer,
}

READERS = {
    LogFormat.ASC: read_asc,
    LogFormat.BLF: read_blf,
    LogFormat.CSV: read_csv,
    LogFormat.SQLITE: read_sqlite,
    LogFormat.MF4: read_mf4,
}

OPEN_FILTER = "Capturas CAN (*.asc *.blf *.csv *.sqlite *.db *.mf4);;Todos os arquivos (*.*)"


def create_writer(fmt: LogFormat, path: Path, signal_decoder: SignalDecoder | None = None) -> LogWriter:
    return WRITERS[fmt](Path(path), signal_decoder)


def read_log(path: str | Path) -> Iterator[CANMessage]:
    """Itera os frames de qualquer captura suportada, detectando o formato pela extensão."""
    p = Path(path)
    return READERS[LogFormat.from_path(p)](p)


def convert_log(src: str | Path, dst: str | Path) -> int:
    """Converte uma captura entre formatos; retorna o número de frames."""
    writer = create_writer(LogFormat.from_path(dst), Path(dst))
    try:
        for m in read_log(src):
            writer.write(m)
    finally:
        writer.close()
    return writer.count


__all__ = ["OPEN_FILTER", "LogFormat", "LogWriter", "convert_log", "create_writer", "read_log"]
