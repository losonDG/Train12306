"""Main window — application shell with tab container, menu, status bar, and tray."""

from datetime import datetime
import sys

from PySide6.QtCore import Qt, QTimer, Slot
from PySide6.QtGui import QAction, QKeySequence, QCloseEvent
from PySide6.QtWidgets import (
    QMainWindow, QTabWidget, QMenuBar, QMenu,
    QMessageBox, QApplication, QFileDialog,
)

from config.settings import settings
from utils.station_parser import StationParser
from utils.logger import setup_logging, log_signal
from core.monitor.ticket_monitor import TicketMonitor
from core.notification.factory import create_notifiers
from gui.login_page import LoginPage
from gui.query_page import QueryPage
from gui.task_page import TaskPage
from gui.order_page import OrderPage
from gui.settings_page import SettingsPage
from gui.log_page import LogPage
from gui.widgets.status_bar import StatusBar
from gui.tray_icon import TrayIcon
from gui.app_icon import load_app_icon


class MainWindow(QMainWindow):
    """Top-level application window."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Train12306")
        self.setWindowIcon(load_app_icon())

        # Initialize core services
        self._station_parser = StationParser()
        self._station_parser.load()
        self._ticket_monitor = TicketMonitor(self._station_parser)
        self._notifiers = create_notifiers()

        # Setup logging
        setup_logging()

        # Build UI
        self._init_menu_bar()
        self._init_status_bar()
        self._init_central_tabs()
        self._init_tray()
        self._connect_signals()
        self._fit_to_desktop()
        if getattr(sys, "frozen", False):
            QTimer.singleShot(0, self._login_page.start_restore)

        # Timer for status updates
        self._status_timer = QTimer()
        self._status_timer.timeout.connect(self._update_status)
        self._status_timer.start(2000)  # every 2 seconds

    def _fit_to_desktop(self):
        """Keep the initial window above the Dock and within the usable screen."""
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        side_margin = 16
        top_margin = 16
        bottom_margin = min(96, available.height() // 8)
        width = min(settings.get("gui.window_width", 1200), available.width() - 2 * side_margin)
        height = min(
            settings.get("gui.window_height", 850),
            available.height() - top_margin - bottom_margin,
        )
        self.resize(max(1, width), max(1, height))
        self.move(
            available.left() + (available.width() - self.width()) // 2,
            available.top() + top_margin,
        )

    # ==================== Menu Bar ====================

    def _init_menu_bar(self):
        menubar = self.menuBar()

        # File menu
        file_menu = menubar.addMenu("文件(&F)")

        export_action = QAction("导出日志...", self)
        export_action.triggered.connect(self._export_logs)
        file_menu.addAction(export_action)

        file_menu.addSeparator()

        quit_action = QAction("退出(&Q)", self)
        quit_action.setShortcut(QKeySequence.Quit)
        quit_action.triggered.connect(self._quit_app)
        file_menu.addAction(quit_action)

        # Tools menu
        tools_menu = menubar.addMenu("工具(&T)")

        clear_cache = QAction("清除缓存...", self)
        clear_cache.triggered.connect(self._clear_cache)
        tools_menu.addAction(clear_cache)

        test_conn = QAction("测试网络连接", self)
        test_conn.triggered.connect(self._test_connection)
        tools_menu.addAction(test_conn)

        # Help menu
        help_menu = menubar.addMenu("帮助(&H)")

        about_action = QAction("关于", self)
        about_action.triggered.connect(self._show_about)
        help_menu.addAction(about_action)

    # ==================== Status Bar ====================

    def _init_status_bar(self):
        self._status_bar = StatusBar()
        self.setStatusBar(self._status_bar)
        self._status_bar.set_connected(False)

    # ==================== Central Tabs ====================

    def _init_central_tabs(self):
        self._tab_widget = QTabWidget()
        self._tab_widget.setDocumentMode(True)

        # Tab 0: Login
        self._login_page = LoginPage()
        self._tab_widget.addTab(self._login_page, "登录")

        # Tab 1: Query
        self._query_page = QueryPage(self._station_parser)
        self._tab_widget.addTab(self._query_page, "查票")

        # Tab 2: Tasks
        self._task_page = TaskPage(self._station_parser, self._ticket_monitor)
        self._task_page.set_notifiers(self._notifiers)
        self._tab_widget.addTab(self._task_page, "任务")

        # Tab 3: Orders
        self._order_page = OrderPage()
        self._tab_widget.addTab(self._order_page, "订单")

        # Tab 4: Settings
        self._settings_page = SettingsPage()
        self._tab_widget.addTab(self._settings_page, "设置")

        # Tab 5: Logs
        self._log_page = LogPage()
        self._tab_widget.addTab(self._log_page, "日志")

        self.setCentralWidget(self._tab_widget)

    # ==================== System Tray ====================

    def _init_tray(self):
        self._tray = TrayIcon()
        self._tray.show_window.connect(self._show_from_tray)
        self._tray.quit_app.connect(self._quit_app)

    # ==================== Signal Wiring ====================

    def _connect_signals(self):
        # Login success → propagate API client to other pages
        self._login_page.login_success.connect(self._on_login_success)
        self._login_page.logged_out.connect(self._on_logged_out)
        self._settings_page.query_interval_changed.connect(self._task_page.set_default_interval)
        self._query_page.quick_task_requested.connect(self._on_quick_task_requested)

        # Monitor events → status bar
        self._ticket_monitor.task_added.connect(
            lambda _: self._status_bar.set_task_count(self._ticket_monitor.active_count)
        )
        self._ticket_monitor.task_removed.connect(
            lambda _: self._status_bar.set_task_count(self._ticket_monitor.active_count)
        )

        # Task events → tray notifications
        self._ticket_monitor.monitor_log.connect(self._on_monitor_log)

    # ==================== Slots ====================

    @Slot(str)
    def _on_login_success(self, username: str):
        """Propagate API client to all pages that need it."""
        api = self._login_page.api_client
        session_mgr = self._login_page.session_manager

        self._query_page.set_api(api)
        self._order_page.set_api(api)
        self._task_page.set_api(api)
        self._ticket_monitor.set_authenticated_session(session_mgr)
        self._status_bar.set_login_status(True, username)

        # Switch to query tab
        self._tab_widget.setCurrentIndex(1)

    def _on_logged_out(self):
        self._ticket_monitor.stop_all()
        self._ticket_monitor.set_authenticated_session(None)
        self._query_page.set_api(None)
        self._order_page.set_api(None)
        self._task_page.set_api(None)
        self._status_bar.set_login_status(False)

    @Slot(object)
    def _on_quick_task_requested(self, config):
        if self._task_page.add_quick_task(config):
            self._tab_widget.setCurrentWidget(self._task_page)
            QMessageBox.information(
                self, "任务已创建",
                f"任务 [{config.task_name}] 已保存，当前未启动。"
                "请在任务页检查配置后点击 [开始抢票]。",
            )

    @Slot(str, str)
    def _on_monitor_log(self, task_id: str, message: str):
        """Show tray notifications for important monitor events."""
        if "订票成功" in message:
            self._tray.notify("订票成功", message)
        elif "发现" in message and "有票" in message:
            self._tray.notify("发现车票", message)

    def _update_status(self):
        """Periodic status bar update."""
        self._status_bar.set_last_query(datetime.now().strftime("%H:%M:%S"))
        if self._ticket_monitor:
            self._status_bar.set_task_count(self._ticket_monitor.active_count)
            # Update tray count
            self._tray.set_task_count(
                self._ticket_monitor.active_count,
                self._ticket_monitor.task_count,
            )

    # ==================== Actions ====================

    def _export_logs(self):
        """Export logs to file."""
        filepath, _ = QFileDialog.getSaveFileName(
            self, "导出日志", "logs_export.txt",
            "Text Files (*.txt);;All Files (*)"
        )
        if filepath:
            try:
                with open(filepath, "w", encoding="utf-8") as f:
                    for entry in log_signal.get_messages():
                        f.write(f"{entry['time']} [{entry['level']}] "
                                f"{entry['message']}\n")
                QMessageBox.information(self, "成功", f"日志已导出到: {filepath}")
            except Exception as e:
                QMessageBox.critical(self, "错误", f"导出失败: {e}")

    def _clear_cache(self):
        reply = QMessageBox.question(
            self, "确认",
            "确定清除所有缓存数据吗？\n(包括登录状态、Cookie、车站缓存)",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            import shutil
            import os
            cache_dir = settings.cache_dir
            cookies_dir = settings.cookies_dir
            if cache_dir.exists():
                shutil.rmtree(cache_dir)
                cache_dir.mkdir(parents=True, exist_ok=True)
            if cookies_dir.exists():
                shutil.rmtree(cookies_dir)
                cookies_dir.mkdir(parents=True, exist_ok=True)
            QMessageBox.information(self, "成功", "缓存已清除")

    def _test_connection(self):
        try:
            from core.api_client import APIClient
            from core.session_manager import SessionManager
            sm = SessionManager("test")
            api = APIClient(sm)
            if api.test_connection():
                self._status_bar.set_connected(True)
                QMessageBox.information(self, "成功", "12306 连接正常")
            else:
                self._status_bar.set_connected(False)
                QMessageBox.warning(self, "警告", "无法连接到12306，请检查网络")
        except Exception as e:
            self._status_bar.set_connected(False)
            QMessageBox.critical(self, "错误", f"连接测试失败: {e}")

    def _show_about(self):
        QMessageBox.about(
            self, "关于 Train12306",
            "<h2>Train12306</h2>"
            "<p>查票、管理抢票任务与查看订单的 macOS 桌面应用。</p>"
            "<p>通过 12306 官网完成登录；任务由用户在任务页启动。</p>"
            "<p>铁路 12306 服务热线：12306</p>"
        )

    def _show_from_tray(self):
        """Show window from system tray."""
        self.showNormal()
        self.activateWindow()
        self.raise_()

    def _quit_app(self):
        """Gracefully shut down the application."""
        # Stop all tasks
        if self._ticket_monitor:
            self._ticket_monitor.stop_all()
        self._task_page.shutdown()
        self._login_page.shutdown()

        # Hide tray
        if self._tray:
            self._tray.hide()

        QApplication.quit()

    # ==================== Window Events ====================

    def closeEvent(self, event: QCloseEvent):
        """Handle window close — minimize to tray or quit."""
        if settings.get("gui.minimize_to_tray", True) and self._tray:
            self.hide()
            event.ignore()
        else:
            self._quit_app()
