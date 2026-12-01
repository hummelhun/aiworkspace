"""Executable entry point for the PCX price-drop monitor."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from pcx_monitor.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
