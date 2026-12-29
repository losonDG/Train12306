"""Load the app icon in source runs and PyInstaller bundles."""

import sys
from pathlib import Path

from PySide6.QtGui import QIcon


def load_app_icon() -> QIcon:
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    return QIcon(str(root / "assets" / "app_icon.png"))
