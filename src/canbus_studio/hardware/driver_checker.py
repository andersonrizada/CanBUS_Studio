# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Verificação de DLLs proprietárias de fabricantes no Windows (PRD §9.1)."""

from __future__ import annotations

import ctypes.util
import os
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path


@dataclass(slots=True)
class DriverStatus:
    required: tuple[str, ...] = ()
    found: dict[str, str] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    hint: str = ""

    @property
    def ok(self) -> bool:
        return not self.missing

    @property
    def summary(self) -> str:
        if not self.required:
            return "Nenhum driver proprietário necessário"
        if self.ok:
            return "Driver encontrado: " + ", ".join(f"{k} ({v})" for k, v in self.found.items())
        return "Driver ausente: " + ", ".join(self.missing)


def _search_dirs() -> list[Path]:
    dirs: list[Path] = []
    windir = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
    dirs.append(Path(windir) / "System32")
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if d:
            dirs.append(Path(d))
    # Locais típicos de instalação dos fabricantes
    pf = [os.environ.get("ProgramFiles", r"C:\Program Files"),
          os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")]
    for base in pf:
        if not base:
            continue
        dirs += [
            Path(base) / "Kvaser" / "Drivers",
            Path(base) / "Kvaser" / "Canlib" / "Bin",
            Path(base) / "Vector XL Driver Library" / "bin",
            Path(base) / "HMS" / "Ixxat VCI" / "sdk" / "vci" / "bin" / "x64",
            Path(base) / "PEAK-System" / "PCAN-Basic API" / "x64",
        ]
    if getattr(sys, "frozen", False):
        dirs.insert(0, Path(sys.executable).parent)
    return dirs


@lru_cache(maxsize=64)
def find_dll(name: str) -> str | None:
    """Localiza uma DLL pelo nome; retorna o caminho ou ``None``."""
    if sys.platform != "win32":
        found = ctypes.util.find_library(name.removesuffix(".dll"))
        return found
    for d in _search_dirs():
        candidate = d / name
        try:
            if candidate.is_file():
                return str(candidate)
        except OSError:
            continue
    found = ctypes.util.find_library(name)
    return found


def check_dlls(names: tuple[str, ...], hint: str = "") -> DriverStatus:
    """Cada item pode conter alternativas separadas por ``|`` (ex.: ``vcinpl2.dll|vcinpl.dll``)."""
    status = DriverStatus(required=names, hint=hint)
    for spec in names:
        alternatives = spec.split("|")
        for alt in alternatives:
            path = find_dll(alt)
            if path:
                status.found[alt] = path
                break
        else:
            status.missing.append(alternatives[0])
    return status


def libusb_status() -> DriverStatus:
    """A ``libusb-1.0.dll`` é embutida via ``libusb-package``."""
    status = DriverStatus(required=("libusb-1.0.dll",))
    try:
        import libusb_package

        path = libusb_package.get_library_path()
        if path:
            status.found["libusb-1.0.dll"] = str(path)
            return status
    except Exception:
        pass
    path = find_dll("libusb-1.0.dll")
    if path:
        status.found["libusb-1.0.dll"] = path
    else:
        status.missing.append("libusb-1.0.dll")
        status.hint = "Reinstale o CANBUS Studio: a libusb embutida não foi encontrada."
    return status


def clear_cache() -> None:
    find_dll.cache_clear()
