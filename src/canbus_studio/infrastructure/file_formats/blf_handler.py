# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Vector Binary Logging Format (.blf) — leitura e escrita via python-can."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from canbus_studio.core.message import CANMessage
from canbus_studio.infrastructure.file_formats.base import (
    LogFormat,
    PythonCanWriter,
    read_python_can,
)


class BlfWriter(PythonCanWriter):
    format = LogFormat.BLF

    def _make(self):
        import can

        return can.BLFWriter(str(self.path))

    @property
    def size_bytes(self) -> int:
        # O BLF comprime em blocos; o tamanho em disco só cresce a cada bloco gravado.
        try:
            return self.path.stat().st_size + len(getattr(self._writer, "_buffer", b"") or b"")
        except OSError:
            return 0


def read_blf(path: Path) -> Iterator[CANMessage]:
    return read_python_can(path)
