"""Custom status bar for the main window."""

from PySide6.QtCore import QTimer
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QApplication, QStatusBar, QLabel, QProgressBar,
)


class StatusBar(QStatusBar):
    """Application status bar with connection indicator and task info."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._positive_status = False

        # Connection indicator
        self._connection_label = QLabel("● 未连接")
        self._connection_label.setStyleSheet("font-weight: 600;")
        self._connection_label.setContentsMargins(8, 0, 16, 0)
        self.addPermanentWidget(self._connection_label)
        app = QApplication.instance()
        if app is not None:
            app.styleHints().colorSchemeChanged.connect(self._on_color_scheme_changed)

        # Last query time
        self._last_query_label = QLabel("")
        self.addPermanentWidget(self._last_query_label)

        # Task count
        self._task_count_label = QLabel("活跃任务: 0")
        self._task_count_label.setContentsMargins(0, 0, 16, 0)
        self.addPermanentWidget(self._task_count_label)

        # Progress bar (hidden by default)
        self._progress = QProgressBar()
        self._progress.setMaximumWidth(150)
        self._progress.setMaximumHeight(16)
        self._progress.setVisible(False)
        self.addPermanentWidget(self._progress)

    def set_connected(self, connected: bool):
        self._positive_status = connected
        if connected:
            self._connection_label.setText("● 已连接")
        else:
            self._connection_label.setText("● 未连接")
        self._refresh_connection_color()

    def set_login_status(self, logged_in: bool, username: str = ""):
        self._positive_status = logged_in
        if logged_in:
            self._connection_label.setText(f"● 已登录 ({username})")
        else:
            self._connection_label.setText("● 未登录")
        self._refresh_connection_color()

    def _refresh_connection_color(self, *_args):
        if self._positive_status:
            dark = QApplication.palette().color(QPalette.Window).lightness() < 128
            green = "#30d158" if dark else "#248a3d"
            self._connection_label.setStyleSheet(f"font-weight: 600; color: {green};")
        else:
            self._connection_label.setStyleSheet("font-weight: 600;")

    def _on_color_scheme_changed(self, *_args):
        QTimer.singleShot(0, self._refresh_connection_color)

    def set_last_query(self, time_str: str):
        self._last_query_label.setText(f"上次查询: {time_str}")

    def set_task_count(self, count: int):
        self._task_count_label.setText(f"活跃任务: {count}")

    def show_progress(self, show: bool = True):
        self._progress.setVisible(show)
        if show:
            self._progress.setRange(0, 0)  # indeterminate
        else:
            self._progress.setRange(0, 100)
            self._progress.setValue(0)

    def set_progress(self, value: int, max_value: int = 100):
        self._progress.setVisible(True)
        self._progress.setRange(0, max_value)
        self._progress.setValue(value)
        if value >= max_value:
            self._progress.setVisible(False)
