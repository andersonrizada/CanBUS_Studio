# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Registro dinâmico dos adaptadores de hardware suportados."""

from __future__ import annotations

from canbus_studio.core.exceptions import ConfigurationError
from canbus_studio.hardware.adapters import ALL_ADAPTERS, HardwareAdapter


class BackendRegistry:
    def __init__(self) -> None:
        self._adapters: dict[str, HardwareAdapter] = {}
        for cls in ALL_ADAPTERS:
            self.register(cls())

    def register(self, adapter: HardwareAdapter) -> None:
        self._adapters[adapter.key] = adapter

    def get(self, key: str) -> HardwareAdapter:
        try:
            return self._adapters[key]
        except KeyError as exc:
            raise ConfigurationError(f"Adaptador desconhecido: {key}") from exc

    def all(self) -> list[HardwareAdapter]:
        return list(self._adapters.values())

    def keys(self) -> list[str]:
        return list(self._adapters)

    def available(self) -> list[tuple[HardwareAdapter, bool, str]]:
        """Lista ``(adaptador, pronto, motivo)`` considerando módulo Python e driver."""
        out = []
        for a in self._adapters.values():
            ok, reason = a.backend_importable()
            if ok:
                st = a.driver_status()
                ok, reason = st.ok, ("" if st.ok else st.summary)
            out.append((a, ok, reason))
        return out
