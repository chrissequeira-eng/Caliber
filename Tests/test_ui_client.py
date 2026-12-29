"""The UI's HTTP client against the REAL API, over real HTTP.

The tool server runs as a subprocess (port 8014) and the API is served by uvicorn in a
background thread (port 8021), with a scripted model and the EVAL database. This proves
the client and the API agree on every endpoint the page uses.
"""

import threading
import time
from datetime import date
from pathlib import Path

import httpx
import pytest
import uvicorn
from streamlit.testing.v1 import AppTest

from caliber.Agent.mcp_tools import load_mcp_tools
from caliber.Agent.runner import AgentRunner, run_async
from caliber.Api.app import create_app
from caliber.config import RunConfig, get_settings
from caliber.Db import events
from caliber.Db.connection import get_connection
from caliber.Db.seed import seed_database
from caliber.Ui.client import ApiClient, ApiError, ApiUnreachable

from fakes import ScriptedModel, ai
from helpers import run_tool_server

EVAL_URL = get_settings().eval_database_url
TOOL_PORT, API_PORT = 8014, 8021
TOOL_URL = f"http://127.0.0.1:{TOOL_PORT}/mcp"
API_URL = f"http://127.0.0.1:{API_PORT}"


@pytest.fixture(scope="module")
def live_api():
    """(client, model): the real API on a port, driven by a scripted model."""
    model = ScriptedModel([])
    settings = get_settings().model_copy(
        update={
            "database_url": EVAL_URL,
            "checkpoint_database_url": EVAL_URL,
            "mcp_server_url": TOOL_URL,
        }
    )
    holder: dict = {}

    def serve() -> None:
        async def main() -> None:
            tools = await load_mcp_tools(TOOL_URL)
            runner = AgentRunner(RunConfig(), settings, model=model, tools=tools, db_url=EVAL_URL)
            config = uvicorn.Config(
                create_app(runner, settings), host="127.0.0.1", port=API_PORT, log_level="warning", loop="none"
            )
            holder["server"] = uvicorn.Server(config)
            await holder["server"].serve()

        run_async(main())

    with run_tool_server(TOOL_PORT, EVAL_URL):
        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        for _ in range(100):
            try:
                if httpx.get(f"{API_URL}/health", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.2)
        else:
            pytest.fail("The API did not start")
        yield ApiClient(API_URL, timeout=30), model
        holder["server"].should_exit = True
        thread.join(timeout=15)


@pytest.fixture(autouse=True)
def fresh_db():
    seed_database(EVAL_URL)


def test_ready_reports_the_checks_even_when_one_fails(live_api):
    client, _ = live_api
    body = client.ready()  # the model server is not running in tests, so this is a 503 answer
    assert body["checks"]["database"] is True and body["checks"]["tool_server"] is True
    assert body["status"] in ("ready", "not_ready")


def test_tools_lists_fourteen_tools(live_api):
    client, _ = live_api
    assert len(client.tools()) == 14


def test_chat_then_thread_state_then_thread_list(live_api):
    client, model = live_api
    model.script.extend([ai("", ("list_tasks", {})), ai("You have six open tasks.")])
    reply = client.chat("What are my tasks?")
    assert reply["status"] == "completed" and reply["reply"] == "You have six open tasks."

    state = client.get_thread(reply["thread_id"])
    assert [m["role"] for m in state["messages"]] == ["human", "ai", "tool", "ai"]
    assert state["run_config"]["model_name"] == "qwen3:4b"

    listed = client.list_threads()
    assert reply["thread_id"] in [t["thread_id"] for t in listed]


def test_approval_round_trip(live_api):
    client, model = live_api
    model.script.extend([ai("", ("delete_event", {"event_id": 4})), ai("Deleted.")])
    paused = client.chat("Delete my lunch")
    assert paused["status"] == "awaiting_approval"
    assert "Lunch with Sam Carter" in paused["pending"]["summary"]
    assert client.get_thread(paused["thread_id"])["pending"]["tool"] == "delete_event"

    done = client.approve(paused["thread_id"], "approve", note="go ahead")
    assert done["status"] == "completed" and done["tool_calls"][0]["approved"] is True


def test_errors_become_apierror_with_the_servers_message(live_api):
    client, model = live_api
    with pytest.raises(ApiError) as missing:
        client.get_thread("no-such-thread")
    assert missing.value.status_code == 404 and "not found" in missing.value.detail

    model.script.extend([ai("Hi.")])
    done = client.chat("hello")
    with pytest.raises(ApiError) as conflict:
        client.approve(done["thread_id"], "approve")
    assert conflict.value.status_code == 409


def test_an_api_that_is_not_running_raises_apiunreachable():
    with pytest.raises(ApiUnreachable, match="Start it with"):
        ApiClient("http://127.0.0.1:1", timeout=2).ready()


def test_the_whole_page_works_end_to_end_against_the_real_api(live_api, monkeypatch):
    """Streamlit page -> HTTP client -> real API -> agent -> real tool server -> database."""
    client, model = live_api
    monkeypatch.setattr("caliber.Ui.client.ApiClient", lambda base_url: client)
    model.script.extend([ai("", ("delete_event", {"event_id": 4})), ai("Deleted your lunch.")])

    app_path = str(Path(__file__).parent.parent / "src" / "caliber" / "Ui" / "app.py")
    at = AppTest.from_file(app_path, default_timeout=30).run()
    at.chat_input[0].set_value("Delete my lunch").run()

    assert not at.exception
    assert "Lunch with Sam Carter" in at.warning[0].value  # the approval card shows what is being deleted
    assert at.chat_input[0].disabled is True
    with get_connection(EVAL_URL) as conn:
        assert len(events.list_events(conn, date(2026, 3, 2), date(2026, 3, 8))) == 8  # nothing deleted yet

    at.button(key="approve").click().run()
    assert not at.exception and len(at.warning) == 0
    assert any("Deleted your lunch." in e.value for m in at.chat_message for e in m.markdown)
    with get_connection(EVAL_URL) as conn:
        assert len(events.list_events(conn, date(2026, 3, 2), date(2026, 3, 8))) == 7
