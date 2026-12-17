# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""ASAM MDF4 (.mf4) — gravação/leitura no formato de bus logging (via python-can + asammdf)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from canbus_studio.core.message import CANMessage
from canbus_studio.infrastructure.file_formats.base import (
    LogFormat,
    PythonCanWriter,
    read_python_can,
)


class Mf4Writer(PythonCanWriter):
    format = LogFormat.MF4

    def _make(self):
        import can

        return can.MF4Writer(str(self.path))

    def flush(self) -> None:
        # O MF4Writer mantém buffers internos e grava no stop(); nada a fazer aqui.
        pass


def read_mf4(path: Path) -> Iterator[CANMessage]:
    return read_python_can(path)


def export_signals_mf4(path: Path, series: dict[str, tuple[list[float], list[float], str]]) -> None:
    """Exporta séries temporais de sinais físicos (nome -> (t, y, unidade)) para MF4."""
    import numpy as np
    from asammdf import MDF, Signal

    mdf = MDF(version="4.10")
    signals = [
        Signal(samples=np.asarray(y, dtype=float), timestamps=np.asarray(t, dtype=float), name=name, unit=unit)
        for name, (t, y, unit) in series.items() if len(t)
    ]
    if signals:
        mdf.append(signals, comment="CANBUS Studio — sinais decodificados")
    mdf.save(str(path), overwrite=True)
    mdf.close()
