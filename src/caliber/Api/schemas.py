"""Request and response models for the API."""

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, StringConstraints

Status = Literal["completed", "awaiting_approval", "awaiting_user"]
NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


# ---------- requests ----------


class ChatRequest(BaseModel):
    message: NonEmptyText
    thread_id: str | None = None  # omit to start a new thread


class ApproveRequest(BaseModel):
    decision: Literal["approve", "reject"]
    note: str | None = None


# ---------- responses ----------


class ToolCallOut(BaseModel):
    tool: str
    args: dict[str, Any]
    result: Any
    ok: bool
    approved: bool | None  # None unless the tool is consequential


class PendingOut(BaseModel):
    """What the thread is waiting for: an approval decision, or an answer to a question."""

    type: Literal["approval", "question"]
    tool_call_id: str
    tool: str | None = None  # approval only
    args: dict[str, Any] | None = None  # approval only
    summary: str | None = None  # approval only: what the user is being asked to approve
    question: str | None = None  # question only


class ChatResponse(BaseModel):
    thread_id: str
    status: Status
    reply: str | None  # the answer, or the question when status is awaiting_user
    tool_calls: list[ToolCallOut]  # tool calls made during this turn
    pending: PendingOut | None
    model: str
    thinking_mode: bool
    prompt_version: str


class MessageOut(BaseModel):
    role: Literal["human", "ai", "tool"]
    content: str
    tool_calls: list[dict[str, Any]] | None = None  # ai messages
    tool_call_id: str | None = None  # tool messages
    name: str | None = None  # tool messages


class ThreadState(BaseModel):
    thread_id: str
    status: Status
    messages: list[MessageOut]
    tool_call_log: list[ToolCallOut]
    pending: PendingOut | None
    run_config: dict[str, Any]


class ThreadSummary(BaseModel):
    thread_id: str
    status: Status
    last_message_preview: str
    updated_at: datetime | None


class ToolInfo(BaseModel):
    name: str
    description: str
    tool_class: Literal["read_only", "reversible", "consequential"]
    parameters: dict[str, Any]


class ReadyResponse(BaseModel):
    status: Literal["ready", "not_ready"]
    checks: dict[str, bool]
