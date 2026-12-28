"""Email drafts and the outbox.

Nothing here sends email. queue_draft() writes a row to the outbox table and that
is all: it is the stand-in for the consequential send_draft tool.
"""

import re
from datetime import datetime

import psycopg

from caliber.Db._common import require_text, to_utc
from caliber.Db.errors import ConflictError, InvalidArgumentError, NotFoundError
from caliber.Db.models import Draft, OutboxEntry

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def create_draft(
    conn: psycopg.Connection, to_email: str, subject: str, body: str, now: datetime
) -> Draft:
    to_email = require_text(to_email, "to")
    if not _EMAIL.match(to_email):
        raise InvalidArgumentError(f"'{to_email}' is not a valid email address")
    row = conn.execute(
        "INSERT INTO drafts (to_email, subject, body, created_at) VALUES (%s, %s, %s, %s) RETURNING *",
        (to_email, require_text(subject, "subject"), require_text(body, "body"), to_utc(now)),
    ).fetchone()
    return Draft(**row)


def get_draft(conn: psycopg.Connection, draft_id: int) -> Draft:
    row = conn.execute("SELECT * FROM drafts WHERE id = %s", (draft_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"Draft {draft_id} not found")
    return Draft(**row)


def queue_draft(conn: psycopg.Connection, draft_id: int, now: datetime) -> OutboxEntry:
    """Queue a draft in the outbox. A draft can be queued only once."""
    get_draft(conn, draft_id)  # raises not_found if it does not exist
    already = conn.execute("SELECT 1 FROM outbox WHERE draft_id = %s", (draft_id,)).fetchone()
    if already is not None:
        raise ConflictError(f"Draft {draft_id} has already been queued")
    row = conn.execute(
        "INSERT INTO outbox (draft_id, queued_at) VALUES (%s, %s) RETURNING *",
        (draft_id, to_utc(now)),
    ).fetchone()
    return OutboxEntry(**row)
