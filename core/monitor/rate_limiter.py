"""Token-bucket rate limiter. Thread-safe.

12306 empirically allows ~3 requests/second before returning HTTP 403.
This limiter smooths out bursts and applies a penalty period on 429 detection.
"""

import time
import threading
from loguru import logger


class RateLimiter:
    """Token-bucket algorithm for API rate limiting.

    Attributes:
        rate: Sustained tokens per second.
        burst: Maximum instantaneous burst size.
        penalty_seconds: Cooldown duration when rate-limited signal is received.
    """

    def __init__(self, rate: float = 3.0, burst: int = 5, penalty: float = 30.0):
        self.rate = float(rate)
        self.burst = burst
        self.tokens = float(burst)
        self.max_tokens = float(burst)
        self.penalty = penalty
        self.last_refill = time.monotonic()
        self._lock = threading.Lock()
        self._penalty_until: float = 0.0

    def acquire(self, timeout: float = 10.0) -> bool:
        """Acquire one token, blocking until available or timeout.

        Args:
            timeout: Maximum seconds to wait.

        Returns:
            True if a token was acquired, False on timeout.
        """
        deadline = time.monotonic() + timeout
        while True:
            with self._lock:
                now = time.monotonic()

                # Check if we're in penalty period
                if now < self._penalty_until:
                    remaining = self._penalty_until - now
                    if remaining > timeout:
                        return False
                    time.sleep(min(0.1, remaining))
                    continue

                # Refill tokens
                elapsed = now - self.last_refill
                self.tokens = min(self.max_tokens, self.tokens + elapsed * self.rate)
                self.last_refill = now

                if self.tokens >= 1.0:
                    self.tokens -= 1.0
                    return True

            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)

    def report_rate_limited(self):
        """Called when server returns 429/rate-limit response.

        Drains all tokens and applies a penalty cooldown period.
        """
        with self._lock:
            self.tokens = 0.0
            self._penalty_until = time.monotonic() + self.penalty
            logger.warning(f"Rate limit detected — cooling down for {self.penalty}s")

    @property
    def current_rate(self) -> float:
        """Estimated current request rate over the last minute."""
        with self._lock:
            return max(0, self.max_tokens - self.tokens)

    @property
    def is_penalized(self) -> bool:
        """Whether we are currently in a penalty period."""
        with self._lock:
            return time.monotonic() < self._penalty_until

    def reset(self):
        """Reset the limiter to full tokens."""
        with self._lock:
            self.tokens = self.max_tokens
            self.last_refill = time.monotonic()
            self._penalty_until = 0.0
