"""Use the sale time returned by 12306 to pace presale queries."""

import fnmatch
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from utils.ticket_parser import TicketInfo


_SALE_TIME = re.compile(r"(?<!\d)(\d{1,2})(?:点|:)(\d{1,2})(?:分)?起售")
_BEIJING_TIME = ZoneInfo("Asia/Shanghai")


def next_sale_seconds(
    tickets: list[TicketInfo], train_filter: str,
    now: datetime | None = None,
) -> float | None:
    """Seconds until the next advertised sale for a selected train."""
    now = now or datetime.now(_BEIJING_TIME)
    patterns = [part.strip() for part in train_filter.split(",") if part.strip()]
    remaining = []
    for ticket in tickets:
        if patterns and not any(fnmatch.fnmatch(ticket.train_code, pat) for pat in patterns):
            continue
        if ticket.can_book:
            continue
        match = _SALE_TIME.search(ticket.sale_message)
        if not match:
            continue
        hour, minute = map(int, match.groups())
        if hour > 23 or minute > 59:
            continue
        release_at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if release_at > now:
            remaining.append((release_at - now).total_seconds())
    return min(remaining) if remaining else None


def presale_wait_seconds(
    tickets: list[TicketInfo], train_filter: str, interval: float,
    now: datetime | None = None,
) -> float:
    """Refresh at least once a minute, then align the next query to release.

    An unknown status or any bookable target keeps the normal query interval.
    A query two seconds before release warms the session; the following query
    starts at the advertised sale second when the local clock is accurate.
    """
    now = now or datetime.now(_BEIJING_TIME)
    patterns = [part.strip() for part in train_filter.split(",") if part.strip()]
    targets = [
        ticket for ticket in tickets
        if not patterns or any(fnmatch.fnmatch(ticket.train_code, pat) for pat in patterns)
    ]
    if not targets:
        return interval

    release_times = []
    keep_polling = False
    for ticket in targets:
        if ticket.can_book:
            keep_polling = True
            continue
        match = _SALE_TIME.search(ticket.sale_message)
        if not match:
            keep_polling = True
            continue
        hour, minute = map(int, match.groups())
        if hour > 23 or minute > 59:
            keep_polling = True
            continue
        release_at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if release_at > now:
            release_times.append(release_at)

    if not release_times:
        return interval
    remaining = (min(release_times) - now).total_seconds()
    if keep_polling:
        return min(interval, remaining)
    if remaining <= interval + 2:
        return remaining
    return min(60.0, max(interval, remaining - 2))
