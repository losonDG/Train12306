"""Race one extra read-only lookup against a slow sale-second lookup."""

from queue import Empty, Queue
from threading import Thread
from typing import Callable, TypeVar


T = TypeVar("T")


def hedged_query(
    primary: Callable[[], T], backup: Callable[[], T], *,
    delay: float, allow_backup: Callable[[], bool],
    no_backup_on: tuple[type[Exception], ...] = (),
) -> T:
    """Return the first successful lookup; launch at most one backup.

    Both operations must be read-only and own separate HTTP sessions. The
    caller decides whether the backup fits its shared query rate budget.
    """
    results: Queue[tuple[bool, T | Exception]] = Queue()

    def launch(operation: Callable[[], T]) -> None:
        def run() -> None:
            try:
                results.put((True, operation()))
            except Exception as exc:
                results.put((False, exc))

        Thread(target=run, daemon=True, name="sale-ticket-query").start()

    launch(primary)
    try:
        first = results.get(timeout=max(0.0, delay))
    except Empty:
        first = None

    if first is not None and first[0]:
        return first[1]
    if first is not None and isinstance(first[1], no_backup_on):
        raise first[1]

    backup_started = allow_backup()
    if backup_started:
        launch(backup)

    if first is None:
        first = results.get()
    if first[0]:
        return first[1]

    if backup_started:
        second = results.get()
        if second[0]:
            return second[1]
    raise first[1]
