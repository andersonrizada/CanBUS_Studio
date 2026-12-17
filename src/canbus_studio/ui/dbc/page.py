# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""DBC Manager — múltiplos bancos com prioridade, navegação de mensagens/sinais e mapa de bits."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from canbus_studio.core.exceptions import CanStudioError
from canbus_studio.protocols.dbc.encoder import message_is_brs, signal_bits
from canbus_studio.protocols.dbc.manager import OPEN_FILTER
from canbus_studio.services.plot_service import PALETTE
from canbus_studio.ui import theme
from canbus_studio.ui.qt_bridge import run_task
from canbus_studio.ui.widgets.common import Banner, Card, button, icon, show_error
from canbus_studio.ui.widgets.page import Page


class BitMap(QWidget):
    """Grade byte × bit mostrando a posição de cada sinal (bit 7 à esquerda)."""

    CELL = 30

    def __init__(self) -> None:
        super().__init__()
        self.message = None
        self.owner: dict[int, int] = {}
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def set_message(self, message) -> None:
        self.message = message
        self.owner = {}
        if message is not None:
            for i, s in enumerate(message.signals):
                for b in signal_bits(s):
                    self.owner.setdefault(b, i)
        self.updateGeometry()
        self.update()

    def _rows(self) -> int:
        return self.message.length if self.message is not None else 8

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.CELL * 9 + 20, self.CELL * (self._rows() + 1) + 10)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return self.sizeHint()

    def paintEvent(self, _ev) -> None:  # noqa: N802
        p = theme.current()
        qp = QPainter(self)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self.CELL
        x0 = c + 6
        f = QFont(theme.mono_font(8))
        qp.setFont(f)
        qp.setPen(QColor(p.text_muted))
        for bit in range(8):
            qp.drawText(QRectF(x0 + (7 - bit) * c, 0, c, c), int(Qt.AlignmentFlag.AlignCenter), str(bit))
        rows = self._rows()
        signals = list(self.message.signals) if self.message is not None else []
        for byte in range(rows):
            y = c + byte * c
            qp.setPen(QColor(p.text_muted))
            qp.drawText(QRectF(0, y, c, c), int(Qt.AlignmentFlag.AlignCenter), f"B{byte}")
            for bit in range(8):
                absb = byte * 8 + bit
                rect = QRectF(x0 + (7 - bit) * c + 1, y + 1, c - 2, c - 2)
                idx = self.owner.get(absb)
                if idx is None:
                    qp.fillRect(rect, QColor(p.panel_alt))
                else:
                    col = QColor(PALETTE[idx % len(PALETTE)])
                    col.setAlpha(200)
                    qp.fillRect(rect, col)
                    s = signals[idx]
                    bits = signal_bits(s)
                    # marca LSB (•) e MSB (▲)
                    lsb = bits[0] if s.byte_order == "little_endian" else bits[-1]
                    msb = bits[-1] if s.byte_order == "little_endian" else bits[0]
                    qp.setPen(QColor("#FFFFFF"))
                    if absb == lsb:
                        qp.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), "L")
                    elif absb == msb:
                        qp.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), "M")
                qp.setPen(QPen(QColor(p.border), 1))
                qp.drawRect(rect)
        qp.end()


SIGNAL_COLUMNS = ["Sinal", "Início", "Tam.", "Ordem", "Sinal±", "Fator", "Offset", "Mín", "Máx", "Unidade",
                  "Mux", "Valores (enum)", "Receptores", "Comentário"]


class DbcPage(Page):
    title = "DBC Manager"
    subtitle = "Carregue múltiplos DBCs, defina prioridade e inspecione mensagens, sinais e layout de bits"
    icon_name = "mdi6.database-cog-outline"

    def __init__(self, app, bridge, window) -> None:
        super().__init__(app, bridge, window)
        self.banner = Banner()
        self.root.addWidget(self.banner)

        top = Card("Bancos carregados (ordem = prioridade em caso de IDs repetidos)")
        bar = QHBoxLayout()
        self.btn_load = button("Carregar DBC…", "mdi6.database-plus-outline", "primary")
        self.btn_demo = button("Carregar DBC de demonstração", "mdi6.flask-outline")
        self.btn_unload = button("Remover", "mdi6.database-remove-outline")
        self.btn_up = button("", "mdi6.arrow-up", tooltip="Aumentar prioridade")
        self.btn_down = button("", "mdi6.arrow-down", tooltip="Diminuir prioridade")
        for b in (self.btn_load, self.btn_demo, self.btn_unload, self.btn_up, self.btn_down):
            bar.addWidget(b)
        bar.addStretch(1)
        top.body.addLayout(bar)
        self.dbs = QTableWidget(0, 6)
        self.dbs.setHorizontalHeaderLabels(["Ativo", "Nome", "Mensagens", "Sinais", "Carregar ao iniciar",
                                            "Arquivo"])
        self.dbs.verticalHeader().setVisible(False)
        self.dbs.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.dbs.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.dbs.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.dbs.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.dbs.setColumnWidth(1, 220)
        self.dbs.setMaximumHeight(170)
        top.body.addWidget(self.dbs)
        self.root.addWidget(top)

        split = QSplitter(Qt.Orientation.Horizontal)
        left = Card("Mensagens")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar mensagem, sinal, ID ou ECU…")
        self.search.setClearButtonEnabled(True)
        left.body.addWidget(self.search)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Nome", "ID", "Len", "Emissor"])
        self.tree.setColumnWidth(0, 200)
        self.tree.setColumnWidth(1, 90)
        self.tree.setColumnWidth(2, 40)
        left.body.addWidget(self.tree, 1)
        split.addWidget(left)

        right = Card("Detalhes")
        self.msg_title = QLabel("Selecione uma mensagem")
        self.msg_title.setStyleSheet("font-size: 12pt; font-weight: 600;")
        self.msg_title.setWordWrap(True)
        self.msg_title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        right.body.addWidget(self.msg_title)
        tabs = QTabWidget()
        self.signals = QTableWidget(0, len(SIGNAL_COLUMNS))
        self.signals.setHorizontalHeaderLabels(SIGNAL_COLUMNS)
        self.signals.verticalHeader().setVisible(False)
        self.signals.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.signals.horizontalHeader().setSectionResizeMode(13, QHeaderView.ResizeMode.Stretch)
        tabs.addTab(self.signals, icon("mdi6.sine-wave"), "Sinais")
        bm_wrap = QWidget()
        bl = QHBoxLayout(bm_wrap)
        self.bitmap = BitMap()
        bl.addWidget(self.bitmap, 0, Qt.AlignmentFlag.AlignTop)
        self.legend = QLabel("")
        self.legend.setWordWrap(True)
        self.legend.setAlignment(Qt.AlignmentFlag.AlignTop)
        bl.addWidget(self.legend, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(bm_wrap)
        tabs.addTab(scroll, icon("mdi6.grid"), "Mapa de bits")
        self.warnings = QLabel("")
        self.warnings.setWordWrap(True)
        self.warnings.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.warnings.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        wrap = QWidget()
        wl = QVBoxLayout(wrap)
        wl.addWidget(self.warnings)
        wl.addStretch(1)
        tabs.addTab(wrap, icon("mdi6.alert-outline"), "Avisos e conflitos")
        right.body.addWidget(tabs, 1)
        split.addWidget(right)
        split.setSizes([420, 800])
        self.root.addWidget(split, 1)

        self.btn_load.clicked.connect(self._choose)
        self.btn_demo.clicked.connect(self._load_demo)
        self.btn_unload.clicked.connect(self._unload)
        self.btn_up.clicked.connect(lambda: self._move(-1))
        self.btn_down.clicked.connect(lambda: self._move(1))
        self.dbs.itemChanged.connect(self._db_item_changed)
        self.search.textChanged.connect(self._filter)
        self.tree.currentItemChanged.connect(self._on_select)
        bridge.dbc_changed.connect(lambda _e: self.reload())
        self.reload()

    # ------------------------------------------------------------------ bancos
    def handle_action(self, action: str) -> None:
        if action == "open":
            self._choose()

    def _choose(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Carregar DBC", str(self.app.paths.dbc_dir), OPEN_FILTER)
        for p in paths:
            self.load_path(p)

    def load_path(self, path: str) -> None:
        self.window.show_message(f"Carregando {Path(path).name}…")
        run_task(lambda: self.app.dbc.load(path),
                 lambda e: self.window.show_message(f"DBC carregado: {e.name} ({e.message_count} mensagens, "
                                                    f"{e.signal_count} sinais)"),
                 lambda exc: show_error(self, exc, "Falha ao carregar DBC"))

    def _load_demo(self) -> None:
        e = self.app.dbc.load_demo()
        if e is None:
            show_error(self, CanStudioError("DBC de demonstração não encontrado na instalação"))

    def _selected_entry(self):
        rows = sorted({i.row() for i in self.dbs.selectedIndexes()})
        entries = self.app.dbc.manager.entries
        return entries[rows[0]] if rows and rows[0] < len(entries) else None

    def _unload(self) -> None:
        e = self._selected_entry()
        if e is not None:
            self.app.dbc.unload(e.path)

    def _move(self, delta: int) -> None:
        e = self._selected_entry()
        if e is None:
            return
        row = self.app.dbc.manager.entries.index(e)
        self.app.dbc.move(e.path, delta)
        new = max(0, min(len(self.app.dbc.manager.entries) - 1, row + delta))
        self.dbs.selectRow(new)

    def _db_item_changed(self, item: QTableWidgetItem) -> None:
        entries = self.app.dbc.manager.entries
        if item.row() >= len(entries):
            return
        e = entries[item.row()]
        on = item.checkState() == Qt.CheckState.Checked
        if item.column() == 0:
            self.app.dbc.set_enabled(e.path, on)
        elif item.column() == 4:
            if on and not any(Path(r["file_path"]) == e.path for r in self.app.dbc.repo.list()):
                self.app.dbc.repo.upsert({"file_path": str(e.path), "alias": e.alias or None, "enabled": 1,
                                          "auto_load": 1, "checksum_sha256": e.checksum})
            else:
                self.app.dbc.set_auto_load(e.path, on)

    def reload(self) -> None:
        mgr = self.app.dbc.manager
        auto = {Path(r["file_path"]): bool(r["auto_load"]) for r in self.app.dbc.repo.list()}
        sel = self._selected_entry()
        self.dbs.blockSignals(True)
        entries = mgr.entries
        self.dbs.setRowCount(len(entries))
        for r, e in enumerate(entries):
            en = QTableWidgetItem()
            en.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            en.setCheckState(Qt.CheckState.Checked if e.enabled else Qt.CheckState.Unchecked)
            self.dbs.setItem(r, 0, en)
            name = QTableWidgetItem(e.name)
            if e.warnings:
                name.setIcon(icon("mdi6.alert-outline", theme.current().warning))
                name.setToolTip("\n".join(e.warnings[:20]))
            self.dbs.setItem(r, 1, name)
            self.dbs.setItem(r, 2, QTableWidgetItem(str(e.message_count)))
            self.dbs.setItem(r, 3, QTableWidgetItem(str(e.signal_count)))
            al = QTableWidgetItem()
            al.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            al.setCheckState(Qt.CheckState.Checked if auto.get(e.path) else Qt.CheckState.Unchecked)
            self.dbs.setItem(r, 4, al)
            self.dbs.setItem(r, 5, QTableWidgetItem(str(e.path)))
            for c in (1, 2, 3, 5):
                it = self.dbs.item(r, c)
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.dbs.blockSignals(False)
        if sel is not None and sel in entries:
            self.dbs.selectRow(entries.index(sel))

        # avisos/conflitos
        lines = []
        if mgr.conflicts:
            lines.append(f"<b>{len(mgr.conflicts)} conflito(s) de ID</b> — vale o banco de maior prioridade:")
            lines.extend("• " + c.describe() for c in mgr.conflicts[:200])
        for e in entries:
            if e.warnings:
                lines.append(f"<br><b>{e.name}</b>: {len(e.warnings)} aviso(s) de importação")
                lines.extend("• " + w for w in e.warnings[:100])
        self.warnings.setText("<br>".join(lines) or "Nenhum aviso ou conflito.")
        if mgr.conflicts:
            self.banner.set(f"{len(mgr.conflicts)} ID(s) definidos em mais de um DBC — a ordem da lista define "
                            "qual definição é usada.", "warn")
        elif not entries:
            self.banner.set("Nenhum DBC carregado. Carregue um arquivo .dbc ou o DBC de demonstração (compatível "
                            "com o simulador Virtual CAN).", "info")
        else:
            self.banner.set("")
        self._build_tree()

    # ------------------------------------------------------------------ árvore
    def _build_tree(self) -> None:
        self.tree.clear()
        mgr = self.app.dbc.manager
        for e in mgr.entries:
            root = QTreeWidgetItem([e.name + ("" if e.enabled else "  (desativado)"), "", "", ""])
            root.setIcon(0, icon("mdi6.database-outline"))
            for m in sorted(e.database.messages, key=lambda m: m.frame_id):
                fid = f"0x{m.frame_id:08X}" if m.is_extended_frame else f"0x{m.frame_id:03X}"
                mi = QTreeWidgetItem([m.name, fid, str(m.length), ", ".join(m.senders or [])])
                mi.setData(0, Qt.ItemDataRole.UserRole, m)
                mi.setIcon(0, icon("mdi6.email-fast-outline" if getattr(m, "is_fd", False) else "mdi6.email-outline"))
                for s in m.signals:
                    si = QTreeWidgetItem([s.name, "", str(s.length), s.unit or ""])
                    si.setData(0, Qt.ItemDataRole.UserRole, m)
                    si.setData(1, Qt.ItemDataRole.UserRole, s.name)
                    mi.addChild(si)
                root.addChild(mi)
            self.tree.addTopLevelItem(root)
            root.setExpanded(True)
        self._filter(self.search.text())

    def _filter(self, text: str) -> None:
        t = text.strip().lower().removeprefix("0x")
        for i in range(self.tree.topLevelItemCount()):
            root = self.tree.topLevelItem(i)
            for j in range(root.childCount()):
                mi = root.child(j)
                hay = " ".join([mi.text(0), mi.text(1), mi.text(3)]).lower()
                sig_hit = False
                for k in range(mi.childCount()):
                    si = mi.child(k)
                    hit = bool(t) and t in si.text(0).lower()
                    sig_hit |= hit
                    si.setHidden(bool(t) and not hit and t not in hay)
                visible = not t or t in hay or sig_hit
                mi.setHidden(not visible)
                mi.setExpanded(sig_hit)

    def _on_select(self, cur: QTreeWidgetItem | None, _prev=None) -> None:
        m = cur.data(0, Qt.ItemDataRole.UserRole) if cur is not None else None
        if m is None:
            return
        fid = f"0x{m.frame_id:08X} (EXT)" if m.is_extended_frame else f"0x{m.frame_id:03X} (STD)"
        fd = " · CAN FD" + (" + BRS" if message_is_brs(m) else "") if getattr(m, "is_fd", False) else ""
        cycle = f" · ciclo {m.cycle_time} ms" if getattr(m, "cycle_time", None) else ""
        senders = ", ".join(m.senders or []) or "—"
        comment = f"<br><span style='font-size:9pt; font-weight:400'>{m.comment}</span>" if m.comment else ""
        self.msg_title.setText(f"{m.name} — {fid} · {m.length} bytes{fd}{cycle} · emissor: {senders}{comment}")
        sigs = list(m.signals)
        self.signals.setRowCount(len(sigs))
        sel_sig = cur.data(1, Qt.ItemDataRole.UserRole)
        for r, s in enumerate(sigs):
            mux = "M" if s.is_multiplexer else (f"m{','.join(map(str, s.multiplexer_ids))}"
                                                if s.multiplexer_ids else "")
            choices = ", ".join(f"{k}={v}" for k, v in list((s.choices or {}).items())[:12])
            vals = (s.name, s.start, s.length, "Intel (LE)" if s.byte_order == "little_endian" else "Motorola (BE)",
                    "signed" if s.is_signed else "unsigned", f"{s.scale:g}", f"{s.offset:g}",
                    "" if s.minimum is None else f"{s.minimum:g}", "" if s.maximum is None else f"{s.maximum:g}",
                    s.unit or "", mux, choices, ", ".join(s.receivers or []), s.comment or "")
            for c, v in enumerate(vals):
                it = QTableWidgetItem(str(v))
                if c == 0:
                    it.setForeground(QColor(PALETTE[r % len(PALETTE)]))
                self.signals.setItem(r, c, it)
            if s.name == sel_sig:
                self.signals.selectRow(r)
        self.signals.resizeColumnsToContents()
        self.bitmap.set_message(m)
        leg = [f"<span style='color:{PALETTE[i % len(PALETTE)]}'>■</span> {s.name} "
               f"(bit {s.start}, {s.length} bits)" for i, s in enumerate(sigs)]
        self.legend.setText("<br>".join(leg) + "<br><br><span style='color:gray'>L = LSB · M = MSB · "
                                               "bits sobrepostos (multiplexados) mostram o primeiro sinal</span>")
