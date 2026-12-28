"""What the graph carries between steps."""

import operator
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict, total=False):
    # The conversation, including tool results.
    messages: Annotated[list[AnyMessage], add_messages]

    # One structured record per tool call, appended as the run goes. The eval harness
    # scores tool choice, arguments and trajectory from this, not from chat text.
    # Each entry: {"tool", "args", "result", "ok", "approved"}.
    tool_call_log: Annotated[list[dict[str, Any]], operator.add]

    # Length of tool_call_log when the current turn started, so the runner can report
    # only the tool calls made during this turn.
    turn_log_start: int

    # Decisions collected by the review node (tool_call_id -> {"approved"} or {"answer"}).
    # Reset after the execute node uses them.
    decisions: dict[str, dict[str, Any]]

    # True once the user rejects a consequential call: the next model call gets no tools,
    # so the agent can only acknowledge. Reset at the start of every turn.
    rejected: bool

    # Model calls made this turn, for the MAX_STEPS cap. Reset at the start of every turn.
    step_count: int

    # Snapshot of the run configuration used for this turn.
    run_config: dict[str, Any]
