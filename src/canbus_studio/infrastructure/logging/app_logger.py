# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Log interno rotativo da aplicação (``app.log``) e trilha de auditoria (``audit.log``)."""

from __future__ import annotations

import logging
import logging.handlers
import sys
from pathlib import Path

LOG_FORMAT = "%(asctime)s.%(msecs)03d | %(levelname)-7s | %(threadName)-14s | %(name)s | %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
AUDIT_LOGGER = "canbus_studio.audit"

_configured = False


def setup_logging(logs_dir: Path, level: int = logging.INFO, console: bool = True) -> Path:
    """Configura o logging global. Idempotente."""
    global _configured
    logs_dir.mkdir(parents=True, exist_ok=True)
    app_log = logs_dir / "app.log"
    root = logging.getLogger()
    if _configured:
        return app_log

    fmt = logging.Formatter(LOG_FORMAT, DATE_FORMAT)
    file_handler = logging.handlers.RotatingFileHandler(
        app_log, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)
    if console and sys.stderr is not None:
        stream = logging.StreamHandler()
        stream.setFormatter(fmt)
        root.addHandler(stream)
    root.setLevel(level)

    audit = logging.getLogger(AUDIT_LOGGER)
    audit_handler = logging.handlers.RotatingFileHandler(
        logs_dir / "audit.log", maxBytes=5 * 1024 * 1024, backupCount=10, encoding="utf-8"
    )
    audit_handler.setFormatter(logging.Formatter("%(asctime)s | %(message)s", DATE_FORMAT))
    audit.addHandler(audit_handler)
    audit.setLevel(logging.INFO)

    # Bibliotecas de terceiros muito verbosas
    for noisy in ("can", "isotp", "UdsClient", "Connection", "asammdf", "cantools"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    _configured = True
    return app_log


def audit(action: str, **fields: object) -> None:
    """Registra uma operação crítica (UDS Write/Reset/Clear, Replay físico...)."""
    extra = " ".join(f"{k}={v}" for k, v in fields.items())
    logging.getLogger(AUDIT_LOGGER).info("%s %s", action, extra)
    logging.getLogger("canbus_studio").info("[AUDIT] %s %s", action, extra)
