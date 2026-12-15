"""C6d — the service bearer token gates the internal routes."""

from __future__ import annotations

from pipeline.api.service_token import ServiceToken


def test_the_service_token_authorizes_only_the_matching_bearer() -> None:
    token = ServiceToken.from_env({"THE_LOFT_SERVICE_TOKEN": "service-secret"})
    assert token.configured
    assert token.authorizes("Bearer service-secret") is True
    assert token.authorizes("bearer service-secret") is True
    assert token.authorizes("Bearer wrong") is False
    assert token.authorizes("service-secret") is False
    assert token.authorizes(None) is False


def test_an_unconfigured_service_token_authorizes_nothing() -> None:
    token = ServiceToken.from_env({})
    assert not token.configured
    assert token.authorizes("Bearer ") is False
    assert token.authorizes("Bearer anything") is False
