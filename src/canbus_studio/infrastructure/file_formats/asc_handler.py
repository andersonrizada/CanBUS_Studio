# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Vector ASCII (.asc) — leitura e escrita via python-can."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from canbus_studio.core.message import CANMessage
from canbus_studio.infrastructure.file_formats.base import (
    LogFormat,
    PythonCanWriter,
    read_python_can,
)


class AscWriter(PythonCanWriter):
    format = LogFormat.ASC

    def _make(self):
        import can

        return can.ASCWriter(str(self.path))


def read_asc(path: Path) -> Iterator[CANMessage]:
    return read_python_can(path)
