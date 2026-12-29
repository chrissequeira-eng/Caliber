"""AgentRunner: the one interface the API and the eval harness use to drive the agent.

    async with AgentRunner(run_config) as runner:
        result = await runner.send("Add a task to buy milk")
        if result.status == "awaiting_approval":
            result = await runner.decide(result.thread_id, "approve")

Statuses:
    completed          the agent has answered; result.reply holds it
    awaiting_approval  a consequential tool call is paused; result.pending describes it
    awaiting_user      the agent asked a question (ask_user); answer it with send()
"""

import asyncio
import sys
import uuid
import warnings
from dataclasses import dataclass, field
from typing import Any, Literal

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from caliber.Agent.graph import build_graph
from caliber.Agent.mcp_tools import load_mcp_tools
from caliber.Agent.model import build_model
from caliber.Agent.prompts import load_system_prompt
from caliber.config import RunConfig, Settings, get_settings

# psycopg's async mode cannot use Windows' default (Proactor) event loop.
if sys.platform == "win32":
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

Status = Literal["completed", "awaiting_approval", "awaiting_user"]


def run_async(coroutine: Any) -> Any:
    """Run a coroutine on a Selector event loop, which psycopg's async mode needs.

    Use this for program entry points (the CLI, the API server). On Windows, asyncio.run()
    and uvicorn both pick the Proactor loop by default, and the event loop policy set
    above is not always honoured, so the loop is supplied explicitly here.
    """
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        return runner.run(coroutine)


def check_event_loop(loop: Any) -> None:
    """Fail fast, with a clear message, on the event loop psycopg's async mode cannot use.

    Without this check, a wrong loop shows up as a wall of "error connecting in pool-1"
    lines and a PoolTimeout after 30 seconds.
    """
    if type(loop).__name__ == "ProactorEventLoop":
        raise RuntimeError(
            "psycopg's async mode cannot run on the Proactor event loop (Windows' default). "
            "Start the program through run_async(), for example: uv run python -m caliber.Api.app"
        )


class ThreadStateError(Exception):
    """The requested action does not fit the thread's current state."""


@dataclass
class TurnResult:
    thread_id: str
    status: Status
    reply: str | None  # the answer, or the question when awaiting_user
    tool_calls: list[dict[str, Any]] = field(default_factory=list)  # this turn's tool_call_log entries
    pending: dict[str, Any] | None = None  # the approval or question being waited on
    run_config: dict[str, Any] = field(default_factory=dict)


class AgentRunner:
    def __init__(
        self,
        run_config: RunConfig | None = None,
        settings: Settings | None = None,
        model: Any = None,
        tools: list | None = None,
        db_url: str | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.run_config = run_config or self.settings.run_config()
        self._model = model
        self._tools = tools
        self._db_url = db_url
        self._pool: AsyncConnectionPool | None = None
        self.graph: Any = None
        self.tools: list = []  # filled in __aenter__; the API lists them at GET /tools

    async def __aenter__(self) -> "AgentRunner":
        check_event_loop(asyncio.get_running_loop())
        self._pool = AsyncConnectionPool(
            conninfo=self.settings.checkpoint_database_url,
            max_size=5,
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
            open=False,
        )
        await self._pool.open()
        checkpointer = AsyncPostgresSaver(self._pool)
        await checkpointer.setup()

        tools = self._tools if self._tools is not None else await load_mcp_tools(self.settings.mcp_server_url)
        self.tools = tools
        model = self._model or build_model(self.run_config, self.settings)
        self.graph = build_graph(
            model=model,
            tools=tools,
            system_prompt=load_system_prompt(self.run_config.prompt_version),
            max_steps=self.run_config.max_steps,
            checkpointer=checkpointer,
            db_url=self._db_url,
        )
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        if self._pool is not None:
            await self._pool.close()

    # ---------- public API ----------

    async def send(self, message: str, thread_id: str | None = None) -> TurnResult:
        """A user message. If the thread is waiting on an ask_user question, the message is the answer."""
        thread_id = thread_id or uuid.uuid4().hex
        config = self._config(thread_id)
        snapshot = await self.graph.aget_state(config)
        pending = self._pending(snapshot)

        if pending and pending["type"] == "question":
            await self.graph.ainvoke(Command(resume=message), config)
        elif pending:
            raise ThreadStateError("This thread is waiting for an approval decision, not a message.")
        else:
            values = snapshot.values or {}
            await self.graph.ainvoke(
                {
                    "messages": [HumanMessage(content=message)],
                    "rejected": False,
                    "step_count": 0,
                    "decisions": {},
                    "turn_log_start": len(values.get("tool_call_log", [])),
                    "run_config": self.run_config.model_dump(mode="json"),
                },
                config,
            )
        return await self._result(thread_id)

    async def decide(self, thread_id: str, decision: str, note: str | None = None) -> TurnResult:
        """Approve or reject the consequential call this thread is paused on."""
        if decision not in ("approve", "reject"):
            raise ValueError("decision must be 'approve' or 'reject'")
        config = self._config(thread_id)
        pending = self._pending(await self.graph.aget_state(config))
        if not pending or pending["type"] != "approval":
            raise ThreadStateError("This thread is not waiting for an approval decision.")
        await self.graph.ainvoke(Command(resume={"decision": decision, "note": note}), config)
        return await self._result(thread_id)

    async def get_state(self, thread_id: str) -> dict[str, Any]:
        """The raw graph state for a thread (empty dict if the thread does not exist)."""
        return (await self.graph.aget_state(self._config(thread_id))).values or {}

    async def describe_thread(self, thread_id: str) -> dict[str, Any] | None:
        """Status, state and pending item of a thread, or None if the thread does not exist."""
        snapshot = await self.graph.aget_state(self._config(thread_id))
        values = snapshot.values or {}
        if not values:
            return None
        pending = self._pending(snapshot)
        if pending is None:
            status: Status = "completed"
        elif pending["type"] == "approval":
            status = "awaiting_approval"
        else:
            status = "awaiting_user"
        return {
            "thread_id": thread_id,
            "status": status,
            "values": values,
            "pending": pending,
            "updated_at": snapshot.created_at,
        }

    async def list_threads(self, limit: int = 50) -> list[dict[str, Any]]:
        """The most recently active threads, newest first (same shape as describe_thread)."""
        async with self._pool.connection() as conn:
            cursor = await conn.execute(
                "SELECT thread_id FROM checkpoints GROUP BY thread_id "
                "ORDER BY max(checkpoint_id) DESC LIMIT %s",
                (limit,),
            )
            rows = await cursor.fetchall()
        threads = [await self.describe_thread(row["thread_id"]) for row in rows]
        return [t for t in threads if t is not None]

    # ---------- helpers ----------

    @staticmethod
    def _config(thread_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": thread_id}}

    @staticmethod
    def _pending(snapshot: Any) -> dict[str, Any] | None:
        return snapshot.interrupts[0].value if snapshot.interrupts else None

    async def _result(self, thread_id: str) -> TurnResult:
        snapshot = await self.graph.aget_state(self._config(thread_id))
        values = snapshot.values or {}
        pending = self._pending(snapshot)
        log = values.get("tool_call_log", [])[values.get("turn_log_start", 0) :]

        if pending is None:
            status: Status = "completed"
            last = next((m for m in reversed(values.get("messages", [])) if isinstance(m, AIMessage)), None)
            reply = str(last.content) if last is not None else None
        elif pending["type"] == "approval":
            status, reply = "awaiting_approval", None
        else:
            status, reply = "awaiting_user", pending["question"]

        return TurnResult(
            thread_id=thread_id,
            status=status,
            reply=reply,
            tool_calls=log,
            pending=pending,
            run_config=values.get("run_config", {}),
        )
