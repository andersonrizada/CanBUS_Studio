# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""FilterService — filtros de Hardware/Driver e de Software com escopo (visualização/gravação)."""

from __future__ import annotations

import logging
from collections.abc import Callable

from pydantic import BaseModel, Field

from canbus_studio.core.events import EventBus, FiltersChanged
from canbus_studio.core.filters import FilterRule, FilterSet, build_hw_filters
from canbus_studio.core.message import CANMessage
from canbus_studio.infrastructure.database.repositories import SettingsRepository

log = logging.getLogger(__name__)

SETTINGS_KEY = "filters"


class FilterState(BaseModel):
    hardware: list[FilterRule] = Field(default_factory=list)
    software: FilterSet = Field(default_factory=FilterSet)
    apply_to_monitor: bool = True
    apply_to_logger: bool = False
    apply_to_statistics: bool = False


class FilterService:
    def __init__(self, events: EventBus, settings: SettingsRepository,
                 dbc_resolver: Callable[[CANMessage], tuple[str, list[str]] | None] | None = None) -> None:
        self.events = events
        self.settings = settings
        self.dbc_resolver = dbc_resolver
        self._hw_applier: Callable[[list[dict] | None], None] | None = None
        self._listeners: list[Callable[[], None]] = []
        raw = settings.get(SETTINGS_KEY)
        try:
            self.state = FilterState.model_validate(raw) if raw else FilterState()
        except Exception:
            log.warning("Filtros salvos inválidos; ignorando", exc_info=True)
            self.state = FilterState()

    def bind_hardware(self, applier: Callable[[list[dict] | None], None]) -> None:
        self._hw_applier = applier
        self._apply_hw()

    def on_change(self, listener: Callable[[], None]) -> None:
        self._listeners.append(listener)

    # ------------------------------------------------------------------ consultas
    @property
    def hardware_active(self) -> bool:
        return any(r.enabled for r in self.state.hardware)

    @property
    def software_active(self) -> bool:
        return self.state.software.is_active

    def predicate_for(self, scope: str) -> Callable[[CANMessage], bool] | None:
        """Predicado compilado para ``monitor``, ``logger`` ou ``statistics`` (``None`` = sem filtro)."""
        flag = {"monitor": self.state.apply_to_monitor, "logger": self.state.apply_to_logger,
                "statistics": self.state.apply_to_statistics}.get(scope, False)
        if not flag:
            return None
        return self.state.software.compile(self.dbc_resolver)

    def summary(self) -> str:
        parts = []
        hw = [r for r in self.state.hardware if r.enabled]
        sw = self.state.software.active_rules()
        if hw:
            parts.append(f"HW: {len(hw)} regra(s)")
        if sw:
            scopes = [n for n, f in (("Monitor", self.state.apply_to_monitor),
                                     ("Logger", self.state.apply_to_logger),
                                     ("Estatísticas", self.state.apply_to_statistics)) if f]
            parts.append(f"SW: {len(sw)} regra(s) → {', '.join(scopes) or 'nenhum escopo'}")
        return " · ".join(parts) if parts else "Sem filtros"

    # ------------------------------------------------------------------ alterações
    def set_state(self, state: FilterState) -> None:
        # Valida as regras de hardware antes de aceitar
        build_hw_filters(state.hardware)
        self.state = state
        self.settings.set(SETTINGS_KEY, state.model_dump(mode="json"))
        self._apply_hw()
        self._changed()

    def clear(self) -> None:
        self.set_state(FilterState(apply_to_monitor=self.state.apply_to_monitor,
                                   apply_to_logger=self.state.apply_to_logger,
                                   apply_to_statistics=self.state.apply_to_statistics))

    def refresh(self) -> None:
        """Recompila predicados (ex.: após troca de DBC)."""
        self._changed()

    def _apply_hw(self) -> None:
        if self._hw_applier is not None:
            try:
                self._hw_applier(build_hw_filters(self.state.hardware))
            except ValueError as exc:
                log.warning("Filtros de hardware inválidos: %s", exc)

    def _changed(self) -> None:
        for cb in list(self._listeners):
            try:
                cb()
            except Exception:
                log.exception("Listener de filtros falhou")
        self.events.publish(FiltersChanged(hardware_active=self.hardware_active,
                                           software_active=self.software_active, summary=self.summary()))
