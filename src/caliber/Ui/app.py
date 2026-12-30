"""Caliber test UI (Streamlit).

Run it from the repo root, with the tool server, Ollama and the API already running:
    uv run streamlit run src/caliber/Ui/app.py

The page keeps almost no state of its own. On every run it asks the API for the
current thread and draws that, so what you see is always what the server has
(including threads that are paused waiting for you).
"""

import json
from typing import Any
from caliber.Ui.calendar_view import render_calendar

import streamlit as st

from caliber.config import get_settings
from caliber.Ui.client import ApiClient, ApiError, ApiUnreachable

st.set_page_config(page_title="Caliber", page_icon="🧭", layout="wide")

STATUS_ICON = {"completed": "✅", "awaiting_approval": "⏳", "awaiting_user": "❓"}

# ---------- session state ----------

if "client" not in st.session_state:
    st.session_state.client = ApiClient(get_settings().api_base_url)
client: ApiClient = st.session_state.client
st.session_state.setdefault("thread_id", None)
st.session_state.setdefault("error", None)
st.session_state.setdefault("ready", None)
st.session_state.setdefault("run_config", None)

page = st.sidebar.radio("View", ["Chat", "Calendar"])
if page == "Calendar":
    render_calendar(client.list_events)  # CHECK: client variable
    st.stop()
    
def attempt(action, *args: Any, **kwargs: Any) -> Any:
    """Run an API call. On failure, remember the message (shown once) and return None."""
    try:
        return action(*args, **kwargs)
    except ApiUnreachable as error:
        st.session_state.error = st.session_state.error or str(error)
    except ApiError as error:
        st.session_state.error = st.session_state.error or error.detail
    return None


# ---------- drawing helpers ----------


def parse_result(content: str) -> Any:
    try:
        return json.loads(content)
    except ValueError:
        return content


def outcome_of(result: Any) -> str:
    """'ok', or 'error: <code>' for a failed tool result."""
    if isinstance(result, dict) and result.get("ok") is True:
        return "ok"
    if isinstance(result, dict) and isinstance(result.get("error"), dict):
        return f"error: {result['error'].get('code', 'unknown')}"
    return "error"


def render_tool_call(call: dict[str, Any], result_message: dict[str, Any] | None) -> None:
    if call["name"] == "ask_user":
        # Shown as a normal exchange: the agent's question, then your answer (if given yet).
        with st.chat_message("assistant"):
            st.write(call["args"].get("question", ""))
        if result_message is not None:
            with st.chat_message("user"):
                st.write(result_message["content"])
        return

    if result_message is None:
        label, result = f"Tool: {call['name']} (waiting)", "(not run yet)"
    else:
        result = parse_result(result_message["content"])
        label = f"Tool: {call['name']} ({outcome_of(result)})"
    with st.chat_message("assistant", avatar="🔧"):
        with st.expander(label):
            st.json({"arguments": call["args"], "result": result})


def render_messages(messages: list[dict[str, Any]]) -> None:
    results = {m["tool_call_id"]: m for m in messages if m["role"] == "tool"}
    for message in messages:
        if message["role"] == "human":
            with st.chat_message("user"):
                st.write(message["content"])
        elif message["role"] == "ai":
            if message["content"].strip():
                with st.chat_message("assistant"):
                    st.write(message["content"])
            for call in message.get("tool_calls") or []:
                render_tool_call(call, results.get(call["id"]))


# ---------- load the current thread (before drawing, so the sidebar is up to date) ----------

thread_id = st.session_state.thread_id
state = attempt(client.get_thread, thread_id) if thread_id else None
if thread_id and state is None:
    st.session_state.thread_id = thread_id = None  # the thread no longer exists

if state:
    st.session_state.run_config = state["run_config"] or st.session_state.run_config

# ---------- sidebar ----------

with st.sidebar:
    st.title("Caliber")

    if st.button("New chat", key="new_chat", use_container_width=True):
        st.session_state.thread_id = None
        st.rerun()

    st.subheader("Status")
    if st.session_state.ready is None or st.button("Refresh status", key="refresh_status"):
        st.session_state.ready = attempt(client.ready)
    if st.session_state.ready:
        for name, up in st.session_state.ready["checks"].items():
            st.write(f"{'✅' if up else '❌'} {name.replace('_', ' ')}")

    st.subheader("Settings")
    config = st.session_state.run_config
    if config:
        st.caption(
            f"Model: **{config['model_name']}**  \n"
            f"Thinking: **{'on' if config['thinking_mode'] else 'off'}**  \n"
            f"Prompt: **{config['prompt_version']}**"
        )
    else:
        st.caption("Shown after the first message. To change the model, restart the API with a different MODEL_NAME.")

    st.subheader("Threads")
    for thread in attempt(client.list_threads) or []:
        icon = STATUS_ICON.get(thread["status"], "")
        preview = thread["last_message_preview"] or "(empty)"
        if st.button(f"{icon} {preview[:34]}", key=f"thread_{thread['thread_id']}", use_container_width=True):
            st.session_state.thread_id = thread["thread_id"]
            st.rerun()

# ---------- main ----------

st.title("Caliber")

if st.session_state.error:
    st.error(st.session_state.error)
    st.session_state.error = None

if state:
    st.caption(f"Thread {thread_id[:8]} · {STATUS_ICON.get(state['status'], '')} {state['status'].replace('_', ' ')}")
    render_messages(state["messages"])
elif st.session_state.error is None and not thread_id:
    st.caption("Ask for something, for example: What is on my calendar today?")

status = state["status"] if state else "new"

if status == "awaiting_approval":
    pending = state["pending"]
    with st.chat_message("assistant"):
        st.warning(f"**Approval needed**\n\n{pending['summary']}")
        note = st.text_input("Note (optional)", key="approval_note")
        approve_column, reject_column = st.columns(2)
        decision = None
        if approve_column.button("Approve", type="primary", key="approve", use_container_width=True):
            decision = "approve"
        if reject_column.button("Reject", key="reject", use_container_width=True):
            decision = "reject"
        if decision:
            with st.spinner("Working..."):
                attempt(client.approve, thread_id, decision, note)
            st.rerun()

placeholder = {
    "awaiting_approval": "Approve or reject above first",
    "awaiting_user": "Type your answer...",
}.get(status, "Ask Caliber...")
prompt = st.chat_input(placeholder, disabled=status == "awaiting_approval")

if prompt:
    with st.chat_message("user"):
        st.write(prompt)
    with st.spinner("Thinking..."):
        response = attempt(client.chat, prompt, thread_id)
    if response:
        st.session_state.thread_id = response["thread_id"]
    st.rerun()
