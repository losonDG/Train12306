"""Log page — colored log viewer with filtering."""

import os
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QComboBox,
    QPushButton, QLabel, QFileDialog, QMessageBox,
)

from gui.widgets.log_widget import LogWidget
from utils.logger import log_signal


class LogPage(QWidget):
    """Log viewer page with filtering and export."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._init_ui()

        # Subscribe to log signals
        log_signal.subscribe(self._on_log_entry)

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 20)
        layout.setSpacing(14)

        # Toolbar
        toolbar = QHBoxLayout()

        toolbar.addWidget(QLabel("日志级别:"))

        self._level_filter = QComboBox()
        self._level_filter.addItems(["全部", "DEBUG", "INFO", "WARNING", "ERROR"])
        self._level_filter.currentTextChanged.connect(self._apply_filter)
        toolbar.addWidget(self._level_filter)

        toolbar.addStretch()

        clear_btn = QPushButton("清空")
        clear_btn.clicked.connect(lambda: self._log_widget.clear())
        toolbar.addWidget(clear_btn)

        export_btn = QPushButton("导出日志")
        export_btn.clicked.connect(self._export_logs)
        toolbar.addWidget(export_btn)

        layout.addLayout(toolbar)

        # Log widget
        self._log_widget = LogWidget()
        layout.addWidget(self._log_widget)

        # Load existing messages
        for entry in log_signal.get_messages():
            self._log_widget.append_log(
                entry["time"], entry["level"], entry["message"]
            )

    def _on_log_entry(self, entry: dict):
        """Handle incoming log entry from log signal."""
        level = entry.get("level", "INFO")
        # Apply filter
        current_filter = self._level_filter.currentText()
        if current_filter != "全部" and current_filter != level:
            return
        self._log_widget.append_log(
            entry.get("time", ""),
            level,
            entry.get("message", ""),
        )

    def _apply_filter(self, filter_text: str):
        """Re-apply log level filter by clearing and refilling."""
        self._log_widget.clear()
        for entry in log_signal.get_messages():
            level = entry.get("level", "INFO")
            if filter_text == "全部" or filter_text == level:
                self._log_widget.append_log(
                    entry["time"], level, entry["message"]
                )

    def _export_logs(self):
        """Export all visible log entries to a file."""
        filepath, _ = QFileDialog.getSaveFileName(
            self, "导出日志", "logs_export.txt",
            "Text Files (*.txt);;All Files (*)"
        )
        if not filepath:
            return

        try:
            with open(filepath, "w", encoding="utf-8") as f:
                for entry in log_signal.get_messages():
                    f.write(f"{entry['time']} [{entry['level']}] {entry['message']}\n")
            QMessageBox.information(self, "成功", f"日志已导出到: {filepath}")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"导出失败: {e}")
