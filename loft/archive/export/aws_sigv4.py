"""AWS Signature Version 4 for the R2 S3-compatible API."""

from __future__ import annotations

import hashlib
import hmac
import urllib.parse
from datetime import UTC
from typing import ClassVar

from loft.archive.export.signing_request import SigningRequest


class AwsSigV4:
    """Sign one S3 request with AWS Signature Version 4 (R2 region `auto`)."""

    ALGORITHM: ClassVar[str] = "AWS4-HMAC-SHA256"

    def __init__(self, access_key: str, secret_key: str, *, region: str = "auto", service: str = "s3") -> None:
        self.access_key: str = access_key
        self.secret_key: str = secret_key
        self.region: str = region
        self.service: str = service

    @staticmethod
    def encode(value: str) -> str:
        return urllib.parse.quote(value, safe="-_.~")

    def query_string(self, query: dict[str, str]) -> str:
        if not query:
            return ""
        return "&".join(f"{self.encode(key)}={self.encode(query[key])}" for key in sorted(query))

    def headers(self, request: SigningRequest) -> dict[str, str]:
        """The signed headers for one request (including Authorization)."""
        moment = request.now.astimezone(UTC)
        amz_date = moment.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = moment.strftime("%Y%m%d")
        payload_hash = hashlib.sha256(request.payload).hexdigest()
        # lucidlint: ignore record-shape the SigV4 canonical header map is the signed HTTP wire
        headers = {"host": request.host, "x-amz-content-sha256": payload_hash, "x-amz-date": amz_date}
        for name, value in (request.extra or {}).items():
            headers[name.lower()] = value.strip()
        names = sorted(headers)
        canonical_headers = "".join(f"{name}:{headers[name]}\n" for name in names)
        signed_headers = ";".join(names)
        canonical_request = "\n".join(
            [
                request.method.upper(),
                request.path,
                self.query_string(request.query),
                canonical_headers,
                signed_headers,
                payload_hash,
            ]
        )
        scope = f"{date_stamp}/{self.region}/{self.service}/aws4_request"
        string_to_sign = "\n".join(
            [
                self.ALGORITHM,
                amz_date,
                scope,
                hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
            ]
        )
        signing_key = self._signing_key(date_stamp)
        signature = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
        authorization = (
            f"{self.ALGORITHM} Credential={self.access_key}/{scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        )
        result = {name: headers[name] for name in names if name != "host"}
        result["Authorization"] = authorization
        return result

    def _signing_key(self, date_stamp: str) -> bytes:
        def digest(key: bytes, message: str) -> bytes:
            return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()

        date_key = digest(("AWS4" + self.secret_key).encode("utf-8"), date_stamp)
        region_key = digest(date_key, self.region)
        service_key = digest(region_key, self.service)
        return digest(service_key, "aws4_request")
