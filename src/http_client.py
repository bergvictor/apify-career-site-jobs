"""Small async HTTP client: identifying User-Agent, timeouts, retries with exponential backoff, concurrency caps."""

from __future__ import annotations

import asyncio
import json
import random
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

from . import __version__

USER_AGENT = f"Mozilla/5.0 (compatible; CareerSiteJobs/{__version__}; Apify Actor; +https://apify.com/vimplement/career-site-jobs)"
RETRY_STATUSES = {408, 425, 429, 500, 502, 503, 504, 522, 524}
DEFAULT_MAX_BYTES = 64 * 1024 * 1024  # the largest boards (5,000+ jobs with descriptions) stay well below


class HttpError(Exception):
    """Request failed after retries, or returned a non-retryable error status."""

    def __init__(self, url: str, status: int | None, message: str) -> None:
        super().__init__(message)
        self.url = url
        self.status = status


class NotFoundError(HttpError):
    """HTTP 404 - the board/company does not exist (never retried)."""


@dataclass
class HttpResponse:
    url: str
    status: int
    headers: dict[str, str]
    content: bytes
    truncated: bool = False

    @property
    def text(self) -> str:
        charset = None
        match = re.search(r"charset=([\w.-]+)", self.headers.get("content-type", ""), re.IGNORECASE)
        if match:
            charset = match.group(1)
        for encoding in filter(None, (charset, "utf-8")):
            try:
                return self.content.decode(encoding)
            except (LookupError, UnicodeDecodeError):
                continue
        return self.content.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.content.decode("utf-8-sig", errors="replace"))


@dataclass
class HttpStats:
    requests: int = 0
    retries: int = 0
    failures: int = 0
    bytes: int = 0
    by_host: dict[str, int] = field(default_factory=dict)


class HttpClient:
    """Polite HTTP client shared by the whole run (GET, plus POST for read-only job-search APIs such as Workday's).

    * ``max_concurrency`` caps parallel requests overall, ``per_host_limit`` per host.
    * 408/425/429/5xx, timeouts and connection errors are retried with exponential backoff and jitter,
      honoring ``Retry-After`` (capped). 404 raises :class:`NotFoundError` immediately.
    """

    def __init__(
        self,
        *,
        max_concurrency: int = 5,
        per_host_limit: int = 3,
        timeout: float = 30.0,
        max_retries: int = 3,
        backoff_base: float = 1.0,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        user_agent: str = USER_AGENT,
    ) -> None:
        self._client = httpx.AsyncClient(
            transport=transport,
            timeout=httpx.Timeout(timeout, connect=min(timeout, 15.0)),
            follow_redirects=True,
            max_redirects=10,
            headers={"User-Agent": user_agent, "Accept-Language": "en-US,en;q=0.8,*;q=0.5"},
            limits=httpx.Limits(max_connections=max(4, max_concurrency * 2), max_keepalive_connections=max(4, max_concurrency)),
        )
        self._global = asyncio.Semaphore(max(1, max_concurrency))
        self._per_host_limit = max(1, per_host_limit)
        self._hosts: dict[str, asyncio.Semaphore] = {}
        self._max_retries = max(0, max_retries)
        self._backoff_base = backoff_base
        self._sleep = sleep
        self.stats = HttpStats()

    async def __aenter__(self) -> HttpClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    def _host_semaphore(self, host: str) -> asyncio.Semaphore:
        if host not in self._hosts:
            self._hosts[host] = asyncio.Semaphore(self._per_host_limit)
        return self._hosts[host]

    def _backoff(self, attempt: int) -> float:
        return min(30.0, self._backoff_base * (2**attempt)) + random.uniform(0, self._backoff_base / 2)

    @staticmethod
    def _retry_after(response: httpx.Response) -> float | None:
        value = response.headers.get("retry-after")
        if not value:
            return None
        try:
            return min(60.0, max(0.0, float(value)))
        except ValueError:
            try:
                delay = parsedate_to_datetime(value).timestamp() - time.time()
                return min(60.0, max(0.0, delay))
            except (TypeError, ValueError):
                return None

    async def get(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        accept: str = "application/json, application/xml;q=0.9, text/xml;q=0.9, */*;q=0.5",
        max_bytes: int = DEFAULT_MAX_BYTES,
        truncate: bool = False,
    ) -> HttpResponse:
        """GET with retries. ``truncate=True`` returns at most ``max_bytes`` instead of failing (page sniffing)."""
        return await self.request("GET", url, params=params, accept=accept, max_bytes=max_bytes, truncate=truncate)

    async def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        accept: str = "application/json, application/xml;q=0.9, text/xml;q=0.9, */*;q=0.5",
        max_bytes: int = DEFAULT_MAX_BYTES,
        truncate: bool = False,
    ) -> HttpResponse:
        """Send a request with retries. Only read-only requests are made (GET, and POST for search APIs)."""
        host = urlsplit(url).hostname or ""
        last_error = "unknown error"
        for attempt in range(self._max_retries + 1):
            retry_delay: float | None = None
            try:
                async with self._global, self._host_semaphore(host):
                    self.stats.requests += 1
                    self.stats.by_host[host] = self.stats.by_host.get(host, 0) + 1
                    async with self._client.stream(
                        method, url, params=params, json=json_body, headers={"Accept": accept}
                    ) as response:
                        status = response.status_code
                        if status in RETRY_STATUSES and attempt < self._max_retries:
                            retry_delay = self._retry_after(response)
                            last_error = f"HTTP {status}"
                        else:
                            if status == 404:
                                raise NotFoundError(url, 404, "HTTP 404 Not Found")
                            if status >= 400:
                                suffix = f" after {attempt + 1} attempts" if status in RETRY_STATUSES and attempt else ""
                                raise HttpError(url, status, f"HTTP {status}{suffix}")
                            chunks: list[bytes] = []
                            size = 0
                            truncated = False
                            async for chunk in response.aiter_bytes():
                                size += len(chunk)
                                if size > max_bytes:
                                    if not truncate:
                                        raise HttpError(url, status, f"response larger than {max_bytes // (1024 * 1024)} MB")
                                    chunks.append(chunk[: max(0, len(chunk) - (size - max_bytes))])
                                    truncated = True
                                    break
                                chunks.append(chunk)
                            content = b"".join(chunks)
                            self.stats.bytes += len(content)
                            return HttpResponse(
                                url=str(response.url),
                                status=status,
                                headers={k.lower(): v for k, v in response.headers.items()},
                                content=content,
                                truncated=truncated,
                            )
            except HttpError:
                self.stats.failures += 1
                raise
            except (httpx.TimeoutException, httpx.TransportError, httpx.DecodingError) as exc:
                last_error = f"{type(exc).__name__}: {exc}".strip(": ")
                if attempt >= self._max_retries:
                    break
            except httpx.InvalidURL as exc:
                self.stats.failures += 1
                raise HttpError(url, None, f"invalid URL: {exc}") from exc
            self.stats.retries += 1
            await self._sleep(retry_delay if retry_delay is not None else self._backoff(attempt))
        self.stats.failures += 1
        raise HttpError(url, None, f"request failed after {self._max_retries + 1} attempts ({last_error})")

    async def get_json(self, url: str, *, params: dict[str, Any] | None = None) -> Any:
        response = await self.get(url, params=params, accept="application/json")
        try:
            return response.json()
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise HttpError(url, response.status, "response is not valid JSON") from exc

    async def post_json(self, url: str, body: Any, *, params: dict[str, Any] | None = None) -> Any:
        """POST a JSON body to a read-only search endpoint (e.g. Workday's job search) and parse the JSON reply."""
        response = await self.request("POST", url, params=params, json_body=body, accept="application/json")
        try:
            return response.json()
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise HttpError(url, response.status, "response is not valid JSON") from exc

    async def get_text(self, url: str, *, params: dict[str, Any] | None = None, accept: str | None = None) -> str:
        response = await self.get(url, params=params, accept=accept or "application/xml, text/xml;q=0.9, */*;q=0.5")
        return response.text
