"""WeChat notification via ServerChan, PushPlus, or WeCom Bot.

Supports three WeChat push platforms:
- Server酱 (ServerChan): https://sct.ftqq.com/
- PushPlus: https://www.pushplus.plus/
- 企业微信机器人 (WeCom Bot): Webhook-based
"""

import json
from datetime import datetime

import requests
from loguru import logger

from core.notification.base import BaseNotifier


class WechatNotifier(BaseNotifier):
    """Send WeChat notifications via push platform APIs."""

    # Platform configurations
    PLATFORM_URLS = {
        "serverchan": "https://sctapi.ftqq.com/{token}.send",
        "pushplus": "https://www.pushplus.plus/send",
        "wecom_bot": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key={token}",
    }

    def __init__(self, platform: str = "serverchan", token: str = ""):
        """
        Args:
            platform: One of 'serverchan', 'pushplus', 'wecom_bot'.
            token: Platform-specific token/key.
        """
        self.platform = platform
        self.token = token

        if platform not in self.PLATFORM_URLS:
            logger.warning(f"Unknown WeChat platform: {platform}, defaulting to serverchan")
            self.platform = "serverchan"

    def send(self, title: str, content: str) -> bool:
        """Send a WeChat notification via the configured platform."""
        try:
            if self.platform == "serverchan":
                return self._send_serverchan(title, content)
            elif self.platform == "pushplus":
                return self._send_pushplus(title, content)
            elif self.platform == "wecom_bot":
                return self._send_wecom_bot(title, content)
            return False
        except Exception as e:
            logger.error(f"Failed to send WeChat notification: {e}")
            return False

    def test(self) -> bool:
        """Send a test message."""
        return self.send(
            title="测试消息",
            content=f"这是一条来自12306抢票系统的测试消息。\n"
                    f"时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
                    f"平台: {self.platform}\n"
                    "如果您收到此消息，说明微信通知配置正确。",
        )

    def _send_serverchan(self, title: str, content: str) -> bool:
        """Send via Server酱 (ServerChan)."""
        url = self.PLATFORM_URLS["serverchan"].format(token=self.token)
        data = {
            "title": title,
            "desp": content,
        }
        resp = requests.post(url, data=data, timeout=15)
        result = resp.json()
        if result.get("code") == 0 or result.get("data", {}).get("errno") == 0:
            logger.info(f"ServerChan notification sent: {title}")
            return True
        logger.error(f"ServerChan failed: {result.get('message', 'unknown error')}")
        return False

    def _send_pushplus(self, title: str, content: str) -> bool:
        """Send via PushPlus."""
        url = self.PLATFORM_URLS["pushplus"]
        data = {
            "token": self.token,
            "title": title,
            "content": content,
            "template": "html",
        }
        resp = requests.post(url, json=data, timeout=15)
        result = resp.json()
        if result.get("code") == 200:
            logger.info(f"PushPlus notification sent: {title}")
            return True
        logger.error(f"PushPlus failed: {result.get('msg', 'unknown error')}")
        return False

    def _send_wecom_bot(self, title: str, content: str) -> bool:
        """Send via 企业微信机器人 Webhook (markdown format)."""
        url = self.PLATFORM_URLS["wecom_bot"].format(token=self.token)
        markdown_content = f"## {title}\n> {content}\n\n⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        data = {
            "msgtype": "markdown",
            "markdown": {
                "content": markdown_content,
            },
        }
        resp = requests.post(url, json=data, timeout=15)
        result = resp.json()
        if result.get("errcode") == 0:
            logger.info(f"WeCom Bot notification sent: {title}")
            return True
        logger.error(f"WeCom Bot failed: {result.get('errmsg', 'unknown error')}")
        return False
