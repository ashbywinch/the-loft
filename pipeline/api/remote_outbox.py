"""The laptop's client for the Worker's internal outbox routes."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any, ClassVar

from pipeline.api.command_result_request import CommandResultRequest
from pipeline.api.outbox_command import OutboxCommand
from pipeline.api.remote_message import RemoteMessage
from pipeline.api.remote_response import RemoteResponse

Transport = Callable[[str, str, dict[str, str], bytes | None], RemoteResponse]


class RemoteOutboxError(RuntimeError):
    """A remote outbox request failed or its endpoint is not configured."""


def _problem_detail(raw: bytes) -> str | None:
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(parsed, dict):
        return None
    detail = parsed.get("detail")
    if isinstance(detail, str) and detail:
        return detail
    title = parsed.get("title")
    return title if isinstance(title, str) and title else None


class RemoteOutbox:
    """The Worker's /internal/outbox surface, authenticated by the service token."""

    URL_ENV: ClassVar[str] = "THE_LOFT_REMOTE_URL"
    TOKEN_ENV: ClassVar[str] = "THE_LOFT_WORKER_SERVICE_TOKEN"
    USER_AGENT: ClassVar[str] = "the-loft-remote-outbox/1.0"

    def __init__(self, base_url: str, token: str, *, transport: Transport | None = None) -> None:
        base_url = base_url.strip().rstrip("/")
        token = token.strip()
        if not base_url or not token:
            raise RemoteOutboxError(f"the remote outbox needs {self.URL_ENV} and {self.TOKEN_ENV}")
        self.base_url: str = base_url
        self.token: str = token
        self._transport: Transport = transport or self._urllib_transport

    def _urllib_transport(self, method: str, url: str, headers: dict[str, str], body: bytes | None) -> RemoteResponse:
        request = urllib.request.Request(
            url,
            data=body,
            headers={"User-Agent": self.USER_AGENT, **headers},
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                return RemoteResponse(int(response.status), response.read())
        except urllib.error.HTTPError as error:
            return RemoteResponse(int(error.code), error.read())
        except (urllib.error.URLError, OSError) as error:
            raise RemoteOutboxError(f"remote outbox request failed: {error}") from error

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        transport: Transport | None = None,
    ) -> RemoteOutbox | None:
        """The configured client, or None when no remote is configured."""
        source = os.environ if env is None else env
        base_url = source.get(cls.URL_ENV, "").strip()
        token = source.get(cls.TOKEN_ENV, "").strip()
        if not base_url and not token:
            return None
        if not base_url or not token:
            raise RemoteOutboxError(f"set both {cls.URL_ENV} and {cls.TOKEN_ENV} to use the remote outbox")
        return cls(base_url, token, transport=transport)

    def commands(self, since: int = 0) -> tuple[OutboxCommand, ...]:
        """Every command after the cursor, in seq order (the permanent log)."""
        body = self._request("GET", f"/internal/outbox?since={int(since)}")
        rows = body.get("commands") if isinstance(body, Mapping) else None
        if not isinstance(rows, list):
            raise RemoteOutboxError("remote outbox response has no command list")
        if not all(isinstance(row, Mapping) for row in rows):
            raise RemoteOutboxError("remote outbox response carries a non-object command")
        return tuple(OutboxCommand.from_dict(row) for row in rows)

    def messages(self, since: int = 0) -> tuple[RemoteMessage, ...]:
        """Every D1 session message after the mirror cursor, in cursor order."""
        body = self._request("GET", f"/internal/messages?since={int(since)}")
        rows = body.get("messages") if isinstance(body, Mapping) else None
        if not isinstance(rows, list):
            raise RemoteOutboxError("remote messages response has no message list")
        if not all(isinstance(row, Mapping) for row in rows):
            raise RemoteOutboxError("remote messages response carries a non-object message")
        try:
            return tuple(RemoteMessage.from_dict(row) for row in rows)
        except ValueError as error:
            raise RemoteOutboxError(str(error)) from error

    def result(self, command_id: str, outcome: str, reason: str = "") -> Any:
        """Record the laptop's terminal outcome for one command."""
        if outcome not in ("applied", "parked", "rejected"):
            raise ValueError(f"unknown command outcome: {outcome!r}")
        path = f"/internal/outbox/{urllib.parse.quote(command_id, safe='')}/result"
        body = self._request("POST", path, CommandResultRequest(outcome=outcome, reason=reason).to_dict())
        if not isinstance(body, Mapping):
            raise RemoteOutboxError("remote outbox result response is not an object")
        return body

    def _request(self, method: str, path: str, payload: Mapping[str, Any] | None = None) -> Any:
        body = None if payload is None else json.dumps(payload, sort_keys=True).encode("utf-8")
        headers: dict[str, str] = {}
        headers["Authorization"] = f"Bearer {self.token}"
        headers["Accept"] = "application/json"
        if body is not None:
            headers["Content-Type"] = "application/json"
        response = self._transport(method, f"{self.base_url}{path}", headers, body)
        status, raw = response.status, response.body
        if status < 200 or status >= 300:
            detail = _problem_detail(raw) or raw.decode("utf-8", "replace")[:200]
            raise RemoteOutboxError(f"remote outbox {method} {path} failed ({status}): {detail}")
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise RemoteOutboxError(f"remote outbox {method} {path} returned invalid JSON") from error
