"""The clock: real by default, frozen when FROZEN_NOW is set. Seeding follows the same rule."""

from datetime import date, datetime, timezone

from caliber.config import get_settings
from caliber.Db import events
from caliber.Db.connection import get_connection
from caliber.Db.seed import seed_database
from caliber.Tools import clock

EVAL_URL = get_settings().eval_database_url


def with_frozen(monkeypatch, value):
    """Make the clock (and seeding) see FROZEN_NOW=value for the duration of a test."""
    settings = get_settings().model_copy(update={"frozen_now": value})
    monkeypatch.setattr(clock, "get_settings", lambda: settings)
    monkeypatch.setattr("caliber.Db.seed.get_settings", lambda: settings)


def test_clock_uses_the_real_time_when_nothing_is_frozen(monkeypatch):
    with_frozen(monkeypatch, None)
    assert abs((clock.now() - datetime.now(timezone.utc)).total_seconds()) < 5


def test_clock_returns_the_frozen_time_when_one_is_set(monkeypatch):
    with_frozen(monkeypatch, datetime(2030, 1, 7, 9, 0))
    assert clock.now() == datetime(2030, 1, 7, 9, 0, tzinfo=timezone.utc)


def test_seed_data_is_built_around_the_real_today_when_nothing_is_frozen(monkeypatch):
    with_frozen(monkeypatch, None)
    seed_database(EVAL_URL)
    today = datetime.now(timezone.utc).date()
    with get_connection(EVAL_URL) as conn:
        todays_events = events.list_events(conn, today, today)
    assert [e.id for e in todays_events] == [1, 2]  # the standup and the 3pm project review are "today"


def test_the_pinned_test_clock_is_the_fixture_date():
    assert clock.now().date() == date(2026, 3, 2)
