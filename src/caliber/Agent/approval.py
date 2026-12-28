"""Human-readable summaries for approval prompts.

A person approving "delete_event {event_id: 4}" cannot tell what they are deleting,
so the summary looks the item up (read-only) and describes it. Best effort: if the
lookup fails for any reason, the summary falls back to the tool name and arguments.

This reads the database directly, so the agent process must point at the same database
as the tool server (the eval harness sets both).
"""

from typing import Any

from caliber.Db import drafts, events
from caliber.Db.connection import get_connection


def summarize_call(name: str, args: dict[str, Any], db_url: str | None = None) -> str:
    try:
        with get_connection(db_url) as conn:
            if name == "delete_event":
                e = events.get_event(conn, int(args["event_id"]))
                return (
                    f"Delete event {e.id}: '{e.title}' "
                    f"({e.start_at:%Y-%m-%d %H:%M} to {e.end_at:%H:%M} UTC)"
                )
            if name == "delete_note":
                row = conn.execute(
                    "SELECT id, title, body FROM notes WHERE id = %s", (int(args["note_id"]),)
                ).fetchone()
                if row is not None:
                    label = row["title"] or row["body"][:60]
                    return f"Delete note {row['id']}: '{label}'"
            if name == "send_draft":
                d = drafts.get_draft(conn, int(args["draft_id"]))
                return f"Send email to {d.to_email}\nSubject: {d.subject}\n\n{d.body}"
    except Exception:  # noqa: BLE001 - a summary must never break the approval flow
        pass
    return f"{name} with {args}"
