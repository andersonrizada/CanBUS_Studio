# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Componentes reutilizáveis: cartões, cabeçalhos, banners, métricas, campos hex e diálogos."""

from __future__ import annotations

import logging
from collections.abc import Iterable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from canbus_studio.core.exceptions import CanStudioError, ValidationError
from canbus_studio.core.message import parse_can_id, parse_hex_payload
from canbus_studio.ui import theme

log = logging.getLogger(__name__)

_icon_cache: dict[tuple[str, str], QIcon] = {}


def icon(name: str, color: str | None = None) -> QIcon:
    """Ícone vetorial QtAwesome (com fallback silencioso se o nome não existir)."""
    c = color or theme.current().text_muted
    key = (name, c)
    if key not in _icon_cache:
        try:
            import qtawesome as qta

            _icon_cache[key] = qta.icon(name, color=c)
        except Exception:
            _icon_cache[key] = QIcon()
    return _icon_cache[key]


def clear_icon_cache() -> None:
    _icon_cache.clear()


def set_kind(button: QPushButton, kind: str) -> QPushButton:
    button.setProperty("kind", kind)
    button.style().unpolish(button)
    button.style().polish(button)
    return button


def button(text: str, icon_name: str | None = None, kind: str | None = None, tooltip: str = "") -> QPushButton:
    b = QPushButton(text)
    if icon_name:
        b.setIcon(icon(icon_name, "#FFFFFF" if kind in ("primary", "danger") else None))
    if kind:
        set_kind(b, kind)
    if tooltip:
        b.setToolTip(tooltip)
    return b


class Card(QFrame):
    def __init__(self, title: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(14, 12, 14, 12)
        self.body.setSpacing(8)
        if title:
            t = QLabel(title)
            t.setObjectName("Muted")
            t.setStyleSheet("font-weight: 600; text-transform: uppercase; letter-spacing: 0.5px;")
            self.body.addWidget(t)


class PageHeader(QWidget):
    def __init__(self, title: str, subtitle: str = "", icon_name: str | None = None) -> None:
        super().__init__()
        self.setObjectName("PageHeader")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 4)
        if icon_name:
            ic = QLabel()
            ic.setPixmap(icon(icon_name, theme.current().accent).pixmap(28, 28))
            ic.setStyleSheet("background: transparent;")
            lay.addWidget(ic)
        col = QVBoxLayout()
        col.setSpacing(0)
        t = QLabel(title)
        t.setObjectName("PageTitle")
        col.addWidget(t)
        if subtitle:
            s = QLabel(subtitle)
            s.setObjectName("PageSubtitle")
            col.addWidget(s)
        lay.addLayout(col)
        lay.addStretch(1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(6)
        lay.addLayout(self.actions)


class Banner(QFrame):
    def __init__(self, text: str = "", level: str = "info") -> None:
        super().__init__()
        self.setObjectName("Banner")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        self.icon = QLabel()
        self.label = QLabel(text)
        self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.icon)
        lay.addWidget(self.label, 1)
        self.set(text, level)

    def set(self, text: str, level: str = "info") -> None:
        self.label.setText(text)
        self.setProperty("level", level)
        p = theme.current()
        name, color = {"info": ("mdi6.information-outline", p.accent),
                       "warn": ("mdi6.alert-outline", p.warning),
                       "error": ("mdi6.alert-octagon-outline", p.error)}.get(level, ("mdi6.information-outline", p.accent))
        self.icon.setPixmap(icon(name, color).pixmap(18, 18))
        self.style().unpolish(self)
        self.style().polish(self)
        self.setVisible(bool(text))


class MetricTile(QFrame):
    def __init__(self, label: str, value: str = "—", icon_name: str | None = None) -> None:
        super().__init__()
        self.setObjectName("Card")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(2)
        top = QHBoxLayout()
        lbl = QLabel(label)
        lbl.setObjectName("MetricLabel")
        top.addWidget(lbl)
        top.addStretch(1)
        if icon_name:
            ic = QLabel()
            ic.setStyleSheet("background: transparent;")
            ic.setPixmap(icon(icon_name, theme.current().cyan).pixmap(16, 16))
            top.addWidget(ic)
        lay.addLayout(top)
        self.value = QLabel(value)
        self.value.setObjectName("MetricValue")
        lay.addWidget(self.value)
        self.sub = QLabel("")
        self.sub.setObjectName("MetricLabel")
        lay.addWidget(self.sub)

    def set(self, value: str, sub: str = "", color: str | None = None) -> None:
        self.value.setText(value)
        self.sub.setText(sub)
        self.value.setStyleSheet(f"color: {color};" if color else "")


class StatusDot(QLabel):
    def __init__(self, color: str = "#3B4D61", size: int = 10) -> None:
        super().__init__()
        self._size = size
        self.setFixedSize(size, size)
        self.set_color(color)

    def set_color(self, color: str) -> None:
        r = self._size // 2
        self.setStyleSheet(f"background: {color}; border-radius: {r}px;")


class Badge(QLabel):
    def __init__(self, text: str = "", color: str = "#2E6FF2") -> None:
        super().__init__(text)
        self.set(text, color)

    def set(self, text: str, color: str) -> None:
        self.setText(text)
        self.setStyleSheet(f"background: {color}; color: white; border-radius: 4px; padding: 1px 6px;"
                           "font-weight: 600; font-size: 8.5pt;")
        self.setVisible(bool(text))


class _ValidatingEdit(QLineEdit):
    validity_changed = Signal(bool)

    def __init__(self, placeholder: str = "") -> None:
        super().__init__()
        self.setPlaceholderText(placeholder)
        self.setFont(theme.mono_font(10))
        self.textChanged.connect(self._check)
        self.error = ""

    def _parse(self, text: str):  # pragma: no cover - sobrescrito
        raise NotImplementedError

    def _check(self) -> None:
        try:
            self._parse(self.text())
            self.error = ""
            ok = True
        except (ValidationError, ValueError) as exc:
            self.error = str(exc)
            ok = False
        self.setProperty("invalid", not ok)
        self.setToolTip(self.error)
        self.style().unpolish(self)
        self.style().polish(self)
        self.validity_changed.emit(ok)

    @property
    def valid(self) -> bool:
        try:
            self._parse(self.text())
            return True
        except (ValidationError, ValueError):
            return False


class HexLineEdit(_ValidatingEdit):
    """Payload hexadecimal livre (``01 02 0A``)."""

    def __init__(self, placeholder: str = "00 11 22 33") -> None:
        super().__init__(placeholder)

    def _parse(self, text: str) -> bytes:
        return parse_hex_payload(text)

    def value(self) -> bytes:
        return parse_hex_payload(self.text())


class CanIdEdit(_ValidatingEdit):
    def __init__(self, placeholder: str = "7DF") -> None:
        super().__init__(placeholder)
        self.setMaximumWidth(140)

    def _parse(self, text: str) -> int:
        if not text.strip():
            raise ValidationError("ID vazio")
        return parse_can_id(text)

    def value(self) -> int:
        return parse_can_id(self.text())

    def set_value(self, v: int, extended: bool = False) -> None:
        self.setText(f"{v:08X}" if extended else f"{v:03X}")


# ----------------------------------------------------------------------------- diálogos
class ErrorDialog(QDialog):
    def __init__(self, parent: QWidget | None, title: str, message: str, hint: str = "", details: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        head = QHBoxLayout()
        ic = QLabel()
        ic.setPixmap(icon("mdi6.alert-circle-outline", theme.current().error).pixmap(32, 32))
        head.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
        txt = QLabel(f"<b>{message}</b>" + (f"<br><br>{hint}" if hint else ""))
        txt.setWordWrap(True)
        txt.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        head.addWidget(txt, 1)
        lay.addLayout(head)
        if details:
            toggle = QPushButton("Detalhes técnicos ▸")
            toggle.setCheckable(True)
            box = QPlainTextEdit(details)
            box.setReadOnly(True)
            box.setFont(theme.mono_font(9))
            box.setVisible(False)
            box.setMinimumHeight(140)
            toggle.toggled.connect(box.setVisible)
            toggle.toggled.connect(lambda on: toggle.setText("Detalhes técnicos ▾" if on else "Detalhes técnicos ▸"))
            lay.addWidget(toggle, 0, Qt.AlignmentFlag.AlignLeft)
            lay.addWidget(box)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        bb.accepted.connect(self.accept)
        lay.addWidget(bb)


def show_error(parent: QWidget | None, exc: BaseException | str, title: str = "CANBUS Studio") -> None:
    if isinstance(exc, CanStudioError):
        ErrorDialog(parent, title, exc.message, exc.hint, exc.details).exec()
    elif isinstance(exc, str):
        ErrorDialog(parent, title, exc).exec()
    else:
        log.error("Erro exibido ao usuário: %r", exc)
        ErrorDialog(parent, title, str(exc) or type(exc).__name__, details=f"{type(exc).__name__}: {exc}").exec()


def info(parent: QWidget | None, text: str, title: str = "CANBUS Studio") -> None:
    QMessageBox.information(parent, title, text)


def ask(parent: QWidget | None, text: str, title: str = "Confirmar") -> bool:
    return QMessageBox.question(parent, title, text) == QMessageBox.StandardButton.Yes


class DangerConfirmDialog(QDialog):
    """Confirmação explícita para operações críticas (RNF-005): exige marcar 'Entendo os riscos'."""

    def __init__(self, parent: QWidget | None, title: str, message: str, items: Iterable[str] = (),
                 confirm_text: str = "Confirmar") -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(520)
        p = theme.current()
        lay = QVBoxLayout(self)
        head = QHBoxLayout()
        ic = QLabel()
        ic.setPixmap(icon("mdi6.alert-octagon", p.error).pixmap(40, 40))
        head.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
        txt = QLabel(f"<span style='color:{p.error}; font-size:12pt; font-weight:700'>{title}</span><br><br>{message}")
        txt.setWordWrap(True)
        head.addWidget(txt, 1)
        lay.addLayout(head)
        items = list(items)
        if items:
            lst = QListWidget()
            lst.addItems(items)
            lst.setFont(theme.mono_font(9))
            lst.setMaximumHeight(160)
            lay.addWidget(lst)
        self.check = QCheckBox("Entendo os riscos e desejo prosseguir")
        lay.addWidget(self.check)
        bb = QDialogButtonBox()
        self.ok = set_kind(QPushButton(confirm_text), "danger")
        self.ok.setEnabled(False)
        bb.addButton(self.ok, QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton(QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        self.check.toggled.connect(self.ok.setEnabled)
        lay.addWidget(bb)


def confirm_danger(parent: QWidget | None, title: str, message: str, items: Iterable[str] = (),
                   confirm_text: str = "Confirmar") -> bool:
    return DangerConfirmDialog(parent, title, message, items, confirm_text).exec() == QDialog.DialogCode.Accepted


# ----------------------------------------------------------------------------- formatação
def fmt_count(n: float) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f} M"
    if n >= 10_000:
        return f"{n / 1000:.1f} k"
    return f"{int(n):,}".replace(",", ".")


def fmt_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def fmt_duration(s: float) -> str:
    s = int(s)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{sec:02d}"


def hline() -> QFrame:
    f = QFrame()
    f.setFrameShape(QFrame.Shape.HLine)
    f.setStyleSheet(f"color: {theme.current().border};")
    return f
