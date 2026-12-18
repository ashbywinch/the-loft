"""The laptop's client for the Worker's internal account routes."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any, ClassVar

from loft.app.api.remote_account import RemoteAccount
from loft.app.api.remote_invite import RemoteInvite
from loft.app.api.remote_response import RemoteResponse

Transport = Callable[[str, str, dict[str, str], bytes | None], RemoteResponse]


class RemoteAccountsError(RuntimeError):
    """A remote account request failed or its endpoint is not configured."""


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


class RemoteAccounts:
    """The Worker's /internal/accounts surface, authenticated by the laptop's service token."""

    URL_ENV: ClassVar[str] = "THE_LOFT_REMOTE_URL"
    TOKEN_ENV: ClassVar[str] = "THE_LOFT_WORKER_SERVICE_TOKEN"
    USER_AGENT: ClassVar[str] = "the-loft-remote-accounts/1.0"

    def __init__(self, base_url: str, token: str, *, transport: Transport | None = None) -> None:
        base_url = base_url.strip().rstrip("/")
        token = token.strip()
        if not base_url or not token:
            raise RemoteAccountsError(f"the remote accounts endpoint needs {self.URL_ENV} and {self.TOKEN_ENV}")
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
            raise RemoteAccountsError(f"remote accounts request failed: {error}") from error

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        transport: Transport | None = None,
    ) -> RemoteAccounts | None:
        """The configured client, or None when no remote is configured."""
        source = os.environ if env is None else env
        base_url = source.get(cls.URL_ENV, "").strip()
        token = source.get(cls.TOKEN_ENV, "").strip()
        if not base_url and not token:
            return None
        if not base_url or not token:
            raise RemoteAccountsError(f"set both {cls.URL_ENV} and {cls.TOKEN_ENV} to use the remote accounts")
        return cls(base_url, token, transport=transport)

    def invite(self, email: str, *, role: str = "curator", account_id: str | None = None) -> RemoteAccount:
        """Create an invited D1 account row."""
        request = RemoteInvite(email=email, role=role, account_id=account_id)
        return RemoteAccount.from_dict(self._request("POST", "/internal/accounts", request.to_dict()))

    def accounts(self, *, since: str | None = None) -> tuple[RemoteAccount, ...]:
        """Every D1 account changed since the timestamp cursor, oldest first."""
        query = f"?since={urllib.parse.quote(since, safe='')}" if since else ""
        body = self._request("GET", f"/internal/accounts{query}")
        rows = body.get("accounts") if isinstance(body, Mapping) else None
        if not isinstance(rows, list):
            raise RemoteAccountsError("remote accounts response has no account list")
        if not all(isinstance(row, Mapping) for row in rows):
            raise RemoteAccountsError("remote accounts response carries a non-object row")
        return tuple(RemoteAccount.from_dict(row) for row in rows)

    def link_person(self, account_id: str, person_id: str) -> RemoteAccount:
        """Write the person link back to D1."""
        path = f"/internal/accounts/{urllib.parse.quote(account_id, safe='')}/person"
        return RemoteAccount.from_dict(self._request("POST", path, {"person_id": person_id}))

    def disable(self, account_id: str) -> RemoteAccount:
        """Disable the remote account and revoke its sessions."""
        path = f"/internal/accounts/{urllib.parse.quote(account_id, safe='')}/disable"
        return RemoteAccount.from_dict(self._request("POST", path))

    def enable(self, account_id: str) -> RemoteAccount:
        """Re-enable the remote account."""
        path = f"/internal/accounts/{urllib.parse.quote(account_id, safe='')}/enable"
        return RemoteAccount.from_dict(self._request("POST", path))

    def _request(self, method: str, path: str, payload: Mapping[str, Any] | None = None) -> Any:
        body = None if payload is None else json.dumps(payload, sort_keys=True).encode("utf-8")
        # lucidlint: ignore record-shape the HTTP request envelope: Authorization and Accept are transport headers
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        response = self._transport(method, f"{self.base_url}{path}", headers, body)
        status, raw = response.status, response.body
        if status < 200 or status >= 300:
            detail = _problem_detail(raw) or raw.decode("utf-8", "replace")[:200]
            raise RemoteAccountsError(f"remote accounts {method} {path} failed ({status}): {detail}")
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise RemoteAccountsError(f"remote accounts {method} {path} returned invalid JSON") from error
