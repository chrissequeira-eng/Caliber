"""The result envelope every tool returns.

    success: {"ok": true,  "data": ...}
    failure: {"ok": false, "error": {"code": ..., "message": ..., "details": ...}}

`details` appears only when the error carries structured context (for example
the events that clash with a new one).
"""

from collections.abc import Callable
from typing import Any

from pydantic_core import to_jsonable_python

from caliber.Db.errors import CaliberError


def ok(data: Any) -> dict[str, Any]:
    """Wrap a successful result. Models, dates and lists are converted to JSON-safe values."""
    return {"ok": True, "data": to_jsonable_python(data)}


def fail(error: CaliberError) -> dict[str, Any]:
    return {"ok": False, "error": error.to_dict()}


def run_tool(call: Callable[[], Any]) -> dict[str, Any]:
    """Run a tool body. Typed Caliber errors become failure results; anything else propagates."""
    try:
        return ok(call())
    except CaliberError as error:
        return fail(error)
