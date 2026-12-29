"""Query failures must not be reported as an empty timetable."""

from types import SimpleNamespace

import pytest

from core.api_client import APIClient, RateLimitError
from core.booking.booking_engine import BookingEngine, BookingState, TaskConfig
from core.booking.query_engine import QueryEngine, QueryError
from core.monitor.rate_limiter import RateLimiter
from core.booking.order_submitter import OrderResult
from utils.ticket_parser import TicketInfo
from utils.station_parser import StationParser


def test_query_network_failure_is_not_an_empty_train_list():
    query = QueryEngine.__new__(QueryEngine)
    query._station = SimpleNamespace(get_code=lambda name: "AOH")
    query._api = SimpleNamespace(query_tickets=lambda **kwargs: (_ for _ in ()).throw(
        ConnectionError("network unavailable")
    ))

    with pytest.raises(QueryError, match="network unavailable"):
        query.query("2026-12-15", "上海虹桥", "南京南")


def test_server_rate_limit_is_classified_from_http_status():
    class Response:
        status_code = 429
        headers = {"Retry-After": "3"}

        def raise_for_status(self):
            raise RuntimeError("429 Too Many Requests")

    manager = SimpleNamespace(
        session=SimpleNamespace(get=lambda *args, **kwargs: Response()),
        get_headers=lambda referer=None, extra=None: {}, update_referer=lambda url: None,
    )

    with pytest.raises(RateLimitError):
        APIClient(manager).query_tickets("2026-12-15", "AOH", "NKH")


def test_rate_limited_query_cools_down_without_failing_task(monkeypatch):
    config = TaskConfig(
        task_id="limit", task_name="limit", from_station="上海虹桥",
        to_station="南京南", date_start="2026-12-15", date_end="2026-12-15",
    )
    engine = BookingEngine(config, StationParser())
    penalties = []

    class FakeQuery:
        def query(self, **kwargs):
            engine._stop_event.set()
            raise RateLimitError("查询频率过快")

    def initialize():
        engine._session_mgr = SimpleNamespace(close=lambda: None)
        engine._query_engine = FakeQuery()
        engine._rate_limiter = SimpleNamespace(
            acquire=lambda timeout: True,
            report_rate_limited=lambda: penalties.append("cooldown"),
        )

    monkeypatch.setattr(engine, "_init_components", initialize)
    monkeypatch.setattr(engine, "_do_login", lambda: True)
    monkeypatch.setattr(engine, "_sleep", lambda seconds: None)

    engine._run()

    assert penalties == ["cooldown"]
    assert engine.state != BookingState.FAILED
    assert "频率" in engine.last_query_summary


def test_two_tasks_share_one_query_budget():
    limiter = RateLimiter(rate=0.001, burst=1, penalty=1)
    config = TaskConfig(task_id="one", task_name="one")
    session = SimpleNamespace(fork=lambda: SimpleNamespace(username="test-account"))
    first = BookingEngine(
        config, StationParser(), authenticated_session=session,
        shared_rate_limiter=limiter,
    )
    second = BookingEngine(
        TaskConfig(task_id="two", task_name="two"), StationParser(),
        authenticated_session=session, shared_rate_limiter=limiter,
    )
    first._init_components()
    second._init_components()

    assert first._rate_limiter.acquire(timeout=0.01)
    assert not second._rate_limiter.acquire(timeout=0.01)


def test_successful_attempt_records_query_and_submission_durations(monkeypatch):
    config = TaskConfig(
        task_id="timing", task_name="timing", from_station="上海虹桥",
        to_station="南京南", date_start="2026-12-15", date_end="2026-12-15",
        train_filter="G550", seat_types=["二等座"], passengers=["甲"],
    )
    engine = BookingEngine(config, StationParser())
    ticket = TicketInfo(
        train_no="internal", train_code="G550", from_station="AOH", to_station="NKH",
        from_station_name="上海虹桥", to_station_name="南京南", start_time="07:22",
        arrive_time="11:18", duration="03:56", start_date="2026-12-15",
        secret_str="secret", seats={"二等座": "有"}, can_book=True,
    )
    selector = QueryEngine.__new__(QueryEngine)

    class FakeQuery:
        def query(self, **kwargs):
            return [ticket]

        def filter(self, rows, **kwargs):
            return selector.filter(rows, **kwargs)

        def find_best_ticket(self, rows, seats, train_filter=None, **kwargs):
            return selector.find_best_ticket(rows, seats, train_filter, **kwargs)

    def initialize():
        engine._session_mgr = SimpleNamespace(close=lambda: None)
        engine._rate_limiter = SimpleNamespace(acquire=lambda timeout: True)
        engine._query_engine = FakeQuery()

    ticks = iter([1.0, 1.04, 1.05, 1.30])
    monkeypatch.setattr(engine, "_init_components", initialize)
    monkeypatch.setattr(engine, "_do_login", lambda: True)
    monkeypatch.setattr(engine, "_do_booking", lambda *args: OrderResult(
        success=True, order_id="E123", passengers=["甲"]
    ))
    monkeypatch.setattr(engine, "_notify", lambda *args: None)
    engine._clock = lambda: next(ticks)

    engine._run()

    assert engine.last_timing["query_ms"] == pytest.approx(40)
    assert engine.last_timing["query_to_submit_ms"] == pytest.approx(10)
    assert engine.last_timing["submit_ms"] == pytest.approx(250)


def test_task_checks_selected_passengers_before_querying(monkeypatch):
    config = TaskConfig(
        task_id="ready", task_name="ready", from_station="上海虹桥",
        to_station="南京南", date_start="2026-12-15", date_end="2026-12-15",
        passengers=["甲", "乙"], seat_types=["二等座"],
    )
    engine = BookingEngine(config, StationParser())
    queried = []

    def initialize():
        engine._session_mgr = SimpleNamespace(close=lambda: None)
        engine._rate_limiter = SimpleNamespace(acquire=lambda timeout: True)
        engine._api = SimpleNamespace(get_passenger_list=lambda: [
            {"passenger_name": "甲"}
        ])
        def query(**kwargs):
            queried.append(1)
            engine._stop_event.set()
            return []
        engine._query_engine = SimpleNamespace(query=query, filter=lambda *args, **kwargs: [])

    monkeypatch.setattr(engine, "_init_components", initialize)
    monkeypatch.setattr(engine, "_do_login", lambda: True)

    engine._run()

    assert engine.state == BookingState.FAILED
    assert queried == []
