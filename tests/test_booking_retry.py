"""A failed order attempt must not flood the same train and seat."""

from types import SimpleNamespace

from core.booking.booking_engine import BookingEngine, BookingState, TaskConfig
from core.booking.order_submitter import OrderResult
from core.booking.query_engine import QueryEngine
from utils.station_parser import StationParser
from utils.ticket_parser import TicketInfo


def train(code):
    return TicketInfo(
        train_no=f"internal-{code}", train_code=code,
        from_station="BXP", to_station="GZQ",
        from_station_name="北京西", to_station_name="广州",
        start_time="12:00", arrive_time="18:00", duration="06:00",
        start_date="2026-12-14", secret_str="secret",
        seats={"硬卧": "有"}, can_book=True,
    )


def run_with_results(monkeypatch, tickets, booking_result):
    config = TaskConfig(
        task_id="retry", task_name="retry",
        from_station="北京西", to_station="广州",
        date_start="2026-12-14", date_end="2026-12-14",
        seat_types=["硬卧"], auto_book=True,
        query_interval=0.2,
    )
    engine = BookingEngine(config, StationParser())
    attempts = []
    queries = []
    selector = QueryEngine.__new__(QueryEngine)

    class FakeQuery:
        def query(self, **kwargs):
            queries.append(kwargs)
            if len(queries) == 3:
                engine._stop_event.set()
            return tickets

        def filter(self, rows, **kwargs):
            return rows

        def find_best_ticket(self, rows, seats, train_filter=None, **kwargs):
            return selector.find_best_ticket(rows, seats, train_filter, **kwargs)

    def init_components():
        engine._session_mgr = SimpleNamespace(close=lambda: None)
        engine._rate_limiter = SimpleNamespace(acquire=lambda timeout: True)
        engine._query_engine = FakeQuery()

    def book(ticket, seat_type, date):
        attempts.append(ticket.train_code)
        return booking_result(ticket)

    monkeypatch.setattr(engine, "_init_components", init_components)
    monkeypatch.setattr(engine, "_do_login", lambda: True)
    monkeypatch.setattr(engine, "_do_booking", book)
    monkeypatch.setattr(engine, "_sleep", lambda seconds: None)
    monkeypatch.setattr(engine, "_notify", lambda *args: None)
    engine._run()
    return engine, attempts


def test_sold_out_train_is_skipped_for_another_matching_train(monkeypatch):
    def booking_result(ticket):
        if ticket.train_code == "V101":
            return OrderResult(success=False, error_message="余票不足！")
        return OrderResult(success=True, order_id="E123")

    engine, attempts = run_with_results(
        monkeypatch, [train("V101"), train("V102")], booking_result,
    )

    assert attempts == ["V101", "V102"]
    assert engine.query_count == 1
    assert engine.state == BookingState.COMPLETED


def test_incomplete_order_page_stops_repeated_submissions(monkeypatch):
    result = SimpleNamespace(
        success=False, uncertain=False, stop_retry=True,
        error_message="12306 订单页面缺少提交信息",
    )
    engine, attempts = run_with_results(
        monkeypatch, [train("V101")], lambda ticket: result,
    )

    assert attempts == ["V101"]
    assert engine.state == BookingState.FAILED


def test_definite_booking_failure_stops_after_five_retries(monkeypatch):
    from core.booking import booking_engine as module

    config = TaskConfig(
        task_id="retry-limit", task_name="retry-limit",
        from_station="北京西", to_station="广州",
        date_start="2026-12-14", date_end="2026-12-14",
        seat_types=["硬卧"], auto_book=True,
        query_interval=1.0,
    )
    engine = BookingEngine(config, StationParser())
    selector = QueryEngine.__new__(QueryEngine)
    queries = []
    attempts = []
    clock = [0.0]

    class FakeQuery:
        def query(self, **kwargs):
            queries.append(kwargs)
            if len(queries) == 9:
                engine._stop_event.set()
            return [train("V101")]

        def filter(self, rows, **kwargs):
            return rows

        def find_best_ticket(self, rows, seats, train_filter=None, **kwargs):
            return selector.find_best_ticket(rows, seats, train_filter, **kwargs)

    def init_components():
        engine._session_mgr = SimpleNamespace(close=lambda: None)
        engine._rate_limiter = SimpleNamespace(acquire=lambda timeout: True)
        engine._query_engine = FakeQuery()

    def fail_booking(ticket, seat_type, date):
        attempts.append(ticket.train_code)
        return OrderResult(success=False, error_message="明确失败")

    monkeypatch.setattr(type(module.app_settings), "max_retries", property(lambda self: 5), raising=False)
    monkeypatch.setattr(module.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(engine, "_init_components", init_components)
    monkeypatch.setattr(engine, "_do_login", lambda: True)
    monkeypatch.setattr(engine, "_do_booking", fail_booking)
    pauses = []

    def advance_clock(seconds):
        pauses.append(seconds)
        clock[0] += seconds

    monkeypatch.setattr(engine, "_sleep", advance_clock)
    engine._run()

    assert len(queries) == 9
    assert len(attempts) == 6  # initial attempt plus five retries
    assert pauses[:5] == [1.0] * 5
