"""Retry transient warehouse failures with exponential backoff. Never retries SQL or contract errors."""

from __future__ import annotations

import functools
import math
import random
import time
from collections.abc import Callable
from typing import TypeVar

from spa.errors import ContractViolation, UnsafeSQLError
from spa.logging_config import get_logger

T = TypeVar("T")
log = get_logger("retry")
NEVER_RETRY = (UnsafeSQLError, ContractViolation, ValueError, KeyError)


def with_retry(
    attempts: int = 3,
    base_delay_s: float = 0.5,
    max_delay_s: float = 8.0,
    retry_on: tuple[type[BaseException], ...] = (ConnectionError, TimeoutError, OSError),
    sleep: Callable[[float], None] = time.sleep,
) -> Callable[[Callable[..., T]], Callable[..., T]]:
    """Decorator. Retries only `retry_on` exceptions, with full-jitter exponential backoff."""
    if not isinstance(attempts, int) or isinstance(attempts, bool) or attempts < 1:
        raise ValueError("attempts must be a positive integer")
    delays = (base_delay_s, max_delay_s)
    if any(
        not isinstance(delay, (int, float))
        or isinstance(delay, bool)
        or not math.isfinite(delay)
        or delay < 0
        for delay in delays
    ):
        raise ValueError("retry delays must be finite and non-negative numbers")
    if not isinstance(retry_on, tuple) or not all(
        isinstance(exc, type) and issubclass(exc, BaseException) for exc in retry_on
    ):
        raise TypeError("retry_on must be a tuple of exception classes")

    def decorate(fn: Callable[..., T]) -> Callable[..., T]:
        @functools.wraps(fn)
        def wrapper(*args, **kwargs) -> T:
            for attempt in range(1, attempts + 1):
                try:
                    return fn(*args, **kwargs)
                except NEVER_RETRY:
                    raise
                except retry_on as e:
                    if attempt == attempts:
                        raise
                    delay = random.uniform(0, min(max_delay_s, base_delay_s * 2 ** (attempt - 1)))
                    log.warning(
                        "%s failed (%s); retry %d/%d in %.2fs",
                        fn.__name__,
                        type(e).__name__,
                        attempt,
                        attempts - 1,
                        delay,
                    )
                    sleep(delay)
            raise AssertionError("unreachable")

        return wrapper

    return decorate
