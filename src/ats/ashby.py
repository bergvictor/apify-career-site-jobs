"""Ashby public posting API: https://api.ashbyhq.com/posting-api/job-board/{name}?includeCompensation=true."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

from ..countries import country_code_from_name
from ..http_client import NotFoundError
from ..models import BoardNotFoundError, JobDraft, ScrapeError, Target
from ..normalize import (
    clean_str,
    make_salary,
    normalize_employment_type,
    normalize_workplace,
    parse_datetime,
    unique,
)
from .base import AtsAdapter, FetchContext, fetch_company_name

API_URL = "https://api.ashbyhq.com/posting-api/job-board/{name}"


def _address_country(address: Any) -> str | None:
    if not isinstance(address, dict):
        return None
    postal = address.get("postalAddress") or {}
    return country_code_from_name(postal.get("addressCountry")) if isinstance(postal, dict) else None


def _address_places(address: Any) -> list[str]:
    if not isinstance(address, dict) or not isinstance(address.get("postalAddress"), dict):
        return []
    postal = address["postalAddress"]
    return [p for p in (clean_str(postal.get(k)) for k in ("addressLocality", "addressRegion", "addressCountry")) if p]


def _salary(compensation: Any) -> dict[str, Any] | None:
    if not isinstance(compensation, dict):
        return None
    components = list(compensation.get("summaryComponents") or [])
    if not components:
        for tier in compensation.get("compensationTiers") or []:
            if isinstance(tier, dict):
                components.extend(tier.get("components") or [])
    for component in components:
        if isinstance(component, dict) and component.get("compensationType") == "Salary":
            return make_salary(
                component.get("minValue"),
                component.get("maxValue"),
                component.get("currencyCode"),
                component.get("interval"),
                compensation.get("compensationTierSummary") or compensation.get("scrapeableCompensationSalarySummary"),
            )
    return None


def parse_jobs(payload: Any, target: Target, *, include_description: bool) -> list[JobDraft]:
    jobs = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(jobs, list):
        raise ScrapeError("unexpected Ashby response (no 'jobs' list)")
    drafts: list[JobDraft] = []
    for job in jobs:
        if not isinstance(job, dict) or not job.get("id") or job.get("isListed") is False:
            continue
        title = clean_str(job.get("title"))
        if not title:
            continue
        secondary = [s for s in job.get("secondaryLocations") or [] if isinstance(s, dict)]
        primary = clean_str(job.get("location"))
        countries = unique([_address_country(job.get("address"))] + [_address_country(s.get("address")) for s in secondary])
        hints = _address_places(job.get("address"))
        for s in secondary:
            hints.extend(_address_places(s.get("address")))
        workplace = normalize_workplace(job.get("workplaceType")) or ("remote" if job.get("isRemote") is True else None)
        drafts.append(
            JobDraft(
                native_id=str(job["id"]),
                title=title,
                department=clean_str(job.get("department")),
                team=clean_str(job.get("team")),
                location=primary,
                locations=unique([primary] + [clean_str(s.get("location")) for s in secondary]),
                country_codes=countries,
                location_hints=unique(hints),
                workplace_type=workplace,
                employment_type=normalize_employment_type(job.get("employmentType")),
                posted_at=parse_datetime(job.get("publishedAt")),
                updated_at=parse_datetime(job.get("updatedAt")),
                job_url=clean_str(job.get("jobUrl")),
                apply_url=clean_str(job.get("applyUrl")),
                description_html=job.get("descriptionHtml") if include_description else None,
                salary=_salary(job.get("compensation")),
            )
        )
    return drafts


class AshbyAdapter(AtsAdapter):
    name = "ashby"

    def board_url(self, target: Target) -> str:
        return f"https://jobs.ashbyhq.com/{quote(target.slug, safe='')}"

    async def iter_pages(self, target: Target, ctx: FetchContext) -> AsyncIterator[list[JobDraft]]:
        try:
            payload = await ctx.http.get_json(
                API_URL.format(name=quote(target.slug, safe="")), params={"includeCompensation": "true"}
            )
        except NotFoundError as exc:
            raise BoardNotFoundError(f"Ashby job board '{target.slug}' not found (HTTP 404) - check the board name") from exc
        drafts = parse_jobs(payload, target, include_description=ctx.want_description)
        if drafts and not target.name:  # the API has no company name; the board page title has it
            name = await fetch_company_name(ctx, self.board_url(target))
            for draft in drafts:
                draft.company_name = name
        yield drafts
