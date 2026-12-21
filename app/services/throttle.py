"""In-process sliding-window throttling: sign-in, sign-up and API rate limits.

Counters live in the API process. That suits a single API process (the hosted
free tier) and still caps each process when there are several; a shared store
(Redis or PostgreSQL) would be needed for one global limit.

Clients are counted twice (see ``client_keys``): by the visitor address the
hosted proxy reports, which is precise behind the proxy but forgeable by a
caller that reaches the API directly, and by the last forwarding hop, which the
platform's load balancer appends and nobody can forge. The second key has a
looser budget, so forged addresses cannot multiply a caller's allowance.
"""

from __future__ import annotations

import json
import math
import re
import time
import weakref
from collections import OrderedDict, deque
from threading import Lock

from fastapi import HTTPException, Request, status


class SlidingWindowLimiter:
    """Allow at most `limit` events per key within the last `window_seconds`."""

    _all: weakref.WeakSet[SlidingWindowLimiter] = weakref.WeakSet()

    def __init__(self, limit: int, window_seconds: float, max_keys: int = 10_000) -> None:
        self.limit = limit
        self.window = window_seconds
        self.max_keys = max_keys
        self._events: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = Lock()
        SlidingWindowLimiter._all.add(self)

    @classmethod
    def clear_all(cls) -> None:
        for limiter in list(cls._all):
            limiter.clear()

    def allow(self, key: str) -> int:
        """Record an event if allowed; return 0, or the seconds to wait when not."""
        with self._lock:
            now = time.monotonic()
            events = self._recent(key, now)
            if len(events) >= self.limit:
                return max(1, math.ceil(events[0] + self.window - now))
            events.append(now)
            self._events.move_to_end(key)
            return 0

    def _recent(self, key: str, now: float) -> deque[float]:
        events = self._events.get(key)
        if events is None:
            events = deque()
            self._events[key] = events
            while len(self._events) > self.max_keys:
                self._events.popitem(last=False)
        while events and events[0] <= now - self.window:
            events.popleft()
        return events

    def retry_after(self, key: str) -> int:
        """Seconds until another event is allowed; 0 when allowed now."""
        with self._lock:
            now = time.monotonic()
            events = self._recent(key, now)
            if len(events) < self.limit:
                return 0
            return max(1, math.ceil(events[0] + self.window - now))

    def hit(self, key: str) -> None:
        with self._lock:
            now = time.monotonic()
            self._recent(key, now).append(now)
            self._events.move_to_end(key)

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


def _forwarded_hops(scope_headers) -> list[str]:
    raw = ",".join(value for name, value in scope_headers if name == "x-forwarded-for")
    return [hop.strip() for hop in raw.split(",") if hop.strip()]


def client_keys(request: Request) -> tuple[str, str]:
    """(visitor, network) keys for a request.

    ``visitor`` is the first X-Forwarded-For hop: the visitor address as the
    hosted proxy reports it (the proxy overwrites what browsers send), or the
    socket peer locally. ``network`` is the last hop, appended by the
    platform's own load balancer: a direct caller cannot forge it, though
    proxied visitors may share it.
    """
    peer = request.client.host if request.client else "unknown"
    hops = [hop.strip() for hop in request.headers.get("x-forwarded-for", "").split(",") if hop.strip()]
    if not hops:
        return peer, peer
    return hops[0], hops[-1]


def client_key(request: Request) -> str:
    return client_keys(request)[0]


def too_many_requests(retry_after: int) -> HTTPException:
    minutes = max(1, math.ceil(retry_after / 60))
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=f"Too many attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}.",
        headers={"Retry-After": str(retry_after)},
    )


# ── API-wide rate limiting ───────────────────────────────────────────────────

_EXEMPT_PREFIXES = ("/health", "/docs", "/redoc", "/openapi.json")


class RateLimitMiddleware:
    """Per-client request budgets and a request-body size cap, before routing.

    Every request counts against the visitor's budget (writes against a smaller
    one too) and against the looser network budget; a few expensive endpoints
    have their own small budgets. Over budget: 429 with Retry-After. Bodies
    larger than ``max_body_bytes`` get 413.
    """

    def __init__(self, app, *, requests_per_minute: int, writes_per_minute: int,
                 network_requests_per_minute: int, max_body_bytes: int) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes
        self.requests = SlidingWindowLimiter(requests_per_minute, 60)
        self.writes = SlidingWindowLimiter(writes_per_minute, 60)
        self.network = SlidingWindowLimiter(network_requests_per_minute, 60)
        # (method, path pattern, limiter): expensive work gets its own budget.
        self.expensive = [
            ("POST", re.compile(r"^/admin/demo/load$"), SlidingWindowLimiter(3, 600)),
            ("POST", re.compile(r"^/admin/rebuild-graph$"), SlidingWindowLimiter(3, 600)),
            ("POST", re.compile(r"^/scoring-policy/preview$"), SlidingWindowLimiter(20, 60)),
            ("POST", re.compile(r"^/freight-bills(/bulk)?$"), SlidingWindowLimiter(20, 60)),
            ("POST", re.compile(r"^/freight-bills/[^/]+/reaudit$"), SlidingWindowLimiter(60, 60)),
        ]

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        method = scope["method"]
        path = scope.get("path", "")
        if method == "OPTIONS" or path.startswith(_EXEMPT_PREFIXES):
            return await self.app(scope, receive, send)

        headers = [(name.decode("latin-1").lower(), value.decode("latin-1")) for name, value in scope.get("headers", [])]
        hops = _forwarded_hops(headers)
        peer = scope.get("client")[0] if scope.get("client") else "unknown"
        visitor, network = (hops[0], hops[-1]) if hops else (peer, peer)

        checks = [(self.requests, visitor), (self.network, network)]
        if method not in ("GET", "HEAD"):
            checks.append((self.writes, visitor))
        checks += [(limiter, visitor) for verb, pattern, limiter in self.expensive if verb == method and pattern.match(path)]
        for limiter, key in checks:
            if wait := limiter.allow(key):
                return await _respond(send, 429, f"Too many requests. Try again in {wait} second{'s' if wait != 1 else ''}.",
                                      {"Retry-After": str(wait)})

        length = next((value for name, value in headers if name == "content-length"), None)
        if length is not None and length.isdigit() and int(length) > self.max_body_bytes:
            return await _respond(send, 413, _too_large(self.max_body_bytes))

        if length is not None or method in ("GET", "HEAD", "DELETE"):
            return await self.app(scope, receive, send)

        # A body without Content-Length (chunked) is buffered up to the cap and replayed.
        chunks: list[bytes] = []
        size = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                return
            chunks.append(message.get("body", b""))
            size += len(chunks[-1])
            if size > self.max_body_bytes:
                return await _respond(send, 413, _too_large(self.max_body_bytes))
            if not message.get("more_body", False):
                break
        body = b"".join(chunks)
        replayed = False

        async def replay():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


def _too_large(limit: int) -> str:
    return f"Request body is larger than {limit // 1_000_000} MB; send smaller batches."


async def _respond(send, status_code: int, detail: str, headers: dict[str, str] | None = None) -> None:
    body = json.dumps({"detail": detail}).encode()
    raw = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    raw += [(name.lower().encode(), value.encode()) for name, value in (headers or {}).items()]
    await send({"type": "http.response.start", "status": status_code, "headers": raw})
    await send({"type": "http.response.body", "body": body})
