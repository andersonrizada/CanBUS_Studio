# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""ScriptingService — gerenciamento de scripts do usuário e execução isolada."""

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

from canbus_studio.core.events import EventBus, ModuleStatusChanged, Severity
from canbus_studio.scripting.api import CanbusAPI
from canbus_studio.scripting.engine import ScriptEngine, ScriptRun, ScriptState

if TYPE_CHECKING:  # pragma: no cover
    from canbus_studio.app.application import Application

log = logging.getLogger(__name__)

TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "scripting" / "templates"


class ScriptingService:
    def __init__(self, app: Application, events: EventBus, scripts_dir: Path) -> None:
        self.app = app
        self.events = events
        self.scripts_dir = scripts_dir
        self.engine = ScriptEngine(lambda out, cancel: CanbusAPI(app, out, cancel))
        self.engine.on_state = self._on_state
        app.connection.add_disconnect_hook(self._on_disconnect)
        self.install_templates()

    def install_templates(self) -> None:
        """Copia os exemplos para a pasta do usuário (sem sobrescrever edições)."""
        target = self.scripts_dir / "exemplos"
        try:
            target.mkdir(parents=True, exist_ok=True)
            for src in TEMPLATES_DIR.glob("*.py"):
                if src.name.startswith("__"):
                    continue
                dst = target / src.name
                if not dst.exists():
                    shutil.copy2(src, dst)
        except OSError:
            log.warning("Não foi possível instalar scripts de exemplo", exc_info=True)

    def templates(self) -> list[Path]:
        return sorted(p for p in TEMPLATES_DIR.glob("*.py") if not p.name.startswith("__"))

    @property
    def running(self) -> bool:
        return self.engine.running

    @property
    def run(self) -> ScriptRun | None:
        return self.engine.run

    def start(self, source: str, name: str = "<script>", timeout_s: float | None = None) -> ScriptRun:
        return self.engine.start(source, name, timeout_s)

    def stop(self) -> None:
        self.engine.stop()

    def _on_disconnect(self, reason: str) -> None:
        if self.engine.running:
            self.engine.stop()
            self.events.notify(f"Script interrompido: {reason}", Severity.WARNING, "Scripting")

    def _on_state(self, run: ScriptRun) -> None:
        self.events.publish(ModuleStatusChanged(module="script", active=run.state is ScriptState.RUNNING,
                                                detail=f"{run.name} — {run.state.value}"))
