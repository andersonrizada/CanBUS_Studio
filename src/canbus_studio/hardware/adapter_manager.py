# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Orquestração de abertura/fechamento de barramentos com tradução de erros."""

from __future__ import annotations

import logging
import os
from typing import Any

from canbus_studio.core.capabilities import CANCapabilities
from canbus_studio.core.configuration import CANConfiguration
from canbus_studio.hardware.adapters.base import ChannelInfo, HardwareAdapter
from canbus_studio.hardware.backend_registry import BackendRegistry
from canbus_studio.hardware.capability_detector import CapabilityDetector

log = logging.getLogger(__name__)

_libusb_ready = False


def ensure_libusb_on_path() -> None:
    """Disponibiliza a ``libusb-1.0.dll`` embutida para pyusb/gs_usb/canalystii."""
    global _libusb_ready
    if _libusb_ready:
        return
    _libusb_ready = True
    try:
        import libusb_package

        path = libusb_package.get_library_path()
        if not path:
            return
        directory = str(os.path.dirname(path))
        os.environ["PATH"] = directory + os.pathsep + os.environ.get("PATH", "")
        if hasattr(os, "add_dll_directory"):
            os.add_dll_directory(directory)
        import usb.backend.libusb1 as libusb1

        libusb1.get_backend(find_library=lambda _name: str(path))
    except Exception:  # pragma: no cover - depende do ambiente
        log.debug("libusb-package indisponível", exc_info=True)


class AdapterManager:
    def __init__(self, registry: BackendRegistry | None = None) -> None:
        self.registry = registry or BackendRegistry()
        self.detector = CapabilityDetector()
        ensure_libusb_on_path()

    def adapter(self, key: str) -> HardwareAdapter:
        return self.registry.get(key)

    def channels(self, key: str) -> list[ChannelInfo]:
        return self.registry.get(key).detect_channels()

    def capabilities(self, key: str) -> CANCapabilities:
        return self.detector.static(self.registry.get(key))

    def open_bus(self, config: CANConfiguration) -> tuple[Any, HardwareAdapter, CANCapabilities]:
        """Abre o barramento; erros são convertidos em ``CanStudioError`` acionáveis."""
        import can

        adapter = self.registry.get(config.adapter)
        adapter.validate(config)
        kwargs = adapter.build_bus_kwargs(config)
        log.info("Abrindo barramento %s: %s", adapter.key,
                 {k: v for k, v in kwargs.items() if k != "timing"})
        try:
            bus = can.Bus(**kwargs)
        except Exception as exc:
            err = adapter.translate_error(exc)
            log.error("Falha ao abrir %s: %s | %s", adapter.key, err.message, exc)
            raise err from exc
        caps = self.detector.refine(self.detector.static(adapter), bus)
        return bus, adapter, caps
