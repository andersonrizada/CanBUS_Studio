# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Scripting — editor Python com realce, exemplos, execução isolada e console."""

from __future__ import annotations

import keyword
import re
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QRect, QRegularExpression, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QKeySequence,
    QPainter,
    QShortcut,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QSpinBox,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from canbus_studio.core.exceptions import CanStudioError
from canbus_studio.scripting.engine import ScriptState
from canbus_studio.ui import theme
from canbus_studio.ui.widgets.common import Banner, Card, ask, button, icon, show_error
from canbus_studio.ui.widgets.page import Page

NEW_SCRIPT = '''"""Novo script CANBUS Studio.

API disponível: objeto global `canbus` (veja a aba "Referência da API").
"""

canbus.log("Olá do CANBUS Studio!", "conectado:", canbus.connected)

for i in range(10):
    canbus.send(0x123, [i, 0x11, 0x22, 0x33])
    canbus.sleep(0.1)

msg = canbus.wait_for(0x100, timeout=2.0)
if msg is not None:
    canbus.log("Recebido:", msg.hex_data(), canbus.decode(msg))
'''

API_REFERENCE = """canbus — API controlada para scripts

Barramento
  canbus.connected / canbus.is_fd / canbus.time()
  canbus.send(can_id, data, extended=None, fd=None, brs=None)
  canbus.send_dbc("Mensagem", {"Sinal": valor})      # codifica via DBC e envia
  canbus.encode("Mensagem", {...}) -> CANMessage
  canbus.decode(msg) -> dict de sinais
  canbus.receive(timeout=1.0) -> CANMessage | None
  canbus.wait_for(0x100 | "EngineData", timeout=1.0)
  job = canbus.periodic(can_id, data, period_ms)   /  canbus.stop_periodic(job)

ISO-TP
  tp = canbus.isotp(tx_id=0x7E0, rx_id=0x7E8, **params)
  tp.send(b"\\x22\\xF1\\x90");  resp = tp.recv(timeout=1.0);  tp.close()

UDS
  canbus.uds.connect("Simulador (0x7E0/0x7E8)")
  canbus.uds.change_session(0x03)
  canbus.uds.read_did(0xF190) -> texto     | read_did_raw(did) -> bytes
  canbus.uds.unlock(0x01) -> bool
  canbus.uds.read_dtcs(mask=0xFF) -> lista de DtcRecord
  canbus.uds.raw("22 F1 90")
  Operações críticas exigem confirm=True:
    write_did, clear_dtcs, ecu_reset, routine, raw (0x11/0x14/0x2E/0x31)

Utilidades
  canbus.log(*args)  /  print(...)  →  console
  canbus.sleep(s)    (interrompível pelo botão Parar)

Os scripts rodam em uma thread isolada. Parar interrompe o script e cancela
as transmissões periódicas que ele criou.
"""


class PythonHighlighter(QSyntaxHighlighter):
    def __init__(self, doc) -> None:
        super().__init__(doc)
        p = theme.current()
        dark = p.name == "dark"

        def fmt(color: str, bold: bool = False, italic: bool = False) -> QTextCharFormat:
            f = QTextCharFormat()
            f.setForeground(QColor(color))
            if bold:
                f.setFontWeight(QFont.Weight.Bold)
            f.setFontItalic(italic)
            return f

        kw = fmt("#C678DD" if dark else "#7C3AED", bold=True)
        builtin = fmt("#61AFEF" if dark else "#1D4ED8")
        self.string = fmt("#98C379" if dark else "#15803D")
        self.comment = fmt("#7F8C98" if dark else "#6B7280", italic=True)
        number = fmt("#D19A66" if dark else "#B45309")
        api = fmt(p.cyan, bold=True)
        deco = fmt("#E5C07B" if dark else "#A16207")
        self.rules: list[tuple[QRegularExpression, QTextCharFormat]] = []
        self.rules.append((QRegularExpression(r"\b(" + "|".join(keyword.kwlist) + r")\b"), kw))
        self.rules.append((QRegularExpression(r"\b(print|len|range|int|float|str|bytes|list|dict|set|tuple|hex|"
                                              r"enumerate|zip|min|max|sum|abs|round|isinstance|sorted)\b"), builtin))
        self.rules.append((QRegularExpression(r"\bcanbus\b"), api))
        self.rules.append((QRegularExpression(r"\b(0[xX][0-9A-Fa-f]+|\d+\.?\d*([eE][-+]?\d+)?)\b"), number))
        self.rules.append((QRegularExpression(r"@\w+"), deco))
        self.str_re = QRegularExpression(r"[rbfRBF]{0,2}(\"[^\"\\\n]*(\\.[^\"\\\n]*)*\"|'[^'\\\n]*(\\.[^'\\\n]*)*')")
        self.comment_re = QRegularExpression(r"#[^\n]*")
        self.tri = [QRegularExpression('"""'), QRegularExpression("'''")]

    def highlightBlock(self, text: str) -> None:  # noqa: N802
        for rx, f in self.rules:
            it = rx.globalMatch(text)
            while it.hasNext():
                m = it.next()
                self.setFormat(m.capturedStart(), m.capturedLength(), f)
        it = self.str_re.globalMatch(text)
        string_spans = []
        while it.hasNext():
            m = it.next()
            self.setFormat(m.capturedStart(), m.capturedLength(), self.string)
            string_spans.append((m.capturedStart(), m.capturedEnd()))
        it = self.comment_re.globalMatch(text)
        while it.hasNext():
            m = it.next()
            s = m.capturedStart()
            if not any(a <= s < b for a, b in string_spans):
                self.setFormat(s, len(text) - s, self.comment)
                break
        # docstrings / strings de múltiplas linhas
        self.setCurrentBlockState(0)
        for state, rx in enumerate(self.tri, start=1):
            if self._multiline(text, rx, state):
                return

    def _multiline(self, text: str, rx: QRegularExpression, state: int) -> bool:
        start = 0
        add = 0
        if self.previousBlockState() != state:
            m = rx.match(text)
            start = m.capturedStart()
            add = m.capturedLength()
        while start >= 0:
            m = rx.match(text, start + add)
            end = m.capturedStart()
            if end >= 0:
                length = end - start + add + m.capturedLength()
                self.setCurrentBlockState(0)
            else:
                self.setCurrentBlockState(state)
                length = len(text) - start
            self.setFormat(start, length, self.string)
            nxt = rx.match(text, start + length)
            start = nxt.capturedStart()
            add = nxt.capturedLength()
        return self.currentBlockState() == state


class _LineArea(QWidget):
    def __init__(self, editor: CodeEditor) -> None:
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.editor.line_area_width(), 0)

    def paintEvent(self, event) -> None:  # noqa: N802
        self.editor.paint_line_numbers(event)


class CodeEditor(QPlainTextEdit):
    def __init__(self) -> None:
        super().__init__()
        self.setFont(theme.mono_font(10))
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 4)
        self.area = _LineArea(self)
        self.blockCountChanged.connect(lambda _n: self.setViewportMargins(self.line_area_width(), 0, 0, 0))
        self.updateRequest.connect(self._update_area)
        self.cursorPositionChanged.connect(self._highlight_line)
        self.setViewportMargins(self.line_area_width(), 0, 0, 0)
        self.highlighter = PythonHighlighter(self.document())
        self._highlight_line()

    def line_area_width(self) -> int:
        digits = max(3, len(str(self.blockCount())))
        return 12 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_area(self, rect, dy) -> None:
        if dy:
            self.area.scroll(0, dy)
        else:
            self.area.update(0, rect.y(), self.area.width(), rect.height())

    def resizeEvent(self, e) -> None:  # noqa: N802
        super().resizeEvent(e)
        cr = self.contentsRect()
        self.area.setGeometry(QRect(cr.left(), cr.top(), self.line_area_width(), cr.height()))

    def paint_line_numbers(self, event) -> None:
        p = theme.current()
        qp = QPainter(self.area)
        qp.fillRect(event.rect(), QColor(p.panel_alt))
        block = self.firstVisibleBlock()
        num = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        cur = self.textCursor().blockNumber()
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                qp.setPen(QColor(p.text if num == cur else p.text_muted))
                qp.drawText(0, top, self.area.width() - 6, self.fontMetrics().height(),
                            int(Qt.AlignmentFlag.AlignRight), str(num + 1))
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            num += 1
        qp.end()

    def _highlight_line(self) -> None:
        sel = QTextEdit.ExtraSelection()
        c = QColor(theme.current().panel_alt)
        sel.format.setBackground(c)
        sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        sel.cursor = self.textCursor()
        sel.cursor.clearSelection()
        self.setExtraSelections([sel])

    def keyPressEvent(self, e) -> None:  # noqa: N802
        if e.key() == Qt.Key.Key_Tab and not e.modifiers():
            self.insertPlainText("    ")
            return
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not e.modifiers():
            line = self.textCursor().block().text()
            indent = re.match(r"\s*", line).group(0)
            if line.rstrip().endswith(":"):
                indent += "    "
            super().keyPressEvent(e)
            self.insertPlainText(indent)
            return
        super().keyPressEvent(e)

    def goto_line(self, line: int) -> None:
        block = self.document().findBlockByNumber(max(0, line - 1))
        cur = QTextCursor(block)
        self.setTextCursor(cur)
        self.centerCursor()
        self.setFocus()


class ScriptingPage(Page):
    title = "Scripting"
    subtitle = "Automação em Python com a API controlada 'canbus' — execução isolada e interrompível"
    icon_name = "mdi6.language-python"
    refresh_divider = 2

    def __init__(self, app, bridge, window) -> None:
        super().__init__(app, bridge, window)
        self.svc = app.scripting
        self.path: Path | None = None
        self._dirty = False
        self._seen_lines = -1
        self._last_run = None

        self.banner = Banner("Scripts têm acesso ao barramento conectado e podem transmitir frames e executar "
                             "diagnósticos. Execute apenas scripts confiáveis.", "warn")
        self.root.addWidget(self.banner)

        split = QSplitter(Qt.Orientation.Horizontal)
        left = Card("Scripts")
        self.files = QListWidget()
        left.body.addWidget(self.files, 1)
        fb = QHBoxLayout()
        self.btn_new = button("", "mdi6.file-plus-outline", tooltip="Novo script (Ctrl+N)")
        self.btn_open = button("", "mdi6.folder-open-outline", tooltip="Abrir script…")
        self.btn_save = button("", "mdi6.content-save-outline", tooltip="Salvar (Ctrl+S)")
        self.btn_save_as = button("", "mdi6.content-save-edit-outline", tooltip="Salvar como…")
        self.btn_folder = button("", "mdi6.folder-outline", tooltip="Abrir pasta de scripts")
        for b in (self.btn_new, self.btn_open, self.btn_save, self.btn_save_as, self.btn_folder):
            fb.addWidget(b)
        fb.addStretch(1)
        left.body.addLayout(fb)
        split.addWidget(left)

        center = QWidget()
        cl = QVBoxLayout(center)
        cl.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.btn_run = button("Executar", "mdi6.play", "primary", "Executa o script (F5)")
        self.btn_stop = button("Parar", "mdi6.stop", "danger", "Interrompe o script (Shift+F5)")
        self.timeout = QSpinBox()
        self.timeout.setRange(0, 24 * 3600)
        self.timeout.setSuffix(" s")
        self.timeout.setSpecialValueText("sem limite")
        self.timeout.setToolTip("Tempo máximo de execução")
        self.file_lbl = QLabel("")
        self.file_lbl.setObjectName("Muted")
        self.state_lbl = QLabel("Parado")
        self.state_lbl.setStyleSheet("font-weight: 600;")
        bar.addWidget(self.btn_run)
        bar.addWidget(self.btn_stop)
        bar.addWidget(QLabel("Timeout"))
        bar.addWidget(self.timeout)
        bar.addSpacing(10)
        bar.addWidget(self.file_lbl, 1)
        bar.addWidget(self.state_lbl)
        cl.addLayout(bar)
        vsplit = QSplitter(Qt.Orientation.Vertical)
        self.editor = CodeEditor()
        vsplit.addWidget(self.editor)
        cons = QWidget()
        consl = QVBoxLayout(cons)
        consl.setContentsMargins(0, 0, 0, 0)
        ch = QHBoxLayout()
        ch.addWidget(QLabel("Console"))
        ch.addStretch(1)
        self.btn_clear_console = button("Limpar", "mdi6.broom")
        ch.addWidget(self.btn_clear_console)
        consl.addLayout(ch)
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setFont(theme.mono_font(9))
        self.console.setMaximumBlockCount(20_000)
        consl.addWidget(self.console, 1)
        vsplit.addWidget(cons)
        vsplit.setSizes([520, 220])
        cl.addWidget(vsplit, 1)
        split.addWidget(center)

        ref = Card("Referência da API")
        txt = QPlainTextEdit(API_REFERENCE)
        txt.setReadOnly(True)
        txt.setFont(theme.mono_font(9))
        txt.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        ref.body.addWidget(txt, 1)
        split.addWidget(ref)
        split.setSizes([230, 800, 360])
        self.root.addWidget(split, 1)

        self.btn_new.clicked.connect(self._new)
        self.btn_open.clicked.connect(self._open_dialog)
        self.btn_save.clicked.connect(self.save)
        self.btn_save_as.clicked.connect(lambda: self.save(as_new=True))
        self.btn_folder.clicked.connect(self._open_folder)
        self.btn_run.clicked.connect(self.run)
        self.btn_stop.clicked.connect(self.svc.stop)
        self.btn_clear_console.clicked.connect(self.console.clear)
        self.files.itemActivated.connect(self._file_activated)
        self.editor.textChanged.connect(self._on_edit)
        for seq, slot in (("F5", self.run), ("Shift+F5", self.svc.stop), ("Ctrl+S", self.save),
                          ("Ctrl+N", self._new)):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(slot)
        bridge.module_status.connect(lambda ev: ev.module == "script" and self.refresh())
        self._load_files()
        self.editor.setPlainText(NEW_SCRIPT)
        self._dirty = False
        self._update_title()

    # ------------------------------------------------------------------ arquivos
    def _load_files(self) -> None:
        self.files.clear()
        root = self.svc.scripts_dir
        root.mkdir(parents=True, exist_ok=True)
        for p in sorted(root.rglob("*.py")):
            rel = p.relative_to(root)
            it = QListWidgetItem(icon("mdi6.language-python"), str(rel))
            it.setData(Qt.ItemDataRole.UserRole, str(p))
            it.setToolTip(str(p))
            self.files.addItem(it)

    def _confirm_discard(self) -> bool:
        return not self._dirty or ask(self, "Há alterações não salvas no script atual. Descartá-las?")

    def _file_activated(self, item: QListWidgetItem) -> None:
        self.load(Path(item.data(Qt.ItemDataRole.UserRole)))

    def load(self, path: Path) -> None:
        if not self._confirm_discard():
            return
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            show_error(self, CanStudioError(f"Não foi possível abrir {path.name}", details=str(exc)))
            return
        self.editor.setPlainText(text)
        self.path = path
        self._dirty = False
        self._update_title()

    def _new(self) -> None:
        if not self._confirm_discard():
            return
        self.editor.setPlainText(NEW_SCRIPT)
        self.path = None
        self._dirty = False
        self._update_title()

    def _open_dialog(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Abrir script", str(self.svc.scripts_dir), "Python (*.py)")
        if p:
            self.load(Path(p))

    def save(self, as_new: bool = False) -> bool:
        path = self.path
        if path is None or as_new:
            p, _ = QFileDialog.getSaveFileName(self, "Salvar script", str(self.svc.scripts_dir / "meu_script.py"),
                                               "Python (*.py)")
            if not p:
                return False
            path = Path(p)
        try:
            path.write_text(self.editor.toPlainText(), encoding="utf-8")
        except OSError as exc:
            show_error(self, CanStudioError(f"Não foi possível salvar {path.name}", details=str(exc)))
            return False
        self.path = path
        self._dirty = False
        self._update_title()
        self._load_files()
        self.window.show_message(f"Script salvo: {path}")
        return True

    def _open_folder(self) -> None:
        import os
        os.startfile(str(self.svc.scripts_dir))  # noqa: S606

    def _on_edit(self) -> None:
        if not self._dirty:
            self._dirty = True
            self._update_title()

    def _update_title(self) -> None:
        name = str(self.path) if self.path else "(script não salvo)"
        self.file_lbl.setText(name + (" •" if self._dirty else ""))

    # ------------------------------------------------------------------ execução
    def run(self) -> None:
        if self.svc.running:
            return
        name = self.path.name if self.path else "<editor>"
        self.console.clear()
        self._seen_lines = -1
        try:
            self._last_run = self.svc.start(self.editor.toPlainText(), name, self.timeout.value() or None)
        except CanStudioError as exc:
            show_error(self, exc, "Script")
            self._show_error_line(exc.details or exc.message)
            return
        self.refresh()

    def _show_error_line(self, text: str) -> None:
        m = re.search(r'line (\d+)', text or "")
        if m:
            self.editor.goto_line(int(m.group(1)))

    def refresh(self) -> None:
        run = self.svc.run
        p = theme.current()
        running = self.svc.running
        self.btn_run.setEnabled(not running)
        self.btn_stop.setEnabled(running)
        if run is None:
            return
        color = {ScriptState.RUNNING: p.success, ScriptState.FAILED: p.error,
                 ScriptState.CANCELLED: p.warning}.get(run.state, p.text_muted)
        dur = ""
        if run.started_at:
            end = run.ended_at or datetime.now().timestamp()
            dur = f" · {end - run.started_at:.1f} s"
        self.state_lbl.setText(f"{run.state.value}{dur}")
        self.state_lbl.setStyleSheet(f"font-weight: 600; color: {color};")
        if run.line_count != self._seen_lines:
            lines = list(run.console)
            new = run.line_count - max(0, self._seen_lines)
            self._seen_lines = run.line_count
            if new > len(lines) or new <= 0:
                self.console.clear()
                new = len(lines)
            cursor = self.console.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End)
            for ln in lines[-new:]:
                ts = datetime.fromtimestamp(ln.timestamp).strftime("%H:%M:%S.%f")[:-3]
                col = {"err": p.error, "sys": p.cyan}.get(ln.stream, p.text)
                fmt = QTextCharFormat()
                fmt.setForeground(QColor(col))
                cursor.insertText(f"[{ts}] {ln.text.rstrip()}\n", fmt)
            self.console.setTextCursor(cursor)
            self.console.ensureCursorVisible()
        if run.state is ScriptState.FAILED and run is not None and run.error and self._last_run is run:
            self._show_error_line(run.error)
            self._last_run = None
