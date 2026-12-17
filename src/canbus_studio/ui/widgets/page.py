# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Classe base das telas principais."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QVBoxLayout, QWidget

from canbus_studio.ui.widgets.common import PageHeader

if TYPE_CHECKING:  # pragma: no cover
    from canbus_studio.app.application import Application
    from canbus_studio.ui.main_window import MainWindow
    from canbus_studio.ui.qt_bridge import QtEventBridge


class Page(QWidget):
    title = ""
    subtitle = ""
    icon_name = ""
    refresh_divider = 1  # chama refresh() a cada N ciclos do temporizador global

    def __init__(self, app: Application, bridge: QtEventBridge, window: MainWindow) -> None:
        super().__init__()
        self.app = app
        self.bridge = bridge
        self.window = window
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(18, 14, 18, 14)
        self.root.setSpacing(10)
        self.header = PageHeader(self.title, self.subtitle, self.icon_name)
        self.root.addWidget(self.header)

    def refresh(self) -> None:
        """Atualização periódica enquanto a tela está visível."""

    def on_show(self) -> None:
        """Chamado quando a tela se torna visível."""

    def shutdown(self) -> None:
        """Liberação de recursos ao fechar a janela."""
