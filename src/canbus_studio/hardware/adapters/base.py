# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Contrato base dos adaptadores de hardware multi-fabricante.

Cada adaptador concentra: descoberta de canais, matriz de capacidades estática,
montagem dos parâmetros do ``python-can``, verificação de driver e tradução de erros
técnicos em orientações acionáveis (RNF-008).
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass, field
from typing import Any

from canbus_studio.core.capabilities import CANCapabilities, CapabilityState
from canbus_studio.core.configuration import CANConfiguration
from canbus_studio.core.exceptions import (
    CanStudioError,
    ConfigurationError,
    DeviceBusyError,
    DriverMissingError,
    HardwareError,
)
from canbus_studio.hardware.driver_checker import DriverStatus, check_dlls

log = logging.getLogger(__name__)


@dataclass(slots=True)
class ChannelInfo:
    channel: str
    label: str
    details: dict[str, Any] = field(default_factory=dict)


class HardwareAdapter:
    """Adaptador genérico; subclasses sobrescrevem apenas o que difere."""

    key: str = ""
    display_name: str = ""
    manufacturer: str = ""
    backend: str = ""
    required_dlls: tuple[str, ...] = ()
    driver_hint: str = ""
    default_channels: tuple[str, ...] = ()
    is_physical: bool = True
    supports_fd: bool | None = None
    supports_listen_only: bool | None = None
    detect_timeout_s: float = 4.0

    # ------------------------------------------------------------------ capacidades
    def capabilities(self) -> CANCapabilities:
        caps = CANCapabilities(
            manufacturer=self.manufacturer,
            model=self.display_name,
            backend=self.backend,
            can_fd=CapabilityState.of(self.supports_fd),
            listen_only=CapabilityState.of(self.supports_listen_only),
            channel_discovery=CapabilityState.of(self._has_detection()),
        )
        if self.supports_fd:
            caps.data_bitrate_range = (1_000_000, 8_000_000)
        return self._refine_capabilities(caps)

    def _refine_capabilities(self, caps: CANCapabilities) -> CANCapabilities:
        return caps

    # ------------------------------------------------------------------ driver
    def driver_status(self) -> DriverStatus:
        return check_dlls(self.required_dlls, self.driver_hint)

    def backend_importable(self) -> tuple[bool, str]:
        """Verifica se o módulo Python do backend pode ser importado."""
        import importlib

        import can

        try:
            module, _cls = can.interfaces.BACKENDS[self.backend]
            importlib.import_module(module)
            return True, ""
        except Exception as exc:  # pragma: no cover - depende do ambiente
            return False, f"{type(exc).__name__}: {exc}"

    # ------------------------------------------------------------------ canais
    def _has_detection(self) -> bool | None:
        import importlib

        import can

        try:
            module, cls_name = can.interfaces.BACKENDS[self.backend]
            cls = getattr(importlib.import_module(module), cls_name)
            return "_detect_available_configs" in cls.__dict__
        except Exception:
            return None

    def detect_channels(self) -> list[ChannelInfo]:
        """Descobre canais com timeout (alguns drivers bloqueiam na enumeração)."""
        result: list[ChannelInfo] = []
        error: list[BaseException] = []

        def worker() -> None:
            try:
                result.extend(self._detect())
            except BaseException as exc:  # noqa: BLE001 - registrado abaixo
                error.append(exc)

        t = threading.Thread(target=worker, name=f"detect-{self.key}", daemon=True)
        t.start()
        t.join(self.detect_timeout_s)
        if t.is_alive():
            log.warning("Descoberta de canais %s excedeu %.1fs", self.key, self.detect_timeout_s)
        elif error:
            log.info("Descoberta de canais %s falhou: %s", self.key, error[0])
        if not result:
            result = [ChannelInfo(ch, ch, {"default": True}) for ch in self.default_channels]
        return result

    def _detect(self) -> list[ChannelInfo]:
        import can

        out = []
        for cfg in can.detect_available_configs(interfaces=[self.backend]):
            ch = str(cfg.get("channel"))
            details = {k: v for k, v in cfg.items() if k not in ("interface", "channel")}
            label = ch
            for k in ("device_name", "serial", "serial_number", "product", "description"):
                if details.get(k):
                    label = f"{ch} — {details[k]}"
                    break
            out.append(ChannelInfo(ch, label, details))
        return out

    # ------------------------------------------------------------------ parâmetros
    def validate(self, config: CANConfiguration) -> None:
        if config.is_fd and self.supports_fd is False:
            raise ConfigurationError(
                f"{self.display_name} não suporta CAN FD",
                hint="Selecione o protocolo Classical CAN ou use uma interface com suporte a FD.",
            )
        if not config.channel:
            raise ConfigurationError("Nenhum canal selecionado", hint="Escolha um canal na lista.")

    def build_bus_kwargs(self, config: CANConfiguration) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "interface": self.backend,
            "channel": self._channel_value(config.channel),
            "bitrate": config.bitrate,
            "receive_own_messages": config.receive_own_messages,
        }
        if config.is_fd:
            kwargs["fd"] = True
            kwargs["data_bitrate"] = config.data_bitrate
        self._apply_listen_only(kwargs, config)
        self._apply_timing(kwargs, config)
        kwargs.update(config.extra)
        return kwargs

    def _channel_value(self, channel: str) -> Any:
        return channel

    def _apply_listen_only(self, kwargs: dict[str, Any], config: CANConfiguration) -> None:
        if config.listen_only and self.supports_listen_only:
            kwargs["listen_only"] = True

    def _apply_timing(self, kwargs: dict[str, Any], config: CANConfiguration) -> None:
        """Por padrão, os parâmetros avançados não são enviados (o driver escolhe)."""

    # ------------------------------------------------------------------ erros
    _DLL_PATTERNS = re.compile(r"(\.dll|not found|could not find|cannot load|unavailable|"
                               r"no such file|library)", re.IGNORECASE)
    _BUSY_PATTERNS = re.compile(r"(in use|busy|access denied|already|exclusive|resource)", re.IGNORECASE)
    _BITRATE_PATTERNS = re.compile(r"(bitrate|baud|timing|tseg|sample)", re.IGNORECASE)
    _NODEV_PATTERNS = re.compile(r"(no device|not connected|no backend|no such device|"
                                 r"device not found|initialize|hardware)", re.IGNORECASE)

    def translate_error(self, exc: BaseException) -> CanStudioError:
        if isinstance(exc, CanStudioError):
            return exc
        text = f"{type(exc).__name__}: {exc}"
        status = self.driver_status()
        if self.required_dlls and not status.ok:
            return DriverMissingError(
                f"Driver {self.manufacturer} não encontrado ({', '.join(status.missing)})",
                hint=self.driver_hint,
                details=text,
            )
        if self._DLL_PATTERNS.search(text) and self.required_dlls:
            return DriverMissingError(
                f"Não foi possível carregar a biblioteca do driver {self.manufacturer}",
                hint=self.driver_hint,
                details=text,
            )
        if self._BUSY_PATTERNS.search(text):
            return DeviceBusyError(
                f"A interface {self.display_name} está em uso ou sem permissão de acesso", details=text
            )
        if self._BITRATE_PATTERNS.search(text):
            return ConfigurationError(
                "Bitrate ou parâmetros de timing não suportados pela interface",
                hint="Use um bitrate padrão (ex.: 500 kbit/s) ou ajuste os parâmetros avançados.",
                details=text,
            )
        if self._NODEV_PATTERNS.search(text):
            return HardwareError(
                f"Interface {self.display_name} não encontrada no canal selecionado",
                hint="Verifique se o adaptador está conectado via USB, se o driver está instalado "
                "e se o canal correto foi selecionado (use 'Atualizar canais').",
                details=text,
            )
        return HardwareError(f"Falha ao abrir {self.display_name}", details=text)
