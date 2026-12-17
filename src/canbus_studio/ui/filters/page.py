# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Filters — regras de hardware (driver) e software, com escopos Monitor/Logger/Estatísticas."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from canbus_studio.core.exceptions import CanStudioError, ValidationError
from canbus_studio.core.filters import (
    HW_CAPABLE_KINDS,
    FilterKind,
    FilterMode,
    FilterRule,
    FilterSet,
)
from canbus_studio.core.message import CANMessage, parse_can_id
from canbus_studio.services.filter_service import FilterState
from canbus_studio.ui import theme
from canbus_studio.ui.widgets.common import Banner, Card, button, show_error
from canbus_studio.ui.widgets.page import Page


def _hex_spin(maximum: int) -> QSpinBox:
    s = QSpinBox()
    s.setDisplayIntegerBase(16)
    s.setPrefix("0x")
    s.setRange(0, maximum)
    s.setFont(theme.mono_font(10))
    return s


class RuleDialog(QDialog):
    """Editor de uma regra de filtro (todos os tipos do PRD)."""

    def __init__(self, parent: QWidget, rule: FilterRule | None, hardware: bool, dbc_messages: list[str],
                 dbc_nodes: list[str]) -> None:
        super().__init__(parent)
        self.setWindowTitle("Regra de filtro de " + ("hardware" if hardware else "software"))
        self.setMinimumWidth(480)
        self.hardware = hardware
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.kind = QComboBox()
        kinds = [k for k in FilterKind if not hardware or k in HW_CAPABLE_KINDS]
        for k in kinds:
            self.kind.addItem(k.value, k)
        self.mode = QComboBox()
        for m in FilterMode:
            self.mode.addItem(m.value, m)
        if hardware:
            self.mode.setEnabled(False)
            self.mode.setToolTip("Filtros de hardware são sempre de aceitação (whitelist)")
        self.label = QLineEdit()
        self.label.setPlaceholderText("Descrição opcional")
        form.addRow("Tipo", self.kind)
        form.addRow("Modo", self.mode)
        form.addRow("Rótulo", self.label)
        lay.addLayout(form)

        self.stack = QStackedWidget()
        self.pages: dict[FilterKind, QWidget] = {}
        self.fmt = QComboBox()
        self.fmt.addItem("STD + EXT (ambos)", None)
        self.fmt.addItem("Standard (11-bit)", False)
        self.fmt.addItem("Extended (29-bit)", True)

        # ID list
        w = QWidget()
        f = QFormLayout(w)
        self.ids = QLineEdit()
        self.ids.setPlaceholderText("100, 1A0, 7E8  (hexadecimal, separados por vírgula ou espaço)")
        self.ids.setFont(theme.mono_font(10))
        f.addRow("IDs", self.ids)
        self.pages[FilterKind.ID_LIST] = w
        # range
        w = QWidget()
        f = QFormLayout(w)
        self.id_min = _hex_spin(0x1FFFFFFF)
        self.id_max = _hex_spin(0x1FFFFFFF)
        self.id_max.setValue(0x7FF)
        f.addRow("De", self.id_min)
        f.addRow("Até", self.id_max)
        self.pages[FilterKind.ID_RANGE] = w
        # mask
        w = QWidget()
        f = QFormLayout(w)
        self.can_id = _hex_spin(0x1FFFFFFF)
        self.can_mask = _hex_spin(0x1FFFFFFF)
        self.can_mask.setValue(0x7FF)
        f.addRow("ID", self.can_id)
        f.addRow("Mask", self.can_mask)
        f.addRow("", QLabel("Aceita quando (frame_id & mask) == (id & mask)"))
        self.pages[FilterKind.MASK] = w
        # format
        w = QWidget()
        f = QFormLayout(w)
        self.fmt_only = QComboBox()
        self.fmt_only.addItem("Standard (11-bit)", False)
        self.fmt_only.addItem("Extended (29-bit)", True)
        f.addRow("Formato", self.fmt_only)
        self.pages[FilterKind.FORMAT] = w
        # direction
        w = QWidget()
        f = QFormLayout(w)
        self.direction = QComboBox()
        self.direction.addItems(["RX", "TX"])
        f.addRow("Direção", self.direction)
        self.pages[FilterKind.DIRECTION] = w
        # frame type
        w = QWidget()
        f = QHBoxLayout(w)
        self.ft = {t: QCheckBox(lbl) for t, lbl in (("DATA", "Data"), ("RTR", "Remote"), ("ERR", "Error"))}
        for cb in self.ft.values():
            f.addWidget(cb)
        self.ft["DATA"].setChecked(True)
        self.pages[FilterKind.FRAME_TYPE] = w
        # protocol
        w = QWidget()
        f = QFormLayout(w)
        self.protocol = QComboBox()
        self.protocol.addItem("Classical CAN", "CLASSICAL")
        self.protocol.addItem("CAN FD", "FD")
        f.addRow("Protocolo", self.protocol)
        self.pages[FilterKind.PROTOCOL] = w
        # payload
        w = QWidget()
        f = QFormLayout(w)
        self.byte_offset = QSpinBox()
        self.byte_offset.setRange(0, 63)
        self.byte_value = _hex_spin(0xFF)
        self.byte_mask = _hex_spin(0xFF)
        self.byte_mask.setValue(0xFF)
        f.addRow("Byte nº", self.byte_offset)
        f.addRow("Valor", self.byte_value)
        f.addRow("Máscara", self.byte_mask)
        self.pages[FilterKind.PAYLOAD] = w
        # DBC message / node
        for kind, items in ((FilterKind.DBC_MESSAGE, dbc_messages), (FilterKind.DBC_NODE, dbc_nodes)):
            w = QWidget()
            f = QVBoxLayout(w)
            lst = QListWidget()
            lst.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
            lst.addItems(items)
            if not items:
                f.addWidget(QLabel("Nenhum DBC ativo — carregue um DBC no DBC Manager."))
            f.addWidget(lst)
            w.setProperty("list", True)
            setattr(self, "dbc_msgs" if kind is FilterKind.DBC_MESSAGE else "dbc_nodes", lst)
            self.pages[kind] = w
        for k in FilterKind:
            self.stack.addWidget(self.pages[k])
        lay.addWidget(self.stack)
        self.fmt_row = QFormLayout()
        self.fmt_row.addRow("Formato do ID", self.fmt)
        lay.addLayout(self.fmt_row)

        self.error = QLabel("")
        self.error.setStyleSheet(f"color: {theme.current().error};")
        lay.addWidget(self.error)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.kind.currentIndexChanged.connect(self._kind_changed)
        if rule is not None:
            self._load(rule)
        self._kind_changed()
        self.result_rule: FilterRule | None = None

    def _kind_changed(self) -> None:
        k = FilterKind(self.kind.currentData())
        self.stack.setCurrentWidget(self.pages[k])
        self.fmt.setEnabled(k in (FilterKind.ID_LIST, FilterKind.ID_RANGE, FilterKind.MASK))

    def _load(self, r: FilterRule) -> None:
        idx = self.kind.findData(r.kind)
        if idx >= 0:
            self.kind.setCurrentIndex(idx)
        self.mode.setCurrentIndex(self.mode.findData(r.mode))
        self.label.setText(r.label)
        self.ids.setText(", ".join(f"{i:X}" for i in r.ids))
        self.id_min.setValue(r.id_min)
        self.id_max.setValue(r.id_max)
        self.can_id.setValue(r.can_id)
        self.can_mask.setValue(r.can_mask)
        self.fmt.setCurrentIndex(self.fmt.findData(r.extended) if r.kind in
                                 (FilterKind.ID_LIST, FilterKind.ID_RANGE, FilterKind.MASK) else 0)
        self.fmt_only.setCurrentIndex(1 if r.extended else 0)
        self.direction.setCurrentText(r.direction)
        for t, cb in self.ft.items():
            cb.setChecked(t in r.frame_types)
        self.protocol.setCurrentIndex(self.protocol.findData(r.protocol))
        self.byte_offset.setValue(r.byte_offset)
        self.byte_value.setValue(r.byte_value)
        self.byte_mask.setValue(r.byte_mask)
        lst = self.dbc_msgs if r.kind is FilterKind.DBC_MESSAGE else self.dbc_nodes
        for i in range(lst.count()):
            if lst.item(i).text() in r.names:
                lst.item(i).setSelected(True)

    def build(self) -> FilterRule:
        k = FilterKind(self.kind.currentData())
        kw: dict = {"kind": k, "mode": FilterMode.INCLUDE if self.hardware else FilterMode(self.mode.currentData()),
                    "label": self.label.text().strip()}
        if k is FilterKind.ID_LIST:
            parts = [p for p in self.ids.text().replace(";", ",").replace(" ", ",").split(",") if p.strip()]
            if not parts:
                raise ValidationError("Informe ao menos um ID")
            kw["ids"] = [parse_can_id(p) for p in parts]
            kw["extended"] = self.fmt.currentData()
        elif k is FilterKind.ID_RANGE:
            if self.id_min.value() > self.id_max.value():
                raise ValidationError("Início do intervalo maior que o fim")
            kw.update(id_min=self.id_min.value(), id_max=self.id_max.value(), extended=self.fmt.currentData())
        elif k is FilterKind.MASK:
            kw.update(can_id=self.can_id.value(), can_mask=self.can_mask.value(), extended=self.fmt.currentData())
        elif k is FilterKind.FORMAT:
            kw["extended"] = self.fmt_only.currentData()
        elif k is FilterKind.DIRECTION:
            kw["direction"] = self.direction.currentText()
        elif k is FilterKind.FRAME_TYPE:
            kw["frame_types"] = [t for t, cb in self.ft.items() if cb.isChecked()]
            if not kw["frame_types"]:
                raise ValidationError("Selecione ao menos um tipo de frame")
        elif k is FilterKind.PROTOCOL:
            kw["protocol"] = self.protocol.currentData()
        elif k is FilterKind.PAYLOAD:
            kw.update(byte_offset=self.byte_offset.value(), byte_value=self.byte_value.value(),
                      byte_mask=self.byte_mask.value())
        else:
            lst = self.dbc_msgs if k is FilterKind.DBC_MESSAGE else self.dbc_nodes
            kw["names"] = [i.text() for i in lst.selectedItems()]
            if not kw["names"]:
                raise ValidationError("Selecione ao menos um item do DBC")
        rule = FilterRule(**kw)
        if self.hardware:
            rule.to_hw_filter()
        return rule

    def _accept(self) -> None:
        try:
            self.result_rule = self.build()
        except (CanStudioError, ValueError) as exc:
            self.error.setText(exc.message if isinstance(exc, CanStudioError) else str(exc))
            return
        self.accept()


class RuleTable(QTableWidget):
    def __init__(self) -> None:
        super().__init__(0, 4)
        self.setHorizontalHeaderLabels(["Ativa", "Tipo", "Modo", "Condição"])
        self.verticalHeader().setVisible(False)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.setColumnWidth(1, 190)
        self.setColumnWidth(2, 150)

    def set_rules(self, rules: list[FilterRule]) -> None:
        self.blockSignals(True)
        self.setRowCount(len(rules))
        p = theme.current()
        for r, rule in enumerate(rules):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            chk.setCheckState(Qt.CheckState.Checked if rule.enabled else Qt.CheckState.Unchecked)
            self.setItem(r, 0, chk)
            self.setItem(r, 1, QTableWidgetItem(rule.kind.value))
            mode = QTableWidgetItem("Incluir" if rule.mode is FilterMode.INCLUDE else "Excluir")
            mode.setForeground(QColor(p.success if rule.mode is FilterMode.INCLUDE else p.error))
            self.setItem(r, 2, mode)
            desc = rule.describe() + (f"   — {rule.label}" if rule.label else "")
            self.setItem(r, 3, QTableWidgetItem(desc))
        self.blockSignals(False)

    def selected_row(self) -> int:
        rows = sorted({i.row() for i in self.selectedIndexes()})
        return rows[0] if rows else -1


class FiltersPage(Page):
    title = "Filtros"
    subtitle = "Hardware (no driver, quando suportado) e software (Monitor, Logger e Estatísticas)"
    icon_name = "mdi6.filter-outline"

    def __init__(self, app, bridge, window) -> None:
        super().__init__(app, bridge, window)
        self.state = app.filters.state.model_copy(deep=True)
        self.banner = Banner()
        self.root.addWidget(self.banner)
        self.summary = QLabel("")
        self.summary.setStyleSheet("font-weight: 600;")
        self.root.addWidget(self.summary)

        cols = QHBoxLayout()
        # Software
        sw = Card("Filtros de software")
        sw.body.addWidget(QLabel("Mesmo tipo de regra combina com OU; tipos diferentes com E. Exclusões vencem."))
        self.sw_table = RuleTable()
        sw.body.addWidget(self.sw_table, 1)
        sb = QHBoxLayout()
        self.sw_add = button("Adicionar", "mdi6.plus")
        self.sw_edit = button("Editar", "mdi6.pencil-outline")
        self.sw_del = button("Remover", "mdi6.delete-outline")
        for b in (self.sw_add, self.sw_edit, self.sw_del):
            sb.addWidget(b)
        sb.addStretch(1)
        sw.body.addLayout(sb)
        scope = QHBoxLayout()
        scope.addWidget(QLabel("Aplicar em:"))
        self.to_monitor = QCheckBox("Monitor")
        self.to_logger = QCheckBox("Logger (gravação)")
        self.to_stats = QCheckBox("Estatísticas")
        for cb in (self.to_monitor, self.to_logger, self.to_stats):
            scope.addWidget(cb)
        scope.addStretch(1)
        sw.body.addLayout(scope)
        cols.addWidget(sw, 3)

        # Hardware
        hw = Card("Filtros de hardware")
        self.hw_info = QLabel("")
        self.hw_info.setWordWrap(True)
        self.hw_info.setObjectName("Muted")
        hw.body.addWidget(self.hw_info)
        self.hw_table = RuleTable()
        hw.body.addWidget(self.hw_table, 1)
        hb = QHBoxLayout()
        self.hw_add = button("Adicionar", "mdi6.plus")
        self.hw_edit = button("Editar", "mdi6.pencil-outline")
        self.hw_del = button("Remover", "mdi6.delete-outline")
        for b in (self.hw_add, self.hw_edit, self.hw_del):
            hb.addWidget(b)
        hb.addStretch(1)
        hw.body.addLayout(hb)
        cols.addWidget(hw, 2)
        self.root.addLayout(cols, 1)

        actions = QHBoxLayout()
        self.btn_clear = button("Limpar todos", "mdi6.filter-remove-outline")
        self.btn_revert = button("Descartar alterações", "mdi6.undo")
        self.btn_apply = button("Aplicar filtros", "mdi6.check", "primary")
        actions.addWidget(self.btn_clear)
        actions.addStretch(1)
        actions.addWidget(self.btn_revert)
        actions.addWidget(self.btn_apply)
        self.root.addLayout(actions)

        self.sw_add.clicked.connect(lambda: self._edit_rule(False, -1))
        self.sw_edit.clicked.connect(lambda: self._edit_rule(False, self.sw_table.selected_row()))
        self.sw_del.clicked.connect(lambda: self._delete_rule(False))
        self.hw_add.clicked.connect(lambda: self._edit_rule(True, -1))
        self.hw_edit.clicked.connect(lambda: self._edit_rule(True, self.hw_table.selected_row()))
        self.hw_del.clicked.connect(lambda: self._delete_rule(True))
        self.sw_table.doubleClicked.connect(lambda i: self._edit_rule(False, i.row()))
        self.hw_table.doubleClicked.connect(lambda i: self._edit_rule(True, i.row()))
        self.sw_table.itemChanged.connect(lambda it: self._toggle(False, it))
        self.hw_table.itemChanged.connect(lambda it: self._toggle(True, it))
        for cb in (self.to_monitor, self.to_logger, self.to_stats):
            cb.toggled.connect(self._scope_changed)
        self.btn_apply.clicked.connect(self.apply)
        self.btn_revert.clicked.connect(self._revert)
        self.btn_clear.clicked.connect(self._clear)
        bridge.connection_changed.connect(lambda _e: self._update_hw_info())
        self._render()

    # ------------------------------------------------------------------ estado
    def _render(self) -> None:
        self.sw_table.set_rules(self.state.software.rules)
        self.hw_table.set_rules(self.state.hardware)
        for cb, v in ((self.to_monitor, self.state.apply_to_monitor), (self.to_logger, self.state.apply_to_logger),
                      (self.to_stats, self.state.apply_to_statistics)):
            cb.blockSignals(True)
            cb.setChecked(v)
            cb.blockSignals(False)
        self._update_hw_info()
        self._dirty_check()

    def _dirty_check(self) -> None:
        dirty = self.state.model_dump() != self.app.filters.state.model_dump()
        self.btn_apply.setEnabled(dirty)
        self.btn_revert.setEnabled(dirty)
        self.summary.setText("Ativo: " + self.app.filters.summary() + ("   (alterações não aplicadas)" if dirty
                                                                       else ""))
        if self.state.apply_to_logger and self.state.software.is_active:
            self.banner.set("Atenção: com filtros aplicados ao Logger, a gravação NÃO conterá todo o tráfego do "
                            "barramento.", "warn")
        else:
            self.banner.set("")

    def _update_hw_info(self) -> None:
        c = self.app.connection
        if not c.is_connected:
            self.hw_info.setText("Os filtros de hardware são aplicados ao driver na conexão (ID/lista e ID+máscara). "
                                 "Frames descartados pelo hardware não chegam a nenhum módulo.")
            return
        caps = c.capabilities
        state = getattr(caps, "hardware_filtering", None) if caps else None
        label = state.label if state is not None else "Desconhecido"
        self.hw_info.setText(f"Adaptador atual: {c.description()} — filtros de hardware: <b>{label}</b>. "
                             "Quando não suportado, o python-can aplica a filtragem em software no driver.")

    def _edit_rule(self, hardware: bool, row: int) -> None:
        rules = self.state.hardware if hardware else self.state.software.rules
        if row >= len(rules):
            return
        rule = rules[row] if row >= 0 else None
        mgr = self.app.dbc.manager
        dlg = RuleDialog(self, rule, hardware, sorted(mgr.message_names()), sorted(mgr.node_names()))
        if dlg.exec() != QDialog.DialogCode.Accepted or dlg.result_rule is None:
            return
        new = dlg.result_rule
        if rule is not None:
            new.enabled = rule.enabled
            rules[row] = new
        else:
            rules.append(new)
        self._render()

    def _delete_rule(self, hardware: bool) -> None:
        table = self.hw_table if hardware else self.sw_table
        rules = self.state.hardware if hardware else self.state.software.rules
        row = table.selected_row()
        if 0 <= row < len(rules):
            rules.pop(row)
            self._render()

    def _toggle(self, hardware: bool, item: QTableWidgetItem) -> None:
        if item.column() != 0:
            return
        rules = self.state.hardware if hardware else self.state.software.rules
        if item.row() < len(rules):
            rules[item.row()].enabled = item.checkState() == Qt.CheckState.Checked
            self._dirty_check()

    def _scope_changed(self) -> None:
        self.state.apply_to_monitor = self.to_monitor.isChecked()
        self.state.apply_to_logger = self.to_logger.isChecked()
        self.state.apply_to_statistics = self.to_stats.isChecked()
        self._dirty_check()

    def apply(self) -> None:
        try:
            self.app.filters.set_state(self.state.model_copy(deep=True))
        except (CanStudioError, ValueError) as exc:
            show_error(self, exc if isinstance(exc, CanStudioError) else ValidationError(str(exc)),
                       "Filtros inválidos")
            return
        self.window.show_message("Filtros aplicados: " + self.app.filters.summary())
        self._dirty_check()

    def _revert(self) -> None:
        self.state = self.app.filters.state.model_copy(deep=True)
        self._render()

    def _clear(self) -> None:
        self.state = FilterState(apply_to_monitor=self.state.apply_to_monitor,
                                 apply_to_logger=self.state.apply_to_logger,
                                 apply_to_statistics=self.state.apply_to_statistics)
        self._render()
        self.apply()

    # ------------------------------------------------------------------ atalhos
    def quick_include(self, m: CANMessage) -> None:
        """Atalho do Monitor: exibe somente o ID selecionado (substitui regras de ID existentes)."""
        rules = [r for r in self.state.software.rules if r.kind is not FilterKind.ID_LIST]
        rules.append(FilterRule(kind=FilterKind.ID_LIST, ids=[m.arbitration_id], extended=m.is_extended_id,
                                label="via Monitor"))
        self.state.software = FilterSet(rules=rules)
        self.state.apply_to_monitor = True
        self._render()
        self.apply()

    def on_show(self) -> None:
        if not self.btn_apply.isEnabled():
            self.state = self.app.filters.state.model_copy(deep=True)
            self._render()

