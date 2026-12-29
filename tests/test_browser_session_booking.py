"""A booking task must use the session established in the desktop login."""

import os
import uuid

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.booking.booking_engine import BookingEngine, TaskConfig
from core.session_manager import SessionManager
from utils.station_parser import StationParser


def test_session_fork_copies_authenticated_browser_cookies():
    manager = SessionManager(f"test-{uuid.uuid4()}")
    manager.session.cookies.set("auth", "value", domain=".12306.cn")
    manager.session.headers["User-Agent"] = "QtWebEngine-test"

    fork = manager.fork()

    assert fork.username == manager.username
    assert fork.session.cookies.get("auth") == "value"
    assert fork.session.headers["User-Agent"] == "QtWebEngine-test"
    assert fork.session is not manager.session
    fork.session.close()
    manager.session.close()


def test_booking_engine_checks_browser_session_before_any_legacy_login(monkeypatch):
    manager = SessionManager(f"test-{uuid.uuid4()}")
    manager.session.cookies.set("auth", "value", domain=".12306.cn")
    engine = BookingEngine(TaskConfig(task_id="test"), StationParser(), authenticated_session=manager)
    monkeypatch.setattr(SessionManager, "check_login_status", lambda self: True)

    engine._init_components()

    assert engine._do_login()
    assert engine._session_mgr.username == manager.username
    assert engine._session_mgr.session.cookies.get("auth") == "value"
    engine._session_mgr.session.close()
    manager.session.close()


def test_expired_browser_session_does_not_retry_old_captcha(monkeypatch):
    manager = SessionManager(f"test-{uuid.uuid4()}")
    engine = BookingEngine(TaskConfig(task_id="test"), StationParser(), authenticated_session=manager)
    monkeypatch.setattr(SessionManager, "check_login_status", lambda self: False)

    engine._init_components()

    assert not engine._do_login()
    engine._session_mgr.session.close()
    manager.session.close()
