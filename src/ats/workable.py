"""Workable public widget API: https://apply.workable.com/api/v1/widget/accounts/{subdomain}?details=true.

With ``details=true`` each job's ``description`` already holds the description, requirements and
benefits, so one request per company is enough.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

from ..countries import country_code_from_name
from ..http_client import NotFoundError
from ..models import BoardNotFoundError, JobDraft, ScrapeError, Target
from ..normalize import (
    clean_str,
    normalize_employment_type,
    parse_datetime,
    seniority_from_hint,
    unique,
)
from .base import AtsAdapter, FetchContext

API_URL = "https://apply.workable.com/api/v1/widget/accounts/{account}"


def _place(*values: Any) -> str | None:
    return ", ".join(unique(clean_str(v) for v in values)) or None


def parse_widget(payload: Any, target: Target, *, include_description: bool) -> list[JobDraft]:
    jobs = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(jobs, list):
        raise ScrapeError("unexpected Workable response (no 'jobs' list)")
    company = clean_str(payload.get("name"))
    drafts: list[JobDraft] = []
    for job in jobs:
        if not isinstance(job, dict) or not job.get("shortcode"):
            continue
        title = clean_str(job.get("title"))
        if not title:
            continue
        locations = [loc for loc in job.get("locations") or [] if isinstance(loc, dict) and not loc.get("hidden")]
        places = unique(_place(loc.get("city"), loc.get("region"), loc.get("country")) for loc in locations)
        primary = _place(job.get("city"), job.get("state"), job.get("country")) or (places[0] if places else None)
        countries = unique(
            [country_code_from_name(loc.get("countryCode")) for loc in locations] + [country_code_from_name(job.get("country"))]
        )
        url = clean_str(job.get("url")) or clean_str(job.get("shortlink"))
        drafts.append(
            JobDraft(
                native_id=str(job["shortcode"]),
                title=title,
                company_name=company,
                department=clean_str(job.get("department")),
                location=primary,
                locations=places or ([primary] if primary else []),
                country_codes=countries,
                workplace_type="remote" if job.get("telecommuting") is True else None,
                employment_type=normalize_employment_type(job.get("employment_type")),
                seniority_hint=seniority_from_hint(job.get("experience")),
                posted_at=parse_datetime(job.get("published_on") or job.get("created_at")),
                job_url=url,
                apply_url=clean_str(job.get("application_url")) or url,
                description_html=job.get("description") if include_description else None,
            )
        )
    return drafts


class WorkableAdapter(AtsAdapter):
    name = "workable"

    def board_url(self, target: Target) -> str:
        return f"https://apply.workable.com/{quote(target.slug, safe='')}/"

    async def iter_pages(self, target: Target, ctx: FetchContext) -> AsyncIterator[list[JobDraft]]:
        params = {"details": "true"} if ctx.want_description else None
        try:
            payload = await ctx.http.get_json(API_URL.format(account=quote(target.slug, safe="")), params=params)
        except NotFoundError as exc:
            raise BoardNotFoundError(f"Workable account '{target.slug}' not found (HTTP 404) - use the name from apply.workable.com/<name>") from exc
        yield parse_widget(payload, target, include_description=ctx.want_description)
