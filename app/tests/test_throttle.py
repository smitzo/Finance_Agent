from app.services import throttle
from app.services.throttle import SlidingWindowLimiter


def test_limiter_blocks_after_limit_and_recovers(monkeypatch) -> None:
    now = [1000.0]
    monkeypatch.setattr(throttle.time, "monotonic", lambda: now[0])
    limiter = SlidingWindowLimiter(limit=2, window_seconds=60)

    assert limiter.retry_after("a") == 0
    limiter.hit("a")
    limiter.hit("a")
    assert limiter.retry_after("a") == 60
    assert limiter.retry_after("b") == 0  # keys are independent

    now[0] += 30
    assert limiter.retry_after("a") == 30
    now[0] += 30.5
    assert limiter.retry_after("a") == 0


def test_reset_and_key_cap() -> None:
    limiter = SlidingWindowLimiter(limit=1, window_seconds=60, max_keys=3)
    limiter.hit("a")
    limiter.reset("a")
    assert limiter.retry_after("a") == 0
    for key in ("k1", "k2", "k3", "k4"):
        limiter.hit(key)
    assert len(limiter._events) <= 3
    assert limiter.retry_after("k4") > 0


def test_too_many_requests_has_retry_after() -> None:
    error = throttle.too_many_requests(61)
    assert error.status_code == 429
    assert error.headers == {"Retry-After": "61"}
    assert "2 minutes" in error.detail
