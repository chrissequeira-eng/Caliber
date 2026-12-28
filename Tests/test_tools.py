"""Tests for the tool server, against the seeded fixture (version 1).

Tools are called through FastMCP's in-memory client, exactly as an MCP client would,
but with the tool server pointed at the EVAL database. Needs: uv add --dev pytest-asyncio
"""

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from caliber.config import get_settings
from caliber.Db.connection import get_connection
from caliber.Db.seed import seed_database
from caliber.Tools import server
from caliber.Tools.registry import TOOL_CLASSES, annotations_for, is_consequential, tool_class


@pytest.fixture(autouse=True)
def eval_db(monkeypatch):
    """Reseed the eval database and point the tool server at it for every test."""
    url = get_settings().eval_database_url
    seed_database(url)
    monkeypatch.setattr(server, "_connect", lambda: get_connection(url))


async def call(tool_name: str, /, **arguments):
    """Call a tool by name. tool_name is positional-only so tools with a 'name' argument still work."""
    async with Client(server.mcp) as client:
        result = await client.call_tool(tool_name, arguments)
    return result.data


def ids(result) -> list[int]:
    return [row["id"] for row in result["data"]]


# ---------- registry ----------


@pytest.mark.asyncio
async def test_every_server_tool_is_classified_and_exactly_three_are_consequential():
    async with Client(server.mcp) as client:
        listed = await client.list_tools()
    assert {t.name for t in listed} == set(TOOL_CLASSES)
    assert {name for name in TOOL_CLASSES if is_consequential(name)} == {
        "delete_event",
        "delete_note",
        "send_draft",
    }


@pytest.mark.asyncio
async def test_mcp_annotations_are_derived_from_the_registry():
    async with Client(server.mcp) as client:
        by_name = {t.name: t for t in await client.list_tools()}
    assert by_name["list_events"].annotations.read_only_hint is True
    assert by_name["create_task"].annotations.read_only_hint is False
    assert by_name["delete_event"].annotations.destructive_hint is True
    assert by_name["send_draft"].annotations.destructive_hint is True
    assert by_name["create_task"].annotations.destructive_hint is False


def test_unknown_tools_default_to_consequential():
    assert tool_class("brand_new_tool") == "consequential"
    assert is_consequential("brand_new_tool")
    assert annotations_for("brand_new_tool").destructive_hint is True


# ---------- clock ----------


@pytest.mark.asyncio
async def test_get_current_datetime_uses_the_frozen_clock():
    result = await call("get_current_datetime")
    assert result["ok"] is True
    assert result["data"]["now"].startswith("2026-03-02T09:00:00")
    assert result["data"]["weekday"] == "Monday"


# ---------- calendar ----------


@pytest.mark.asyncio
async def test_list_events_for_a_day():
    result = await call("list_events", start_date="2026-03-02", end_date="2026-03-02")
    assert ids(result) == [1, 2]


@pytest.mark.asyncio
async def test_list_events_bad_date_is_invalid_argument():
    result = await call("list_events", start_date="next friday", end_date="2026-03-06")
    assert result["ok"] is False and result["error"]["code"] == "invalid_argument"


@pytest.mark.asyncio
async def test_create_event_succeeds():
    result = await call(
        "create_event",
        title="Evening walk",
        start="2026-03-02T17:00:00+00:00",
        end="2026-03-02T18:00:00+00:00",
        attendees=["Sam Lee"],
    )
    assert result["ok"] is True and result["data"]["id"] == 9


@pytest.mark.asyncio
async def test_create_event_overlap_returns_conflict_with_the_clashing_events():
    result = await call(
        "create_event",
        title="Clash",
        start="2026-03-04T14:15:00+00:00",
        end="2026-03-04T15:15:00+00:00",
    )
    assert result["ok"] is False and result["error"]["code"] == "conflict"
    clashing = [e["id"] for e in result["error"]["details"]["conflicting_events"]]
    assert clashing == [5, 6]
    # nothing was written
    assert len((await call("list_events", start_date="2026-03-04", end_date="2026-03-04"))["data"]) == 2


@pytest.mark.asyncio
async def test_create_event_needs_a_time_and_a_valid_range():
    no_time = await call("create_event", title="x", start="2026-03-02", end="2026-03-02")
    assert no_time["error"]["code"] == "invalid_argument"
    backwards = await call(
        "create_event", title="x", start="2026-03-02T18:00:00+00:00", end="2026-03-02T17:00:00+00:00"
    )
    assert backwards["error"]["code"] == "invalid_argument"


@pytest.mark.asyncio
async def test_update_event_move_into_another_event_conflicts():
    result = await call(
        "update_event",
        event_id=3,
        start="2026-03-03T12:30:00+00:00",
        end="2026-03-03T13:30:00+00:00",
    )
    assert result["error"]["code"] == "conflict"
    assert [e["id"] for e in result["error"]["details"]["conflicting_events"]] == [4]


@pytest.mark.asyncio
async def test_update_event_free_slot_and_rename():
    moved = await call(
        "update_event",
        event_id=8,
        start="2026-03-06T11:00:00+00:00",
        end="2026-03-06T12:00:00+00:00",
    )
    assert moved["ok"] is True and moved["data"]["start_at"].startswith("2026-03-06T11:00:00")
    # renaming an event that already overlaps another (events 5 and 6) must still work
    renamed = await call("update_event", event_id=5, title="Design sync (renamed)")
    assert renamed["ok"] is True


@pytest.mark.asyncio
async def test_update_event_errors():
    assert (await call("update_event", event_id=99, title="x"))["error"]["code"] == "not_found"
    assert (await call("update_event", event_id=3))["error"]["code"] == "invalid_argument"


@pytest.mark.asyncio
async def test_delete_event_then_not_found():
    deleted = await call("delete_event", event_id=4)
    assert deleted["ok"] is True and deleted["data"]["title"].startswith("Lunch")
    assert (await call("delete_event", event_id=4))["error"]["code"] == "not_found"


# ---------- tasks ----------


@pytest.mark.asyncio
async def test_list_tasks_defaults_and_filters():
    assert ids(await call("list_tasks")) == [3, 1, 7, 4, 2, 5]
    assert ids(await call("list_tasks", status="done")) == [6, 8]
    assert ids(await call("list_tasks", due_before="2026-03-05")) == [3, 1]
    assert (await call("list_tasks", status="finished"))["error"]["code"] == "invalid_argument"


@pytest.mark.asyncio
async def test_create_and_complete_task():
    created = await call("create_task", title="Pay rent", due_date="2026-03-10", priority="high")
    assert created["ok"] is True and created["data"]["id"] == 9
    assert (await call("create_task", title="x", priority="urgent"))["error"]["code"] == "invalid_argument"
    assert (await call("create_task", title="x", due_date="soon"))["error"]["code"] == "invalid_argument"
    assert (await call("complete_task", task_id=1))["data"]["status"] == "done"
    assert (await call("complete_task", task_id=99))["error"]["code"] == "not_found"


# ---------- notes ----------


@pytest.mark.asyncio
async def test_search_add_and_delete_notes():
    assert sorted(ids(await call("search_notes", query="trip"))) == [1, 2]
    added = await call("add_note", body="Buy stamps")
    assert added["data"]["id"] == 7 and added["data"]["created_at"].startswith("2026-03-02T09:00:00")
    assert (await call("delete_note", note_id=7))["data"]["body"] == "Buy stamps"
    assert (await call("delete_note", note_id=7))["error"]["code"] == "not_found"


# ---------- contacts ----------


@pytest.mark.asyncio
async def test_find_contact_returns_both_sams():
    assert ids(await call("find_contact", name="Sam")) == [1, 2]


# ---------- email ----------


@pytest.mark.asyncio
async def test_draft_then_send_then_send_again_conflicts():
    drafted = await call("draft_email", to="sam.lee@example.com", subject="Hi", body="Hello Sam")
    assert drafted["ok"] is True and drafted["data"]["id"] == 4
    sent = await call("send_draft", draft_id=4)
    assert sent["ok"] is True and sent["data"]["draft_id"] == 4
    assert (await call("send_draft", draft_id=4))["error"]["code"] == "conflict"


@pytest.mark.asyncio
async def test_send_draft_fixture_conflict_and_not_found():
    assert (await call("send_draft", draft_id=3))["error"]["code"] == "conflict"  # already queued
    assert (await call("send_draft", draft_id=99))["error"]["code"] == "not_found"


@pytest.mark.asyncio
async def test_draft_email_rejects_a_bad_address():
    result = await call("draft_email", to="not-an-email", subject="Hi", body="Hello")
    assert result["error"]["code"] == "invalid_argument"


# ---------- wrong types are rejected by FastMCP itself ----------


@pytest.mark.asyncio
async def test_a_wrong_argument_type_is_a_tool_error_not_an_envelope():
    with pytest.raises(ToolError):
        await call("delete_event", event_id="not a number")
