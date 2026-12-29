"""Session lifecycle management for 12306 accounts.

Owns a requests.Session with cookie persistence, header management,
and login state tracking.
"""

import hashlib
import os
import pickle
import time
from pathlib import Path
from typing import Optional

import requests
from lxml import html
from loguru import logger

from config.settings import settings


# Realistic Chrome-like User-Agent on Windows
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0.0.0 Safari/537.36"
)

BASE_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
}


class SessionManager:
    """Manages a requests.Session for one 12306 account.

    Handles:
    - Cookie persistence (pickle to disk)
    - Base headers (User-Agent, Referer tracking)
    - Login state detection
    - Session initialization (RAIL_EXPIRATION, RAIL_DEVICEID)
    """

    def __init__(self, username: str):
        self.username = username
        self.account_hash = hashlib.sha256(username.encode()).hexdigest()[:16]
        self.session = requests.Session()
        self.session.headers.update(BASE_HEADERS)

        self._is_logged_in: bool = False
        self._rail_expiration: str = ""
        self._rail_deviceid: str = ""
        self._last_referer: str = ""
        self._cookie_file = self.cookie_path_for(username)

        # Load persisted cookies if available
        self._load_cookies()

    @staticmethod
    def cookie_path_for(username: str) -> Path:
        account_hash = hashlib.sha256(username.encode()).hexdigest()[:16]
        return settings.cookies_dir / f"{account_hash}.pkl"

    # ---- Cookie Persistence ----

    def _load_cookies(self):
        """Load cookies from disk into the session."""
        if self._cookie_file.exists():
            try:
                with open(self._cookie_file, "rb") as f:
                    saved = pickle.load(f)
                # Older versions stored only the cookie list.
                cookies = saved.get("cookies", []) if isinstance(saved, dict) else saved
                if isinstance(saved, dict):
                    user_agent = saved.get("user_agent")
                    if isinstance(user_agent, str) and user_agent:
                        self.session.headers["User-Agent"] = user_agent
                for cookie in cookies:
                    self.session.cookies.set_cookie(cookie)
                logger.info(f"Loaded {len(cookies)} cookies for {self.username}")
            except Exception as e:
                logger.warning(f"Failed to load cookies: {e}")
                # Delete corrupted cookie file
                self._cookie_file.unlink(missing_ok=True)

    def persist_cookies(self):
        """Save session cookies to disk."""
        self._cookie_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            cookies = list(self.session.cookies)
            fd = os.open(self._cookie_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as f:
                pickle.dump({
                    "cookies": cookies,
                    "user_agent": self.session.headers.get("User-Agent", USER_AGENT),
                }, f, protocol=pickle.HIGHEST_PROTOCOL)
            logger.debug(f"Persisted {len(cookies)} cookies")
        except Exception as e:
            logger.error(f"Failed to persist cookies: {e}")

    def clear_cookies(self):
        """Clear all cookies and delete persisted file."""
        self.session.cookies.clear()
        self._cookie_file.unlink(missing_ok=True)
        self._is_logged_in = False
        logger.info("Cookies cleared")

    # ---- Session Initialization ----

    def init_session(self) -> bool:
        """Initialize the 12306 session.

        GET /otn/login/init to extract RAIL_EXPIRATION and RAIL_DEVICEID
        which are required hidden form fields on every subsequent POST.

        Returns:
            True if initialization succeeded.
        """
        url = "https://kyfw.12306.cn/otn/login/init"
        try:
            resp = self.session.get(url, timeout=10)
            resp.raise_for_status()

            tree = html.fromstring(resp.text)
            # Extract hidden form fields
            rail_exp = tree.xpath('//input[@id="RAIL_EXPIRATION"]/@value')
            rail_dev = tree.xpath('//input[@id="RAIL_DEVICEID"]/@value')

            if rail_exp:
                self._rail_expiration = rail_exp[0]
            if rail_dev:
                self._rail_deviceid = rail_dev[0]

            self._last_referer = url
            logger.info(f"Session initialized. RAIL_DEVICEID={self._rail_deviceid[:20]}...")
            return True
        except requests.RequestException as e:
            logger.error(f"Failed to initialize session: {e}")
            return False

    # ---- Login State ----

    def check_login_status(self) -> bool:
        """Check if current session is logged in.

        GET /otn/login/conf — check data.is_login == "Y"
        """
        url = "https://kyfw.12306.cn/otn/login/conf"
        try:
            resp = self.session.post(url, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            self._is_logged_in = data.get("data", {}).get("is_login") == "Y"
            if self._is_logged_in:
                self._last_referer = url
            return self._is_logged_in
        except Exception as e:
            logger.error(f"Login status check failed: {e}")
            self._is_logged_in = False
            return False

    def mark_logged_in(self):
        """Explicitly mark session as logged in."""
        self._is_logged_in = True
        self.persist_cookies()

    def mark_logged_out(self):
        """Explicitly mark session as logged out."""
        self._is_logged_in = False

    def fork(self) -> "SessionManager":
        """Give a background task its own copy of the current web session."""
        other = SessionManager(self.username)
        other.session.cookies.clear()
        other.session.cookies.update(self.session.cookies)
        other.session.headers.update(self.session.headers)
        other._is_logged_in = self._is_logged_in
        other._last_referer = self._last_referer
        return other

    @property
    def is_logged_in(self) -> bool:
        return self._is_logged_in

    @property
    def rail_expiration(self) -> str:
        return self._rail_expiration

    @property
    def rail_deviceid(self) -> str:
        return self._rail_deviceid

    @property
    def last_referer(self) -> str:
        return self._last_referer

    def update_referer(self, url: str):
        """Update the last referer URL for proper Referer chain."""
        self._last_referer = url

    # ---- Request Helpers ----

    def get_headers(self, referer: str = None, extra: dict = None) -> dict:
        """Build headers for a request with proper Referer chain.

        Args:
            referer: Optional specific referer URL. Defaults to last_referer.
            extra: Extra headers to merge.
        """
        headers = {}
        ref = referer or self._last_referer or "https://kyfw.12306.cn/otn/"
        headers["Referer"] = ref
        if extra:
            headers.update(extra)
        return headers

    def close(self):
        """Persist cookies and close the session."""
        self.persist_cookies()
        self.session.close()
        logger.info(f"Session closed for {self.username}")
