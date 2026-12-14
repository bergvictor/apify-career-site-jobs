"""Shared test helpers: fixtures, an httpx MockTransport router (no real network), and fakes."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from src.http_client import HttpClient

FIXTURES = Path(__file__).parent / "fixtures"


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def fixture_json(name: str) -> Any:
    return json.loads(fixture_bytes(name).decode("utf-8"))


def html_head(title: str) -> bytes:
    return f'<html><head><meta property="og:title" content="{title}"><title>{title}</title></head><body></body></html>'.encode()


@dataclass
class Route:
    pattern: re.Pattern[str]
    responses: list[Callable[[httpx.Request], httpx.Response]]
    calls: int = 0


@dataclass
class Router:
    """Answers requests by matching the URL (without query string) against regex routes.

    A route can return a sequence of responses (e.g. 503, 503, 200) to test retries; the last one repeats.
    Unmatched requests get a 599 response and are recorded in ``unmatched`` so tests can assert on them.
    """

    routes: list[Route] = field(default_factory=list)
    requests: list[httpx.Request] = field(default_factory=list)
    unmatched: list[str] = field(default_factory=list)

    def add(self, pattern: str, *responses: Any) -> Router:
        built = [self._make(r) for r in responses] or [self._make(200)]
        self.routes.insert(0, Route(re.compile(pattern), built))  # later routes win
        return self

    @staticmethod
    def _make(spec: Any) -> Callable[[httpx.Request], httpx.Response]:
        if callable(spec):
            return spec
        if isinstance(spec, int):
            return lambda request: httpx.Response(spec, content=b"error")
        if isinstance(spec, tuple):  # (status, body, headers)
            status, body, *rest = spec
            headers = rest[0] if rest else {}
            content = body if isinstance(body, bytes) else json.dumps(body).encode()
            return lambda request: httpx.Response(status, content=content, headers=headers)
        if isinstance(spec, bytes):
            return lambda request: httpx.Response(200, content=spec)
        return lambda request: httpx.Response(200, json=spec)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url.copy_with(query=None))
        for route in self.routes:
            if route.pattern.search(url):
                response = route.responses[min(route.calls, len(route.responses) - 1)]
                route.calls += 1
                return response(request)
        self.unmatched.append(str(request.url))
        return httpx.Response(599, content=b"no route")

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)

    def urls(self) -> list[str]:
        return [str(r.url) for r in self.requests]


def make_http(router: Router, **kwargs: Any) -> HttpClient:
    async def no_sleep(_: float) -> None:
        return None

    kwargs.setdefault("sleep", no_sleep)
    return HttpClient(transport=router.transport(), **kwargs)


def add_ats_routes(router: Router) -> Router:
    """Serve every recorded fixture under the company names the tests use."""
    router.add(r"boards-api\.greenhouse\.io/v1/boards/figma/jobs$", fixture_bytes("greenhouse_jobs.json"))
    router.add(r"api\.lever\.co/v0/postings/spotify$", fixture_bytes("lever_postings.json"))
    router.add(r"jobs\.lever\.co/spotify$", html_head("Spotify jobs"))
    router.add(r"api\.ashbyhq\.com/posting-api/job-board/linear$", fixture_bytes("ashby_board.json"))
    router.add(r"jobs\.ashbyhq\.com/linear$", html_head("Linear Jobs"))
    router.add(r"api\.smartrecruiters\.com/v1/companies/BoschGroup/postings$", fixture_bytes("smartrecruiters_postings.json"))
    router.add(r"api\.smartrecruiters\.com/v1/companies/BoschGroup/postings/\d+$", 404)
    router.add(r"api\.smartrecruiters\.com/v1/companies/BoschGroup/postings/744000154830680$", fixture_bytes("smartrecruiters_posting_detail.json"))
    router.add(r"o2h\.recruitee\.com/api/offers/$", fixture_bytes("recruitee_offers.json"))
    router.add(r"apply\.workable\.com/api/v1/widget/accounts/careers$", fixture_bytes("workable_widget.json"))
    router.add(r"junglueck\.jobs\.personio\.de/xml$", fixture_bytes("personio_feed.xml"))
    router.add(r"junglueck\.jobs\.personio\.de/$", html_head("Jobs bei jungl\N{LATIN SMALL LETTER U WITH DIAERESIS}ck GmbH"))
    router.add(r"career\.teamtailor\.com/jobs\.rss$", fixture_bytes("teamtailor_feed.rss"))
    router.add(r"kongsberg\.easycruit\.com/export/xml/vacancy/list\.xml$", fixture_bytes("easycruit_list.xml"))
    router.add(r"kongsberg\.easycruit\.com/export/xml/vacancy/\d+\.xml$", fixture_bytes("easycruit_vacancy.xml"))
    return router


ALL_ATS_COMPANIES = [
    {"ats": "greenhouse", "slug": "figma"},
    {"ats": "lever", "slug": "spotify"},
    {"ats": "ashby", "slug": "linear"},
    {"ats": "smartrecruiters", "slug": "BoschGroup"},
    {"ats": "recruitee", "slug": "o2h"},
    {"ats": "workable", "slug": "careers"},
    {"ats": "personio", "slug": "junglueck"},
    {"ats": "teamtailor", "slug": "career"},
    {"ats": "easycruit", "slug": "kongsberg"},
]


class FakeKV:
    """In-memory stand-in for an Apify key-value store."""

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        self.data: dict[str, Any] = dict(data or {})
        self.writes = 0

    async def get_value(self, key: str, default_value: Any = None) -> Any:
        return json.loads(json.dumps(self.data[key])) if key in self.data else default_value

    async def set_value(self, key: str, value: Any, content_type: str | None = None) -> None:
        self.writes += 1
        if value is None:
            self.data.pop(key, None)
        else:
            self.data[key] = json.loads(json.dumps(value))


class FakeSink:
    """Job sink with an optional budget (number of jobs the user's max charge allows)."""

    def __init__(self, budget: int | None = None) -> None:
        self.budget = budget
        self.items: list[dict[str, Any]] = []
        self.limit_reached = False
        self.pushed = 0

    def remaining(self) -> int | None:
        if self.budget is None:
            return None
        return max(0, self.budget - len(self.items))

    async def push(self, items: list[dict[str, Any]]) -> int:
        allowed = len(items) if self.budget is None else max(0, self.budget - len(self.items))
        batch = items[:allowed]
        self.items.extend(batch)
        self.pushed += len(batch)
        if self.budget is not None and len(self.items) >= self.budget:
            self.limit_reached = True
        return len(batch)
