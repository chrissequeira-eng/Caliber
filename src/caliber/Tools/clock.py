"""The tool server's clock.

Tools never call datetime.now(). They ask this module, which returns the frozen
"now" from the run configuration (FROZEN_NOW). The tool server is its own process,
so whoever starts it (you, or the eval harness) must pass FROZEN_NOW in its
environment. The baseline supports UTC only.
"""

from datetime import datetime, timezone

from caliber.config import get_settings


def now() -> datetime:
    """The frozen 'now' as a timezone-aware UTC datetime."""
    frozen = get_settings().run_config().frozen_now
    if frozen.tzinfo is None:
        return frozen.replace(tzinfo=timezone.utc)
    return frozen.astimezone(timezone.utc)
