# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Ponto de entrada da aplicação desktop CANBUS Studio."""

from __future__ import annotations

import argparse
import logging
import sys
import traceback

from canbus_studio.__version__ import __app_id__, __app_name__, __version__

log = logging.getLogger(__name__)


def _parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="CANBUS-Studio", description=f"{__app_name__} {__version__}")
    p.add_argument("files", nargs="*", help="Arquivos a abrir: DBC (.dbc/.sym/.kcd/.arxml) ou captura para Replay")
    p.add_argument("--data-dir", help="Pasta de dados alternativa (banco, logs, capturas)")
    p.add_argument("--virtual", action="store_true", help="Conecta ao Virtual CAN com simulador ao iniciar")
    p.add_argument("--last-profile", action="store_true", help="Reconecta ao último perfil de hardware usado")
    p.add_argument("--smoke-test", type=int, metavar="MS", default=0,
                   help="Abre a janela e encerra após MS milissegundos (verificação de build)")
    p.add_argument("--self-test", action="store_true",
                   help="Verifica a instalação (formatos, DBC, UDS, libusb, gráficos) e encerra; "
                        "relatório em <dados>/logs/selftest.txt")
    p.add_argument("--version", action="version", version=f"{__app_name__} {__version__}")
    return p.parse_args(argv)


def _set_app_user_model_id() -> None:
    """Agrupa a janela sob o ícone correto na barra de tarefas do Windows."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"{__app_id__}.{__version__}")
    except Exception:  # pragma: no cover - apenas cosmético
        pass


def _install_gui_excepthook(window_getter) -> None:
    """Exceções não tratadas na thread da UI: registra e mostra diálogo amigável (sem encerrar)."""
    previous = sys.excepthook

    def hook(exc_type, exc, tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            previous(exc_type, exc, tb)
            return
        log.critical("Exceção não tratada", exc_info=(exc_type, exc, tb))
        try:
            from canbus_studio.ui.widgets.common import ErrorDialog

            details = "".join(traceback.format_exception(exc_type, exc, tb))
            ErrorDialog(window_getter(), "Erro inesperado",
                        f"Ocorreu um erro inesperado: {exc}",
                        "A operação foi interrompida, mas a aplicação continua em execução. "
                        "Os detalhes foram gravados no log interno.", details).exec()
        except Exception:  # pragma: no cover
            pass

    sys.excepthook = hook


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # acentuação correta quando a saída é redirecionada
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    _set_app_user_model_id()

    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QIcon, QPixmap
    from PySide6.QtWidgets import QApplication, QSplashScreen

    from canbus_studio.infrastructure.storage.paths import resources_dir

    qt_app = QApplication.instance() or QApplication(sys.argv[:1])
    qt_app.setApplicationName(__app_name__)
    qt_app.setApplicationVersion(__version__)
    qt_app.setOrganizationName("CANBUS Studio")
    ico = resources_dir() / "icons" / "app.ico"
    if ico.exists():
        qt_app.setWindowIcon(QIcon(str(ico)))

    splash = None
    splash_img = resources_dir() / "images" / "splash.png"
    if splash_img.exists() and not args.smoke_test:
        splash = QSplashScreen(QPixmap(str(splash_img)))
        splash.show()
        qt_app.processEvents()

    def status(text: str) -> None:
        if splash is not None:
            splash.showMessage(text, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter, Qt.GlobalColor.white)
            qt_app.processEvents()

    from canbus_studio.app.application import Application
    from canbus_studio.app.bootstrap import bootstrap
    from canbus_studio.core.exceptions import CanStudioError
    from canbus_studio.ui import theme

    status("Inicializando banco de dados e preferências…")
    try:
        boot = bootstrap(args.data_dir, console_log=not getattr(sys, "frozen", False))
    except Exception as exc:  # falha crítica antes da janela existir
        from PySide6.QtWidgets import QMessageBox

        if splash is not None:
            splash.close()
        QMessageBox.critical(None, __app_name__, f"Não foi possível inicializar a aplicação:\n\n{exc}")
        return 2

    status("Carregando serviços…")
    application = Application(boot)
    if args.self_test:
        from canbus_studio.app.selftest import format_report, run_self_test

        results = run_self_test(application)
        report = format_report(results)
        (boot.paths.logs_dir / "selftest.txt").write_text(report + "\n", encoding="utf-8")
        log.info("Autoteste: %d/%d verificações aprovadas", sum(r.ok for r in results), len(results))
        if sys.stdout is not None:
            print(report)
        application.shutdown()
        return 0 if all(r.ok for r in results) else 1
    s = application.settings
    theme.apply_theme(qt_app, s.theme.value, s.font_scale)

    status("Montando interface…")
    from canbus_studio.ui.main_window import MainWindow

    window = MainWindow(application)
    _install_gui_excepthook(lambda: window)
    window.show()
    if splash is not None:
        splash.finish(window)

    def autoconnect() -> None:
        try:
            if args.virtual:
                window.start_virtual()
            elif args.last_profile:
                application.connect_last_profile()
        except CanStudioError as exc:
            from canbus_studio.ui.widgets.common import show_error

            show_error(window, exc, "Conexão automática")

    def open_files() -> None:
        from pathlib import Path

        for f in args.files:
            p = Path(f)
            if not p.is_file():
                continue
            if p.suffix.lower() in (".dbc", ".sym", ".kcd", ".arxml"):
                window.goto("DbcPage").load_path(str(p))
            elif p.suffix.lower() in (".asc", ".blf", ".csv", ".sqlite", ".db", ".mf4"):
                window.goto("ReplayPage").load_file(str(p))

    QTimer.singleShot(200, autoconnect)
    QTimer.singleShot(400, open_files)
    if args.smoke_test:
        QTimer.singleShot(args.smoke_test, window.close)

    code = qt_app.exec()
    log.info("Aplicação encerrada (código %s)", code)
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
