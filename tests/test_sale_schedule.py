"""Presale tasks refresh occasionally, then query promptly at release."""

from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from core.booking.booking_engine import BookingEngine, BookingState, TaskConfig
from core.booking.order_submitter import OrderResult
from core.booking.query_engine import QueryEngine
from core.booking.sale_schedule import presale_wait_seconds, next_sale_seconds
from utils.station_parser import StationParser
from utils.ticket_parser import TicketInfo


def _train(code: str, sale_message: str, can_book=False) -> TicketInfo:
    return TicketInfo(
        train_no=code, train_code=code,
        from_station="AOH", to_station="NKH",
        from_station_name="上海虹桥", to_station_name="南京南",
        start_time="15:00", arrive_time="18:00", duration="03:00",
        start_date="2026-12-15", secret_str="",
        seats={"二等座": ""}, can_book=can_book,
        sale_message=sale_message,
    )


def test_waits_at_most_one_minute_before_sale_then_uses_poll_interval():
    now = datetime(2026, 12, 1, 14, 2, tzinfo=ZoneInfo("Asia/Shanghai"))
    trains = [_train("G101", "14点45分起售")]
    assert presale_wait_seconds(trains, "G101", 1.0, now) == 60

    near_sale = datetime(2026, 12, 1, 14, 44, 55, tzinfo=ZoneInfo("Asia/Shanghai"))
    assert presale_wait_seconds(trains, "G101", 1.0, near_sale) == 3

    two_seconds_before = datetime(2026, 12, 1, 14, 44, 58, tzinfo=ZoneInfo("Asia/Shanghai"))
    assert presale_wait_seconds(trains, "G101", 1.0, two_seconds_before) == 2

    half_second_before = datetime(
        2026, 12, 1, 14, 44, 59, 500000, tzinfo=ZoneInfo("Asia/Shanghai")
    )
    assert presale_wait_seconds(trains, "G101", 1.0, half_second_before) == 0.5

    at_release = datetime(2026, 12, 1, 14, 44, 59, tzinfo=ZoneInfo("Asia/Shanghai"))
    assert presale_wait_seconds(trains, "G101", 1.0, at_release) == 1


def test_next_selected_sale_seconds_ignores_other_trains():
    now = datetime(2026, 12, 1, 14, 44, 30, tzinfo=ZoneInfo("Asia/Shanghai"))
    trains = [_train("G101", "14点45分起售"), _train("G102", "15点00分起售")]

    assert next_sale_seconds(trains, "G101", now) == 30


def test_pre_sale_login_check_runs_before_final_ten_seconds(monkeypatch):
    config = TaskConfig(
        task_id="preflight", task_name="preflight",
        from_station="上海虹桥", to_station="南京南",
        date_start="2026-12-15", date_end="2026-12-15",
        train_filter="G101", seat_types=["二等座"],
    )
    engine = BookingEngine(config, StationParser())
    queries = []
    checks = []

    class FakeQuery:
        def query(self, **kwargs):
            queries.append(1)
            if len(queries) == 2:
                engine._stop_event.set()
            return [_train("G101", "14点45分起售")]

        def filter(self, tickets, **kwargs):
            return []

    def initialize():
        engine._session_mgr = SimpleNamespace(close=lambda: None)
        engine._rate_limiter = SimpleNamespace(acquire=lambda timeout: True)
        engine._query_engine = FakeQuery()

    monkeypatch.setattr(engine, "_init_components", initialize)
    monkeypatch.setattr(engine, "_do_login", lambda: True)
    monkeypatch.setattr(engine, "_check_login", lambda: checks.append(1) or True)
    monkeypatch.setattr(engine, "_sleep", lambda seconds: None)
    monkeypatch.setattr("core.booking.booking_engine.next_sale_seconds", lambda *args: 30)

    engine._run()

    assert checks == [1]


def test_periodic_login_check_does_not_block_final_sale_seconds(monkeypatch):
    config = TaskConfig(
        task_id="last-seconds", task_name="last-seconds",
        from_station="上海虹桥", to_station="南京南",
        date_start="2026-12-15", date_end="2026-12-15",
    )
    engine = BookingEngine(config, StationParser())
    engine.query_count = 50

    class FakeQuery:
        def query(self, **kwargs):
            engine._stop_event.set()
            return [_train("G101", "14点45分起售")]

        def filter(self, tickets, **kwargs):
            return []

    def initialize():
        engine._session_mgr = SimpleNamespace(close=lambda: None)
        engine._rate_limiter = SimpleNamespace(acquire=lambda timeout: True)
        engine._query_engine = FakeQuery()

    monkeypatch.setattr(engine, "_init_components", initialize)
    monkeypatch.setattr(engine, "_do_login", lambda: True)
    monkeypatch.setattr(engine, "_check_login", lambda: (_ for _ in ()).throw(
        AssertionError("login check delayed sale query")
    ))
    monkeypatch.setattr(engine, "_sleep", lambda seconds: None)
    monkeypatch.setattr("core.booking.booking_engine.next_sale_seconds", lambda *args: 5)

    engine._run()

    assert engine.state != BookingState.FAILED


def test_other_bookable_or_unknown_target_does_not_delay_query():
    now = datetime(2026, 12, 1, 14, 2, tzinfo=ZoneInfo("Asia/Shanghai"))
    trains = [_train("G101", "14点45分起售"), _train("G102", "预订", True)]
    assert presale_wait_seconds(trains, "G101,G102", 1.0, now) == 1
    assert presale_wait_seconds(trains, "G999", 1.0, now) == 1


def test_later_selected_release_still_aligns_after_earlier_train_sale():
    now = datetime(2026, 12, 1, 14, 49, 55, tzinfo=ZoneInfo("Asia/Shanghai"))
    trains = [_train("G101", "14点45分起售"), _train("D901", "14点50分起售")]
    assert presale_wait_seconds(trains, "G101,D901", 1.0, now) == 3

    near_release = now.replace(second=59, microsecond=500000)
    assert presale_wait_seconds(trains, "G101,D901", 1.0, near_release) == 0.5

    trains[0].can_book = True
    assert presale_wait_seconds(trains, "G101,D901", 1.0, near_release) == 0.5


def test_selected_presale_train_is_booked_only_after_release(monkeypatch):
    config = TaskConfig(
        task_id="presale", task_name="presale",
        from_station="上海虹桥", to_station="南京南",
        date_start="2026-12-15", date_end="2026-12-15",
        train_filter="G101", seat_types=["二等座"],
        query_interval=1.0,
    )
    engine = BookingEngine(config, StationParser())
    queries = []
    booked = []
    selector = QueryEngine.__new__(QueryEngine)
    before = _train("G101", "14点45分起售")
    after = _train("G101", "预订", True)
    after.seats["二等座"] = "有"

    class FakeQuery:
        def query(self, **kwargs):
            queries.append(kwargs)
            return [before] if len(queries) == 1 else [after]

        def filter(self, tickets, **kwargs):
            return selector.filter(tickets, **kwargs)

        def find_best_ticket(self, tickets, seats, train_filter=None, **kwargs):
            return selector.find_best_ticket(tickets, seats, train_filter, **kwargs)

    def initialize():
        engine._session_mgr = SimpleNamespace(close=lambda: None)
        engine._rate_limiter = SimpleNamespace(acquire=lambda timeout: True)
        engine._query_engine = FakeQuery()

    def book(ticket, seat_type, date):
        booked.append((ticket.train_code, seat_type, date))
        return OrderResult(success=True, order_id="test-order")

    monkeypatch.setattr(engine, "_init_components", initialize)
    monkeypatch.setattr(engine, "_do_login", lambda: True)
    monkeypatch.setattr(engine, "_do_booking", book)
    monkeypatch.setattr(engine, "_sleep", lambda seconds: None)
    monkeypatch.setattr(engine, "_notify", lambda *args: None)

    engine._run()

    assert engine.query_count == 2
    assert booked == [("G101", "二等座", "2026-12-15")]
    assert engine.state == BookingState.COMPLETED
