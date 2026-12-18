"""The laptop's client for the service's internal command-apply routes."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any, ClassVar

from loft.app.api.apply_command_request import ApplyCommandRequest
from loft.app.api.outbox_command import OutboxCommand
from loft.app.api.remote_message import RemoteMessage
from loft.app.api.remote_response import RemoteResponse
from loft.live.outbox import CommandOutcome

Transport = Callable[[str, str, dict[str, str], bytes | None], RemoteResponse]


class LocalServiceError(RuntimeError):
    """A local-service request failed or its endpoint is not configured."""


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
    error = parsed.get("error")
    return error if isinstance(error, str) and error else None


class LocalService:
    """The service's /internal/commands and /internal/sync routes over localhost."""

    URL_ENV: ClassVar[str] = "THE_LOFT_SERVICE_URL"
    TOKEN_ENV: ClassVar[str] = "THE_LOFT_SERVICE_TOKEN"
    DEFAULT_URL: ClassVar[str] = "http://127.0.0.1:8000"
    USER_AGENT: ClassVar[str] = "the-loft-local-service/1.0"

    def __init__(self, base_url: str, token: str, *, transport: Transport | None = None) -> None:
        base_url = base_url.strip().rstrip("/")
        token = token.strip()
        if not base_url or not token:
            raise LocalServiceError(f"the local service needs {self.URL_ENV} and {self.TOKEN_ENV}")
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
            raise LocalServiceError(f"local service request failed: {error}") from error

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        transport: Transport | None = None,
    ) -> LocalService:
        source = os.environ if env is None else env
        base_url = source.get(cls.URL_ENV, "").strip() or cls.DEFAULT_URL
        token = source.get(cls.TOKEN_ENV, "").strip()
        if not token:
            raise LocalServiceError(f"set {cls.TOKEN_ENV} to use the local service")
        return cls(base_url, token, transport=transport)

    def apply(self, command: OutboxCommand) -> CommandOutcome:
        """Ask the service to apply one command through its write seam."""
        request = ApplyCommandRequest.from_command(command).to_dict()
        body = self._request("POST", "/internal/commands/apply", request)
        return CommandOutcome(
            command_id=command.command_id,
            outcome=str(body.get("outcome") or ""),
            reason=str(body.get("reason") or ""),
        )

    def cursor(self) -> int:
        """The laptop's applied_through cursor."""
        outcome = self._request("GET", "/internal/sync/cursor").get("applied_through")
        if isinstance(outcome, bool) or not isinstance(outcome, int):
            raise LocalServiceError("local service cursor response has no applied_through")
        return outcome

    def advance(self, seq: int) -> int:
        """Advance the applied_through cursor after a command's result."""
        outcome = self._request("POST", "/internal/sync/cursor", {"applied_through": seq}).get("applied_through")
        if isinstance(outcome, bool) or not isinstance(outcome, int):
            raise LocalServiceError("local service cursor response has no applied_through")
        return outcome

    def messages_cursor(self) -> int:
        """The laptop's mirrored D1 message cursor."""
        outcome = self._request("GET", "/internal/messages/cursor").get("messages_through")
        if isinstance(outcome, bool) or not isinstance(outcome, int):
            raise LocalServiceError("local service message cursor response has no messages_through")
        return outcome

    def advance_messages_cursor(self, seq: int) -> int:
        """Advance the mirrored message cursor after one message is applied."""
        outcome = self._request("POST", "/internal/messages/cursor", {"messages_through": seq}).get("messages_through")
        if isinstance(outcome, bool) or not isinstance(outcome, int):
            raise LocalServiceError("local service message cursor response has no messages_through")
        return outcome

    def mirror_message(self, message: RemoteMessage) -> Any:
        """Ask the service to mirror one D1 message into the canonical transcript."""
        body = self._request("POST", "/internal/messages/apply", message.to_dict())
        if not isinstance(body, Mapping):
            raise LocalServiceError("local service message apply response is not an object")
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
            raise LocalServiceError(f"local service {method} {path} failed ({status}): {detail}")
        if not raw:
            return {}
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise LocalServiceError(f"local service {method} {path} returned invalid JSON") from error
        if not isinstance(parsed, Mapping):
            raise LocalServiceError(f"local service {method} {path} returned a non-object")
        return parsed
