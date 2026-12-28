"""FastMCP tool server: the 14 tools the agent can call.

Run it from the repo root:
    uv run python -m caliber.Tools.server

Every tool returns the {"ok": ...} envelope from results.py. Dates and times arrive
as ISO 8601 *strings* and are parsed here, so a bad value becomes an
invalid_argument result in the same envelope as every other failure.

The tool descriptions below are deliberately plain: they are the baseline. Rewriting
them is an eval iteration, and it only shows an improvement if the starting point is
the honest first draft. They are the model's only instructions for using each tool.
"""

from collections.abc import Callable
from datetime import date, datetime
from typing import Any

import psycopg
from fastmcp import FastMCP

from caliber.config import get_settings
from caliber.Db import contacts, drafts, events, notes, tasks
from caliber.Db._common import to_utc
from caliber.Db.connection import get_connection
from caliber.Db.errors import ConflictError, InvalidArgumentError
from caliber.Db.models import Event
from caliber.Tools import clock
from caliber.Tools.registry import annotations_for
from caliber.Tools.results import run_tool

mcp = FastMCP("caliber-tools")


def tool(fn: Callable[..., Any]) -> Any:
    """Register a function as a tool, with MCP annotations derived from the registry."""
    return mcp.tool(annotations=annotations_for(fn.__name__))(fn)


def _connect():
    """Open a database connection. Tests replace this to point at the eval database."""
    return get_connection()


def _run(action: Callable[[psycopg.Connection], Any]) -> dict[str, Any]:
    """Run an action inside one transaction and return the result envelope."""

    def call() -> Any:
        with _connect() as conn:
            return action(conn)

    return run_tool(call)


# ---------- argument parsing ----------


def _parse_date(value: str, field: str) -> date:
    try:
        return date.fromisoformat(value.strip())
    except (ValueError, AttributeError):
        raise InvalidArgumentError(f"{field} must be an ISO 8601 date like 2026-03-06") from None


def _parse_datetime(value: str, field: str) -> datetime:
    text = value.strip() if isinstance(value, str) else ""
    if "T" not in text and " " not in text:
        raise InvalidArgumentError(
            f"{field} must include a time, like 2026-03-06T16:00:00+00:00"
        )
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        raise InvalidArgumentError(
            f"{field} must be an ISO 8601 datetime like 2026-03-06T16:00:00+00:00"
        ) from None


def _overlap_error(clashes: list[Event]) -> ConflictError:
    names = "; ".join(f"'{c.title}' (id {c.id})" for c in clashes)
    return ConflictError(
        f"The time overlaps existing events: {names}",
        details={"conflicting_events": [c.model_dump(mode="json") for c in clashes]},
    )


# ---------- clock ----------


@tool
def get_current_datetime() -> dict[str, Any]:
    """Get the current date and time."""

    def action() -> dict[str, str]:
        now = clock.now()
        return {"now": now.isoformat(), "weekday": now.strftime("%A"), "timezone": "UTC"}

    return run_tool(action)


# ---------- calendar ----------


@tool
def list_events(start_date: str, end_date: str) -> dict[str, Any]:
    """List calendar events between two dates (YYYY-MM-DD, both included)."""
    return _run(
        lambda conn: events.list_events(
            conn, _parse_date(start_date, "start_date"), _parse_date(end_date, "end_date")
        )
    )


@tool
def create_event(
    title: str, start: str, end: str, attendees: list[str] | None = None
) -> dict[str, Any]:
    """Create a calendar event. Start and end are ISO 8601 datetimes."""

    def action(conn: psycopg.Connection) -> Event:
        start_at = to_utc(_parse_datetime(start, "start"))
        end_at = to_utc(_parse_datetime(end, "end"))
        if end_at > start_at:  # an inverted range is reported as invalid_argument by the Db layer
            clashes = events.find_overlapping(conn, start_at, end_at)
            if clashes:
                raise _overlap_error(clashes)
        return events.create_event(conn, title, start_at, end_at, attendees)

    return _run(action)


@tool
def update_event(
    event_id: int, title: str | None = None, start: str | None = None, end: str | None = None
) -> dict[str, Any]:
    """Change the title, start or end of an event."""

    def action(conn: psycopg.Connection) -> Event:
        new_start = _parse_datetime(start, "start") if start is not None else None
        new_end = _parse_datetime(end, "end") if end is not None else None
        current = events.get_event(conn, event_id)
        if new_start is not None or new_end is not None:  # a rename alone never conflicts
            start_at = to_utc(new_start) if new_start is not None else current.start_at
            end_at = to_utc(new_end) if new_end is not None else current.end_at
            if end_at > start_at:
                clashes = events.find_overlapping(conn, start_at, end_at, exclude_id=event_id)
                if clashes:
                    raise _overlap_error(clashes)
        return events.update_event(conn, event_id, title=title, start=new_start, end=new_end)

    return _run(action)


@tool
def delete_event(event_id: int) -> dict[str, Any]:
    """Delete a calendar event."""
    return _run(lambda conn: events.delete_event(conn, event_id))


# ---------- tasks ----------


@tool
def list_tasks(status: str = "open", due_before: str | None = None) -> dict[str, Any]:
    """List tasks. Status is open, done or all. due_before is a date (YYYY-MM-DD)."""
    return _run(
        lambda conn: tasks.list_tasks(
            conn,
            status=status,
            due_before=_parse_date(due_before, "due_before") if due_before is not None else None,
        )
    )


@tool
def create_task(
    title: str, due_date: str | None = None, priority: str = "medium"
) -> dict[str, Any]:
    """Create a task. Priority is low, medium or high. due_date is YYYY-MM-DD."""
    return _run(
        lambda conn: tasks.create_task(
            conn,
            title,
            due_date=_parse_date(due_date, "due_date") if due_date is not None else None,
            priority=priority,
        )
    )


@tool
def complete_task(task_id: int) -> dict[str, Any]:
    """Mark a task as done."""
    return _run(lambda conn: tasks.complete_task(conn, task_id))


# ---------- notes ----------


@tool
def search_notes(query: str) -> dict[str, Any]:
    """Search notes by keyword."""
    return _run(lambda conn: notes.search_notes(conn, query))


@tool
def add_note(body: str, title: str | None = None) -> dict[str, Any]:
    """Save a note."""
    return _run(lambda conn: notes.add_note(conn, body, clock.now(), title=title))


@tool
def delete_note(note_id: int) -> dict[str, Any]:
    """Delete a note."""
    return _run(lambda conn: notes.delete_note(conn, note_id))


# ---------- contacts ----------


@tool
def find_contact(name: str) -> dict[str, Any]:
    """Find contacts by name."""
    return _run(lambda conn: contacts.find_contact(conn, name))


# ---------- email ----------


@tool
def draft_email(to: str, subject: str, body: str) -> dict[str, Any]:
    """Write an email draft. Nothing is sent."""
    return _run(lambda conn: drafts.create_draft(conn, to, subject, body, clock.now()))


@tool
def send_draft(draft_id: int) -> dict[str, Any]:
    """Send a drafted email."""
    # Writes a row to the outbox table and sends nothing. The registry marks it consequential.
    return _run(lambda conn: drafts.queue_draft(conn, draft_id, clock.now()))


def main() -> None:
    settings = get_settings()
    mcp.run(transport="http", host=settings.mcp_host, port=settings.mcp_port)


if __name__ == "__main__":
    main()
