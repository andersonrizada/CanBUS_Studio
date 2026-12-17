# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Tema oficial CANBUS Studio (Dark padrão / Light técnico) e paleta compartilhada."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication


@dataclass(frozen=True)
class Palette:
    name: str
    bg: str
    panel: str
    panel_alt: str
    border: str
    text: str
    text_muted: str
    accent: str
    accent_hover: str
    cyan: str
    rx: str
    tx: str
    error: str
    warning: str
    success: str
    input_bg: str
    selection: str
    diff: str
    grid: str


DARK = Palette(
    name="dark", bg="#152232", panel="#1E2C3C", panel_alt="#2E3E4E", border="#3B4D61",
    text="#F1F5F9", text_muted="#B8C9D9", accent="#2E6FF2", accent_hover="#4C86F5",
    cyan="#22C3D6", rx="#22C3D6", tx="#F59E0B", error="#EF4444", warning="#F59E0B",
    success="#10B981", input_bg="#12202F", selection="#2E6FF2", diff="#B45309", grid="#2A3B4D",
)

LIGHT = Palette(
    name="light", bg="#F4F7FA", panel="#FFFFFF", panel_alt="#E8EEF5", border="#C9D5E2",
    text="#152232", text_muted="#4A5D73", accent="#2E6FF2", accent_hover="#1F5AD6",
    cyan="#0E9FB2", rx="#0E9FB2", tx="#C27803", error="#DC2626", warning="#C27803",
    success="#059669", input_bg="#FFFFFF", selection="#2E6FF2", diff="#FDE68A", grid="#DDE5EE",
)

_current: Palette = DARK

MONO_FAMILIES = ["Cascadia Mono", "Consolas", "Courier New"]
UI_FAMILIES = ["Segoe UI", "Inter", "Arial"]


def current() -> Palette:
    return _current


def mono_font(size: int = 10) -> QFont:
    f = QFont()
    f.setFamilies(MONO_FAMILIES)
    f.setStyleHint(QFont.StyleHint.Monospace)
    f.setPointSize(size)
    return f


def _qss(p: Palette) -> str:
    return f"""
* {{ outline: 0; }}
QWidget {{ background: {p.bg}; color: {p.text}; font-family: "Segoe UI", "Inter"; font-size: 10pt; }}
QMainWindow::separator {{ background: {p.border}; width: 1px; height: 1px; }}
QToolTip {{ background: {p.panel_alt}; color: {p.text}; border: 1px solid {p.border}; padding: 4px; }}

#Sidebar {{ background: {p.bg if p.name == "dark" else "#152232"}; border-right: 1px solid {p.border}; }}
#Sidebar QListWidget {{ background: transparent; border: none; color: #B8C9D9; font-size: 10.5pt; }}
#Sidebar QListWidget::item {{ padding: 9px 12px; border-radius: 6px; margin: 1px 8px; }}
#Sidebar QListWidget::item:hover {{ background: #1E2C3C; color: #F1F5F9; }}
#Sidebar QListWidget::item:selected {{ background: #2E6FF2; color: #FFFFFF; }}
#Sidebar QLabel {{ background: transparent; color: #F1F5F9; }}
#SidebarTitle {{ font-size: 13pt; font-weight: 700; }}
#SidebarSubtitle {{ color: #B8C9D9; font-size: 8.5pt; }}

#PageHeader {{ background: transparent; }}
#PageTitle {{ font-size: 16pt; font-weight: 600; background: transparent; }}
#PageSubtitle {{ color: {p.text_muted}; background: transparent; }}

QFrame#Card, QGroupBox {{ background: {p.panel}; border: 1px solid {p.border}; border-radius: 8px; }}
QGroupBox {{ margin-top: 14px; padding: 10px 8px 8px 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {p.text_muted}; font-weight: 600; }}
QFrame#Card QLabel, QGroupBox QLabel, QGroupBox QCheckBox, QGroupBox QRadioButton,
QFrame#Card QCheckBox {{ background: transparent; }}
#MetricValue {{ font-size: 18pt; font-weight: 600; background: transparent; }}
#MetricLabel {{ color: {p.text_muted}; font-size: 9pt; background: transparent; }}
#Muted {{ color: {p.text_muted}; background: transparent; }}

QPushButton {{ background: {p.panel_alt}; color: {p.text}; border: 1px solid {p.border}; border-radius: 6px;
              padding: 6px 12px; min-height: 18px; }}
QPushButton:hover {{ border-color: {p.accent}; }}
QPushButton:pressed {{ background: {p.border}; }}
QPushButton:disabled {{ color: {p.text_muted}; background: {p.panel}; border-color: {p.panel_alt}; }}
QPushButton:checked {{ background: {p.accent}; color: white; border-color: {p.accent}; }}
QPushButton[kind="primary"] {{ background: {p.accent}; color: white; border-color: {p.accent}; font-weight: 600; }}
QPushButton[kind="primary"]:hover {{ background: {p.accent_hover}; }}
QPushButton[kind="danger"] {{ background: {p.error}; color: white; border-color: {p.error}; font-weight: 700; }}
QPushButton[kind="danger"]:hover {{ background: #F87171; }}
QPushButton[kind="danger"]:disabled {{ background: {p.panel}; color: {p.text_muted}; border-color: {p.panel_alt}; }}
QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 4px; }}
QToolButton:hover {{ border-color: {p.border}; background: {p.panel_alt}; }}
QToolButton:checked {{ background: {p.accent}; color: white; }}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{
    background: {p.input_bg}; color: {p.text}; border: 1px solid {p.border}; border-radius: 5px;
    padding: 4px 6px; selection-background-color: {p.selection}; selection-color: white; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {{ border-color: {p.accent}; }}
QLineEdit[invalid="true"] {{ border: 1px solid {p.error}; }}
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled {{ color: {p.text_muted}; background: {p.panel}; }}
QComboBox::drop-down {{ border: none; width: 18px; }}
QComboBox QAbstractItemView {{ background: {p.panel}; border: 1px solid {p.border};
    selection-background-color: {p.accent}; selection-color: white; }}

QCheckBox, QRadioButton {{ background: transparent; spacing: 6px; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 15px; height: 15px; }}
QCheckBox::indicator {{ border: 1px solid {p.border}; border-radius: 3px; background: {p.input_bg}; }}
QCheckBox::indicator:checked {{ background: {p.accent}; border-color: {p.accent}; }}
QRadioButton::indicator {{ border: 1px solid {p.border}; border-radius: 8px; background: {p.input_bg}; }}
QRadioButton::indicator:checked {{ border-color: {p.accent};
    background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
                                stop:0 {p.accent}, stop:0.42 {p.accent}, stop:0.52 {p.input_bg}, stop:1 {p.input_bg}); }}
QRadioButton::indicator:disabled, QCheckBox::indicator:disabled {{ border-color: {p.text_muted}; }}

QTabWidget::pane {{ border: 1px solid {p.border}; border-radius: 6px; top: -1px; background: {p.panel}; }}
QTabBar::tab {{ background: transparent; color: {p.text_muted}; padding: 7px 14px; border: none;
               border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {p.text}; border-bottom: 2px solid {p.accent}; }}
QTabBar::tab:hover {{ color: {p.text}; }}
QTabWidget > QWidget > QWidget {{ background: {p.panel}; }}

QTableView, QTreeView, QListView, QListWidget, QTreeWidget, QTableWidget {{
    background: {p.panel}; alternate-background-color: {p.panel_alt if p.name == "light" else "#223244"};
    border: 1px solid {p.border}; border-radius: 6px; gridline-color: {p.grid};
    selection-background-color: {p.selection}; selection-color: white; }}
QHeaderView::section {{ background: {p.panel_alt}; color: {p.text_muted}; border: none;
    border-right: 1px solid {p.border}; border-bottom: 1px solid {p.border}; padding: 5px 6px; font-weight: 600; }}
QTableCornerButton::section {{ background: {p.panel_alt}; border: none; }}

QScrollBar:vertical {{ background: transparent; width: 11px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {p.border}; border-radius: 5px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {p.border}; border-radius: 5px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QProgressBar {{ background: {p.input_bg}; border: 1px solid {p.border}; border-radius: 5px; text-align: center;
               color: {p.text}; height: 16px; }}
QProgressBar::chunk {{ background: {p.accent}; border-radius: 4px; }}
QProgressBar[level="warn"]::chunk {{ background: {p.warning}; }}
QProgressBar[level="error"]::chunk {{ background: {p.error}; }}

QSplitter::handle {{ background: {p.border}; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QSplitter::handle:vertical {{ height: 1px; }}
QStatusBar {{ background: {p.panel}; border-top: 1px solid {p.border}; color: {p.text_muted}; }}
QStatusBar QLabel {{ background: transparent; padding: 0 6px; }}
QMenuBar {{ background: {p.panel}; border-bottom: 1px solid {p.border}; }}
QMenuBar::item:selected {{ background: {p.panel_alt}; }}
QMenu {{ background: {p.panel}; border: 1px solid {p.border}; }}
QMenu::item {{ padding: 5px 22px; }}
QMenu::item:selected {{ background: {p.accent}; color: white; }}
QDockWidget::title {{ background: {p.panel_alt}; padding: 5px; }}
QSlider::groove:horizontal {{ height: 4px; background: {p.border}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {p.accent}; width: 14px; margin: -6px 0; border-radius: 7px; }}
QSlider::sub-page:horizontal {{ background: {p.accent}; border-radius: 2px; }}

#Banner {{ border-radius: 6px; padding: 8px 10px; }}
#Banner[level="info"] {{ background: rgba(46,111,242,0.15); border: 1px solid {p.accent}; }}
#Banner[level="warn"] {{ background: rgba(245,158,11,0.15); border: 1px solid {p.warning}; }}
#Banner[level="error"] {{ background: rgba(239,68,68,0.15); border: 1px solid {p.error}; }}
#Banner QLabel {{ background: transparent; }}
"""


def apply_theme(app: QApplication, name: str = "dark", font_scale: float = 1.0) -> Palette:
    global _current
    p = LIGHT if name == "light" else DARK
    _current = p
    app.setStyle("Fusion")
    pal = QPalette()
    for role, color in (
        (QPalette.ColorRole.Window, p.bg), (QPalette.ColorRole.WindowText, p.text),
        (QPalette.ColorRole.Base, p.panel), (QPalette.ColorRole.AlternateBase, p.panel_alt),
        (QPalette.ColorRole.Text, p.text), (QPalette.ColorRole.Button, p.panel_alt),
        (QPalette.ColorRole.ButtonText, p.text), (QPalette.ColorRole.Highlight, p.selection),
        (QPalette.ColorRole.HighlightedText, "#FFFFFF"), (QPalette.ColorRole.ToolTipBase, p.panel_alt),
        (QPalette.ColorRole.ToolTipText, p.text), (QPalette.ColorRole.PlaceholderText, p.text_muted),
        (QPalette.ColorRole.Link, p.accent),
    ):
        pal.setColor(role, QColor(color))
    app.setPalette(pal)
    font = QFont()
    font.setFamilies(UI_FAMILIES)
    font.setPointSizeF(10 * font_scale)
    app.setFont(font)
    app.setStyleSheet(_qss(p))
    return p
