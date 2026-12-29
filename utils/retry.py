"""Retry decorator with exponential backoff."""

import time
import functools
from typing import Type, Tuple, Callable, Optional

from loguru import logger


def retry(
    max_attempts: int = 3,
    backoff: float = 2.0,
    exceptions: Tuple[Type[Exception], ...] = (ConnectionError, TimeoutError),
    on_retry: Optional[Callable] = None,
):
    """
    Exponential backoff retry decorator.

    Args:
        max_attempts: Maximum number of attempts including the first call.
        backoff: Multiplier for exponential backoff (wait = backoff ** attempt).
        exceptions: Tuple of exception types to catch and retry.
        on_retry: Optional callback invoked as on_retry(exception, attempt).
    """
    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            last_exception = None
            for attempt in range(1, max_attempts + 1):
                try:
                    return func(*args, **kwargs)
                except exceptions as e:
                    last_exception = e
                    if attempt == max_attempts:
                        logger.error(f"[{func.__name__}] All {max_attempts} attempts failed: {e}")
                        raise
                    wait = backoff ** (attempt - 1)
                    logger.warning(
                        f"[{func.__name__}] Attempt {attempt}/{max_attempts} failed: {e}. "
                        f"Retrying in {wait:.1f}s..."
                    )
                    if on_retry:
                        on_retry(e, attempt)
                    time.sleep(wait)
            raise last_exception  # pragma: no cover
        return wrapper
    return decorator
