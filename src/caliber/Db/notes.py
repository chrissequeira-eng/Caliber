"""Notes: search, add, delete."""

from datetime import datetime

import psycopg

from caliber.Db._common import like_pattern, require_text, to_utc
from caliber.Db.errors import InvalidArgumentError, NotFoundError
from caliber.Db.models import Note


def search_notes(conn: psycopg.Connection, query: str) -> list[Note]:
    """Notes whose title or body contains every word of the query (case-insensitive).

    Newest first. LIKE wildcards typed by the caller are treated as plain text.
    """
    words = query.split()
    if not words:
        raise InvalidArgumentError("query must not be empty")

    clause = " AND ".join(["(title ILIKE %s OR body ILIKE %s)"] * len(words))
    params = [like_pattern(word) for word in words for _ in range(2)]
    rows = conn.execute(
        f"SELECT * FROM notes WHERE {clause} ORDER BY created_at DESC, id", params
    ).fetchall()
    return [Note(**row) for row in rows]


def add_note(
    conn: psycopg.Connection, body: str, now: datetime, title: str | None = None
) -> Note:
    """Create a note. `now` comes from the (frozen) clock, never from the database."""
    body = require_text(body, "body")
    clean_title = title.strip() if title and title.strip() else None
    row = conn.execute(
        "INSERT INTO notes (title, body, created_at) VALUES (%s, %s, %s) RETURNING *",
        (clean_title, body, to_utc(now)),
    ).fetchone()
    return Note(**row)


def delete_note(conn: psycopg.Connection, note_id: int) -> Note:
    """Delete and return the removed note."""
    row = conn.execute("DELETE FROM notes WHERE id = %s RETURNING *", (note_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"Note {note_id} not found")
    return Note(**row)
