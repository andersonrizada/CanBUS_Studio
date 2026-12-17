# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Settings — aparência, desempenho, transmissão, simulação, armazenamento e Sobre/Licenças."""

from __future__ import annotations

import os
import platform
import sys
from importlib import metadata

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from canbus_studio.__version__ import (
    __app_name__,
    __author__,
    __copyright__,
    __email__,
    __license__,
    __url__,
    __version__,
)
from canbus_studio.app.settings import AppSettings
from canbus_studio.core.exceptions import CanStudioError
from canbus_studio.infrastructure.storage.paths import install_dir, resources_dir
from canbus_studio.ui import theme
from canbus_studio.ui.widgets.common import (
    Banner,
    Card,
    ask,
    button,
    clear_icon_cache,
    info,
    show_error,
)
from canbus_studio.ui.widgets.page import Page

THIRD_PARTY = [
    ("PySide6", "LGPL-3.0", "Interface gráfica (Qt for Python)"),
    ("shiboken6", "LGPL-3.0", "Bindings do Qt for Python"),
    ("python-can", "LGPL-3.0", "Abstração de interfaces CAN"),
    ("cantools", "MIT", "Banco de dados DBC"),
    ("can-isotp", "MIT", "ISO 15765-2 (ISO-TP)"),
    ("udsoncan", "MIT", "ISO 14229 (UDS)"),
    ("asammdf", "LGPL-3.0", "Arquivos ASAM MDF4"),
    ("pyqtgraph", "MIT", "Gráficos em tempo real"),
    ("numpy", "BSD-3-Clause", "Computação numérica"),
    ("pydantic", "MIT", "Validação de configuração"),
    ("QtAwesome", "MIT", "Ícones (Material Design Icons — Apache-2.0)"),
    ("pyusb", "BSD-3-Clause", "Acesso USB (gs_usb / candleLight)"),
    ("gs_usb", "MIT", "Backend gs_usb"),
    ("pyserial", "BSD-3-Clause", "Portas seriais (slcan)"),
    ("libusb", "LGPL-2.1", "Biblioteca nativa USB (redistribuída)"),
]


def _version(dist: str) -> str:
    if dist == "libusb":
        return "1.0.x"
    try:
        return metadata.version(dist)
    except metadata.PackageNotFoundError:
        return "não instalado"


def _scroll(widget: QWidget) -> QScrollArea:
    s = QScrollArea()
    s.setWidgetResizable(True)
    s.setWidget(widget)
    s.setFrameShape(QScrollArea.Shape.NoFrame)
    return s


class SettingsPage(Page):
    title = "Configurações"
    subtitle = "Preferências da aplicação — alterações são salvas automaticamente no banco local"
    icon_name = "mdi6.cog-outline"

    def __init__(self, app, bridge, window) -> None:
        super().__init__(app, bridge, window)
        self.tabs = QTabWidget()
        self.tabs.addTab(_scroll(self._general()), "Geral")
        self.tabs.addTab(_scroll(self._storage()), "Armazenamento")
        self.tabs.addTab(self._about(), "Sobre e licenças")
        self.root.addWidget(self.tabs, 1)
        self._loading = False
        self._load()

    # ================================================================== abas
    def _general(self) -> QWidget:
        w = QWidget()
        grid = QGridLayout(w)
        grid.setContentsMargins(0, 8, 0, 0)

        ap = Card("Aparência")
        f = QFormLayout()
        self.theme = QComboBox()
        self.theme.addItem("Escuro (padrão)", "dark")
        self.theme.addItem("Claro técnico", "light")
        self.font_scale = QDoubleSpinBox()
        self.font_scale.setRange(0.8, 1.6)
        self.font_scale.setSingleStep(0.1)
        self.font_scale.setSuffix(" ×")
        f.addRow("Tema", self.theme)
        f.addRow("Escala da fonte", self.font_scale)
        ap.body.addLayout(f)
        ap.body.addWidget(QLabel("Algumas cores de gráficos e tabelas são atualizadas ao reabrir a aplicação."))
        grid.addWidget(ap, 0, 0)

        mon = Card("Monitor e desempenho")
        f = QFormLayout()
        self.refresh_hz = QSpinBox()
        self.refresh_hz.setRange(5, 60)
        self.refresh_hz.setSuffix(" Hz")
        self.buffer = QSpinBox()
        self.buffer.setRange(10_000, 2_000_000)
        self.buffer.setSingleStep(50_000)
        self.buffer.setSuffix(" frames")
        self.ts_mode = QComboBox()
        self.ts_mode.addItem("Relativo (s desde o início)", "relative")
        self.ts_mode.addItem("Absoluto (hora do dia)", "absolute")
        self.id_dec = QCheckBox("Exibir IDs em decimal")
        self.ascii = QCheckBox("Exibir ASCII junto ao payload")
        self.diff_ms = QSpinBox()
        self.diff_ms.setRange(0, 10_000)
        self.diff_ms.setSuffix(" ms")
        self.diff_ms.setSpecialValueText("desativado")
        self.plot_window = QSpinBox()
        self.plot_window.setRange(1, 3600)
        self.plot_window.setSuffix(" s")
        self.plot_points = QSpinBox()
        self.plot_points.setRange(1_000, 5_000_000)
        self.plot_points.setSingleStep(50_000)
        self.plot_points.setSuffix(" pontos/série")
        f.addRow("Taxa de atualização da UI", self.refresh_hz)
        f.addRow("Buffer do Trace", self.buffer)
        f.addRow("Timestamp", self.ts_mode)
        f.addRow("", self.id_dec)
        f.addRow("", self.ascii)
        f.addRow("Destaque de bytes alterados", self.diff_ms)
        f.addRow("Janela padrão do Plotter", self.plot_window)
        f.addRow("Histórico do Plotter", self.plot_points)
        mon.body.addLayout(f)
        mon.body.addWidget(QLabel("O tamanho das filas internas e do histórico do Plotter é aplicado ao reiniciar."))
        grid.addWidget(mon, 0, 1)

        tx = Card("Transmissão")
        f = QFormLayout()
        self.fd_pad = QCheckBox("Completar payload CAN FD até o próximo DLC válido")
        self.pad_byte = QSpinBox()
        self.pad_byte.setRange(0, 0xFF)
        self.pad_byte.setDisplayIntegerBase(16)
        self.pad_byte.setPrefix("0x")
        self.tx_hist = QCheckBox("Registrar histórico de transmissões")
        f.addRow("", self.fd_pad)
        f.addRow("Byte de preenchimento", self.pad_byte)
        f.addRow("", self.tx_hist)
        tx.body.addLayout(f)
        grid.addWidget(tx, 1, 0)

        sim = Card("Virtual CAN, simulação e DBC")
        f = QFormLayout()
        self.sim_traffic = QCheckBox("Gerar tráfego de veículo simulado")
        self.sim_ecu = QCheckBox("Responder como ECU UDS simulada (0x7E0/0x7E8)")
        self.sim_extra = QSpinBox()
        self.sim_extra.setRange(0, 20_000)
        self.sim_extra.setSingleStep(500)
        self.sim_extra.setSuffix(" msg/s")
        self.sim_extra.setSpecialValueText("nenhuma")
        self.autoload_dbc = QCheckBox("Recarregar DBCs marcados ao iniciar")
        self.autoload_demo = QCheckBox("Carregar DBC de demonstração com o Virtual CAN")
        f.addRow("", self.sim_traffic)
        f.addRow("", self.sim_ecu)
        f.addRow("Carga extra (teste de estresse)", self.sim_extra)
        f.addRow("", self.autoload_dbc)
        f.addRow("", self.autoload_demo)
        sim.body.addLayout(f)
        grid.addWidget(sim, 1, 1)

        row = QHBoxLayout()
        self.btn_defaults = button("Restaurar padrões", "mdi6.restore")
        row.addStretch(1)
        row.addWidget(self.btn_defaults)
        grid.addLayout(row, 2, 0, 1, 2)
        grid.setRowStretch(3, 1)

        for wdg in (self.theme, self.ts_mode):
            wdg.currentIndexChanged.connect(self._save)
        for wdg in (self.font_scale, self.refresh_hz, self.buffer, self.diff_ms, self.plot_window, self.plot_points,
                    self.pad_byte, self.sim_extra):
            wdg.valueChanged.connect(self._save)
        for wdg in (self.id_dec, self.ascii, self.fd_pad, self.tx_hist, self.sim_traffic, self.sim_ecu,
                    self.autoload_dbc, self.autoload_demo):
            wdg.toggled.connect(self._save)
        self.btn_defaults.clicked.connect(self._defaults)
        return w

    def _storage(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 8, 0, 0)
        paths = self.app.paths
        card = Card("Locais de dados")
        f = QFormLayout()
        self.mode_lbl = QLabel(f"{paths.mode.value}" + (" (pasta padrão indisponível — usando alternativa)"
                                                        if paths.fallback_used else ""))
        f.addRow("Modo de execução", self.mode_lbl)
        for label, path in (("Dados da aplicação", paths.data_dir), ("Banco de dados", paths.database),
                            ("Logs internos", paths.logs_dir), ("Scripts", paths.scripts_dir),
                            ("DBCs", paths.dbc_dir), ("Exportações", paths.exports_dir),
                            ("Instalação", install_dir())):
            row = QHBoxLayout()
            le = QLineEdit(str(path))
            le.setReadOnly(True)
            b = button("", "mdi6.folder-open-outline", tooltip="Abrir no Explorer")
            b.clicked.connect(lambda _c=False, p=path: self._open(p))
            row.addWidget(le, 1)
            row.addWidget(b)
            f.addRow(label, row)
        crow = QHBoxLayout()
        self.captures = QLineEdit()
        bc = button("", "mdi6.folder-outline", tooltip="Escolher pasta de capturas")
        bc.clicked.connect(self._pick_captures)
        bo = button("", "mdi6.folder-open-outline", tooltip="Abrir no Explorer")
        bo.clicked.connect(lambda: self._open(self.app.captures_dir))
        crow.addWidget(self.captures, 1)
        crow.addWidget(bc)
        crow.addWidget(bo)
        f.addRow("Capturas", crow)
        self.captures.editingFinished.connect(self._save)
        card.body.addLayout(f)
        lay.addWidget(card)
        note = Banner("Para modo portátil, crie um arquivo vazio 'portable.flag' ao lado do executável: os dados "
                      "passam a ser gravados na pasta 'data' da própria instalação. A variável de ambiente "
                      "CANBUS_STUDIO_DATA_DIR tem prioridade sobre ambos.", "info")
        lay.addWidget(note)
        lay.addStretch(1)
        return w

    def _about(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        w.setStyleSheet("QLabel { background: transparent; }")
        lay.setContentsMargins(14, 14, 14, 10)
        lay.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(16)
        logo = QLabel()
        logo.setStyleSheet("background: transparent;")
        pm = QPixmap(str(resources_dir() / "images" / "logo_full.png"))
        if not pm.isNull():
            logo.setPixmap(pm.scaledToHeight(84, Qt.TransformationMode.SmoothTransformation))
        head.addWidget(logo)
        txt = QLabel(f"<span style='font-size:16pt; font-weight:700'>{__app_name__}</span><br>"
                     f"Versão {__version__} · Licença {__license__}<br>"
                     f"{__copyright__} &lt;<a href='mailto:{__email__}'>{__email__}</a>&gt;<br>"
                     f"Código-fonte: <a href='{__url__}'>{__url__}</a><br>"
                     f"Python {platform.python_version()} · {platform.system()} {platform.release()} "
                     f"({platform.machine()})<br>"
                     f"Executável: {'empacotado' if getattr(sys, 'frozen', False) else 'desenvolvimento'}")
        txt.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        txt.setOpenExternalLinks(True)
        head.addWidget(txt, 1)
        lay.addLayout(head)
        gpl = QLabel(f"Autor: {__author__}. Este programa é software livre: você pode redistribuí-lo e/ou "
                     "modificá-lo sob os termos da GNU General Public License, versão 3 ou (a seu critério) "
                     "qualquer versão posterior. Ele é distribuído SEM NENHUMA GARANTIA. Consulte o arquivo "
                     "LICENSE para os termos completos.")
        gpl.setWordWrap(True)
        lay.addWidget(gpl)
        lay.addWidget(QLabel("Componentes de terceiros e licenças:"))
        table = QTableWidget(len(THIRD_PARTY), 4)
        table.setHorizontalHeaderLabels(["Componente", "Versão", "Licença", "Uso"])
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        for r, (name, lic, use) in enumerate(THIRD_PARTY):
            for c, v in enumerate((name, _version(name), lic, use)):
                table.setItem(r, c, QTableWidgetItem(v))
        lay.addWidget(table, 1)
        note = QLabel("Os componentes LGPL são distribuídos como bibliotecas dinâmicas substituíveis (pasta "
                      "_internal do pacote). Os textos completos das licenças acompanham a instalação em "
                      "'licenses/THIRD_PARTY_LICENSES.txt'. Drivers de fabricantes (PEAK, Kvaser, Vector, "
                      "IXXAT) não são redistribuídos e devem ser instalados separadamente.")
        note.setWordWrap(True)
        lay.addWidget(note)
        row = QHBoxLayout()
        b = button("Abrir arquivo de licenças", "mdi6.file-document-outline")
        b.clicked.connect(self._open_licenses)
        row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        return w

    # ================================================================== lógica
    def handle_action(self, action: str) -> None:
        if action == "about":
            self.tabs.setCurrentIndex(2)

    def _load(self) -> None:
        self._loading = True
        s = self.app.settings
        self.theme.setCurrentIndex(self.theme.findData(s.theme.value))
        self.font_scale.setValue(s.font_scale)
        self.refresh_hz.setValue(s.ui_refresh_hz)
        self.buffer.setValue(s.monitor_buffer_size)
        self.ts_mode.setCurrentIndex(self.ts_mode.findData(s.timestamp_mode.value))
        self.id_dec.setChecked(s.id_decimal)
        self.ascii.setChecked(s.show_ascii)
        self.diff_ms.setValue(s.byte_diff_highlight_ms)
        self.plot_window.setValue(s.plot_window_s)
        self.plot_points.setValue(s.plot_max_points)
        self.fd_pad.setChecked(s.fd_auto_pad)
        self.pad_byte.setValue(s.fd_pad_byte)
        self.tx_hist.setChecked(s.tx_history_enabled)
        self.sim_traffic.setChecked(s.simulate_traffic)
        self.sim_ecu.setChecked(s.simulate_ecu)
        self.sim_extra.setValue(s.simulator_extra_load_hz)
        self.autoload_dbc.setChecked(s.autoload_dbc)
        self.autoload_demo.setChecked(s.autoload_demo_dbc)
        self.captures.setText(str(self.app.captures_dir))
        self._loading = False

    def _save(self) -> None:
        if self._loading:
            return
        old = self.app.settings
        cap = self.captures.text().strip()
        changes = dict(
            theme=self.theme.currentData(), font_scale=round(self.font_scale.value(), 2),
            ui_refresh_hz=self.refresh_hz.value(), monitor_buffer_size=self.buffer.value(),
            timestamp_mode=self.ts_mode.currentData(), id_decimal=self.id_dec.isChecked(),
            show_ascii=self.ascii.isChecked(), byte_diff_highlight_ms=self.diff_ms.value(),
            plot_window_s=self.plot_window.value(), plot_max_points=self.plot_points.value(),
            fd_auto_pad=self.fd_pad.isChecked(), fd_pad_byte=self.pad_byte.value(),
            tx_history_enabled=self.tx_hist.isChecked(), simulate_traffic=self.sim_traffic.isChecked(),
            simulate_ecu=self.sim_ecu.isChecked(), simulator_extra_load_hz=self.sim_extra.value(),
            autoload_dbc=self.autoload_dbc.isChecked(), autoload_demo_dbc=self.autoload_demo.isChecked(),
            captures_dir=None if not cap or cap == str(self.app.paths.captures_dir) else cap,
        )
        try:
            new = self.app.settings_store.update(**changes)
        except Exception as exc:  # noqa: BLE001 - validação pydantic
            show_error(self, CanStudioError("Valor de configuração inválido", details=str(exc)))
            self._load()
            return
        if new.theme != old.theme or new.font_scale != old.font_scale:
            clear_icon_cache()
            theme.apply_theme(QApplication.instance(), new.theme.value, new.font_scale)
        if new.ui_refresh_hz != old.ui_refresh_hz:
            self.window.apply_refresh_rate()
        mon = self.window.page("MonitorPage")
        if mon is not None and hasattr(mon, "opts"):
            mon.opts.decimal_ids = new.id_decimal
            mon.opts.absolute_time = new.timestamp_mode.value == "absolute"
            mon.opts.show_ascii = new.show_ascii
            mon.opts.diff_ms = new.byte_diff_highlight_ms
            for cb, v in ((mon.cb_dec, new.id_decimal), (mon.cb_abs, mon.opts.absolute_time),
                          (mon.cb_ascii, new.show_ascii)):
                cb.blockSignals(True)
                cb.setChecked(v)
                cb.blockSignals(False)

    def _defaults(self) -> None:
        if not ask(self, "Restaurar todas as preferências para os valores padrão?"):
            return
        s = AppSettings(last_profile=self.app.settings.last_profile,
                        window_geometry=self.app.settings.window_geometry)
        self.app.settings_store.save(s)
        self._load()
        self._save()
        info(self, "Preferências restauradas.")

    def _pick_captures(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Pasta de capturas", self.captures.text())
        if d:
            self.captures.setText(d)
            self._save()

    @staticmethod
    def _open(path) -> None:
        try:
            path.mkdir(parents=True, exist_ok=True) if not path.suffix else None
            os.startfile(str(path if path.is_dir() else path.parent))  # noqa: S606
        except OSError:
            pass

    def _open_licenses(self) -> None:
        for candidate in (install_dir() / "licenses" / "THIRD_PARTY_LICENSES.txt",
                          install_dir() / "packaging" / "licenses" / "THIRD_PARTY_LICENSES.txt"):
            if candidate.is_file():
                os.startfile(str(candidate))  # noqa: S606
                return
        show_error(self, CanStudioError("Arquivo de licenças não encontrado nesta instalação"))

    def on_show(self) -> None:
        self._load()
