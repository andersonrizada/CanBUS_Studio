# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Preferências tipadas da aplicação (Pydantic), persistidas na tabela ``settings``."""

from __future__ import annotations

import logging
from enum import StrEnum

from pydantic import BaseModel, Field, ValidationError

from canbus_studio.infrastructure.database.repositories import SettingsRepository

log = logging.getLogger(__name__)

SETTINGS_KEY = "app_settings"


class Theme(StrEnum):
    DARK = "dark"
    LIGHT = "light"


class TimestampMode(StrEnum):
    RELATIVE = "relative"
    ABSOLUTE = "absolute"


class AppSettings(BaseModel):
    # Aparência
    theme: Theme = Theme.DARK
    font_scale: float = Field(default=1.0, ge=0.8, le=1.6)

    # Monitor
    ui_refresh_hz: int = Field(default=25, ge=5, le=60)
    monitor_buffer_size: int = Field(default=200_000, ge=10_000, le=2_000_000)
    timestamp_mode: TimestampMode = TimestampMode.RELATIVE
    id_decimal: bool = False
    show_ascii: bool = False
    byte_diff_highlight_ms: int = Field(default=800, ge=0, le=10_000)
    auto_scroll: bool = True

    # Filas internas (capacidade por consumidor)
    monitor_queue_size: int = Field(default=200_000, ge=1_000)
    logger_queue_size: int = Field(default=500_000, ge=1_000)
    stats_queue_size: int = Field(default=200_000, ge=1_000)
    plot_queue_size: int = Field(default=100_000, ge=1_000)

    # Plotter
    plot_window_s: int = Field(default=30, ge=1, le=3600)
    plot_max_points: int = Field(default=200_000, ge=1_000, le=5_000_000)

    # Transmissão
    fd_auto_pad: bool = True
    fd_pad_byte: int = Field(default=0x00, ge=0, le=0xFF)
    tx_history_enabled: bool = True

    # Logger
    captures_dir: str | None = None
    logger_include_dbc: bool = False

    # Virtual CAN / simulação
    simulate_traffic: bool = True
    simulate_ecu: bool = True
    simulator_extra_load_hz: int = Field(default=0, ge=0, le=20_000)

    # DBC
    autoload_dbc: bool = True
    autoload_demo_dbc: bool = True

    # Sessão
    last_profile: str | None = None
    window_geometry: str | None = None


class SettingsStore:
    def __init__(self, repo: SettingsRepository) -> None:
        self.repo = repo
        self.settings = self.load()
        self._listeners: list = []

    def load(self) -> AppSettings:
        raw = self.repo.get(SETTINGS_KEY, {}) or {}
        try:
            return AppSettings.model_validate(raw)
        except ValidationError:
            log.warning("Preferências inválidas no banco; restaurando padrões", exc_info=True)
            valid = {}
            for k, v in raw.items():
                try:
                    AppSettings.model_validate({k: v})
                    valid[k] = v
                except ValidationError:
                    continue
            return AppSettings.model_validate(valid)

    def save(self, settings: AppSettings | None = None) -> None:
        if settings is not None:
            self.settings = settings
        self.repo.set(SETTINGS_KEY, self.settings.model_dump(mode="json"))
        for cb in list(self._listeners):
            try:
                cb(self.settings)
            except Exception:
                log.exception("Listener de preferências falhou")

    def update(self, **changes: object) -> AppSettings:
        # Valida antes de aceitar: um valor inválido não pode contaminar o estado em memória
        self.settings = AppSettings.model_validate({**self.settings.model_dump(), **changes})
        self.save()
        return self.settings

    def on_change(self, callback) -> None:
        self._listeners.append(callback)
