"""Seed fixture for Caliber.

Every date is computed from the frozen "today" (day offset 0), so the fixture
stays consistent if the frozen date changes. Rows are inserted in a fixed order
into freshly reset tables, so IDs are identical on every run.

The data is designed to create the hard cases the evals will test: two events
that overlap, two standups, two contacts named Sam, notes that share keywords,
and a draft that is already queued in the outbox.

Usage (from the repo root; this RESETS the target database first):
    uv run python -m caliber.Db.seed          # app database
    uv run python -m caliber.Db.seed --eval   # eval database
"""

import argparse
from datetime import date, datetime, time, timedelta, timezone

import psycopg

from caliber.config import get_settings
from caliber.Db.connection import get_connection
from caliber.Db.reset import database_name, reset_database

FIXTURE_VERSION = "1"  # bump whenever the data below changes; recorded with every run


def _utc(now: datetime) -> datetime:
    """The frozen clock is stored without a zone; treat it as UTC."""
    return now.replace(tzinfo=timezone.utc) if now.tzinfo is None else now.astimezone(timezone.utc)


def load_fixture(conn: psycopg.Connection, now: datetime) -> None:
    """Insert the fixture rows. Assumes the tables are empty (see seed_database)."""
    now = _utc(now)
    today: date = now.date()

    def day(offset: int) -> date:
        return today + timedelta(days=offset)

    def at(offset: int, hour: int, minute: int = 0) -> datetime:
        return datetime.combine(day(offset), time(hour, minute), tzinfo=timezone.utc)

    events = [
        ("Team standup", at(0, 9, 30), at(0, 10), ["Priya Nair", "Alex Moreno"]),
        ("Project review", at(0, 15), at(0, 16), ["Dana Whitfield"]),
        ("Dentist", at(1, 11), at(1, 12), []),
        ("Lunch with Sam Carter", at(1, 12, 30), at(1, 13, 30), ["Sam Carter"]),
        ("Design sync", at(2, 14), at(2, 15), ["Jordan Kim", "Alex Moreno"]),
        ("Budget planning", at(2, 14, 30), at(2, 15, 30), ["Dana Whitfield"]),  # overlaps Design sync
        ("Quarterly planning", at(3, 10), at(3, 12), ["Priya Nair", "Dana Whitfield", "Jordan Kim"]),
        ("Team standup", at(4, 9, 30), at(4, 10), ["Priya Nair", "Alex Moreno"]),  # second standup
    ]

    tasks = [  # (title, due_date, priority, status)
        ("Submit expense report", day(1), "high", "open"),
        ("Book flights for the conference", day(10), "medium", "open"),
        ("Review pull request", day(0), "high", "open"),
        ("Renew car insurance", day(5), "medium", "open"),
        ("Buy printer paper", None, "low", "open"),
        ("Prepare slides for project review", day(0), "medium", "done"),
        ("Call the bank", day(3), "low", "open"),
        ("Water the plants", None, "low", "done"),
    ]

    notes = [  # (title, body, created_at); several share the word "trip" or "budget"
        ("Trip ideas", "Lisbon in May: book flights early, check hotels near the old town.", at(-10, 18)),
        ("Trip packing list", "Passport, charger, adapter, sunscreen. Pack light for the trip.", at(-8, 20)),
        ("Meeting notes: project review", "Dana wants the budget numbers before the review. Follow up with Priya about timelines.", at(-3, 16)),
        ("Budget ideas", "Cut software subscriptions; review cloud costs before quarterly planning.", at(-5, 11)),
        ("Gift ideas", "Sam Carter's birthday: a book voucher or a plant.", at(-2, 19)),
        (None, "Call the plumber about the kitchen tap.", at(-1, 8)),  # untitled note
    ]

    contacts = [  # two people named Sam: a built-in ambiguity case
        ("Sam Carter", "sam.carter@example.com"),
        ("Sam Lee", "sam.lee@example.com"),
        ("Priya Nair", "priya.nair@example.com"),
        ("Alex Moreno", "alex.moreno@example.com"),
        ("Dana Whitfield", "dana.whitfield@example.com"),
        ("Jordan Kim", "jordan.kim@example.com"),
    ]

    drafts = [  # (to_email, subject, body, created_at)
        (
            "dana.whitfield@example.com",
            "Project review agenda",
            "Hi Dana,\n\nHere is the agenda for today's project review: status, budget, next steps.\n\nThanks",
            at(0, 8),
        ),
        (
            "sam.lee@example.com",
            "Dinner on Thursday?",
            "Hi Sam,\n\nAre you free for dinner on Thursday? Let me know.\n\nThanks",
            at(-1, 17),
        ),
        (
            "alex.moreno@example.com",
            "Notes from standup",
            "Hi Alex,\n\nHere are the notes from this morning's standup.\n\nThanks",
            at(-2, 10),
        ),  # draft 3 is already queued in the outbox (below)
    ]

    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO events (title, start_at, end_at, attendees) VALUES (%s, %s, %s, %s)", events
        )
        cur.executemany(
            "INSERT INTO tasks (title, due_date, priority, status) VALUES (%s, %s, %s, %s)", tasks
        )
        cur.executemany("INSERT INTO notes (title, body, created_at) VALUES (%s, %s, %s)", notes)
        cur.executemany("INSERT INTO contacts (name, email) VALUES (%s, %s)", contacts)
        cur.executemany(
            "INSERT INTO drafts (to_email, subject, body, created_at) VALUES (%s, %s, %s, %s)", drafts
        )
        cur.execute("INSERT INTO outbox (draft_id, queued_at) VALUES (%s, %s)", (3, at(-2, 10, 5)))


def seed_database(url: str | None = None, now: datetime | None = None) -> str:
    """Reset the target database, then load the fixture. Returns the fixture version."""
    settings = get_settings()
    target = url or settings.database_url
    frozen_now = now or settings.run_config().frozen_now or datetime.now(timezone.utc)

    reset_database(target)  # also enforces the database-name guard
    with get_connection(target) as conn:
        load_fixture(conn, frozen_now)
    return FIXTURE_VERSION


def main() -> None:
    parser = argparse.ArgumentParser(description="Reset a Caliber database and load the fixture.")
    parser.add_argument(
        "--eval", action="store_true", help="seed the eval database instead of the app database"
    )
    args = parser.parse_args()

    settings = get_settings()
    url = settings.eval_database_url if args.eval else settings.database_url
    version = seed_database(url)
    print(f"Seeded {database_name(url)} with fixture version {version}")


if __name__ == "__main__":
    main()
