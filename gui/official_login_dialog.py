"""Log in on the official 12306 website and reuse only its session cookies."""

import requests
from requests.cookies import RequestsCookieJar

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtNetwork import QNetworkCookie
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout


LOGIN_URL = "https://kyfw.12306.cn/otn/resources/login.html"
LOGIN_STATUS_URL = "https://kyfw.12306.cn/otn/login/conf"


def is_official_domain(domain: str) -> bool:
    domain = domain.lstrip(".").lower()
    return domain == "12306.cn" or domain.endswith(".12306.cn")


def copy_official_cookie(cookie: QNetworkCookie, jar: RequestsCookieJar) -> bool:
    """Copy one 12306 cookie without touching cookies from other sites."""
    domain = cookie.domain()
    if not domain or not is_official_domain(domain):
        return False
    jar.set(
        bytes(cookie.name()).decode("utf-8"),
        bytes(cookie.value()).decode("utf-8"),
        domain=domain,
        path=cookie.path() or "/",
        secure=cookie.isSecure(),
    )
    return True


def verify_official_session(cookies: RequestsCookieJar, user_agent: str, headers: dict) -> bool:
    """Ask 12306 whether this exact browser session is logged in."""
    session = requests.Session()
    session.headers.update(headers)
    session.headers["User-Agent"] = user_agent
    session.headers["Referer"] = "https://kyfw.12306.cn/otn/view/index.html"
    session.cookies.update(cookies)
    try:
        response = session.post(LOGIN_STATUS_URL, timeout=5)
        response.raise_for_status()
        return response.json().get("data", {}).get("is_login") == "Y"
    finally:
        session.close()


class OfficialPage(QWebEnginePage):
    """Keep top-level navigation on the official 12306 domain."""

    def acceptNavigationRequest(self, url, navigation_type, is_main_frame):
        if is_main_frame and url.scheme() not in ("about", "https"):
            return False
        if is_main_frame and url.scheme() == "https" and not is_official_domain(url.host()):
            return False
        return super().acceptNavigationRequest(url, navigation_type, is_main_frame)


class OfficialLoginDialog(QDialog):
    """The user completes password and second-factor steps inside 12306."""

    def __init__(self, session_manager, parent=None):
        super().__init__(parent)
        self._session_manager = session_manager
        self._cookies = RequestsCookieJar()
        self._verified = False
        self.setWindowTitle("12306 官方网页登录")
        self.resize(1050, 800)

        layout = QVBoxLayout(self)
        self._status = QLabel("请在官方页面完成登录；程序只接收 12306 的会话 Cookie。")
        self._status.setWordWrap(True)
        layout.addWidget(self._status)

        # The profile must outlive its QWebEnginePage. QApplication owns it until exit.
        self._profile = QWebEngineProfile(QApplication.instance())
        store = self._profile.cookieStore()
        store.cookieAdded.connect(self._on_cookie_added)
        store.cookieRemoved.connect(self._on_cookie_removed)
        self._view = QWebEngineView(self)
        self._page = OfficialPage(self._profile, self._view)
        self._view.setPage(self._page)
        self._view.loadFinished.connect(self._on_load_finished)
        layout.addWidget(self._view)

        controls = QHBoxLayout()
        check_button = QPushButton("检查登录状态")
        check_button.clicked.connect(self.check_login_status)
        controls.addWidget(check_button)
        controls.addStretch()
        cancel_button = QPushButton("取消")
        cancel_button.clicked.connect(self.reject)
        controls.addWidget(cancel_button)
        layout.addLayout(controls)

        self._view.setUrl(QUrl(LOGIN_URL))

    @property
    def verified(self) -> bool:
        return self._verified

    def _on_cookie_added(self, cookie: QNetworkCookie):
        copy_official_cookie(cookie, self._cookies)

    def _on_cookie_removed(self, cookie: QNetworkCookie):
        if not is_official_domain(cookie.domain()):
            return
        try:
            self._cookies.clear(
                domain=cookie.domain(),
                path=cookie.path() or "/",
                name=bytes(cookie.name()).decode("utf-8"),
            )
        except KeyError:
            pass

    def _on_load_finished(self, ok: bool):
        if not ok:
            self._status.setText("官方页面加载失败，请检查网络连接。")
            return
        url = self._view.url()
        if url.host() == "kyfw.12306.cn" and url.path().startswith("/otn/view/"):
            QTimer.singleShot(300, self.check_login_status)

    def check_login_status(self):
        """Verify the copied cookies with 12306 before accepting the dialog."""
        if not self._cookies:
            self._status.setText("尚未收到登录会话，请先在官网页面完成登录。")
            return
        self._status.setText("正在向 12306 核实登录状态…")
        try:
            verified = verify_official_session(
                self._cookies,
                self._profile.httpUserAgent(),
                self._session_manager.session.headers,
            )
        except (requests.RequestException, ValueError) as exc:
            self._status.setText(f"登录状态检查失败：{exc}")
            return

        if not verified:
            self._status.setText("官网验证尚未完成。完成后可点击“检查登录状态”。")
            return

        self._session_manager.session.cookies.clear()
        self._session_manager.session.cookies.update(self._cookies)
        self._session_manager.session.headers["User-Agent"] = self._profile.httpUserAgent()
        self._session_manager.mark_logged_in()
        self._verified = True
        self.accept()
