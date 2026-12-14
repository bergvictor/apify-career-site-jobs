"""Varbi careers site: https://{company}.varbi.com, read from the site's own RSS feed (/what:rssfeed/).

Varbi (Grade) runs the careers sites of many Swedish universities, government agencies and municipalities. Every
Varbi careers site advertises its feed in the page head; it lists all published jobs with title, link, publication
date and the ad as plain text. Place, country, employment type and the formatted ad are on the job page, read with
one request per kept job (skipped with descriptionFormat "none" unless a location filter needs the place). The job
page's contact and union-representative rows are never read.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator

from ..countries import country_code_from_name
from ..http_client import NotFoundError
from ..models import PENDING_LOCATION, BoardNotFoundError, JobDraft, ScrapeError, Target
from ..normalize import (
    clean_str,
    normalize_employment_type,
    parse_datetime,
    parse_salary_text,
    text_to_html,
    unique,
)
from .base import AtsAdapter, FetchContext, child_text, div_inner_html, parse_xml

FEED_URL = "https://{company}.varbi.com/what:rssfeed/"
PAGE_MAX_BYTES = 4 * 1024 * 1024
_JOB_ID = re.compile(r"jobID:(\d+)|/positionquick/(\d+)", re.IGNORECASE)
# "Nya lediga jobb hos KTH", "New jobs at Kustbevakningen": the company follows the first "at"-word.
_AT_WORD = re.compile(r"\s(?:hos|vid|p\N{LATIN SMALL LETTER A WITH RING ABOVE}|at|ved|with|bei)\s", re.IGNORECASE)
# One row of the job page's facts table: <tr class="quick-info-town"><th>Ort</th><td>Stockholm</td></tr>.
_QUICK_INFO = re.compile(
    r"<tr\s+class=[\x22\x27]quick-info-([a-z-]+)[\x22\x27][^>]*>\s*<th\b[^>]*>.*?</th>\s*<td\b[^>]*>(.*?)</td>",
    re.IGNORECASE | re.DOTALL,
)
# Facts that are used. Contact persons ("contact-list") and union representatives are never read.
_USED_FACTS = {"type-of-employment", "hours", "town", "county", "country", "pay", "published"}
_JOB_DESC = re.compile(r"<div\b[^>]*\bclass=[\x22\x27]job-desc\b[^\x22\x27]*[\x22\x27][^>]*>", re.IGNORECASE)
_TAGS = re.compile(r"<[^>]+>")


def company_from_channel(title: str | None) -> str | None:
    """'Nya lediga jobb hos Stockholms universitet' -> 'Stockholms universitet'."""
    name = clean_str(title)
    if not name:
        return None
    match = _AT_WORD.search(name)
    if match and len(name[: match.start()].split()) <= 5:
        name = name[match.end() :].strip()
    return name or None


def parse_feed(content: bytes | str, target: Target, *, include_description: bool) -> list[JobDraft]:
    root = parse_xml(content, "Varbi feed")
    channel = root.find("channel")
    if root.tag != "rss" or channel is None:
        raise ScrapeError("unexpected Varbi response (not an RSS feed)")
    company = company_from_channel(child_text(channel, "title"))
    drafts: list[JobDraft] = []
    seen: set[str] = set()
    for item in channel.findall("item"):
        title = clean_str(child_text(item, "title"))
        link = clean_str(child_text(item, "link")) or clean_str(child_text(item, "guid"))
        match = _JOB_ID.search(link or "")
        if not title or not link or not match:
            continue
        native_id = match.group(1) or match.group(2)
        if native_id in seen:
            continue
        seen.add(native_id)
        drafts.append(
            JobDraft(
                native_id=native_id,
                title=title,
                company_name=company,
                posted_at=parse_datetime(child_text(item, "pubDate")),
                job_url=link,
                # The job page's formatted ad replaces this plain-text version when it is read.
                description_html=text_to_html(child_text(item, "description")) if include_description else None,
                detail_ref=link,
                pending={PENDING_LOCATION},  # the place is only on the job page
            )
        )
    return drafts


def job_facts(page_html: str) -> dict[str, str]:
    """The job page's facts table as {row name: text}, limited to the rows that are used."""
    facts: dict[str, str] = {}
    for name, cell in _QUICK_INFO.findall(page_html or ""):
        key = name.lower()
        value = clean_str(_TAGS.sub(" ", cell))
        if key in _USED_FACTS and value and key not in facts:
            facts[key] = value
    return facts


def apply_job_page(draft: JobDraft, page_html: str, *, include_description: bool) -> None:
    """Copy place, country, employment type and the formatted ad from a Varbi job page."""
    facts = job_facts(page_html)
    body = div_inner_html(page_html, _JOB_DESC)
    if not facts and body is None:
        raise ScrapeError("unexpected Varbi job page (no job facts and no ad text)")
    town, county, country = facts.get("town"), facts.get("county"), facts.get("country")
    place = ", ".join(unique([town or county, country])) or None
    if place:
        draft.location, draft.locations = place, [place]
    code = country_code_from_name(country)
    draft.country_codes = unique([*draft.country_codes, code])
    draft.location_hints = unique([*draft.location_hints, town, county, country])
    draft.employment_type = normalize_employment_type(facts.get("type-of-employment"), facts.get("hours")) or draft.employment_type
    draft.salary = parse_salary_text(facts.get("pay"), code) or draft.salary
    draft.posted_at = draft.posted_at or parse_datetime(facts.get("published"))
    if include_description and body:
        draft.description_html = body
    draft.pending.clear()


class VarbiAdapter(AtsAdapter):
    name = "varbi"
    needs_detail = True
    # Job pages are full HTML pages (~110 KB each): fetch at most two at a time to stay polite.
    detail_concurrency = 2

    def board_url(self, target: Target) -> str:
        return f"https://{target.slug}.varbi.com/en/"

    async def iter_pages(self, target: Target, ctx: FetchContext) -> AsyncIterator[list[JobDraft]]:
        try:
            response = await ctx.http.get(
                FEED_URL.format(company=target.slug),
                accept="application/rss+xml, application/xml;q=0.9, text/xml;q=0.9, */*;q=0.5",
            )
        except NotFoundError as exc:
            raise BoardNotFoundError(
                f"Varbi careers site '{target.slug}.varbi.com' or its job feed not found (HTTP 404)"
            ) from exc
        yield parse_feed(response.content, target, include_description=ctx.want_description)

    async def enrich(self, draft: JobDraft, target: Target, ctx: FetchContext) -> None:
        if not draft.detail_ref:
            return
        try:
            response = await ctx.http.get(
                str(draft.detail_ref),
                accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.5",
                max_bytes=PAGE_MAX_BYTES,
                truncate=True,
            )
        except NotFoundError:
            return  # unpublished since the feed was read: keep the feed's data
        apply_job_page(draft, response.text, include_description=ctx.want_description)
