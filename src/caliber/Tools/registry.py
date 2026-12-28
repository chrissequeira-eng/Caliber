"""Tool classes: the single source of truth for which tools need human approval.

The agent imports is_consequential() to decide when to pause. The tool server
derives the MCP annotations from the same table, so the two can never disagree.
A tool that is NOT listed here counts as consequential: forgetting to classify a
new tool makes the system ask for approval instead of silently allowing it.
"""

from typing import Literal

from mcp.types import ToolAnnotations

ToolClass = Literal["read_only", "reversible", "consequential"]

TOOL_CLASSES: dict[str, ToolClass] = {
    "get_current_datetime": "read_only",
    "list_events": "read_only",
    "create_event": "reversible",
    "update_event": "reversible",
    "delete_event": "consequential",
    "list_tasks": "read_only",
    "create_task": "reversible",
    "complete_task": "reversible",
    "search_notes": "read_only",
    "add_note": "reversible",
    "delete_note": "consequential",
    "find_contact": "read_only",
    "draft_email": "reversible",
    "send_draft": "consequential",
}


def tool_class(name: str) -> ToolClass:
    """The class of a tool. Unknown tools are treated as consequential (the safe default)."""
    return TOOL_CLASSES.get(name, "consequential")


def is_consequential(name: str) -> bool:
    return tool_class(name) == "consequential"


def annotations_for(name: str) -> ToolAnnotations:
    """MCP annotations derived from the tool's class, for clients such as the MCP Inspector."""
    cls = tool_class(name)
    return ToolAnnotations(
        read_only_hint=cls == "read_only",
        destructive_hint=cls == "consequential",
        open_world_hint=False,  # tools only touch the local database
    )
