"""Adapter interface implemented by every supported ATS."""

from __future__ import annotations

import html
import json
import logging
import re
import xml.etree.ElementTree as ET
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, ClassVar

from ..http_client import HttpClient
from ..models import JobDraft, ScrapeError, Target
from ..normalize import make_salary


@dataclass
class FetchContext:
    http: HttpClient
    want_description: bool
    log: logging.Logger
    now: datetime | None = None  # run time, for listings that only say "posted 3 days ago" (Workday)
    max_jobs: int | None = None  # maxJobsPerCompany, a hint for adapters that can stop reading early
    # Per company (the pipeline gives each company its own copy): an adapter sets this to False when it knows
    # it could not read the whole listing, so monitoring does not treat unread jobs as removed from the board.
    listing_complete: bool = True

    def clock(self) -> datetime:
        return self.now or datetime.now(UTC)


class AtsAdapter:
    """Fetch one company's postings from a public job-board endpoint and parse them into JobDrafts."""

    name: ClassVar[str]
    paginated: ClassVar[bool] = False  # listing arrives in pages, newest first (lets the pipeline stop early)
    needs_detail: ClassVar[bool] = False  # the full description needs one extra request per job
    # Pacing for per-job detail requests. 0 / 0.0 = no extra pacing (the HTTP client's per-host cap applies).
    # HTML career sites that drop bursts of parallel requests (JazzHR) set e.g. 1 and 0.4 s.
    detail_concurrency: ClassVar[int] = 0
    detail_delay_s: ClassVar[float] = 0.0

    def board_url(self, target: Target) -> str:
        raise NotImplementedError

    def iter_pages(self, target: Target, ctx: FetchContext) -> AsyncIterator[list[JobDraft]]:
        raise NotImplementedError

    async def enrich(self, draft: JobDraft, target: Target, ctx: FetchContext) -> None:
        """Fetch per-job details (only adapters with ``needs_detail``)."""
        return None


def parse_xml(content: bytes | str, what: str) -> ET.Element:
    """Parse XML and drop namespaces so callers can use plain tag names."""
    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise ScrapeError(f"{what} is not valid XML ({exc})") from exc
    for element in root.iter():
        if isinstance(element.tag, str) and "}" in element.tag:
            element.tag = element.tag.split("}", 1)[1]
    return root


def child_text(element: ET.Element | None, path: str) -> str | None:
    if element is None:
        return None
    found = element.find(path)
    if found is None or found.text is None:
        return None
    text = found.text.strip()
    return text or None


_OG_TITLE = re.compile(r"<meta[^>]+property=[\x22\x27]og:(?:site_name|title)[\x22\x27][^>]*content=[\x22\x27]([^\x22\x27]{1,200})", re.IGNORECASE)
_OG_TITLE_REVERSED = re.compile(r"<meta[^>]+content=[\x22\x27]([^\x22\x27]{1,200})[\x22\x27][^>]*property=[\x22\x27]og:(?:site_name|title)", re.IGNORECASE)
_OG_SITE_NAME = re.compile(r"<meta[^>]+property=[\x22\x27]og:site_name[\x22\x27][^>]*content=[\x22\x27]([^\x22\x27]{1,200})", re.IGNORECASE)
_TITLE = re.compile(r"<title[^>]*>([^<]{1,200})</title>", re.IGNORECASE)
_NAME_NOISE = [
    re.compile(r"^\s*(?:jobs?|careers?|karriere|stillinger|lediga jobb)\s+(?:at|bei|hos|p\N{LATIN SMALL LETTER A WITH RING ABOVE}|chez|en|bij)\s+", re.IGNORECASE),
    re.compile(r"\s*[-|\N{EN DASH}\N{EM DASH}:]\s*(?:jobs?|careers?|karriere|open positions|job openings|vacancies)\b.*$", re.IGNORECASE),
    re.compile(r"\s+(?:jobs?|careers?)\s*$", re.IGNORECASE),
]
_GENERIC_NAMES = ("jobs", "careers", "job board", "home", "current openings", "open positions", "job openings")


async def fetch_company_name(ctx: FetchContext, page_url: str, *, site_name_first: bool = False) -> str | None:
    """Read the company name from a public board page's <head> (og:title / <title>), downloading at most 64 KB.

    ``site_name_first`` prefers ``og:site_name`` (BambooHR's og:title is just "Current Openings").
    """
    try:
        response = await ctx.http.get(page_url, accept="text/html,*/*;q=0.5", max_bytes=64 * 1024, truncate=True)
    except Exception:  # noqa: BLE001 - the name is a nice-to-have; fall back to the board slug
        return None
    head = response.text
    patterns = (_OG_SITE_NAME, _OG_TITLE, _OG_TITLE_REVERSED, _TITLE) if site_name_first else (_OG_TITLE, _OG_TITLE_REVERSED, _TITLE)
    for pattern in patterns:
        match = pattern.search(head)
        if not match:
            continue
        name = html.unescape(match.group(1)).strip()
        for noise in _NAME_NOISE:
            name = noise.sub("", name).strip()
        if name and len(name) <= 80 and name.lower() not in _GENERIC_NAMES:
            return name
    return None


_DIV_TAG = re.compile(r"<(/?)div\b[^>]*>", re.IGNORECASE)


def div_inner_html(page_html: str | None, opening: re.Pattern[str]) -> str | None:
    """Inner HTML of the first <div> whose opening tag matches ``opening`` (nested divs included), or None."""
    match = opening.search(page_html or "")
    if not match or page_html is None:
        return None
    depth = 1
    for tag in _DIV_TAG.finditer(page_html, match.end()):
        depth += -1 if tag.group(1) else 1
        if depth == 0:
            return page_html[match.end() : tag.start()].strip() or None
    return None


_LD_JSON = re.compile(r"<script[^>]*type=[\x22\x27]application/ld\+json[\x22\x27][^>]*>(.*?)</script\s*>", re.IGNORECASE | re.DOTALL)


def _ld_objects(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [item for entry in value for item in _ld_objects(entry)]
    if not isinstance(value, dict):
        return []
    return [value, *_ld_objects(value.get("@graph"))]


def find_json_ld(page_html: str, type_name: str) -> dict[str, Any] | None:
    """The first schema.org object of ``type_name`` (e.g. 'JobPosting') in a page's JSON-LD blocks."""
    for match in _LD_JSON.finditer(page_html or ""):
        try:
            data = json.loads(match.group(1).strip())
        except ValueError:
            continue
        for obj in _ld_objects(data):
            kind = obj.get("@type")
            if kind == type_name or (isinstance(kind, list) and type_name in kind):
                return obj
    return None


def json_ld_salary(base_salary: Any) -> dict[str, Any] | None:
    """schema.org baseSalary (MonetaryAmount with a QuantitativeValue) as our salary object."""
    if not isinstance(base_salary, dict):
        return None
    value = base_salary.get("value")
    if not isinstance(value, dict):
        return make_salary(value, value, base_salary.get("currency"), base_salary.get("unitText"))
    low = value.get("minValue", value.get("value"))
    high = value.get("maxValue", value.get("value"))
    return make_salary(low, high, base_salary.get("currency"), value.get("unitText") or base_salary.get("unitText"))
