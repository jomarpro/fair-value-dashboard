from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable

logger = logging.getLogger("shared.retry")

DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_BASE_BACKOFF = 1.0


def call_with_retry[T](
    fn: Callable[[], T],
    *,
    label: str,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    base_backoff: float = DEFAULT_BASE_BACKOFF,
) -> T:
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return fn()
        except Exception as exc:
            last_exc = exc
            if attempt == max_attempts:
                break
            sleep_s = base_backoff * (2 ** (attempt - 1)) + random.uniform(0, 0.5)  # noqa: S311
            logger.warning(
                "%s attempt %d/%d failed (%s); retrying in %.1fs",
                label, attempt, max_attempts, exc, sleep_s,
            )
            time.sleep(sleep_s)
    assert last_exc is not None
    raise last_exc
