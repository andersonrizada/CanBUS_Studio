# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec do CANBUS Studio (modo onedir, Windows x64).

Gerar:  .\\scripts\\build_portable.ps1   (ou)   pyinstaller packaging\\pyinstaller\\canbus_studio.spec
O modo onedir mantém todas as bibliotecas (inclusive LGPL) como arquivos substituíveis em _internal/.
"""

import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules, copy_metadata
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

ROOT = Path(SPECPATH).resolve().parents[1]  # noqa: F821 - SPECPATH é injetado pelo PyInstaller
SRC = ROOT / "src"
PKG = SRC / "canbus_studio"
sys.path.insert(0, str(SRC))

_ver_src = (PKG / "__version__.py").read_text(encoding="utf-8")
VERSION = re.search(r'__version__\s*=\s*"([^"]+)"', _ver_src).group(1)
APP_NAME = re.search(r'__app_name__\s*=\s*"([^"]+)"', _ver_src).group(1)
_v = tuple(int(x) for x in (VERSION.split(".") + ["0", "0", "0"])[:4])

# --------------------------------------------------------------------------- imports dinâmicos
hiddenimports = []
hiddenimports += collect_submodules("canbus_studio", filter=lambda n: ".templates" not in n)
hiddenimports += collect_submodules("can.interfaces")  # backends carregados por nome
hiddenimports += collect_submodules("can.io")
hiddenimports += collect_submodules("cantools.database")
hiddenimports += collect_submodules("isotp")
hiddenimports += collect_submodules("udsoncan")
hiddenimports += collect_submodules("gs_usb")
hiddenimports += collect_submodules("candle")
hiddenimports += collect_submodules("candle_api")
hiddenimports += collect_submodules("canalystii")
hiddenimports += collect_submodules("serial", filter=lambda n: "posix" not in n and "java" not in n)
hiddenimports += collect_submodules("usb")
hiddenimports += collect_submodules("asammdf.blocks")
hiddenimports += ["asammdf", "asammdf.mdf", "msgpack", "uptime", "libusb_package", "qtawesome",
                  "win32api", "win32con"]
hiddenimports += collect_submodules("pyqtgraph", filter=lambda n: not n.startswith(
    ("pyqtgraph.examples", "pyqtgraph.opengl", "pyqtgraph.jupyter")))

# --------------------------------------------------------------------------- dados e binários
datas = []
# Recursos do app (ícones, imagens, DBC de demonstração) e scripts de exemplo (.py como dados)
datas += collect_data_files("canbus_studio", include_py_files=False, excludes=["**/__pycache__/**"])
datas += [(str(p), str(p.parent.relative_to(SRC))) for p in (PKG / "scripting" / "templates").glob("*.py")]
datas += collect_data_files("qtawesome")  # fontes de ícones
datas += collect_data_files("pyqtgraph", excludes=["**/examples/**", "**/opengl/**", "**/jupyter/**"])
datas += collect_data_files("cantools")
datas += collect_data_files("udsoncan")
datas += collect_data_files("asammdf", excludes=["**/gui/**"])
datas += collect_data_files("libusb_package")
# Metadados: entry points de backends (python-can-candle) e versões exibidas em "Sobre"
for dist in ("python-can", "python-can-candle", "cantools", "can-isotp", "udsoncan", "asammdf", "pyqtgraph",
             "numpy", "pydantic", "QtAwesome", "pyusb", "gs_usb", "pyserial", "PySide6", "shiboken6",
             "canalystii", "candle_api", "libusb-package", "msgpack"):
    try:
        datas += copy_metadata(dist)
    except Exception as exc:  # noqa: BLE001
        print(f"[spec] metadados de {dist} indisponíveis: {exc}")

binaries = []
binaries += collect_dynamic_libs("libusb_package")  # libusb-1.0.dll (LGPL-2.1, substituível)

# --------------------------------------------------------------------------- exclusões (tamanho)
excludes = [
    # Qt não utilizados
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick", "PySide6.QtWebChannel",
    "PySide6.QtWebSockets", "PySide6.QtWebView", "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic", "PySide6.Qt3DAnimation", "PySide6.Qt3DExtras", "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets", "PySide6.QtQuick", "PySide6.QtQuick3D", "PySide6.QtQuickWidgets",
    "PySide6.QtQuickControls2", "PySide6.QtQml", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtGraphs", "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtBluetooth", "PySide6.QtNfc",
    "PySide6.QtPositioning", "PySide6.QtLocation", "PySide6.QtSensors", "PySide6.QtSerialBus",
    "PySide6.QtRemoteObjects", "PySide6.QtScxml", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtDesigner",
    "PySide6.QtHelp", "PySide6.QtSpatialAudio", "PySide6.QtTextToSpeech", "PySide6.QtHttpServer",
    # (QtOpenGL/QtOpenGLWidgets são importados pelo pyqtgraph e precisam permanecer)
    # Outros toolkits / ferramentas de desenvolvimento
    "PyQt5", "PyQt6", "tkinter", "_tkinter", "matplotlib", "IPython", "jupyter", "notebook", "pytest",
    "pytestqt", "ruff", "pyqtgraph.opengl", "pyqtgraph.examples", "pyqtgraph.jupyter", "asammdf.gui",
    "OpenGL", "scipy", "h5py", "sphinx", "docutils",
]

a = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "pyinstaller" / "launcher.py")],
    pathex=[str(SRC)],
    binaries=binaries,
    datas=datas,
    hiddenimports=sorted(set(hiddenimports)),
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,  # mantém docstrings/asserts (pydantic e cantools dependem deles)
)

# Remove plugins/bibliotecas Qt de módulos excluídos que ainda possam ter sido coletados
_drop = re.compile(r"(Qt6(WebEngine|Quick|Qml|3D|Multimedia|Pdf|Charts|DataVisualization|Graphs|Designer|"
                   r"Location|Positioning|Bluetooth|Nfc|Sensors|SerialBus|RemoteObjects|Scxml|Sql|Test|Help|"
                   r"SpatialAudio|TextToSpeech|HttpServer|VirtualKeyboard|ShaderTools|Lottie)|opengl32sw|"
                   r"qtwebengine|QtWebEngineProcess|/qml/|\\qml\\)", re.IGNORECASE)
a.binaries = [b for b in a.binaries if not _drop.search(b[0])]
a.datas = [d for d in a.datas if not _drop.search(d[0])]

pyz = PYZ(a.pure)  # noqa: F821

version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=_v, prodvers=_v, mask=0x3F, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0),
    kids=[
        StringFileInfo([StringTable("041604B0", [
            StringStruct("CompanyName", "Anderson Dantas Duarte"),
            StringStruct("LegalCopyright", "Copyright (C) 2026 Anderson Dantas Duarte — GPL-3.0-or-later"),
            StringStruct("FileDescription", f"{APP_NAME} — Análise e diagnóstico CAN / CAN FD"),
            StringStruct("FileVersion", VERSION),
            StringStruct("InternalName", "CANBUS-Studio"),
            StringStruct("OriginalFilename", "CANBUS-Studio.exe"),
            StringStruct("ProductName", APP_NAME),
            StringStruct("ProductVersion", VERSION),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0416, 1200])]),
    ],
)

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="CANBUS-Studio",
    icon=str(PKG / "resources" / "icons" / "app.ico"),
    version=version_info,
    console=False,
    disable_windowed_traceback=False,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # UPX corrompe DLLs do Qt e dispara antivírus
    contents_directory="_internal",
)

coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="CANBUS-Studio",
)
