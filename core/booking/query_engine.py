"""Ticket query engine — search and filter logic."""

import fnmatch
from typing import Optional

from loguru import logger
from requests.exceptions import ProxyError

from core.api_client import APIClient, RateLimitError
from utils.station_parser import StationParser
from utils.ticket_parser import TicketParser, TicketInfo, is_seat_available


def _covers_passengers(status: str, passenger_count: int) -> bool:
    if not is_seat_available(status):
        return False
    return status == "有" or int(status) >= passenger_count


class QueryError(Exception):
    """A query failed; it must not be confused with a valid empty result."""


class QueryEngine:
    """Handles ticket searching and filtering logic.

    Depends on APIClient for raw data and StationParser for name resolution.
    """

    def __init__(self, api_client: APIClient, station_parser: StationParser):
        self._api = api_client
        self._station = station_parser
        self._parser = TicketParser()

    def resolve_station_code(self, name: str) -> Optional[str]:
        """Resolve a station name or partial name to a station code.

        Args:
            name: Station name like '北京', '北京南', or code like 'BJP'.

        Returns:
            Station code string or None if not found.
        """
        return self._station.get_code(name)

    def query(
        self,
        train_date: str,
        from_station: str,
        to_station: str,
        purpose: str = "ADULT",
    ) -> list[TicketInfo]:
        """Query available tickets for a route and date.

        Args:
            train_date: YYYY-MM-DD.
            from_station: Station name or code.
            to_station: Station name or code.
            purpose: 'ADULT' or 'STUDENT'.

        Returns:
            List of TicketInfo sorted by departure time.
        """
        # Resolve station names to codes
        from_code = self.resolve_station_code(from_station)
        to_code = self.resolve_station_code(to_station)

        if not from_code:
            logger.error(f"Could not resolve departure station: {from_station}")
            return []
        if not to_code:
            logger.error(f"Could not resolve arrival station: {to_station}")
            return []

        logger.info(f"Querying: {from_code} → {to_code} on {train_date}")

        try:
            data = self._api.query_tickets(
                train_date=train_date,
                from_station=from_code,
                to_station=to_code,
                purpose_codes=purpose,
            )
            tickets = self._parser.parse(data, station_parser=self._station)
            logger.info(f"Found {len(tickets)} trains for {from_code} → {to_code}")
            return tickets
        except ProxyError as exc:
            logger.warning("代理连接失败，请检查系统代理和网络连接")
            raise QueryError("代理连接失败，请检查系统代理和网络连接") from exc
        except RateLimitError:
            raise
        except Exception as e:
            logger.error(f"Query failed: {e}")
            raise QueryError(str(e)) from e

    def filter(
        self,
        tickets: list[TicketInfo],
        train_filter: Optional[str] = None,
        seat_types: Optional[list[str]] = None,
        require_bookable: bool = True,
        passenger_count: int = 1,
    ) -> list[TicketInfo]:
        """Filter a ticket list by criteria.

        Args:
            tickets: List of tickets to filter.
            train_filter: Pattern for train codes (e.g. 'G*', 'G1*,D*').
            seat_types: Seat types to require availability for.
            require_bookable: Only return bookable trains.

        Returns:
            Filtered ticket list.
        """
        result = []
        patterns = None
        if train_filter:
            # Support comma-separated patterns
            patterns = [p.strip() for p in train_filter.split(",") if p.strip()]

        for ticket in tickets:
            # Filter by bookability
            if require_bookable and not ticket.can_book:
                continue

            # Filter by train code
            if patterns:
                matched = False
                for pat in patterns:
                    if fnmatch.fnmatch(ticket.train_code, pat):
                        matched = True
                        break
                if not matched:
                    continue

            # Filter by seat availability
            if seat_types:
                has_seat = False
                for st in seat_types:
                    status = ticket.get_seat_count(st)
                    if _covers_passengers(status, passenger_count):
                        has_seat = True
                        break
                if not has_seat:
                    continue

            result.append(ticket)

        return result

    @staticmethod
    def summarize_results(
        tickets: list[TicketInfo], matches: list[TicketInfo],
        train_filter: Optional[str] = None,
    ) -> str:
        """Describe why the latest query did or did not match a bookable ticket."""
        if matches:
            return f"命中 {len(matches)} 趟可订列车"
        if not tickets:
            return "未查询到列车，请检查日期、车站或查询日志"

        candidates = tickets
        if train_filter:
            patterns = [p.strip() for p in train_filter.split(",") if p.strip()]
            candidates = [
                ticket for ticket in tickets
                if any(fnmatch.fnmatch(ticket.train_code, pattern) for pattern in patterns)
            ]
            if not candidates:
                return f"查询到 {len(tickets)} 趟列车，但没有符合车次条件的列车"

        sale_messages = list(dict.fromkeys(
            ticket.sale_message for ticket in candidates if ticket.sale_message
        ))
        count_label = f"{len(candidates)} 趟目标列车" if train_filter else f"{len(tickets)} 趟列车"
        if all(not ticket.can_book and "起售" in ticket.sale_message for ticket in candidates):
            return f"查询到 {count_label}，尚未起售：{'、'.join(sale_messages)}"

        bookable = sum(ticket.can_book for ticket in candidates)
        if not bookable:
            return f"查询到 {count_label}，当前均不可订"
        return (
            f"查询到 {count_label}，其中 {bookable} 趟可订，"
            "但席别不符合任务条件"
        )

    def find_best_ticket(
        self,
        tickets: list[TicketInfo],
        seat_preferences: list[str],
        train_filter: Optional[str] = None,
        excluded: Optional[set[tuple[str, str]]] = None,
        passenger_count: int = 1,
    ) -> Optional[tuple[TicketInfo, str]]:
        """Find the best available ticket matching seat preferences.

        Args:
            tickets: Filtered ticket list.
            seat_preferences: Ordered list of preferred seat types.
            train_filter: Optional train code pattern.

        Returns:
            (TicketInfo, seat_type) tuple of the best match, or None.
        """
        for seat_type in seat_preferences:
            for ticket in tickets:
                if excluded and (ticket.train_code, seat_type) in excluded:
                    continue
                if train_filter:
                    patterns = [p.strip() for p in train_filter.split(",") if p.strip()]
                    if not any(fnmatch.fnmatch(ticket.train_code, p) for p in patterns):
                        continue

                status = ticket.get_seat_count(seat_type)
                if _covers_passengers(status, passenger_count):
                    return (ticket, seat_type)

        return None

    def search_stations(self, keyword: str, limit: int = 20) -> list[tuple[str, str]]:
        """Search stations by keyword for autocomplete."""
        return self._station.search(keyword, limit)
