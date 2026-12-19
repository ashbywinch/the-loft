"""Check that the remote Worker serves the release just published."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping

from loft.archive.export.r2_store_error import R2StoreError
from loft.archive.export.s3_response import S3Response

Transport = Callable[[str, dict[str, str]], S3Response]


def _urllib_get(url: str, headers: dict[str, str]) -> S3Response:
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return S3Response(int(response.status), response.read())
    except urllib.error.HTTPError as error:
        return S3Response(int(error.code), error.read())


def verify_remote_release(
    expected: str,
    *,
    remote_url: str | None = None,
    service_token: str | None = None,
    transport: Transport | None = None,
) -> None:
    """Fail unless the Worker's live release is ``expected``.

    The publish path calls this before trimming the previous release; a
    mismatch or an unreachable Worker leaves the candidate discarded and the
    previous release served."""
    env = os.environ
    url = (remote_url if remote_url is not None else env.get("THE_LOFT_REMOTE_URL", "")).strip().rstrip("/")
    token = (service_token if service_token is not None else env.get("THE_LOFT_WORKER_SERVICE_TOKEN", "")).strip()
    if not url or not token:
        raise R2StoreError("remote release verification needs THE_LOFT_REMOTE_URL and THE_LOFT_WORKER_SERVICE_TOKEN")
    headers: dict[str, str] = {}
    headers["Authorization"] = f"Bearer {token}"
    headers["Accept"] = "application/json"
    headers["User-Agent"] = "the-loft-publisher"
    response = (transport or _urllib_get)(f"{url}/internal/release", headers)
    if response.status != 200:
        raise R2StoreError(f"remote release check failed with HTTP {response.status}")
    try:
        body = json.loads(response.body)
    except ValueError as error:
        raise R2StoreError(f"remote release check returned invalid JSON: {error}") from error
    live = str(body.get("release") or "")
    if live != expected:
        raise R2StoreError(f"remote serves release {live!r}, expected {expected!r}")


def verify_remote_release_from_env(expected: str, env: Mapping[str, str] | None = None) -> None:
    """Verify using explicit env values (the CLI's injectable seam)."""
    source = os.environ if env is None else env
    verify_remote_release(
        expected,
        remote_url=source.get("THE_LOFT_REMOTE_URL", ""),
        service_token=source.get("THE_LOFT_WORKER_SERVICE_TOKEN", ""),
    )
