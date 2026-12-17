# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Contrato comum dos gravadores/leitores de captura e registro de formatos."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator
from enum import StrEnum
from pathlib import Path

from canbus_studio.core.message import CANMessage

# Função opcional para incluir sinais DBC decodificados (ex.: coluna ``signals`` do CSV)
SignalDecoder = Callable[[CANMessage], dict[str, object] | None]


class LogFormat(StrEnum):
    ASC = "ASC"
    BLF = "BLF"
    CSV = "CSV"
    SQLITE = "SQLite"
    MF4 = "MF4"

    @property
    def extension(self) -> str:
        return {
            LogFormat.ASC: ".asc",
            LogFormat.BLF: ".blf",
            LogFormat.CSV: ".csv",
            LogFormat.SQLITE: ".sqlite",
            LogFormat.MF4: ".mf4",
        }[self]

    @classmethod
    def from_path(cls, path: str | Path) -> LogFormat:
        ext = Path(path).suffix.lower()
        mapping = {".asc": cls.ASC, ".blf": cls.BLF, ".csv": cls.CSV, ".sqlite": cls.SQLITE,
                   ".db": cls.SQLITE, ".sqlite3": cls.SQLITE, ".mf4": cls.MF4, ".mdf": cls.MF4}
        if ext not in mapping:
            raise ValueError(f"Formato de arquivo não suportado: {ext or '(sem extensão)'}")
        return mapping[ext]


class LogWriter(ABC):
    format: LogFormat

    def __init__(self, path: Path, signal_decoder: SignalDecoder | None = None) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.signal_decoder = signal_decoder
        self.count = 0

    @abstractmethod
    def write(self, msg: CANMessage) -> None: ...

    def write_marker(self, text: str, timestamp: float) -> None:  # noqa: B027 - opcional
        """Grava um marcador/comentário quando o formato suportar."""

    def flush(self) -> None:  # noqa: B027 - opcional
        pass

    @abstractmethod
    def close(self) -> None: ...

    @property
    def size_bytes(self) -> int:
        try:
            return self.path.stat().st_size
        except OSError:
            return 0


class PythonCanWriter(LogWriter):
    """Adaptador para os gravadores nativos do ``python-can`` (ASC, BLF, MF4)."""

    def _make(self):  # pragma: no cover - sobrescrito
        raise NotImplementedError

    def __init__(self, path: Path, signal_decoder: SignalDecoder | None = None) -> None:
        super().__init__(path, signal_decoder)
        self._writer = self._make()

    def write(self, msg: CANMessage) -> None:
        pmsg = msg.to_python_can()
        pmsg.channel = None  # os formatos Vector esperam canal numérico
        self._writer.on_message_received(pmsg)
        self.count += 1

    def write_marker(self, text: str, timestamp: float) -> None:
        log_event = getattr(self._writer, "log_event", None)
        if log_event is not None:
            try:
                log_event(text, timestamp)
            except Exception:  # marcador é best-effort
                pass

    def flush(self) -> None:
        f = getattr(self._writer, "file", None)
        if f is not None and hasattr(f, "flush"):
            try:
                f.flush()
            except Exception:
                pass

    def close(self) -> None:
        self._writer.stop()


def read_python_can(path: Path) -> Iterator[CANMessage]:
    import can

    channel_name = ""
    with can.LogReader(str(path)) as reader:
        for m in reader:
            cm = CANMessage.from_python_can(m, channel_name)
            yield cm
