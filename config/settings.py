"""SettingsManager — singleton that loads config.yaml and .env."""

import os
import shutil
import sys
import yaml
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent


def _resource_dir() -> Path:
    return Path(sys._MEIPASS) if getattr(sys, "frozen", False) else BASE_DIR


def _user_dir() -> Path:
    return Path.home() / "Library" / "Application Support" / "Train12306"


class SettingsManager:
    """Application-wide configuration manager (singleton)."""

    _instance: Optional["SettingsManager"] = None

    def __new__(cls) -> "SettingsManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._loaded = False
        return cls._instance

    def __init__(self) -> None:
        if self._loaded:
            return
        self._loaded = True

        if getattr(sys, "frozen", False):
            user_dir = _user_dir()
            user_dir.mkdir(parents=True, exist_ok=True)
            config_path = user_dir / "config.yaml"
            stations_path = user_dir / "cache" / "stations.json"
            stations_path.parent.mkdir(parents=True, exist_ok=True)
            if not config_path.exists():
                shutil.copy2(_resource_dir() / "config" / "config.yaml", config_path)
            if not stations_path.exists():
                shutil.copy2(_resource_dir() / "config" / "stations.json", stations_path)
            env_path = user_dir / ".env"
            if env_path.exists():
                load_dotenv(env_path)
        else:
            env_path = BASE_DIR / ".env"
            if env_path.exists():
                load_dotenv(env_path)
            else:
                load_dotenv(BASE_DIR / ".env.example")
            config_path = BASE_DIR / "config" / "config.yaml"

        with open(config_path, "r", encoding="utf-8") as f:
            self._config: dict = yaml.safe_load(f) or {}

    # ---- Config accessors ----

    def get(self, key_path: str, default: Any = None) -> Any:
        """Get config value by dot-separated path, e.g. 'query.interval'."""
        keys = key_path.split(".")
        value = self._config
        for k in keys:
            if isinstance(value, dict):
                value = value.get(k)
                if value is None:
                    return default
            else:
                return default
        return value

    @property
    def accounts(self) -> list:
        return self.get("accounts", ["default"])

    @property
    def query_interval(self) -> float:
        return max(0.2, float(self.get("query.interval", 1.0)))

    @property
    def max_retries(self) -> int:
        """Additional definite booking failures allowed after the first attempt."""
        return max(0, int(self.get("booking.max_retries", 5)))

    @property
    def gui_theme(self) -> str:
        theme = self.get("gui.theme", "system")
        return theme if theme in {"system", "light", "dark", "starry", "ocean"} else "system"

    @property
    def config_file(self) -> Path:
        if getattr(sys, "frozen", False):
            return _user_dir() / "config.yaml"
        return BASE_DIR / "config" / "config.yaml"

    def update_booking_defaults(self, interval: float, max_retries: int) -> None:
        """Persist booking defaults in the writable config file."""
        if interval < 0.2 or max_retries < 0:
            raise ValueError("查询间隔或重试次数无效")
        self._config.setdefault("query", {})["interval"] = float(interval)
        self._config.setdefault("booking", {})["max_retries"] = int(max_retries)
        self._write_config()

    def update_gui_theme(self, theme: str) -> None:
        if theme not in {"system", "light", "dark", "starry", "ocean"}:
            raise ValueError("外观主题无效")
        self._config.setdefault("gui", {})["theme"] = theme
        self._write_config()

    def _write_config(self) -> None:
        path = self.config_file
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(
            yaml.safe_dump(self._config, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        temporary.replace(path)

    @property
    def seat_preferences(self) -> list[str]:
        return self.get("booking.seat_preferences", ["二等座", "一等座"])

    @property
    def auto_book(self) -> bool:
        return self.get("booking.auto_book", True)

    @property
    def captcha_mode(self) -> str:
        return self.get("captcha.mode", "auto_first")

    @property
    def rate_limit_rps(self) -> float:
        return float(self.get("rate_limit.requests_per_second", 3.0))

    @property
    def rate_limit_burst(self) -> int:
        return int(self.get("rate_limit.burst", 5))

    @property
    def rate_limit_penalty(self) -> float:
        return float(self.get("rate_limit.penalty_seconds", 30.0))

    # ---- Secret accessors (from .env) ----

    def account_username(self, name: str = "default") -> str:
        if name == "default":
            return os.getenv("ACCOUNT_USERNAME", "")
        return os.getenv(f"{name.upper()}_USERNAME", "")

    def account_password(self, name: str = "default") -> str:
        if name == "default":
            return os.getenv("ACCOUNT_PASSWORD", "")
        return os.getenv(f"{name.upper()}_PASSWORD", "")

    @property
    def email_enabled(self) -> bool:
        return os.getenv("EMAIL_ENABLED", "false").lower() == "true"

    @property
    def email_config(self) -> dict:
        return {
            "smtp_server": os.getenv("EMAIL_SMTP_SERVER", "smtp.qq.com"),
            "smtp_port": int(os.getenv("EMAIL_SMTP_PORT", "465")),
            "sender": os.getenv("EMAIL_SENDER", ""),
            "password": os.getenv("EMAIL_PASSWORD", ""),
            "receiver": os.getenv("EMAIL_RECEIVER", ""),
        }

    @property
    def wechat_enabled(self) -> bool:
        return os.getenv("WECHAT_ENABLED", "false").lower() == "true"

    @property
    def wechat_config(self) -> dict:
        return {
            "platform": os.getenv("WECHAT_PLATFORM", "serverchan"),
            "token": os.getenv("WECHAT_TOKEN", ""),
        }

    # ---- Data paths ----

    @property
    def base_dir(self) -> Path:
        return _resource_dir()

    @property
    def data_dir(self) -> Path:
        return _user_dir() if getattr(sys, "frozen", False) else BASE_DIR / "data"

    @property
    def cookies_dir(self) -> Path:
        return self.data_dir / "cookies"

    @property
    def logs_dir(self) -> Path:
        if getattr(sys, "frozen", False):
            return Path.home() / "Library" / "Logs" / "Train12306"
        return self.data_dir / "logs"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def tasks_file(self) -> Path:
        return self.data_dir / "tasks.json"

    @property
    def stations_file(self) -> Path:
        if getattr(sys, "frozen", False):
            return self.cache_dir / "stations.json"
        return BASE_DIR / "config" / "stations.json"


# Global singleton
settings = SettingsManager()
