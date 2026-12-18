"""The Cloudflare R2 S3-compatible object store the read-model publisher uses."""

from __future__ import annotations

import os
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import ClassVar

from loft.archive.export.aws_sigv4 import AwsSigV4
from loft.archive.export.r2_config import R2Config
from loft.archive.export.r2_store_error import R2StoreError
from loft.archive.export.s3_response import S3Response
from loft.archive.export.signing_request import SigningRequest

Transport = Callable[[str, str, dict[str, str], bytes | None], S3Response]


def _urllib_transport(method: str, url: str, headers: dict[str, str], body: bytes | None) -> S3Response:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return S3Response(int(response.status), response.read())
    except urllib.error.HTTPError as error:
        return S3Response(int(error.code), error.read())
    except (urllib.error.URLError, OSError) as error:
        raise R2StoreError(f"R2 request failed: {error}") from error


class R2Store:
    """Put, read, delete and list objects in one R2 bucket via S3 SigV4."""

    ENV_ACCESS: ClassVar[str] = "THE_LOFT_R2_ACCESS_KEY_ID"
    ENV_SECRET: ClassVar[str] = "THE_LOFT_R2_SECRET_ACCESS_KEY"
    ENV_ENDPOINT: ClassVar[str] = "THE_LOFT_R2_ENDPOINT"
    ENV_BUCKET: ClassVar[str] = "THE_LOFT_R2_BUCKET"
    DEFAULT_BUCKET: ClassVar[str] = "the-loft-archive"

    def __init__(
        self,
        config: R2Config,
        *,
        transport: Transport | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        endpoint = config.endpoint.strip().rstrip("/")
        if not endpoint or not config.bucket or not config.access_key or not config.secret_key:
            raise R2StoreError("the R2 store needs an endpoint, bucket, access key and secret key")
        parsed = urllib.parse.urlparse(endpoint)
        if parsed.scheme not in ("https", "http") or not parsed.netloc:
            raise R2StoreError(f"invalid R2 endpoint: {endpoint!r}")
        self.endpoint: str = endpoint
        self.host: str = parsed.netloc
        self.base_path: str = parsed.path.rstrip("/")
        self.bucket: str = config.bucket
        self._signer: AwsSigV4 = AwsSigV4(config.access_key, config.secret_key)
        self._transport: Transport = transport or _urllib_transport
        self._clock: Callable[[], datetime] = clock or (lambda: datetime.now(UTC))

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        transport: Transport | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> R2Store:
        """The configured store; missing credentials fail loudly."""
        source = os.environ if env is None else env
        missing = [
            name for name in (cls.ENV_ACCESS, cls.ENV_SECRET, cls.ENV_ENDPOINT) if not source.get(name, "").strip()
        ]
        if missing:
            raise R2StoreError(f"the R2 store is not configured — set {', '.join(missing)}")
        config = R2Config(
            endpoint=source[cls.ENV_ENDPOINT],
            bucket=source.get(cls.ENV_BUCKET, cls.DEFAULT_BUCKET).strip() or cls.DEFAULT_BUCKET,
            access_key=source[cls.ENV_ACCESS],
            secret_key=source[cls.ENV_SECRET],
        )
        return cls(config, transport=transport, clock=clock)

    def put(self, key: str, body: bytes, *, content_type: str) -> None:
        response = self._request("PUT", key, body, extra={"content-type": content_type})
        if response.status < 200 or response.status >= 300:
            raise R2StoreError(f"R2 PUT {key} failed with HTTP {response.status}")

    def get(self, key: str) -> bytes | None:
        response = self._request("GET", key, b"")
        if response.status == 404:
            return None
        if response.status < 200 or response.status >= 300:
            raise R2StoreError(f"R2 GET {key} failed with HTTP {response.status}")
        return response.body

    def delete(self, key: str) -> None:
        response = self._request("DELETE", key, b"")
        if response.status not in (200, 204, 404):
            raise R2StoreError(f"R2 DELETE {key} failed with HTTP {response.status}")

    def list(self, prefix: str) -> tuple[str, ...]:
        keys: list[str] = []
        token = ""
        while True:
            # lucidlint: ignore record-shape the S3 list query parameters are the HTTP wire
            query = {"list-type": "2", "prefix": prefix}
            if token:
                query["continuation-token"] = token
            response = self._request("GET", None, b"", query=query)
            if response.status != 200:
                raise R2StoreError(f"R2 LIST {prefix} failed with HTTP {response.status}")
            root = ElementTree.fromstring(response.body)
            for element in root.iter():
                if _local_name(element.tag) == "Key" and element.text:
                    keys.append(element.text)
            truncated = _element_text(root, "IsTruncated") == "true"
            next_token = _element_text(root, "NextContinuationToken")
            if not truncated or not next_token:
                break
            token = next_token
        return tuple(keys)

    def _request(
        self,
        method: str,
        key: str | None,
        body: bytes,
        *,
        query: dict[str, str] | None = None,
        extra: dict[str, str] | None = None,
    ) -> S3Response:
        canonical_uri = self._canonical_uri(key)
        params = query or {}
        query_text = self._signer.query_string(params)
        headers = self._signer.headers(
            SigningRequest(
                method=method,
                host=self.host,
                path=canonical_uri,
                query=params,
                payload=body,
                now=self._clock(),
                extra=extra,
            )
        )
        url = f"{self.endpoint}{canonical_uri}" + (f"?{query_text}" if query_text else "")
        return self._transport(method, url, headers, body if method == "PUT" else None)

    def _canonical_uri(self, key: str | None) -> str:
        base = f"{self.base_path}/{self.bucket}"
        if key is None:
            return base
        encoded = "/".join(self._signer.encode(part) for part in key.split("/"))
        return f"{base}/{encoded}"


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _element_text(root: ElementTree.Element, name: str) -> str:
    for element in root.iter():
        if _local_name(element.tag) == name and element.text is not None:
            return element.text.strip()
    return ""
