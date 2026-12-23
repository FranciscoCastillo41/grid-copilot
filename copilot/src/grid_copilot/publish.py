"""The copilot's only write: an `explained` event, through a token with the `annotate` scope (ADR 0018), which
the alert service refuses for acknowledging, verdicts and resolving. Kept apart from the read-only tools."""

from __future__ import annotations

from typing import Any

import httpx2

from grid_copilot.tools import INCIDENT_ID, is_transient


class PublishError(Exception):
    def __init__(self, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class ExplanationPublisher:
    def __init__(
        self,
        base_url: str,
        token: str | None,
        timeout_s: float,
        transport: httpx2.BaseTransport | None = None,
    ) -> None:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        self._http = httpx2.Client(base_url=base_url, headers=headers, timeout=timeout_s, transport=transport)

    def publish(self, incident_id: str, explanation: dict[str, Any]) -> int:
        """POST /incidents/{id}/explanations: 201 when written, 200 when an identical one already stood."""
        if not INCIDENT_ID.fullmatch(incident_id):
            raise PublishError(f"not an incident id: {incident_id[:40]!r}")
        try:
            r = self._http.post(f"/incidents/{incident_id}/explanations", json={"explanation": explanation})
        except httpx2.HTTPError as e:
            raise PublishError(f"posting the explanation: {e}", retryable=True) from e
        if r.status_code not in (200, 201):
            raise PublishError(
                f"posting the explanation: HTTP {r.status_code}: {r.text[:300]}", is_transient(r.status_code)
            )
        return r.status_code
