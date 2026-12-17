# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Logger — gravação em ASC/BLF/CSV/SQLite/MF4 com divisão de arquivos, status e histórico de sessões."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QProgressBar,
    QTableWidget,
    QTableWidgetItem,
)

from canbus_studio.core.exceptions import CanStudioError
from canbus_studio.infrastructure.file_formats import OPEN_FILTER, convert_log
from canbus_studio.infrastructure.file_formats.base import LogFormat
from canbus_studio.services.logging_service import RecordingOptions
from canbus_studio.ui import theme
from canbus_studio.ui.qt_bridge import run_task
from canbus_studio.ui.widgets.common import (
    Banner,
    Card,
    MetricTile,
    ask,
    button,
    fmt_bytes,
    fmt_count,
    fmt_duration,
    icon,
    show_error,
)
from canbus_studio.ui.widgets.page import Page

FORMAT_NOTES = {
    LogFormat.BLF: "Binário Vector — compacto, ideal para capturas longas; preserva CAN FD.",
    LogFormat.ASC: "Texto Vector — legível, compatível com CANalyzer/CANoe; preserva CAN FD.",
    LogFormat.CSV: "Planilha — colunas completas (FD/BRS/ESI); opcionalmente sinais DBC decodificados.",
    LogFormat.SQLITE: "Banco SQLite — consultável via SQL; preserva todas as flags e marcadores.",
    LogFormat.MF4: "ASAM MDF4 — padrão de medição; arquivos grandes podem consumir mais memória.",
}

STATUS_COLORS = {"COMPLETE": "success", "PARTIAL_DROPPED": "warning", "ERROR": "error", "RECORDING": "cyan"}


class LoggerPage(Page):
    title = "Logger"
    subtitle = "Gravação contínua independente do Monitor — nenhum frame é descartado silenciosamente"
    icon_name = "mdi6.record-rec"
    refresh_divider = 3

    def __init__(self, app, bridge, window) -> None:
        super().__init__(app, bridge, window)
        self.banner = Banner()
        self.root.addWidget(self.banner)

        top = QHBoxLayout()
        cfg = Card("Configuração da gravação")
        form = QFormLayout()
        self.fmt = QComboBox()
        for f in LogFormat:
            self.fmt.addItem(f"{f.value} ({f.extension})", f)
        self.fmt.setCurrentIndex(self.fmt.findData(LogFormat.BLF))
        self.fmt_note = QLabel("")
        self.fmt_note.setObjectName("Muted")
        self.fmt_note.setWordWrap(True)
        form.addRow("Formato", self.fmt)
        form.addRow("", self.fmt_note)
        drow = QHBoxLayout()
        self.directory = QLineEdit(str(app.captures_dir))
        self.btn_dir = button("", "mdi6.folder-outline", tooltip="Escolher pasta")
        drow.addWidget(self.directory, 1)
        drow.addWidget(self.btn_dir)
        form.addRow("Pasta", drow)
        self.session = QLineEdit()
        self.session.setPlaceholderText("captura_AAAAMMDD_HHMMSS (automático)")
        form.addRow("Nome da sessão", self.session)
        split = QHBoxLayout()
        self.split_size = QDoubleSpinBox()
        self.split_size.setRange(0, 100_000)
        self.split_size.setSuffix(" MB")
        self.split_size.setSpecialValueText("sem divisão")
        self.split_time = QDoubleSpinBox()
        self.split_time.setRange(0, 24 * 60)
        self.split_time.setSuffix(" min")
        self.split_time.setSpecialValueText("sem divisão")
        split.addWidget(QLabel("por tamanho"))
        split.addWidget(self.split_size)
        split.addWidget(QLabel("por tempo"))
        split.addWidget(self.split_time)
        split.addStretch(1)
        form.addRow("Dividir arquivo", split)
        self.include_dbc = QCheckBox("Incluir sinais DBC decodificados (CSV)")
        self.include_dbc.setChecked(app.settings.logger_include_dbc)
        form.addRow("", self.include_dbc)
        self.notes = QLineEdit()
        self.notes.setPlaceholderText("Observações gravadas nos metadados da sessão")
        form.addRow("Notas", self.notes)
        self.filter_note = QLabel("")
        self.filter_note.setWordWrap(True)
        form.addRow("Filtros", self.filter_note)
        cfg.body.addLayout(form)
        ctl = QHBoxLayout()
        self.btn_start = button("Iniciar gravação", "mdi6.record", "danger", "Inicia a gravação (Ctrl+R)")
        self.btn_start.setShortcut("Ctrl+R")
        self.btn_pause = button("Pausar", "mdi6.pause")
        self.btn_stop = button("Parar", "mdi6.stop")
        self.btn_marker = button("Marcador", "mdi6.bookmark-plus-outline", tooltip="Insere um marcador na captura")
        for b in (self.btn_start, self.btn_pause, self.btn_stop, self.btn_marker):
            ctl.addWidget(b)
        ctl.addStretch(1)
        cfg.body.addLayout(ctl)
        top.addWidget(cfg, 3)

        st = Card("Status")
        self.m_state = MetricTile("Estado", "Parado", "mdi6.record-circle-outline")
        self.m_written = MetricTile("Frames gravados", "0", "mdi6.content-save-outline")
        self.m_dropped = MetricTile("Descartados", "0", "mdi6.alert-outline")
        self.m_size = MetricTile("Tamanho / duração", "—", "mdi6.harddisk")
        grid = QHBoxLayout()
        for m in (self.m_state, self.m_written):
            grid.addWidget(m)
        st.body.addLayout(grid)
        grid2 = QHBoxLayout()
        for m in (self.m_dropped, self.m_size):
            grid2.addWidget(m)
        st.body.addLayout(grid2)
        st.body.addWidget(QLabel("Ocupação da fila do Logger"))
        self.queue = QProgressBar()
        self.queue.setRange(0, 1000)
        self.queue.setTextVisible(True)
        st.body.addWidget(self.queue)
        self.file_label = QLabel("")
        self.file_label.setWordWrap(True)
        self.file_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.file_label.setObjectName("Muted")
        st.body.addWidget(self.file_label)
        st.body.addStretch(1)
        top.addWidget(st, 2)
        self.root.addLayout(top)

        hist = Card("Sessões gravadas")
        hb = QHBoxLayout()
        self.btn_hist_refresh = button("Atualizar", "mdi6.refresh")
        self.btn_open_folder = button("Abrir pasta", "mdi6.folder-open-outline")
        self.btn_replay = button("Abrir no Replay", "mdi6.play-box-outline")
        self.btn_convert = button("Converter…", "mdi6.file-swap-outline")
        self.btn_delete = button("Excluir", "mdi6.delete-outline")
        for b in (self.btn_hist_refresh, self.btn_open_folder, self.btn_replay, self.btn_convert):
            hb.addWidget(b)
        hb.addStretch(1)
        hb.addWidget(self.btn_delete)
        hist.body.addLayout(hb)
        self.table = QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels(["Início", "Sessão", "Formato", "Status", "RX", "TX", "Descartados",
                                              "Interface", "Arquivo"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(8, QHeaderView.ResizeMode.Stretch)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        hist.body.addWidget(self.table, 1)
        self.root.addWidget(hist, 1)

        self.fmt.currentIndexChanged.connect(self._fmt_changed)
        self.btn_dir.clicked.connect(self._choose_dir)
        self.btn_start.clicked.connect(self.start)
        self.btn_pause.clicked.connect(self._pause)
        self.btn_stop.clicked.connect(self.stop)
        self.btn_marker.clicked.connect(self._marker)
        self.btn_hist_refresh.clicked.connect(self._load_history)
        self.btn_open_folder.clicked.connect(self._open_folder)
        self.btn_replay.clicked.connect(self._open_replay)
        self.btn_convert.clicked.connect(self._convert)
        self.btn_delete.clicked.connect(self._delete)
        self.table.doubleClicked.connect(lambda _i: self._open_replay())
        self.table.customContextMenuRequested.connect(self._context_menu)
        bridge.connection_changed.connect(lambda _e: self._update_controls())
        bridge.module_status.connect(self._on_module)
        bridge.filters_changed.connect(lambda _e: self._update_filter_note())
        self._fmt_changed()
        self._update_controls()
        self._update_filter_note()
        self._load_history()

    # ------------------------------------------------------------------ ações
    def handle_action(self, action: str) -> None:
        if action == "start" and not self.app.logger.recording:
            self.start()

    def options(self) -> RecordingOptions:
        fmt = LogFormat(self.fmt.currentData())
        return RecordingOptions(
            fmt=fmt, directory=Path(self.directory.text().strip() or self.app.captures_dir),
            session_name=self.session.text().strip(),
            split_size_mb=self.split_size.value() or None, split_minutes=self.split_time.value() or None,
            include_dbc_signals=self.include_dbc.isChecked() and fmt is LogFormat.CSV,
            notes=self.notes.text().strip(), queue_size=self.app.settings.logger_queue_size,
        )

    def start(self) -> None:
        try:
            st = self.app.logger.start(self.options())
        except CanStudioError as exc:
            show_error(self, exc, "Não foi possível iniciar a gravação")
            return
        self.app.settings_store.update(logger_include_dbc=self.include_dbc.isChecked())
        self.window.show_message(f"Gravando em {st.file_path}")
        self._update_controls()

    def stop(self) -> None:
        st = self.app.logger.stop("usuário")
        self._update_controls()
        self._load_history()
        if st.written or st.file_path:
            msg = f"Gravação encerrada: {fmt_count(st.written)} frames em {len(st.parts) or 1} arquivo(s)"
            if st.dropped:
                msg += f" — ATENÇÃO: {fmt_count(st.dropped)} descartados (PARTIAL_DROPPED)"
            self.window.show_message(msg, 10000)

    def _pause(self) -> None:
        lg = self.app.logger
        if lg.status.paused:
            lg.resume()
        else:
            lg.pause()
        self._update_controls()

    def _marker(self) -> None:
        from PySide6.QtWidgets import QInputDialog
        text, ok = QInputDialog.getText(self, "Marcador", "Texto do marcador:")
        if ok and text.strip():
            self.app.logger._marker(text.strip())
            self.window.show_message(f"Marcador inserido: {text.strip()}")

    def _choose_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Pasta de capturas", self.directory.text())
        if d:
            self.directory.setText(d)
            self.app.settings_store.update(captures_dir=d)

    def _fmt_changed(self) -> None:
        fmt = LogFormat(self.fmt.currentData())
        self.fmt_note.setText(FORMAT_NOTES.get(fmt, ""))
        self.include_dbc.setEnabled(fmt is LogFormat.CSV)

    def _update_filter_note(self) -> None:
        f = self.app.filters
        if f.state.apply_to_logger and f.software_active:
            self.filter_note.setText(f"<span style='color:{theme.current().warning}'>⚠ Filtros de software "
                                     "aplicados à gravação — a captura não conterá todo o tráfego.</span>")
        elif f.hardware_active:
            self.filter_note.setText("Filtros de hardware ativos: somente IDs aceitos pelo driver serão gravados.")
        else:
            self.filter_note.setText("Sem filtros — todo o tráfego será gravado.")

    def _on_module(self, ev) -> None:
        if ev.module == "logger":
            self._update_controls()
            if not ev.active:
                self._load_history()

    def _update_controls(self) -> None:
        lg = self.app.logger
        rec = lg.recording
        connected = self.app.connection.is_connected
        self.btn_start.setEnabled(not rec and connected)
        self.btn_pause.setEnabled(rec)
        self.btn_stop.setEnabled(rec)
        self.btn_marker.setEnabled(rec)
        self.btn_pause.setText("Retomar" if lg.status.paused else "Pausar")
        self.btn_pause.setIcon(icon("mdi6.play" if lg.status.paused else "mdi6.pause"))
        for w in (self.fmt, self.directory, self.btn_dir, self.session, self.split_size, self.split_time,
                  self.include_dbc, self.notes):
            w.setEnabled(not rec)
        if not rec:
            self._fmt_changed()
        if not connected and not rec:
            self.banner.set("Conecte-se a uma interface (ou ao Virtual CAN) para iniciar uma gravação.", "info")
        else:
            self.banner.set("")
        self.refresh()

    # ------------------------------------------------------------------ histórico
    def _load_history(self) -> None:
        rows = self.app.logger.history(500)
        p = theme.current()
        self.table.setRowCount(len(rows))
        for r, h in enumerate(rows):
            start = datetime.fromtimestamp(h["start_time"]).strftime("%d/%m/%Y %H:%M:%S")
            iface = " ".join(str(x) for x in (h.get("backend"), h.get("channel"), h.get("protocol")) if x)
            vals = (start, h["session_name"], h.get("file_format") or "", h["status"],
                    fmt_count(h["messages_received"]), fmt_count(h["messages_transmitted"]),
                    fmt_count(h["dropped_messages"]), iface, h.get("file_path") or "")
            for c, v in enumerate(vals):
                it = QTableWidgetItem(str(v))
                if c == 0:
                    it.setData(Qt.ItemDataRole.UserRole, h)
                if c == 3:
                    it.setForeground(QColor(getattr(p, STATUS_COLORS.get(v, "text"))))
                if c == 6 and h["dropped_messages"]:
                    it.setForeground(QColor(p.error))
                if c == 8:
                    exists = bool(v) and Path(v).exists()
                    it.setToolTip(v if exists else f"{v}\n(arquivo não encontrado)")
                    if not exists:
                        it.setForeground(QColor(p.text_muted))
                if h.get("notes"):
                    it.setToolTip((it.toolTip() + "\n" if it.toolTip() else "") + h["notes"])
                self.table.setItem(r, c, it)

    def _selected(self) -> dict | None:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        if not rows:
            return None
        return self.table.item(rows[0], 0).data(Qt.ItemDataRole.UserRole)

    def _open_folder(self) -> None:
        h = self._selected()
        target = Path(h["file_path"]).parent if h and h.get("file_path") else Path(self.directory.text())
        if target.exists():
            os.startfile(str(target))  # noqa: S606 - abre o Explorer

    def _open_replay(self) -> None:
        h = self._selected()
        if h and h.get("file_path") and Path(h["file_path"]).exists():
            self.window.goto("ReplayPage").load_file(h["file_path"])

    def _convert(self) -> None:
        h = self._selected()
        src = h["file_path"] if h and h.get("file_path") else ""
        if not src:
            src, _ = QFileDialog.getOpenFileName(self, "Captura de origem", str(self.app.captures_dir), OPEN_FILTER)
            if not src:
                return
        filters = ";;".join(f"{f.value} (*{f.extension})" for f in LogFormat)
        dst, _ = QFileDialog.getSaveFileName(self, "Converter para", str(Path(src).with_suffix(".asc")), filters)
        if not dst:
            return
        self.window.show_message("Convertendo captura…")
        run_task(lambda: convert_log(src, dst),
                 lambda n: self.window.show_message(f"Conversão concluída: {fmt_count(n)} frames → {dst}"),
                 lambda e: show_error(self, e, "Falha na conversão"))

    def _delete(self) -> None:
        h = self._selected()
        if not h:
            return
        if h["status"] == "RECORDING" and self.app.logger.recording:
            show_error(self, CanStudioError("Sessão em gravação", hint="Pare a gravação antes de excluir."))
            return
        delete_file = ask(self, f"Excluir a sessão '{h['session_name']}' do histórico?\n\n"
                                "Clique em 'Sim' para também apagar o ARQUIVO de captura do disco, ou 'Não' para "
                                "manter o arquivo e remover apenas o registro.")
        try:
            self.app.logger.delete_session(h["id"], delete_file=delete_file)
        except CanStudioError as exc:
            show_error(self, exc)
        self._load_history()

    def _context_menu(self, pos) -> None:
        if self._selected() is None:
            return
        m = QMenu(self)
        m.addAction(icon("mdi6.play-box-outline"), "Abrir no Replay", self._open_replay)
        m.addAction(icon("mdi6.folder-open-outline"), "Abrir pasta", self._open_folder)
        m.addAction(icon("mdi6.file-swap-outline"), "Converter…", self._convert)
        m.addSeparator()
        m.addAction(icon("mdi6.delete-outline"), "Excluir…", self._delete)
        m.exec(self.table.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------------ ciclo
    def on_show(self) -> None:
        self._update_filter_note()
        self._update_controls()

    def refresh(self) -> None:
        lg = self.app.logger
        st = lg.refresh_status()
        p = theme.current()
        if st.recording:
            state = "Pausado" if st.paused else "Gravando"
            self.m_state.set(state, f"desde {datetime.fromtimestamp(st.started_at):%H:%M:%S}",
                             p.warning if st.paused else p.error)
        else:
            self.m_state.set("Parado", st.last_status or "", p.text_muted)
        self.m_written.set(fmt_count(st.written), f"RX {fmt_count(st.rx)} · TX {fmt_count(st.tx)}")
        self.m_dropped.set(fmt_count(st.dropped), "PARTIAL_DROPPED" if st.dropped else "nenhuma perda",
                           p.error if st.dropped else p.success)
        dur = st.duration_s if st.started_at else 0
        self.m_size.set(fmt_bytes(st.size_bytes), fmt_duration(dur) if dur else "")
        self.queue.setValue(int(st.queue_fill * 1000))
        self.queue.setFormat(f"{st.queue_fill * 100:.1f}% de {fmt_count(st.queue_size)}" if st.queue_size else "—")
        color = p.error if st.queue_fill > 0.8 else p.warning if st.queue_fill > 0.5 else p.accent
        self.queue.setStyleSheet(f"QProgressBar::chunk {{ background: {color}; }}")
        parts = f" (parte {len(st.parts)})" if len(st.parts) > 1 else ""
        txt = ""
        if st.file_path:
            fp = Path(st.file_path)
            txt = f"Arquivo: <b>{fp.name}</b>{parts}<br>Pasta: {fp.parent}"
        if st.error:
            txt += f"<br><span style='color:{p.error}'>Erro: {st.error}</span>"
        self.file_label.setText(txt)
