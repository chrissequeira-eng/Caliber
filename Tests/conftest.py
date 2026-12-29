"""Shared test fixtures.

The database tests run against the EVAL database, never the app database. Each
test starts from a freshly reset and seeded database, so tests cannot affect
each other. Docker Compose must be running (docker compose up -d --wait).
"""

import asyncio

import pytest

from caliber.config import get_settings
from caliber.Db.connection import get_connection
from caliber.Db.seed import seed_database


@pytest.fixture
def conn():
    url = get_settings().eval_database_url
    seed_database(url)
    with get_connection(url) as connection:
        yield connection


def pytest_asyncio_loop_factories(config, item):
    """Run async tests on a Selector event loop.

    psycopg's async mode cannot use the Proactor loop that Windows defaults to.
    """
    return {"selector": asyncio.SelectorEventLoop}
