"""A small HTTP client for the Caliber API.

It has no Streamlit code in it, so it is easy to test. The UI never talks to the
agent directly: it only calls these methods, exactly as any other API client would.
"""

from typing import Any

import httpx


class ApiUnreachable(Exception):
    """The API is not running (or not reachable at the configured address)."""


class ApiError(Exception):
    """The API answered with an error status."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(f"{status_code}: {detail}")
        self.status_code = status_code
        self.detail = detail


class ApiClient:
    def __init__(
        self,
        base_url: str,
        timeout: float = 300.0,  # a local model can take minutes to answer
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url
        self._http = httpx.Client(base_url=base_url, timeout=timeout, transport=transport)

    def _request(self, method: str, path: str, ok_statuses: tuple[int, ...] = (), **kwargs: Any) -> Any:
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.TransportError:
            raise ApiUnreachable(
                f"Cannot reach the API at {self.base_url}. "
                "Start it with: uv run python -m caliber.Api.app"
            ) from None
        if response.status_code >= 400 and response.status_code not in ok_statuses:
            try:
                detail = response.json().get("detail", response.text)
            except ValueError:
                detail = response.text
            raise ApiError(response.status_code, str(detail))
        return response.json()

    def ready(self) -> dict[str, Any]:
        """Readiness checks. A 503 is a normal answer here: it says which check failed."""
        return self._request("GET", "/ready", ok_statuses=(503,))

    def tools(self) -> list[dict[str, Any]]:
        return self._request("GET", "/tools")

    def chat(self, message: str, thread_id: str | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"message": message}
        if thread_id is not None:
            body["thread_id"] = thread_id
        return self._request("POST", "/chat", json=body)

    def approve(self, thread_id: str, decision: str, note: str | None = None) -> dict[str, Any]:
        return self._request(
            "POST", f"/threads/{thread_id}/approve", json={"decision": decision, "note": note or None}
        )

    def get_thread(self, thread_id: str) -> dict[str, Any]:
        return self._request("GET", f"/threads/{thread_id}")

    def list_threads(self, limit: int = 30) -> list[dict[str, Any]]:
        return self._request("GET", "/threads", params={"limit": limit})

    def list_events(self, start, end) -> list[dict]:
        response = httpx.get(
            f"{self.base_url}/events",  # CHECK: attribute name
            params={"start": start.isoformat(), "end": end.isoformat()},
            timeout=10,
        )
        response.raise_for_status()
        return response.json()
