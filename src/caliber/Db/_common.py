"""Small helpers shared by the Db modules."""

from datetime import datetime, timezone

from caliber.Db.errors import InvalidArgumentError


def to_utc(value: datetime) -> datetime:
    """Naive datetimes are treated as UTC (the baseline time-zone decision); aware ones are converted."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def like_pattern(word: str) -> str:
    """A case-insensitive 'contains' pattern for ILIKE, with LIKE wildcards in the word escaped."""
    escaped = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def require_text(value: str | None, field: str) -> str:
    """Return the stripped text, or raise if it is missing or blank."""
    text = (value or "").strip()
    if not text:
        raise InvalidArgumentError(f"{field} must not be empty")
    return text
