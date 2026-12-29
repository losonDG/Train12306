"""Centralized logging configuration using loguru."""

import sys
import re
from pathlib import Path

from loguru import logger

from config.settings import settings


def _sensitive_filter(record: dict) -> bool:
    """Redact sensitive data (passwords, ID numbers) from log messages."""
    if "message" in record:
        msg = record["message"]
        # Mask ID numbers: keep first 3 and last 4 chars
        msg = re.sub(r'(身份证|ID)\s*[:：]\s*"?(\d{3})\d+(\d{4})"?',
                     r'\1: \2****\3', str(msg))
        # Mask passwords
        msg = re.sub(r'(password|密码|pass)\s*[:=]\s*"?[^"&\s]+"?',
                     r'\1: ***', str(msg), flags=re.IGNORECASE)
        record["message"] = msg
    return True


def setup_logging():
    """Configure loguru with file rotation and GUI bridge."""
    # Remove default handler
    logger.remove()

    # Console output (colored)
    if sys.stderr is not None:
        logger.add(
            sys.stderr,
            format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | "
                   "<cyan>{name}:{function}:{line}</cyan> | <level>{message}</level>",
            level=settings.get("logging.level", "INFO"),
            colorize=True,
            filter=_sensitive_filter,
        )

    # Rotating file
    logs_dir = settings.logs_dir
    logs_dir.mkdir(parents=True, exist_ok=True)
    logger.add(
        logs_dir / "app_{time:YYYY-MM-DD}.log",
        format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level: <8} | "
               "{name}:{function}:{line} | {message}",
        level="DEBUG",
        rotation=settings.get("logging.max_size", "10 MB"),
        retention=settings.get("logging.retention", "30 days"),
        encoding="utf-8",
        filter=_sensitive_filter,
    )

    return logger


# Global log bridge for GUI (stores recent messages)
class LogSignal:
    """Callable that stores log messages for retrieval by the GUI log widget."""
    def __init__(self):
        self._messages: list[dict] = []
        self._callbacks: list = []

    def __call__(self, message):
        record = message.record
        entry = {
            "time": record["time"].strftime("%H:%M:%S"),
            "level": record["level"].name,
            "message": record["message"],
        }
        self._messages.append(entry)
        # Keep last 10000 entries
        if len(self._messages) > 10000:
            self._messages = self._messages[-5000:]
        # Notify callbacks
        for cb in self._callbacks:
            try:
                cb(entry)
            except Exception:
                pass

    def get_messages(self, level: str = None) -> list[dict]:
        if level:
            return [m for m in self._messages if m["level"] == level]
        return list(self._messages)

    def subscribe(self, callback):
        self._callbacks.append(callback)

    def unsubscribe(self, callback):
        if callback in self._callbacks:
            self._callbacks.remove(callback)

    def clear(self):
        self._messages.clear()


log_signal = LogSignal()
