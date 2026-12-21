import pytest


@pytest.fixture(autouse=True)
def _reset_throttles():
    """Throttles are process-wide; every test starts with empty counters."""
    from app.services.throttle import SlidingWindowLimiter

    SlidingWindowLimiter.clear_all()
    yield
    SlidingWindowLimiter.clear_all()
