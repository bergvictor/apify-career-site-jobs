"""Workday career sites through their public job-search API ("CXS"), the one the career site itself uses.

Career sites live at ``https://{tenant}.wd{N}.myworkdayjobs.com/{site}`` (or
``https://wd{N}.myworkdaysite.com/recruiting/{tenant}/{site}``). The API is
``https://{host}/wday/cxs/{tenant}/{site}``:

* listing: POST ``/jobs`` with ``{"appliedFacets": {}, "limit": 20, "offset": n, "searchText": ""}``: 20 jobs per
  request (Workday rejects more), newest first; ``total`` comes with the first page only. One search returns at
  most 2,000 jobs, so bigger boards are read further by splitting the search with the board's own filters
  (job category, location, ...) and merging the results.
* details: GET ``{externalPath}``: description, exact posting date, every location, country, remote type. One
  request per job, made only for jobs that pass the filters and only when descriptions are wanted or a filter
  needs facts the listing does not show (e.g. "3 Locations").

The listing only says "Posted 3 Days Ago"; that is turned into a date (UTC, +-1 day) and replaced by the exact
date from the details when they are loaded. Recruiter or hiring-organization data is never read.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

from ..countries import country_code_from_name, fold, guess_country
from ..http_client import HttpError, NotFoundError
from ..models import (
    PENDING_DATE,
    PENDING_LOCATION,
    PENDING_WORKPLACE,
    BoardNotFoundError,
    JobDraft,
    ScrapeError,
    Target,
)
from ..normalize import clean_str, normalize_employment_type, normalize_workplace, parse_datetime, to_iso, unique
from .base import AtsAdapter, FetchContext, fetch_company_name

PAGE_SIZE = 20  # Workday answers larger pages with HTTP 400
RESULT_CAP = 2_000  # one Workday search returns at most this many jobs
WINDOW = 3  # listing pages requested at the same time (the HTTP client also caps requests per host)
MAX_LISTING_REQUESTS = 1_000  # per company: up to ~20,000 jobs
MAX_SPLIT_DEPTH = 3

_MULTI_LOCATION = re.compile(r"^\d+\s+\w+$")  # "3 Locations" (or the same in another language)
_POSTED_DAYS = re.compile(r"(\d+)\s*(\+)?\s*(?:days?|dager|dagar|dage|tage|jours|dias|días|giorni|dni)\b", re.IGNORECASE)
_POSTED_TODAY = re.compile(r"\b(?:today|i dag|idag|heute|aujourd|hoy|oggi|dzisiaj)", re.IGNORECASE)
_POSTED_YESTERDAY = re.compile(r"\b(?:yesterday|i g\N{LATIN SMALL LETTER A WITH RING ABOVE}r|ig\N{LATIN SMALL LETTER A WITH RING ABOVE}r|gestern|hier|ayer|ieri|wczoraj)\b", re.IGNORECASE)
_LOCATION_FACET = re.compile(r"location|country|region|state|province|city|site|hierarchy|distance", re.IGNORECASE)
_NOT_FOUND_STATUSES = {404, 422}


def _host(target: Target) -> str:
    if not target.region:
        raise ScrapeError("Workday board without a career-site host - use the career-site URL as input")
    return target.region


def tenant_display_name(tenant: str) -> str:
    """Readable fallback when the career site has no usable title: 'adobe' -> 'Adobe', 'ge-healthcare' ->
    'Ge Healthcare'. A word that already has capitals keeps them."""
    words = [w for w in re.split(r"[-_]+", tenant) if w]
    return " ".join(w if any(c.isupper() for c in w) else w.capitalize() for w in words) or tenant


def _tenant_site(target: Target) -> tuple[str, str]:
    tenant, _, site = target.slug.partition("/")
    if not tenant or not site:
        raise ScrapeError(f"invalid Workday board '{target.slug}' (expected <tenant>/<site>)")
    return tenant, site


def api_url(target: Target) -> str:
    tenant, site = _tenant_site(target)
    return f"https://{_host(target)}/wday/cxs/{quote(tenant, safe='')}/{quote(site, safe='')}"


def board_url(target: Target) -> str:
    tenant, site = _tenant_site(target)
    host = _host(target)
    if host.endswith(".myworkdaysite.com"):
        return f"https://{host}/recruiting/{quote(tenant, safe='')}/{quote(site, safe='')}"
    return f"https://{host}/{quote(site, safe='')}"


def parse_posted_on(text: Any, now: datetime) -> tuple[str | None, int | None]:
    """'Posted 3 Days Ago' -> (date 3 days before ``now``, None); 'Posted 30+ Days Ago' -> (None, 31)."""
    value = clean_str(text)
    if not value:
        return None, None
    if _POSTED_TODAY.search(value):
        days = 0
    elif _POSTED_YESTERDAY.search(value):
        days = 1
    else:
        match = _POSTED_DAYS.search(value)
        if not match:
            return None, None
        days = int(match.group(1))
        if match.group(2):  # "30+ days": the exact date is only in the details
            return None, days + 1
    day = (now.astimezone(UTC) - timedelta(days=days)).date()
    return to_iso(datetime(day.year, day.month, day.day, tzinfo=UTC)), None


def native_job_id(external_path: str, bullet_fields: Any) -> str:
    """The requisition id plus Workday's posting suffix ('JR2024972-1'), else the last URL segment."""
    segment = external_path.rstrip("/").rsplit("/", 1)[-1]
    for bullet in bullet_fields if isinstance(bullet_fields, list) else []:
        req_id = clean_str(bullet)
        if req_id and re.fullmatch(r"[\w.-]{2,60}", req_id):
            match = re.search(r"_(" + re.escape(req_id) + r"(?:-\d+)?)$", segment)
            if match:
                return match.group(1)
    return segment


def _path_location(external_path: str) -> str | None:
    """Primary location from '/job/US-CA-Santa-Clara/Title_JR1', as text ('US CA Santa Clara'), for matching only."""
    parts = [p for p in external_path.split("/") if p]
    if len(parts) < 3 or parts[0] != "job":
        return None
    text = parts[1].replace("---", " - ").replace("-", " ")
    return clean_str(text)


def workplace_from_remote_type(raw: Any) -> str | None:
    """Workday 'remoteType' values: 'Remote', 'Hybrid', 'Flex', 'Office - Flexible', 'Onsite', 'On-site', ..."""
    explicit = normalize_workplace(raw)
    if explicit:
        return explicit
    text = fold(str(raw or ""))
    if re.search(r"\bflex", text):
        return "hybrid"
    if re.search(r"\b(on ?site|in ?office|office)\b", text.replace("-", " ")):
        return "onsite"
    return None


def parse_postings(payload: Any, target: Target, now: datetime) -> list[JobDraft]:
    postings = payload.get("jobPostings") if isinstance(payload, dict) else None
    if not isinstance(postings, list):
        raise ScrapeError("unexpected Workday response (no 'jobPostings' list)")
    base = board_url(target)
    drafts: list[JobDraft] = []
    for item in postings:
        if not isinstance(item, dict):
            continue
        title = clean_str(item.get("title"))
        path = clean_str(item.get("externalPath"))
        if not title or not path or not path.startswith("/"):
            continue
        pending: set[str] = set()
        text = clean_str(item.get("locationsText"))
        hints: list[str] = []
        location = None
        if text and not _MULTI_LOCATION.match(text):
            location = text
            if not guess_country(text):
                pending.add(PENDING_LOCATION)  # e.g. 'USA.VA.Reston': the country is in the details
        else:
            pending.add(PENDING_LOCATION)  # '3 Locations': the details list them
            primary = _path_location(path)
            if primary:
                hints.append(primary)
        if "remoteType" in item:
            workplace = workplace_from_remote_type(item.get("remoteType"))
        else:
            workplace = None
            pending.add(PENDING_WORKPLACE)
        posted_at, min_age = parse_posted_on(item.get("postedOn"), now)
        if posted_at is None:
            pending.add(PENDING_DATE)
        drafts.append(
            JobDraft(
                native_id=native_job_id(path, item.get("bulletFields")),
                title=title,
                location=location,
                locations=[location] if location else [],
                location_hints=hints,
                workplace_type=workplace,
                employment_type=normalize_employment_type(item.get("timeType")),
                posted_at=posted_at,
                min_age_days=min_age,
                job_url=f"{base}{path}",
                detail_ref=path,
                pending=pending,
            )
        )
    return drafts


def apply_detail(draft: JobDraft, payload: Any, *, include_description: bool) -> None:
    """Copy the facts from a job-detail response (``jobPostingInfo``); hiring-organization data is not read."""
    info = payload.get("jobPostingInfo") if isinstance(payload, dict) else None
    if not isinstance(info, dict):
        raise ScrapeError("unexpected Workday job detail response")
    primary = clean_str(info.get("location"))
    extra = info.get("additionalLocations") if isinstance(info.get("additionalLocations"), list) else []
    locations = unique([primary, *(clean_str(x) for x in extra)])
    if locations:
        draft.location, draft.locations = locations[0], locations
    requisition = info.get("jobRequisitionLocation") if isinstance(info.get("jobRequisitionLocation"), dict) else {}
    req_country = requisition.get("country") if isinstance(requisition.get("country"), dict) else {}
    country = info.get("country") if isinstance(info.get("country"), dict) else {}
    draft.country_codes = unique(
        [
            *draft.country_codes,
            country_code_from_name(req_country.get("alpha2Code")),
            country_code_from_name(country.get("descriptor")),
        ]
    )
    posted = parse_datetime(info.get("startDate"))
    if posted:
        draft.posted_at, draft.min_age_days = posted, None
    workplace = workplace_from_remote_type(info.get("remoteType"))
    if workplace:
        draft.workplace_type = workplace
    draft.employment_type = normalize_employment_type(info.get("timeType")) or draft.employment_type
    draft.job_url = clean_str(info.get("externalUrl")) or draft.job_url
    if draft.job_url and info.get("canApply") is not False:
        draft.apply_url = f"{draft.job_url.rstrip('/')}/apply"
    if include_description:
        draft.description_html = info.get("jobDescription") or None
    draft.pending.clear()


def _flatten_facets(facets: Any) -> list[tuple[str, list[dict[str, Any]]]]:
    """[(facetParameter, [{id, descriptor, count}])], including facets nested in groups such as locationMainGroup."""
    out: list[tuple[str, list[dict[str, Any]]]] = []
    for facet in facets if isinstance(facets, list) else []:
        if not isinstance(facet, dict):
            continue
        values = facet.get("values") if isinstance(facet.get("values"), list) else []
        nested = [v for v in values if isinstance(v, dict) and "facetParameter" in v]
        if nested:
            out.extend(_flatten_facets(nested))
            continue
        usable = [v for v in values if isinstance(v, dict) and v.get("id") and isinstance(v.get("count"), int) and v["count"] > 0]
        param = facet.get("facetParameter")
        if isinstance(param, str) and param and usable:
            out.append((param, usable))
    return out


def estimate_total(facets: Any) -> int | None:
    """Number of jobs behind a search, from the facet counts (Workday's own total stops at 2,000).

    Location facets are skipped: a job with several locations is counted once per location there.
    """
    sums = [sum(v["count"] for v in values) for param, values in _flatten_facets(facets) if not _LOCATION_FACET.search(param)]
    return max(sums) if sums else None


def choose_split(facets: Any, applied: dict[str, Any]) -> tuple[str, list[dict[str, Any]]] | None:
    """The facet to split a capped search by: covering every job, values under the cap, fewest requests."""
    estimate = estimate_total(facets)
    candidates = [
        (param, values)
        for param, values in _flatten_facets(facets)
        if param not in applied and param.lower() != "distance" and len(values) >= 2
    ]
    if not candidates:
        return None

    def cost(candidate: tuple[str, list[dict[str, Any]]]) -> tuple[bool, bool, float]:
        counts = [v["count"] for v in candidate[1]]
        covers = estimate is None or sum(counts) >= estimate
        return (not covers, max(counts) >= RESULT_CAP, sum(counts) / PAGE_SIZE + len(counts))

    return min(candidates, key=cost)


class _Reader:
    """Reads one board: listing pages in small parallel windows, de-duplicated by job path."""

    def __init__(self, target: Target, ctx: FetchContext) -> None:
        self.target = target
        self.ctx = ctx
        self.api = api_url(target)
        self.now = ctx.clock()
        self.paths: set[str] = set()
        self.ids: set[str] = set()
        self.requests = 0
        self.company: str | None = target.name

    async def search(self, facets: dict[str, Any], offset: int) -> dict[str, Any]:
        self.requests += 1
        body = {"appliedFacets": facets, "limit": PAGE_SIZE, "offset": offset, "searchText": ""}
        payload = await self.ctx.http.post_json(f"{self.api}/jobs", body)
        if not isinstance(payload, dict):
            raise ScrapeError("unexpected Workday response")
        return payload

    def fresh(self, payload: dict[str, Any]) -> list[JobDraft]:
        drafts: list[JobDraft] = []
        for draft in parse_postings(payload, self.target, self.now):
            path = str(draft.detail_ref)
            if path in self.paths:
                continue
            self.paths.add(path)
            if draft.native_id in self.ids:  # same requisition posted twice: fall back to the unique URL segment
                draft.native_id = path.rstrip("/").rsplit("/", 1)[-1]
            self.ids.add(draft.native_id)
            draft.company_name = self.company
            drafts.append(draft)
        return drafts

    def incomplete(self, reason: str) -> None:
        if self.ctx.listing_complete:
            self.ctx.log.warning(f"{self.target.label}: {reason}; some jobs may be missing")
        self.ctx.listing_complete = False

    async def pages(self, facets: dict[str, Any], total: int) -> AsyncIterator[list[JobDraft]]:
        """Pages 2.. of one search (the first page is already read), at most RESULT_CAP results."""
        offsets = list(range(PAGE_SIZE, min(total, RESULT_CAP), PAGE_SIZE))
        for start in range(0, len(offsets), WINDOW):
            window = offsets[start : start + WINDOW]
            if self.requests + len(window) > MAX_LISTING_REQUESTS:
                self.incomplete(f"stopped after {self.requests} listing requests")
                return
            results = await asyncio.gather(*(self.search(facets, o) for o in window), return_exceptions=True)
            ended = False
            for result in results:
                if isinstance(result, asyncio.CancelledError):
                    raise result
                if isinstance(result, (HttpError, ScrapeError)):
                    self.incomplete(f"a listing page could not be loaded ({result})")
                    continue
                if isinstance(result, BaseException):
                    raise result
                if not result.get("jobPostings"):
                    ended = True
                yield self.fresh(result)
            if ended:
                return

    async def split(self, applied: dict[str, Any], facets: Any, out: list[JobDraft], depth: int) -> None:
        """Read a search that hit the 2,000 cap by running it once per value of one of its facets."""
        choice = choose_split(facets, applied)
        if choice is None or depth >= MAX_SPLIT_DEPTH:
            self.incomplete("the board has more jobs than one Workday search returns")
            return
        param, values = choice
        for value in values:
            query = {**applied, param: [value["id"]]}
            if self.requests >= MAX_LISTING_REQUESTS:
                self.incomplete(f"stopped after {self.requests} listing requests")
                return
            try:
                first = await self.search(query, 0)
            except (HttpError, ScrapeError) as exc:
                self.incomplete(f"a filtered listing could not be loaded ({exc})")
                continue
            total = _total(first)
            out.extend(self.fresh(first))
            async for drafts in self.pages(query, total):
                out.extend(drafts)
            if total >= RESULT_CAP:
                await self.split(query, first.get("facets"), out, depth + 1)


def _total(payload: dict[str, Any]) -> int:
    total = payload.get("total")
    return total if isinstance(total, int) and total > 0 else len(payload.get("jobPostings") or [])


class WorkdayAdapter(AtsAdapter):
    name = "workday"
    paginated = True
    needs_detail = True

    def board_url(self, target: Target) -> str:
        return board_url(target)

    async def iter_pages(self, target: Target, ctx: FetchContext) -> AsyncIterator[list[JobDraft]]:
        reader = _Reader(target, ctx)
        try:
            first = await reader.search({}, 0)
        except HttpError as exc:
            if isinstance(exc, NotFoundError) or exc.status in _NOT_FOUND_STATUSES:
                raise BoardNotFoundError(
                    f"Workday career site '{board_url(target)}' not found (HTTP {exc.status}) - check the URL"
                ) from exc
            raise
        if first.get("jobPostings") and not reader.company:
            name = await fetch_company_name(ctx, board_url(target))
            reader.company = name or tenant_display_name(_tenant_site(target)[0])
        total = _total(first)
        yield reader.fresh(first)
        if total < RESULT_CAP or ctx.max_jobs:
            # Newest first: with a per-company limit the first pages often hold enough jobs already.
            async for drafts in reader.pages({}, total):
                yield drafts
            if total < RESULT_CAP:
                return
        # More jobs than one search returns: split the search by one of the board's own filters.
        rest: list[JobDraft] = []
        await reader.split({}, first.get("facets"), rest, 0)
        estimate = estimate_total(first.get("facets"))
        if estimate and len(reader.paths) < estimate - max(2, estimate // 50):  # counts drift a little while reading
            reader.incomplete(f"read {len(reader.paths)} of about {estimate} jobs")
        if rest:
            yield rest  # one page: these are not in date order, so the pipeline must see them all

    async def enrich(self, draft: JobDraft, target: Target, ctx: FetchContext) -> None:
        if not draft.detail_ref:
            return
        try:
            payload = await ctx.http.get_json(f"{api_url(target)}{draft.detail_ref}")
        except NotFoundError:
            return  # unpublished between listing and detail request
        apply_detail(draft, payload, include_description=ctx.want_description)
