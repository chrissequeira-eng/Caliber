"""Tasks: list, create, complete."""

from datetime import date

import psycopg

from caliber.Db._common import require_text
from caliber.Db.errors import InvalidArgumentError, NotFoundError
from caliber.Db.models import PRIORITIES, TASK_STATUSES, Task


def list_tasks(
    conn: psycopg.Connection, status: str = "open", due_before: date | None = None
) -> list[Task]:
    """Tasks filtered by status ('open', 'done' or 'all').

    If due_before is given, only tasks due strictly before that date are returned
    (tasks with no due date are excluded). Soonest due first, undated tasks last.
    """
    if status != "all" and status not in TASK_STATUSES:
        raise InvalidArgumentError(f"status must be one of: {', '.join((*TASK_STATUSES, 'all'))}")

    clauses: list[str] = []
    params: list[object] = []
    if status != "all":
        clauses.append("status = %s")
        params.append(status)
    if due_before is not None:
        clauses.append("due_date < %s")
        params.append(due_before)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    rows = conn.execute(
        f"SELECT * FROM tasks {where} ORDER BY due_date NULLS LAST, id", params
    ).fetchall()
    return [Task(**row) for row in rows]


def create_task(
    conn: psycopg.Connection,
    title: str,
    due_date: date | None = None,
    priority: str = "medium",
) -> Task:
    title = require_text(title, "title")
    if priority not in PRIORITIES:
        raise InvalidArgumentError(f"priority must be one of: {', '.join(PRIORITIES)}")
    row = conn.execute(
        "INSERT INTO tasks (title, due_date, priority) VALUES (%s, %s, %s) RETURNING *",
        (title, due_date, priority),
    ).fetchone()
    return Task(**row)


def complete_task(conn: psycopg.Connection, task_id: int) -> Task:
    """Mark a task done. Completing an already-done task is allowed and changes nothing."""
    row = conn.execute(
        "UPDATE tasks SET status = 'done' WHERE id = %s RETURNING *", (task_id,)
    ).fetchone()
    if row is None:
        raise NotFoundError(f"Task {task_id} not found")
    return Task(**row)
