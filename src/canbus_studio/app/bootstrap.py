# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Inicialização segura: diretórios, logging, banco de dados e tratamento global de exceções."""

from __future__ import annotations

import logging
import sys
import threading
from dataclasses import dataclass

from canbus_studio.__version__ import __app_name__, __version__
from canbus_studio.infrastructure.database import Database, Repositories, migrate
from canbus_studio.infrastructure.logging.app_logger import setup_logging
from canbus_studio.infrastructure.storage.paths import AppPaths, resolve_paths

log = logging.getLogger(__name__)


@dataclass
class BootContext:
    paths: AppPaths
    db: Database
    repos: Repositories
    schema_version: int


def install_excepthooks() -> None:
    def _hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        logging.getLogger("canbus_studio").critical("Exceção não tratada", exc_info=(exc_type, exc, tb))

    def _thread_hook(args: threading.ExceptHookArgs) -> None:
        if args.exc_type.__name__ == "ScriptCancelled":
            return
        logging.getLogger("canbus_studio").error(
            "Exceção não tratada na thread %s", args.thread.name if args.thread else "?",
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = _hook
    threading.excepthook = _thread_hook


def bootstrap(data_dir: str | None = None, console_log: bool = True) -> BootContext:
    paths = resolve_paths(data_dir)
    app_log = setup_logging(paths.logs_dir, console=console_log)
    install_excepthooks()
    log.info("%s %s — modo %s — dados em %s", __app_name__, __version__, paths.mode.value, paths.data_dir)
    if paths.fallback_used:
        log.warning("Mídia portátil somente leitura: usando %s", paths.data_dir)
    log.info("Log da aplicação: %s", app_log)
    db = Database(paths.database)
    version = migrate(db)
    repos = Repositories(db)
    stale = repos.sessions.mark_stale_recordings()
    if stale:
        log.warning("%d sessão(ões) de gravação interrompida(s) marcada(s) como ERROR", stale)
    return BootContext(paths, db, repos, version)
