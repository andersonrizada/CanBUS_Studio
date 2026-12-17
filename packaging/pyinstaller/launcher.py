"""Ponto de entrada congelado (PyInstaller) do CANBUS Studio."""

import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from canbus_studio.main import main

    sys.exit(main())
