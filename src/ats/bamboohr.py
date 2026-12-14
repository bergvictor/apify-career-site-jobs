"""BambooHR careers site: https://{company}.bamboohr.com/careers/list (JSON) and /careers/{id}/detail.

The list has no posting date and no description: each kept job's detail is one extra request (skipped with
descriptionFormat "none" unless a date filter needs the date). The detail's application-form fields are not read.
An unknown company is redirected to bamboohr.com instead of getting a 404.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlsplit

from ..countries import country_code_from_name, guess_country
from ..http_client import HttpError, NotFoundError
from ..models import PENDING_DATE, PENDING_LOCATION, BoardNotFoundError, JobDraft, ScrapeError, Target
from ..normalize import (
    clean_str,
    normalize_employment_type,
    parse_datetime,
    parse_salary_text,
    seniority_from_hint,
    unique,
)
from .base import AtsAdapter, FetchContext, fetch_company_name

LIST_URL = "https://{company}.bamboohr.com/careers/list"
DETAIL_URL = "https://{company}.bamboohr.com/careers/{job_id}/detail"
JOB_URL = "https://{company}.bamboohr.com/careers/{job_id}"
# BambooHR's "location type" of a job opening.
_LOCATION_TYPES = {"0": "onsite", "1": "remote", "2": "hybrid"}


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _place(location: Any, ats_location: Any) -> tuple[str | None, str | None, list[str]]:
    """(display text, ISO country, place names) from the office location or, for remote jobs, the ATS location."""
    office, remote = _dict(location), _dict(ats_location)
    office_parts = unique(clean_str(office.get(k)) for k in ("city", "state", "addressCountry"))
    remote_parts = unique(clean_str(remote.get(k)) for k in ("city", "state", "province", "country"))
    parts = office_parts or remote_parts
    text = ", ".join(parts) or None
    country = country_code_from_name(office.get("addressCountry")) or country_code_from_name(remote.get("country"))
    return text, country, unique([*office_parts, *remote_parts])


def _workplace(job: dict[str, Any]) -> str | None:
    if job.get("isRemote") is True:
        return "remote"
    return _LOCATION_TYPES.get(str(job.get("locationType")))


def parse_list(payload: Any, target: Target) -> list[JobDraft]:
    jobs = payload.get("result") if isinstance(payload, dict) else None
    if not isinstance(jobs, list):
        raise ScrapeError("unexpected BambooHR response (no 'result' list)")
    drafts: list[JobDraft] = []
    for job in jobs:
        if not isinstance(job, dict) or job.get("id") in (None, ""):
            continue
        title = clean_str(job.get("jobOpeningName"))
        if not title:
            continue
        job_id = str(job["id"])
        text, country, places = _place(job.get("location"), job.get("atsLocation"))
        pending = {PENDING_DATE}  # the date is only in the detail
        if not country and not guess_country(text):
            pending.add(PENDING_LOCATION)
        url = JOB_URL.format(company=target.slug, job_id=job_id)
        drafts.append(
            JobDraft(
                native_id=job_id,
                title=title,
                department=clean_str(job.get("departmentLabel")),
                location=text,
                locations=[text] if text else [],
                country_codes=[country] if country else [],
                location_hints=places,
                workplace_type=_workplace(job),
                employment_type=normalize_employment_type(job.get("employmentStatusLabel"), job.get("employmentType")),
                job_url=url,
                apply_url=url,
                detail_ref=DETAIL_URL.format(company=target.slug, job_id=job_id),
                pending=pending,
            )
        )
    return drafts


def apply_detail(draft: JobDraft, payload: Any, *, include_description: bool) -> None:
    """Copy date, location, level, compensation and description from a job-opening detail response."""
    result = payload.get("result") if isinstance(payload, dict) else None
    opening = result.get("jobOpening") if isinstance(result, dict) else None
    if not isinstance(opening, dict):
        raise ScrapeError("unexpected BambooHR job detail response")
    text, country, places = _place(opening.get("location"), opening.get("atsLocation"))
    if text:
        draft.location, draft.locations = text, [text]
    draft.country_codes = unique([*draft.country_codes, country])
    draft.location_hints = unique([*draft.location_hints, *places])
    draft.posted_at = parse_datetime(opening.get("datePosted")) or draft.posted_at
    draft.seniority_hint = seniority_from_hint(opening.get("minimumExperience")) or draft.seniority_hint
    draft.workplace_type = _workplace(opening) or draft.workplace_type
    draft.employment_type = (
        normalize_employment_type(opening.get("employmentStatusLabel"), opening.get("employmentType")) or draft.employment_type
    )
    salary_country = (draft.country_codes or [None])[0] or guess_country(draft.location)
    draft.salary = parse_salary_text(opening.get("compensation"), salary_country) or draft.salary
    draft.job_url = clean_str(opening.get("jobOpeningShareUrl")) or draft.job_url
    if include_description:
        draft.description_html = opening.get("description") or None
    draft.pending.clear()


class BambooHRAdapter(AtsAdapter):
    name = "bamboohr"
    needs_detail = True

    def board_url(self, target: Target) -> str:
        return f"https://{target.slug}.bamboohr.com/careers"

    async def iter_pages(self, target: Target, ctx: FetchContext) -> AsyncIterator[list[JobDraft]]:
        not_found = BoardNotFoundError(
            f"BambooHR careers site '{target.slug}' not found - use the name from <name>.bamboohr.com/careers"
        )
        try:
            response = await ctx.http.get(LIST_URL.format(company=target.slug), accept="application/json")
        except NotFoundError as exc:
            raise not_found from exc
        final = urlsplit(response.url)
        if (final.hostname or "").lower() != f"{target.slug}.bamboohr.com".lower() or not final.path.startswith("/careers"):
            raise not_found  # unknown companies are redirected to the vendor's website or a login page
        try:
            payload = response.json()
        except ValueError as exc:
            raise HttpError(response.url, response.status, "response is not valid JSON") from exc
        drafts = parse_list(payload, target)
        if drafts and not target.name:
            name = await fetch_company_name(ctx, self.board_url(target), site_name_first=True)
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
