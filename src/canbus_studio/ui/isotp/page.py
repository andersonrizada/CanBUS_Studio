# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""ISO-TP Console — canal ISO 15765-2 configurável (todos os modos de endereçamento, CAN FD)."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from canbus_studio.core.exceptions import CanStudioError, ValidationError
from canbus_studio.core.message import format_ascii, format_hex
from canbus_studio.protocols.isotp.config import AddressingMode, IsoTpConfig
from canbus_studio.ui import theme
from canbus_studio.ui.qt_bridge import run_task
from canbus_studio.ui.widgets.common import Banner, CanIdEdit, Card, HexLineEdit, button, show_error
from canbus_studio.ui.widgets.page import Page


def _hex8(value: int) -> QSpinBox:
    s = QSpinBox()
    s.setRange(0, 0xFF)
    s.setDisplayIntegerBase(16)
    s.setPrefix("0x")
    s.setValue(value)
    s.setFont(theme.mono_font(10))
    return s


def _ms(value: int) -> QSpinBox:
    s = QSpinBox()
    s.setRange(1, 60_000)
    s.setSuffix(" ms")
    s.setValue(value)
    return s


class IsoTpPage(Page):
    title = "ISO-TP Console"
    subtitle = "Envio e recepção de PDUs ISO 15765-2 com segmentação, Flow Control e CAN FD"
    icon_name = "mdi6.transit-connection-variant"
    refresh_divider = 3

    def __init__(self, app, bridge, window) -> None:
        super().__init__(app, bridge, window)
        self.banner = Banner()
        self.root.addWidget(self.banner)
        split = QSplitter(Qt.Orientation.Horizontal)

        cfg = Card("Configuração do canal")
        form = QFormLayout()
        self.mode = QComboBox()
        for m in AddressingMode:
            self.mode.addItem(m.label, m)
        form.addRow("Endereçamento", self.mode)
        self.tx_id = CanIdEdit("7E0")
        self.rx_id = CanIdEdit("7E8")
        self.tx_id.setText("7E0")
        self.rx_id.setText("7E8")
        ids = QHBoxLayout()
        ids.addWidget(QLabel("TX"))
        ids.addWidget(self.tx_id)
        ids.addWidget(QLabel("RX"))
        ids.addWidget(self.rx_id)
        ids.addStretch(1)
        self.ids_row = QWidget()
        self.ids_row.setLayout(ids)
        form.addRow("IDs (hex)", self.ids_row)
        self.ta = _hex8(0x00)
        self.sa = _hex8(0xF1)
        self.ae = _hex8(0x00)
        addr = QHBoxLayout()
        for lbl, w in (("TA", self.ta), ("SA", self.sa), ("AE", self.ae)):
            addr.addWidget(QLabel(lbl))
            addr.addWidget(w)
        addr.addStretch(1)
        form.addRow("Endereços", addr)
        self.bs = QSpinBox()
        self.bs.setRange(0, 255)
        self.bs.setValue(8)
        self.stmin = QSpinBox()
        self.stmin.setRange(0, 0xF9)
        self.stmin.setToolTip("0–127 ms; 0xF1–0xF9 = 100–900 µs")
        fc = QHBoxLayout()
        fc.addWidget(QLabel("BS"))
        fc.addWidget(self.bs)
        fc.addWidget(QLabel("STmin"))
        fc.addWidget(self.stmin)
        fc.addStretch(1)
        form.addRow("Flow Control", fc)
        pad = QHBoxLayout()
        self.pad_on = QCheckBox("Padding")
        self.pad_on.setChecked(True)
        self.pad = _hex8(0xAA)
        pad.addWidget(self.pad_on)
        pad.addWidget(self.pad)
        pad.addStretch(1)
        form.addRow("Preenchimento", pad)
        tg = QGridLayout()
        self.n_as = _ms(1000)
        self.n_ar = _ms(1000)
        self.n_bs = _ms(1000)
        self.n_cr = _ms(1000)
        for i, (lbl, w) in enumerate((("N_As", self.n_as), ("N_Ar", self.n_ar), ("N_Bs", self.n_bs),
                                      ("N_Cr", self.n_cr))):
            tg.addWidget(QLabel(lbl), i // 2, (i % 2) * 2)
            tg.addWidget(w, i // 2, (i % 2) * 2 + 1)
        form.addRow("Timeouts", tg)
        self.max_size = QSpinBox()
        self.max_size.setRange(1, 1_000_000)
        self.max_size.setValue(4095)
        self.max_size.setSuffix(" bytes")
        form.addRow("PDU máxima", self.max_size)
        fd = QHBoxLayout()
        self.fd = QCheckBox("CAN FD")
        self.dl = QComboBox()
        for n in (8, 12, 16, 20, 24, 32, 48, 64):
            self.dl.addItem(f"{n} bytes", n)
        self.brs = QCheckBox("BRS")
        fd.addWidget(self.fd)
        fd.addWidget(QLabel("TX_DL"))
        fd.addWidget(self.dl)
        fd.addWidget(self.brs)
        fd.addStretch(1)
        form.addRow("Camada CAN", fd)
        cfg.body.addLayout(form)
        self.describe = QLabel("")
        self.describe.setWordWrap(True)
        self.describe.setObjectName("Muted")
        cfg.body.addWidget(self.describe)
        cb = QHBoxLayout()
        self.btn_open = button("Abrir canal", "mdi6.lan-connect", "primary")
        self.btn_close = button("Fechar", "mdi6.lan-disconnect")
        self.btn_uds = button("Preset UDS 7E0/7E8", "mdi6.car-cog")
        cb.addWidget(self.btn_open)
        cb.addWidget(self.btn_close)
        cb.addStretch(1)
        cb.addWidget(self.btn_uds)
        cfg.body.addLayout(cb)
        cfg.body.addStretch(1)
        split.addWidget(cfg)

        con = Card("Console")
        srow = QHBoxLayout()
        self.payload = HexLineEdit("22 F1 90")
        self.payload.setText("22 F1 90")
        self.functional = QCheckBox("Funcional")
        self.functional.setToolTip("Envia pelo endereço funcional (somente Single Frame)")
        self.btn_send = button("Enviar PDU", "mdi6.send", "primary")
        self.btn_send.setShortcut("Ctrl+Return")
        srow.addWidget(QLabel("PDU (hex)"))
        srow.addWidget(self.payload, 1)
        srow.addWidget(self.functional)
        srow.addWidget(self.btn_send)
        con.body.addLayout(srow)
        self.payload_info = QLabel("")
        self.payload_info.setObjectName("Muted")
        con.body.addWidget(self.payload_info)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Hora", "Dir", "Tam.", "Dados (hex)", "Status", "Detalhe"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.setFont(theme.mono_font(9))
        self.table.setWordWrap(True)
        con.body.addWidget(self.table, 1)
        hb = QHBoxLayout()
        self.btn_copy = button("Copiar selecionado", "mdi6.content-copy")
        self.btn_clear = button("Limpar", "mdi6.broom")
        hb.addWidget(self.btn_copy)
        hb.addStretch(1)
        hb.addWidget(self.btn_clear)
        con.body.addLayout(hb)
        split.addWidget(con)
        split.setSizes([430, 800])
        self.root.addWidget(split, 1)

        self._seen = -1
        self._sending = False
        self.mode.currentIndexChanged.connect(self._update_form)
        self.fd.toggled.connect(self._update_form)
        self.pad_on.toggled.connect(self.pad.setEnabled)
        for w in (self.tx_id, self.rx_id):
            w.textChanged.connect(self._update_form)
        self.btn_open.clicked.connect(self._open)
        self.btn_close.clicked.connect(self._close)
        self.btn_uds.clicked.connect(self._preset_uds)
        self.btn_send.clicked.connect(self._send)
        self.payload.textChanged.connect(self._payload_changed)
        self.btn_clear.clicked.connect(self.app.isotp.clear_history)
        self.btn_copy.clicked.connect(self._copy)
        bridge.connection_changed.connect(lambda _e: self._update_state())
        bridge.module_status.connect(lambda ev: ev.module == "isotp" and self._update_state())
        self._update_form()
        self._payload_changed()
        self._update_state()

    # ------------------------------------------------------------------ configuração
    def config(self) -> IsoTpConfig:
        mode = AddressingMode(self.mode.currentData())
        try:
            tx = self.tx_id.value() if mode.uses_ids else 0
            rx = self.rx_id.value() if mode.uses_ids else 0
        except ValueError as exc:
            raise ValidationError(f"ID inválido: {exc}") from exc
        return IsoTpConfig(
            addressing_mode=mode, tx_id=tx, rx_id=rx, target_address=self.ta.value(),
            source_address=self.sa.value(), address_extension=self.ae.value(), block_size=self.bs.value(),
            stmin=self.stmin.value(), tx_padding=self.pad.value() if self.pad_on.isChecked() else None,
            n_as_ms=self.n_as.value(), n_ar_ms=self.n_ar.value(), n_bs_ms=self.n_bs.value(),
            n_cr_ms=self.n_cr.value(), max_frame_size=self.max_size.value(), can_fd=self.fd.isChecked(),
            tx_data_length=self.dl.currentData() if self.fd.isChecked() else 8,
            bitrate_switch=self.brs.isChecked() and self.fd.isChecked(),
        )

    def _update_form(self) -> None:
        mode = AddressingMode(self.mode.currentData())
        self.ids_row.setEnabled(mode.uses_ids)
        self.ta.setEnabled(mode.uses_ta_sa)
        self.sa.setEnabled(mode.uses_ta_sa)
        self.ae.setEnabled(mode.uses_ae)
        self.dl.setEnabled(self.fd.isChecked())
        self.brs.setEnabled(self.fd.isChecked())
        try:
            c = self.config()
            self.describe.setText(c.describe() + f" · Single Frame até {c.max_single_frame} bytes")
            self.describe.setStyleSheet("")
        except (CanStudioError, ValueError) as exc:
            text = exc.message if isinstance(exc, CanStudioError) else str(exc).splitlines()[-1]
            self.describe.setText("✖ " + text)
            self.describe.setStyleSheet(f"color: {theme.current().error};")

    def _preset_uds(self) -> None:
        self.mode.setCurrentIndex(self.mode.findData(AddressingMode.NORMAL_11))
        self.tx_id.setText("7E0")
        self.rx_id.setText("7E8")
        self.bs.setValue(8)
        self.stmin.setValue(0)
        self.pad_on.setChecked(True)
        self.pad.setValue(0xAA)
        self.fd.setChecked(False)

    def _open(self) -> None:
        try:
            self.app.isotp.open(self.config())
        except (CanStudioError, ValueError) as exc:
            show_error(self, exc if isinstance(exc, CanStudioError) else ValidationError(str(exc)),
                       "Falha ao abrir canal ISO-TP")
        self._update_state()

    def _close(self) -> None:
        self.app.isotp.close()
        self._update_state()

    def _update_state(self) -> None:
        connected = self.app.connection.is_connected
        is_open = self.app.isotp.is_open
        self.btn_open.setEnabled(connected and not is_open)
        self.btn_close.setEnabled(is_open)
        self.btn_send.setEnabled(is_open and not self._sending)
        for w in (self.mode, self.ids_row, self.bs, self.stmin, self.fd, self.dl, self.brs, self.pad_on, self.pad,
                  self.n_as, self.n_ar, self.n_bs, self.n_cr, self.max_size, self.btn_uds):
            w.setEnabled(not is_open)
        if not is_open:
            self._update_form()
        if not connected:
            self.banner.set("Conecte-se a uma interface. Dica: o Virtual CAN inclui uma ECU UDS simulada em "
                            "0x7E0/0x7E8 (ex.: envie 22 F1 90 para ler o VIN).", "info")
        elif is_open and self.app.isotp.config is not None:
            self.banner.set("Canal aberto: " + self.app.isotp.config.describe(), "info")
        else:
            self.banner.set("")

    # ------------------------------------------------------------------ console
    def _payload_changed(self) -> None:
        try:
            n = len(self.payload.value())
            self.payload_info.setText(f"{n} byte(s)" + (" — será segmentado (multi-frame)" if n > 7 else ""))
        except (CanStudioError, ValueError):
            self.payload_info.setText("")

    def _send(self) -> None:
        try:
            data = self.payload.value()
        except (CanStudioError, ValueError) as exc:
            show_error(self, exc if isinstance(exc, CanStudioError) else ValidationError(str(exc)))
            return
        if not data:
            return
        functional = self.functional.isChecked()
        self._sending = True
        self.btn_send.setEnabled(False)

        def finish(_r=None) -> None:
            self._sending = False
            self._update_state()

        def fail(exc) -> None:
            finish()
            show_error(self, exc, "Falha no envio ISO-TP")

        run_task(lambda: self.app.isotp.send(data, functional), finish, fail)

    def _copy(self) -> None:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        lines = [" | ".join(self.table.item(r, c).text() for c in range(6) if self.table.item(r, c)) for r in rows]
        if lines:
            QGuiApplication.clipboard().setText("\n".join(lines))

    def refresh(self) -> None:
        count, events = self.app.isotp.snapshot()
        if count == self._seen:
            return
        self._seen = count
        p = theme.current()
        events = events[-1000:]
        self.table.setRowCount(len(events))
        for r, ev in enumerate(events):
            color = {"TX": p.tx, "RX": p.rx}.get(ev.direction, p.error)
            data_txt = format_hex(ev.data)
            if ev.data and len(ev.data) <= 64:
                ascii_txt = format_ascii(ev.data)
                if sum(c.isalnum() for c in ascii_txt) > len(ascii_txt) * 0.6:
                    data_txt += f"   |{ascii_txt}|"
            vals = (datetime.fromtimestamp(ev.timestamp).strftime("%H:%M:%S.%f")[:-3], ev.direction,
                    str(len(ev.data)), data_txt, ev.status.value, ev.detail)
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c == 1:
                    it.setForeground(QColor(color))
                if c == 4 and ev.status.name == "ERROR":
                    it.setForeground(QColor(p.error))
                self.table.setItem(r, c, it)
        self.table.scrollToBottom()
