"""ANKA Personal AI Desktop Assistant entry point."""
from __future__ import annotations

import os
import sys

from PySide6.QtWidgets import QApplication

from config.settings import ConfigManager
from core.controller import AnkaController
from core.logger import setup_logging


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    start_minimized = ("--minimized" in args) or ("--tray" in args)
    setup_logging(os.getenv("ANKA_LOG_LEVEL", "INFO"))
    app = QApplication(sys.argv)
    app.setApplicationName("ANKA")
    app.setQuitOnLastWindowClosed(False)

    config_manager = ConfigManager()
    controller = AnkaController(config_manager, start_minimized=start_minimized)
    app.aboutToQuit.connect(controller.shutdown)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
