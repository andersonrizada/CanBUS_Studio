# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Transmit — envio manual (raw), codificador DBC, transmissões cíclicas, presets e histórico."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from canbus_studio.core.exceptions import CanStudioError, ValidationError
from canbus_studio.core.message import CANMessage, format_can_id
from canbus_studio.protocols.dbc.encoder import default_signal_value
from canbus_studio.services.transmission_service import CyclicJob, FrameSpec
from canbus_studio.ui import theme
from canbus_studio.ui.widgets.common import (
    Banner,
    CanIdEdit,
    Card,
    HexLineEdit,
    ask,
    button,
    icon,
    show_error,
)
from canbus_studio.ui.widgets.page import Page


def _item(text: Any, align_right: bool = False, data: Any = None) -> QTableWidgetItem:
    it = QTableWidgetItem("" if text is None else str(text))
    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
    if align_right:
        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    if data is not None:
        it.setData(Qt.ItemDataRole.UserRole, data)
    return it


class RawEditor(Card):
    """Editor de frame bruto com validação em tempo real."""

    def __init__(self, page: TransmitPage) -> None:
        super().__init__("Frame manual (raw)")
        self.page = page
        form = QFormLayout()
        row = QHBoxLayout()
        self.can_id = CanIdEdit("123")
        self.can_id.setText("123")
        self.ext = QCheckBox("Extended (29-bit)")
        row.addWidget(self.can_id)
        row.addWidget(self.ext)
        row.addStretch(1)
        form.addRow("ID (hex)", row)
        row2 = QHBoxLayout()
        self.fd = QCheckBox("CAN FD")
        self.brs = QCheckBox("BRS")
        self.rtr = QCheckBox("Remote (RTR)")
        self.dlc = QSpinBox()
        self.dlc.setRange(0, 8)
        self.dlc.setPrefix("DLC ")
        self.dlc.setEnabled(False)
        for w in (self.fd, self.brs, self.rtr, self.dlc):
            row2.addWidget(w)
        row2.addStretch(1)
        form.addRow("Tipo", row2)
        self.payload = HexLineEdit("11 22 33 44 55 66 77 88")
        self.payload.setText("11 22 33 44 55 66 77 88")
        form.addRow("Dados (hex)", self.payload)
        self.info = QLabel("")
        self.info.setObjectName("Muted")
        form.addRow("", self.info)
        self.body.addLayout(form)
        btns = QHBoxLayout()
        self.btn_send = button("Enviar", "mdi6.send", "primary", "Transmite o frame uma vez (Ctrl+Enter)")
        self.btn_send.setShortcut("Ctrl+Return")
        self.period = QSpinBox()
        self.period.setRange(1, 3_600_000)
        self.period.setValue(100)
        self.period.setSuffix(" ms")
        self.btn_cyclic = button("Adicionar como cíclico", "mdi6.timer-sync-outline")
        btns.addWidget(self.btn_send)
        btns.addStretch(1)
        btns.addWidget(QLabel("Período"))
        btns.addWidget(self.period)
        btns.addWidget(self.btn_cyclic)
        self.body.addLayout(btns)
        self.body.addStretch(1)

        for sig in (self.can_id.textChanged, self.payload.textChanged):
            sig.connect(self._validate)
        for cb in (self.ext, self.fd, self.brs, self.rtr):
            cb.toggled.connect(self._validate)
        self.btn_send.clicked.connect(self._send)
        self.btn_cyclic.clicked.connect(self._add_cyclic)
        self._validate()

    def spec(self) -> FrameSpec:
        return FrameSpec(can_id=self.can_id.value(), data=b"" if self.rtr.isChecked() else self.payload.value(),
                         extended=self.ext.isChecked(), is_fd=self.fd.isChecked(),
                         brs=self.brs.isChecked() and self.fd.isChecked(), rtr=self.rtr.isChecked(),
                         dlc=self.dlc.value() if self.rtr.isChecked() else None)

    def _validate(self) -> None:
        fd = self.fd.isChecked()
        self.brs.setEnabled(fd)
        self.rtr.setEnabled(not fd)
        if fd and self.rtr.isChecked():
            self.rtr.setChecked(False)
        self.dlc.setEnabled(self.rtr.isChecked())
        self.payload.setEnabled(not self.rtr.isChecked())
        p = theme.current()
        try:
            msg = self.page.app.transmission.validate(self.spec())
            pad = ""
            if fd and len(msg.data) != len(self.payload.value()):
                pad = f" (preenchido de {len(self.payload.value())} para {len(msg.data)} bytes)"
            self.info.setText(f"<span style='color:{p.success}'>✔ Válido</span> — {msg.format_label} "
                              f"{'FD' if msg.is_fd else 'Classical'} · {msg.length} bytes · DLC {msg.dlc}{pad}")
            ok = True
        except (CanStudioError, ValueError) as exc:
            text = exc.message if isinstance(exc, CanStudioError) else str(exc)
            hint = f" — {exc.hint}" if isinstance(exc, CanStudioError) and exc.hint else ""
            self.info.setText(f"<span style='color:{p.error}'>✖ {text}</span>{hint}")
            ok = False
        self.btn_send.setEnabled(ok)
        self.btn_cyclic.setEnabled(ok)

    def _send(self) -> None:
        try:
            msg = self.page.app.transmission.send(self.spec(), "MANUAL")
            self.page.window.show_message(f"Enviado 0x{msg.id_text()} [{msg.length}] {msg.hex_data()}")
        except CanStudioError as exc:
            show_error(self, exc, "Falha na transmissão")
        except ValueError as exc:
            show_error(self, ValidationError(str(exc)))

    def _add_cyclic(self) -> None:
        self.page.add_job(self.spec(), self.period.value())

    def load_message(self, m: CANMessage) -> None:
        self.can_id.set_value(m.arbitration_id, m.is_extended_id)
        self.ext.setChecked(m.is_extended_id)
        self.fd.setChecked(m.is_fd)
        self.brs.setChecked(m.bitrate_switch)
        self.rtr.setChecked(m.is_remote_frame)
        if m.is_remote_frame:
            self.dlc.setValue(min(8, m.dlc))
        self.payload.setText(m.hex_data())


class DbcEditor(Card):
    """Codificador DBC: escolha a mensagem, edite valores físicos e transmita."""

    def __init__(self, page: TransmitPage) -> None:
        super().__init__("Codificador DBC")
        self.page = page
        top = QHBoxLayout()
        self.message = QComboBox()
        self.message.setEditable(True)
        self.message.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.message.setMinimumWidth(260)
        top.addWidget(QLabel("Mensagem"))
        top.addWidget(self.message, 1)
        self.btn_defaults = button("Valores padrão", "mdi6.restore")
        top.addWidget(self.btn_defaults)
        self.body.addLayout(top)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Sinal", "Valor físico", "Unidade", "Faixa"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.body.addWidget(self.table, 1)
        self.preview = QLabel("")
        self.preview.setFont(theme.mono_font(9))
        self.preview.setWordWrap(True)
        self.preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.body.addWidget(self.preview)
        btns = QHBoxLayout()
        self.btn_send = button("Enviar", "mdi6.send", "primary")
        self.period = QSpinBox()
        self.period.setRange(1, 3_600_000)
        self.period.setValue(100)
        self.period.setSuffix(" ms")
        self.btn_cyclic = button("Adicionar como cíclico", "mdi6.timer-sync-outline")
        btns.addWidget(self.btn_send)
        btns.addStretch(1)
        btns.addWidget(QLabel("Período"))
        btns.addWidget(self.period)
        btns.addWidget(self.btn_cyclic)
        self.body.addLayout(btns)
        self.editors: dict[str, QWidget] = {}
        self.message.currentTextChanged.connect(self._build_signals)
        self.btn_defaults.clicked.connect(lambda: self._build_signals(self.message.currentText()))
        self.btn_send.clicked.connect(self._send)
        self.btn_cyclic.clicked.connect(lambda: self.page.add_job(self.spec(), self.period.value()))
        self.reload()

    def reload(self) -> None:
        cur = self.message.currentText()
        self.message.blockSignals(True)
        self.message.clear()
        names = sorted(self.page.app.dbc.manager.message_names())
        self.message.addItems(names)
        self.message.blockSignals(False)
        if cur in names:
            self.message.setCurrentText(cur)
        self._build_signals(self.message.currentText())
        self.setEnabled(bool(names))
        if not names:
            self.preview.setText("Carregue um DBC (tela DBC Manager) para usar o codificador.")

    def _build_signals(self, name: str) -> None:
        self.table.setRowCount(0)
        self.editors.clear()
        m = self.page.app.dbc.manager.message_by_name(name) if name else None
        if m is None:
            self._update_preview()
            return
        signals = list(m.signals)
        self.table.setRowCount(len(signals))
        for r, s in enumerate(signals):
            self.table.setItem(r, 0, _item(s.name))
            if s.choices:
                ed = QComboBox()
                for raw, lbl in s.choices.items():
                    ed.addItem(f"{lbl} ({raw})", str(lbl))
                default_raw = s.raw_initial if s.raw_initial is not None else next(iter(s.choices))
                idx = list(s.choices).index(default_raw) if default_raw in s.choices else 0
                ed.setCurrentIndex(idx)
                ed.currentIndexChanged.connect(self._update_preview)
            else:
                ed = QDoubleSpinBox()
                ed.setDecimals(6 if s.scale and abs(s.scale) < 1 else 3)
                lo = s.minimum if s.minimum is not None else -1e12
                hi = s.maximum if s.maximum is not None else 1e12
                ed.setRange(lo, hi)
                ed.setSingleStep(s.scale or 1)
                ed.setValue(default_signal_value(s))
                ed.valueChanged.connect(self._update_preview)
            self.editors[s.name] = ed
            self.table.setCellWidget(r, 1, ed)
            self.table.setItem(r, 2, _item(s.unit or ""))
            rng = f"{s.minimum} .. {s.maximum}" if s.minimum is not None or s.maximum is not None else ""
            it = _item(rng)
            if s.comment:
                it.setToolTip(s.comment)
            self.table.setItem(r, 3, it)
        self.table.resizeColumnToContents(1)
        self._update_preview()

    def values(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for name, ed in self.editors.items():
            out[name] = ed.currentData() if isinstance(ed, QComboBox) else ed.value()
        return out

    def spec(self) -> FrameSpec:
        name = self.message.currentText()
        m = self.page.app.dbc.manager.message_by_name(name)
        return FrameSpec(can_id=m.frame_id if m else 0, extended=bool(m.is_extended_frame) if m else False,
                         dbc_message=name, dbc_values=self.values(), label=name)

    def _update_preview(self) -> None:
        if not self.editors:
            self.btn_send.setEnabled(False)
            self.btn_cyclic.setEnabled(False)
            return
        p = theme.current()
        try:
            msg = self.page.app.transmission.build(self.spec())
            self.preview.setText(f"0x{msg.id_text()} {msg.format_label} {'FD' if msg.is_fd else ''} "
                                 f"{'BRS' if msg.bitrate_switch else ''} [{msg.length}]  {msg.hex_data()}")
            self.preview.setStyleSheet(f"color: {p.cyan};")
            ok = True
        except CanStudioError as exc:
            self.preview.setText(f"✖ {exc.message}" + (f" — {exc.hint}" if exc.hint else ""))
            self.preview.setStyleSheet(f"color: {p.error};")
            ok = False
        self.btn_send.setEnabled(ok)
        self.btn_cyclic.setEnabled(ok)

    def _send(self) -> None:
        try:
            msg = self.page.app.transmission.send(self.spec(), "DBC")
            self.page.window.show_message(f"Enviado {self.message.currentText()} (0x{msg.id_text()})")
        except CanStudioError as exc:
            show_error(self, exc, "Falha na transmissão")


JOB_COLUMNS = ["Ativo", "Nome", "ID", "Tipo", "Dados", "Período (ms)", "Enviados", "Erros", "Último erro"]


class TransmitPage(Page):
    title = "Transmit"
    subtitle = "Envio manual, codificação DBC e transmissões cíclicas com STOP ALL"
    icon_name = "mdi6.send-circle-outline"
    refresh_divider = 3

    def __init__(self, app, bridge, window) -> None:
        super().__init__(app, bridge, window)
        self.banner = Banner()
        self.root.addWidget(self.banner)

        split = QSplitter(Qt.Orientation.Vertical)
        editors = QTabWidget()
        self.raw = RawEditor(self)
        self.dbc = DbcEditor(self)
        editors.addTab(self.raw, icon("mdi6.code-brackets"), "Raw")
        editors.addTab(self.dbc, icon("mdi6.database-outline"), "DBC")
        self.editor_tabs = editors
        split.addWidget(editors)

        lower = QTabWidget()
        # Cíclicos
        cyc = QWidget()
        cl = QVBoxLayout(cyc)
        cl.setContentsMargins(0, 6, 0, 0)
        bar = QHBoxLayout()
        self.btn_stop_all = button("STOP ALL TX", "mdi6.stop-circle", "danger",
                                   "Interrompe imediatamente todas as transmissões cíclicas (Ctrl+Shift+S)")
        self.btn_start_sel = button("Iniciar", "mdi6.play")
        self.btn_stop_sel = button("Parar", "mdi6.stop")
        self.btn_edit = button("Carregar no editor", "mdi6.pencil-outline")
        self.btn_remove = button("Remover", "mdi6.delete-outline")
        self.presets = QComboBox()
        self.presets.setMinimumWidth(160)
        self.presets.setPlaceholderText("Presets…")
        self.btn_preset_load = button("", "mdi6.folder-open-outline", tooltip="Carregar grupo de presets")
        self.btn_preset_save = button("", "mdi6.content-save-outline", tooltip="Salvar cíclicos como grupo")
        self.btn_preset_del = button("", "mdi6.delete-outline", tooltip="Excluir grupo de presets")
        for w in (self.btn_stop_all, self.btn_start_sel, self.btn_stop_sel, self.btn_edit, self.btn_remove):
            bar.addWidget(w)
        bar.addStretch(1)
        bar.addWidget(QLabel("Grupo"))
        for w in (self.presets, self.btn_preset_load, self.btn_preset_save, self.btn_preset_del):
            bar.addWidget(w)
        cl.addLayout(bar)
        self.jobs = QTableWidget(0, len(JOB_COLUMNS))
        self.jobs.setHorizontalHeaderLabels(JOB_COLUMNS)
        self.jobs.verticalHeader().setVisible(False)
        self.jobs.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.jobs.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.jobs.setFont(theme.mono_font(9))
        cl.addWidget(self.jobs)
        lower.addTab(cyc, icon("mdi6.timer-sync-outline"), "Transmissões cíclicas")
        # Histórico
        hist = QWidget()
        hl = QVBoxLayout(hist)
        hl.setContentsMargins(0, 6, 0, 0)
        hb = QHBoxLayout()
        self.btn_hist_refresh = button("Atualizar", "mdi6.refresh")
        self.btn_hist_resend = button("Reenviar selecionado", "mdi6.send-outline")
        self.btn_hist_clear = button("Limpar histórico", "mdi6.broom")
        hb.addWidget(self.btn_hist_refresh)
        hb.addWidget(self.btn_hist_resend)
        hb.addStretch(1)
        hb.addWidget(self.btn_hist_clear)
        hl.addLayout(hb)
        self.history = QTableWidget(0, 7)
        self.history.setHorizontalHeaderLabels(["Hora", "Origem", "ID", "Tipo", "Dados", "Resultado", "Detalhe"])
        self.history.verticalHeader().setVisible(False)
        self.history.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.history.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.history.setFont(theme.mono_font(9))
        hl.addWidget(self.history)
        lower.addTab(hist, icon("mdi6.history"), "Histórico")
        self.lower_tabs = lower
        split.addWidget(lower)
        split.setSizes([380, 360])
        self.root.addWidget(split, 1)

        self.btn_stop_all.clicked.connect(self.window.stop_all_tx)
        self.btn_start_sel.clicked.connect(lambda: self._toggle_selected(True))
        self.btn_stop_sel.clicked.connect(lambda: self._toggle_selected(False))
        self.btn_edit.clicked.connect(self._edit_selected)
        self.btn_remove.clicked.connect(self._remove_selected)
        self.btn_preset_load.clicked.connect(self._load_preset)
        self.btn_preset_save.clicked.connect(self._save_preset)
        self.btn_preset_del.clicked.connect(self._delete_preset)
        self.btn_hist_refresh.clicked.connect(self._load_history)
        self.btn_hist_clear.clicked.connect(self._clear_history)
        self.btn_hist_resend.clicked.connect(self._resend_history)
        self.jobs.itemChanged.connect(self._on_job_item_changed)
        lower.currentChanged.connect(lambda i: i == 1 and self._load_history())
        bridge.dbc_changed.connect(lambda _e: self.dbc.reload())
        bridge.connection_changed.connect(lambda _e: self._update_banner())
        self._job_rows: dict[int, int] = {}
        self._reload_presets()
        self._update_banner()

    # ------------------------------------------------------------------ API pública
    def load_message(self, m: CANMessage) -> None:
        self.editor_tabs.setCurrentIndex(0)
        self.raw.load_message(m)

    def add_job(self, spec: FrameSpec, period_ms: int) -> CyclicJob | None:
        try:
            job = self.app.transmission.add_job(spec, period_ms)
        except CanStudioError as exc:
            show_error(self, exc, "Transmissão cíclica")
            return None
        self.lower_tabs.setCurrentIndex(0)
        self._rebuild_jobs()
        return job

    # ------------------------------------------------------------------ cíclicos
    def _update_banner(self) -> None:
        c = self.app.connection
        if not c.is_connected:
            self.banner.set("Desconectado — conecte-se a um barramento para transmitir. A validação dos frames "
                            "continua disponível.", "warn")
        elif not c.can_transmit:
            self.banner.set("Conexão em modo Listen-Only: a transmissão está bloqueada.", "error")
        else:
            self.banner.set("")

    def _rebuild_jobs(self) -> None:
        jobs = list(self.app.transmission.jobs.values())
        self.jobs.blockSignals(True)
        self.jobs.setRowCount(len(jobs))
        self._job_rows = {}
        for r, j in enumerate(jobs):
            self._job_rows[j.job_id] = r
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            chk.setCheckState(Qt.CheckState.Checked if j.enabled else Qt.CheckState.Unchecked)
            chk.setData(Qt.ItemDataRole.UserRole, j.job_id)
            self.jobs.setItem(r, 0, chk)
            self.jobs.setItem(r, 1, _item(j.label))
            s = j.spec
            self.jobs.setItem(r, 2, _item(format_can_id(s.can_id, s.extended)))
            kind = ("EXT " if s.extended else "STD ") + ("FD" + (" BRS" if s.brs else "") if s.is_fd else "CAN")
            if s.dbc_message:
                kind += " · DBC"
            self.jobs.setItem(r, 3, _item(kind))
            try:
                data = self.app.transmission.build(s).hex_data()
            except CanStudioError as exc:
                data = f"(inválido: {exc.message})"
            self.jobs.setItem(r, 4, _item(data))
            period = QTableWidgetItem(str(j.period_ms))
            period.setData(Qt.ItemDataRole.UserRole, j.job_id)
            self.jobs.setItem(r, 5, period)
            for c in (6, 7, 8):
                self.jobs.setItem(r, c, _item("", c != 8))
        self.jobs.blockSignals(False)
        self._update_job_stats()

    def _update_job_stats(self) -> None:
        p = theme.current()
        self.jobs.blockSignals(True)
        for jid, r in self._job_rows.items():
            j = self.app.transmission.jobs.get(jid)
            if j is None or self.jobs.item(r, 0) is None:
                continue
            state = Qt.CheckState.Checked if j.enabled else Qt.CheckState.Unchecked
            if self.jobs.item(r, 0).checkState() != state:
                self.jobs.item(r, 0).setCheckState(state)
            self.jobs.item(r, 6).setText(str(j.count))
            self.jobs.item(r, 7).setText(str(j.errors))
            self.jobs.item(r, 8).setText(j.last_error)
            self.jobs.item(r, 1).setForeground(QColor(p.success if j.enabled else p.text))
        self.jobs.blockSignals(False)

    def _on_job_item_changed(self, item: QTableWidgetItem) -> None:
        jid = item.data(Qt.ItemDataRole.UserRole)
        if jid is None:
            return
        tx = self.app.transmission
        try:
            if item.column() == 0:
                if item.checkState() == Qt.CheckState.Checked:
                    tx.start_job(jid)
                else:
                    tx.stop_job(jid)
            elif item.column() == 5:
                tx.update_job(jid, period_ms=int(item.text()))
        except (CanStudioError, ValueError) as exc:
            show_error(self, exc if isinstance(exc, CanStudioError) else ValidationError(str(exc)),
                       "Transmissão cíclica")
            self._rebuild_jobs()
            return
        self._update_job_stats()

    def _selected_job_ids(self) -> list[int]:
        rows = {i.row() for i in self.jobs.selectedIndexes()}
        out = []
        for r in sorted(rows):
            it = self.jobs.item(r, 0)
            if it is not None:
                out.append(it.data(Qt.ItemDataRole.UserRole))
        return out

    def _toggle_selected(self, on: bool) -> None:
        ids = self._selected_job_ids() or list(self.app.transmission.jobs)
        for jid in ids:
            try:
                (self.app.transmission.start_job if on else self.app.transmission.stop_job)(jid)
            except CanStudioError as exc:
                show_error(self, exc, "Transmissão cíclica")
                break
        self._update_job_stats()

    def _edit_selected(self) -> None:
        ids = self._selected_job_ids()
        if not ids:
            return
        j = self.app.transmission.jobs[ids[0]]
        try:
            self.load_message(self.app.transmission.build(j.spec))
            self.raw.period.setValue(j.period_ms)
        except CanStudioError as exc:
            show_error(self, exc)

    def _remove_selected(self) -> None:
        for jid in self._selected_job_ids():
            self.app.transmission.remove_job(jid)
        self._rebuild_jobs()

    # ------------------------------------------------------------------ presets
    def _reload_presets(self) -> None:
        cur = self.presets.currentText()
        self.presets.clear()
        self.presets.addItems(self.app.transmission.preset_groups())
        if cur:
            self.presets.setCurrentText(cur)

    def _load_preset(self) -> None:
        g = self.presets.currentText()
        if not g:
            return
        replace = not self.app.transmission.jobs or ask(self, f"Substituir as transmissões cíclicas atuais pelo "
                                                              f"grupo '{g}'? (Não = adicionar ao final)")
        self.app.transmission.load_preset_group(g, replace=replace)
        self._rebuild_jobs()

    def _save_preset(self) -> None:
        jobs = list(self.app.transmission.jobs.values())
        if not jobs:
            show_error(self, ValidationError("Nenhuma transmissão cíclica para salvar",
                                             hint="Adicione frames cíclicos antes de salvar um grupo."))
            return
        name, ok = QInputDialog.getText(self, "Salvar grupo de presets", "Nome do grupo:",
                                        text=self.presets.currentText() or "Grupo 1")
        if ok and name.strip():
            self.app.transmission.save_preset_group(name.strip(), jobs)
            self._reload_presets()
            self.presets.setCurrentText(name.strip())
            self.window.show_message(f"Grupo '{name.strip()}' salvo com {len(jobs)} frame(s)")

    def _delete_preset(self) -> None:
        g = self.presets.currentText()
        if g and ask(self, f"Excluir o grupo de presets '{g}'?"):
            self.app.transmission.delete_preset_group(g)
            self._reload_presets()

    # ------------------------------------------------------------------ histórico
    def _load_history(self) -> None:
        rows = self.app.transmission.recent_history(1000)
        p = theme.current()
        self.history.setRowCount(len(rows))
        for r, h in enumerate(rows):
            ts = datetime.fromtimestamp(h["timestamp"]).strftime("%H:%M:%S.%f")[:-3]
            ext = bool(h["extended"])
            kind = ("EXT " if ext else "STD ") + ("FD" + (" BRS" if h["bitrate_switch"] else "") if h["is_fd"]
                                                 else "CAN")
            vals = (ts, h["source"], format_can_id(h["can_id"], ext), kind, h["payload_hex"], h["result"],
                    h.get("error_message") or "")
            for c, v in enumerate(vals):
                it = _item(v, data=h if c == 0 else None)
                if c == 5:
                    it.setForeground(QColor(p.success if v == "OK" else p.error))
                self.history.setItem(r, c, it)

    def _clear_history(self) -> None:
        if ask(self, "Apagar todo o histórico de transmissões?"):
            self.app.transmission.clear_history()
            self._load_history()

    def _resend_history(self) -> None:
        rows = sorted({i.row() for i in self.history.selectedIndexes()})
        if not rows:
            return
        h = self.history.item(rows[0], 0).data(Qt.ItemDataRole.UserRole)
        spec = FrameSpec.from_text(h["can_id"], h["payload_hex"], extended=bool(h["extended"]),
                                   is_fd=bool(h["is_fd"]), brs=bool(h["bitrate_switch"]))
        try:
            self.app.transmission.send(spec, "MANUAL")
        except CanStudioError as exc:
            show_error(self, exc, "Falha na transmissão")

    # ------------------------------------------------------------------ ciclo
    def on_show(self) -> None:
        self._update_banner()
        if len(self._job_rows) != len(self.app.transmission.jobs):
            self._rebuild_jobs()

    def refresh(self) -> None:
        if len(self._job_rows) != len(self.app.transmission.jobs):
            self._rebuild_jobs()
        else:
            self._update_job_stats()
