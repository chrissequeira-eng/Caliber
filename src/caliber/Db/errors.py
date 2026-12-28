"""Typed errors raised by the data-access layer.

The tool server turns these into the structured error result
{"ok": false, "error": {"code": ..., "message": ...}} that the agent can act on.
"""

from typing import Any
class CaliberError(Exception):
    """Base class. Subclasses set a stable machine-readable `code`."""

    code = "error"

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details  # optional structured context, e.g. the clashing events

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            result["details"] = self.details
        return result


class NotFoundError(CaliberError):
    """The referenced row does not exist."""

    code = "not_found"


class InvalidArgumentError(CaliberError):
    """An argument is missing, malformed or out of range."""

    code = "invalid_argument"


class ConflictError(CaliberError):
    """The action conflicts with existing data (for example a draft already queued)."""

    code = "conflict"
