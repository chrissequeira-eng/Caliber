"""Shared test fixtures.

The database tests run against the EVAL database, never the app database. Each
test starts from a freshly reset and seeded database, so tests cannot affect
each other. Docker Compose must be running (docker compose up -d --wait).
"""

import asyncio
import os

# Tests pin the clock to the fixture date (a Monday), whatever .env or the shell say.
# This must happen before caliber.config is imported. Tool servers started by the tests
# inherit it.
os.environ["FROZEN_NOW"] = "2026-03-02T09:00:00"

import pytest  # noqa: E402

from caliber.config import get_settings  # noqa: E402
from caliber.Db.connection import get_connection  # noqa: E402
from caliber.Db.seed import seed_database  # noqa: E402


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