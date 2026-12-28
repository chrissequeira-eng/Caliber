"""Reset a Caliber database to a clean, known state.

Applies the schema, empties every table and restarts the ID counters, so IDs
come out identical on every reset. Refuses to touch any database other than the
app and eval databases (never the LangGraph checkpoints one).

Usage (from the repo root):
    uv run python -m caliber.Db.reset          # app database
    uv run python -m caliber.Db.reset --eval   # eval database
"""

import argparse
from pathlib import Path

from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from caliber.config import get_settings
from caliber.Db.connection import get_connection

SCHEMA_PATH = Path(__file__).parent / "schema.sql"
ALLOWED_DATABASES = {"caliber_app", "caliber_eval"}
TABLES = ("events", "tasks", "notes", "contacts", "drafts", "outbox")


def database_name(url: str) -> str:
    """The database name inside a connection URL."""
    return conninfo_to_dict(url).get("dbname", "")


def reset_database(url: str | None = None) -> None:
    """Apply the schema, then empty every table and restart the ID counters."""
    target = url or get_settings().database_url
    name = database_name(target)
    if name not in ALLOWED_DATABASES:
        raise ValueError(
            f"Refusing to reset database {name!r}; allowed: {sorted(ALLOWED_DATABASES)}"
        )

    tables = sql.SQL(", ").join(sql.Identifier(t) for t in TABLES)
    with get_connection(target) as conn:
        conn.execute(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.execute(sql.SQL("TRUNCATE {} RESTART IDENTITY CASCADE").format(tables))


def main() -> None:
    parser = argparse.ArgumentParser(description="Reset a Caliber database.")
    parser.add_argument(
        "--eval", action="store_true", help="reset the eval database instead of the app database"
    )
    args = parser.parse_args()

    settings = get_settings()
    url = settings.eval_database_url if args.eval else settings.database_url
    reset_database(url)
    print(f"Reset {database_name(url)}")


if __name__ == "__main__":
    main()
