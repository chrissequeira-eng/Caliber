"""Test doubles for the agent tests."""

import itertools
from typing import Any

from langchain_core.messages import AIMessage

_ids = itertools.count(1)


def ai(text: str = "", *calls: tuple[str, dict[str, Any]]) -> AIMessage:
    """An AI message, optionally requesting tool calls: ai("", ("list_tasks", {}))."""
    tool_calls = [
        {"name": name, "args": args, "id": f"call_{next(_ids)}", "type": "tool_call"}
        for name, args in calls
    ]
    return AIMessage(content=text, tool_calls=tool_calls)


class ScriptedModel:
    """Replays a fixed script of AI messages and records every call it receives.

    `calls` holds one entry per model call: whether tools were bound, and the messages seen.
    """

    def __init__(self, script: list[AIMessage]) -> None:
        self.script = list(script)
        self.calls: list[dict[str, Any]] = []

    def bind_tools(self, tools: Any) -> "_BoundScriptedModel":
        return _BoundScriptedModel(self)

    async def ainvoke(self, messages: list[Any]) -> AIMessage:
        return self._next(messages, tools_bound=False)

    def _next(self, messages: list[Any], tools_bound: bool) -> AIMessage:
        self.calls.append({"tools_bound": tools_bound, "messages": list(messages)})
        if not self.script:
            raise AssertionError("The scripted model was called more often than the script allows")
        return self.script.pop(0)


class _BoundScriptedModel:
    def __init__(self, parent: ScriptedModel) -> None:
        self.parent = parent

    async def ainvoke(self, messages: list[Any]) -> AIMessage:
        return self.parent._next(messages, tools_bound=True)
