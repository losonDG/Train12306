"""A numeric seat count must cover every selected passenger."""

from core.booking.query_engine import QueryEngine
from utils.ticket_parser import TicketInfo


def test_two_passengers_skip_one_seat_and_choose_sufficient_seat():
    ticket = TicketInfo(
        train_no="internal", train_code="G550",
        from_station="AOH", to_station="NKH",
        from_station_name="上海虹桥", to_station_name="南京南",
        start_time="07:22", arrive_time="11:18", duration="03:56",
        start_date="2026-12-15", secret_str="secret",
        seats={"一等座": "1", "二等座": "2"}, can_book=True,
    )
    query = QueryEngine.__new__(QueryEngine)

    matches = query.filter(
        [ticket], seat_types=["一等座"], passenger_count=2,
    )
    choice = query.find_best_ticket(
        [ticket], ["一等座", "二等座"], passenger_count=2,
    )

    assert matches == []
    assert choice == (ticket, "二等座")
