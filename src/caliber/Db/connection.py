"""Database connections.

The URL decision lives here and nowhere else: callers either pass a URL
explicitly (the eval harness passes EVAL_DATABASE_URL) or get the app database.
"""

from collections.abc import Generator
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

from caliber.config import get_settings


@contextmanager
def get_connection(url: str | None = None) -> Generator[psycopg.Connection, None, None]:
    """Open a short-lived connection that returns rows as dicts.

    Commits if the block succeeds, rolls back if it raises, and always closes.
    """
    target = url or get_settings().database_url
    with psycopg.connect(target, row_factory=dict_row) as conn:
        yield conn
