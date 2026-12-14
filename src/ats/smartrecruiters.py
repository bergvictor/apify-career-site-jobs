"""SmartRecruiters Posting API: https://api.smartrecruiters.com/v1/companies/{id}/postings (paginated).

The listing has no description; with a description format other than "none" each kept job is fetched
from /postings/{postingId}. The posting's ``creator`` (recruiter name/avatar) is never read.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

from ..countries import country_code_from_name, country_name
from ..http_client import NotFoundError
from ..models import JobDraft, ScrapeError, Target
from ..normalize import (
    clean_str,
    normalize_employment_type,
    parse_datetime,
    seniority_from_hint,
    unique,
)
from .base import AtsAdapter, FetchContext

API_URL = "https://api.smartrecruiters.com/v1/companies/{company}/postings"
PAGE_SIZE = 100
MAX_POSTINGS = 20_000
_SECTIONS = ("companyDescription", "jobDescription", "qualifications", "additionalInformation")


def _label(value: Any) -> str | None:
    return clean_str(value.get("label")) if isinstance(value, dict) else None


def parse_listing(content: Any, target: Target) -> list[JobDraft]:
    if not isinstance(content, list):
        raise ScrapeError("unexpected SmartRecruiters response (no 'content' list)")
    drafts: list[JobDraft] = []
    for item in content:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        title = clean_str(item.get("name"))
        if not title:
            continue
        company = item.get("company") if isinstance(item.get("company"), dict) else {}
        identifier = clean_str(company.get("identifier")) or target.slug
        location = item.get("location") if isinstance(item.get("location"), dict) else {}
        code = country_code_from_name(location.get("country"))
        full = clean_str(location.get("fullLocation")) or ", ".join(
            p for p in (clean_str(location.get("city")), clean_str(location.get("region")), country_name(code)) if p
        )
        if location.get("remote") is True:
            workplace = "remote"
        elif location.get("hybrid") is True:
            workplace = "hybrid"
        elif location.get("remote") is False:
            workplace = "onsite"
        else:
            workplace = None
        employment = item.get("typeOfEmployment") if isinstance(item.get("typeOfEmployment"), dict) else {}
        experience = item.get("experienceLevel") if isinstance(item.get("experienceLevel"), dict) else {}
        job_url = f"https://jobs.smartrecruiters.com/{quote(identifier, safe='')}/{quote(str(item['id']), safe='')}"
        drafts.append(
            JobDraft(
                native_id=str(item["id"]),
                title=title,
                company_name=clean_str(company.get("name")),
                department=_label(item.get("department")) or _label(item.get("function")),
                location=full or None,
                locations=[full] if full else [],
                country_codes=[code] if code else [],
                location_hints=unique([clean_str(location.get("city")), clean_str(location.get("region"))]),
                workplace_type=workplace,
                employment_type=normalize_employment_type(employment.get("label"), employment.get("id")),
                seniority_hint=seniority_from_hint(experience.get("id") or experience.get("label")),
                posted_at=parse_datetime(item.get("releasedDate")),
                job_url=job_url,
                apply_url=job_url,
                detail_ref=item.get("ref") or f"{API_URL.format(company=quote(target.slug, safe=''))}/{item['id']}",
            )
        )
    return drafts


def apply_detail(draft: JobDraft, detail: Any) -> None:
    """Copy description and canonical URLs from a posting-detail response (nothing personal)."""
    if not isinstance(detail, dict):
        return
    sections = ((detail.get("jobAd") or {}).get("sections") or {}) if isinstance(detail.get("jobAd"), dict) else {}
    parts: list[str] = []
    for key in _SECTIONS:
        section = sections.get(key) if isinstance(sections, dict) else None
        if not isinstance(section, dict) or not section.get("text"):
            continue
        heading = clean_str(section.get("title"))
        if heading:
            parts.append(f"<h3>{heading}</h3>")
        parts.append(str(section["text"]))
    if parts:
        draft.description_html = "".join(parts)
    draft.job_url = clean_str(detail.get("postingUrl")) or draft.job_url
    draft.apply_url = clean_str(detail.get("applyUrl")) or draft.job_url


class SmartRecruitersAdapter(AtsAdapter):
    name = "smartrecruiters"
    paginated = True
    needs_detail = True

    def board_url(self, target: Target) -> str:
        return f"https://careers.smartrecruiters.com/{quote(target.slug, safe='')}"

    async def iter_pages(self, target: Target, ctx: FetchContext) -> AsyncIterator[list[JobDraft]]:
        url = API_URL.format(company=quote(target.slug, safe=""))
        offset = 0
        while offset < MAX_POSTINGS:
            payload = await ctx.http.get_json(url, params={"limit": PAGE_SIZE, "offset": offset})
            if not isinstance(payload, dict):
                raise ScrapeError("unexpected SmartRecruiters response")
            content = payload.get("content") or []
            total = payload.get("totalFound") if isinstance(payload.get("totalFound"), int) else 0
            if offset == 0 and total == 0:
                ctx.log.warning(
                    f"smartrecruiters/{target.slug}: 0 postings - the company has no open jobs or the company id is wrong "
                    "(ids are case-sensitive, e.g. 'BoschGroup')"
                )
            yield parse_listing(content, target)
            offset += len(content)
            if not content or offset >= total:
                break

    async def enrich(self, draft: JobDraft, target: Target, ctx: FetchContext) -> None:
        if not draft.detail_ref:
            return
        try:
            detail = await ctx.http.get_json(str(draft.detail_ref))
        except NotFoundError:
            return  # unpublished between listing and detail request
        apply_detail(draft, detail)
