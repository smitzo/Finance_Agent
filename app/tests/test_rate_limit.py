import httpx
import pytest
from fastapi import FastAPI, Request

from app.services.throttle import RateLimitMiddleware


def _app(**limits) -> FastAPI:
    app = FastAPI()

    @app.get("/health")
    async def health() -> dict:
        return {"ok": True}

    @app.get("/items")
    async def items() -> dict:
        return {"ok": True}

    @app.post("/items")
    async def create(request: Request) -> dict:
        return {"size": len(await request.body())}

    options = {"requests_per_minute": 1000, "writes_per_minute": 1000,
               "network_requests_per_minute": 1000, "max_body_bytes": 1000}
    options.update(limits)
    app.add_middleware(RateLimitMiddleware, **options)
    return app


def _client(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.mark.asyncio
async def test_requests_over_budget_get_429_and_health_is_exempt() -> None:
    async with _client(_app(requests_per_minute=3)) as client:
        codes = [(await client.get("/items")).status_code for _ in range(4)]
        assert codes == [200, 200, 200, 429]
        limited = await client.get("/items")
        assert int(limited.headers["Retry-After"]) > 0 and "Too many requests" in limited.json()["detail"]
        assert (await client.get("/health")).status_code == 200
        # Another visitor has its own budget.
        assert (await client.get("/items", headers={"X-Forwarded-For": "203.0.113.5"})).status_code == 200


@pytest.mark.asyncio
async def test_writes_have_a_smaller_budget() -> None:
    async with _client(_app(writes_per_minute=1)) as client:
        assert (await client.post("/items", content=b"x")).status_code == 200
        assert (await client.post("/items", content=b"x")).status_code == 429
        assert (await client.get("/items")).status_code == 200


@pytest.mark.asyncio
async def test_forged_first_hops_share_the_network_budget() -> None:
    async with _client(_app(requests_per_minute=1, network_requests_per_minute=2)) as client:
        codes = [
            (await client.get("/items", headers={"X-Forwarded-For": f"10.0.0.{i}, 198.51.100.9"})).status_code
            for i in range(3)
        ]
        assert codes == [200, 200, 429]


@pytest.mark.asyncio
async def test_large_bodies_get_413_with_or_without_content_length() -> None:
    async with _client(_app(max_body_bytes=10)) as client:
        assert (await client.post("/items", content=b"x" * 11)).status_code == 413
        assert (await client.post("/items", content=b"x" * 10)).json() == {"size": 10}

        async def chunks():
            for _ in range(3):
                yield b"x" * 5

        assert (await client.post("/items", content=chunks())).status_code == 413

        async def small():
            yield b"abc"

        assert (await client.post("/items", content=small())).json() == {"size": 3}
