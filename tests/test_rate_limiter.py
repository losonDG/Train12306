"""Tests for rate limiter."""

import time
import pytest

from core.monitor.rate_limiter import RateLimiter


class TestRateLimiter:
    """Test token-bucket rate limiter."""

    def test_acquire_basic(self):
        """Test basic token acquisition."""
        limiter = RateLimiter(rate=100.0, burst=100, penalty=1.0)
        # Should be able to acquire burst tokens immediately
        for _ in range(100):
            assert limiter.acquire(timeout=0.1), "Should acquire token quickly"

    def test_acquire_timeout(self):
        """Test that acquire times out when no tokens available."""
        limiter = RateLimiter(rate=0.1, burst=0, penalty=1.0)
        # Very slow rate = should time out
        result = limiter.acquire(timeout=0.05)
        assert result is False, "Should timeout with slow rate and no burst"

    def test_penalty(self):
        """Test penalty period."""
        limiter = RateLimiter(rate=100.0, burst=100, penalty=1.0)
        limiter.report_rate_limited()
        assert limiter.is_penalized, "Should be in penalty after report"

    def test_penalty_blocks_acquisition(self):
        """Test that penalty blocks token acquisition."""
        limiter = RateLimiter(rate=100.0, burst=100, penalty=10.0)
        for _ in range(5):
            limiter.acquire(timeout=0.1)

        limiter.report_rate_limited()
        result = limiter.acquire(timeout=0.1)
        assert result is False, "Should not acquire during penalty"

    def test_reset(self):
        """Test resetting the limiter."""
        limiter = RateLimiter(rate=100.0, burst=100, penalty=10.0)
        limiter.report_rate_limited()
        assert limiter.is_penalized

        limiter.reset()
        assert not limiter.is_penalized
        assert limiter.acquire(timeout=0.1), "Should acquire after reset"
