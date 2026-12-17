# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""CSV tabular do CANBUS Studio (preserva direção, FD/BRS/ESI e sinais DBC opcionais).

Também lê o CSV nativo do python-can (``timestamp,arbitration_id,extended,remote,error,dlc,data``).
"""

from __future__ import annotations

import base64
import csv
from collections.abc import Iterator
from pathlib import Path

from canbus_studio.core.message import CANMessage
from canbus_studio.infrastructure.file_formats.base import LogFormat, LogWriter, SignalDecoder

HEADER = ["timestamp", "channel", "direction", "id", "extended", "type", "fd", "brs", "esi",
          "dlc", "data"]


def _fmt_signals(values: dict[str, object]) -> str:
    parts = []
    for k, v in values.items():
        if isinstance(v, float):
            parts.append(f"{k}={v:.6g}")
        else:
            parts.append(f"{k}={v}")
    return "; ".join(parts)


class CsvWriter(LogWriter):
    format = LogFormat.CSV

    def __init__(self, path: Path, signal_decoder: SignalDecoder | None = None) -> None:
        super().__init__(path, signal_decoder)
        self._fh = open(self.path, "w", newline="", encoding="utf-8")  # noqa: SIM115
        self._csv = csv.writer(self._fh)
        header = HEADER + (["message", "signals"] if signal_decoder else [])
        self._csv.writerow(header)

    def write(self, msg: CANMessage) -> None:
        row: list[object] = [
            f"{msg.timestamp:.6f}",
            msg.channel,
            msg.direction.value,
            f"{msg.arbitration_id:X}",
            int(msg.is_extended_id),
            msg.frame_type.value,
            int(msg.is_fd),
            int(msg.bitrate_switch),
            int(msg.error_state_indicator),
            msg.dlc,
            msg.data.hex(" ").upper(),
        ]
        if self.signal_decoder is not None:
            decoded = None
            try:
                decoded = self.signal_decoder(msg)
            except Exception:
                decoded = None
            if decoded:
                name = str(decoded.pop("__message__", ""))
                row += [name, _fmt_signals(decoded)]
            else:
                row += ["", ""]
        self._csv.writerow(row)
        self.count += 1

    def write_marker(self, text: str, timestamp: float) -> None:
        # Linha de marcador: mantém as colunas, tipo "MARKER" (ignorada pelo leitor)
        self._csv.writerow([f"{timestamp:.6f}", "", "", "", "", "MARKER", "", "", "", "", text])

    def flush(self) -> None:
        self._fh.flush()

    def close(self) -> None:
        if not self._fh.closed:
            self._fh.close()


def read_csv(path: Path) -> Iterator[CANMessage]:
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if header is None:
            return
        cols = [h.strip().lower() for h in header]
        if "direction" in cols and "id" in cols:
            idx = {c: i for i, c in enumerate(cols)}
            for row in reader:
                if not row or row[idx["type"]] == "MARKER":
                    continue
                kind = row[idx["type"]]
                data = bytes.fromhex(row[idx["data"]]) if row[idx["data"]].strip() else b""
                yield CANMessage(
                    arbitration_id=int(row[idx["id"]], 16),
                    data=data,
                    timestamp=float(row[idx["timestamp"]]),
                    is_extended_id=row[idx["extended"]] == "1",
                    is_fd=row[idx["fd"]] == "1",
                    bitrate_switch=row[idx["brs"]] == "1",
                    error_state_indicator=row[idx["esi"]] == "1",
                    is_remote_frame=kind == "RTR",
                    is_error_frame=kind == "ERR",
                    is_rx=row[idx["direction"]] != "TX",
                    dlc=int(row[idx["dlc"]] or len(data)),
                    channel=row[idx["channel"]],
                )
        elif "arbitration_id" in cols:  # formato python-can
            idx = {c: i for i, c in enumerate(cols)}
            for row in reader:
                if not row:
                    continue
                data = base64.b64decode(row[idx["data"]]) if row[idx["data"]] else b""
                yield CANMessage(
                    arbitration_id=int(row[idx["arbitration_id"]], 0),
                    data=data,
                    timestamp=float(row[idx["timestamp"]]),
                    is_extended_id=row[idx["extended"]] == "1",
                    is_remote_frame=row[idx["remote"]] == "1",
                    is_error_frame=row[idx["error"]] == "1",
                    dlc=int(row[idx["dlc"]]),
                )
        else:
            raise ValueError("CSV não reconhecido: cabeçalho deve conter 'id'/'direction' ou 'arbitration_id'")
