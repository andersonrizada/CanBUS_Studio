# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Gerenciamento de múltiplos bancos de sinais (DBC/SYM/KCD/ARXML) via ``cantools``."""

from __future__ import annotations

import hashlib
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from canbus_studio.core.exceptions import ProtocolError


def detect_text_encoding(path: Path) -> str:
    """DBC/SYM não declaram codificação: UTF-8 (com ou sem BOM) se válido, senão cp1252 (padrão Vector)."""
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        return "cp1252"
    return "utf-8"

log = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = (".dbc", ".sym", ".kcd", ".arxml")
OPEN_FILTER = "Bancos de sinais (*.dbc *.sym *.kcd *.arxml);;Todos os arquivos (*.*)"


@dataclass
class DbcEntry:
    path: Path
    database: Any  # cantools.database.can.Database
    alias: str = ""
    enabled: bool = True
    checksum: str = ""
    warnings: list[str] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.alias or self.path.name

    @property
    def message_count(self) -> int:
        return len(self.database.messages)

    @property
    def signal_count(self) -> int:
        return sum(len(m.signals) for m in self.database.messages)

    @property
    def node_names(self) -> list[str]:
        return [n.name for n in self.database.nodes]


@dataclass
class IdConflict:
    frame_id: int
    extended: bool
    winner: str
    shadowed: list[str]

    def describe(self) -> str:
        fmt = f"0x{self.frame_id:08X}" if self.extended else f"0x{self.frame_id:03X}"
        return f"ID {fmt}: usando '{self.winner}' (ignorado em {', '.join(self.shadowed)})"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


class DbcManager:
    """Coleção ordenada de bancos; o primeiro arquivo habilitado vence em conflitos de ID."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._entries: list[DbcEntry] = []
        self._index: dict[tuple[int, bool], tuple[Any, DbcEntry]] = {}
        self._by_name: dict[str, tuple[Any, DbcEntry]] = {}
        self.conflicts: list[IdConflict] = []
        self.generation = 0  # incrementado a cada mudança (invalida caches)

    # ------------------------------------------------------------------ carregamento
    def load(self, path: str | Path, alias: str = "", enabled: bool = True) -> DbcEntry:
        import cantools

        p = Path(path)
        if p.suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise ProtocolError(
                f"Extensão não suportada: {p.suffix}",
                hint="Formatos aceitos: .dbc, .sym, .kcd e .arxml.",
            )
        if not p.is_file():
            raise ProtocolError(f"Arquivo não encontrado: {p}")
        warnings: list[str] = []
        opts: dict[str, Any] = {}
        if p.suffix.lower() in (".dbc", ".sym"):
            opts["encoding"] = detect_text_encoding(p)
        try:
            db = cantools.database.load_file(str(p), strict=True, **opts)
        except Exception as strict_exc:
            try:
                db = cantools.database.load_file(str(p), strict=False, **opts)
                warnings.append(f"Carregado em modo tolerante: {strict_exc}")
            except Exception as exc:
                raise ProtocolError(
                    f"Não foi possível interpretar '{p.name}'",
                    hint="Verifique a sintaxe do arquivo (linha/coluna indicadas nos detalhes).",
                    details=f"{type(exc).__name__}: {exc}",
                ) from exc
        if not hasattr(db, "messages"):
            raise ProtocolError(f"'{p.name}' não é um banco de mensagens CAN")
        warnings += self._lint(db)
        entry = DbcEntry(p.resolve(), db, alias=alias, enabled=enabled, checksum=sha256_file(p),
                         warnings=warnings)
        with self._lock:
            self._entries = [e for e in self._entries if e.path != entry.path]
            self._entries.append(entry)
            self._rebuild()
        log.info("Banco carregado: %s (%d mensagens, %d avisos)", p.name, entry.message_count, len(warnings))
        return entry

    @staticmethod
    def _lint(db: Any) -> list[str]:
        out = []
        for m in db.messages:
            if not m.signals:
                out.append(f"Mensagem {m.name} não possui sinais")
            if m.length > 8 and not getattr(m, "is_fd", False):
                out.append(f"Mensagem {m.name} tem {m.length} bytes mas não está marcada como CAN FD")
            for s in m.signals:
                if s.minimum is not None and s.maximum is not None and s.minimum > s.maximum:
                    out.append(f"Sinal {m.name}.{s.name}: mínimo maior que máximo")
        return out

    def unload(self, path: str | Path) -> None:
        with self._lock:
            rp = Path(path).resolve()
            self._entries = [e for e in self._entries if e.path != rp]
            self._rebuild()

    def set_enabled(self, path: str | Path, enabled: bool) -> None:
        with self._lock:
            rp = Path(path).resolve()
            for e in self._entries:
                if e.path == rp:
                    e.enabled = enabled
            self._rebuild()

    def move(self, path: str | Path, delta: int) -> None:
        """Altera a prioridade (ordem) de um arquivo."""
        with self._lock:
            rp = Path(path).resolve()
            idx = next((i for i, e in enumerate(self._entries) if e.path == rp), None)
            if idx is None:
                return
            new = max(0, min(len(self._entries) - 1, idx + delta))
            self._entries.insert(new, self._entries.pop(idx))
            self._rebuild()

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._rebuild()

    def _rebuild(self) -> None:
        index: dict[tuple[int, bool], tuple[Any, DbcEntry]] = {}
        by_name: dict[str, tuple[Any, DbcEntry]] = {}
        conflicts: dict[tuple[int, bool], IdConflict] = {}
        for e in self._entries:
            if not e.enabled:
                continue
            for m in e.database.messages:
                key = (m.frame_id, bool(m.is_extended_frame))
                if key in index:
                    c = conflicts.setdefault(key, IdConflict(key[0], key[1], index[key][1].name, []))
                    c.shadowed.append(e.name)
                    continue
                index[key] = (m, e)
                by_name.setdefault(m.name, (m, e))
        self._index = index
        self._by_name = by_name
        self.conflicts = list(conflicts.values())
        self.generation += 1

    # ------------------------------------------------------------------ consulta
    @property
    def entries(self) -> list[DbcEntry]:
        return list(self._entries)

    @property
    def is_active(self) -> bool:
        return bool(self._index)

    def lookup(self, frame_id: int, extended: bool) -> Any | None:
        hit = self._index.get((frame_id, extended))
        return hit[0] if hit else None

    def lookup_entry(self, frame_id: int, extended: bool) -> DbcEntry | None:
        hit = self._index.get((frame_id, extended))
        return hit[1] if hit else None

    def message_by_name(self, name: str) -> Any | None:
        hit = self._by_name.get(name)
        return hit[0] if hit else None

    def messages(self) -> list[Any]:
        return [m for m, _e in self._index.values()]

    def message_names(self) -> list[str]:
        return sorted(self._by_name)

    def signal_paths(self) -> list[str]:
        """Lista ``Mensagem.Sinal`` de todos os bancos ativos (para o Plotter)."""
        return sorted(f"{m.name}.{s.name}" for m, _e in self._index.values() for s in m.signals)

    def node_names(self) -> list[str]:
        names: set[str] = set()
        for e in self._entries:
            if e.enabled:
                names.update(e.node_names)
        return sorted(names)
