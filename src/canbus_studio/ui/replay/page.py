# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Replay — reprodução de capturas no barramento ou no pipeline local, com confirmação de segurança."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QRadioButton,
    QSlider,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from canbus_studio.core.exceptions import CanStudioError
from canbus_studio.core.message import CANMessage, format_can_id
from canbus_studio.infrastructure.file_formats import OPEN_FILTER
from canbus_studio.services.replay_service import SPEEDS, ReplayOptions, ReplayState, ReplayTarget
from canbus_studio.ui import theme
from canbus_studio.ui.qt_bridge import run_task
from canbus_studio.ui.widgets.common import (
    Banner,
    Card,
    MetricTile,
    button,
    confirm_danger,
    fmt_count,
    fmt_duration,
    show_error,
)
from canbus_studio.ui.widgets.page import Page

PREVIEW_ROWS = 2000


class ReplayPage(Page):
    title = "Replay"
    subtitle = "Reprodução de capturas ASC/BLF/CSV/SQLite/MF4 com controle de velocidade e intervalo"
    icon_name = "mdi6.play-box-multiple-outline"
    refresh_divider = 3

    def __init__(self, app, bridge, window) -> None:
        super().__init__(app, bridge, window)
        self.banner = Banner()
        self.root.addWidget(self.banner)

        frow = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setReadOnly(True)
        self.path.setPlaceholderText("Nenhuma captura carregada")
        self.btn_open = button("Abrir captura…", "mdi6.folder-open-outline", "primary")
        frow.addWidget(self.path, 1)
        frow.addWidget(self.btn_open)
        self.root.addLayout(frow)

        tiles = QHBoxLayout()
        self.t_frames = MetricTile("Frames", "—", "mdi6.counter")
        self.t_dur = MetricTile("Duração", "—", "mdi6.timer-outline")
        self.t_ids = MetricTile("IDs únicos", "—", "mdi6.identifier")
        self.t_kind = MetricTile("Conteúdo", "—", "mdi6.information-outline")
        for t in (self.t_frames, self.t_dur, self.t_ids, self.t_kind):
            tiles.addWidget(t)
        self.root.addLayout(tiles)

        split = QSplitter(Qt.Orientation.Horizontal)
        # opções
        opt = Card("Opções de reprodução")
        form = QFormLayout()
        self.rb_local = QRadioButton(ReplayTarget.LOCAL.value)
        self.rb_bus = QRadioButton(ReplayTarget.BUS.value)
        self.rb_local.setChecked(True)
        grp = QButtonGroup(self)
        grp.addButton(self.rb_local)
        grp.addButton(self.rb_bus)
        tv = QVBoxLayout()
        tv.addWidget(self.rb_local)
        tv.addWidget(self.rb_bus)
        form.addRow("Destino", tv)
        self.target_note = QLabel("")
        self.target_note.setWordWrap(True)
        self.target_note.setObjectName("Muted")
        form.addRow("", self.target_note)
        self.speed = QComboBox()
        for label, v in SPEEDS:
            self.speed.addItem(label, v)
        self.speed.setCurrentIndex(2)
        form.addRow("Velocidade", self.speed)
        self.start_s = QDoubleSpinBox()
        self.start_s.setDecimals(3)
        self.start_s.setSuffix(" s")
        self.end_s = QDoubleSpinBox()
        self.end_s.setDecimals(3)
        self.end_s.setSuffix(" s")
        rng = QHBoxLayout()
        rng.addWidget(QLabel("de"))
        rng.addWidget(self.start_s)
        rng.addWidget(QLabel("até"))
        rng.addWidget(self.end_s)
        form.addRow("Intervalo", rng)
        self.loop = QCheckBox("Repetir em loop")
        self.include_tx = QCheckBox("Incluir frames TX da captura")
        self.include_tx.setChecked(True)
        form.addRow("", self.loop)
        form.addRow("", self.include_tx)
        opt.body.addLayout(form)
        opt.body.addWidget(QLabel("IDs a reproduzir"))
        idbar = QHBoxLayout()
        self.btn_all = button("Todos", "mdi6.checkbox-multiple-marked-outline")
        self.btn_none = button("Nenhum", "mdi6.checkbox-multiple-blank-outline")
        idbar.addWidget(self.btn_all)
        idbar.addWidget(self.btn_none)
        idbar.addStretch(1)
        opt.body.addLayout(idbar)
        self.ids = QListWidget()
        self.ids.setFont(theme.mono_font(9))
        opt.body.addWidget(self.ids, 1)
        split.addWidget(opt)

        # controle e prévia
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        ctl = Card("Controle")
        cbar = QHBoxLayout()
        self.btn_play = button("Reproduzir", "mdi6.play", "primary")
        self.btn_pause = button("Pausar", "mdi6.pause")
        self.btn_stop = button("PARAR", "mdi6.stop-circle", "danger", "Parada imediata do replay (Esc)")
        self.btn_stop.setShortcut("Esc")
        for b in (self.btn_play, self.btn_pause, self.btn_stop):
            cbar.addWidget(b)
        cbar.addStretch(1)
        self.state_lbl = QLabel("Parado")
        self.state_lbl.setStyleSheet("font-weight: 600;")
        cbar.addWidget(self.state_lbl)
        ctl.body.addLayout(cbar)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 1000)
        ctl.body.addWidget(self.slider)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        ctl.body.addWidget(self.progress)
        self.prog_lbl = QLabel("")
        self.prog_lbl.setObjectName("Muted")
        ctl.body.addWidget(self.prog_lbl)
        rl.addWidget(ctl)
        prev = Card(f"Prévia (primeiros {fmt_count(PREVIEW_ROWS)} frames)")
        self.preview = QTableWidget(0, 7)
        self.preview.setHorizontalHeaderLabels(["Tempo (s)", "Dir", "ID", "Fmt", "Len", "Dados", "Flags"])
        self.preview.verticalHeader().setVisible(False)
        self.preview.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.preview.setFont(theme.mono_font(9))
        self.preview.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.preview.verticalHeader().setDefaultSectionSize(20)
        prev.body.addWidget(self.preview, 1)
        rl.addWidget(prev, 1)
        split.addWidget(right)
        split.setSizes([380, 800])
        self.root.addWidget(split, 1)

        self.btn_open.clicked.connect(self._choose)
        self.btn_play.clicked.connect(self.play)
        self.btn_pause.clicked.connect(self.app.replay.pause)
        self.btn_stop.clicked.connect(self.app.replay.stop)
        self.btn_all.clicked.connect(lambda: self._check_all(True))
        self.btn_none.clicked.connect(lambda: self._check_all(False))
        self.rb_bus.toggled.connect(self._update_target_note)
        self.slider.sliderReleased.connect(self._seek)
        bridge.connection_changed.connect(lambda _e: self._update_target_note())
        bridge.module_status.connect(lambda ev: ev.module == "replay" and self.refresh())
        self._update_target_note()
        self._set_enabled(False)

    # ------------------------------------------------------------------ arquivo
    def handle_action(self, action: str) -> None:
        if action == "open":
            self._choose()

    def _choose(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Abrir captura", str(self.app.captures_dir), OPEN_FILTER)
        if path:
            self.load_file(path)

    def load_file(self, path: str) -> None:
        self.window.show_message(f"Carregando {Path(path).name}…")
        self.btn_open.setEnabled(False)
        self.path.setText(path)

        def done(rf) -> None:
            self.btn_open.setEnabled(True)
            self._show_file(rf)

        def fail(exc) -> None:
            self.btn_open.setEnabled(True)
            self.path.clear()
            show_error(self, exc, "Falha ao abrir captura")

        run_task(lambda: self.app.replay.load(path), done, fail)

    def _show_file(self, rf) -> None:
        self.t_frames.set(fmt_count(len(rf.frames)), f"RX {fmt_count(rf.rx)} · TX {fmt_count(rf.tx)}"
                          + (" · TRUNCADO" if rf.truncated else ""))
        self.t_dur.set(fmt_duration(rf.duration_s), f"{rf.duration_s:.3f} s")
        self.t_ids.set(str(len(rf.ids)))
        kinds = (["CAN FD"] if rf.has_fd else []) + (["29-bit"] if rf.has_ext else [])
        self.t_kind.set(" + ".join(kinds) or "Classical 11-bit")
        for sb in (self.start_s, self.end_s):
            sb.setRange(0, max(0.001, rf.duration_s))
        self.start_s.setValue(0)
        self.end_s.setValue(rf.duration_s)
        self.ids.clear()
        dec = self.app.dbc.decoder
        for cid, ext in rf.ids:
            d = dec.message_definition(CANMessage(arbitration_id=cid, is_extended_id=ext))
            it = QListWidgetItem(format_can_id(cid, ext) + (f"  {d.name}" if d is not None else ""))
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked)
            it.setData(Qt.ItemDataRole.UserRole, (cid, ext))
            self.ids.addItem(it)
        t0 = rf.t_start
        frames = rf.frames[:PREVIEW_ROWS]
        p = theme.current()
        self.preview.setRowCount(len(frames))
        for r, m in enumerate(frames):
            vals = (f"{m.timestamp - t0:.6f}", m.direction.value, m.id_text(), m.format_label, str(m.length),
                    m.hex_data(), " ".join(m.flags))
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c == 1:
                    it.setForeground(QColor(p.rx if m.is_rx else p.tx))
                self.preview.setItem(r, c, it)
        self._set_enabled(True)
        self.window.show_message(f"Captura carregada: {fmt_count(len(rf.frames))} frames")
        self.refresh()

    def _check_all(self, on: bool) -> None:
        for i in range(self.ids.count()):
            self.ids.item(i).setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    def _set_enabled(self, loaded: bool) -> None:
        for w in (self.btn_play, self.slider, self.speed, self.start_s, self.end_s, self.loop, self.include_tx,
                  self.ids, self.btn_all, self.btn_none):
            w.setEnabled(loaded)

    # ------------------------------------------------------------------ reprodução
    def _update_target_note(self) -> None:
        c = self.app.connection
        if self.rb_bus.isChecked():
            if not c.is_connected:
                self.target_note.setText("Nenhuma interface conectada.")
            elif not c.can_transmit:
                self.target_note.setText("A conexão atual está em Listen-Only — transmissão bloqueada.")
            elif c.is_physical:
                self.target_note.setText(f"⚠ Os frames serão TRANSMITIDOS no barramento físico ({c.description()}). "
                                         "Será exigida confirmação de segurança.")
            else:
                self.target_note.setText(f"Frames transmitidos no barramento virtual ({c.description()}).")
        else:
            self.target_note.setText("Os frames são injetados apenas no pipeline local (Monitor, Plotter, "
                                     "Estatísticas, DBC). Nada é transmitido.")
        if self.rb_bus.isChecked() and c.is_physical:
            self.banner.set("Replay em barramento físico pode acionar atuadores e afetar a segurança do veículo/"
                            "bancada. Use apenas em ambiente controlado.", "error")
        else:
            self.banner.set("")

    def options(self) -> ReplayOptions:
        selected = {self.ids.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.ids.count())
                    if self.ids.item(i).checkState() == Qt.CheckState.Checked}
        id_filter = None if len(selected) == self.ids.count() else selected
        rf = self.app.replay.file
        end = self.end_s.value()
        return ReplayOptions(
            target=ReplayTarget.BUS if self.rb_bus.isChecked() else ReplayTarget.LOCAL,
            speed=self.speed.currentData(), start_s=self.start_s.value(),
            end_s=None if rf is not None and end >= rf.duration_s else end,
            loop=self.loop.isChecked(), id_filter=id_filter, include_tx=self.include_tx.isChecked(),
        )

    def play(self) -> None:
        rp = self.app.replay
        if rp.progress.state is ReplayState.PAUSED:
            try:
                rp.play(rp._opts)
            except CanStudioError as exc:
                show_error(self, exc)
            return
        opts = self.options()
        if opts.id_filter is not None and not opts.id_filter:
            show_error(self, CanStudioError("Nenhum ID selecionado para reprodução"))
            return
        if rp.requires_confirmation(opts.target):
            frames = rp.frames_to_send(opts)
            ids = sorted({(m.arbitration_id, m.is_extended_id) for m in frames})
            items = [format_can_id(i, e) for i, e in ids[:200]]
            speed = self.speed.currentText()
            msg = (f"Serão transmitidos <b>{fmt_count(len(frames))} frames</b> ({len(ids)} IDs) no barramento "
                   f"físico <b>{self.app.connection.description()}</b> à velocidade <b>{speed}</b>"
                   + (" em <b>loop</b>" if opts.loop else "") +
                   ".<br><br>Isso pode acionar ECUs e atuadores reais. Confirme que o veículo/bancada está em "
                   "condição segura. A operação será registrada no log de auditoria.")
            if not confirm_danger(self, "Replay em barramento físico", msg, items, "Iniciar replay"):
                return
            opts.confirmed_physical = True
        try:
            rp.play(opts)
        except CanStudioError as exc:
            show_error(self, exc, "Replay")
        self.refresh()

    def _seek(self) -> None:
        rf = self.app.replay.file
        if rf is None:
            return
        pos = self.slider.value() / 1000 * rf.duration_s
        if self.app.replay.active:
            self.app.replay.seek(pos)
        else:
            self.start_s.setValue(pos)

    def on_show(self) -> None:
        self._update_target_note()

    def refresh(self) -> None:
        rp = self.app.replay
        prog = rp.progress
        rf = rp.file
        p = theme.current()
        color = {ReplayState.PLAYING: p.success, ReplayState.PAUSED: p.warning}.get(prog.state, p.text_muted)
        self.state_lbl.setText(prog.state.value)
        self.state_lbl.setStyleSheet(f"font-weight: 600; color: {color};")
        self.btn_pause.setEnabled(prog.state is ReplayState.PLAYING)
        self.btn_stop.setEnabled(prog.state is not ReplayState.IDLE)
        self.btn_play.setText("Continuar" if prog.state is ReplayState.PAUSED else "Reproduzir")
        self.btn_play.setEnabled(rf is not None and prog.state is not ReplayState.PLAYING)
        if rf is not None and rf.duration_s > 0:
            v = int(min(1.0, prog.position_s / rf.duration_s) * 1000)
            self.progress.setValue(v)
            if not self.slider.isSliderDown():
                self.slider.blockSignals(True)
                self.slider.setValue(v)
                self.slider.blockSignals(False)
        txt = (f"Posição {prog.position_s:.3f} s · enviados {fmt_count(prog.sent)} · ignorados "
               f"{fmt_count(prog.skipped)}")
        if prog.loops:
            txt += f" · loops {prog.loops}"
        if prog.errors:
            txt += f" · <span style='color:{p.error}'>erros {prog.errors}: {prog.last_error}</span>"
        self.prog_lbl.setText(txt)
