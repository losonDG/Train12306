"""Notification subsystem — Email and WeChat push for booking alerts.

Provides a pluggable notifier architecture. Users can enable
one or both notification channels in settings.
"""

from abc import ABC, abstractmethod
from typing import Optional


class BaseNotifier(ABC):
    """Abstract base class for all notifiers."""

    @abstractmethod
    def send(self, title: str, content: str) -> bool:
        """Send a notification.

        Args:
            title: Notification title/subject.
            content: Notification body/content.

        Returns:
            True if sent successfully.
        """
        ...

    @abstractmethod
    def test(self) -> bool:
        """Send a test message to verify configuration.

        Returns:
            True if test message sent successfully.
        """
        ...
