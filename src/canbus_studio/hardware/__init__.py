# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Camada de adaptadores de hardware multi-fabricante."""

from canbus_studio.hardware.adapter_manager import AdapterManager, ensure_libusb_on_path
from canbus_studio.hardware.backend_registry import BackendRegistry

__all__ = ["AdapterManager", "BackendRegistry", "ensure_libusb_on_path"]
