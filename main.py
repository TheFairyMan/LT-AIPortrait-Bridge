"""Entry point for LT-AIPortrait-Bridge standalone PySide6 desktop app."""
from __future__ import annotations

import sys
from pathlib import Path

# Ensure AIPortrait-Bridge root is importable when launched from any CWD.
APP_ROOT = Path(__file__).resolve().parent
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from PySide6.QtWidgets import QApplication

from app.config_store import ConfigStore
from app.ui.main_window import MainWindow
from app.ui.styles import APP_STYLESHEET


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("LT-AIPortrait-Bridge")
    app.setStyleSheet(APP_STYLESHEET)

    config = ConfigStore()
    config.ensure_default_file()

    window = MainWindow(config)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
