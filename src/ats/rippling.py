"""Rippling ATS job board API: https://api.rippling.com/platform/api/ats/v1/board/{board}/jobs (+ /jobs/{uuid}).

The list repeats a job once per work location and has no date or description; each kept job's detail is one
extra request (skipped with descriptionFormat "none" unless a date filter needs the date). Application questions
in the detail are not read.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

from ..countries import guess_country
from ..http_client import NotFoundError
from ..models import PENDING_DATE, PENDING_LOCATION, BoardNotFoundError, JobDraft, ScrapeError, Target
from ..normalize import (
    clean_str,
    make_salary,
    normalize_employment_type,
    parse_datetime,
    unique,
)
from .base import AtsAdapter, FetchContext

API_URL = "https://api.rippling.com/platform/api/ats/v1/board/{board}/jobs"
BOARD_URL = "https://ats.rippling.com/{board}/jobs"
_US_STATE_CODES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME",
    "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA",
    "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY", "DC",
}


def _location_label(value: Any) -> str | None:
    """Rippling names US state work locations by their code ('AR'); say so, or 'AR' would read as Argentina."""
    label = clean_str(value)
    if label and re.fullmatch(r"[A-Z]{2}", label) and label in _US_STATE_CODES:
        return f"{label}, US"
    return label


def _pending(locations: list[str]) -> set[str]:
    pending = {PENDING_DATE}
    if not any(guess_country(place) for place in locations):
        pending.add(PENDING_LOCATION)
    return pending


def parse_jobs(payload: Any, target: Target) -> list[JobDraft]:
    if not isinstance(payload, list):
        raise ScrapeError("unexpected Rippling response (expected a list of jobs)")
    drafts: dict[str, JobDraft] = {}
    for job in payload:
        if not isinstance(job, dict) or not job.get("uuid"):
            continue
        uuid = str(job["uuid"])
        work_location = job.get("workLocation") if isinstance(job.get("workLocation"), dict) else {}
        label = _location_label(work_location.get("label") or work_location.get("id"))
        if uuid in drafts:  # the same job listed again for another work location
            draft = drafts[uuid]
            draft.locations = unique([*draft.locations, label])
            draft.pending = _pending(draft.locations)
            continue
        title = clean_str(job.get("name"))
        if not title:
            continue
        department = job.get("department") if isinstance(job.get("department"), dict) else {}
        url = clean_str(job.get("url")) or f"{BOARD_URL.format(board=quote(target.slug, safe=''))}/{quote(uuid, safe='')}"
        locations = [label] if label else []
        drafts[uuid] = JobDraft(
            native_id=uuid,
            title=title,
            department=clean_str(department.get("label") or department.get("id")),
            location=label,
            locations=locations,
            job_url=url,
            apply_url=url,
            detail_ref=f"{API_URL.format(board=quote(target.slug, safe=''))}/{quote(uuid, safe='')}",
            pending=_pending(locations),
        )
    return list(drafts.values())


def _salary(ranges: Any) -> dict[str, Any] | None:
    usable = [r for r in ranges if isinstance(r, dict) and (r.get("rangeStart") or r.get("rangeEnd"))] if isinstance(ranges, list) else []
    if not usable:
        return None
    currency = usable[0].get("currency")
    same = [r for r in usable if r.get("currency") == currency]
    lows = [r["rangeStart"] for r in same if isinstance(r.get("rangeStart"), (int, float))]
    highs = [r["rangeEnd"] for r in same if isinstance(r.get("rangeEnd"), (int, float))]
    return make_salary(min(lows) if lows else None, max(highs) if highs else None, currency, usable[0].get("frequency"))


def apply_detail(draft: JobDraft, payload: Any, *, include_description: bool) -> None:
    """Copy date, locations, employment type, pay range, company name and description from a job detail."""
    if not isinstance(payload, dict) or not payload.get("uuid"):
        raise ScrapeError("unexpected Rippling job detail response")
    labels = [_location_label(x) for x in payload.get("workLocations") or [] if isinstance(x, str)]
    locations = unique([*labels, *draft.locations])
    if locations:
        draft.location, draft.locations = locations[0], locations
    draft.posted_at = parse_datetime(payload.get("createdOn")) or draft.posted_at
    employment = payload.get("employmentType") if isinstance(payload.get("employmentType"), dict) else {}
    draft.employment_type = normalize_employment_type(employment.get("label"), employment.get("id")) or draft.employment_type
    draft.salary = _salary(payload.get("payRangeDetails")) or draft.salary
    draft.company_name = clean_str(payload.get("companyName")) or draft.company_name
    department = payload.get("department") if isinstance(payload.get("department"), dict) else {}
    draft.department = clean_str(department.get("name")) or draft.department
    draft.job_url = clean_str(payload.get("url")) or draft.job_url
    if include_description:
        sections = payload.get("description")
        if isinstance(sections, dict):
            draft.description_html = "".join(str(v) for v in sections.values() if isinstance(v, str) and v.strip()) or None
        elif isinstance(sections, str):
            draft.description_html = sections or None
    draft.pending.clear()


class RipplingAdapter(AtsAdapter):
    name = "rippling"
    needs_detail = True

    def board_url(self, target: Target) -> str:
        return BOARD_URL.format(board=quote(target.slug, safe=""))

    async def iter_pages(self, target: Target, ctx: FetchContext) -> AsyncIterator[list[JobDraft]]:
        try:
            payload = await ctx.http.get_json(API_URL.format(board=quote(target.slug, safe="")))
        except NotFoundError as exc:
            raise BoardNotFoundError(f"Rippling job board '{target.slug}' not found (HTTP 404) - use the name from ats.rippling.com/<name>/jobs") from exc
        drafts = parse_jobs(payload, target)
        if drafts and not target.name:  # the list has no company name; one job's detail has it
            try:
                detail = await ctx.http.get_json(str(drafts[0].detail_ref))
                name = clean_str(detail.get("companyName")) if isinstance(detail, dict) else None
            except Exception:  # noqa: BLE001 - the name is a nice-to-have
                name = None
            for draft in drafts:
                draft.company_name = name
        yield drafts

    async def enrich(self, draft: JobDraft, target: Target, ctx: FetchContext) -> None:
        if not draft.detail_ref:
            return
        try:
            payload = await ctx.http.get_json(str(draft.detail_ref))
        except NotFoundError:
            return
        apply_detail(draft, payload, include_description=ctx.want_description)
