# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Ponto de entrada congelado (PyInstaller) do CANBUS Studio."""

import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from canbus_studio.main import main

    sys.exit(main())
