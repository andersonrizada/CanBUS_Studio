# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Modelos Qt virtuais do Monitor: Trace (tabela) e Fixed/Overwrite (árvore com sinais DBC)."""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any

from PySide6.QtCore import QAbstractItemModel, QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor

from canbus_studio.core.message import CANMessage, format_ascii, format_can_id
from canbus_studio.services.monitor_service import MonitorService
from canbus_studio.ui import theme

DATA_ROLE = Qt.ItemDataRole.UserRole + 1  # retorna o CANMessage
DIFF_ROLE = Qt.ItemDataRole.UserRole + 2  # retorna lista de idades (s) de alteração por byte

# Papéis efetivamente respondidos: os demais retornam imediatamente (o Qt consulta ~10 papéis por célula)
_ROLES = frozenset({Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ForegroundRole,
                    Qt.ItemDataRole.TextAlignmentRole, DATA_ROLE, DIFF_ROLE, Qt.ItemDataRole.ToolTipRole})


class DisplayOptions:
    def __init__(self) -> None:
        self.decimal_ids = False
        self.absolute_time = False
        self.show_ascii = False
        self.diff_ms = 800
        self.t0 = time.time()


class _SummaryCache:
    """Cache de resumos DBC por objeto de mensagem (evita decodificar a cada repaint)."""

    def __init__(self, decoder: Any) -> None:
        self.decoder = decoder
        self._cache: dict[int, tuple[CANMessage, str]] = {}
        self._gen = -1

    def get(self, msg: CANMessage) -> str:
        if self.decoder is None:
            return ""
        gen = self.decoder.manager.generation
        if gen != self._gen:
            self._cache.clear()
            self._gen = gen
        key = id(msg)
        hit = self._cache.get(key)
        if hit is not None and hit[0] is msg:
            return hit[1]
        d = self.decoder.decode(msg)
        text = d.summary(5) if d else ""
        if len(self._cache) > 5000:
            self._cache.clear()
        self._cache[key] = (msg, text)
        return text


def time_text(msg: CANMessage, opts: DisplayOptions) -> str:
    if opts.absolute_time:
        return datetime.fromtimestamp(msg.timestamp).strftime("%H:%M:%S.%f")[:-3]
    return f"{msg.timestamp - opts.t0:12.6f}"


def data_text(msg: CANMessage, opts: DisplayOptions) -> str:
    if msg.is_remote_frame:
        return f"(RTR DLC={msg.dlc})"
    if msg.is_error_frame:
        return "ERROR FRAME " + msg.hex_data()
    txt = msg.hex_data()
    if opts.show_ascii and msg.data:
        txt += "   |" + format_ascii(msg.data) + "|"
    return txt


TRACE_COLUMNS = ["#", "Tempo (s)", "Δt (ms)", "Dir", "ID", "Fmt", "Tipo", "Len", "Dados (Hex)", "Flags", "Bus",
                 "Mensagem / Sinais (DBC)"]


class TraceModel(QAbstractTableModel):
    def __init__(self, service: MonitorService, opts: DisplayOptions, decoder: Any) -> None:
        super().__init__()
        self.service = service
        self.opts = opts
        self.summaries = _SummaryCache(decoder)
        self._rows = 0
        self._buf = service.active_trace()
        self._total = 0

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else self._rows

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return len(TRACE_COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return TRACE_COLUMNS[section]
        return None

    def entry(self, row: int):
        if 0 <= row < self._rows and row < len(self._buf):
            return self._buf[row]
        return None

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if role not in _ROLES:
            return None
        e = self.entry(index.row())
        if e is None:
            return None
        seq, m, dt = e
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return seq
            if col == 1:
                return time_text(m, self.opts)
            if col == 2:
                return f"{dt:9.3f}" if dt is not None else ""
            if col == 3:
                return m.direction.value
            if col == 4:
                return format_can_id(m.arbitration_id, m.is_extended_id, self.opts.decimal_ids)
            if col == 5:
                return m.format_label
            if col == 6:
                return m.frame_type.value
            if col == 7:
                return m.length
            if col == 8:
                return data_text(m, self.opts)
            if col == 9:
                return " ".join(m.flags)
            if col == 10:
                return m.channel
            if col == 11:
                return self.summaries.get(m)
        elif role == Qt.ItemDataRole.ForegroundRole:
            p = theme.current()
            if m.is_error_frame:
                return QColor(p.error)
            if col == 3:
                return QColor(p.rx if m.is_rx else p.tx)
            if col == 9 and m.is_fd:
                return QColor(p.cyan)
            if not m.is_rx and col in (4, 8):
                return QColor(p.tx)
        elif role == Qt.ItemDataRole.TextAlignmentRole and col in (0, 2, 7):
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        elif role == DATA_ROLE:
            return m
        return None

    def refresh(self) -> bool:
        """Sincroniza o modelo com o buffer; retorna True se houve novos dados."""
        buf = self.service.active_trace()
        if buf is not self._buf:
            self.beginResetModel()
            self._buf = buf
            self._rows = len(buf)
            self._total = buf.total
            self.endResetModel()
            return True
        n = len(buf)
        total = buf.total
        if total == self._total and n == self._rows:
            return False
        if n < self._rows or total < self._total:  # limpeza
            self.beginResetModel()
            self._rows = n
            self._total = total
            self.endResetModel()
            return True
        if n > self._rows:
            self.beginInsertRows(QModelIndex(), self._rows, n - 1)
            self._rows = n
            self.endInsertRows()
        self._total = total
        if buf.evicted and n:
            # Buffer cheio: conteúdo deslocou — repinta as linhas existentes
            self.dataChanged.emit(self.index(0, 0), self.index(n - 1, len(TRACE_COLUMNS) - 1))
        return True


FIXED_COLUMNS = ["ID", "Fmt", "Dir", "Len", "Dados (Hex)", "Contagem", "Δt (ms)", "Freq (Hz)", "Flags", "Bus",
                 "Mensagem DBC"]
SIGNAL_COLUMNS = {0: "Sinal", 4: "Valor", 5: "Raw", 6: "Unidade"}


class FixedModel(QAbstractItemModel):
    """Árvore: linhas de nível superior por (bus, ID, formato) e filhos = sinais DBC decodificados."""

    def __init__(self, service: MonitorService, opts: DisplayOptions, decoder: Any) -> None:
        super().__init__()
        self.service = service
        self.opts = opts
        self.decoder = decoder
        self.keys: list[tuple[str, int, bool]] = []
        self._sort: tuple[int, bool] | None = None
        self._search = ""

    # -- estrutura
    def index(self, row: int, column: int, parent: QModelIndex = QModelIndex()) -> QModelIndex:
        if parent.isValid():
            return self.createIndex(row, column, parent.row() + 1)
        return self.createIndex(row, column, 0)

    def parent(self, index: QModelIndex) -> QModelIndex:  # type: ignore[override]
        if not index.isValid() or index.internalId() == 0:
            return QModelIndex()
        return self.createIndex(int(index.internalId()) - 1, 0, 0)

    def _definition(self, row: int):
        if self.decoder is None or not 0 <= row < len(self.keys):
            return None
        fr = self.service.fixed.get(self.keys[row])
        return self.decoder.message_definition(fr.msg) if fr else None

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        if not parent.isValid():
            return len(self.keys)
        if parent.internalId() != 0:
            return 0
        d = self._definition(parent.row())
        return len(d.signals) if d is not None else 0

    def hasChildren(self, parent: QModelIndex = QModelIndex()) -> bool:  # noqa: N802
        return self.rowCount(parent) > 0

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return len(FIXED_COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return FIXED_COLUMNS[section]
        return None

    def row_for(self, index: QModelIndex):
        if not index.isValid():
            return None
        r = index.row() if index.internalId() == 0 else int(index.internalId()) - 1
        if 0 <= r < len(self.keys):
            return self.service.fixed.get(self.keys[r])
        return None

    # -- dados
    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if role not in _ROLES or not index.isValid():
            return None
        if index.internalId() != 0:
            return self._signal_data(index, role)
        fr = self.row_for(index)
        if fr is None:
            return None
        m = fr.msg
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return format_can_id(m.arbitration_id, m.is_extended_id, self.opts.decimal_ids)
            if col == 1:
                return m.format_label
            if col == 2:
                return m.direction.value
            if col == 3:
                return m.length
            if col == 4:
                return data_text(m, self.opts)
            if col == 5:
                return fr.count
            if col == 6:
                return f"{fr.dt_ms:9.3f}" if fr.dt_ms is not None else ""
            if col == 7:
                hz = fr.hz
                return f"{hz:8.2f}" if hz else ""
            if col == 8:
                return " ".join(m.flags)
            if col == 9:
                return m.channel
            if col == 10:
                d = self.decoder.message_definition(m) if self.decoder else None
                return d.name if d is not None else ""
        elif role == Qt.ItemDataRole.ForegroundRole:
            p = theme.current()
            if m.is_error_frame:
                return QColor(p.error)
            if col == 2:
                return QColor(p.rx if m.is_rx else p.tx)
            if col == 8 and m.is_fd:
                return QColor(p.cyan)
        elif role == Qt.ItemDataRole.TextAlignmentRole and col in (3, 5, 6, 7):
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        elif role == DATA_ROLE:
            return m
        elif role == DIFF_ROLE and col == 4:
            now = time.monotonic()
            return [now - t for t in fr.byte_changed_at]
        return None

    def _signal_data(self, index: QModelIndex, role):
        fr = self.row_for(index)
        if fr is None or self.decoder is None:
            return None
        if role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ForegroundRole, Qt.ItemDataRole.ToolTipRole):
            return None
        d = self.decoder.decode(fr.msg)
        if d is None:
            return None
        defn = self.decoder.message_definition(fr.msg)
        try:
            sig_def = defn.signals[index.row()]
        except (AttributeError, IndexError):
            return None
        sv = next((s for s in d.signals if s.name == sig_def.name), None)
        col = index.column()
        if role == Qt.ItemDataRole.ForegroundRole:
            if sv is None:
                return QColor(theme.current().text_muted)
            return QColor(theme.current().cyan) if col == 4 else None
        if role == Qt.ItemDataRole.ToolTipRole:
            return sig_def.comment or None
        if col == 0:
            return "  " + sig_def.name
        if sv is None:
            return "(multiplexado — ausente)" if col == 4 else None
        if col == 4:
            return sv.label if sv.label else (f"{sv.value:.6g}" if isinstance(sv.value, float) else str(sv.value))
        if col == 5:
            return str(sv.raw)
        if col == 6:
            return sv.unit
        return None

    # -- atualização
    def set_search_active(self, text: str) -> None:
        self._search = text
        self.rebuild()

    def rebuild(self) -> None:
        self.beginResetModel()
        self.keys = [k for k in self.service.fixed_order if self.service.fixed_matches(k)]
        if self._sort is not None:
            self._apply_sort()
        self.endResetModel()

    def refresh(self) -> bool:
        known = len(self.keys)
        order = self.service.fixed_order
        if len(order) < known or (not order and known):
            self.rebuild()
            return True
        seen = set(self.keys)
        new = [k for k in order if k not in seen and self.service.fixed_matches(k)] if len(order) != len(seen) else []
        if new:
            self.beginInsertRows(QModelIndex(), known, known + len(new) - 1)
            self.keys.extend(new)
            self.endInsertRows()
        return True

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        self._sort = (column, order == Qt.SortOrder.DescendingOrder)
        self.layoutAboutToBeChanged.emit()
        self._apply_sort()
        self.layoutChanged.emit()

    def _apply_sort(self) -> None:
        col, desc = self._sort
        fixed = self.service.fixed

        def key(k):
            fr = fixed[k]
            m = fr.msg
            return {
                0: (m.arbitration_id, m.is_extended_id), 1: m.is_extended_id, 2: m.is_rx, 3: m.length,
                4: m.data, 5: fr.count, 6: fr.dt_ms or 0.0, 7: fr.hz or 0.0, 8: m.is_fd, 9: m.channel,
                10: (self.decoder.message_definition(m).name if self.decoder and self.decoder.message_definition(m)
                     else "~"),
            }.get(col, 0)

        self.keys.sort(key=key, reverse=desc)
