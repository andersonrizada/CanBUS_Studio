# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""UDS Diagnostics — sessões, segurança, DIDs, DTCs, rotinas e requisições raw (ISO 14229)."""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import datetime
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from canbus_studio.core.exceptions import CanStudioError, ValidationError
from canbus_studio.core.message import format_hex, parse_hex_payload
from canbus_studio.protocols.isotp.config import AddressingMode, IsoTpConfig
from canbus_studio.protocols.uds.client import UdsProfile, UdsResult
from canbus_studio.protocols.uds.did_catalog import DidCodec, DidDefinition
from canbus_studio.protocols.uds.dtc_decoder import (
    RESET_NAMES,
    SESSION_NAMES,
    STATUS_BITS,
    DtcRecord,
    parse_dtc,
)
from canbus_studio.services.uds_service import CRITICAL_SERVICES, TesterPresentConfig
from canbus_studio.ui import theme
from canbus_studio.ui.qt_bridge import run_task
from canbus_studio.ui.widgets.common import (
    Banner,
    CanIdEdit,
    Card,
    HexLineEdit,
    StatusDot,
    ask,
    button,
    confirm_danger,
    icon,
    show_error,
)
from canbus_studio.ui.widgets.page import Page


def _hex_spin(maximum: int, value: int = 0, digits: int = 2) -> QSpinBox:
    s = QSpinBox()
    s.setRange(0, maximum)
    s.setDisplayIntegerBase(16)
    s.setPrefix("0x")
    s.setValue(value)
    s.setFont(theme.mono_font(10))
    s.setMinimumWidth(60 + digits * 8)
    return s


def _ro(text: Any) -> QTableWidgetItem:
    it = QTableWidgetItem("" if text is None else str(text))
    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
    return it


class ProfileDialog(QDialog):
    def __init__(self, parent: QWidget, profile: UdsProfile) -> None:
        super().__init__(parent)
        self.setWindowTitle("Perfil de ECU (UDS)")
        self.setMinimumWidth(460)
        c = profile.isotp
        form = QFormLayout(self)
        self.name = QLineEdit(profile.name)
        self.mode = QComboBox()
        for m in AddressingMode:
            self.mode.addItem(m.label, m)
        self.mode.setCurrentIndex(self.mode.findData(c.addressing_mode))
        self.tx = CanIdEdit()
        self.rx = CanIdEdit()
        self.tx.set_value(c.tx_id, c.tx_id > 0x7FF)
        self.rx.set_value(c.rx_id, c.rx_id > 0x7FF)
        self.ta = _hex_spin(0xFF, c.target_address)
        self.sa = _hex_spin(0xFF, c.source_address)
        self.func_on = QCheckBox("Endereço funcional")
        self.func_on.setChecked(profile.functional_id is not None)
        self.func = CanIdEdit("7DF")
        self.func.setText(f"{profile.functional_id:X}" if profile.functional_id is not None else "7DF")
        self.fd = QCheckBox("CAN FD")
        self.fd.setChecked(c.can_fd)
        self.dl = QComboBox()
        for n in (8, 12, 16, 20, 24, 32, 48, 64):
            self.dl.addItem(str(n), n)
        self.dl.setCurrentIndex(max(0, self.dl.findData(c.tx_data_length)))
        self.pad_on = QCheckBox("Padding")
        self.pad_on.setChecked(c.tx_padding is not None)
        self.pad = _hex_spin(0xFF, c.tx_padding if c.tx_padding is not None else 0xAA)
        self.bs = QSpinBox()
        self.bs.setRange(0, 255)
        self.bs.setValue(c.block_size)
        self.stmin = QSpinBox()
        self.stmin.setRange(0, 0xF9)
        self.stmin.setValue(c.stmin)
        self.p2 = QSpinBox()
        self.p2.setRange(10, 60_000)
        self.p2.setSuffix(" ms")
        self.p2.setValue(profile.p2_ms)
        self.p2s = QSpinBox()
        self.p2s.setRange(50, 600_000)
        self.p2s.setSuffix(" ms")
        self.p2s.setValue(profile.p2_star_ms)
        self.script = QLineEdit(profile.security_script_path or "")
        self.script.setPlaceholderText("Script Python com compute_key(level, seed) (opcional)")
        sb = button("", "mdi6.folder-outline")
        sb.clicked.connect(self._pick_script)
        row = QHBoxLayout()
        row.addWidget(self.script, 1)
        row.addWidget(sb)
        ids = QHBoxLayout()
        ids.addWidget(QLabel("TX"))
        ids.addWidget(self.tx)
        ids.addWidget(QLabel("RX"))
        ids.addWidget(self.rx)
        addr = QHBoxLayout()
        addr.addWidget(QLabel("TA"))
        addr.addWidget(self.ta)
        addr.addWidget(QLabel("SA"))
        addr.addWidget(self.sa)
        func = QHBoxLayout()
        func.addWidget(self.func_on)
        func.addWidget(self.func)
        fdrow = QHBoxLayout()
        fdrow.addWidget(self.fd)
        fdrow.addWidget(QLabel("TX_DL"))
        fdrow.addWidget(self.dl)
        fdrow.addWidget(self.pad_on)
        fdrow.addWidget(self.pad)
        fc = QHBoxLayout()
        fc.addWidget(QLabel("BS"))
        fc.addWidget(self.bs)
        fc.addWidget(QLabel("STmin"))
        fc.addWidget(self.stmin)
        tm = QHBoxLayout()
        tm.addWidget(QLabel("P2"))
        tm.addWidget(self.p2)
        tm.addWidget(QLabel("P2*"))
        tm.addWidget(self.p2s)
        form.addRow("Nome", self.name)
        form.addRow("Endereçamento", self.mode)
        form.addRow("IDs físicos", ids)
        form.addRow("Endereços", addr)
        form.addRow("", func)
        form.addRow("Camada CAN", fdrow)
        form.addRow("Flow Control", fc)
        form.addRow("Timeouts", tm)
        form.addRow("Seed→Key", row)
        self.error = QLabel("")
        self.error.setStyleSheet(f"color: {theme.current().error};")
        self.error.setWordWrap(True)
        form.addRow(self.error)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.result_profile: UdsProfile | None = None

    def _pick_script(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Script Seed→Key", "", "Python (*.py)")
        if p:
            self.script.setText(p)

    def _ok(self) -> None:
        try:
            mode = AddressingMode(self.mode.currentData())
            iso = IsoTpConfig(
                addressing_mode=mode, tx_id=self.tx.value() if mode.uses_ids else 0,
                rx_id=self.rx.value() if mode.uses_ids else 0, target_address=self.ta.value(),
                source_address=self.sa.value(), can_fd=self.fd.isChecked(),
                tx_data_length=self.dl.currentData() if self.fd.isChecked() else 8,
                tx_padding=self.pad.value() if self.pad_on.isChecked() else None, block_size=self.bs.value(),
                stmin=self.stmin.value(), n_bs_ms=max(1000, self.p2.value()),
            )
            name = self.name.text().strip()
            if not name:
                raise ValidationError("Informe um nome para o perfil")
            self.result_profile = UdsProfile(
                name=name, isotp=iso, functional_id=self.func.value() if self.func_on.isChecked() else None,
                p2_ms=self.p2.value(), p2_star_ms=self.p2s.value(),
                security_script_path=self.script.text().strip() or None)
        except (CanStudioError, ValueError) as exc:
            self.error.setText(exc.message if isinstance(exc, CanStudioError) else str(exc).splitlines()[-1])
            return
        self.accept()


class DidDialog(QDialog):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Novo DID customizado")
        form = QFormLayout(self)
        self.did = _hex_spin(0xFFFF, 0x0100, 4)
        self.name = QLineEdit()
        self.codec = QComboBox()
        for c in DidCodec:
            self.codec.addItem(c.value, c)
        self.endian = QComboBox()
        self.endian.addItems(["big", "little"])
        self.scale = QDoubleSpinBox()
        self.scale.setDecimals(6)
        self.scale.setRange(-1e9, 1e9)
        self.scale.setValue(1.0)
        self.unit = QLineEdit()
        self.desc = QLineEdit()
        for lbl, w in (("DID", self.did), ("Nome", self.name), ("Codec", self.codec), ("Endianness", self.endian),
                       ("Fator", self.scale), ("Unidade", self.unit), ("Descrição", self.desc)):
            form.addRow(lbl, w)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def definition(self) -> DidDefinition:
        return DidDefinition(did=self.did.value(), name=self.name.text().strip() or f"DID {self.did.value():04X}",
                             codec=DidCodec(self.codec.currentData()), endianness=self.endian.currentText(),
                             scale=self.scale.value(), unit=self.unit.text().strip(),
                             description=self.desc.text().strip())


class UdsPage(Page):
    title = "UDS Diagnostics"
    subtitle = "ISO 14229 sobre ISO-TP — operações críticas exigem confirmação e são auditadas"
    icon_name = "mdi6.car-wrench"
    refresh_divider = 3

    def __init__(self, app, bridge, window) -> None:
        super().__init__(app, bridge, window)
        self.uds = app.uds
        self._busy = False
        self._cancel = threading.Event()
        self._seen_results = -1
        self._seen_pdus = -1
        self.dtcs: list[DtcRecord] = []

        self.banner = Banner()
        self.root.addWidget(self.banner)

        # ---------------------------------------------------- barra de sessão
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Perfil"))
        self.profile = QComboBox()
        self.profile.setMinimumWidth(240)
        bar.addWidget(self.profile)
        self.btn_prof_edit = button("", "mdi6.pencil-outline", tooltip="Editar perfil")
        self.btn_prof_new = button("", "mdi6.plus", tooltip="Novo perfil")
        self.btn_prof_del = button("", "mdi6.delete-outline", tooltip="Excluir perfil")
        for b in (self.btn_prof_edit, self.btn_prof_new, self.btn_prof_del):
            bar.addWidget(b)
        self.btn_connect = button("Conectar", "mdi6.lan-connect", "primary")
        bar.addWidget(self.btn_connect)
        bar.addSpacing(12)
        self.dot = StatusDot()
        bar.addWidget(self.dot)
        self.state_lbl = QLabel("Desconectado")
        self.state_lbl.setStyleSheet("font-weight: 600;")
        bar.addWidget(self.state_lbl)
        bar.addStretch(1)
        self.tp = QCheckBox("TesterPresent")
        self.tp_interval = QDoubleSpinBox()
        self.tp_interval.setRange(0.5, 10)
        self.tp_interval.setValue(2.0)
        self.tp_interval.setSuffix(" s")
        self.tp_suppress = QCheckBox("Suprimir resposta")
        self.tp_suppress.setChecked(True)
        for w in (self.tp, self.tp_interval, self.tp_suppress):
            bar.addWidget(w)
        self.busy_lbl = QLabel("")
        self.busy_lbl.setStyleSheet(f"color: {theme.current().warning};")
        bar.addWidget(self.busy_lbl)
        self.btn_cancel = button("Cancelar", "mdi6.close-circle-outline")
        self.btn_cancel.setVisible(False)
        bar.addWidget(self.btn_cancel)
        self.root.addLayout(bar)

        split = QSplitter(Qt.Orientation.Vertical)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_session_tab(), icon("mdi6.shield-key-outline"), "Sessão e Segurança")
        self.tabs.addTab(self._build_did_tab(), icon("mdi6.tag-text-outline"), "DIDs")
        self.tabs.addTab(self._build_dtc_tab(), icon("mdi6.alert-circle-outline"), "DTCs")
        self.tabs.addTab(self._build_routine_tab(), icon("mdi6.cog-play-outline"), "Rotinas")
        self.tabs.addTab(self._build_raw_tab(), icon("mdi6.console"), "Requisição raw")
        split.addWidget(self.tabs)

        logs = QTabWidget()
        self.results = QTableWidget(0, 7)
        self.results.setHorizontalHeaderLabels(["Hora", "Serviço", "Requisição", "Resposta", "Status", "Mensagem",
                                                "ms"])
        self.results.verticalHeader().setVisible(False)
        self.results.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.results.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.results.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.results.setColumnWidth(1, 240)
        self.results.setColumnWidth(2, 160)
        self.results.setColumnWidth(3, 220)
        self.results.setFont(theme.mono_font(9))
        logs.addTab(self.results, icon("mdi6.format-list-checks"), "Resultados")
        self.pdus = QPlainTextEdit()
        self.pdus.setReadOnly(True)
        self.pdus.setFont(theme.mono_font(9))
        self.pdus.setMaximumBlockCount(5000)
        logs.addTab(self.pdus, icon("mdi6.swap-horizontal"), "PDUs (ISO-TP)")
        split.addWidget(logs)
        split.setSizes([430, 300])
        self.root.addWidget(split, 1)

        self.btn_connect.clicked.connect(self._toggle_connect)
        self.btn_prof_edit.clicked.connect(lambda: self._edit_profile(False))
        self.btn_prof_new.clicked.connect(lambda: self._edit_profile(True))
        self.btn_prof_del.clicked.connect(self._delete_profile)
        self.tp.toggled.connect(self._toggle_tp)
        self.btn_cancel.clicked.connect(self._cancel.set)
        bridge.connection_changed.connect(lambda _e: self._update_state())
        bridge.module_status.connect(lambda ev: ev.module == "uds" and self._update_state())
        self._load_profiles()
        self._load_dids()
        self._update_state()

    # ================================================================== abas
    def _build_session_tab(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        sess = Card("Sessão de diagnóstico (0x10)")
        g = QGridLayout()
        self.session_btns: list[QPushButton] = []
        for i, (sid, name) in enumerate(SESSION_NAMES.items()):
            b = button(f"{name} (0x{sid:02X})", "mdi6.swap-horizontal-circle-outline")
            b.clicked.connect(lambda _c=False, s=sid: self._op(lambda: self.uds.change_session(s)))
            g.addWidget(b, i // 2, i % 2)
            self.session_btns.append(b)
        sess.body.addLayout(g)
        cr = QHBoxLayout()
        self.custom_session = _hex_spin(0x7F, 0x40)
        b = button("Outra sessão", "mdi6.swap-horizontal")
        b.clicked.connect(lambda: self._op(lambda: self.uds.change_session(self.custom_session.value())))
        self.session_btns.append(b)
        cr.addWidget(self.custom_session)
        cr.addWidget(b)
        cr.addStretch(1)
        sess.body.addLayout(cr)
        sess.body.addSpacing(10)
        sess.body.addWidget(QLabel("ECU Reset (0x11) — operação crítica"))
        rr = QHBoxLayout()
        self.reset_type = QComboBox()
        for rid, name in RESET_NAMES.items():
            self.reset_type.addItem(f"{name} (0x{rid:02X})", rid)
        self.btn_reset = button("Executar reset", "mdi6.restart-alert", "danger")
        self.btn_reset.clicked.connect(self._ecu_reset)
        rr.addWidget(self.reset_type)
        rr.addWidget(self.btn_reset)
        rr.addStretch(1)
        sess.body.addLayout(rr)
        sess.body.addStretch(1)
        lay.addWidget(sess)

        sec = Card("Security Access (0x27)")
        f = QFormLayout()
        self.sec_level = QSpinBox()
        self.sec_level.setRange(1, 0x7D)
        self.sec_level.setSingleStep(2)
        self.sec_level.setDisplayIntegerBase(16)
        self.sec_level.setPrefix("0x")
        f.addRow("Nível (ímpar)", self.sec_level)
        self.provider = QComboBox()
        for k, lbl in (("demo", "Algoritmo do simulador (demo)"), ("xor", "XOR com máscara"),
                       ("manual", "Chave manual"), ("script", "Script Python")):
            self.provider.addItem(lbl, k)
        f.addRow("Seed→Key", self.provider)
        pr = QHBoxLayout()
        self.provider_value = QLineEdit()
        self.provider_value.setFont(theme.mono_font(10))
        self.provider_btn = button("", "mdi6.folder-outline")
        self.provider_btn.clicked.connect(self._pick_sec_script)
        pr.addWidget(self.provider_value, 1)
        pr.addWidget(self.provider_btn)
        f.addRow("Parâmetro", pr)
        sec.body.addLayout(f)
        br = QHBoxLayout()
        self.btn_unlock = button("Desbloquear", "mdi6.lock-open-variant-outline", "primary")
        self.btn_seed = button("Somente Request Seed", "mdi6.key-outline")
        br.addWidget(self.btn_unlock)
        br.addWidget(self.btn_seed)
        br.addStretch(1)
        sec.body.addLayout(br)
        kr = QHBoxLayout()
        self.key_edit = HexLineEdit("chave calculada externamente")
        self.btn_key = button("Send Key", "mdi6.key-arrow-right")
        kr.addWidget(self.key_edit, 1)
        kr.addWidget(self.btn_key)
        sec.body.addLayout(kr)
        self.sec_info = QLabel("")
        self.sec_info.setWordWrap(True)
        self.sec_info.setObjectName("Muted")
        sec.body.addWidget(self.sec_info)
        sec.body.addStretch(1)
        lay.addWidget(sec)
        self.provider.currentIndexChanged.connect(self._provider_changed)
        self.btn_unlock.clicked.connect(self._unlock)
        self.btn_seed.clicked.connect(lambda: self._op(lambda: self.uds.request_seed(self.sec_level.value())))
        self.btn_key.clicked.connect(self._send_key)
        self._provider_changed()
        return w

    def _build_did_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        bar = QHBoxLayout()
        self.btn_did_read = button("Ler selecionados", "mdi6.download", "primary")
        self.btn_did_read_all = button("Varrer catálogo", "mdi6.magnify-scan")
        self.btn_did_add = button("Novo DID", "mdi6.plus")
        self.btn_did_del = button("Excluir DID", "mdi6.delete-outline")
        for b in (self.btn_did_read, self.btn_did_read_all, self.btn_did_add, self.btn_did_del):
            bar.addWidget(b)
        bar.addStretch(1)
        bar.addWidget(QLabel("Ler DID avulso"))
        self.did_single = _hex_spin(0xFFFF, 0xF190, 4)
        b = button("Ler", "mdi6.download")
        b.clicked.connect(lambda: self._op(lambda: self.uds.read_did(self.did_single.value()), self._did_results))
        self.btn_did_single = b
        bar.addWidget(self.did_single)
        bar.addWidget(b)
        lay.addLayout(bar)
        self.did_table = QTableWidget(0, 6)
        self.did_table.setHorizontalHeaderLabels(["DID", "Nome", "Codec", "Valor", "Raw (hex)", "Status"])
        self.did_table.verticalHeader().setVisible(False)
        self.did_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.did_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.did_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.did_table.setColumnWidth(1, 230)
        lay.addWidget(self.did_table, 1)
        wr = QHBoxLayout()
        wr.addWidget(QLabel("Escrever (0x2E) no DID selecionado:"))
        self.did_write_value = QLineEdit()
        self.did_write_value.setPlaceholderText("valor conforme o codec (ASCII, HEX ou números separados por vírgula)")
        self.btn_did_write = button("Escrever", "mdi6.upload", "danger")
        wr.addWidget(self.did_write_value, 1)
        wr.addWidget(self.btn_did_write)
        lay.addLayout(wr)
        self.btn_did_read.clicked.connect(lambda: self._read_dids(False))
        self.btn_did_read_all.clicked.connect(lambda: self._read_dids(True))
        self.btn_did_add.clicked.connect(self._add_did)
        self.btn_did_del.clicked.connect(self._delete_did)
        self.btn_did_write.clicked.connect(self._write_did)
        return w

    def _build_dtc_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        mask_row = QHBoxLayout()
        mask_row.addWidget(QLabel("Máscara de status:"))
        self.mask_bits: list[QCheckBox] = []
        for bit, name, desc in STATUS_BITS:
            cb = QCheckBox(name.replace("testNotCompleted", "notCompl.").replace("ThisOperationCycle", "ThisCycle"))
            cb.setToolTip(f"bit {bit}: {desc}")
            cb.setChecked(bit in (0, 2, 3))
            self.mask_bits.append(cb)
        grid = QGridLayout()
        for i, cb in enumerate(self.mask_bits):
            grid.addWidget(cb, i // 4, i % 4)
        mask_row.addLayout(grid, 1)
        self.mask_lbl = QLabel("")
        self.mask_lbl.setFont(theme.mono_font(10))
        mask_row.addWidget(self.mask_lbl)
        lay.addLayout(mask_row)
        bar = QHBoxLayout()
        self.btn_dtc_count = button("Contar (0x19 01)", "mdi6.counter")
        self.btn_dtc_read = button("Ler DTCs (0x19 02)", "mdi6.download", "primary")
        self.btn_dtc_snap = button("Snapshot (0x19 04)", "mdi6.camera-outline")
        self.btn_dtc_ext = button("Dados estendidos (0x19 06)", "mdi6.database-search-outline")
        self.btn_dtc_clear = button("Limpar DTCs (0x14)", "mdi6.delete-alert-outline", "danger")
        for b in (self.btn_dtc_count, self.btn_dtc_read, self.btn_dtc_snap, self.btn_dtc_ext):
            bar.addWidget(b)
        bar.addStretch(1)
        bar.addWidget(self.btn_dtc_clear)
        lay.addLayout(bar)
        self.dtc_table = QTableWidget(0, 5)
        self.dtc_table.setHorizontalHeaderLabels(["DTC", "Categoria", "Hex", "Status", "Flags"])
        self.dtc_table.verticalHeader().setVisible(False)
        self.dtc_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.dtc_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.dtc_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.dtc_table, 1)
        for cb in self.mask_bits:
            cb.toggled.connect(self._mask_changed)
        self._mask_changed()
        self.btn_dtc_count.clicked.connect(lambda: self._op(lambda: self.uds.read_dtc_count(self._mask())))
        self.btn_dtc_read.clicked.connect(lambda: self._op(lambda: self.uds.read_dtcs(self._mask()), self._show_dtcs))
        self.btn_dtc_snap.clicked.connect(lambda: self._dtc_detail(True))
        self.btn_dtc_ext.clicked.connect(lambda: self._dtc_detail(False))
        self.btn_dtc_clear.clicked.connect(self._clear_dtcs)
        return w

    def _build_routine_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        card = Card("Routine Control (0x31) — operação crítica")
        f = QFormLayout()
        self.routine_id = _hex_spin(0xFFFF, 0xFF00, 4)
        self.routine_type = QComboBox()
        for v, lbl in ((1, "Start (0x01)"), (2, "Stop (0x02)"), (3, "Request Results (0x03)")):
            self.routine_type.addItem(lbl, v)
        self.routine_data = HexLineEdit("parâmetros opcionais")
        f.addRow("Routine ID", self.routine_id)
        f.addRow("Controle", self.routine_type)
        f.addRow("Dados", self.routine_data)
        card.body.addLayout(f)
        self.btn_routine = button("Executar rotina", "mdi6.play-circle-outline", "danger")
        self.btn_routine.clicked.connect(self._routine)
        r = QHBoxLayout()
        r.addWidget(self.btn_routine)
        r.addStretch(1)
        card.body.addLayout(r)
        card.body.addWidget(QLabel("Simulador: 0xFF00 (apagar memória, requer sessão estendida + segurança) e "
                                   "0x0203 (autoteste)."))
        lay.addWidget(card)
        lay.addStretch(1)
        return w

    def _build_raw_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        card = Card("Requisição UDS raw")
        r = QHBoxLayout()
        self.raw_req = HexLineEdit("22 F1 90")
        self.raw_req.setText("22 F1 90")
        self.raw_func = QCheckBox("Funcional")
        self.btn_raw = button("Enviar", "mdi6.send", "primary")
        self.btn_raw.setShortcut("Ctrl+Return")
        r.addWidget(self.raw_req, 1)
        r.addWidget(self.raw_func)
        r.addWidget(self.btn_raw)
        card.body.addLayout(r)
        card.body.addWidget(QLabel("Serviços 0x11, 0x14, 0x2E e 0x31 pedem confirmação. NRC 0x78 (responsePending) "
                                   "é tratado automaticamente com P2*."))
        self.raw_resp = QPlainTextEdit()
        self.raw_resp.setReadOnly(True)
        self.raw_resp.setFont(theme.mono_font(10))
        card.body.addWidget(self.raw_resp, 1)
        lay.addWidget(card, 1)
        self.btn_raw.clicked.connect(self._raw)
        return w

    # ================================================================== infraestrutura
    def _op(self, fn: Callable[[], Any], on_result: Callable[[Any], None] | None = None,
            label: str = "Executando…") -> None:
        if self._busy:
            return
        self._busy = True
        self._cancel.clear()
        self.busy_lbl.setText(label)
        self._update_state()

        def done(res) -> None:
            self._busy = False
            self.busy_lbl.setText("")
            self.btn_cancel.setVisible(False)
            self._update_state()
            if on_result is not None:
                on_result(res)
            self.refresh()

        def fail(exc) -> None:
            done(None)
            show_error(self, exc, "UDS")

        run_task(fn, done, fail)

    def _update_state(self) -> None:
        connected_bus = self.app.connection.is_connected
        on = self.uds.is_connected
        s = self.uds.state
        p = theme.current()
        self.btn_connect.setText("Desconectar" if on else "Conectar")
        self.btn_connect.setEnabled(connected_bus or on)
        for w in (self.profile, self.btn_prof_edit, self.btn_prof_new, self.btn_prof_del):
            w.setEnabled(not on)
        enabled = on and not self._busy
        for w in self.session_btns + [self.btn_reset, self.btn_unlock, self.btn_seed, self.btn_key,
                                      self.btn_did_read, self.btn_did_read_all, self.btn_did_single,
                                      self.btn_did_write, self.btn_dtc_count, self.btn_dtc_read, self.btn_dtc_snap,
                                      self.btn_dtc_ext, self.btn_dtc_clear, self.btn_routine, self.btn_raw]:
            w.setEnabled(enabled)
        self.tp.setEnabled(on)
        self.tp.blockSignals(True)
        self.tp.setChecked(s.tester_present)
        self.tp.blockSignals(False)
        if on:
            sec = f"desbloqueado 0x{s.unlocked_level:02X}" if s.unlocked_level else "bloqueado"
            self.state_lbl.setText(f"{s.profile} · sessão {SESSION_NAMES.get(s.session, hex(s.session))} "
                                   f"(0x{s.session:02X}) · segurança {sec}")
            self.dot.set_color(p.success)
        else:
            self.state_lbl.setText("Desconectado")
            self.dot.set_color(p.border)
        if not connected_bus:
            self.banner.set("Conecte-se a um barramento primeiro. No Virtual CAN, a ECU simulada responde em "
                            "0x7E0/0x7E8 (funcional 0x7DF).", "info")
        elif self.app.connection.is_physical and on:
            self.banner.set("Conectado a uma ECU REAL: escrita de DIDs, reset, limpeza de DTCs e rotinas podem "
                            "alterar o comportamento do veículo.", "warn")
        else:
            self.banner.set("")

    # ------------------------------------------------------------------ perfis
    def _load_profiles(self, select: str | None = None) -> None:
        self._profiles = {p.name: p for p in self.uds.list_profiles()}
        cur = select or self.profile.currentText()
        self.profile.clear()
        self.profile.addItems(list(self._profiles))
        if cur in self._profiles:
            self.profile.setCurrentText(cur)

    def _edit_profile(self, new: bool) -> None:
        base = UdsProfile(name="Nova ECU") if new else self._profiles.get(self.profile.currentText(), UdsProfile())
        dlg = ProfileDialog(self, base)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.result_profile is not None:
            prof = dlg.result_profile
            if not new and prof.name != base.name:
                self.uds.delete_profile(base.name)
            self.uds.save_profile(prof)
            self._load_profiles(prof.name)

    def _delete_profile(self) -> None:
        name = self.profile.currentText()
        if name and ask(self, f"Excluir o perfil UDS '{name}'?"):
            self.uds.delete_profile(name)
            self._load_profiles()

    def _toggle_connect(self) -> None:
        if self.uds.is_connected:
            self.uds.disconnect()
        else:
            prof = self._profiles.get(self.profile.currentText())
            if prof is None:
                return
            try:
                self.uds.connect(prof)
            except CanStudioError as exc:
                show_error(self, exc, "Falha ao iniciar sessão UDS")
        self._update_state()

    def _toggle_tp(self, on: bool) -> None:
        try:
            if on:
                self.uds.start_tester_present(TesterPresentConfig(interval_s=self.tp_interval.value(),
                                                                  suppress=self.tp_suppress.isChecked()))
            else:
                self.uds.stop_tester_present()
        except CanStudioError as exc:
            show_error(self, exc)
        self._update_state()

    # ------------------------------------------------------------------ sessão / segurança
    def _ecu_reset(self) -> None:
        rt = self.reset_type.currentData()
        if not confirm_danger(self, "ECU Reset", f"Enviar <b>{self.reset_type.currentText()}</b> para "
                              f"<b>{self.uds.state.profile}</b>?<br><br>A ECU será reiniciada e pode ficar "
                              "indisponível por alguns segundos.", confirm_text="Resetar ECU"):
            return
        self._op(lambda: self.uds.ecu_reset(rt, confirmed=True))

    def _provider_changed(self) -> None:
        k = self.provider.currentData()
        self.provider_value.setEnabled(k != "demo")
        self.provider_btn.setVisible(k == "script")
        self.provider_value.setPlaceholderText({"xor": "máscara hex (padrão A5 5A C3 3C)", "manual": "chave hex",
                                                "script": "caminho do script .py com compute_key(level, seed)"}
                                               .get(k, ""))
        self.sec_info.setText({"demo": "Compatível com a ECU simulada do Virtual CAN.",
                               "xor": "key[i] = seed[i] XOR máscara[i % n].",
                               "manual": "Envia a chave informada, independentemente do seed.",
                               "script": "O script é executado localmente — use apenas scripts confiáveis."}[k])

    def _pick_sec_script(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Script Seed→Key", str(self.app.paths.scripts_dir), "Python (*.py)")
        if p:
            self.provider_value.setText(p)

    def _unlock(self) -> None:
        try:
            self.uds.set_security_provider(self.provider.currentData(), self.provider_value.text().strip())
        except (CanStudioError, ValueError) as exc:
            show_error(self, exc if isinstance(exc, CanStudioError) else ValidationError(str(exc)))
            return
        level = self.sec_level.value()
        if level % 2 == 0:
            show_error(self, ValidationError("O nível de Request Seed deve ser ímpar (0x01, 0x03, …)"))
            return
        self._op(lambda: self.uds.unlock(level))

    def _send_key(self) -> None:
        try:
            key = self.key_edit.value()
        except (CanStudioError, ValueError) as exc:
            show_error(self, exc if isinstance(exc, CanStudioError) else ValidationError(str(exc)))
            return
        level = self.sec_level.value()
        self._op(lambda: self.uds.send_key(level, key))

    # ------------------------------------------------------------------ DIDs
    def _load_dids(self) -> None:
        self.catalog = self.uds.did_catalog()
        self.did_table.setRowCount(len(self.catalog))
        self._did_rows: dict[int, int] = {}
        for r, (did, d) in enumerate(sorted(self.catalog.items())):
            self._did_rows[did] = r
            it = _ro(f"0x{did:04X}")
            it.setData(Qt.ItemDataRole.UserRole, did)
            self.did_table.setItem(r, 0, it)
            name = _ro(d.name + ("" if d.builtin else "  (custom)"))
            name.setToolTip(d.description)
            self.did_table.setItem(r, 1, name)
            self.did_table.setItem(r, 2, _ro(d.codec.value + (f" ×{d.scale:g}" if d.scale != 1 else "")))
            for c in (3, 4, 5):
                self.did_table.setItem(r, c, _ro(""))

    def _selected_dids(self) -> list[int]:
        rows = sorted({i.row() for i in self.did_table.selectedIndexes()})
        return [self.did_table.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in rows]

    def _read_dids(self, all_dids: bool) -> None:
        dids = sorted(self.catalog) if all_dids else self._selected_dids()
        if not dids:
            show_error(self, ValidationError("Selecione um ou mais DIDs na tabela"))
            return
        self.btn_cancel.setVisible(True)
        self._op(lambda: self.uds.read_dids(dids, self._cancel), self._did_results,
                 f"Lendo {len(dids)} DID(s)…")

    def _did_results(self, results) -> None:
        if results is None:
            return
        if isinstance(results, UdsResult):
            results = [results]
        p = theme.current()
        for res in results:
            did = int.from_bytes(res.request[1:3], "big") if len(res.request) >= 3 else None
            r = self._did_rows.get(did)
            if r is None:
                continue
            if res.positive and res.data:
                self.did_table.item(r, 3).setText(str(res.data.get("text", "")))
                self.did_table.item(r, 4).setText(format_hex(res.data.get("raw", b"")))
            else:
                self.did_table.item(r, 3).setText(res.message)
                self.did_table.item(r, 4).setText("")
            st = self.did_table.item(r, 5)
            st.setText(res.status_text)
            st.setForeground(QColor(p.success if res.positive else p.error))

    def _add_did(self) -> None:
        dlg = DidDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            try:
                self.uds.save_did(dlg.definition())
            except (CanStudioError, ValueError) as exc:
                show_error(self, exc if isinstance(exc, CanStudioError) else ValidationError(str(exc)))
            self._load_dids()

    def _delete_did(self) -> None:
        for did in self._selected_dids():
            d = self.catalog.get(did)
            if d is not None and d.builtin:
                show_error(self, ValidationError(f"DID 0x{did:04X} é padrão e não pode ser excluído"))
                continue
            self.uds.delete_did(did)
        self._load_dids()

    def _write_did(self) -> None:
        dids = self._selected_dids()
        if len(dids) != 1:
            show_error(self, ValidationError("Selecione exatamente um DID para escrever"))
            return
        did = dids[0]
        d = self.catalog[did]
        try:
            data = d.encode(self.did_write_value.text())
        except (CanStudioError, ValueError) as exc:
            show_error(self, exc if isinstance(exc, CanStudioError) else ValidationError(str(exc)))
            return
        if not confirm_danger(self, "Write Data By Identifier",
                              f"Escrever no DID <b>0x{did:04X} ({d.name})</b> da ECU <b>{self.uds.state.profile}"
                              f"</b>?<br><br>Dados: <code>{format_hex(data)}</code> ({len(data)} bytes)",
                              confirm_text="Escrever"):
            return
        self._op(lambda: self.uds.write_did(did, data, confirmed=True))

    # ------------------------------------------------------------------ DTCs
    def _mask(self) -> int:
        return sum(1 << i for i, cb in enumerate(self.mask_bits) if cb.isChecked())

    def _mask_changed(self) -> None:
        self.mask_lbl.setText(f"0x{self._mask():02X}")

    def _show_dtcs(self, res) -> None:
        if res is None or not res.positive or not res.data:
            return
        self.dtcs = list(res.data.get("dtcs", []))
        p = theme.current()
        self.dtc_table.setRowCount(len(self.dtcs))
        for r, d in enumerate(self.dtcs):
            vals = (d.sae, d.category, f"{d.code:06X}", f"0x{d.status:02X}", ", ".join(d.flags))
            for c, v in enumerate(vals):
                it = _ro(v)
                if c == 0 and d.status & 0x08:
                    it.setForeground(QColor(p.error))
                elif c == 0 and d.status & 0x04:
                    it.setForeground(QColor(p.warning))
                self.dtc_table.setItem(r, c, it)

    def _selected_dtc(self) -> int | None:
        rows = sorted({i.row() for i in self.dtc_table.selectedIndexes()})
        if rows and rows[0] < len(self.dtcs):
            return self.dtcs[rows[0]].code
        text, ok = QInputDialog.getText(self, "DTC", "Código DTC (ex.: P0301 ou 030100):")
        if not ok or not text.strip():
            return None
        try:
            return parse_dtc(text)
        except ValueError as exc:
            show_error(self, ValidationError(str(exc)))
            return None

    def _dtc_detail(self, snapshot: bool) -> None:
        code = self._selected_dtc()
        if code is None:
            return
        fn = self.uds.read_dtc_snapshot if snapshot else self.uds.read_dtc_extended
        self._op(lambda: fn(code), lambda _r: self.tabs.setCurrentIndex(2))

    def _clear_dtcs(self) -> None:
        if not confirm_danger(self, "Clear Diagnostic Information",
                              f"Apagar <b>todos os DTCs</b> (grupo 0xFFFFFF) da ECU <b>{self.uds.state.profile}</b>?"
                              "<br><br>Os códigos e dados de congelamento serão perdidos permanentemente.",
                              confirm_text="Apagar DTCs"):
            return
        self._op(lambda: self.uds.clear_dtc(0xFFFFFF, confirmed=True), lambda _r: self.dtc_table.setRowCount(0))

    # ------------------------------------------------------------------ rotinas / raw
    def _routine(self) -> None:
        try:
            data = self.routine_data.value()
        except (CanStudioError, ValueError) as exc:
            show_error(self, exc if isinstance(exc, CanStudioError) else ValidationError(str(exc)))
            return
        rid = self.routine_id.value()
        ct = self.routine_type.currentData()
        if not confirm_danger(self, "Routine Control", f"Executar <b>{self.routine_type.currentText()}</b> da "
                              f"rotina <b>0x{rid:04X}</b> na ECU <b>{self.uds.state.profile}</b>?<br><br>Rotinas "
                              "podem acionar atuadores ou apagar memória.", confirm_text="Executar"):
            return
        self._op(lambda: self.uds.routine_control(rid, ct, data, confirmed=True))

    def _raw(self) -> None:
        try:
            payload = parse_hex_payload(self.raw_req.text())
        except (CanStudioError, ValueError) as exc:
            show_error(self, exc if isinstance(exc, CanStudioError) else ValidationError(str(exc)))
            return
        if not payload:
            return
        confirmed = False
        if payload[0] in CRITICAL_SERVICES:
            if not confirm_danger(self, "Serviço UDS crítico", f"A requisição <code>{format_hex(payload)}</code> "
                                  f"usa o serviço crítico 0x{payload[0]:02X}. Deseja enviar?", confirm_text="Enviar"):
                return
            confirmed = True
        func = self.raw_func.isChecked()

        def show(res) -> None:
            if res is None:
                return
            lines = [f"Serviço: {res.service}", f"Requisição: {format_hex(res.request)}",
                     f"Resposta:  {format_hex(res.response) if res.response else '(nenhuma)'}",
                     f"Status:    {res.status_text}  ({res.elapsed_ms:.1f} ms)", f"Mensagem:  {res.message}"]
            self.raw_resp.setPlainText("\n".join(lines))

        self._op(lambda: self.uds.raw_request(payload, func, confirmed=confirmed), show)

    # ------------------------------------------------------------------ ciclo
    def on_show(self) -> None:
        self._update_state()

    def refresh(self) -> None:
        if self.uds.result_count != self._seen_results:
            self._seen_results = self.uds.result_count
            results = list(self.uds.state.results)[-500:]
            p = theme.current()
            self.results.setRowCount(len(results))
            for r, res in enumerate(results):
                msg = res.message
                if isinstance(res.data, dict) and res.data.get("records"):
                    msg += " · " + "; ".join(str(x) for x in res.data["records"][:5])
                vals = (datetime.fromtimestamp(res.timestamp).strftime("%H:%M:%S.%f")[:-3], res.service,
                        format_hex(res.request), format_hex(res.response) if res.response else "",
                        res.status_text, msg, f"{res.elapsed_ms:.1f}")
                for c, v in enumerate(vals):
                    it = _ro(v)
                    if c == 4:
                        it.setForeground(QColor(p.success if res.positive else p.error))
                    if c in (2, 3):
                        it.setToolTip(v)
                    self.results.setItem(r, c, it)
            self.results.scrollToBottom()
            self._update_state()
        if self.uds.pdu_count != self._seen_pdus:
            new = self.uds.pdu_count - max(0, self._seen_pdus)
            self._seen_pdus = self.uds.pdu_count
            entries = list(self.uds.pdu_log)[-min(new, 5000):] if new > 0 else []
            for e in entries:
                ts = datetime.fromtimestamp(e.timestamp).strftime("%H:%M:%S.%f")[:-3]
                arrow = "→" if e.direction == "TX" else "←"
                self.pdus.appendPlainText(f"{ts}  {e.direction} {arrow}  [{len(e.data):4d}]  {format_hex(e.data)}")
