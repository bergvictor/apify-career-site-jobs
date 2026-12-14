import asyncio

import httpx
import pytest

from src.http_client import USER_AGENT, HttpClient, HttpError, NotFoundError
from tests.support import Router, make_http


async def test_retries_429_and_5xx_then_succeeds() -> None:
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    router = Router().add(r"api\.example\.com/x$", (429, b"slow down", {"retry-after": "2"}), 503, (200, {"ok": True}))
    async with HttpClient(transport=router.transport(), sleep=fake_sleep) as http:
        assert await http.get_json("https://api.example.com/x") == {"ok": True}
        assert http.stats.retries == 2
    assert slept[0] == 2.0  # Retry-After honored
    assert 1.0 <= slept[1] <= 2.5  # exponential backoff (attempt 1) with jitter


async def test_gives_up_after_max_retries() -> None:
    router = Router().add(r"api\.example\.com/x$", 500)
    async with make_http(router, max_retries=2) as http:
        with pytest.raises(HttpError) as info:
            await http.get("https://api.example.com/x")
    assert "after 3 attempts" in str(info.value)
    assert len(router.requests) == 3


async def test_404_is_not_retried() -> None:
    router = Router().add(r"api\.example\.com/x$", 404)
    async with make_http(router) as http:
        with pytest.raises(NotFoundError):
            await http.get("https://api.example.com/x")
    assert len(router.requests) == 1


async def test_other_4xx_fail_fast() -> None:
    router = Router().add(r"api\.example\.com/x$", 401)
    async with make_http(router) as http:
        with pytest.raises(HttpError) as info:
            await http.get("https://api.example.com/x")
    assert info.value.status == 401 and len(router.requests) == 1


async def test_network_errors_are_retried() -> None:
    calls = {"n": 0}

    def flaky(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectTimeout("timeout", request=request)
        return httpx.Response(200, json={"ok": 1})

    router = Router().add(r"api\.example\.com/x$", flaky)
    async with make_http(router) as http:
        assert await http.get_json("https://api.example.com/x") == {"ok": 1}


async def test_identifying_user_agent_is_sent() -> None:
    router = Router().add(r"api\.example\.com/x$", {"ok": 1})
    async with make_http(router) as http:
        await http.get("https://api.example.com/x")
    assert router.requests[0].headers["user-agent"] == USER_AGENT
    assert "CareerSiteJobs" in USER_AGENT


async def test_max_bytes_truncates_or_fails() -> None:
    router = Router().add(r"example\.com/big$", (200, b"x" * 50_000))
    async with make_http(router) as http:
        response = await http.get("https://example.com/big", max_bytes=1000, truncate=True)
        assert response.truncated and len(response.content) == 1000
        with pytest.raises(HttpError):
            await http.get("https://example.com/big", max_bytes=1000)


async def test_invalid_json_raises_http_error() -> None:
    router = Router().add(r"example\.com/x$", (200, b"<html>not json</html>"))
    async with make_http(router) as http:
        with pytest.raises(HttpError):
            await http.get_json("https://example.com/x")


async def test_per_host_concurrency_cap() -> None:
    active = {"now": 0, "max": 0}

    async def slow(request: httpx.Request) -> httpx.Response:
        active["now"] += 1
        active["max"] = max(active["max"], active["now"])
        await asyncio.sleep(0.01)
        active["now"] -= 1
        return httpx.Response(200, json={})

    transport = httpx.MockTransport(slow)
    async with HttpClient(transport=transport, max_concurrency=10, per_host_limit=2) as http:
        await asyncio.gather(*(http.get(f"https://same.example.com/{i}") for i in range(8)))
    assert active["max"] == 2
