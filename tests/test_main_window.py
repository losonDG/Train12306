"""Desktop startup smoke test."""

import os
import uuid
from copy import deepcopy
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox, QScrollArea

from gui.main_window import MainWindow
from core.session_manager import SessionManager
from config.settings import SettingsManager, settings


def test_main_window_creates_all_tabs():
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.show()
    app.processEvents()

    assert window.windowTitle() == "Train12306"
    assert not window.windowIcon().isNull()
    assert not window._tray.icon().isNull()
    assert window.centralWidget().count() == 6
    assert all("候补" not in window.centralWidget().tabText(i)
               for i in range(window.centralWidget().count()))
    assert window.isVisible()

    window._tray.hide()
    window.deleteLater()


def test_main_window_fits_desktop_and_task_actions_remain_scrollable():
    app = QApplication.instance() or QApplication([])
    available = app.primaryScreen().availableGeometry()
    window = MainWindow()
    window.show()
    window._tab_widget.setCurrentIndex(2)
    window._task_page._show_new_task_dialog()
    app.processEvents()

    assert window.frameGeometry().right() <= available.right()
    assert window.frameGeometry().bottom() <= available.bottom() - 24
    detail_scroll = window._task_page._detail_stack.widget(1)
    assert isinstance(detail_scroll, QScrollArea)
    assert detail_scroll.verticalScrollBar().maximum() > 0
    detail_scroll.ensureWidgetVisible(window._task_page._save_btn)
    app.processEvents()
    assert window._task_page._save_btn.visibleRegion().isEmpty() is False

    window._tray.hide()
    window.deleteLater()


def test_verified_login_reaches_booking_monitor_and_logout_clears_it():
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    manager = SessionManager(f"test-{uuid.uuid4()}")
    window._login_page._session_mgr = manager
    window._login_page._api = SimpleNamespace(get_passenger_list=lambda: [])

    window._on_login_success(manager.username)

    assert window._ticket_monitor._authenticated_session is manager
    assert window._query_page._api is window._login_page.api_client
    assert window._tab_widget.currentIndex() == 1

    window._login_page._do_logout()

    assert window._ticket_monitor._authenticated_session is None
    assert window._query_page._api is None
    window._tray.hide()
    window.deleteLater()


def test_settings_can_set_default_task_interval_to_0_2(monkeypatch, tmp_path):
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    monkeypatch.setattr(QMessageBox, "information", lambda *args: None)
    monkeypatch.setattr(settings, "_config", deepcopy(settings._config))
    monkeypatch.setattr(
        SettingsManager, "config_file", property(lambda self: tmp_path / "config.yaml")
    )

    window._settings_page._interval_spin.setValue(0.2)
    window._settings_page._save_settings()

    assert window._task_page._interval_spin.value() == 0.2
    window._tray.hide()
    window.deleteLater()
