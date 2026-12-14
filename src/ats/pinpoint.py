"""Pinpoint careers site feed: https://{company}.pinpointhq.com/postings.json (or the company's own career domain).

The feed has the descriptions, compensation and workplace type, but no posting date: the date comes from the job
page's schema.org JobPosting data, one request per job (skipped with descriptionFormat "none" unless a date
filter needs it). The feed's ``reporting_to`` field (a manager's name) is never read.
"""

from __future__ import annotations

import html
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urljoin

from ..countries import country_code_from_name, guess_country
from ..http_client import NotFoundError
from ..models import PENDING_DATE, PENDING_LOCATION, BoardNotFoundError, JobDraft, ScrapeError, Target
from ..normalize import (
    clean_str,
    make_salary,
    normalize_employment_type,
    normalize_workplace,
    parse_datetime,
    unique,
)
from .base import AtsAdapter, FetchContext, fetch_company_name, find_json_ld

# Job-ad sections in display order: (content key, heading key).
_SECTIONS = (
    ("description", None),
    ("key_responsibilities", "key_responsibilities_header"),
    ("skills_knowledge_expertise", "skills_knowledge_expertise_header"),
    ("benefits", "benefits_header"),
)
PAGE_MAX_BYTES = 4 * 1024 * 1024


def base_url(target: Target) -> str:
    return f"https://{target.slug}" if "." in target.slug else f"https://{target.slug}.pinpointhq.com"


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _description(posting: dict[str, Any]) -> str | None:
    parts: list[str] = []
    for key, heading_key in _SECTIONS:
        content = posting.get(key)
        if not isinstance(content, str) or not content.strip():
            continue
        heading = clean_str(posting.get(heading_key)) if heading_key else None
        if heading:
            parts.append(f"<h3>{html.escape(heading)}</h3>")
        parts.append(content)
    return "".join(parts) or None


def parse_postings(payload: Any, target: Target, *, include_description: bool) -> list[JobDraft]:
    postings = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(postings, list):
        raise ScrapeError("unexpected Pinpoint response (no 'data' list)")
    base = base_url(target)
    drafts: list[JobDraft] = []
    for posting in postings:
        if not isinstance(posting, dict) or posting.get("id") in (None, ""):
            continue
        title = clean_str(posting.get("title"))
        if not title:
            continue
        location = _dict(posting.get("location"))
        city, province, name = (clean_str(location.get(k)) for k in ("city", "province", "name"))
        text = ", ".join(unique([city, province])) or name
        hints = unique([name, city, province])
        pending = {PENDING_DATE}
        if not any(guess_country(place) for place in [text, *hints]):
            pending.add(PENDING_LOCATION)
        job = _dict(posting.get("job"))
        url = clean_str(posting.get("url")) or (urljoin(base + "/", str(posting.get("path") or "")) if posting.get("path") else None)
        salary = None
        if posting.get("compensation_visible") is True:
            salary = make_salary(
                posting.get("compensation_minimum"),
                posting.get("compensation_maximum"),
                posting.get("compensation_currency"),
                posting.get("compensation_frequency"),
                posting.get("compensation"),
            )
        drafts.append(
            JobDraft(
                native_id=str(posting["id"]),
                title=title,
                department=clean_str(_dict(job.get("department")).get("name")),
                location=text,
                locations=[text] if text else [],
                location_hints=hints,
                workplace_type=normalize_workplace(posting.get("workplace_type")),
                employment_type=normalize_employment_type(posting.get("employment_type_text"), posting.get("employment_type")),
                job_url=url,
                apply_url=url,
                description_html=_description(posting) if include_description else None,
                salary=salary,
                detail_ref=url,
                pending=pending,
            )
        )
    return drafts


def apply_job_page(draft: JobDraft, page_html: str, *, include_description: bool) -> None:
    """Posting date and country from the job page's schema.org JobPosting data."""
    posting = find_json_ld(page_html, "JobPosting")
    if posting is None:
        raise ScrapeError("no JobPosting data on the Pinpoint job page")
    draft.posted_at = parse_datetime(posting.get("datePosted")) or draft.posted_at
    places = posting.get("jobLocation") if isinstance(posting.get("jobLocation"), list) else [posting.get("jobLocation")]
    codes = [country_code_from_name(_dict(_dict(place).get("address")).get("addressCountry")) for place in places]
    draft.country_codes = unique([*draft.country_codes, *codes])
    if include_description and not draft.description_html:
        draft.description_html = posting.get("description") or None
    draft.pending.clear()


class PinpointAdapter(AtsAdapter):
    name = "pinpoint"
    needs_detail = True  # for the posting date

    def board_url(self, target: Target) -> str:
        return f"{base_url(target)}/"

    async def iter_pages(self, target: Target, ctx: FetchContext) -> AsyncIterator[list[JobDraft]]:
        try:
            payload = await ctx.http.get_json(f"{base_url(target)}/postings.json")
        except NotFoundError as exc:
            raise BoardNotFoundError(f"Pinpoint careers site '{base_url(target)}' not found (HTTP 404)") from exc
        drafts = parse_postings(payload, target, include_description=ctx.want_description)
        if drafts and not target.name:
            name = await fetch_company_name(ctx, self.board_url(target))
            for draft in drafts:
                draft.company_name = name
        yield drafts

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
