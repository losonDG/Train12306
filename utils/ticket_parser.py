"""Parse 12306's pipe-delimited ticket query results.

The leftTicket/queryZ endpoint returns data in a custom pipe-delimited format.
Each train is a single string with fields separated by '|'.

Relevant field indices (0-based):
    0:  secretStr (for booking)
    1:  sale status text (e.g. 13点45分起售)
    2:  train_no (internal)
    3:  station_train_code (车次, e.g. G101)
    6:  from_station_telecode
    7:  to_station_telecode
    8:  start_time (HH:MM)
    9:  arrive_time (HH:MM)
    10: lishi (历时, e.g. 04:30)
    11: canWebBuy (Y when bookable)
    13: start_train_date
    ...
    21: 高级软卧 (高级软卧)
    23: 软卧
    24: 软座
    25: 特等座
    26: 无座
    28: 硬卧
    29: 硬座
    30: 二等座
    31: 一等座
    32: 商务座
    33: 动卧
    ...
    ...
"""

from dataclasses import dataclass, field
from typing import Optional

from loguru import logger


# Seat type field indices in the pipe-delimited result
SEAT_FIELDS = {
    "商务座": 32,
    "特等座": 25,
    "一等座": 31,
    "二等座": 30,
    "高级软卧": 21,
    "软卧": 23,
    "动卧": 33,
    "硬卧": 28,
    "软座": 24,
    "硬座": 29,
    "无座": 26,
}


def is_seat_available(status: str) -> bool:
    """12306 uses '有' or a positive number for seats that can be booked."""
    return status == "有" or (
        isinstance(status, str) and status.isdecimal() and int(status) > 0
    )


@dataclass
class TicketInfo:
    """Represents a single train in a query result."""
    train_no: str               # Internal train number
    train_code: str             # Display train number, e.g. G101
    from_station: str           # Departure station code
    to_station: str             # Arrival station code
    from_station_name: str      # Departure station name
    to_station_name: str        # Arrival station name
    start_time: str             # HH:MM
    arrive_time: str            # HH:MM
    duration: str               # e.g. 04:30
    start_date: str             # YYYY-MM-DD
    secret_str: str             # For booking (base64 encoded)
    seats: dict[str, str] = field(default_factory=dict)  # seat_type -> count/status
    can_book: bool = False
    raw: str = ""               # Original pipe-delimited string
    sale_message: str = ""      # Official sale status shown by 12306

    @property
    def has_ticket(self) -> bool:
        """Check if any seat has tickets available (not '无' or empty)."""
        for status in self.seats.values():
            if is_seat_available(status):
                return True
        return False

    @property
    def available_seats(self) -> list[str]:
        """List seat types that have tickets available."""
        result = []
        for seat_type, status in self.seats.items():
            if is_seat_available(status):
                result.append(f"{seat_type}({status})")
        return result

    def get_seat_count(self, seat_type: str) -> str:
        """Get ticket availability status for a specific seat type.

        Returns empty string if info not available, '有' for available,
        a number for exact count, or '无' for sold out.
        """
        return self.seats.get(seat_type, "")


class TicketParser:
    """Parse 12306 leftTicket/queryZ pipe-delimited results."""

    @staticmethod
    def parse(query_data: dict, station_parser=None) -> list[TicketInfo]:
        """Parse the query response into a list of TicketInfo objects.

        Args:
            query_data: The full JSON response from leftTicket/queryZ.
            station_parser: Optional StationParser for name resolution.

        Returns:
            List of TicketInfo objects, sorted by departure time.
        """
        tickets = []

        data = query_data.get("data", {})
        result = data.get("result", [])
        if not result:
            return tickets

        # Use station_parser for name resolution if available
        name_of = (lambda c: station_parser.get_name(c)) if station_parser else (lambda c: c)

        for item_str in result:
            if not item_str:
                continue
            parts = item_str.split("|")
            if len(parts) < 36:
                logger.warning(f"Unexpected ticket data length: {len(parts)}")
                continue

            try:
                seats = {}
                for seat_name, idx in SEAT_FIELDS.items():
                    if idx < len(parts):
                        status = parts[idx] or ""
                        seats[seat_name] = status

                # 12306 shares the sleeper count fields, with seat_types
                # distinguishing the actual class offered on this train.
                for code, legacy, sleeper in (("I", "软卧", "一等卧"), ("J", "硬卧", "二等卧")):
                    legacy_code = "4" if code == "I" else "3"
                    if code in parts[35]:
                        seats[sleeper] = seats[legacy]
                        if legacy_code not in parts[35]:
                            seats[legacy] = ""

                ticket = TicketInfo(
                    train_no=parts[2] if len(parts) > 2 else "",
                    train_code=parts[3] if len(parts) > 3 else "",
                    from_station=parts[6] if len(parts) > 6 else "",
                    to_station=parts[7] if len(parts) > 7 else "",
                    from_station_name=name_of(parts[6]) if len(parts) > 6 else "",
                    to_station_name=name_of(parts[7]) if len(parts) > 7 else "",
                    start_time=parts[8] if len(parts) > 8 else "",
                    arrive_time=parts[9] if len(parts) > 9 else "",
                    duration=parts[10] if len(parts) > 10 else "",
                    start_date=parts[13] if len(parts) > 13 else "",
                    secret_str=parts[0] if len(parts) > 0 else "",
                    seats=seats,
                    can_book=parts[11] == "Y" if len(parts) > 11 else False,
                    raw=item_str,
                    sale_message=parts[1],
                )
                tickets.append(ticket)
            except Exception as e:
                logger.error(f"Error parsing ticket: {e}")
                continue

        # Sort by departure time
        tickets.sort(key=lambda t: t.start_time)
        return tickets

    @staticmethod
    def filter_tickets(
        tickets: list[TicketInfo],
        train_filter: Optional[str] = None,
        seat_types: Optional[list[str]] = None,
        require_bookable: bool = True,
    ) -> list[TicketInfo]:
        """Filter tickets by train code pattern, seat availability, and bookability.

        Args:
            tickets: Parsed ticket list.
            train_filter: Optional regex-like pattern for train codes (e.g. 'G*', 'G1*').
            seat_types: List of seat types to check. Any match counts.
            require_bookable: If True, only return tickets with can_book=True.

        Returns:
            Filtered list of TicketInfo.
        """
        import fnmatch

        result = []
        for ticket in tickets:
            # Filter by bookability
            if require_bookable and not ticket.can_book:
                continue

            # Filter by train code
            if train_filter:
                if not fnmatch.fnmatch(ticket.train_code, train_filter):
                    continue

            # Filter by seat type availability
            if seat_types:
                has_seat = False
                for st in seat_types:
                    status = ticket.get_seat_count(st)
                    if is_seat_available(status):
                        has_seat = True
                        break
                if not has_seat:
                    continue

            result.append(ticket)

        return result
