"""Native-looking log viewer that follows the system appearance."""

from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QPlainTextEdit


class LogWidget(QPlainTextEdit):
    """Scrollable log viewer with a platform monospace font."""

    MAX_BLOCK_COUNT = 10000  # Keep last 10K lines

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setMaximumBlockCount(self.MAX_BLOCK_COUNT)

        self.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))

    def append_log(self, time_str: str, level: str, message: str):
        """Append one log entry in the current system colors."""
        self.appendPlainText(f"{time_str}  [{level}] {message}")

    def append_plain(self, text: str):
        """Append plain text."""
        self.appendPlainText(text)

    def clear_logs(self):
        """Clear all log entries."""
        self.clear()
