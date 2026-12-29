"""Tests for the FastAPI layer: the real app, a scripted model, the real tool server.

Requests go through httpx's in-process ASGI transport (no network port for the API).
The tool server runs as a subprocess on port 8013 against the EVAL database, and the
app's database settings point at the eval database too, so nothing touches app data.
"""

import asyncio
from contextlib import asynccontextmanager
from datetime import date
from types import SimpleNamespace

import httpx
import pytest

from caliber.Agent.mcp_tools import _to_langchain_tool, load_mcp_tools
from caliber.Agent.runner import AgentRunner, check_event_loop, run_async
from caliber.Api import app as api_module
from caliber.Api.app import create_app
from caliber.config import RunConfig, get_settings
from caliber.Db import events
from caliber.Db.connection import get_connection
from caliber.Db.seed import seed_database

from fakes import ScriptedModel, ai
from helpers import run_tool_server

EVAL_URL = get_settings().eval_database_url
PORT = 8013
SERVER_URL = f"http://127.0.0.1:{PORT}/mcp"


@pytest.fixture(scope="module", autouse=True)
def tool_server():
    with run_tool_server(PORT, EVAL_URL):
        yield


@pytest.fixture(autouse=True)
def fresh_db():
    seed_database(EVAL_URL)


@asynccontextmanager
async def api(script, enable_admin=False, ollama_url=None, tools=None, **config):
    """The real app with a scripted model. Give ollama_url to use the real (Ollama) model instead."""
    settings = get_settings().model_copy(
        update={
            "database_url": EVAL_URL,
            "checkpoint_database_url": EVAL_URL,
            "mcp_server_url": SERVER_URL,
            "enable_admin": enable_admin,
            **({"ollama_base_url": ollama_url} if ollama_url else {}),
        }
    )
    model = None if ollama_url else ScriptedModel(script)
    tools = tools if tools is not None else await load_mcp_tools(SERVER_URL)
    runner = AgentRunner(RunConfig(**config), settings, model=model, tools=tools, db_url=EVAL_URL)
    app = create_app(runner, settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client, model


def event_count() -> int:
    with get_connection(EVAL_URL) as conn:
        return len(events.list_events(conn, date(2026, 3, 2), date(2026, 3, 8)))


# ---------- health, readiness, tools ----------


@pytest.mark.asyncio
async def test_health():
    async with api([]) as (client, _):
        response = await client.get("/health")
    assert response.status_code == 200 and response.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_ready_when_every_dependency_is_up(monkeypatch):
    async def model_up(settings, model_name):
        return True

    monkeypatch.setattr(api_module, "check_model_server", model_up)
    async with api([]) as (client, _):
        response = await client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {"database": True, "tool_server": True, "model_server": True},
    }


@pytest.mark.asyncio
async def test_not_ready_returns_503_and_says_which_check_failed(monkeypatch):
    async def model_down(settings, model_name):
        return False

    monkeypatch.setattr(api_module, "check_model_server", model_down)
    async with api([]) as (client, _):
        response = await client.get("/ready")
    assert response.status_code == 503
    assert response.json()["status"] == "not_ready"
    assert response.json()["checks"]["model_server"] is False
    assert response.json()["checks"]["database"] is True


@pytest.mark.asyncio
async def test_tools_endpoint_lists_all_tools_with_their_class():
    async with api([]) as (client, _):
        tools = (await client.get("/tools")).json()
    by_name = {t["name"]: t for t in tools}
    assert len(tools) == 14
    assert by_name["delete_event"]["tool_class"] == "consequential"
    assert by_name["list_events"]["tool_class"] == "read_only"
    assert by_name["create_task"]["tool_class"] == "reversible"
    assert "start_date" in by_name["list_events"]["parameters"]["properties"]


# ---------- chat ----------


@pytest.mark.asyncio
async def test_chat_direct_answer_reports_the_settings_used():
    async with api([ai("Hello!")], model_name="qwen3:8b", prompt_version="v0") as (client, _):
        body = (await client.post("/chat", json={"message": "Hi"})).json()
    assert body["status"] == "completed" and body["reply"] == "Hello!"
    assert body["tool_calls"] == [] and body["pending"] is None
    assert (body["model"], body["thinking_mode"], body["prompt_version"]) == ("qwen3:8b", False, "v0")
    assert body["thread_id"]


@pytest.mark.asyncio
async def test_chat_returns_this_turns_tool_calls():
    script = [ai("", ("get_current_datetime", {})), ai("Monday.")]
    async with api(script) as (client, _):
        body = (await client.post("/chat", json={"message": "What day is it?"})).json()
    [call] = body["tool_calls"]
    assert call["tool"] == "get_current_datetime" and call["ok"] is True and call["approved"] is None


@pytest.mark.asyncio
async def test_approval_flow_approve():
    script = [ai("", ("delete_event", {"event_id": 4})), ai("Deleted.")]
    async with api(script) as (client, _):
        paused = (await client.post("/chat", json={"message": "Delete my lunch"})).json()
        assert paused["status"] == "awaiting_approval" and paused["reply"] is None
        pending = paused["pending"]
        assert pending["type"] == "approval" and pending["tool"] == "delete_event"
        assert "Lunch with Sam Carter" in pending["summary"]
        assert event_count() == 8

        done = (await client.post(f"/threads/{paused['thread_id']}/approve", json={"decision": "approve"})).json()
    assert done["status"] == "completed" and done["reply"] == "Deleted."
    assert done["tool_calls"][0]["approved"] is True
    assert event_count() == 7


@pytest.mark.asyncio
async def test_approval_flow_reject():
    script = [ai("", ("delete_event", {"event_id": 4})), ai("Okay, leaving it.")]
    async with api(script) as (client, _):
        paused = (await client.post("/chat", json={"message": "Delete my lunch"})).json()
        done = (
            await client.post(
                f"/threads/{paused['thread_id']}/approve", json={"decision": "reject", "note": "no"}
            )
        ).json()
    assert done["status"] == "completed" and done["tool_calls"][0]["approved"] is False
    assert event_count() == 8


@pytest.mark.asyncio
async def test_ask_user_question_is_answered_by_the_next_chat_message():
    script = [ai("", ("ask_user", {"question": "Which Sam?"})), ai("Sam Lee it is.")]
    async with api(script) as (client, _):
        asked = (await client.post("/chat", json={"message": "Email Sam"})).json()
        assert asked["status"] == "awaiting_user" and asked["reply"] == "Which Sam?"
        assert asked["pending"]["type"] == "question"
        answered = (
            await client.post("/chat", json={"message": "Sam Lee", "thread_id": asked["thread_id"]})
        ).json()
    assert answered["status"] == "completed" and answered["reply"] == "Sam Lee it is."


@pytest.mark.asyncio
async def test_chat_is_503_when_the_model_server_is_unreachable():
    async with api([], ollama_url="http://127.0.0.1:1") as (client, _):
        response = await client.post("/chat", json={"message": "hi"})
    assert response.status_code == 503
    assert "not reachable" in response.json()["detail"]


@pytest.mark.asyncio
async def test_chat_is_503_when_the_tool_server_is_unreachable():
    dead_tool = _to_langchain_tool(
        "http://127.0.0.1:1/mcp",
        SimpleNamespace(
            name="get_current_datetime",
            description="Get the current date and time.",
            input_schema={"type": "object", "properties": {}},
        ),
    )
    script = [ai("", ("get_current_datetime", {}))]
    async with api(script, tools=[dead_tool]) as (client, _):
        response = await client.post("/chat", json={"message": "What time is it?"})
    assert response.status_code == 503
    assert "not reachable" in response.json()["detail"]


@pytest.mark.asyncio
async def test_startup_explains_when_the_tool_server_is_not_running():
    settings = get_settings().model_copy(update={"mcp_server_url": "http://127.0.0.1:1/mcp"})
    app = create_app(settings=settings)
    with pytest.raises(RuntimeError, match="Start it first"):
        async with app.router.lifespan_context(app):
            pass


def test_run_async_uses_a_selector_event_loop():
    """psycopg's async mode cannot use the Proactor loop that Windows defaults to."""

    async def loop_name():
        return type(asyncio.get_running_loop()).__name__

    assert "Selector" in run_async(loop_name())


@pytest.mark.asyncio
async def test_async_tests_run_on_a_selector_event_loop():
    assert isinstance(asyncio.get_running_loop(), asyncio.SelectorEventLoop)


def test_the_proactor_event_loop_is_refused_with_a_clear_message():
    class ProactorEventLoop:  # stands in for asyncio.ProactorEventLoop, which only exists on Windows
        pass

    with pytest.raises(RuntimeError, match="run_async"):
        check_event_loop(ProactorEventLoop())


# ---------- thread state ----------


@pytest.mark.asyncio
async def test_get_thread_returns_messages_log_and_run_config():
    script = [ai("", ("list_tasks", {})), ai("You have six open tasks.")]
    async with api(script) as (client, _):
        chat = (await client.post("/chat", json={"message": "My tasks?"})).json()
        thread = (await client.get(f"/threads/{chat['thread_id']}")).json()
    assert thread["status"] == "completed" and thread["pending"] is None
    assert [m["role"] for m in thread["messages"]] == ["human", "ai", "tool", "ai"]
    assert thread["messages"][1]["tool_calls"][0]["name"] == "list_tasks"
    assert thread["messages"][2]["name"] == "list_tasks"
    assert [c["tool"] for c in thread["tool_call_log"]] == ["list_tasks"]
    assert thread["run_config"]["model_name"] == "qwen3:4b"


@pytest.mark.asyncio
async def test_list_threads_newest_first_with_preview_and_status():
    script = [ai("First answer."), ai("", ("delete_event", {"event_id": 4}))]
    async with api(script) as (client, _):
        first = (await client.post("/chat", json={"message": "one"})).json()
        second = (await client.post("/chat", json={"message": "two"})).json()
        listed = (await client.get("/threads")).json()
    ids = [t["thread_id"] for t in listed]
    assert ids.index(second["thread_id"]) < ids.index(first["thread_id"])
    by_id = {t["thread_id"]: t for t in listed}
    assert by_id[first["thread_id"]]["status"] == "completed"
    assert by_id[first["thread_id"]]["last_message_preview"] == "First answer."
    assert by_id[second["thread_id"]]["status"] == "awaiting_approval"
    assert "Lunch with Sam Carter" in by_id[second["thread_id"]]["last_message_preview"]


# ---------- errors ----------


@pytest.mark.asyncio
async def test_unknown_threads_are_404():
    async with api([]) as (client, _):
        assert (await client.get("/threads/nope")).status_code == 404
        assert (await client.post("/threads/nope/approve", json={"decision": "approve"})).status_code == 404
        assert (await client.post("/chat", json={"message": "hi", "thread_id": "nope"})).status_code == 404


@pytest.mark.asyncio
async def test_state_conflicts_are_409():
    script = [ai("Hi."), ai("", ("delete_event", {"event_id": 4}))]
    async with api(script) as (client, _):
        done = (await client.post("/chat", json={"message": "hello"})).json()
        not_waiting = await client.post(f"/threads/{done['thread_id']}/approve", json={"decision": "approve"})
        paused = (await client.post("/chat", json={"message": "Delete my lunch", "thread_id": done["thread_id"]})).json()
        must_decide = await client.post("/chat", json={"message": "hello?", "thread_id": paused["thread_id"]})
    assert not_waiting.status_code == 409
    assert must_decide.status_code == 409


@pytest.mark.asyncio
async def test_bad_requests_are_422():
    async with api([]) as (client, _):
        assert (await client.post("/chat", json={"message": "   "})).status_code == 422
        assert (await client.post("/chat", json={})).status_code == 422
        assert (await client.post("/threads/x/approve", json={"decision": "maybe"})).status_code == 422


# ---------- admin ----------


@pytest.mark.asyncio
async def test_admin_reset_is_hidden_unless_enabled_and_restores_the_fixture_when_enabled():
    async with api([]) as (client, _):
        assert (await client.post("/admin/reset")).status_code == 404

    async with api([], enable_admin=True) as (client, _):
        with get_connection(EVAL_URL) as conn:
            events.delete_event(conn, 4)
        assert event_count() == 7
        response = await client.post("/admin/reset")
    assert response.status_code == 200 and response.json() == {"reset": True, "fixture_version": "1"}
    assert event_count() == 8
