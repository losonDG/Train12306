"""Date utilities for 12306 ticket booking."""

from datetime import datetime, date, timedelta
from typing import Generator


def date_range(start: str, end: str) -> Generator[str, None, None]:
    """Yield dates from start to end inclusive.

    Args:
        start: YYYY-MM-DD format
        end: YYYY-MM-DD format
    """
    start_date = datetime.strptime(start, "%Y-%m-%d").date()
    end_date = datetime.strptime(end, "%Y-%m-%d").date()
    current = start_date
    while current <= end_date:
        yield current.strftime("%Y-%m-%d")
        current += timedelta(days=1)


def today_str() -> str:
    """Return today's date as YYYY-MM-DD."""
    return date.today().strftime("%Y-%m-%d")


def tomorrow_str() -> str:
    """Return tomorrow's date as YYYY-MM-DD."""
    return (date.today() + timedelta(days=1)).strftime("%Y-%m-%d")


def days_from_now(n: int) -> str:
    """Return date N days from now as YYYY-MM-DD."""
    return (date.today() + timedelta(days=n)).strftime("%Y-%m-%d")


def is_valid_date(d: str) -> bool:
    """Check if string is a valid YYYY-MM-DD date."""
    try:
        datetime.strptime(d, "%Y-%m-%d")
        return True
    except ValueError:
        return False
