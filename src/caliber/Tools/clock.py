"""The tool server's clock.

Tools never call datetime.now() themselves. They ask this module. By default it returns
the REAL current time. If FROZEN_NOW is set (tests and evals set it), it returns that
fixed moment instead, so dates in the dataset never go stale.

The tool server is its own process, so whoever starts it must pass FROZEN_NOW in its
environment. The baseline supports UTC only.
"""

from datetime import datetime, timezone

from caliber.config import get_settings


def now() -> datetime:
    """The current time (or the frozen time) as a timezone-aware UTC datetime."""
    frozen = get_settings().run_config().frozen_now
    if frozen is None:
        return datetime.now(timezone.utc)
    if frozen.tzinfo is None:
        return frozen.replace(tzinfo=timezone.utc)
    return frozen.astimezone(timezone.utc)