"""The desktop login uses a verified official 12306 browser session."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtNetwork import QNetworkCookie
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton
from requests.cookies import RequestsCookieJar

from gui.login_page import LoginPage
from gui.official_login_dialog import copy_official_cookie, verify_official_session


def make_cookie(name, value, domain, path="/"):
    cookie = QNetworkCookie(name.encode(), value.encode())
    cookie.setDomain(domain)
    cookie.setPath(path)
    return cookie


def test_only_12306_cookies_enter_the_app_session():
    jar = RequestsCookieJar()

    assert copy_official_cookie(make_cookie("ticket", "valid", ".12306.cn"), jar)
    assert not copy_official_cookie(make_cookie("other", "secret", ".not12306.cn"), jar)
    assert not copy_official_cookie(make_cookie("empty", "secret", ""), jar)

    assert [(cookie.name, cookie.value) for cookie in jar] == [("ticket", "valid")]


def test_login_page_uses_official_browser_instead_of_old_image_captcha():
    QApplication.instance() or QApplication([])
    page = LoginPage()
    buttons = [button.text() for button in page.findChildren(QPushButton)]

    assert "在 12306 官网登录" in buttons
    assert "获取验证码" not in buttons
    assert not any(field.echoMode() == QLineEdit.Password for field in page.findChildren(QLineEdit))


def test_only_official_login_status_can_verify_session(monkeypatch):
    from gui import official_login_dialog

    class FakeSession:
        def __init__(self):
            self.headers = {}
            self.cookies = RequestsCookieJar()
            self.login_status = "N"

        def post(self, url, timeout):
            assert url == "https://kyfw.12306.cn/otn/login/conf"
            assert self.cookies.get("auth") == "value"
            assert self.headers["User-Agent"] == "QtWebEngine-test"
            return self

        def raise_for_status(self):
            pass

        def json(self):
            return {"data": {"is_login": self.login_status}}

        def close(self):
            pass

    fake = FakeSession()
    monkeypatch.setattr(official_login_dialog.requests, "Session", lambda: fake)
    jar = RequestsCookieJar()
    jar.set("auth", "value", domain=".12306.cn")

    assert not verify_official_session(jar, "QtWebEngine-test", {})
    fake.login_status = "Y"
    assert verify_official_session(jar, "QtWebEngine-test", {})
