# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Testes de interface (pytest-qt): janela principal e fluxos das telas sobre o Virtual CAN."""

from __future__ import annotations

import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog

from canbus_studio.core.message import CANMessage
from canbus_studio.ui.widgets import common

pytestmark = pytest.mark.ui


class DialogRecorder:
    """Substitui diálogos modais: registra erros e confirma diálogos de perigo."""

    def __init__(self) -> None:
        self.errors: list[str] = []
        self.confirm = True


@pytest.fixture(scope="module")
def env(qapp, tmp_path_factory):
    from canbus_studio.app.application import Application
    from canbus_studio.ui import theme
    from canbus_studio.ui.main_window import MainWindow

    rec = DialogRecorder()
    mp = pytest.MonkeyPatch()

    def err_exec(self):
        rec.errors.append(self.windowTitle())
        return 0

    mp.setattr(common.ErrorDialog, "exec", err_exec)
    mp.setattr(common.DangerConfirmDialog, "exec",
               lambda self: QDialog.DialogCode.Accepted if rec.confirm else QDialog.DialogCode.Rejected)
    mp.setattr(common, "ask", lambda *a, **k: True)

    app = Application(data_dir=str(tmp_path_factory.mktemp("ui_data")))
    theme.apply_theme(qapp, "dark", 1.0)
    win = MainWindow(app)
    win.show()
    app.start_virtual(fd=True, channel=f"ui_{time.time_ns()}")
    yield app, win, rec
    win.close()
    mp.undo()


def pump(qtbot, ms: int = 300) -> None:
    qtbot.wait(ms)


def test_all_pages_render(env, qtbot):
    app, win, rec = env
    assert len(win.pages) == 14
    for page in win.pages:
        win.goto(type(page).__name__)
        pump(qtbot, 120)
        assert win.stack.currentWidget() is page
    assert not rec.errors


def test_monitor_fixed_and_trace(env, qtbot):
    app, win, _ = env
    page = win.goto("MonitorPage")
    qtbot.waitUntil(lambda: page.fixed_model.rowCount() >= 6, timeout=5000)
    # IDs decodificados pelo DBC de demonstração possuem sinais como filhos
    names = {page.fixed_model.index(r, 10).data() for r in range(page.fixed_model.rowCount())}
    assert "EngineData" in names
    row = next(r for r in range(page.fixed_model.rowCount()) if page.fixed_model.index(r, 10).data() == "EngineData")
    parent = page.fixed_model.index(row, 0)
    assert page.fixed_model.rowCount(parent) > 0
    # modo Trace
    page.btn_trace.setChecked(True)
    qtbot.waitUntil(lambda: page.trace_model.rowCount() > 50, timeout=5000)
    assert page.views.currentIndex() == 0
    # busca por ID
    page.search.setText("100")
    pump(qtbot, 200)
    m = page.trace_model.index(page.trace_model.rowCount() - 1, 0).data(Qt.ItemDataRole.UserRole + 1)
    assert m is None or m.arbitration_id == 0x100 or "100" in f"{m.arbitration_id:03x}"
    page.search.clear()
    # pausa: visualização congela, aquisição continua
    page.btn_pause.setChecked(True)
    n = len(app.monitor.trace)
    pump(qtbot, 300)
    assert len(app.monitor.trace) == n
    page.btn_pause.setChecked(False)
    page.btn_fixed.setChecked(True)


def test_transmit_raw_and_cyclic(env, qtbot):
    app, win, rec = env
    page = win.goto("TransmitPage")
    page.raw.can_id.setText("321")
    page.raw.payload.setText("01 02 03")
    assert page.raw.btn_send.isEnabled()
    before = app.dispatcher.tx_count
    page.raw.btn_send.click()
    qtbot.waitUntil(lambda: app.dispatcher.tx_count > before, timeout=2000)
    # payload inválido desabilita envio
    page.raw.payload.setText("GG")
    assert not page.raw.btn_send.isEnabled()
    page.raw.payload.setText("AA BB")
    # cíclico
    page.raw.period.setValue(10)
    page.raw.btn_cyclic.click()
    assert len(app.transmission.jobs) == 1
    jid = next(iter(app.transmission.jobs))
    page.jobs.item(0, 0).setCheckState(Qt.CheckState.Checked)
    qtbot.waitUntil(lambda: app.transmission.jobs[jid].count > 5, timeout=3000)
    page.btn_stop_all.click()
    assert app.transmission.active_jobs == 0
    page.jobs.selectRow(0)
    page.btn_remove.click()
    assert not app.transmission.jobs
    assert not rec.errors


def test_transmit_dbc_encoder(env, qtbot):
    app, win, _ = env
    page = win.goto("TransmitPage")
    page.dbc.reload()
    page.dbc.message.setCurrentText("TesterCommand")
    assert page.dbc.editors
    before = app.dispatcher.tx_count
    page.dbc.btn_send.click()
    qtbot.waitUntil(lambda: app.dispatcher.tx_count > before, timeout=2000)


def test_filters_quick_include(env, qtbot):
    app, win, _ = env
    page = win.page("FiltersPage")
    page.quick_include(CANMessage(arbitration_id=0x100))
    assert app.filters.software_active
    app.monitor.clear()
    pump(qtbot, 400)
    win.page("MonitorPage").refresh()
    ids = {k[1] for k in app.monitor.fixed}
    assert ids <= {0x100}
    page._clear()
    assert not app.filters.software_active


def test_logger_start_stop_and_replay(env, qtbot, tmp_path):
    app, win, rec = env
    page = win.goto("LoggerPage")
    page.directory.setText(str(tmp_path))
    page.fmt.setCurrentIndex(page.fmt.findData("ASC"))
    page.btn_start.click()
    assert app.logger.recording
    qtbot.waitUntil(lambda: app.logger.refresh_status().written > 100, timeout=5000)
    page.btn_stop.click()
    assert not app.logger.recording
    path = app.logger.status.file_path
    assert path.endswith(".asc")
    assert page.table.rowCount() >= 1

    replay = win.goto("ReplayPage")
    replay.load_file(path)
    qtbot.waitUntil(lambda: app.replay.file is not None and replay.ids.count() > 0, timeout=10000)
    replay.speed.setCurrentIndex(replay.speed.findData(0.0))
    replay.rb_local.setChecked(True)
    replay.btn_play.click()
    qtbot.waitUntil(lambda: app.replay.progress.sent > 50 or not app.replay.active, timeout=10000)
    app.replay.stop()
    assert not rec.errors


def test_statistics_and_plotter(env, qtbot):
    app, win, _ = env
    stats = win.goto("StatisticsPage")
    pump(qtbot, 1200)
    stats.refresh()
    assert stats.table.rowCount() >= 5
    plot = win.goto("PlotterPage")
    app.plotter.add_dbc_signal("EngineData.EngineSpeed")
    plot._rebuild()
    qtbot.waitUntil(lambda: any(len(t) > 5 for _s, t, _y in app.plotter.snapshot().values()), timeout=5000)
    plot.refresh(force=True)
    assert plot.series_table.rowCount() == 1
    plot.cursors.setChecked(True)
    assert plot.cursor_lines
    plot._remove_all()


def test_dbc_page_tree(env, qtbot):
    app, win, _ = env
    page = win.goto("DbcPage")
    assert page.dbs.rowCount() >= 1
    root = page.tree.topLevelItem(0)
    assert root.childCount() >= 5
    page.tree.setCurrentItem(root.child(0))
    assert page.signals.rowCount() > 0
    page.search.setText("BatteryPack")
    visible = [root.child(i).text(0) for i in range(root.childCount()) if not root.child(i).isHidden()]
    assert visible == ["BatteryPackFD"]
    page.search.clear()


def test_isotp_console(env, qtbot):
    app, win, rec = env
    page = win.goto("IsoTpPage")
    page._preset_uds()
    page.btn_open.click()
    assert app.isotp.is_open
    page.payload.setText("22 F1 90")
    page.btn_send.click()
    qtbot.waitUntil(lambda: any(e.direction == "RX" for e in app.isotp.snapshot()[1]), timeout=5000)
    page.refresh()
    assert page.table.rowCount() >= 2
    page.btn_close.click()
    assert not app.isotp.is_open
    assert not rec.errors


def test_uds_read_did_and_dtcs(env, qtbot):
    app, win, rec = env
    page = win.goto("UdsPage")
    page.btn_connect.click()
    assert app.uds.is_connected
    page.did_single.setValue(0xF190)
    page.btn_did_single.click()
    qtbot.waitUntil(lambda: app.uds.result_count >= 1 and not page._busy, timeout=5000)
    res = list(app.uds.state.results)[-1]
    assert res.positive
    page.btn_dtc_read.click()
    qtbot.waitUntil(lambda: page.dtc_table.rowCount() > 0, timeout=5000)
    # operação crítica com confirmação (diálogo substituído pelo teste)
    page.btn_dtc_clear.click()
    qtbot.waitUntil(lambda: not page._busy, timeout=5000)
    page.btn_connect.click()
    assert not app.uds.is_connected
    assert not rec.errors


def test_scripting_run(env, qtbot):
    app, win, _ = env
    page = win.goto("ScriptingPage")
    page.editor.setPlainText("canbus.log('ui-ok', canbus.connected)\ncanbus.send(0x222, [1, 2])\n")
    page.run()
    qtbot.waitUntil(lambda: not app.scripting.running, timeout=5000)
    page.refresh()
    assert "ui-ok" in page.console.toPlainText()
    page._dirty = False


def test_settings_theme_toggle(env, qtbot):
    app, win, _ = env
    page = win.goto("SettingsPage", "about")
    assert page.tabs.currentIndex() == 2
    page.theme.setCurrentIndex(page.theme.findData("light"))
    assert app.settings.theme.value == "light"
    page.theme.setCurrentIndex(page.theme.findData("dark"))
    assert app.settings.theme.value == "dark"
