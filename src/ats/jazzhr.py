"""JazzHR careers site: https://{company}.applytojob.com/apply (job list) and each job's page.

JazzHR has no public JSON API without a customer API key. Its careers sites all use the same server-rendered
job list (title, location, department). Some job pages carry schema.org JobPosting data (date, employment
type, location, salary, description); most (2026-10-12: storyteller, snapsheet) carry only Organization data,
and then the description is the page's own <div id="job-description">. Either is read with one request per kept
job (skipped with descriptionFormat "none" unless a date filter needs the date). An unknown company is redirected
to jazzhr.com.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urljoin, urlsplit

from ..countries import country_code_from_name, guess_country
from ..http_client import NotFoundError
from ..models import PENDING_DATE, PENDING_LOCATION, BoardNotFoundError, JobDraft, ScrapeError, Target
from ..normalize import (
    clean_str,
    normalize_employment_type,
    parse_datetime,
    seniority_from_hint,
    unique,
)
from .base import AtsAdapter, FetchContext, find_json_ld, json_ld_salary

LIST_URL = "https://{company}.applytojob.com/apply"
PAGE_MAX_BYTES = 8 * 1024 * 1024
_JOB_LINK = re.compile(
    r"<a\s[^>]*?href=[\x22\x27](?P<href>(?:https?://[a-z0-9-]+\.applytojob\.com)?/apply/(?P<code>[A-Za-z0-9]{8,16})/[^\x22\x27#?/\s]+)[\x22\x27][^>]*>(?P<title>.*?)</a\s*>",
    re.IGNORECASE | re.DOTALL,
)
_ICON_TEXT = r"<i\s[^>]*class=[\x22\x27][^\x22\x27]*\bfa-{icon}\b[^\x22\x27]*[\x22\x27][^>]*>\s*</i>\s*([^<]+)<"
_LOCATION = re.compile(_ICON_TEXT.format(icon="map-marker"), re.IGNORECASE)
_DEPARTMENT = re.compile(_ICON_TEXT.format(icon="sitemap"), re.IGNORECASE)
_TAGS = re.compile(r"<[^>]+>")
_DESCRIPTION_OPEN = re.compile(r"<div\b[^>]*\bid=[\x22\x27]job-description[\x22\x27][^>]*>", re.IGNORECASE)
_DIV_TAG = re.compile(r"<(/?)div\b[^>]*>", re.IGNORECASE)


def description_block(page_html: str) -> str | None:
    """Inner HTML of the job page's <div id="job-description">, nested divs included."""
    opening = _DESCRIPTION_OPEN.search(page_html)
    if not opening:
        return None
    depth = 1
    for tag in _DIV_TAG.finditer(page_html, opening.end()):
        depth += -1 if tag.group(1) else 1
        if depth == 0:
            return page_html[opening.end() : tag.start()].strip() or None
    return None


def parse_job_list(page_html: str, target: Target) -> list[JobDraft]:
    if "applytojob" not in page_html and "jazz" not in page_html.lower():
        raise ScrapeError("unexpected JazzHR careers page")
    organization = find_json_ld(page_html, "Organization")
    company = clean_str(organization.get("name")) if organization else None
    base = LIST_URL.format(company=target.slug)
    matches = list(_JOB_LINK.finditer(page_html))
    drafts: list[JobDraft] = []
    seen: set[str] = set()
    for index, match in enumerate(matches):
        code = match.group("code")
        title = clean_str(_TAGS.sub(" ", match.group("title")))
        if code in seen or not title:
            continue
        seen.add(code)
        # Location and department follow the link, before the next job's link.
        end = matches[index + 1].start() if index + 1 < len(matches) else len(page_html)
        block = page_html[match.end() : min(end, match.end() + 4000)]
        location_match, department_match = _LOCATION.search(block), _DEPARTMENT.search(block)
        location = clean_str(location_match.group(1)) if location_match else None
        url = urljoin(base + "/", match.group("href"))
        pending = {PENDING_DATE}
        if not guess_country(location):
            pending.add(PENDING_LOCATION)
        drafts.append(
            JobDraft(
                native_id=code,
                title=title,
                company_name=company,
                department=clean_str(department_match.group(1)) if department_match else None,
                location=location,
                locations=[location] if location else [],
                job_url=url,
                apply_url=url,
                detail_ref=url,
                pending=pending,
            )
        )
    return drafts


def _address_text(address: dict[str, Any]) -> tuple[str | None, str | None]:
    parts = unique(clean_str(address.get(k)) for k in ("addressLocality", "addressRegion", "addressCountry"))
    return ", ".join(parts) or None, country_code_from_name(address.get("addressCountry"))


def apply_job_page(draft: JobDraft, page_html: str, *, include_description: bool) -> None:
    """Copy the job page's schema.org JobPosting data (no contact or hiring-team data is read)."""
    posting = find_json_ld(page_html, "JobPosting")
    if posting is None:
        # Only Organization data on the page: the description is the page's own block; title, location and
        # department already came from the job list. No date is published on these pages.
        block = description_block(page_html)
        if block is None:
            raise ScrapeError("no JobPosting data and no job description on the JazzHR job page")
        if include_description:
            draft.description_html = block
        draft.pending.clear()
        return
    places = posting.get("jobLocation") if isinstance(posting.get("jobLocation"), list) else [posting.get("jobLocation")]
    texts: list[str | None] = []
    for place in places:
        address = place.get("address") if isinstance(place, dict) and isinstance(place.get("address"), dict) else {}
        text, code = _address_text(address)
        texts.append(text)
        draft.country_codes = unique([*draft.country_codes, code])
    if not draft.location and texts and texts[0]:
        draft.location = texts[0]
    draft.location_hints = unique([*draft.location_hints, *texts])
    draft.posted_at = parse_datetime(posting.get("datePosted")) or draft.posted_at
    employment = posting.get("employmentType")
    employment = " ".join(employment) if isinstance(employment, list) else employment
    draft.employment_type = normalize_employment_type(employment) or draft.employment_type
    draft.seniority_hint = seniority_from_hint(posting.get("experienceRequirements")) or draft.seniority_hint
    draft.salary = json_ld_salary(posting.get("baseSalary")) or draft.salary
    organization = posting.get("hiringOrganization") if isinstance(posting.get("hiringOrganization"), dict) else {}
    draft.company_name = draft.company_name or clean_str(organization.get("name"))
    if include_description:
        draft.description_html = posting.get("description") or None
    draft.pending.clear()


class JazzHRAdapter(AtsAdapter):
    name = "jazzhr"
    needs_detail = True
    # Job pages are full HTML pages (~110 KB each): fetch at most two at a time to stay polite.
    detail_concurrency = 2

    def board_url(self, target: Target) -> str:
        return LIST_URL.format(company=target.slug)

    async def iter_pages(self, target: Target, ctx: FetchContext) -> AsyncIterator[list[JobDraft]]:
        not_found = BoardNotFoundError(
            f"JazzHR careers site '{target.slug}' not found - use the name from <name>.applytojob.com"
        )
        try:
            response = await ctx.http.get(self.board_url(target), accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.5")
        except NotFoundError as exc:
            raise not_found from exc
        if (urlsplit(response.url).hostname or "").lower() != f"{target.slug}.applytojob.com".lower():
            raise not_found  # unknown companies are redirected to jazzhr.com
        yield parse_job_list(response.text, target)

    async def enrich(self, draft: JobDraft, target: Target, ctx: FetchContext) -> None:
        if not draft.detail_ref:
            return
        try:
            response = await ctx.http.get(
                str(draft.detail_ref), accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.5", max_bytes=PAGE_MAX_BYTES, truncate=True
            )
        except NotFoundError:
            return
        apply_job_page(draft, response.text, include_description=ctx.want_description)
