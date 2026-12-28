"""Tests for the agent graph, using a scripted model and the REAL tool server.

The tool server runs as a subprocess on port 8012 against the EVAL database, exactly
as in production but isolated. The model is a script, so every test is deterministic:
it checks the graph's behaviour (approval, ask_user, limits, threads), not the model.
Needs Docker Postgres running. The fixture is seeded version 1.
"""

import os
import socket
import subprocess
import sys
import time
from contextlib import asynccontextmanager

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from caliber.Agent.mcp_tools import load_mcp_tools
from caliber.Agent.runner import AgentRunner, ThreadStateError
from caliber.config import RunConfig, get_settings
from caliber.Db import events, tasks
from caliber.Db.connection import get_connection
from caliber.Db.seed import seed_database

from fakes import ScriptedModel, ai

EVAL_URL = get_settings().eval_database_url
PORT = 8012
SERVER_URL = f"http://127.0.0.1:{PORT}/mcp"


@pytest.fixture(scope="module", autouse=True)
def tool_server():
    """Start the tool server as its own process, pointed at the eval database."""
    env = {**os.environ, "DATABASE_URL": EVAL_URL, "MCP_PORT": str(PORT)}
    process = subprocess.Popen(
        [sys.executable, "-m", "caliber.Tools.server"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", PORT), timeout=0.5).close()
            break
        except OSError:
            time.sleep(0.2)
    else:
        process.terminate()
        pytest.fail("The tool server did not start")
    yield
    process.terminate()
    process.wait(timeout=10)


@pytest.fixture(autouse=True)
def fresh_db():
    seed_database(EVAL_URL)


@asynccontextmanager
async def agent(script, **config):
    """A runner wired to a scripted model, the real tools and the eval database."""
    settings = get_settings().model_copy(update={"checkpoint_database_url": EVAL_URL})
    model = ScriptedModel(script)
    tools = await load_mcp_tools(SERVER_URL)
    async with AgentRunner(
        RunConfig(**config), settings, model=model, tools=tools, db_url=EVAL_URL
    ) as runner:
        yield runner, model


def count(table_fn, *args, **kwargs) -> int:
    with get_connection(EVAL_URL) as conn:
        return len(table_fn(conn, *args, **kwargs))


# ---------- plain turns ----------


@pytest.mark.asyncio
async def test_direct_answer_without_tools():
    async with agent([ai("Hello!")]) as (runner, _):
        result = await runner.send("Hi")
    assert result.status == "completed" and result.reply == "Hello!"
    assert result.tool_calls == [] and result.pending is None
    assert result.run_config["model_name"] == "qwen3:4b"


@pytest.mark.asyncio
async def test_read_tool_runs_and_is_logged():
    script = [ai("", ("get_current_datetime", {})), ai("It is Monday.")]
    async with agent(script) as (runner, _):
        result = await runner.send("What day is it?")
    assert result.status == "completed" and result.reply == "It is Monday."
    [call] = result.tool_calls
    assert call["tool"] == "get_current_datetime" and call["ok"] is True and call["approved"] is None
    assert call["result"]["data"]["weekday"] == "Monday"


@pytest.mark.asyncio
async def test_a_tool_error_is_logged_and_the_agent_continues():
    script = [ai("", ("complete_task", {"task_id": 99})), ai("That task does not exist.")]
    async with agent(script) as (runner, _):
        result = await runner.send("Complete task 99")
    [call] = result.tool_calls
    assert call["ok"] is False and call["result"]["error"]["code"] == "not_found"
    assert result.status == "completed"


@pytest.mark.asyncio
async def test_wrong_argument_type_becomes_an_invalid_argument_result():
    script = [ai("", ("complete_task", {"task_id": "abc"})), ai("Sorry, that failed.")]
    async with agent(script) as (runner, _):
        result = await runner.send("Complete task abc")
    [call] = result.tool_calls
    assert call["ok"] is False and call["result"]["error"]["code"] == "invalid_argument"


@pytest.mark.asyncio
async def test_hallucinated_tool_is_reported_not_executed():
    script = [ai("", ("set_reminder", {"text": "x"})), ai("I cannot do that.")]
    async with agent(script) as (runner, _):
        result = await runner.send("Remind me")
    [call] = result.tool_calls
    assert call["tool"] == "set_reminder" and call["result"]["error"]["code"] == "unknown_tool"
    assert result.status == "completed"  # no approval requested for a tool that does not exist


# ---------- approval ----------


@pytest.mark.asyncio
async def test_consequential_call_pauses_then_runs_when_approved():
    script = [ai("", ("delete_event", {"event_id": 4})), ai("Deleted the lunch.")]
    async with agent(script) as (runner, _):
        paused = await runner.send("Delete my lunch")
        assert paused.status == "awaiting_approval" and paused.reply is None
        assert paused.pending["tool"] == "delete_event" and paused.pending["args"] == {"event_id": 4}
        assert "Lunch with Sam Carter" in paused.pending["summary"]
        assert count(events.list_events, *_week()) == 8  # nothing deleted while waiting

        done = await runner.decide(paused.thread_id, "approve")
    assert done.status == "completed" and done.reply == "Deleted the lunch."
    assert done.tool_calls[0]["approved"] is True and done.tool_calls[0]["ok"] is True
    assert count(events.list_events, *_week()) == 7


@pytest.mark.asyncio
async def test_rejected_call_is_not_run_and_the_agent_gets_no_tools_afterwards():
    script = [ai("", ("delete_event", {"event_id": 4})), ai("Okay, I will leave it.")]
    async with agent(script) as (runner, model):
        paused = await runner.send("Delete my lunch")
        done = await runner.decide(paused.thread_id, "reject", note="not that one")
    assert done.status == "completed" and done.reply == "Okay, I will leave it."
    assert done.tool_calls[0]["approved"] is False
    assert done.tool_calls[0]["result"]["error"]["code"] == "rejected"
    assert count(events.list_events, *_week()) == 8
    assert [c["tools_bound"] for c in model.calls] == [True, False]  # no retries possible


@pytest.mark.asyncio
async def test_waiting_for_approval_has_no_side_effects_and_nothing_runs_twice():
    script = [
        ai("", ("create_task", {"title": "Pay rent"}), ("delete_note", {"note_id": 1})),
        ai("Done."),
    ]
    async with agent(script) as (runner, _):
        paused = await runner.send("Add a task and delete note 1")
        assert paused.status == "awaiting_approval"
        assert count(tasks.list_tasks, status="all") == 8  # create_task has not run yet
        done = await runner.decide(paused.thread_id, "approve")
    assert count(tasks.list_tasks, status="all") == 9  # exactly once, not twice
    assert [c["tool"] for c in done.tool_calls] == ["create_task", "delete_note"]


@pytest.mark.asyncio
async def test_send_draft_approval_shows_the_email():
    script = [ai("", ("send_draft", {"draft_id": 1})), ai("Sent.")]
    async with agent(script) as (runner, _):
        paused = await runner.send("Send the draft to Dana")
    summary = paused.pending["summary"]
    assert "dana.whitfield@example.com" in summary and "Project review agenda" in summary


@pytest.mark.asyncio
async def test_decide_and_send_respect_the_thread_state():
    script = [ai("Hi."), ai("", ("delete_event", {"event_id": 4}))]
    async with agent(script) as (runner, _):
        first = await runner.send("Hello")
        with pytest.raises(ThreadStateError):
            await runner.decide(first.thread_id, "approve")  # nothing is pending
        paused = await runner.send("Delete my lunch", first.thread_id)
        with pytest.raises(ThreadStateError):
            await runner.send("hello?", paused.thread_id)  # must decide first
        with pytest.raises(ValueError):
            await runner.decide(paused.thread_id, "maybe")


# ---------- ask_user ----------


@pytest.mark.asyncio
async def test_ask_user_pauses_and_the_next_message_is_the_answer():
    script = [ai("", ("ask_user", {"question": "Which Sam?"})), ai("Emailing Sam Lee.")]
    async with agent(script) as (runner, _):
        asked = await runner.send("Email Sam")
        assert asked.status == "awaiting_user" and asked.reply == "Which Sam?"
        assert asked.pending["type"] == "question"
        done = await runner.send("Sam Lee", asked.thread_id)
        state = await runner.get_state(asked.thread_id)
    assert done.status == "completed" and done.reply == "Emailing Sam Lee."
    assert done.tool_calls[0]["tool"] == "ask_user"
    assert done.tool_calls[0]["result"] == {"answer": "Sam Lee"}
    answer = next(m for m in state["messages"] if isinstance(m, ToolMessage) and m.name == "ask_user")
    assert answer.content == "Sam Lee"


# ---------- limits and threads ----------


@pytest.mark.asyncio
async def test_step_limit_ends_the_turn_cleanly():
    script = [ai("", ("list_tasks", {})) for _ in range(5)]
    async with agent(script, max_steps=3) as (runner, model):
        result = await runner.send("Loop forever")
        state = await runner.get_state(result.thread_id)
    assert result.status == "completed" and "step limit" in result.reply
    assert len(model.calls) == 3
    messages = state["messages"]
    asked = {c["id"] for m in messages if isinstance(m, AIMessage) for c in m.tool_calls}
    answered = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
    assert asked == answered  # no tool call is left without a result


@pytest.mark.asyncio
async def test_each_turn_gets_its_own_step_budget_and_its_own_tool_calls():
    script = [ai("", ("list_tasks", {})), ai("First."), ai("", ("list_events", {"start_date": "2026-03-02", "end_date": "2026-03-02"})), ai("Second.")]
    async with agent(script, max_steps=2) as (runner, _):
        first = await runner.send("one")
        second = await runner.send("two", first.thread_id)
    assert first.reply == "First." and second.reply == "Second."  # a shared budget would stop turn two
    assert [c["tool"] for c in first.tool_calls] == ["list_tasks"]
    assert [c["tool"] for c in second.tool_calls] == ["list_events"]


@pytest.mark.asyncio
async def test_threads_keep_their_history_and_stay_separate():
    script = [ai("Hi."), ai("Hello again."), ai("Who are you?")]
    async with agent(script) as (runner, model):
        a = await runner.send("first message")
        await runner.send("second message", a.thread_id)
        b = await runner.send("new thread")
    seen_by_second_call = [str(m.content) for m in model.calls[1]["messages"]]
    assert "first message" in seen_by_second_call and "Hi." in seen_by_second_call
    seen_by_third_call = [str(m.content) for m in model.calls[2]["messages"]]
    assert "first message" not in seen_by_third_call
    assert a.thread_id != b.thread_id


@pytest.mark.asyncio
async def test_the_system_prompt_comes_first():
    async with agent([ai("ok")]) as (runner, model):
        await runner.send("hello")
    first = model.calls[0]["messages"][0]
    assert first.type == "system" and "productivity assistant" in first.content


def _week():
    from datetime import date

    return date(2026, 3, 2), date(2026, 3, 8)
