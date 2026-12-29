"""A slow sale-second lookup must not monopolize the booking loop."""

import threading
import time
from types import SimpleNamespace

import pytest

from core.api_client import RateLimitError
from core.booking.booking_engine import BookingEngine, TaskConfig
from core.booking.query_engine import QueryEngine
from core.booking.sale_query_hedge import hedged_query
from utils.station_parser import StationParser


def test_slow_primary_can_be_overtaken_by_one_backup_query():
    release_primary = threading.Event()
    calls = []

    def primary():
        calls.append("primary")
        release_primary.wait(2)
        return "slow"

    def backup():
        calls.append("backup")
        return "fast"

    try:
        started = time.monotonic()
        result = hedged_query(primary, backup, delay=0.02, allow_backup=lambda: True)
        assert result == "fast"
        assert time.monotonic() - started < 0.2
        assert calls == ["primary", "backup"]
    finally:
        release_primary.set()


def test_fast_primary_does_not_send_backup_query():
    calls = []

    def backup():
        calls.append("backup")
        return "extra"

    assert hedged_query(lambda: "primary", backup, delay=0.05,
                        allow_backup=lambda: True) == "primary"
    assert calls == []


def test_rate_limit_reply_does_not_trigger_another_request():
    calls = []

    def limited():
        raise RateLimitError("too many requests")

    def backup():
        calls.append("backup")
        return "extra"

    with pytest.raises(RateLimitError):
        hedged_query(limited, backup, delay=0.05,
                     allow_backup=lambda: True,
                     no_backup_on=(RateLimitError,))
    assert calls == []


def test_release_lookup_uses_fast_backup_and_preserves_its_cookies(monkeypatch):
    release_primary = threading.Event()
    manager = SimpleNamespace(session=SimpleNamespace(cookies={}))
    created = []

    def fork():
        kind = "primary" if not created else "backup"
        created.append(kind)
        return SimpleNamespace(
            kind=kind,
            session=SimpleNamespace(
                cookies={"winner": kind}, close=lambda: None,
            ),
        )

    manager.fork = fork
    engine = BookingEngine(TaskConfig(
        task_id="sale", task_name="sale", from_station="AOH", to_station="NKH",
        date_start="2026-12-15", date_end="2026-12-15",
    ), StationParser())
    engine._session_mgr = manager
    engine._query_engine = SimpleNamespace(query=lambda **kwargs: ["ordinary"])
    engine._rate_limiter = SimpleNamespace(acquire=lambda timeout: True)
    engine._sale_release_at = time.monotonic() - 0.1
    engine._sale_release_date = "2026-12-15"
    engine._sale_hedge_delay = 0.02

    def lookup(self, **kwargs):
        if self._api._sm.kind == "primary":
            release_primary.wait(2)
            return ["slow"]
        return ["fast"]

    monkeypatch.setattr(QueryEngine, "query", lookup)
    try:
        started = time.monotonic()
        result = engine._query_tickets("2026-12-15")
        assert result == ["fast"]
        assert time.monotonic() - started < 0.2
        assert manager.session.cookies["winner"] == "backup"
        assert created == ["primary", "backup"]
    finally:
        release_primary.set()


def test_sale_hedge_does_not_use_another_travel_date():
    engine = BookingEngine(TaskConfig(
        task_id="dates", task_name="dates", from_station="AOH", to_station="NKH",
        date_start="2026-12-15", date_end="2026-12-16",
    ), StationParser())
    engine._sale_release_at = time.monotonic()
    engine._sale_release_date = "2026-12-15"
    engine._session_mgr = SimpleNamespace(fork=lambda: (_ for _ in ()).throw(
        AssertionError("backup belongs to another travel date")
    ))
    engine._query_engine = SimpleNamespace(query=lambda **kwargs: ["ordinary"])
    engine._rate_limiter = SimpleNamespace(acquire=lambda timeout: False)

    assert engine._query_tickets("2026-12-16") == ["ordinary"]
