"""Saved cookies are checked with 12306 before the UI reports login."""

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from gui import login_page


def test_valid_saved_session_is_restored_after_official_check(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    cookie = tmp_path / "session.pkl"
    cookie.write_bytes(b"saved")
    verified = []

    class FakeManager:
        @staticmethod
        def cookie_path_for(username):
            return cookie

        def __init__(self, username):
            self.username = username
            self.session = SimpleNamespace(cookies=[object()], close=lambda: None)

        def check_login_status(self):
            verified.append(self.username)
            return True

    monkeypatch.setattr(login_page, "SessionManager", FakeManager)
    page = login_page.LoginPage()
    page._username_input.setText("saved-user")
    emitted = []
    page.login_success.connect(emitted.append)
    page.start_restore()
    thread = page._restore_thread
    thread.wait(1000)
    app.processEvents()

    assert verified == ["saved-user"]
    assert emitted == ["saved-user"]
    assert page.is_logged_in
    assert page.api_client is not None
    page.deleteLater()


def test_expired_saved_session_never_reports_logged_in(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    cookie = tmp_path / "session.pkl"
    cookie.write_bytes(b"saved")

    class FakeManager:
        @staticmethod
        def cookie_path_for(username):
            return cookie

        def __init__(self, username):
            self.username = username
            self.session = SimpleNamespace(cookies=[object()], close=lambda: None)

        def check_login_status(self):
            return False

    monkeypatch.setattr(login_page, "SessionManager", FakeManager)
    page = login_page.LoginPage()
    page._username_input.setText("saved-user")
    emitted = []
    page.login_success.connect(emitted.append)
    page.start_restore()
    page._restore_thread.wait(1000)
    app.processEvents()

    assert not page.is_logged_in
    assert emitted == []
    assert "已过期" in page._status_detail.text()
    page.deleteLater()
