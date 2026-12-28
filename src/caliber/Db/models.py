"""Typed row models. Rows come back from Postgres as dicts, so Event(**row) works.

Use model_dump(mode="json") to get JSON-safe output (ISO 8601 strings) for tool results.
"""

from datetime import date, datetime
from typing import Literal, get_args

from pydantic import BaseModel

Priority = Literal["low", "medium", "high"]
TaskStatus = Literal["open", "done"]

PRIORITIES: tuple[str, ...] = get_args(Priority)
TASK_STATUSES: tuple[str, ...] = get_args(TaskStatus)


class Event(BaseModel):
    id: int
    title: str
    start_at: datetime
    end_at: datetime
    attendees: list[str]


class Task(BaseModel):
    id: int
    title: str
    due_date: date | None
    priority: Priority
    status: TaskStatus


class Note(BaseModel):
    id: int
    title: str | None
    body: str
    created_at: datetime


class Contact(BaseModel):
    id: int
    name: str
    email: str


class Draft(BaseModel):
    id: int
    to_email: str
    subject: str
    body: str
    created_at: datetime


class OutboxEntry(BaseModel):
    id: int
    draft_id: int
    queued_at: datetime
