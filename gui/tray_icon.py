"""System tray icon — minimize to background and show notifications."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QSystemTrayIcon, QMenu

from gui.app_icon import load_app_icon


class TrayIcon(QSystemTrayIcon):
    """System tray icon with context menu.

    Provides:
    - Minimize to tray
    - Show/hide main window
    - Task status at a glance
    - Balloon notifications for ticket found/booking success
    """

    show_window = Signal()
    quit_app = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)

        self.setIcon(load_app_icon())
        self.setToolTip("12306 自动抢票")

        # Context menu
        self._menu = QMenu()

        self._show_action = QAction("显示主窗口")
        self._show_action.triggered.connect(self.show_window.emit)
        self._menu.addAction(self._show_action)

        self._menu.addSeparator()

        self._status_action = QAction("活跃任务: 0")
        self._status_action.setEnabled(False)
        self._menu.addAction(self._status_action)

        self._menu.addSeparator()

        quit_action = QAction("退出 Train12306")
        quit_action.triggered.connect(self.quit_app.emit)
        self._menu.addAction(quit_action)

        self.setContextMenu(self._menu)

        # Double-click to show
        self.activated.connect(self._on_activated)

        self.show()

    def _on_activated(self, reason):
        if reason == QSystemTrayIcon.DoubleClick:
            self.show_window.emit()

    def set_task_count(self, active: int, total: int):
        """Update task count in tray menu and tooltip."""
        self._status_action.setText(f"活跃任务: {active} / 共 {total}")
        self.setToolTip(f"12306 自动抢票\n活跃任务: {active}/{total}")

    def notify(self, title: str, message: str):
        """Show a balloon notification."""
        self.showMessage(title, message, QSystemTrayIcon.Information, 5000)
