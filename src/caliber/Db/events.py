"""Calendar events: list, get, find overlaps, create, update, delete.

Whether an overlapping event is an error is a policy decision for the tool layer
(open decision in docs/REFERENCE.md); this module only offers find_overlapping().
"""

from datetime import date, datetime, time, timedelta, timezone


import psycopg
from psycopg.rows import dict_row
from caliber.Db._common import require_text, to_utc
from caliber.Db.errors import InvalidArgumentError, NotFoundError
from caliber.Db.models import Event


def list_events(conn: psycopg.Connection, start_date: date, end_date: date) -> list[Event]:
    """Events that overlap the date range. Both dates are inclusive (UTC days)."""
    if end_date < start_date:
        raise InvalidArgumentError("end_date must not be before start_date")
    range_start = datetime.combine(start_date, time.min, tzinfo=timezone.utc)
    range_end = datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=timezone.utc)
    rows = conn.execute(
        "SELECT * FROM events WHERE start_at < %s AND end_at > %s ORDER BY start_at, id",
        (range_end, range_start),
    ).fetchall()
    return [Event(**row) for row in rows]


def get_event(conn: psycopg.Connection, event_id: int) -> Event:
    row = conn.execute("SELECT * FROM events WHERE id = %s", (event_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"Event {event_id} not found")
    return Event(**row)


def find_overlapping(
    conn: psycopg.Connection, start: datetime, end: datetime, exclude_id: int | None = None
) -> list[Event]:
    """Events that overlap [start, end). Back-to-back events do not overlap."""
    rows = conn.execute(
        "SELECT * FROM events WHERE start_at < %s AND end_at > %s "
        "AND (%s::int IS NULL OR id <> %s) ORDER BY start_at, id",
        (to_utc(end), to_utc(start), exclude_id, exclude_id),
    ).fetchall()
    return [Event(**row) for row in rows]


def create_event(
    conn: psycopg.Connection,
    title: str,
    start: datetime,
    end: datetime,
    attendees: list[str] | None = None,
) -> Event:
    title = require_text(title, "title")
    start, end = to_utc(start), to_utc(end)
    if end <= start:
        raise InvalidArgumentError("end must be after start")
    people = [a.strip() for a in (attendees or []) if a and a.strip()]
    row = conn.execute(
        "INSERT INTO events (title, start_at, end_at, attendees) VALUES (%s, %s, %s, %s) RETURNING *",
        (title, start, end, people),
    ).fetchone()
    return Event(**row)


def update_event(
    conn: psycopg.Connection,
    event_id: int,
    title: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> Event:
    """Change only the fields that are given. The result must still have end after start."""
    if title is None and start is None and end is None:
        raise InvalidArgumentError("Nothing to update: give a title, start or end")
    current = get_event(conn, event_id)
    new_title = require_text(title, "title") if title is not None else current.title
    new_start = to_utc(start) if start is not None else current.start_at
    new_end = to_utc(end) if end is not None else current.end_at
    if new_end <= new_start:
        raise InvalidArgumentError("end must be after start")
    row = conn.execute(
        "UPDATE events SET title = %s, start_at = %s, end_at = %s WHERE id = %s RETURNING *",
        (new_title, new_start, new_end, event_id),
    ).fetchone()
    return Event(**row)


def delete_event(conn: psycopg.Connection, event_id: int) -> Event:
    """Delete and return the removed event (so the caller can confirm what was deleted)."""
    row = conn.execute("DELETE FROM events WHERE id = %s RETURNING *", (event_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"Event {event_id} not found")
    return Event(**row)

async def list_events_between(conn, start: datetime, end: datetime) -> list[dict]:
    """Events overlapping [start, end)."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            # CHECK: table and column names
            "SELECT id, title, start_at, end_at FROM events "
            "WHERE start_at < %s AND end_at > %s ORDER BY start_at",
            (end, start),
        )
        return await cur.fetchall()