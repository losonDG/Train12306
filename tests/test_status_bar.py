"""Login indicator colors follow status and macOS appearance."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from gui.widgets.status_bar import StatusBar


def test_login_indicator_is_green_and_logout_uses_system_text():
    app = QApplication.instance() or QApplication([])
    original = app.palette()
    try:
        light = QPalette(original)
        light.setColor(QPalette.Window, QColor("#f5f5f5"))
        app.setPalette(light)

        bar = StatusBar()
        bar.set_login_status(True, "demo")
        assert "#248a3d" in bar._connection_label.styleSheet()

        dark = QPalette(original)
        dark.setColor(QPalette.Window, QColor("#252525"))
        app.setPalette(dark)
        bar._refresh_connection_color()
        assert "#30d158" in bar._connection_label.styleSheet()

        bar.set_login_status(False)
        assert bar._connection_label.text() == "● 未登录"
        assert "color:" not in bar._connection_label.styleSheet()
        bar.deleteLater()
    finally:
        app.setPalette(original)
