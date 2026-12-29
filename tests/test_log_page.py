"""Log page behavior required for the desktop window to start."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton

from gui.log_page import LogPage
from gui.widgets.log_widget import LogWidget


def test_log_page_clear_button_clears_visible_entries():
    app = QApplication.instance() or QApplication([])
    page = LogPage()
    log_widget = page.findChild(LogWidget)
    log_widget.append_plain("test entry")

    clear_button = next(
        button for button in page.findChildren(QPushButton)
        if button.text() == "清空"
    )
    clear_button.click()

    assert log_widget.toPlainText() == ""
    page.close()
