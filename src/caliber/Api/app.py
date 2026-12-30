"""The Caliber API.

Run it from the repo root (tool server and Ollama must be running):
    uv run python -m caliber.Api.app

Start it this way, not with a bare `uvicorn` command. On Windows uvicorn picks an event
loop that psycopg's async mode cannot use; main() supplies the right one.

Version 1 returns whole responses (no streaming).
"""

import asyncio
from collections.abc import Awaitable
from contextlib import asynccontextmanager
from tracemalloc import start
from typing import Any
from datetime import datetime
from pydantic import AwareDatetime
from caliber.Db.events import list_events_between 

import httpx
import ollama
import psycopg
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastmcp import Client
from langchain_core.messages import BaseMessage

from caliber.Agent.mcp_tools import load_mcp_tools
from caliber.Agent.runner import AgentRunner, ThreadStateError, TurnResult, run_async
from caliber.Api.schemas import (
    ApproveRequest,
    ChatRequest,
    ChatResponse,
    MessageOut,
    PendingOut,
    ReadyResponse,
    ThreadState,
    ThreadSummary,
    ToolCallOut,
    ToolInfo,
)
from caliber.config import Settings, get_settings
from caliber.Db.seed import seed_database
from caliber.Tools.registry import tool_class


# ---------- readiness checks (module-level so tests can replace them) ----------


async def check_database(settings: Settings) -> bool:
    def ping() -> bool:
        with psycopg.connect(settings.database_url, connect_timeout=3) as conn:
            conn.execute("SELECT 1")
        return True

    try:
        return await asyncio.to_thread(ping)
    except Exception:  # noqa: BLE001 - any failure means "not ready"
        return False


async def check_tool_server(settings: Settings) -> bool:
    try:
        async with Client(settings.mcp_server_url) as client:
            await client.list_tools()  # proves the server is up and really answers
        return True
    except Exception:  # noqa: BLE001
        return False


async def check_model_server(settings: Settings, model_name: str) -> bool:
    """Ollama is reachable and the configured model has been pulled."""
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            response = await client.get(f"{settings.ollama_base_url}/api/tags")
        names = [m["name"] for m in response.json().get("models", [])]
        return any(n == model_name or n.split(":")[0] == model_name for n in names)
    except Exception:  # noqa: BLE001
        return False


# ---------- conversion helpers ----------


def _pending_out(pending: dict[str, Any] | None) -> PendingOut | None:
    if pending is None:
        return None
    return PendingOut(
        type=pending["type"],
        tool_call_id=pending["tool_call_id"],
        tool=pending.get("tool"),
        args=pending.get("args"),
        summary=pending.get("summary"),
        question=pending.get("question"),
    )


def _chat_response(result: TurnResult, runner: AgentRunner) -> ChatResponse:
    config = runner.run_config
    return ChatResponse(
        thread_id=result.thread_id,
        status=result.status,
        reply=result.reply,
        tool_calls=[ToolCallOut(**call) for call in result.tool_calls],
        pending=_pending_out(result.pending),
        model=config.model_name,
        thinking_mode=config.thinking_mode,
        prompt_version=config.prompt_version,
    )


def _message_out(message: BaseMessage) -> MessageOut:
    return MessageOut(
        role=message.type,  # "human", "ai" or "tool"
        content=str(message.content),
        tool_calls=getattr(message, "tool_calls", None) or None,
        tool_call_id=getattr(message, "tool_call_id", None),
        name=getattr(message, "name", None),
    )


def _preview(values: dict[str, Any], pending: dict[str, Any] | None) -> str:
    """A short line for the thread list. A paused thread shows what it is waiting for."""
    if pending is not None:
        text = pending.get("summary") or pending.get("question") or ""
    else:
        messages = values.get("messages", [])
        text = str(messages[-1].content) if messages else ""
    return text.replace("\n", " ")[:80]


def _is_unreachable(error: BaseException) -> bool:
    """True if the error (or one of its causes) means a service could not be reached.

    Checked by name and message as well as by type, because the HTTP libraries underneath
    (httpx, httpx2, FastMCP's client) each raise their own connection error classes.
    """
    for _ in range(5):  # walk the chain of causes
        if (
            isinstance(error, ConnectionError)
            or type(error).__name__ == "ConnectError"
            or "failed to connect" in str(error).lower()
        ):
            return True
        if error.__cause__ is None:
            return False
        error = error.__cause__
    return False


async def _agent_call(call: Awaitable[TurnResult]) -> TurnResult:
    """Await an agent call and turn its known failures into clear HTTP errors."""
    try:
        return await call
    except ThreadStateError as error:
        raise HTTPException(409, str(error)) from None
    except ollama.ResponseError as error:  # for example: the configured model has not been pulled
        raise HTTPException(502, f"The model server returned an error: {error.error}") from None
    except Exception as error:
        if _is_unreachable(error):
            raise HTTPException(
                503, "A required service is not reachable (model server or tool server). Check GET /ready."
            ) from None
        raise


# ---------- the app ----------


def create_app(runner: AgentRunner | None = None, settings: Settings | None = None) -> FastAPI:
    """Build the app. Tests pass their own runner (scripted model) and settings."""
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        active = runner
        if active is None:
            try:
                tools = await load_mcp_tools(settings.mcp_server_url)
            except Exception as error:
                raise RuntimeError(
                    f"Cannot reach the tool server at {settings.mcp_server_url} ({error}). "
                    "Start it first, in another terminal: uv run python -m caliber.Tools.server"
                ) from None
            active = AgentRunner(settings.run_config(), settings, tools=tools)
        async with active:
            app.state.runner = active
            yield

    app = FastAPI(title="Caliber", version="0.1.0", lifespan=lifespan)

    def get_runner(request: Request) -> AgentRunner:
        return request.app.state.runner

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready", response_model=ReadyResponse)
    async def ready(request: Request):
        model_name = get_runner(request).run_config.model_name
        database, tool_server, model_server = await asyncio.gather(
            check_database(settings),
            check_tool_server(settings),
            check_model_server(settings, model_name),
        )
        checks = {"database": database, "tool_server": tool_server, "model_server": model_server}
        everything_up = all(checks.values())
        body = ReadyResponse(status="ready" if everything_up else "not_ready", checks=checks)
        return JSONResponse(body.model_dump(), status_code=200 if everything_up else 503)

    @app.get("/tools", response_model=list[ToolInfo])
    async def list_tools(request: Request):
        return [
            ToolInfo(
                name=t.name,
                description=t.description or "",
                tool_class=tool_class(t.name),
                parameters=t.args_schema if isinstance(t.args_schema, dict) else {},
            )
            for t in get_runner(request).tools
        ]

    @app.post("/chat", response_model=ChatResponse)
    async def chat(body: ChatRequest, request: Request):
        runner = get_runner(request)
        if body.thread_id is not None and await runner.describe_thread(body.thread_id) is None:
            raise HTTPException(404, f"Thread {body.thread_id} not found")
        result = await _agent_call(runner.send(body.message, body.thread_id))
        return _chat_response(result, runner)

    @app.post("/threads/{thread_id}/approve", response_model=ChatResponse)
    async def approve(thread_id: str, body: ApproveRequest, request: Request):
        runner = get_runner(request)
        if await runner.describe_thread(thread_id) is None:
            raise HTTPException(404, f"Thread {thread_id} not found")
        result = await _agent_call(runner.decide(thread_id, body.decision, body.note))
        return _chat_response(result, runner)

    @app.get("/threads/{thread_id}", response_model=ThreadState)
    async def get_thread(thread_id: str, request: Request):
        info = await get_runner(request).describe_thread(thread_id)
        if info is None:
            raise HTTPException(404, f"Thread {thread_id} not found")
        values = info["values"]
        return ThreadState(
            thread_id=thread_id,
            status=info["status"],
            messages=[_message_out(m) for m in values.get("messages", [])],
            tool_call_log=[ToolCallOut(**c) for c in values.get("tool_call_log", [])],
            pending=_pending_out(info["pending"]),
            run_config=values.get("run_config", {}),
        )

    @app.get("/threads", response_model=list[ThreadSummary])
    async def list_threads(request: Request, limit: int = 50):
        threads = await get_runner(request).list_threads(limit=min(max(limit, 1), 200))
        return [
            ThreadSummary(
                thread_id=t["thread_id"],
                status=t["status"],
                last_message_preview=_preview(t["values"], t["pending"]),
                updated_at=t["updated_at"],
            )
            for t in threads
        ]

    @app.get("/events")  # CHECK: app or router variable
    async def get_events(start: AwareDatetime, end: AwareDatetime):
        # CHECK: use the same database URL setting as the rest of the app
        async with await psycopg.AsyncConnection.connect(settings.database_url) as conn:
            return await list_events_between(conn, start, end)

    @app.post("/admin/reset")
    async def admin_reset():
        """Reset the app database to the seed fixture. Only exists when ENABLE_ADMIN is true."""
        if not settings.enable_admin:
            raise HTTPException(404, "Not found")
        version = await asyncio.to_thread(seed_database, settings.database_url)
        return {"reset": True, "fixture_version": version}

    

    return app




def main() -> None:
    import uvicorn

    settings = get_settings()
    config = uvicorn.Config(
        "caliber.Api.app:create_app",
        factory=True,
        host=settings.api_host,
        port=settings.api_port,
        loop="none",  # we supply the event loop below
    )
    run_async(uvicorn.Server(config).serve())


if __name__ == "__main__":
    main()
