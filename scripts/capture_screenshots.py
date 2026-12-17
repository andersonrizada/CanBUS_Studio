# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Gera as capturas de tela da documentação (docs/screenshots/*.png).

Abre o CANBUS Studio com o Virtual CAN e a ECU simulada, leva cada tela a um estado
representativo (tráfego decodificado, transmissão cíclica, gravação, diagnóstico UDS…) e
salva a janela inteira em PNG. Não exige hardware.

Uso:  .venv\\Scripts\\python scripts\\capture_screenshots.py [--out docs\\screenshots] [--only uds,plotter]
"""

from __future__ import annotations

import argparse
import shutil
import sys
import time
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QElapsedTimer, Qt
from PySide6.QtWidgets import QApplication, QDialog

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from canbus_studio.app.application import Application  # noqa: E402
from canbus_studio.core.filters import FilterKind, FilterMode, FilterRule, FilterSet  # noqa: E402
from canbus_studio.infrastructure.storage.paths import resources_dir  # noqa: E402
from canbus_studio.ui import theme  # noqa: E402
from canbus_studio.ui.main_window import MainWindow  # noqa: E402
from canbus_studio.ui.widgets import common  # noqa: E402

SIZE = (1480, 900)


def pump(ms: int) -> None:
    t = QElapsedTimer()
    t.start()
    while t.elapsed() < ms:
        QApplication.processEvents()
        time.sleep(0.005)


def wait_until(cond: Callable[[], bool], timeout_ms: int = 8000) -> bool:
    t = QElapsedTimer()
    t.start()
    while t.elapsed() < timeout_ms:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


class Shooter:
    def __init__(self, out: Path, only: set[str]) -> None:
        self.out = out
        self.only = only
        self.saved: list[Path] = []
        data = ROOT / "build" / "screenshot_data"
        shutil.rmtree(data, ignore_errors=True)
        self.data = data
        # Diálogos modais não podem bloquear a captura: confirmações aceitas, erros registrados
        common.DangerConfirmDialog.exec = lambda self: QDialog.DialogCode.Accepted
        common.ErrorDialog.exec = lambda self: print("  ! erro na UI:", self.windowTitle()) or 0
        common.ask = lambda *a, **k: True

        self.qapp = QApplication.instance() or QApplication(sys.argv)
        self.app = Application(data_dir=str(data))
        theme.apply_theme(self.qapp, "dark", 1.0)
        self.win = MainWindow(self.app)
        self.win.resize(*SIZE)
        self.win.show()
        pump(400)

    def wanted(self, name: str) -> bool:
        return not self.only or any(k in name for k in self.only)

    def shot(self, name: str, settle_ms: int = 700) -> None:
        pump(settle_ms)
        path = self.out / f"{name}.png"
        self.win.grab().save(str(path), "PNG")
        self.saved.append(path)
        print(f"  ok {path.relative_to(ROOT)}")

    # ------------------------------------------------------------------ cenas
    def run(self) -> None:
        w, a = self.win, self.app
        w.goto("DashboardPage")
        if self.wanted("connection"):
            w.goto("ConnectionPage")
            self.shot("02_connection_disconnected", 400)

        a.start_virtual(fd=True)
        wait_until(lambda: a.dispatcher.rx_count > 500)

        if self.wanted("dashboard"):
            w.goto("DashboardPage")
            self.shot("01_dashboard", 2500)

        if self.wanted("monitor"):
            page = w.goto("MonitorPage")
            page.btn_fixed.setChecked(True)
            wait_until(lambda: page.fixed_model.rowCount() >= 6)
            pump(800)
            page.fixed_view.expandAll()
            page.fixed_view.collapseAll()
            for r in range(page.fixed_model.rowCount()):
                if page.fixed_model.index(r, 10).data() in ("EngineData", "VehicleDynamics"):
                    page.fixed_view.expand(page.fixed_model.index(r, 0))
            self.shot("03_monitor_fixed", 1200)
            page.btn_trace.setChecked(True)
            wait_until(lambda: page.trace_model.rowCount() > 200)
            self.shot("04_monitor_trace", 1200)
            page.btn_fixed.setChecked(True)

        if self.wanted("transmit"):
            page = w.goto("TransmitPage")
            page.raw.can_id.setText("321")
            page.raw.payload.setText("11 22 33 44 55 66 77 88")
            page.raw.period.setValue(100)
            page.raw.btn_cyclic.click()
            page.raw.ext.setChecked(True)
            page.raw.fd.setChecked(True)
            page.raw.brs.setChecked(True)
            page.raw.can_id.setText("18FF50E5")
            page.raw.payload.setText(" ".join(f"{i:02X}" for i in range(16)))
            page.raw.period.setValue(250)
            page.raw.btn_cyclic.click()
            for row in range(page.jobs.rowCount()):
                page.jobs.item(row, 0).setCheckState(Qt.CheckState.Checked)
            page.dbc.reload()
            page.dbc.message.setCurrentText("TesterCommand")
            page.dbc.btn_send.click()
            page.raw.ext.setChecked(False)
            page.raw.fd.setChecked(False)
            page.raw.brs.setChecked(False)
            page.raw.can_id.setText("7DF")
            page.raw.payload.setText("02 01 0C")
            page.raw.btn_send.click()
            self.shot("05_transmit", 1500)

        if self.wanted("filters"):
            page = w.goto("FiltersPage")
            page.state.software = FilterSet(rules=[
                FilterRule(kind=FilterKind.ID_RANGE, id_min=0x100, id_max=0x3FF, label="Trem de força"),
                FilterRule(kind=FilterKind.DIRECTION, mode=FilterMode.EXCLUDE, direction="TX",
                           label="Ocultar transmitidos"),
                FilterRule(kind=FilterKind.MASK, can_id=0x700, can_mask=0x7F0, enabled=False,
                           label="Diagnóstico 0x70x"),
            ])
            page._render()
            self.shot("06_filters", 500)
            page._revert()

        if self.wanted("logger"):
            page = w.goto("LoggerPage")
            page.directory.setText(str(self.data / "captures"))
            page.fmt.setCurrentIndex(page.fmt.findData("BLF"))
            page.btn_start.click()
            wait_until(lambda: a.logger.refresh_status().written > 3000)
            page.btn_stop.click()
            page.fmt.setCurrentIndex(page.fmt.findData("ASC"))
            page.btn_start.click()
            wait_until(lambda: a.logger.refresh_status().written > 4000)
            self.shot("07_logger_recording", 900)
            page.btn_stop.click()
            self.capture_file = a.logger.status.file_path
        else:
            self.capture_file = None

        if self.wanted("statistics"):
            w.goto("StatisticsPage")
            self.shot("08_statistics", 3500)

        if self.wanted("plotter"):
            page = w.goto("PlotterPage")
            a.plotter.add_dbc_signal("EngineData.EngineSpeed", 0)
            a.plotter.add_dbc_signal("VehicleDynamics.VehicleSpeed", 1)
            a.plotter.add_dbc_signal("EngineData.CoolantTemp", 2)
            a.plotter.add_dbc_signal("EngineData.ThrottlePosition", 3)
            page._rebuild()
            page.window_s.setCurrentIndex(page.window_s.findData(10))
            pump(11000)
            page.refresh(force=True)
            page.cursors.setChecked(True)
            self.shot("09_plotter", 800)
            page.cursors.setChecked(False)

        if self.wanted("replay") and self.capture_file:
            page = w.goto("ReplayPage")
            page.load_file(self.capture_file)
            wait_until(lambda: a.replay.file is not None and page.ids.count() > 0, 15000)
            self.shot("10_replay", 800)

        if self.wanted("dbc"):
            page = w.goto("DbcPage")
            root = page.tree.topLevelItem(0)
            target = next((root.child(i) for i in range(root.childCount())
                           if root.child(i).text(0) == "EngineData"), root.child(0))
            page.tree.setCurrentItem(target)
            target.setExpanded(True)
            self.shot("11_dbc_manager", 600)

        if self.wanted("isotp"):
            page = w.goto("IsoTpPage")
            page._preset_uds()
            page.btn_open.click()
            for payload in ("10 03", "22 F1 90", "22 F1 8C", "19 02 FF"):
                page.payload.setText(payload)
                page.btn_send.click()
                pump(500)
            pump(800)
            page.refresh()
            self.shot("12_isotp", 600)
            page.btn_close.click()

        if self.wanted("uds"):
            page = w.goto("UdsPage")
            page.btn_connect.click()
            wait_until(lambda: a.uds.is_connected, 3000)
            page.btn_did_read_all.click()
            wait_until(lambda: not page._busy and page.did_table.rowCount() > 0, 15000)
            page.tabs.setCurrentIndex(1)
            self.shot("13_uds_dids", 900)
            page.tabs.setCurrentIndex(2)
            page.btn_dtc_read.click()
            wait_until(lambda: not page._busy and page.dtc_table.rowCount() > 0, 8000)
            self.shot("14_uds_dtcs", 900)
            page.btn_connect.click()

        if self.wanted("scripting"):
            page = w.goto("ScriptingPage")
            page.load(resources_dir().parent / "scripting" / "templates" / "varredura_dids_uds.py")
            page.run()
            wait_until(lambda: not a.scripting.running, 15000)
            page.refresh()
            page._dirty = False
            self.shot("15_scripting", 800)

        if self.wanted("settings"):
            w.goto("SettingsPage", "about")
            self.shot("16_settings_about", 600)

        if self.wanted("light"):
            settings = w.page("SettingsPage")
            settings.theme.setCurrentIndex(settings.theme.findData("light"))
            w.goto("MonitorPage")
            self.shot("17_monitor_light_theme", 1500)
            settings.theme.setCurrentIndex(settings.theme.findData("dark"))

        w.stop_all_tx()

    def close(self) -> None:
        self.win.close()
        self.app.shutdown()


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(ROOT / "docs" / "screenshots"))
    ap.add_argument("--only", default="", help="lista separada por vírgulas (ex.: uds,plotter)")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    s = Shooter(out, {k.strip() for k in args.only.split(",") if k.strip()})
    try:
        s.run()
    finally:
        s.close()
    print(f"{len(s.saved)} capturas em {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
