"""PretelToolkit - Herramienta de técnico post-formateo para Windows.

Lanzador: toda la aplicación vive en el paquete preteltoolkit/.
"""
from __future__ import annotations

import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parent
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from preteltoolkit.app import main

if __name__ == "__main__":
    main()
