"""C6c — the sign-in rate limiter: a fixed window per client."""

from __future__ import annotations

from pipeline.api.rate_limiter import RateLimiter


def test_a_client_is_allowed_up_to_the_cap_then_refused_until_the_window_resets() -> None:
    now = [100.0]
    limiter = RateLimiter(max_requests=2, window_seconds=60, clock=lambda: now[0])
    assert limiter.allow("192.0.2.1") is True
    assert limiter.allow("192.0.2.1") is True
    assert limiter.allow("192.0.2.1") is False
    assert limiter.allow("192.0.2.2") is True  # another client has its own window
    now[0] += 61
    assert limiter.allow("192.0.2.1") is True
