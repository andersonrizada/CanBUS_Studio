# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Connection Manager — adaptadores, canais, CAN FD, bitrates, capacidades e perfis."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QListWidget,
    QRadioButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from canbus_studio.core.capabilities import CapabilityState
from canbus_studio.core.configuration import (
    DATA_BITRATE_PRESETS,
    NOMINAL_BITRATE_PRESETS,
    BitTiming,
    CANConfiguration,
    Protocol,
    format_bitrate,
)
from canbus_studio.core.events import ConnectionState
from canbus_studio.ui import theme
from canbus_studio.ui.qt_bridge import run_task
from canbus_studio.ui.widgets.common import Banner, Card, ask, button, show_error
from canbus_studio.ui.widgets.page import Page


def _bitrate_combo(presets: tuple[int, ...], default: int) -> QComboBox:
    cb = QComboBox()
    cb.setEditable(True)
    for b in presets:
        cb.addItem(format_bitrate(b), b)
    idx = cb.findData(default)
    cb.setCurrentIndex(max(0, idx))
    return cb


def _combo_bitrate(cb: QComboBox) -> int:
    data = cb.currentData()
    text = cb.currentText().strip()
    if data is not None and cb.itemText(cb.currentIndex()) == text:
        return int(data)
    t = text.lower().replace("bit/s", "").replace(" ", "")
    mult = 1
    if t.endswith("m"):
        mult, t = 1_000_000, t[:-1]
    elif t.endswith("k"):
        mult, t = 1_000, t[:-1]
    return int(float(t.replace(",", ".")) * mult)


class ConnectionPage(Page):
    title = "Connection Manager"
    subtitle = "Interfaces, canais, protocolo, bitrates e matriz de capacidades"
    icon_name = "mdi6.lan-connect"

    def __init__(self, app, bridge, window) -> None:
        super().__init__(app, bridge, window)
        body = QHBoxLayout()
        body.setSpacing(12)
        self.root.addLayout(body, 1)

        # ---------------------------------------------------------------- formulário
        left = QVBoxLayout()
        form_card = Card("Configuração da interface")
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self.adapter = QComboBox()
        for a in app.adapters.registry.all():
            self.adapter.addItem(a.display_name, a.key)
        form.addRow("Fabricante / interface", self.adapter)
        ch_row = QHBoxLayout()
        self.channel = QComboBox()
        self.channel.setEditable(True)
        self.channel.setMinimumWidth(220)
        self.btn_scan = button("", "mdi6.refresh", tooltip="Atualizar canais (varredura)")
        ch_row.addWidget(self.channel, 1)
        ch_row.addWidget(self.btn_scan)
        form.addRow("Canal", ch_row)
        proto = QHBoxLayout()
        self.rb_classic = QRadioButton("Classical CAN")
        self.rb_fd = QRadioButton("CAN FD")
        self.rb_classic.setChecked(True)
        proto.addWidget(self.rb_classic)
        proto.addWidget(self.rb_fd)
        proto.addStretch(1)
        form.addRow("Protocolo", proto)
        self.bitrate = _bitrate_combo(NOMINAL_BITRATE_PRESETS, 500_000)
        form.addRow("Bitrate nominal", self.bitrate)
        self.data_bitrate = _bitrate_combo(DATA_BITRATE_PRESETS, 2_000_000)
        form.addRow("Data bitrate (FD)", self.data_bitrate)
        self.listen_only = QCheckBox("Listen-Only (Silent) — somente escuta, sem ACK/TX")
        form.addRow("", self.listen_only)
        self.lo_warning = QLabel("")
        self.lo_warning.setWordWrap(True)
        self.lo_warning.setStyleSheet(f"color: {theme.current().warning}; background: transparent;")
        form.addRow("", self.lo_warning)
        form_card.body.addLayout(form)

        self.adv = QGroupBox("Bit timing avançado (opcional)")
        self.adv.setCheckable(True)
        self.adv.setChecked(False)
        af = QFormLayout(self.adv)
        self.sp = QDoubleSpinBox()
        self.sp.setRange(50, 95)
        self.sp.setValue(80)
        self.sp.setSuffix(" %")
        self.tseg1 = QSpinBox()
        self.tseg1.setRange(0, 256)
        self.tseg2 = QSpinBox()
        self.tseg2.setRange(0, 128)
        self.sjw = QSpinBox()
        self.sjw.setRange(0, 128)
        self.dsp = QDoubleSpinBox()
        self.dsp.setRange(50, 95)
        self.dsp.setValue(80)
        self.dsp.setSuffix(" %")
        for w in (self.tseg1, self.tseg2, self.sjw):
            w.setSpecialValueText("auto")
        af.addRow("Sample point nominal", self.sp)
        af.addRow("TSEG1 / TSEG2 / SJW", self._row(self.tseg1, self.tseg2, self.sjw))
        af.addRow("Sample point de dados (FD)", self.dsp)
        form_card.body.addWidget(self.adv)

        self.sim_box = QGroupBox("Simulação (Virtual CAN)")
        sf = QFormLayout(self.sim_box)
        self.sim_traffic = QCheckBox("Injetar tráfego simulado (compatível com o DBC de exemplo)")
        self.sim_traffic.setChecked(app.settings.simulate_traffic)
        self.sim_ecu = QCheckBox("ECU UDS simulada (0x7E0 / 0x7E8, funcional 0x7DF)")
        self.sim_ecu.setChecked(app.settings.simulate_ecu)
        self.sim_load = QSpinBox()
        self.sim_load.setRange(0, 20_000)
        self.sim_load.setSingleStep(500)
        self.sim_load.setSuffix(" msg/s extras")
        self.sim_load.setValue(app.settings.simulator_extra_load_hz)
        sf.addRow(self.sim_traffic)
        sf.addRow(self.sim_ecu)
        sf.addRow("Carga adicional (teste de estresse)", self.sim_load)
        form_card.body.addWidget(self.sim_box)

        btns = QHBoxLayout()
        self.btn_connect = button("Conectar", "mdi6.lan-connect", "primary")
        self.btn_disconnect = button("Desconectar", "mdi6.lan-disconnect")
        btns.addWidget(self.btn_connect)
        btns.addWidget(self.btn_disconnect)
        btns.addStretch(1)
        form_card.body.addLayout(btns)
        self.state_banner = Banner()
        form_card.body.addWidget(self.state_banner)
        left.addWidget(form_card)
        left.addStretch(1)
        body.addLayout(left, 5)

        # ---------------------------------------------------------------- capacidades + perfis
        right = QVBoxLayout()
        caps_card = Card("Capacidades do hardware")
        self.driver_banner = Banner()
        caps_card.body.addWidget(self.driver_banner)
        self.caps_table = QTableWidget(0, 2)
        self.caps_table.setHorizontalHeaderLabels(["Recurso", "Status"])
        self.caps_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.caps_table.verticalHeader().setVisible(False)
        self.caps_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.caps_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        caps_card.body.addWidget(self.caps_table)
        self.caps_notes = QLabel("")
        self.caps_notes.setObjectName("Muted")
        self.caps_notes.setWordWrap(True)
        caps_card.body.addWidget(self.caps_notes)
        right.addWidget(caps_card, 3)

        prof_card = Card("Perfis de conexão salvos")
        self.profiles = QListWidget()
        prof_card.body.addWidget(self.profiles)
        pb = QHBoxLayout()
        self.btn_p_load = button("Carregar", "mdi6.folder-open-outline")
        self.btn_p_save = button("Salvar atual…", "mdi6.content-save-outline")
        self.btn_p_dup = button("Duplicar", "mdi6.content-duplicate")
        self.btn_p_del = button("Excluir", "mdi6.delete-outline")
        for b in (self.btn_p_load, self.btn_p_save, self.btn_p_dup, self.btn_p_del):
            pb.addWidget(b)
        prof_card.body.addLayout(pb)
        right.addWidget(prof_card, 2)
        body.addLayout(right, 4)

        # ---------------------------------------------------------------- sinais
        self.adapter.currentIndexChanged.connect(self._on_adapter)
        self.btn_scan.clicked.connect(self._scan)
        self.rb_fd.toggled.connect(self._on_protocol)
        self.listen_only.toggled.connect(self._update_lo_warning)
        self.btn_connect.clicked.connect(self._connect)
        self.btn_disconnect.clicked.connect(window.disconnect_bus)
        self.btn_p_load.clicked.connect(self._load_profile)
        self.profiles.itemDoubleClicked.connect(lambda _i: self._load_profile())
        self.btn_p_save.clicked.connect(self._save_profile)
        self.btn_p_dup.clicked.connect(self._dup_profile)
        self.btn_p_del.clicked.connect(self._del_profile)
        bridge.connection_changed.connect(self._on_conn)
        self._on_adapter()
        self._on_protocol()
        self._reload_profiles()
        self._on_conn(None)

    @staticmethod
    def _row(*widgets) -> QWidget:
        w = QWidget()
        w.setStyleSheet("background: transparent;")
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        for x in widgets:
            lay.addWidget(x)
        return w

    # ------------------------------------------------------------------ adaptador
    def _adapter(self):
        return self.app.adapters.adapter(self.adapter.currentData())

    def _on_adapter(self) -> None:
        a = self._adapter()
        self.channel.clear()
        for ch in a.default_channels:
            self.channel.addItem(ch, ch)
        self.sim_box.setVisible(a.key == "virtual")
        self._show_caps()
        self._scan()

    def _scan(self) -> None:
        a = self._adapter()
        self.btn_scan.setEnabled(False)
        current = self.channel.currentText()

        def done(channels) -> None:
            self.btn_scan.setEnabled(True)
            if self._adapter() is not a:
                return
            self.channel.clear()
            for c in channels:
                self.channel.addItem(c.label, c.channel)
            idx = self.channel.findData(current)
            if idx >= 0:
                self.channel.setCurrentIndex(idx)

        run_task(a.detect_channels, done, lambda _e: self.btn_scan.setEnabled(True))

    def _show_caps(self, caps=None) -> None:
        a = self._adapter()
        if caps is None:
            caps = self.app.adapters.capabilities(a.key)
        p = theme.current()
        items = caps.items()
        self.caps_table.setRowCount(len(items))
        colors = {CapabilityState.SUPPORTED: p.success, CapabilityState.UNSUPPORTED: p.error,
                  CapabilityState.UNKNOWN: p.warning}
        from PySide6.QtGui import QColor

        for r, (_k, label, state) in enumerate(items):
            self.caps_table.setItem(r, 0, QTableWidgetItem(label))
            it = QTableWidgetItem(("✔ " if state is CapabilityState.SUPPORTED else
                                   "✖ " if state is CapabilityState.UNSUPPORTED else "? ") + state.label)
            it.setForeground(QColor(colors[state]))
            self.caps_table.setItem(r, 1, it)
        self.caps_table.resizeRowsToContents()
        notes = [f"Fabricante: {caps.manufacturer}", f"Backend python-can: {caps.backend}"]
        if caps.nominal_bitrate_range:
            notes.append(f"Bitrate nominal: {format_bitrate(caps.nominal_bitrate_range[0])} – "
                         f"{format_bitrate(caps.nominal_bitrate_range[1])}")
        if caps.data_bitrate_range:
            notes.append(f"Data bitrate FD: até {format_bitrate(caps.data_bitrate_range[1])}")
        notes += [n for n in caps.notes if not n.startswith("⚠")]
        self.caps_notes.setText("<br>".join(notes))
        st = a.driver_status()
        ok, reason = a.backend_importable()
        if not ok:
            self.driver_banner.set(f"Módulo Python do backend indisponível: {reason}", "error")
        elif not st.ok:
            self.driver_banner.set(f"<b>{st.summary}</b><br>{st.hint}", "error")
        elif st.required:
            self.driver_banner.set(st.summary, "info")
        else:
            self.driver_banner.set("")
        self._update_lo_warning()

    def _on_protocol(self) -> None:
        fd = self.rb_fd.isChecked()
        self.data_bitrate.setEnabled(fd)
        self.dsp.setEnabled(fd)

    def _update_lo_warning(self) -> None:
        caps = self.app.adapters.capabilities(self._adapter().key)
        if not self.listen_only.isChecked():
            self.lo_warning.setText("")
        elif caps.listen_only is CapabilityState.UNSUPPORTED:
            self.lo_warning.setText("⚠ Esta interface NÃO suporta Listen-Only: o modo não será aplicado no hardware "
                                    "(a interface pode gerar ACK).")
        elif caps.listen_only is CapabilityState.UNKNOWN:
            self.lo_warning.setText("⚠ Suporte a Listen-Only não identificado para esta interface.")
        else:
            self.lo_warning.setText("")

    # ------------------------------------------------------------------ conexão
    def current_config(self) -> CANConfiguration:
        timing = BitTiming()
        if self.adv.isChecked():
            timing = BitTiming(sample_point=self.sp.value(), tseg1=self.tseg1.value() or None,
                               tseg2=self.tseg2.value() or None, sjw=self.sjw.value() or None,
                               data_sample_point=self.dsp.value() if self.rb_fd.isChecked() else None)
        channel = self.channel.currentData()
        if channel is None or self.channel.currentText() != self.channel.itemText(self.channel.currentIndex()):
            channel = self.channel.currentText().split(" — ")[0].strip()
        return CANConfiguration(
            adapter=self.adapter.currentData(), channel=str(channel),
            protocol=Protocol.FD if self.rb_fd.isChecked() else Protocol.CLASSICAL,
            bitrate=_combo_bitrate(self.bitrate), data_bitrate=_combo_bitrate(self.data_bitrate),
            listen_only=self.listen_only.isChecked(), timing=timing,
        )

    def _connect(self) -> None:
        try:
            cfg = self.current_config()
        except Exception as exc:
            show_error(self, exc, "Configuração inválida")
            return
        self.app.settings_store.update(simulate_traffic=self.sim_traffic.isChecked(),
                                       simulate_ecu=self.sim_ecu.isChecked(),
                                       simulator_extra_load_hz=self.sim_load.value())
        if self.adapter.currentData() == "virtual" and self.app.settings.autoload_demo_dbc and self.sim_traffic.isChecked():
            self.app.dbc.load_demo()
        self.btn_connect.setEnabled(False)
        name = self.profiles.currentItem().text() if self.profiles.currentItem() else None
        run_task(lambda: self.app.connection.connect(cfg, simulate=self.sim_traffic.isChecked(),
                                                     simulate_ecu=self.sim_ecu.isChecked(),
                                                     extra_load_hz=self.sim_load.value(), profile_name=name),
                 lambda _r: self.btn_connect.setEnabled(True),
                 lambda e: (self.btn_connect.setEnabled(True), show_error(self, e, "Falha na conexão")))

    def _on_conn(self, ev) -> None:
        c = self.app.connection
        self.btn_disconnect.setEnabled(c.is_connected)
        state = ev.state if ev else c.state
        if state is ConnectionState.CONNECTED:
            self.state_banner.set(f"Conectado: {c.description()}", "info")
        elif state is ConnectionState.LISTEN_ONLY:
            self.state_banner.set(f"Conectado em <b>Listen-Only</b>: {c.description()} — transmissões bloqueadas.",
                                  "warn")
        elif state is ConnectionState.ERROR and ev is not None:
            self.state_banner.set(ev.description, "error")
        elif state is ConnectionState.CONNECTING:
            self.state_banner.set("Conectando…", "info")
        else:
            self.state_banner.set("")
        if c.is_connected and c.capabilities and c.adapter and c.adapter.key == self.adapter.currentData():
            self._show_caps(c.capabilities)

    # ------------------------------------------------------------------ perfis
    def _reload_profiles(self) -> None:
        self.profiles.clear()
        for row in self.app.connection.list_profiles():
            self.profiles.addItem(row["name"])

    def apply_config(self, cfg: CANConfiguration) -> None:
        idx = self.adapter.findData(cfg.adapter)
        if idx >= 0:
            self.adapter.setCurrentIndex(idx)
        if self.channel.findData(cfg.channel) < 0:
            self.channel.addItem(cfg.channel, cfg.channel)
        self.channel.setCurrentIndex(self.channel.findData(cfg.channel))
        (self.rb_fd if cfg.is_fd else self.rb_classic).setChecked(True)
        for cb, val in ((self.bitrate, cfg.bitrate), (self.data_bitrate, cfg.data_bitrate)):
            i = cb.findData(val)
            if i >= 0:
                cb.setCurrentIndex(i)
            else:
                cb.setEditText(str(val))
        self.listen_only.setChecked(cfg.listen_only)
        t = cfg.timing
        self.adv.setChecked(not t.is_empty())
        if t.sample_point:
            self.sp.setValue(t.sample_point)
        self.tseg1.setValue(t.tseg1 or 0)
        self.tseg2.setValue(t.tseg2 or 0)
        self.sjw.setValue(t.sjw or 0)

    def _load_profile(self) -> None:
        item = self.profiles.currentItem()
        if not item:
            return
        try:
            self.apply_config(self.app.connection.load_profile(item.text()))
            self.app.settings_store.update(last_profile=item.text())
            self.window.show_message(f"Perfil '{item.text()}' carregado — clique em Conectar.")
        except Exception as exc:
            show_error(self, exc)

    def _save_profile(self) -> None:
        name, ok = QInputDialog.getText(self, "Salvar perfil", "Nome do perfil:",
                                        text=self.profiles.currentItem().text() if self.profiles.currentItem() else "")
        if not ok or not name.strip():
            return
        try:
            self.app.connection.save_profile(name.strip(), self.current_config())
            self.app.settings_store.update(last_profile=name.strip())
            self._reload_profiles()
        except Exception as exc:
            show_error(self, exc)

    def _dup_profile(self) -> None:
        item = self.profiles.currentItem()
        if item:
            self.app.connection.duplicate_profile(item.text())
            self._reload_profiles()

    def _del_profile(self) -> None:
        item = self.profiles.currentItem()
        if item and ask(self, f"Excluir o perfil '{item.text()}'?"):
            self.app.connection.delete_profile(item.text())
            self._reload_profiles()
