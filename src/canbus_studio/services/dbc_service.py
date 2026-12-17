# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""DbcService — gestão persistida dos bancos de sinais e acesso a decoder/encoder."""

from __future__ import annotations

import logging
from pathlib import Path

from canbus_studio.core.events import DbcChanged, EventBus, Severity
from canbus_studio.core.exceptions import CanStudioError
from canbus_studio.infrastructure.database.repositories import DbcFileRepository
from canbus_studio.infrastructure.storage.paths import resources_dir
from canbus_studio.protocols.dbc import DbcDecoder, DbcEncoder, DbcEntry, DbcManager
from canbus_studio.protocols.dbc.manager import sha256_file

log = logging.getLogger(__name__)


def demo_dbc_path() -> Path:
    return resources_dir() / "dbc" / "canbus_studio_demo.dbc"


class DbcService:
    def __init__(self, events: EventBus, repo: DbcFileRepository) -> None:
        self.events = events
        self.repo = repo
        self.manager = DbcManager()
        self.decoder = DbcDecoder(self.manager)
        self.encoder = DbcEncoder(self.manager)

    def load(self, path: str | Path, alias: str = "", persist: bool = True, auto_load: bool = True) -> DbcEntry:
        entry = self.manager.load(path, alias)
        if persist:
            self.repo.upsert({"file_path": str(entry.path), "alias": alias or None, "enabled": 1,
                              "auto_load": int(auto_load), "checksum_sha256": entry.checksum})
        self._changed()
        if entry.warnings:
            self.events.notify(f"{entry.name}: {len(entry.warnings)} aviso(s) de importação",
                               Severity.WARNING, "DBC")
        return entry

    def load_demo(self) -> DbcEntry | None:
        p = demo_dbc_path()
        if not p.is_file():
            return None
        if any(e.path == p.resolve() for e in self.manager.entries):
            return next(e for e in self.manager.entries if e.path == p.resolve())
        return self.load(p, persist=False)

    def unload(self, path: str | Path) -> None:
        self.manager.unload(path)
        self.repo.remove_path(str(Path(path).resolve()))
        self._changed()

    def set_enabled(self, path: str | Path, enabled: bool) -> None:
        self.manager.set_enabled(path, enabled)
        for row in self.repo.list():
            if Path(row["file_path"]) == Path(path).resolve():
                self.repo.update(row["id"], {"enabled": int(enabled)})
        self._changed()

    def set_auto_load(self, path: str | Path, auto: bool) -> None:
        for row in self.repo.list():
            if Path(row["file_path"]) == Path(path).resolve():
                self.repo.update(row["id"], {"auto_load": int(auto)})

    def move(self, path: str | Path, delta: int) -> None:
        self.manager.move(path, delta)
        self._changed()

    def autoload(self) -> list[str]:
        """Recarrega os bancos marcados como auto_load; retorna mensagens de problema."""
        problems = []
        for row in self.repo.list():
            if not row["auto_load"]:
                continue
            p = Path(row["file_path"])
            if not p.is_file():
                problems.append(f"Arquivo DBC não encontrado: {p}")
                continue
            try:
                entry = self.manager.load(p, row.get("alias") or "", enabled=bool(row["enabled"]))
                if row.get("checksum_sha256") and row["checksum_sha256"] != entry.checksum:
                    self.repo.update(row["id"], {"checksum_sha256": sha256_file(p)})
                    problems.append(f"{p.name} foi modificado desde a última sessão")
            except CanStudioError as exc:
                problems.append(f"{p.name}: {exc.message}")
        if self.manager.entries:
            self._changed()
        return problems

    def names(self) -> list[str]:
        return [e.name for e in self.manager.entries if e.enabled]

    def _changed(self) -> None:
        self.events.publish(DbcChanged(databases=self.names()))
