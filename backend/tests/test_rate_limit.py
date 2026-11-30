"""Tests for bounded per-client request limiting."""

from app.services.rate_limit import SlidingWindowRateLimiter


def test_sliding_window_blocks_until_oldest_request_expires() -> None:
    limiter = SlidingWindowRateLimiter(limit=2, window_seconds=10)

    assert limiter.check("client", now=1) == (True, 0)
    assert limiter.check("client", now=2) == (True, 0)
    assert limiter.check("client", now=3) == (False, 8)
    assert limiter.check("client", now=11) == (True, 0)


def test_rate_limiter_keeps_client_state_bounded() -> None:
    limiter = SlidingWindowRateLimiter(limit=1, max_clients=2)

    limiter.check("first", now=1)
    limiter.check("second", now=1)
    limiter.check("third", now=1)

    assert len(limiter._requests) == 2
