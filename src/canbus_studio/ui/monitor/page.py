# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""CAN Monitor — modos Trace e Fixed/Overwrite, DBC inline, detalhes do frame e cópia."""

from __future__ import annotations

from PySide6.QtCore import QModelIndex, QRect, Qt
from PySide6.QtGui import QAction, QColor, QGuiApplication, QKeySequence, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from canbus_studio.core.message import CANMessage, format_ascii
from canbus_studio.ui import theme
from canbus_studio.ui.monitor.models import (
    DATA_ROLE,
    DIFF_ROLE,
    DisplayOptions,
    FixedModel,
    TraceModel,
)
from canbus_studio.ui.widgets.common import button, fmt_count, icon
from canbus_studio.ui.widgets.page import Page


class ByteDiffDelegate(QStyledItemDelegate):
    """Pinta o payload hexadecimal destacando bytes alterados recentemente."""

    def __init__(self, opts: DisplayOptions, parent=None) -> None:
        super().__init__(parent)
        self.opts = opts

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        ages = index.data(DIFF_ROLE)
        if not ages or self.opts.diff_ms <= 0:
            super().paint(painter, option, index)
            return
        self.initStyleOption(option, index)
        text = option.text
        option.text = ""
        style = option.widget.style() if option.widget else None
        if style:
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, option, painter, option.widget)
        # Desenho em poucas chamadas ao Qt (cada chamada libera/readquire o GIL sob carga):
        # um retângulo por byte alterado recentemente + o texto inteiro de uma só vez.
        painter.save()
        painter.setFont(option.font)
        fm = painter.fontMetrics()
        cw = fm.horizontalAdvance("00 ") / 3.0  # fonte monoespaçada
        x0 = option.rect.x() + 4
        y = option.rect.y()
        h = option.rect.height()
        p = theme.current()
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if not selected:
            limit = self.opts.diff_ms / 1000.0
            highlight = QColor(p.diff)
            right = option.rect.right()
            for byte_idx, age in enumerate(ages):
                if age >= limit:
                    continue
                bx = int(x0 + byte_idx * 3 * cw)
                if bx > right:
                    break
                c = QColor(highlight)
                c.setAlpha(int(220 * (1 - age / limit)) + 35)
                painter.fillRect(QRect(bx, y + 2, int(2 * cw) + 1, h - 4), c)
        fg = QColor("#FFFFFF") if selected else (index.data(Qt.ItemDataRole.ForegroundRole) or QColor(p.text))
        painter.setPen(fg)
        painter.drawText(QRect(x0, y, option.rect.width() - 4, h),
                         int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), text)
        painter.restore()


class FrameDetails(QWidget):
    def __init__(self, page: MonitorPage) -> None:
        super().__init__()
        self.page = page
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel("Selecione um frame")
        self.title.setStyleSheet("font-weight: 600;")
        lay.addWidget(self.title)
        tabs = QTabWidget()
        self.raw = QPlainTextEdit()
        self.raw.setReadOnly(True)
        self.raw.setFont(theme.mono_font(10))
        self.raw.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.signals = QTableWidget(0, 5)
        self.signals.setHorizontalHeaderLabels(["Sinal", "Valor", "Raw", "Unidade", "Faixa"])
        self.signals.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.signals.verticalHeader().setVisible(False)
        self.signals.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        tabs.addTab(self.signals, icon("mdi6.database-outline"), "Sinais DBC")
        tabs.addTab(self.raw, icon("mdi6.chip"), "Hex / Binário / ASCII")
        lay.addWidget(tabs, 1)
        self.msg: CANMessage | None = None

    def show_message(self, m: CANMessage | None) -> None:
        if m is self.msg:
            return
        self.msg = m
        if m is None:
            self.title.setText("Selecione um frame")
            self.raw.clear()
            self.signals.setRowCount(0)
            return
        dec = self.page.app.dbc.decoder
        d = dec.decode(m)
        flags = " ".join(m.flags) or "—"
        self.title.setText(f"ID 0x{m.id_text()} · {m.format_label} · {m.frame_type.value} · {m.direction.value} · "
                           f"{m.length} bytes · {flags}" + (f" · <b>{d.name}</b>" if d else ""))
        lines = ["Byte  Hex  Binário (b7..b0)  Dec  ASCII"]
        for i, b in enumerate(m.data):
            ch = chr(b) if 32 <= b < 127 else "."
            lines.append(f"{i:4d}   {b:02X}  {b:08b}         {b:3d}  {ch}")
        lines.append("")
        lines.append("Hex:   " + m.hex_data())
        lines.append("ASCII: " + format_ascii(m.data))
        self.raw.setPlainText("\n".join(lines))
        if d is None:
            self.signals.setRowCount(1)
            self.signals.setItem(0, 0, QTableWidgetItem("Sem definição DBC para este ID"))
            for c in range(1, 5):
                self.signals.setItem(0, c, QTableWidgetItem(""))
            return
        self.signals.setRowCount(len(d.signals))
        for r, s in enumerate(d.signals):
            rng = f"{s.minimum} .. {s.maximum}" if s.minimum is not None else ""
            for c, v in enumerate((s.name, s.label or (f"{s.value:.6g}" if isinstance(s.value, float) else str(s.value)),
                                   str(s.raw), s.unit, rng)):
                it = QTableWidgetItem(v)
                if s.comment:
                    it.setToolTip(s.comment)
                self.signals.setItem(r, c, it)


class MonitorPage(Page):
    title = "CAN Monitor"
    subtitle = "Tráfego em tempo real — Trace cronológico e Fixed por ID com decodificação DBC"
    icon_name = "mdi6.monitor-eye"

    def __init__(self, app, bridge, window) -> None:
        super().__init__(app, bridge, window)
        s = app.settings
        self.opts = DisplayOptions()
        self.opts.decimal_ids = s.id_decimal
        self.opts.absolute_time = s.timestamp_mode == "absolute"
        self.opts.show_ascii = s.show_ascii
        self.opts.diff_ms = s.byte_diff_highlight_ms
        self.opts.t0 = app.monitor.t0

        # Barra de ferramentas
        bar = QHBoxLayout()
        self.btn_trace = QPushButton("Trace")
        self.btn_fixed = QPushButton("Fixed / Overwrite")
        for b in (self.btn_trace, self.btn_fixed):
            b.setCheckable(True)
        grp = QButtonGroup(self)
        grp.setExclusive(True)
        grp.addButton(self.btn_trace)
        grp.addButton(self.btn_fixed)
        self.btn_fixed.setChecked(True)
        bar.addWidget(self.btn_trace)
        bar.addWidget(self.btn_fixed)
        bar.addSpacing(8)
        self.btn_pause = button("Pausar", "mdi6.pause")
        self.btn_pause.setCheckable(True)
        self.btn_clear = button("Limpar", "mdi6.broom")
        bar.addWidget(self.btn_pause)
        bar.addWidget(self.btn_clear)
        self.auto_scroll = QCheckBox("Auto-scroll")
        self.auto_scroll.setChecked(s.auto_scroll)
        self.cb_dec = QCheckBox("ID decimal")
        self.cb_dec.setChecked(self.opts.decimal_ids)
        self.cb_abs = QCheckBox("Hora absoluta")
        self.cb_abs.setChecked(self.opts.absolute_time)
        self.cb_ascii = QCheckBox("ASCII")
        self.cb_ascii.setChecked(self.opts.show_ascii)
        for w in (self.auto_scroll, self.cb_dec, self.cb_abs, self.cb_ascii):
            bar.addWidget(w)
        bar.addStretch(1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar ID (hex), mensagem/ECU DBC ou #bytes…")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(280)
        self.search.addAction(icon("mdi6.magnify"), QLineEdit.ActionPosition.LeadingPosition)
        bar.addWidget(self.search)
        self.root.addLayout(bar)

        self.paused_banner = QLabel("")
        self.paused_banner.setStyleSheet(f"color: {theme.current().warning}; font-weight: 600;")
        self.root.addWidget(self.paused_banner)

        # Visões
        self.trace_model = TraceModel(app.monitor, self.opts, app.dbc.decoder)
        self.fixed_model = FixedModel(app.monitor, self.opts, app.dbc.decoder)
        self.trace_view = QTableView()
        self.trace_view.setModel(self.trace_model)
        self._setup_view(self.trace_view)
        self.trace_view.verticalHeader().setVisible(False)
        self.trace_view.verticalHeader().setDefaultSectionSize(22)
        self.trace_view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.trace_view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.trace_view.setShowGrid(False)
        self.trace_view.setWordWrap(False)
        widths = [70, 110, 80, 40, 90, 42, 46, 40, 360, 70, 70, 400]
        for i, w in enumerate(widths):
            self.trace_view.setColumnWidth(i, w)
        self.trace_view.horizontalHeader().setStretchLastSection(True)

        self.fixed_view = QTreeView()
        self.fixed_view.setModel(self.fixed_model)
        self._setup_view(self.fixed_view)
        self.fixed_view.setUniformRowHeights(True)
        self.fixed_view.setSortingEnabled(True)
        self.fixed_view.header().setSortIndicatorShown(True)
        self.fixed_view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.fixed_view.setItemDelegateForColumn(4, ByteDiffDelegate(self.opts, self.fixed_view))
        for i, w in enumerate([190, 42, 40, 40, 380, 80, 80, 80, 70, 70, 200]):
            self.fixed_view.setColumnWidth(i, w)

        self.views = QStackedWidget()
        self.views.addWidget(self.trace_view)
        self.views.addWidget(self.fixed_view)
        self.views.setCurrentIndex(1)

        self.details = FrameDetails(self)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.views)
        split.addWidget(self.details)
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 1)
        split.setSizes([600, 220])
        self.root.addWidget(split, 1)

        self.status = QLabel("")
        self.status.setObjectName("Muted")
        self.root.addWidget(self.status)

        # Sinais
        self.btn_trace.toggled.connect(lambda on: on and self._set_mode(0))
        self.btn_fixed.toggled.connect(lambda on: on and self._set_mode(1))
        self.btn_pause.toggled.connect(self._toggle_pause)
        self.btn_clear.clicked.connect(self._clear)
        self.cb_dec.toggled.connect(lambda v: self._opt("decimal_ids", v, id_decimal=v))
        self.cb_abs.toggled.connect(lambda v: self._opt("absolute_time", v,
                                                        timestamp_mode="absolute" if v else "relative"))
        self.cb_ascii.toggled.connect(lambda v: self._opt("show_ascii", v, show_ascii=v))
        self.auto_scroll.toggled.connect(lambda v: app.settings_store.update(auto_scroll=v))
        self.search.textChanged.connect(self._on_search)
        self.trace_view.selectionModel().currentRowChanged.connect(self._on_select)
        self.fixed_view.selectionModel().currentRowChanged.connect(self._on_select)
        for v in (self.trace_view, self.fixed_view):
            v.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            v.customContextMenuRequested.connect(lambda pos, v=v: self._context_menu(v, pos))
        copy = QAction(self)
        copy.setShortcut(QKeySequence.StandardKey.Copy)
        copy.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        copy.triggered.connect(lambda: self.copy_selection("text"))
        self.addAction(copy)
        bridge.dbc_changed.connect(lambda _e: self.fixed_model.rebuild())
        bridge.connection_changed.connect(self._on_conn)

    def _setup_view(self, v) -> None:
        v.setFont(theme.mono_font(9))
        v.setAlternatingRowColors(True)
        v.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)

    def _on_conn(self, ev) -> None:
        if self.app.connection.is_connected and len(self.app.monitor.trace) == 0:
            self.opts.t0 = self.app.connection.connected_at or self.opts.t0

    # ------------------------------------------------------------------ controles
    def _set_mode(self, idx: int) -> None:
        self.views.setCurrentIndex(idx)
        self.details.show_message(None)

    def _opt(self, attr: str, value, **settings) -> None:
        setattr(self.opts, attr, value)
        self.app.settings_store.update(**settings)
        self.trace_view.viewport().update()
        self.fixed_view.viewport().update()

    def _toggle_pause(self, paused: bool) -> None:
        self.app.monitor.paused = paused
        self.btn_pause.setText("Retomar" if paused else "Pausar")
        self.btn_pause.setIcon(icon("mdi6.play" if paused else "mdi6.pause", "#FFFFFF" if paused else None))
        self.paused_banner.setText("⏸ Visualização pausada — recepção, gravação, estatísticas, plotter e ISO-TP "
                                   "continuam ativos." if paused else "")

    def _clear(self) -> None:
        self.app.monitor.clear()
        self.opts.t0 = self.app.monitor.t0
        self.trace_model.refresh()
        self.fixed_model.rebuild()
        self.details.show_message(None)

    def _on_search(self, text: str) -> None:
        self.app.monitor.set_search(text)
        self.trace_model.refresh()
        self.fixed_model.set_search_active(text)

    def _on_select(self, current: QModelIndex, _prev=None) -> None:
        self.details.show_message(current.siblingAtColumn(0).data(DATA_ROLE) if current.isValid() else None)

    def handle_action(self, action: str) -> None:
        if action == "trace":
            self.btn_trace.setChecked(True)

    # ------------------------------------------------------------------ cópia
    def _selected_messages(self) -> list[CANMessage]:
        view = self.views.currentWidget()
        rows = sorted({i.row() for i in view.selectionModel().selectedRows()
                       if i.internalId() == 0 or view is self.trace_view})
        model = view.model()
        return [m for r in rows if (m := model.index(r, 0).data(DATA_ROLE)) is not None]

    def copy_selection(self, fmt: str) -> None:
        msgs = self._selected_messages()
        if not msgs:
            return
        dec = self.app.dbc.decoder
        if fmt == "hex":
            text = "\n".join(m.hex_data() for m in msgs)
        elif fmt == "csv":
            lines = ["timestamp,direction,id,format,type,len,data,flags,message"]
            for m in msgs:
                d = dec.resolve(m)
                lines.append(f"{m.timestamp:.6f},{m.direction.value},{m.id_text()},{m.format_label},"
                             f"{m.frame_type.value},{m.length},{m.hex_data()},{' '.join(m.flags)},{d[0] if d else ''}")
            text = "\n".join(lines)
        else:
            text = "\n".join(
                f"{m.timestamp:.6f}  {m.direction.value}  {m.id_text():>8}  {m.format_label}  "
                f"[{m.length:2d}]  {m.hex_data()}  {' '.join(m.flags)}" for m in msgs)
        QGuiApplication.clipboard().setText(text)
        self.window.show_message(f"{len(msgs)} frame(s) copiado(s) ({fmt.upper()})")

    def _context_menu(self, view, pos) -> None:
        menu = QMenu(self)
        menu.addAction(icon("mdi6.content-copy"), "Copiar como texto", lambda: self.copy_selection("text"))
        menu.addAction("Copiar como CSV", lambda: self.copy_selection("csv"))
        menu.addAction("Copiar payload hex", lambda: self.copy_selection("hex"))
        msgs = self._selected_messages()
        if msgs:
            m = msgs[0]
            menu.addSeparator()
            menu.addAction(icon("mdi6.send-outline"), f"Enviar para Transmit (0x{m.id_text()})",
                           lambda: self.window.goto("TransmitPage").load_message(m))
            menu.addAction(icon("mdi6.filter-outline"), f"Filtrar somente 0x{m.id_text()}",
                           lambda: self.window.goto("FiltersPage").quick_include(m))
        if view is self.fixed_view:
            menu.addSeparator()
            menu.addAction(icon("mdi6.expand-all"), "Expandir todos", self.fixed_view.expandAll)
            menu.addAction(icon("mdi6.collapse-all"), "Recolher todos", self.fixed_view.collapseAll)
        menu.exec(view.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------------ atualização
    def refresh(self) -> None:
        mon = self.app.monitor
        if self.views.currentIndex() == 0:
            if self.trace_model.refresh() and self.auto_scroll.isChecked() and not mon.paused:
                self.trace_view.scrollToBottom()
        else:
            self.fixed_model.refresh()
            self.fixed_view.viewport().update()
            cur = self.fixed_view.currentIndex()
            if cur.isValid():
                fr = self.fixed_model.row_for(cur)
                if fr is not None:
                    self.details.show_message(fr.msg)
        buf = mon.active_trace()
        drops = mon.dropped
        p = theme.current()
        text = (f"Buffer Trace: {fmt_count(len(mon.trace))} / {fmt_count(mon.trace.capacity)} frames · "
                f"IDs únicos: {len(mon.fixed)}")
        if mon.view is not None:
            text += f" · Resultados da busca: {fmt_count(len(buf))}"
        if mon.trace.evicted:
            text += f" · {fmt_count(mon.trace.evicted)} frames antigos rotacionados"
        if drops:
            text += f" · <span style='color:{p.error}'>⚠ {fmt_count(drops)} descartados na fila do Monitor</span>"
        self.status.setText(text)
