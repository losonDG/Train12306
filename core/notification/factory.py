"""Notifier factory — creates notifiers from configuration."""

from typing import List

from loguru import logger

from config.settings import settings
from core.notification.base import BaseNotifier
from core.notification.email_notifier import EmailNotifier
from core.notification.wechat_notifier import WechatNotifier


def create_notifiers() -> List[BaseNotifier]:
    """Create all configured notifiers from settings.

    Returns:
        List of BaseNotifier instances (empty if none configured).
    """
    notifiers = []

    # Email
    if settings.email_enabled:
        try:
            cfg = settings.email_config
            notifier = EmailNotifier(
                smtp_server=cfg["smtp_server"],
                smtp_port=cfg["smtp_port"],
                sender=cfg["sender"],
                password=cfg["password"],
                receiver=cfg["receiver"],
            )
            notifiers.append(notifier)
            logger.info("Email notifier configured")
        except Exception as e:
            logger.error(f"Failed to create email notifier: {e}")

    # WeChat
    if settings.wechat_enabled:
        try:
            cfg = settings.wechat_config
            notifier = WechatNotifier(
                platform=cfg["platform"],
                token=cfg["token"],
            )
            notifiers.append(notifier)
            logger.info(f"WeChat notifier configured ({cfg['platform']})")
        except Exception as e:
            logger.error(f"Failed to create WeChat notifier: {e}")

    return notifiers
