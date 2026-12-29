"""Tests for the Streamlit page, using Streamlit's headless AppTest and a fake API client.

The fake client replaces caliber.Ui.client.ApiClient, so these tests check what the page
draws and which API calls it makes, without a server. test_ui_client.py checks the
real client against the real API.
"""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from caliber.Ui.client import ApiError, ApiUnreachable

APP_PATH = str(Path(__file__).parent.parent / "src" / "caliber" / "Ui" / "app.py")
UNREACHABLE_MESSAGE = "Cannot reach the API at http://localhost:8000. Start it with: uv run python -m caliber.Api.app"
RUN_CONFIG = {"model_name": "qwen3:4b", "thinking_mode": False, "prompt_version": "v0"}


def msg(role, content="", **extra):
    return {"role": role, "content": content, "tool_calls": None, "tool_call_id": None, "name": None, **extra}


def thread(status, messages, pending=None, thread_id="t1"):
    return {
        "thread_id": thread_id,
        "status": status,
        "messages": messages,
        "tool_call_log": [],
        "pending": pending,
        "run_config": RUN_CONFIG,
    }


class FakeApi:
    """An in-memory stand-in for ApiClient. Tests give it threads and optional handlers."""

    def __init__(self, threads=None, unreachable=False, on_chat=None, on_approve=None):
        self.threads = threads or {}
        self.unreachable = unreachable
        self.on_chat, self.on_approve = on_chat, on_approve
        self.calls = []

    def ready(self):
        if self.unreachable:
            raise ApiUnreachable(UNREACHABLE_MESSAGE)
        return {"status": "ready", "checks": {"database": True, "tool_server": True, "model_server": False}}

    def list_threads(self, limit=30):
        if self.unreachable:
            raise ApiUnreachable(UNREACHABLE_MESSAGE)
        return [
            {"thread_id": tid, "status": t["status"], "last_message_preview": t["messages"][-1]["content"] or "(waiting)", "updated_at": None}
            for tid, t in self.threads.items()
        ]

    def get_thread(self, thread_id):
        if thread_id not in self.threads:
            raise ApiError(404, f"Thread {thread_id} not found")
        return self.threads[thread_id]

    def chat(self, message, thread_id=None):
        self.calls.append(("chat", message, thread_id))
        return self.on_chat(self, message, thread_id)

    def approve(self, thread_id, decision, note=None):
        self.calls.append(("approve", thread_id, decision, note))
        return self.on_approve(self, thread_id, decision, note)


@pytest.fixture
def open_app(monkeypatch):
    """Start the page with the given fake API; optionally with a thread already selected."""

    def start(fake, selected=None):
        monkeypatch.setattr("caliber.Ui.client.ApiClient", lambda base_url: fake)
        at = AppTest.from_file(APP_PATH, default_timeout=15)
        if selected:
            at.session_state["thread_id"] = selected
        return at.run()

    return start


def chat_texts(at):
    return [(m.name, [e.value for e in m.markdown]) for m in at.chat_message]


def all_text(at):
    return " ".join(text for _, texts in chat_texts(at) for text in texts)


# ---------- start-up ----------


def test_page_explains_how_to_start_the_api_when_it_is_unreachable(open_app):
    at = open_app(FakeApi(unreachable=True))
    assert not at.exception
    assert "Start it with: uv run python -m caliber.Api.app" in at.error[0].value


def test_fresh_page_shows_status_and_an_enabled_chat_box(open_app):
    at = open_app(FakeApi())
    assert not at.exception
    sidebar_text = " ".join(e.value for e in at.sidebar.markdown)
    assert "✅ database" in sidebar_text and "❌ model server" in sidebar_text
    assert at.chat_input[0].disabled is False
    assert at.chat_input[0].placeholder == "Ask Caliber..."


# ---------- sending messages ----------


def test_sending_a_message_calls_the_api_and_shows_the_reply(open_app):
    def on_chat(fake, message, thread_id):
        fake.threads["t1"] = thread("completed", [msg("human", message), msg("ai", "Hello!")])
        return {"thread_id": "t1"}

    fake = FakeApi(on_chat=on_chat)
    at = open_app(fake)
    at.chat_input[0].set_value("Hi there").run()
    assert fake.calls == [("chat", "Hi there", None)]
    assert not at.exception
    assert ("user", ["Hi there"]) in chat_texts(at) and ("assistant", ["Hello!"]) in chat_texts(at)
    assert "Model: **qwen3:4b**" in " ".join(e.value for e in at.sidebar.caption)


def test_api_errors_are_shown_not_crashed_on(open_app):
    def on_chat(fake, message, thread_id):
        raise ApiError(409, "This thread is waiting for an approval decision, not a message.")

    at = open_app(FakeApi(on_chat=on_chat))
    at.chat_input[0].set_value("hello?").run()
    assert not at.exception
    assert "waiting for an approval decision" in at.error[0].value


# ---------- approval ----------


def paused_thread():
    return thread(
        "awaiting_approval",
        [
            msg("human", "Delete my lunch"),
            msg("ai", "", tool_calls=[{"id": "c1", "name": "delete_event", "args": {"event_id": 4}}]),
        ],
        pending={"type": "approval", "tool_call_id": "c1", "tool": "delete_event", "args": {"event_id": 4},
                 "summary": "Delete event 4: 'Lunch with Sam Carter' (2026-03-03 12:30 to 13:30 UTC)", "question": None},
    )


def finish_after_decision(fake, thread_id, decision, note):
    answer = "Deleted." if decision == "approve" else "Okay, leaving it."
    fake.threads[thread_id] = thread("completed", [msg("human", "Delete my lunch"), msg("ai", answer)])
    return {"thread_id": thread_id}


def test_approval_card_blocks_the_chat_box_until_decided(open_app):
    at = open_app(FakeApi({"t1": paused_thread()}), selected="t1")
    assert not at.exception
    assert "Approval needed" in at.warning[0].value
    assert "Lunch with Sam Carter" in at.warning[0].value
    assert at.chat_input[0].disabled is True
    assert at.button(key="approve") is not None and at.button(key="reject") is not None


def test_approve_button_sends_the_decision_and_unblocks_the_page(open_app):
    fake = FakeApi({"t1": paused_thread()}, on_approve=finish_after_decision)
    at = open_app(fake, selected="t1")
    at.text_input(key="approval_note").set_value("yes please").run()
    at.button(key="approve").click().run()
    assert fake.calls == [("approve", "t1", "approve", "yes please")]
    assert not at.exception and len(at.warning) == 0
    assert at.chat_input[0].disabled is False
    assert ("assistant", ["Deleted."]) in chat_texts(at)


def test_reject_button_sends_a_reject(open_app):
    fake = FakeApi({"t1": paused_thread()}, on_approve=finish_after_decision)
    at = open_app(fake, selected="t1")
    at.button(key="reject").click().run()
    assert fake.calls[0][:3] == ("approve", "t1", "reject")
    assert ("assistant", ["Okay, leaving it."]) in chat_texts(at)


# ---------- ask_user ----------


def test_a_question_from_the_agent_is_answered_in_the_chat_box(open_app):
    asking = thread(
        "awaiting_user",
        [
            msg("human", "Email Sam"),
            msg("ai", "", tool_calls=[{"id": "q1", "name": "ask_user", "args": {"question": "Which Sam?"}}]),
        ],
        pending={"type": "question", "tool_call_id": "q1", "question": "Which Sam?", "tool": None, "args": None, "summary": None},
    )

    def on_chat(fake, message, thread_id):
        fake.threads[thread_id] = thread("completed", [msg("human", "Email Sam"), msg("ai", "Emailing Sam Lee.")])
        return {"thread_id": thread_id}

    fake = FakeApi({"t1": asking}, on_chat=on_chat)
    at = open_app(fake, selected="t1")
    assert ("assistant", ["Which Sam?"]) in chat_texts(at)
    assert at.chat_input[0].disabled is False and at.chat_input[0].placeholder == "Type your answer..."
    at.chat_input[0].set_value("Sam Lee").run()
    assert fake.calls == [("chat", "Sam Lee", "t1")]
    assert ("assistant", ["Emailing Sam Lee."]) in chat_texts(at)


# ---------- tool calls and threads ----------


def test_tool_calls_appear_in_expanders_with_their_outcome(open_app):
    done = thread(
        "completed",
        [
            msg("human", "Tasks?"),
            msg("ai", "", tool_calls=[{"id": "a", "name": "list_tasks", "args": {}}, {"id": "b", "name": "complete_task", "args": {"task_id": 99}}]),
            msg("tool", '{"ok": true, "data": []}', tool_call_id="a", name="list_tasks"),
            msg("tool", '{"ok": false, "error": {"code": "not_found", "message": "Task 99 not found"}}', tool_call_id="b", name="complete_task"),
            msg("ai", "You have no open tasks."),
        ],
    )
    at = open_app(FakeApi({"t1": done}), selected="t1")
    labels = [e.label for e in at.expander]
    assert "Tool: list_tasks (ok)" in labels
    assert "Tool: complete_task (error: not_found)" in labels
    assert ("assistant", ["You have no open tasks."]) in chat_texts(at)


def test_picking_a_thread_in_the_sidebar_opens_it(open_app):
    first = thread("completed", [msg("human", "first question"), msg("ai", "first answer")], thread_id="t1")
    second = thread("completed", [msg("human", "second question"), msg("ai", "second answer")], thread_id="t2")
    at = open_app(FakeApi({"t1": first, "t2": second}))
    at.button(key="thread_t2").click().run()
    assert "second answer" in all_text(at) and "first answer" not in all_text(at)


def test_new_chat_clears_the_page(open_app):
    done = thread("completed", [msg("human", "old question"), msg("ai", "old answer")])
    at = open_app(FakeApi({"t1": done}), selected="t1")
    assert "old answer" in all_text(at)
    at.button(key="new_chat").click().run()
    assert chat_texts(at) == []
