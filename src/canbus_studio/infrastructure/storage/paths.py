# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Resolução de diretórios: modo Instalado, Portátil ou Desenvolvimento (RNF-007)."""

from __future__ import annotations

import os
import sys
import tempfile
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from canbus_studio.__version__ import __app_id__

PORTABLE_FLAG = "portable.flag"
ENV_DATA_DIR = "CANBUS_STUDIO_DATA_DIR"


class RunMode(StrEnum):
    INSTALLED = "Instalado"
    PORTABLE = "Portátil"
    DEVELOPMENT = "Desenvolvimento"


def package_dir() -> Path:
    return Path(__file__).resolve().parents[2]


def resources_dir() -> Path:
    return package_dir() / "resources"


def install_dir() -> Path:
    """Diretório do executável (congelado) ou raiz do projeto (desenvolvimento)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return package_dir().parents[1]


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def local_appdata_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / __app_id__


def _is_writable(directory: Path) -> bool:
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=directory, prefix=".wtest", delete=True):
            pass
        return True
    except OSError:
        return False


@dataclass(frozen=True, slots=True)
class AppPaths:
    mode: RunMode
    data_dir: Path
    fallback_used: bool = False

    @property
    def database(self) -> Path:
        return self.data_dir / "canbus_studio.db"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def captures_dir(self) -> Path:
        return self.data_dir / "captures"

    @property
    def scripts_dir(self) -> Path:
        return self.data_dir / "scripts"

    @property
    def dbc_dir(self) -> Path:
        return self.data_dir / "dbc"

    @property
    def exports_dir(self) -> Path:
        return self.data_dir / "exports"

    def ensure(self) -> AppPaths:
        for d in (self.data_dir, self.logs_dir, self.captures_dir, self.scripts_dir,
                  self.dbc_dir, self.exports_dir):
            d.mkdir(parents=True, exist_ok=True)
        return self


def resolve_paths(override: str | os.PathLike[str] | None = None) -> AppPaths:
    """Determina o diretório de dados do usuário.

    Ordem: argumento explícito → variável ``CANBUS_STUDIO_DATA_DIR`` → ``portable.flag``
    ao lado do executável (``./data`` se gravável) → ``%LOCALAPPDATA%\\CANBUS-Studio``.
    """
    explicit = override or os.environ.get(ENV_DATA_DIR)
    mode = RunMode.INSTALLED if is_frozen() else RunMode.DEVELOPMENT
    if explicit:
        return AppPaths(mode, Path(explicit)).ensure()

    if (install_dir() / PORTABLE_FLAG).exists():
        portable_data = install_dir() / "data"
        if _is_writable(portable_data):
            return AppPaths(RunMode.PORTABLE, portable_data).ensure()
        return AppPaths(RunMode.PORTABLE, local_appdata_dir(), fallback_used=True).ensure()

    return AppPaths(mode, local_appdata_dir()).ensure()
