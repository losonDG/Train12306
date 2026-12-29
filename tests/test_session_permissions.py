"""Authenticated session cookies must be private on disk."""

import stat
import uuid

from core.session_manager import SessionManager


def test_persisted_cookie_file_is_private_even_if_it_already_exists(tmp_path):
    manager = SessionManager(f"test-{uuid.uuid4()}")
    manager._cookie_file = tmp_path / "cookies.pkl"
    manager._cookie_file.write_bytes(b"old")
    manager._cookie_file.chmod(0o644)
    manager.session.cookies.set("auth", "value", domain=".12306.cn")

    manager.persist_cookies()

    assert stat.S_IMODE(manager._cookie_file.stat().st_mode) == 0o600
    manager.session.close()


def test_restored_session_keeps_the_official_browser_user_agent(tmp_path, monkeypatch):
    cookie_file = tmp_path / "session.pkl"
    monkeypatch.setattr(
        SessionManager, "cookie_path_for", staticmethod(lambda username: cookie_file)
    )
    first = SessionManager("test-user")
    first.session.headers["User-Agent"] = "Mac official browser test agent"
    first.session.cookies.set("auth", "value", domain=".12306.cn")
    first.persist_cookies()
    first.session.close()

    restored = SessionManager("test-user")
    assert restored.session.headers["User-Agent"] == "Mac official browser test agent"
    assert restored.session.cookies.get("auth") == "value"
    restored.session.close()
