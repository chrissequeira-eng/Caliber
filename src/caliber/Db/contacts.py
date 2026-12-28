"""Contacts: find by name."""

import psycopg

from caliber.Db._common import like_pattern
from caliber.Db.errors import InvalidArgumentError
from caliber.Db.models import Contact


def find_contact(conn: psycopg.Connection, name: str) -> list[Contact]:
    """Contacts whose name contains every word given (case-insensitive).

    Returns a list on purpose: "Sam" matches two people, and it is the agent's job
    to notice the ambiguity instead of guessing.
    """
    words = name.split()
    if not words:
        raise InvalidArgumentError("name must not be empty")

    clause = " AND ".join(["name ILIKE %s"] * len(words))
    rows = conn.execute(
        f"SELECT * FROM contacts WHERE {clause} ORDER BY id",
        [like_pattern(word) for word in words],
    ).fetchall()
    return [Contact(**row) for row in rows]
